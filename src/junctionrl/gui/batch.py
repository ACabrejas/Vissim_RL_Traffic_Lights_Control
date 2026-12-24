"""Workbench adapter for one reviewed Batch variant per trusted local journal."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory

from ..deployment import operator as batch_operator
from .execution import validated
from .runner import _lease


_TARGET = {"project", "region", "bucket", "image", "service_account"}
_ATTEMPT = {"jobId", "attemptId"}
_FIELDS = {
    "prepare": {"definition", "variant", "target"}, "list": set(),
    "current": {"jobId"}, "history": {"jobId"},
    "submit": _ATTEMPT | {"approved_sha256"}, "retrieve": _ATTEMPT | {"archive"},
    "refresh": _ATTEMPT, "cancel": _ATTEMPT, "retry": _ATTEMPT,
}
_ARCHIVE = r"artifacts-[0-9a-f]{32}\.tar\.gz"


class _Invalid(ValueError):
    """Only adapter-authored messages may cross the HTTP boundary."""


def _check(ok, message="Invalid Batch journal. Check the workspace."):
    if not ok:
        raise _Invalid(message)


def _exists(path, *, directory=False):
    """Reject links, including Windows junctions and linked regular files."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    linked = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    valid = stat.S_ISDIR(info.st_mode) if directory else (
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    _check(valid and not linked, "Unsafe Batch workspace path.")
    return True


def _directory(path):
    path.mkdir(exist_ok=True)
    _check(_exists(path, directory=True))
    return path


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _binding(key, review):
    """Pin the entire recipe across retries, excluding only attempt-specific fields."""
    fixed = deepcopy(review)
    attempt = fixed.pop("attempt")
    fixed.pop("predecessor")
    job = fixed["job"]
    variables = job["taskGroups"][0]["taskSpec"]["environment"]["variables"]
    _check(job["labels"].pop("junctionrl-attempt") == attempt)
    _check(variables.pop("JUNCTIONRL_RUN_ID") == attempt)
    return _digest([key, fixed])


def _prepare(root, data):
    target, variant = data["target"], data["variant"]
    _check(isinstance(target, dict) and set(target) == _TARGET
           and all(isinstance(v, str) for v in target.values()), "Check the Batch target.")
    configs, _, definition = validated(data["definition"])
    _check(type(variant) is int and 1 <= variant <= len(configs), "Choose a study variant.")
    config = configs[variant - 1]
    _check(config["algorithm"]["device"] == "cpu", "Choose a CPU configuration.")
    key = _digest([definition, variant, target, 1])
    folder = root / key
    if not _exists(folder, directory=True):
        # Publish the binding and closed SQLite journal together. Concurrent
        # prepares can only win the rename once because the directory is nonempty.
        with TemporaryDirectory(dir=root) as temporary:
            draft = Path(temporary) / "job"
            draft.mkdir()
            operator = batch_operator.BatchOperator(draft / "job.sqlite")
            receipt = operator.prepare(config, **target, workers=1,
                                       definition_id=definition, variant=variant)
            review = receipt["review"]
            (draft / (review["job_id"] + ".sha256")).write_text(
                _binding(key, review), encoding="ascii")
            try:
                draft.rename(folder)
            except OSError:
                if not _exists(folder, directory=True):
                    raise
    return folder


def _folders(root):
    for folder in root.iterdir():
        if re.fullmatch("[a-f0-9]{64}", folder.name):
            _check(_exists(folder, directory=True))
            yield folder


def _identity(folder):
    path, = folder.glob("*.sha256")
    _check(_exists(path) and re.fullmatch("[a-f0-9]{32}", path.stem))
    return path.stem, path.read_text(encoding="ascii")


def _read(folder, run):
    job, binding = _identity(folder)
    path = folder / "job.sqlite"
    _check(_exists(path))
    for suffix in (".lock", "-journal", "-wal", "-shm"):
        _exists(folder / (path.name + suffix))
    operator = batch_operator.BatchOperator(path, run=run)
    receipts = operator.history()
    _check(receipts)
    previous = None
    for receipt in receipts:
        review = receipt["review"]
        _check(review["job_id"] == job and review["predecessor"] == previous
               and re.fullmatch("jr-[0-9a-f]{32}", review["attempt"])
               and _digest(review) == receipt["review_sha256"]
               and _binding(folder.name, review) == binding)
        previous = review["attempt"]
    return operator, receipts


def _destination(root, review, *, create=False):
    parent = root
    for name in ("downloads", review["job_id"]):
        parent = parent / name
        if create:
            _directory(parent)
        elif not _exists(parent, directory=True):
            return None
    return parent / review["attempt"]


def _verified(root, receipt):
    name = receipt.get("archive")
    if receipt["state"] != "SUCCEEDED" or not name:
        return None
    _check(re.fullmatch(_ARCHIVE, name))
    folder = _destination(root, receipt["review"])
    if folder and _exists(folder, directory=True) and _exists(folder / name):
        digest = sha256()
        with (folder / name).open("rb") as stream:
            remaining = batch_operator.MAX_DOWNLOAD_BYTES
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                remaining -= len(block)
                if remaining < 0:
                    return None
                digest.update(block)
        if digest.hexdigest() == receipt["archive_sha256"]:
            return folder / name
    return None


def _view(root, receipt):
    return dict(receipt, local_verified=_verified(root, receipt) is not None)


def verified_archive(server, job_id, attempt_id):
    """Return only an existing, digest-verified archive for the current attempt."""
    receipt = dispatch(server, "current", {"jobId": job_id})
    review = receipt["review"]
    _check(review["attempt"] == attempt_id and receipt["local_verified"],
           "Select a verified download for the current attempt.")
    return server.batch_root / "downloads" / job_id / attempt_id / receipt["archive"], receipt


def _command(root, folder, run, action, data):
    lock = folder / "dispatch.lock"
    _exists(lock)
    # Cover the latest-attempt check as well as refresh(), which takes no ID.
    with _lease(lock) as acquired:
        _check(acquired, "Batch job busy. Reopen the current attempt.")
        operator, receipts = _read(folder, run)
        latest = receipts[-1]
        review = latest["review"]
        attempt = data["attemptId"]
        _check(review["job_id"] == data["jobId"] and review["attempt"] == attempt,
               "Stale Batch attempt. Reopen the current job.")
        if action == "submit":
            _check(latest["state"] == "PREPARED" and
                   data["approved_sha256"] == latest["review_sha256"],
                   "Approval must match the pending review.")
            return operator.submit(data["approved_sha256"])
        if action == "refresh":
            return operator.refresh()
        if action == "cancel":
            return operator.cancel(attempt)
        if action == "retry":
            return operator.retry(attempt)
        name = data["archive"]
        _check(latest["state"] == "SUCCEEDED" and isinstance(name, str)
               and re.fullmatch(_ARCHIVE, name) and latest.get("archive", name) == name,
               "Choose the exact archive basename for a successful attempt.")
        destination = _destination(root, review, create=True)
        if _exists(destination, directory=True):
            if _verified(root, latest):
                return latest
            # Only an empty directory from an interrupted retrieval may be reused.
            destination.rmdir()
        # Keep the attempt directory unpublished until the operator commits its
        # receipt. An interrupted write leaves the destination free for retry.
        with TemporaryDirectory(dir=destination.parent) as temporary:
            staged = Path(temporary) / "result"
            operator.retrieve(attempt, name, staged)
            staged.rename(destination)
        return operator.current()


def _dispatch(server, action, data):
    _check(action in _FIELDS and isinstance(data, dict) and set(data) == _FIELDS[action],
           "Invalid Batch action or fields.")
    transport = getattr(server, "batch_run", None)
    if action in {"submit", "refresh", "cancel", "retrieve"}:
        _check(callable(transport) or (transport is None and getattr(server, "batch_live", False) is True),
               "Batch provider operations are disabled.")
    # BatchOperator falls back to subprocess.run for falsey callables.
    run = None if transport is None else lambda *args, **kwargs: transport(*args, **kwargs)
    server.batch_root.parent.mkdir(parents=True, exist_ok=True)
    root = _directory(server.batch_root)
    if action == "prepare":
        folder = _prepare(root, data)
        return _view(root, _read(folder, run)[1][-1])
    if action == "list":
        import sqlite3
        jobs, unreadable = [], 0
        for folder in _folders(root):
            try:
                jobs.append(_view(root, _read(folder, run)[1][-1]))
            except (OSError, sqlite3.Error, ValueError, KeyError, IndexError, TypeError,
                    AttributeError, RecursionError):
                unreadable += 1
        return {"jobs": jobs, "unreadable": unreadable} if unreadable else {"jobs": jobs}
    job = data["jobId"]
    _check(isinstance(job, str) and re.fullmatch("[a-f0-9]{32}", job), "Invalid Batch job ID.")
    matches = [f for f in _folders(root) if _exists(f / (job + ".sha256"))]
    _check(len(matches) == 1, "Batch job missing or ambiguous.")
    folder = matches[0]
    if action in {"history", "current"}:
        _, receipts = _read(folder, run)
        _check(receipts[-1]["review"]["job_id"] == job)
        if action == "history":
            return {"attempts": [_view(root, r) for r in receipts]}
        return _view(root, receipts[-1])
    return _view(root, _command(root, folder, run, action, data))


def dispatch(server, action, data):
    """Handle a validated local POST, returning JSON-safe receipts only."""
    try:
        return _dispatch(server, action, data)
    except _Invalid:
        raise
    except subprocess.TimeoutExpired:
        raise ValueError("Batch command timed out. Check the current attempt before continuing.") from None
    except subprocess.CalledProcessError:
        raise ValueError("Batch command failed. Check access and the current attempt.") from None
    except OSError:
        raise ValueError("Check Batch storage, permissions and CLI availability.") from None
    except Exception:
        # Provider output, paths and untrusted validation text must stay local.
        raise ValueError("Batch operation failed. Check the study, target and current receipt.") from None
