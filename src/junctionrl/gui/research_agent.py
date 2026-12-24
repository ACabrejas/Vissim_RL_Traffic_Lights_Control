"""Offline comparison helper. The only outputs are a draft change and cited prose.

The Workbench resolves evidence and pins the study before calling this module.
No model, filesystem, launcher or scheduler is needed to interpret the inputs.
"""
from copy import deepcopy
from math import isfinite
import re

from .adapter import validate_config

_AUTHOR = "JunctionRL offline comparison helper"
# Existing v1 investigations retain their recorded attribution.
_AUTHORS = (_AUTHOR, "JunctionRL comparison agent")
_FACTOR = "environment.decision_s"
_METRICS = {"response": ("training", "seconds"), "timeLoss": ("evaluation", "vehicle-seconds")}


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _fields(obj, names):
    _require(isinstance(obj, dict) and set(obj) == set(names.split()), "Unexpected exchange fields.")


def _ids(items, key):
    _require(isinstance(items, list), "Expected a list of citations.")
    ids = [item.get(key) if isinstance(item, dict) else None for item in items]
    _require(all(isinstance(i, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", i) for i in ids)
             and len(set(ids)) == len(ids), "Invalid or repeated citation.")
    return ids


def _scope(request):
    _fields(request, "schemaVersion kind question hypothesis intendedTest uncertainty evidence base alternative metric")
    _require(type(request["schemaVersion"]) is int and request["schemaVersion"] == 1
             and request["kind"] == "proposal" and request["metric"] in tuple(_METRICS),
             "Unsupported research request.")
    _require(all(isinstance(request[k], str) for k in
                 ("question", "hypothesis", "intendedTest", "uncertainty"))
             and request["question"].strip(), "Describe the research question.")
    base = request["base"]
    _fields(base, "id revision config comparison")
    config = base["config"]
    _require(type(base["revision"]) is int and base["revision"] >= 0 and isinstance(base["id"], str)
             and isinstance(config, dict) and not validate_config(config)["errors"], "Invalid saved study.")
    comparison = base["comparison"]
    _fields(comparison, "path values")
    values = comparison["values"]
    alternative = request["alternative"]
    _require(isinstance(values, list) and len(values) <= 1 and
             comparison["path"] in ("", _FACTOR, "environment.duration_s", "environment.reward",
                                     "environment.demand", "algorithm.inputs", "training.episodes") and
             (not values or comparison["path"] == _FACTOR), "Review one interval comparison.")
    if alternative is not None:
        _require(not values, "The study already includes an alternative.")
        comparison = {"path": _FACTOR, "values": [alternative]}
    if comparison["values"]:
        value, = comparison["values"]
        env = config["environment"]
        _require(type(value) is int and value != env.get("decision_s", 3) and
                 not validate_config(dict(config, environment=dict(env, decision_s=value)))["errors"],
                 "Choose a valid, distinct decision interval.")
    return comparison, _ids(request["evidence"], "citationId")


def validate_proposal(request, proposal):
    """Check an untrusted response against the approved scope, never against itself."""
    comparison, refs = _scope(request)
    _fields(proposal, "schemaVersion author rationale expectedOutcome uncertainty citationIds comparison")
    _require(type(proposal["schemaVersion"]) is int and proposal["schemaVersion"] == 1 and
             proposal["author"] in _AUTHORS, "Unknown proposal version or author.")
    _require(all(isinstance(proposal[k], str) and 0 < len(proposal[k].strip()) <= 4000
                 for k in ("rationale", "expectedOutcome", "uncertainty")), "Invalid proposal text.")
    _require(proposal["citationIds"] == refs, "Proposal cites different evidence.")
    _require(proposal["comparison"] == comparison and
             all(type(v) is int for v in proposal["comparison"]["values"]),
             "Proposed changes exceed the reviewed comparison.")
    return proposal


def _observation(evidence):
    # Only quote actual selectors. Requesting a stage does not establish when it starts.
    for item in evidence:
        t = item.get("intervalStartSeconds")
        requested, green = item.get("requestedStage"), item.get("greenStage")
        if type(t) is int and type(requested) is int and type(green) is int and requested != green:
            return f"In the interval starting at {t} s the controller had requested stage {requested} while stage {green} was green. "
    return ""


def propose(request, correction=""):
    """Build one configuration patch. A correction clarifies the method without expanding scope."""
    comparison, refs = _scope(request)
    _require(isinstance(correction, str), "Invalid correction.")
    config = request["base"]["config"]
    interval = config["environment"].get("decision_s", 3)
    learners = len(config["training"]["policy_seeds"])
    if comparison["values"]:
        other, = comparison["values"]
        rationale = (f"Compare {interval} s with {other} s using the same ordered policy and traffic seeds. "
                     "Changing the interval changes how often the controller can request a stage.")
        expected = "Estimate the alternative minus baseline difference for each learner on matched routes."
    else:
        rationale = f"Keep the saved {interval} s interval and all ordered seeds."
        expected = "Describe this study alone. A single setting cannot establish an interval effect."
    if request["metric"] == "response":
        rationale += (" Measure seconds from each first request to matching green in training. "
                      "Repeated requests keep the timer running. Credit green at a boundary before "
                      "superseding a request. Count superseded and still unserved requests separately.")
        caution = "A served request measures signal response. Vehicle delay requires separate evidence."
    else:
        rationale += (" Measure total vehicle time loss in vehicle-seconds per held-out traffic draw. "
                      "Exclude training and validation.")
        caution = "Differences in admissions can change total time loss."
    if correction.strip():
        rationale += (" Match route fingerprints before pairing and report exclusions alongside each estimate."
                      if comparison["values"] else " Report the number of verified observations and any exclusions.")
    if refs:
        rationale = _observation(request["evidence"]) + rationale
        caution += " The selected observations motivate the test but cannot establish causation."
    if learners == 1:
        caution += " One policy seed cannot measure variation across learners."
    else:
        expected += f" Report variation across the {learners} learners."
    return validate_proposal(request, dict(schemaVersion=1, author=_AUTHOR, rationale=rationale,
                             expectedOutcome=expected, uncertainty=caution, citationIds=refs,
                             comparison=deepcopy(comparison)))


def validate_commentary(summary, response):
    """Only measured evidence can be cited. No actions are part of this exchange."""
    _fields(response, "author text citationIds")
    _require(response["author"] in _AUTHORS and isinstance(response["text"], str)
             and 0 < len(response["text"].strip()) <= 4000, "Invalid interpretation.")
    _require(response["citationIds"] == _ids(summary["citations"], "id"),
             "Interpretation cites different evidence.")
    return response


def commentary(summary):
    """Interpret verified aggregates. Never copy free text from observations into a conclusion."""
    metric = summary.get("metric")
    _require(metric in tuple(_METRICS) and (summary.get("phase"), summary.get("unit")) == _METRICS[metric],
             "Check the measurement phase and units.")
    refs = _ids(summary["citations"], "id")
    coverage, findings = summary["coverage"], summary["findings"]
    unit = summary["unit"]
    delta = findings.get("meanDifference")
    if not refs or coverage.get("complete") is not True:
        text = "Evidence is incomplete. A paired estimate would be misleading."
    elif len(coverage["variants"]) == 1:
        text = "Only one setting was measured. There is no paired comparison."
    elif coverage.get("expected") != coverage.get("matched"):
        text = "Some traffic draws could not be matched. A paired estimate would be misleading."
    elif delta is None or not findings.get("differences"):
        text = "There are too few comparable observations to estimate a difference."
    else:
        differences = findings["differences"]
        _require(all(type(x) in (int, float) and isfinite(x) for x in [delta, *differences]),
                 "Invalid measured differences.")
        direction = "lower" if delta < 0 else "higher"
        text = (f"The alternative averaged {abs(delta):.4g} {unit} {direction} than the baseline."
                if delta else "The two settings had the same measured mean.")
        if len(differences) == 1:
            text += " One learner cannot establish consistency across seeds."
        elif min(differences) < 0 < max(differences):
            text += " Learners differed in the direction of the change."
        else:
            text += f" The estimate describes only the {len(differences)} tested learners."
    if metric == "response":
        text += (" The mean covers served requests. Differences in superseded and unserved counts "
                 "can change which requests contribute to the mean.")
    else:
        text += " Check how many vehicles entered before interpreting total time loss."
    if findings.get("inconclusive"):
        text += " The result is inconclusive."
    return validate_commentary(summary, dict(author=_AUTHOR, text=text, citationIds=refs))
