"""Import a trusted, verified Batch training run for offline Workbench inspection."""

import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import tarfile
from tempfile import TemporaryDirectory
import zlib

from junctionrl.deployment import operator
from junctionrl.experiments.receipts import _OPTIONAL, _REQUIRED, verify_report
from junctionrl.experiments.storage import read_json, write_json

from .adapter import _local, _run_manifest, load_catalog_entry


_POLICY = re.compile(
    r"policies/[0-9]+/(?:latest\.json|diagnostics\.jsonl|"
    r"checkpoints/episode-[0-9]+-[a-f0-9]+/state\.json|"
    r"experience/(?:manifest\.json|[a-f0-9]{64}\.episode))"
)
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", re.I)


def _selected(name):
    return (name in _REQUIRED or name in _OPTIONAL or name == "report-checksums.json"
            or re.fullmatch(r"[a-zA-Z0-9_-]+\.svg", name) or _POLICY.fullmatch(name))


def _unpack(source, folder, attempt):
    """Only create paths selected by the allowlist. Never use tar extraction."""
    seen = set()
    matched = False
    with operator._bounded_archive(source) as tar:
        for item in tar:
            name = item.name.removeprefix("./")
            if len(seen) >= operator.MAX_ARCHIVE_MEMBERS or item.size > operator.MAX_EXPANDED_BYTES:
                raise ValueError("Batch archive exceeds Workbench import limits.")
            if not (item.isdir() or item.isfile()) or item.issparse() or item.size < 0:
                raise ValueError("Unexpected Batch archive member type.")
            if not (name == "." and item.isdir()) and any(
                not re.fullmatch(r"[a-zA-Z0-9_.+-]+", part)
                or part.endswith(".") or _RESERVED.fullmatch(part) for part in name.split("/")
            ):
                raise ValueError("Unsafe Batch archive path.")
            if name.casefold() in seen:
                raise ValueError("Duplicate Batch archive path.")
            seen.add(name.casefold())
            if item.isdir():
                continue
            if name == "attempt-id.txt":
                expected = (attempt + "\n").encode()
                matched = item.size == len(expected) and tar.extractfile(item).read() == expected
            elif name.startswith("results/") and _selected(relative := name[len("results/"):]):
                if shutil.disk_usage(folder).free < item.size:
                    raise ValueError("Insufficient space on the evidence destination volume.")
                output = folder / relative
                output.parent.mkdir(parents=True, exist_ok=True)
                with output.open("xb") as target:
                    shutil.copyfileobj(tar.extractfile(item), target)
    if not matched:
        raise ValueError("The archive belongs to a different attempt.")


def _validate(folder, identity, config):
    receipt = _local(folder / "job-receipt.json", folder)
    if read_json(receipt) != identity:
        raise ValueError("Evidence already exists for a different job or archive.")
    verify_report(folder)
    if _run_manifest(folder)["config"] != config:
        raise ValueError("The evidence differs from the reviewed configuration.")
    for seed in config["training"]["policy_seeds"]:
        entry = load_catalog_entry(folder, seed)
        if entry["errors"]:
            raise ValueError(f"Cannot open learner {seed}. {entry['errors'][0]}")


def import_evidence(archive: Path, receipt: dict, destination: Path) -> Path:
    """Open a previous import or atomically publish verified, non-model evidence."""
    review = receipt["review"]
    plan = json.loads(review["files"]["plan.json"])
    if (receipt.get("state") != "SUCCEEDED" or not receipt.get("archive_sha256")
            or plan.get("input") != "config.yaml"):
        raise ValueError("Choose a verified Batch training download.")
    identity = dict(schemaVersion=1, target="batch", jobId=review["job_id"],
                    attemptId=review["attempt"], previousAttemptId=review.get("predecessor"),
                    definitionId=review.get("definition_id"), variant=review.get("variant"),
                    packageVersion=plan["junctionrl_version"], yamlSha256=plan["input_sha256"],
                    reviewSha256=receipt["review_sha256"], archiveSha256=receipt["archive_sha256"])
    if destination.absolute() != destination.resolve() or destination.is_symlink():
        raise ValueError("Redirected evidence folders are unsupported.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        _validate(destination, identity, plan["resolved"])
        return destination
    if (archive.name != receipt.get("archive") or not archive.is_file()
            or archive.is_symlink() or archive.absolute() != archive.resolve()
            or archive.stat().st_size > operator.MAX_DOWNLOAD_BYTES):
        raise ValueError("Restore the verified Batch archive before importing.")
    with archive.open("rb") as source, TemporaryDirectory(dir=destination.parent) as temp:
        digest = hashlib.sha256()
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
        if digest.hexdigest() != receipt["archive_sha256"]:
            raise ValueError("The downloaded archive changed after verification.")
        source.seek(0)
        folder = Path(temp) / "evidence"
        folder.mkdir()
        try:
            _unpack(source, folder, review["attempt"])
        except (tarfile.TarError, EOFError, gzip.BadGzipFile, zlib.error) as exc:
            raise ValueError("Invalid Batch archive.") from exc
        write_json(folder / "job-receipt.json", identity)
        _validate(folder, identity, plan["resolved"])
        folder.rename(destination)
    return destination
