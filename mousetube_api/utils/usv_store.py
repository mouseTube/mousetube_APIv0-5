"""The USV detections of the files, kept in media/usv/: this version has no table for them.

`<file id>.json` holds what each tool found, in short; `<file id>-<tool>.json` its calls, read only
when someone opens them. Written by `manage.py import_usv`.
"""

import json
import os
from pathlib import Path

from django.conf import settings


def _path(name):
    return Path(settings.MEDIA_ROOT) / "usv" / f"{name}.json"


def _read(name):
    try:
        return json.loads(_path(name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def _save(name, value):
    """In one step: a visitor never reads half a file."""
    path = _path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(value), encoding="utf-8")
    os.replace(draft, path)


def detections(file_id):
    return _read(file_id) or []


def calls(file_id, tool):
    """`tool` must be one of the known ones: it is part of the name of the file read."""
    return _read(f"{file_id}-{tool}")


def write(file_id, found):
    """`found`: one dict per tool, with its `calls`. The summary is written last."""
    for detection in found:
        _save(f"{file_id}-{detection['tool']}", detection["calls"])
    _save(file_id, [{k: v for k, v in d.items() if k != "calls"} for d in found])
