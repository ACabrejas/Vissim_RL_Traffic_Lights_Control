"""Resolve one local instruction from saved records, never from agent-supplied settings."""

from hashlib import sha256

from . import notebook
from .adapter import capabilities
from .draft_store import Conflict, read_entries
from .execution import canonical, validated

_FIELDS = {"noteId", "entryId", "draftId", "token", "alternative", "metric", "reviewer", "target"}
_INTERVAL = "environment.decision_s"


def _study(draft, alternative):
    base = draft["config"]
    comparison = draft["comparison"]
    values = comparison["values"]
    if (draft["schema"] != 1 or type(draft["workers"]) is not int or draft["workers"] != 1
            or not isinstance(values, list) or len(values) > 1
            or set(comparison) != {"path", "values"}
            or (values and comparison["path"] != _INTERVAL)):
        raise ValueError("Choose one local worker and at most one decision interval alternative.")
    if alternative is not None:
        if values:
            raise ValueError("This study already has an alternative. Use its saved settings.")
        values = [alternative]

    configs = [base]
    for seconds in values:
        env = base["environment"]
        if type(seconds) is not int or seconds == env.get("decision_s", 3):
            raise ValueError("Choose a different whole number of seconds.")
        configs.append(dict(base, environment=dict(env, decision_s=seconds)))

    content = dict(format="junctionrl.workbench.definition", version=1,
                   packageVersion=capabilities()["version"], configs=configs)
    digest = sha256(canonical(content).encode()).hexdigest()
    variants = [dict(config=c, label="Variant 1" if i else "Baseline") for i, c in enumerate(configs)]
    definition = dict(format=content["format"], version=1, packageVersion=content["packageVersion"],
                      definitionId=digest, variants=variants, execution="planning-only", seedMode="explicit")
    validated(definition)
    return definition


def _workload(definition, metric):
    variants = definition["variants"]
    config = variants[0]["config"]
    training = config["training"]
    recording = training.get("recording")
    learners = len(training["policy_seeds"])
    runs = len(variants) * learners
    episodes = runs * training["episodes"]
    duration = config["environment"]["duration_s"]
    if config["environment"].get("stage_indices"):
        raise ValueError("Choose the complete stage plan so the results reader can verify the signals.")
    limit = recording.get("byte_limit") if recording else 0
    recording_bytes = runs * limit if limit is not None else None
    if recording_bytes is not None and recording_bytes > 100_000_000_000:
        raise ValueError("Combined recording allowances exceed 100 GB. Reduce the per-learner limit.")
    if config["algorithm"].get("device") != "cpu":
        raise ValueError("Select CPU in Designer, then save your draft.")
    if learners > 64:
        raise ValueError("The local results reader supports up to 64 learners.")
    if metric == "response":
        if (not recording or recording["profile"] != "research"
                or recording["every_episodes"] != 1):
            raise ValueError("Signal response needs a research recording of every training episode.")
        if any(duration > 5000 * v["config"]["environment"].get("decision_s", 3) for v in variants):
            raise ValueError("The decision reader supports 5,000 decisions per episode.")
    return dict(variants=len(variants), learners=runs, episodes=episodes, seconds=episodes * duration,
                recordingBytes=recording_bytes, workers=1)


def make_plan(server, data):
    """A change to the study, note or permitted comparison changes the plan ID."""
    if (not isinstance(data, dict) or set(data) != _FIELDS or data["target"] != "local"
            or data["metric"] not in ("response", "timeLoss")
            or not isinstance(data["reviewer"], str) or not 0 < len(data["reviewer"].strip()) <= 120):
        raise ValueError("Specify a reviewer, a supported measurement and the local target.")
    items = read_entries(server.library, None)["items"]
    saved = next((item for item in items if item["draft"]["id"] == data["draftId"]), None)
    if not saved or saved["token"] != data["token"]:
        raise Conflict("The study has changed. Reopen the saved revision.")
    draft = saved["draft"]
    roots = list(dict.fromkeys(p for p in server.runs if p is not None))
    note = notebook.read_note(server.notebook, data["noteId"], roots=roots)
    entry = note["entries"][-1]
    if entry["entryId"] != data["entryId"]:
        raise Conflict("A newer note exists. Review the latest entry.")
    if any(note["checks"][c["citationId"]] != "verified" for c in entry["citations"]):
        raise Conflict("Reopen the original evidence or cite a new selection before proceeding.")

    definition = _study(draft, data["alternative"])
    workload = _workload(definition, data["metric"])
    base = {key: draft[key] for key in ("id", "revision", "config", "comparison")}
    request = dict(schemaVersion=1, kind="proposal", question=entry["question"],
                   hypothesis=entry["hypothesis"], intendedTest=entry["intendedTest"],
                   uncertainty=entry["uncertainty"], evidence=entry["citations"], base=base,
                   alternative=data["alternative"], metric=data["metric"])
    plan = dict(data, question=entry["question"], request=request, definition=definition, workload=workload)
    return dict(plan, planId=sha256(canonical(plan).encode()).hexdigest())
