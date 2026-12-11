# Created by Nicolas Torquet at 10/01/2025
# torquetn@igbmc.fr
# Modified by Laurent Bouri 04/2025
# bouril@igbmc.fr
# Copyright: CNRS - INSERM - UNISTRA - ICS - IGBMC
# CNRS - Mouse Clinical Institute
# PHENOMIN, CNRS UMR7104, INSERM U964, Université de Strasbourg
# Code under GPL v3.0 licence

import os
import threading

from django.conf import settings
from django.core.cache import cache
from django.core.management import call_command
from django.db.models import F, Q
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils.timezone import now
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import (
    Dataset,
    Experiment,
    File,
    PageView,
    Protocol,
    Software,
    Strain,
    Subject,
)
from .serializers import (
    DatasetSerializer,
    ExperimentSerializer,
    FileSerializer,
    PageViewSerializer,
    ProtocolSerializer,
    SoftwareSerializer,
    StrainSerializer,
    SubjectSerializer,
    TrackPageSerializer,
)
from .utils import usv, usv_store
from .utils.zenodo_files import (
    ZenodoBusy,
    ZenodoUnavailable,
    file_url,
    iter_zip,
    match_name,
    name_in,
    record_files,
    record_of,
)


class FilePagination(PageNumberPagination):
    page_size = 5
    page_size_query_param = "page_size"
    max_page_size = 100


class StrainAPIView(APIView):
    serializer_class = StrainSerializer

    def get(self, *arg, **kwargs):
        strain = Strain.objects.all()
        serializers = self.serializer_class(strain, many=True)
        return Response(serializers.data)


class SubjectAPIView(APIView):
    serializer_class = SubjectSerializer

    def get(self, *arg, **kwargs):
        subject = Subject.objects.all()
        serializers = self.serializer_class(subject, many=True)
        return Response(serializers.data)


class ProtocolAPIView(APIView):
    serializer_class = ProtocolSerializer

    def get(self, *arg, **kwargs):
        protocol = Protocol.objects.all()
        serializers = self.serializer_class(protocol, many=True)
        return Response(serializers.data)


class ExperimentAPIView(APIView):
    serializer_class = ExperimentSerializer

    def get(self, *arg, **kwargs):
        experiment = Experiment.objects.all()
        serializers = self.serializer_class(experiment, many=True)
        return Response(serializers.data)


class FileAPIView(APIView):
    serializer_class = FileSerializer

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="search", description="text search", required=False, type=str
            ),
            OpenApiParameter(
                name="filter", description="filter", required=False, type=str
            ),
        ]
    )
    def get(self, request, *args, **kwargs):
        search_query = request.GET.get("search", "")
        filter_query = request.GET.get("filter", "")
        files = File.objects.all()
        if search_query:
            file_fields = ["number", "link", "notes", "doi"]

            # Fields for Experiment model
            experiment_fields = [
                "name",
                "laboratory",
                "group_subject",
                "temperature",
                "light_cycle",
                "microphone",
                "acquisition_hardware",
                "acquisition_software",
                "sampling_rate",
                "bit_depth",
                "date",
            ]

            # Fields for Subject model
            subject_fields = [
                "name",
                "origin",
                "sex",
                "group",
                "genotype",
                "treatment",
            ]

            # Fields for User model (related to Subject)
            user_fields = [
                "name_user",
                "first_name_user",
                "unit_user",
                "institution_user",
                "country_user",
            ]

            # Fields for Strain model (related to Subject)
            strain_fields = ["name", "background", "bibliography"]

            # Fields for Protocol model (related to Experiment)
            protocol_fields = ["name", "number_files", "description"]

            # Fields for Species model
            species_fields = ["name"]

            # Build dynamic Q objects for File fields
            file_query = Q()
            for field in file_fields:
                file_query |= Q(**{f"{field}__icontains": search_query})

            # Build dynamic Q objects for Experiment fields
            experiment_query = Q()
            for field in experiment_fields:
                experiment_query |= Q(
                    **{f"experiment__{field}__icontains": search_query}
                )

            # Build dynamic Q objects for Subject fields
            subject_query = Q()
            for field in subject_fields:
                subject_query |= Q(**{f"subject__{field}__icontains": search_query})

            # Build dynamic Q objects for User fields (via Subject)
            user_query = Q()
            for field in user_fields:
                user_query |= Q(**{f"subject__user__{field}__icontains": search_query})

            # Build dynamic Q objects for Strain fields (via Subject)
            strain_query = Q()
            for field in strain_fields:
                strain_query |= Q(
                    **{f"subject__strain__{field}__icontains": search_query}
                )

            # Build dynamic Q objects for Protocol fields (via Experiment)
            protocol_query = Q()
            for field in protocol_fields:
                protocol_query |= Q(
                    **{f"experiment__protocol__{field}__icontains": search_query}
                )

            # Build dynamic Q objects for Species field
            species_query = Q()
            for field in species_fields:
                species_query |= Q(**{f"species__{field}__icontains": search_query})

            # Combine all queries
            files = files.filter(
                file_query
                | experiment_query
                | subject_query
                | user_query
                | strain_query
                | protocol_query
                | species_query
            )

        for param, field in (("species", "species__name"), ("sex", "subject__sex")):
            values = [x for x in request.GET.get(param, "").split(",") if x]
            if values:
                files = files.filter(**{f"{field}__in": values})

        ALLOWED_FILTERS = ["is_valid_link"]

        # Apply filters
        if filter_query:
            for filter_name in filter_query.split(","):
                if filter_name not in ALLOWED_FILTERS:
                    continue  # Ignore invalid filters

                if filter_name == "is_valid_link":
                    files = files.filter(is_valid_link=True)

        # Add explicit ordering to avoid UnorderedObjectListWarning
        files = files.order_by(F("name").asc(nulls_last=True))
        paginator = FilePagination()
        paginated_files = paginator.paginate_queryset(files, request)
        serializer = self.serializer_class(paginated_files, many=True)
        return paginator.get_paginated_response(serializer.data)


class FileFiltersAPIView(APIView):
    """The values the list of files can be filtered with."""

    @extend_schema(responses=dict)
    def get(self, request):
        def values(field):
            found = File.objects.values_list(field, flat=True).distinct()
            return sorted(value for value in found if value)

        return Response(
            {"species": values("species__name"), "sex": values("subject__sex")}
        )


class FileDetailAPIView(APIView):
    serializer_class = FileSerializer

    def get(self, request, pk):
        return Response(self.serializer_class(get_object_or_404(File, pk=pk)).data)

    @extend_schema(exclude=True)
    def patch(self, request, *args, **kwargs):
        try:
            file = File.objects.get(pk=kwargs["pk"])
        except File.DoesNotExist:
            return Response(
                {"detail": "File not found"}, status=status.HTTP_404_NOT_FOUND
            )

        if "downloads" in request.data and request.data["downloads"] == "increment":
            updated = File.objects.filter(pk=kwargs["pk"]).update(
                downloads=F("downloads") + 1
            )
            if updated == 0:
                return Response(
                    {"detail": "File not found or update failed"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            file.refresh_from_db()
            return Response({"downloads": file.downloads}, status=status.HTTP_200_OK)

        return Response(
            {"detail": "Invalid request body"}, status=status.HTTP_400_BAD_REQUEST
        )


class SoftwareAPIView(APIView):
    serializer_class = SoftwareSerializer

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="search", description="text search", required=False, type=str
            ),
            OpenApiParameter(
                name="filter", description="filter", required=False, type=str
            ),
        ]
    )
    def get(self, request, *args, **kwargs):
        search_query = request.GET.get("search", "")
        filter_query = request.GET.get("filter", "")
        softwares = Software.objects.all()

        if search_query:
            software_fields = [
                "name",
                "type",
                "made_by",
                "description",
                "technical_requirements",
            ]

            reference_fields = [
                "name",
                "description",
                "url",
                "doi",
            ]

            user_fields = [
                "name_user",
                "first_name_user",
                "email_user",
                "unit_user",
                "institution_user",
                "country_user",
            ]

            # Build Q objects
            software_query = Q()
            for field in software_fields:
                software_query |= Q(**{f"{field}__icontains": search_query})

            reference_query = Q()
            for field in reference_fields:
                reference_query |= Q(
                    **{f"references__{field}__icontains": search_query}
                )

            user_query = Q()
            for field in user_fields:
                user_query |= Q(**{f"users__{field}__icontains": search_query})

            # Combine all
            softwares = softwares.filter(
                software_query | reference_query | user_query
            ).distinct()

        ALLOWED_FILTERS = ["acquisition", "analysis", "acquisition and analysis"]

        if filter_query and filter_query in ALLOWED_FILTERS:
            softwares = softwares.filter(type=filter_query)

        softwares = softwares.order_by("name")
        paginator = FilePagination()
        paginated_softwares = paginator.paginate_queryset(softwares, request)
        serializer = self.serializer_class(paginated_softwares, many=True)
        return paginator.get_paginated_response(serializer.data)


class TrackPageView(APIView):
    serializer_class = TrackPageSerializer

    @extend_schema(exclude=True)
    def post(self, request):
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        path = serializer.validated_data["path"]

        today = now().date()

        obj, created = PageView.objects.get_or_create(
            path=path, date=today, defaults={"count": 1}
        )

        if not created:
            PageView.objects.filter(pk=obj.pk).update(count=F("count") + 1)

        cache_key = f"pageview-log-generated-{today}"

        if not cache.get(cache_key):
            call_command("export_page_view", verbosity=0)
            cache.set(cache_key, True, 60 * 60 * 24)

        return Response(PageViewSerializer(obj).data, status=status.HTTP_200_OK)


def stats_view(request):
    year = now().year
    filename = f"stats_{year}.html"
    output_path = os.path.join(settings.LOGS_DIR, filename)

    if not os.path.exists(output_path):
        return render(request, "error.html", {"message": "Stat file not found!"})

    with open(output_path, "r") as f:
        content = f.read()

    return render(request, "stats_view.html", {"content": content})


# ----------------------------
# Dataset
# ----------------------------
class DatasetAPIView(APIView):
    serializer_class = DatasetSerializer

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="search", description="text search", required=False, type=str
            ),
        ]
    )
    def get(self, request, *args, **kwargs):
        search_query = request.GET.get("search", "")
        datasets = Dataset.objects.all()

        if search_query:
            query = Q()
            for field in ["name", "description", "species__name", "files__name"]:
                query |= Q(**{f"{field}__icontains": search_query})
            datasets = datasets.filter(query).distinct()

        datasets = datasets.order_by("name", "id")
        paginator = FilePagination()
        paginated_datasets = paginator.paginate_queryset(datasets, request)
        serializer = self.serializer_class(paginated_datasets, many=True)
        return paginator.get_paginated_response(serializer.data)


class DatasetDetailAPIView(APIView):
    serializer_class = DatasetSerializer

    def get(self, request, pk):
        return Response(self.serializer_class(get_object_or_404(Dataset, pk=pk)).data)


class DatasetMetadataAPIView(APIView):
    @extend_schema(responses=dict)
    def get(self, request, pk):
        return Response(get_object_or_404(Dataset, pk=pk).metadata)


class SoftwareDetailAPIView(APIView):
    serializer_class = SoftwareSerializer

    def get(self, request, pk):
        return Response(self.serializer_class(get_object_or_404(Software, pk=pk)).data)


# ----------------------------
# Zenodo files
# ----------------------------
def _zenodo_error(error):
    if isinstance(error, ZenodoBusy):
        return Response(
            {"detail": "Too many requests to Zenodo, try again in a minute."},
            status=status.HTTP_429_TOO_MANY_REQUESTS,
            headers={"Retry-After": "60"},
        )
    return Response(
        {"detail": "Zenodo does not answer."}, status=status.HTTP_502_BAD_GATEWAY
    )


class FileZenodoFilesAPIView(APIView):
    """The files of the Zenodo record of a file: public, as on Zenodo."""

    @extend_schema(exclude=True)
    def get(self, request, pk):
        record = record_of(get_object_or_404(File, pk=pk).link)
        if not record:
            raise Http404
        try:
            files = record_files(*record)
        except (ZenodoBusy, ZenodoUnavailable) as error:
            return _zenodo_error(error)
        return Response(
            {"record": f"https://{record[0]}/records/{record[1]}", "files": files}
        )


class FileUsvAPIView(APIView):
    """The calls a detector found in a file, read when someone opens them."""

    @extend_schema(exclude=True)
    def get(self, request, pk, tool):
        get_object_or_404(File, pk=pk)
        calls = usv_store.calls(pk, tool) if tool in usv.TOOLS else None
        if calls is None:
            raise Http404
        return Response({"calls": calls})


# shortcut: counted per process (gunicorn runs one worker), a shared cache if it gets more
ZIP_PLACES = threading.BoundedSemaphore(2)


class _ZipResponse(StreamingHttpResponse):
    """Django closes a response when it is done with it, read or not (a visitor who leaves
    before the first byte): the place is given back there."""

    def __init__(self, chunks, **kwargs):
        super().__init__(chunks, **kwargs)
        self._held = True

    def close(self):
        try:
            super().close()
        finally:
            if self._held:
                self._held = False
                ZIP_PLACES.release()


class _StaffZipView(APIView):
    """A zip of Zenodo files, made while it is sent (nothing written on the server), for who is
    signed in to /admin/ only. A subclass says what it holds (`plan`)."""

    authentication_classes = (SessionAuthentication,)
    permission_classes = (IsAdminUser,)

    def plan(self, pk, scope):
        """((name in the zip, address, size or None)), name of the zip."""
        raise NotImplementedError

    @extend_schema(exclude=True)
    def get(self, request, pk):
        try:
            entries, name = self.plan(pk, request.query_params.get("scope", "all"))
        except (ZenodoBusy, ZenodoUnavailable) as error:
            return _zenodo_error(error)
        if not entries:
            raise Http404
        known = sum(size or 0 for _, _, size in entries)
        if len(entries) > settings.ZIP_MAX_FILES or known > settings.ZIP_MAX_BYTES:
            return Response(
                {"detail": "Too big to download in one go: take the files one by one."},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )
        if not ZIP_PLACES.acquire(blocking=False):
            return Response(
                {"detail": "Two downloads are already running, try again later."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": "120"},
            )
        response = _ZipResponse(
            iter_zip(entries, settings.ZIP_MAX_BYTES), content_type="application/zip"
        )
        response["Content-Disposition"] = f'attachment; filename="{name}.zip"'
        response["Cache-Control"] = "no-store"
        # nginx would keep the answer in a file on the disk of the server
        response["X-Accel-Buffering"] = "no"
        return response


def _record_entries(files):
    """Every file of the Zenodo record of each row, one folder per record."""
    records = {}
    for file in files:
        record = record_of(file.link)
        if record:  # the first file of a record names its folder
            records.setdefault(record, file)
    entries, folders = [], set()
    for record, file in records.items():
        folder = os.path.splitext(file.name or "")[0] or f"record_{record[1]}"
        if folder in folders:
            folder = f"{folder}_{record[1]}"
        folders.add(folder)
        entries += [
            (f"{folder}/{item['name']}", item["url"], item["size"])
            for item in record_files(*record)
        ]
    return entries


def _sound_entries(files):
    """The file of each row that Zenodo holds. A link to the whole record does not say which
    file it is: the name is then read in the record."""
    entries, names = [], set()
    for file in files:
        record = record_of(file.link)
        if not record:
            continue
        size = None
        if "/files/" in file.link:
            name = name_in(file.link, file.name)
        else:
            listed = {item["name"]: item["size"] for item in record_files(*record)}
            name = match_name(list(listed), file.name)
            if name is None:
                continue
            size = listed[name]
        arcname = file.name or name
        if arcname in names:
            arcname = f"{file.pk}_{arcname}"
        names.add(arcname)
        entries.append((arcname, file_url(*record, name), size))
    return entries


class DatasetDownloadView(_StaffZipView):
    """?scope=sound: the recordings only; ?scope=all: every file of their Zenodo records."""

    def plan(self, pk, scope):
        files = get_object_or_404(Dataset, pk=pk).files.order_by("name", "id")
        build = _sound_entries if scope == "sound" else _record_entries
        return build(files), f"dataset_{pk}"


class FileRecordDownloadView(_StaffZipView):
    def plan(self, pk, scope):
        return _record_entries([get_object_or_404(File, pk=pk)]), f"record_{pk}"


class StaffAPIView(APIView):
    """Tells the site whether to show the download buttons."""

    authentication_classes = (SessionAuthentication,)

    @extend_schema(exclude=True)
    def get(self, request):
        return Response({"staff": request.user.is_staff})
