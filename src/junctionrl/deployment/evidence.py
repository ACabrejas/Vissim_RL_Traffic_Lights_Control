"""Validate Batch training evidence without extracting archives or loading models."""

from math import isfinite
import re

from ..experiments.receipts import _OPTIONAL, _REQUIRED
from ..experiments.reporting import METRICS, validate_summary
from ..experiments.storage import validate_measurements


def report_filename(name):
    return name in _REQUIRED | _OPTIONAL or re.fullmatch(r"[\w-]+\.svg", name) is not None


def check_report_checksums(prefix, documents, hashes):
    receipt = documents.get(prefix + "report-checksums.json")
    schema = receipt.get("schema_version") if isinstance(receipt, dict) else None
    if type(schema) is not int or schema != 1:
        raise ValueError(f"Missing or invalid report checksums at {prefix or 'results'}")
    expected = receipt.get("sha256")
    required = _REQUIRED | {name for name in _OPTIONAL if prefix + name in documents}
    report = documents.get(prefix + "report.json")
    figures = report.get("figures", []) if isinstance(report, dict) else []
    if not isinstance(figures, list) or any(
        not isinstance(name, str)
        or (name != "comparison.csv" and not re.fullmatch(r"[\w-]+\.svg", name))
        for name in figures
    ):
        raise ValueError(f"Invalid report figure names at {prefix or 'results'}")
    required.update(figures)
    if not isinstance(expected, dict) or not required <= expected.keys():
        raise ValueError(f"Missing report checksums at {prefix or 'results'}")
    for name, value in expected.items():
        if not report_filename(name) or not isinstance(value, str) or hashes.get(prefix + name) != value:
            raise ValueError(f"Missing or inconsistent report file {prefix}{name}")


def _traffic(metrics):
    counts = [metrics.get(key) for key in ("arrived", "inserted", "scheduled")]
    if any(type(value) is not int for value in counts) or not 0 <= counts[0] <= counts[1] <= counts[2]:
        raise ValueError("Inconsistent traffic counts")
    digest = metrics.get("routes_sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Missing or invalid route fingerprint")
    for key in METRICS:
        value = metrics.get(key)
        if value is not None and (type(value) not in (int, float) or not isfinite(value) or value < 0):
            raise ValueError(f"Invalid traffic measurement {key}")
    return counts[2], digest


def _check_measurements(config, phase, document, finals):
    if document["checkpoints"] != finals or not validate_measurements(config, phase, document):
        raise ValueError(f"Inconsistent {phase} checkpoints or demand")
    for pair in document["pairs"]:
        if type(pair["traffic_seed"]) is not int:
            raise ValueError(f"Invalid {phase} traffic seed")
        for metrics in (*pair["policies"].values(), *pair["baselines"].values()):
            _traffic(metrics)


def _check_scores(document, finals, retained, validation):
    if document["phase"] != "validation" or document["checkpoints"] != finals:
        raise ValueError("Inconsistent checkpoint validation phase or final checkpoints")
    pairs = document["pairs"]
    traffic = {pair["traffic_seed"]: pair["policies"] for pair in validation["pairs"]}
    if not isinstance(pairs, list) or len(pairs) != len(retained) * len(traffic):
        raise ValueError("Incomplete checkpoint validation row coverage")
    seen = set()
    for row in pairs:
        seed, checkpoint, traffic_seed = row["policy_seed"], row["checkpoint"], row["traffic_seed"]
        if type(seed) is not int or type(traffic_seed) is not int or not isinstance(checkpoint, str):
            raise ValueError("Invalid checkpoint validation row identity")
        key = (seed, checkpoint, traffic_seed)
        state = retained.get((seed, checkpoint))
        if key in seen or state is None or traffic_seed not in traffic:
            raise ValueError("Duplicate or foreign checkpoint validation row")
        for field in ("completed_episodes", "decisions"):
            if type(row[field]) is not int or row[field] != state[field]:
                raise ValueError(f"Inconsistent checkpoint validation {field}")
        metrics = row["metrics"]
        final_metrics = traffic[traffic_seed][str(seed)]
        if _traffic(metrics) != (final_metrics["scheduled"], final_metrics["routes_sha256"]):
            raise ValueError("Unmatched checkpoint validation demand")
        if finals[str(seed)] == checkpoint and metrics != final_metrics:
            raise ValueError("Final checkpoint validation rows disagree")
        seen.add(key)


def _check_summary(report, config, evaluation, retained):
    seeds = config["training"]["policy_seeds"]
    if "evidence_version" in report and (
        type(report["evidence_version"]) is not int or report["evidence_version"] != 1
    ):
        raise ValueError("Unsupported Batch report evidence version")
    validate_summary(config, evaluation, report)
    for seed, policy in zip(seeds, report["policies"]):
        checkpoint = evaluation["checkpoints"][str(seed)]
        state = retained[(seed, checkpoint)]
        if (policy["checkpoint"] != checkpoint or type(policy["policy_seed"]) is not int
                or any(type(policy[field]) is not int or policy[field] != state[field]
                       for field in ("completed_episodes", "decisions"))):
            raise ValueError("Report summary differs from the evaluated checkpoint")
        if "paired_differences" not in policy:
            raise ValueError("Report summary disagrees with raw evaluation rows")


def check_training_evidence(config, prefix, documents, histories, *, reported):
    """Bind scientific rows to the reviewed configuration and published checkpoints."""
    try:
        if documents[prefix + "manifest.json"]["config"] != config:
            raise ValueError("Manifest differs from the reviewed training configuration")
        retained, finals = {}, {}
        for seed, history in histories.items():
            previous = 0
            for checkpoint, completed in history:
                state = documents[f"{prefix}policies/{seed}/checkpoints/{checkpoint}/state.json"]
                count, decisions = state["completed_episodes"], state["decisions"]
                if (type(count) is not int or count != completed or type(decisions) is not int
                        or decisions < count or decisions <= previous):
                    raise ValueError("Inconsistent checkpoint state")
                retained[(seed, checkpoint)] = state
                previous = decisions
            finals[str(seed)] = history[-1][0]
        validation = documents[prefix + "validation.json"]
        _check_measurements(config, "validation", validation, finals)
        if prefix + "checkpoint-validation.json" in documents:
            _check_scores(documents[prefix + "checkpoint-validation.json"], finals, retained, validation)
        if reported:
            evaluation = documents[prefix + "evaluation.json"]
            _check_measurements(config, "evaluation", evaluation, finals)
            _check_summary(documents[prefix + "report.json"], config, evaluation, retained)
    except (AttributeError, KeyError, TypeError, OverflowError) as exc:
        raise ValueError(f"Malformed training evidence at {prefix or 'results'}") from exc
