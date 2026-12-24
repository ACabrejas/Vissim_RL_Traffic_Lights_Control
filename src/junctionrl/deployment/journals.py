"""Validate Workbench Batch journal paths, study bindings and attempt chains."""
from copy import deepcopy
from hashlib import sha256
import json
import re
import stat


class InvalidJournal(ValueError):
    """Only adapter-authored messages may cross the HTTP boundary."""


def check(ok, message="Invalid Batch journal. Check the workspace."):
    if not ok:
        raise InvalidJournal(message)


def exists(path, *, directory=False):
    """Reject links, including Windows junctions and linked regular files."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    linked = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    valid = stat.S_ISDIR(info.st_mode) if directory else (
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    check(valid and not linked, "Unsafe Batch workspace path.")
    return True


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def binding_digest(key, review):
    """Pin the entire recipe across retries, excluding only attempt-specific fields."""
    fixed = deepcopy(review)
    attempt = fixed.pop("attempt")
    fixed.pop("predecessor")
    job = fixed["job"]
    variables = job["taskGroups"][0]["taskSpec"]["environment"]["variables"]
    check(job["labels"].pop("junctionrl-attempt") == attempt)
    check(variables.pop("JUNCTIONRL_RUN_ID") == attempt)
    return digest([key, fixed])


def folders(root):
    for folder in root.iterdir():
        if re.fullmatch("[a-f0-9]{64}", folder.name, re.I):
            check(exists(folder, directory=True))
            yield folder


def _identity(folder):
    path, = folder.glob("*.sha256")
    check(exists(path) and re.fullmatch("[a-f0-9]{32}", path.stem))
    return path.stem, path.read_text(encoding="ascii")


def open_job(folder, run=None):
    from .operator import BatchOperator

    job, binding = _identity(folder)
    path = folder / "job.sqlite"
    check(exists(path))
    for suffix in (".lock", "-journal", "-wal", "-shm"):
        exists(folder / (path.name + suffix))
    operator = BatchOperator(path, run=run, workspace=folder.parent.parent)
    receipts = operator.history()
    check(receipts)
    previous = None
    for receipt in receipts:
        review = receipt["review"]
        check(review["job_id"] == job and review["predecessor"] == previous
               and re.fullmatch("jr-[0-9a-f]{32}", review["attempt"])
               and digest(review) == receipt["review_sha256"]
               and binding_digest(folder.name, review) == binding)
        previous = review["attempt"]
    return operator, receipts
