"""Portable checksums for the report and the measurements it summarises."""

import hashlib
import re

from .storage import read_json, write_json


_REQUIRED = {"manifest.json", "evaluation.json", "report.json", "report.html",
             "report.csv", "summary.md"}
_OPTIONAL = {"validation.json", "checkpoint-validation.json"}
_RECEIPT = "report-checksums.json"


def _digest(run, name):
    path = run / name
    if path.is_symlink() or not path.is_file() or path.resolve().parent != run.resolve():
        raise ValueError(f"Missing or redirected report file {name}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def record_report(run, figures):
    names = _REQUIRED.union(figures, (n for n in _OPTIONAL if (run / n).is_file()))
    hashes = {name: _digest(run, name) for name in sorted(names)}
    write_json(run / _RECEIPT, {"schema_version": 1, "sha256": hashes})


def verify_report(run):
    """Check only receipt entries. Never follow paths supplied by a relocated bundle."""
    receipt = run / _RECEIPT
    if receipt.is_symlink() or not receipt.is_file():
        raise ValueError("Missing report-checksums.json. Older reports have no verification record.")
    document = read_json(receipt)
    if not isinstance(document, dict) or document.get("schema_version") != 1:
        raise ValueError("Unsupported report checksum format")
    hashes = document.get("sha256")
    if not isinstance(hashes, dict) or not _REQUIRED.issubset(hashes):
        raise ValueError("Incomplete report checksum record")
    for name, expected in hashes.items():
        if name not in _REQUIRED | _OPTIONAL and not re.fullmatch(r"[\w-]+\.svg", name):
            raise ValueError(f"Unexpected report filename {name}")
        if _digest(run, name) != expected:
            raise ValueError(f"Checksum mismatch for {name}")
    return {"verified": sorted(hashes)}
