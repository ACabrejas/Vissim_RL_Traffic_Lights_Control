"""Commit the measured report with local job state, independently of interpretation."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from junctionrl.gui import runner


_FIELDS = {"id", "noteId", "entryId", "childId", "question", "metric", "definitionId"}
_SUMMARY = ("metric", "definition", "unit", "phase", "reference", "coverage",
            "findings", "limitations", "citations")


def validate_context(context, definition_id):
    if (not isinstance(context, dict) or set(context) != _FIELDS
            or any(not isinstance(v, str) or not v.strip() for k, v in context.items()
                   if k != "childId" or v is not None)
            or context["definitionId"] != definition_id
            or context["metric"] not in ("response", "timeLoss")):
        raise ValueError("Invalid investigation context for this definition.")


def _digest(row):
    # Bind the immutable measurement to the reviewed job, across recovery attempts.
    material = [row["id"], row["investigation"], row["yamlDigests"], row["measurement"]]
    return runner._digest(json.dumps(material, sort_keys=True, allow_nan=False))


def _interpret(row):
    try:
        from junctionrl.gui import research_agent
        summary = deepcopy(row["measurement"])
        summary["citations"] = [{"id": item["id"]} for item in summary["citations"]]
        response = research_agent.commentary(deepcopy(summary))
        research_agent.validate_commentary(summary, response)
        row["commentary"] = {key: response[key] for key in ("author", "text", "citationIds")}
        row["commentaryError"] = None
    except Exception:
        # Do not leak exception details or discard results on an unavailable analyst.
        row["commentary"] = None
        row["commentaryError"] = "Commentary failed. Retry interpretation using saved measurements."


def _verify(row):
    if "measurement" not in row or row.get("measurementDigest") != _digest(row):
        raise ValueError("Saved investigation measurements cannot be verified.")


def finish(path, row, stop):
    """Called under the worker lease after the final variant receipt is durable."""
    if not stop.exists() and "measurement" not in row:
        from junctionrl.gui.research_metrics import measure
        context = row["investigation"]
        result = measure(path, row, context["metric"])
        summary = {key: result[key] for key in _SUMMARY}
        if summary["metric"] != context["metric"]:
            raise ValueError("Unexpected investigation metric.")
        summary["question"] = context["question"]
        # Reject non-JSON or non-finite values before mutating the recoverable cursor.
        digest = _digest(dict(row, measurement=summary))
        runner._save(path, row, measurement=summary, measurementDigest=digest, message="Measurements saved.")
    if stop.exists():
        runner._save(path, row, state="cancelled", message="Stopped before interpretation.")
        return
    _verify(row)
    if "commentaryError" not in row:
        # A crash inside commentary must never cause an automatic second call.
        runner._save(path, row, commentary=None, commentaryError="Interpretation interrupted. Retry commentary.",
                     message="Preparing commentary.")
        _interpret(row)
        if stop.exists():
            runner._save(path, row, state="cancelled", message="Stopped before report publication.")
            return
    runner._save(path, row, state="completed", exitCode=0, message="Investigation report saved.")


def _report(row):
    if row["state"] != "completed" or "investigation" not in row:
        return None
    _verify(row)
    return dict(schemaVersion=1, context=row["investigation"], jobId=row["id"],
                attemptId=row["attemptId"], attempts=row["attempts"], summary=row["measurement"],
                commentary=row["commentary"], commentaryError=row["commentaryError"])


def read_report(path):
    """Read the atomic job snapshot without launching or repairing anything."""
    path = Path(path)
    try:
        return _report(runner._record(runner._folder(path.parent, path.name)))
    except FileNotFoundError:
        return None


def retry_commentary(path):
    """Serialize explicit retries. A duplicate after success returns the saved report."""
    path = Path(path)
    path = runner._folder(path.parent, path.name)
    with runner._edit(path):
        row = runner._record(path)
        report = _report(row)
        if report is None:
            raise ValueError("No completed investigation report.")
        if report["commentary"] is None and report["commentaryError"]:
            _interpret(row)
            runner._save(path, row)
            return _report(row)
        return report
