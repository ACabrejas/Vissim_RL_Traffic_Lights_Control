"""Small local draft library, independent of the selected run folders."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4

MAX_BYTES = 256 * 1024


class Conflict(ValueError):
    pass


def read_entries(folder: Path, source: str | None):
    entries, skipped = [], 0
    for path in folder.glob("*.json"):
        try:
            if path.is_symlink() or path.stat().st_size > MAX_BYTES:
                raise ValueError
            item = json.loads(path.read_text(encoding="utf-8"))
            json.dumps(item, allow_nan=False)
            if item["draft"]["source"] == source or source is None:
                if not isinstance(item["savedAt"], str):
                    raise ValueError
                entries.append(item)
        except (ValueError, KeyError, TypeError, OSError, RecursionError):
            skipped += 1
    return {"items": sorted(entries, key=lambda item: item["savedAt"], reverse=True),
            "skipped": skipped}


def save_entry(folder: Path, request):
    draft = request["draft"]
    key = draft["id"]
    if not re.fullmatch(r"[a-f0-9-]{36}", key) or draft["schema"] != 1:
        raise ValueError("Invalid draft identity")
    if not isinstance(draft["name"], str) or not draft["name"].strip():
        raise ValueError("Choose a draft name first")
    if not isinstance(draft["config"], dict) or type(draft["revision"]) is not int:
        raise ValueError("Invalid draft format")
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / (key + ".json")
    # Concurrent tabs and independent GUI launchers must not overwrite newer edits.
    lock = folder / (key + ".lock")
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        raise Conflict("Draft busy. Retry or duplicate it to save a separate copy.")
    try:
        existing = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        if (existing or {}).get("token") != request.get("token") or (
                existing and existing["draft"]["source"] != draft["source"]):
            raise Conflict("A newer save exists. Duplicate this draft to preserve both versions.")
        item = {"draft": draft, "token": uuid4().hex, "origin": request.get("origin"),
                "savedAt": datetime.now(timezone.utc).isoformat()}
        serialized = json.dumps(item, allow_nan=False).encode()
        if len(serialized) > MAX_BYTES:
            raise ValueError("Draft exceeds 256 KiB")
        with NamedTemporaryFile(dir=folder, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(serialized)
        try:
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        return item
    finally:
        lock.unlink(missing_ok=True)


def study_index(folder):
    summaries = []
    for entry in read_entries(folder, None)["items"]:
        try:
            d = entry["draft"]
            if not isinstance(d["config"]["algorithm"]["name"], str):
                continue
            summaries.append(dict(
                id=d["id"], name=d["name"], source=d["source"], revision=d["revision"],
                method=d["config"]["algorithm"]["name"], scenario=d["config"]["environment"]["scenario"],
                variants=1 + len(d["comparison"]["values"]), savedAt=entry["savedAt"]))
        except (KeyError, TypeError):
            continue
    return summaries
