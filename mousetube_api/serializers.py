# Created by Nicolas Torquet at 10/01/2025
# torquetn@igbmc.fr
# Modified by Laurent Bouri 04/2025
# bouril@igbmc.fr
# Copyright: CNRS - INSERM - UNISTRA - ICS - IGBMC
# CNRS - Mouse Clinical Institute
# PHENOMIN, CNRS UMR7104, INSERM U964, Université de Strasbourg
# Code under GPL v3.0 licence


from rest_framework import serializers

from mousetube_api.models import (
    Dataset,
    Experiment,
    File,
    PageView,
    Protocol,
    Reference,
    Software,
    Species,
    Strain,
    Subject,
    User,
)
from mousetube_api.utils import usv_store


class UserSerializer(serializers.ModelSerializer):
    """What is public of a person: no e-mail, no address."""

    class Meta:
        model = User
        fields = (
            "id",
            "name_user",
            "first_name_user",
            "unit_user",
            "institution_user",
            "country_user",
        )


class ContactSerializer(UserSerializer):
    """The contacts of a software: the site shows their e-mail."""

    class Meta(UserSerializer.Meta):
        fields = UserSerializer.Meta.fields + ("email_user",)


class SpeciesSerializer(serializers.ModelSerializer):
    class Meta:
        model = Species
        fields = "__all__"


class StrainSerializer(serializers.ModelSerializer):
    class Meta:
        model = Strain
        fields = "__all__"


class SubjectSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    strain = StrainSerializer(read_only=True)

    class Meta:
        model = Subject
        fields = "__all__"


class ProtocolSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)

    class Meta:
        model = Protocol
        fields = "__all__"


class ExperimentSerializer(serializers.ModelSerializer):
    protocol = ProtocolSerializer(read_only=True)

    class Meta:
        model = Experiment
        fields = "__all__"


class FileSerializer(serializers.ModelSerializer):
    experiment = ExperimentSerializer(read_only=True)
    subject = SubjectSerializer(read_only=True)
    species = SpeciesSerializer(read_only=True)
    usv_detections = serializers.SerializerMethodField()

    class Meta:
        model = File
        fields = "__all__"

    def get_usv_detections(self, obj) -> list:
        """What the detectors found, without the calls (read on demand)."""
        return usv_store.detections(obj.pk)


class ReferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Reference
        fields = "__all__"


class SoftwareSerializer(serializers.ModelSerializer):
    users = ContactSerializer(many=True, read_only=True)
    references = ReferenceSerializer(many=True, read_only=True)

    class Meta:
        model = Software
        fields = "__all__"


class PageViewSerializer(serializers.ModelSerializer):
    class Meta:
        model = PageView
        fields = "__all__"


class TrackPageSerializer(serializers.Serializer):
    # only the pages of the site: anything else would fill the table
    path = serializers.RegexField(
        r"^/((vocalizations|team|hardware|vocalization/\d{1,9}|(software|dataset)(/\d{1,6})?)/?)?$",
        max_length=255,
    )


class DatasetSerializer(serializers.ModelSerializer):
    species = SpeciesSerializer(read_only=True)
    files = FileSerializer(many=True, read_only=True)

    class Meta:
        model = Dataset
        fields = (
            "id",
            "name",
            "files",
            "description",
            "metadata",
            "species",
        )
