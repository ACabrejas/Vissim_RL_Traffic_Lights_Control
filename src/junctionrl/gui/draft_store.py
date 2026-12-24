"""Small local draft library, independent of the selected run folders."""
from contextlib import contextmanager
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


@contextmanager
def _locked(folder, key):
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9-]{36}", key):
        raise ValueError("Invalid draft identity")
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / (key + ".json")
    # Concurrent tabs and independent GUI launchers must not overwrite newer edits.
    lock = folder / (key + ".lock")
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        raise Conflict("Draft busy. Retry or duplicate it to save a separate copy.")
    try:
        if path.is_symlink():
            raise ValueError("Linked draft files are unsupported.")
        yield path
    finally:
        lock.unlink(missing_ok=True)


@contextmanager
def pinned(folder, key, token):
    """Exclude competing saves during the final review or launch check."""
    with _locked(folder, key) as path:
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise Conflict("Saved draft unavailable.")
        item = json.loads(path.read_text(encoding="utf-8"))
        if not token or item.get("token") != token or item["draft"]["id"] != key:
            raise Conflict("Saved draft changed. Preview it again.")
        yield item["draft"]


def save_entry(folder: Path, request):
    draft = request["draft"]
    key = draft["id"]
    if draft["schema"] != 1:
        raise ValueError("Invalid draft identity")
    if not isinstance(draft["name"], str) or not draft["name"].strip():
        raise ValueError("Choose a draft name first")
    if not isinstance(draft["config"], dict) or type(draft["revision"]) is not int:
        raise ValueError("Invalid draft format")
    with _locked(folder, key) as path:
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
