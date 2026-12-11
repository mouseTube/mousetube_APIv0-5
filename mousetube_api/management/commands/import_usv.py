import re
import time

import requests
from django.core.management.base import BaseCommand, CommandError

from mousetube_api.models import File
from mousetube_api.utils import usv, usv_store
from mousetube_api.utils.zenodo_files import (
    ZenodoBusy,
    ZenodoUnavailable,
    match_name,
    name_in,
    record_files,
    record_of,
)

# in a record, next to `<recording>.wav`: `<recording>_<one of these>`
RESULT_FILES = {
    "usvseg": "usvseg.csv",
    "deepsqueak": "deepsqueak.xlsx",
    "avisoft": "avisoft.csv",
    "sonotrack": "sonotrack.txt",
    "ratrec": "ratrec.csv",
    "usvtoolbox": "usvtoolbox.csv",
}
PARAMETERS = "parameters_analysis.csv"
# how the settings file names the tools ("USVSeg", "USV Toolbox"...); only the automatic Avisoft run
LABELS = {"usvtoolbox": "usv toolbox", "avisoft": "avisoft (automatic"}
PAUSE = 1.1  # seconds between two requests: Zenodo allows 60 a minute
WAIT = 60  # when Zenodo says it is too much, or does not answer


def read_parameters(data):
    """`parameters_analysis.csv` lists each tool with its version and settings: label;settings."""
    found = {}
    for line in data.decode("utf-8", errors="replace").splitlines():
        label, _, settings = line.partition(";")
        name = label.strip().lower()
        for tool in RESULT_FILES:
            if name.startswith(LABELS.get(tool, tool)):
                version = re.search(r"\d+(\.\d+)+", label)
                found[tool] = (
                    version.group() if version else "",
                    settings.strip().strip('"'),
                )
    return found


def patiently(fetch):
    """`fetch()`, again after a minute when Zenodo is busy or down (not when it says no)."""
    for _ in range(2):
        time.sleep(PAUSE)
        try:
            return fetch()
        except ZenodoBusy:
            pass
        except (ZenodoUnavailable, requests.RequestException) as error:
            answer = getattr(error.__cause__ or error, "response", None)
            status = getattr(answer, "status_code", None)
            if status is not None and status < 500 and status != 429:
                raise
        time.sleep(WAIT)
    return fetch()


def download(entry):
    if (entry["size"] or 0) > usv.MAX_RESULT_BYTES:
        raise usv.ResultError(f"{entry['name']} is too large for a table of results.")

    def fetch():
        answer = requests.get(
            entry["url"], timeout=60, headers={"User-Agent": "mouseTube"}
        )
        answer.raise_for_status()
        return answer.content

    return patiently(fetch)


class Command(BaseCommand):
    help = (
        "Read, in the Zenodo record of each file, the results of the USV detectors published with "
        "the recording, and keep them in media/usv/. Only these small tables are downloaded, not "
        "the sounds. Running it again updates them. The database is not changed."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Write nothing.")

    def handle(self, *args, **options):
        self.problems = 0
        done = 0
        files = [f for f in File.objects.order_by("pk") if record_of(f.link)]
        self.stdout.write(f"{len(files)} files on Zenodo to look at.")
        for number, file in enumerate(files, 1):
            if number % 25 == 0:
                self.stdout.write(f"  ... {number}/{len(files)}")
            try:
                found = self.find(file)
            except (ZenodoBusy, ZenodoUnavailable, requests.RequestException) as error:
                self.problem(f"{file.name}: {error}")
                continue
            if not found:
                continue
            if not options["dry_run"]:
                usv_store.write(file.pk, found)
            done += 1
            counts = ", ".join(f"{d['tool']} {d['summary']['calls']}" for d in found)
            self.stdout.write(f"  {file.name}: {counts}")
        label = "Dry run, nothing written" if options["dry_run"] else "Done"
        self.stdout.write(f"{label}: {done} recordings with USV detections.")
        if self.problems:
            raise CommandError(f"{self.problems} problem(s), see above: run it again.")

    def problem(self, text):
        self.problems += 1
        self.stderr.write(f"  {text}")

    def find(self, file):
        """What each tool found in `file`, from the tables of its record."""
        record = record_of(file.link)
        entries = {e["name"]: e for e in patiently(lambda: record_files(*record))}
        stem = re.sub(
            r"\.wav$", "", name_in(file.link, file.name or ""), flags=re.IGNORECASE
        )

        def entry(suffix):
            name = match_name(entries, f"{stem}_{suffix}")
            return entries[name] if name else None

        tables = {tool: entry(suffix) for tool, suffix in RESULT_FILES.items()}
        tables = {tool: table for tool, table in tables.items() if table}
        if not tables:
            return []
        settings = entry(PARAMETERS)
        parameters = read_parameters(download(settings)) if settings else {}
        found = []
        for tool, table in tables.items():
            try:
                calls = usv.read_result(tool, table["name"], download(table))
            except usv.ResultError as error:
                self.problem(f"{table['name']}: {error}")
                continue
            about = usv.TOOLS[tool]
            version, run = parameters.get(tool, ("", ""))
            found.append(
                {
                    "tool": tool,
                    "label": about["label"],
                    "color": about["color"],
                    "tool_version": version,
                    "parameters": run,
                    "reference": about["reference"],
                    "citation": about["citation"],
                    "summary": usv.summarize(calls),
                    "calls": calls,
                }
            )
        return found
