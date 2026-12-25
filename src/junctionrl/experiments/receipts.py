"""Portable checksums for the report and the measurements it summarises."""

import hashlib
import re

from .storage import read_json, write_json


_REQUIRED = {"manifest.json", "evaluation.json", "report.json", "report.html",
             "report.csv", "summary.md"}
_OPTIONAL = {"validation.json", "checkpoint-validation.json", "comparison.csv"}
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


def record_report(run, figures, *, evidence_version=None):
    names = _REQUIRED.union(figures, (n for n in _OPTIONAL if (run / n).is_file()))
    hashes = {name: _digest(run, name) for name in sorted(names)}
    receipt = {"schema_version": 1, "sha256": hashes}
    if evidence_version is not None:
        receipt["evidence_version"] = evidence_version
    write_json(run / _RECEIPT, receipt)


def verify_report(run, *, check_checkpoint_rows=True):
    """Check receipt entries and recompute versioned reports from portable evidence.

    Study readers that reconcile committed learner history can defer checkpoint
    score checks so a bad validation row need not hide verified held-out results.
    """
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
    result = {"verified": sorted(hashes)}
    if "evidence_version" in document:
        from .reporting import validate_summary
        from .evidence import validate_checkpoint_rows, validate_final_scores
        try:
            report = read_json(run / "report.json")
            if document["evidence_version"] != 1 or report.get("evidence_version") != 1:
                raise ValueError("Unsupported report evidence version")
            manifest = read_json(run / "manifest.json")
            evaluation = read_json(run / "evaluation.json")
            validate_summary(manifest["config"], evaluation, report)
            if check_checkpoint_rows:
                rows = []
                if "checkpoint-validation.json" in hashes:
                    scores = read_json(run / "checkpoint-validation.json")
                    validate_checkpoint_rows(manifest, scores)
                    if scores["checkpoints"] != evaluation["checkpoints"]:
                        raise ValueError("Stale checkpoint measurements")
                    rows = scores["pairs"]
                if "validation.json" in hashes:
                    validate_final_scores(manifest["config"], read_json(run / "validation.json"),
                                          evaluation["checkpoints"], rows)
                if len(rows) != report["checkpoint_validation_rows"]:
                    raise ValueError("Report validation count disagrees with raw measurements")
                result["checkpoint_validation"] = {"rows": len(rows), "retained_inventory_checked": False}
        except (KeyError, TypeError, AttributeError, IndexError) as error:
            raise ValueError("Malformed report evidence") from error
    return result
