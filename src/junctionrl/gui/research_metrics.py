"""Descriptive measures for one reviewed local study. No simulator or policy loading."""

from hashlib import sha256
from pathlib import Path
from statistics import fmean
import zlib

from ..experiments.config import load_config
from ..experiments.receipts import verify_report
from ..experiments.storage import validate_measurements
from . import adapter
from .execution import canonical


DEFINITIONS = {
    "response": (
        "Training seconds from first request to matching green. Repeats while pending keep "
        "the first time. At a decision boundary credit green before a different request "
        "supersedes the old one. Count requests still pending at episode end as unserved. "
        "Average served requests per learner, then weight learners equally."
    ),
    "timeLoss": (
        "Total vehicle time loss in vehicle-seconds per held-out traffic draw. "
        "Average draws for each learner, then weight learners equally."
    ),
}

_INVALID = (ValueError, KeyError, TypeError, OSError, IndexError, AttributeError,
            ArithmeticError, RecursionError, zlib.error)


def _response(episode):
    """The signal already committed at the boundary can serve the previous request."""
    pending = None
    waits = []
    superseded = 0
    stages = episode["stages"]
    clock = 0
    for decision in episode["decisions"]:
        request = decision["action"]
        if (type(request) is not int or not 0 <= request < len(stages)
                or decision["time_s"] != clock or not decision["executed"]):
            raise ValueError("Invalid decision sequence")
        for i, (duration, signals) in enumerate(decision["executed"]):
            signal, = signals
            if not signal or type(duration) is not int or duration <= 0:
                raise ValueError("Invalid interval")
            green = None
            if "g" in signal.lower() and "y" not in signal.lower():
                if stages.count(signal) != 1:
                    raise ValueError("Unresolved green")
                green = stages.index(signal)
            if i == 0 and request != pending:
                if pending is not None:
                    if green == pending:
                        waits.append(clock - start)
                    else:
                        superseded += 1
                pending, start = request, clock
            if pending is not None and green == pending:
                waits.append(clock - start)
                pending = None
            clock += duration
        if clock != decision["time_s"] + decision["duration_s"]:
            raise ValueError("Incomplete interval")
    return waits, superseded, int(pending is not None)


def _source(root, index, row, config):
    """Check the evidence belongs to this approved job, including prior completed attempts."""
    receipt = adapter._bounded_json(root / "job-receipt.json")
    if (receipt["target"] != "local" or receipt["jobId"] != row["id"]
            or receipt["attemptId"] not in row.get("attempts", [row["attemptId"]])
            or receipt["definitionId"] != row["definitionId"] or receipt["variant"] != index
            or receipt["yamlSha256"] != row["yamlDigests"][index - 1]
            or canonical(adapter._run_manifest(root)["config"]) != canonical(config)):
        raise ValueError("Different study")
    verify_report(root)
    evaluation = adapter._bounded_json(root / "evaluation.json")
    if not validate_measurements(config, "evaluation", evaluation):
        raise ValueError("Unverified demand")
    return receipt["attemptId"], evaluation["checkpoints"]


def _cite(root, file, index, attempt, **selectors):
    artifact = file.relative_to(root).as_posix()
    citation = dict(variant=index, attemptId=attempt, artifact=artifact,
                    sha256=sha256(file.read_bytes()).hexdigest(), **selectors)
    citation["id"] = sha256(canonical(citation).encode()).hexdigest()
    return citation


def _training_point(root, index, attempt, run, number):
    learner = run["learner"]
    seed = learner["seed"]
    history = run["training"][number - 1]
    episode = adapter.load_episode(root, number, seed)
    # Missing neighbours must not hide a recorded episode that verifies on its own.
    if (not episode["decisions"] or episode["recording"]["every"] != 1
            or any(not message.startswith("Recorded experience: Incomplete recording.")
                   for message in episode["errors"])
            or episode["learner"]["checkpoint"] != learner["checkpoint"]
            or history["traffic_seed"] != episode["decisions"][0]["traffic_seed"]
            or history["episode_decisions"] != len(episode["decisions"])):
        raise ValueError("Incomplete training trace")
    waits, superseded, unserved = _response(episode)
    metrics = adapter._metrics(history["traffic_metrics"])
    shard = adapter._shard_name(f"{learner['algorithm']}:{seed}:", number)
    file = root / "policies" / str(seed) / "experience" / shard
    citation = _cite(root, file, index, attempt, learnerSeed=seed, episode=number,
                     trafficSeed=history["traffic_seed"], served=len(waits),
                     waitingSeconds=sum(waits), superseded=superseded, unserved=unserved)
    return metrics, citation


def _variant(root, index, row, config, response):
    coverage = dict(variant=index, verified=0)
    if response:
        coverage.update(served=0, superseded=0, unserved=0)
    totals, routes, citations = {}, {}, []
    try:
        adapter._local(root, root.parent)
        attempt, checkpoints = _source(root, index, row, config)
        if not response:
            citations.append(_cite(root, root / "evaluation.json", index, attempt,
                                   trafficSeeds=config["evaluation"]["traffic_seeds"],
                                   checkpoints=checkpoints))
        for seed in config["training"]["policy_seeds"]:
            run = adapter.load_series(root, seed)
            if any(not e.startswith("Recorded experience:") for e in run["errors"]):
                continue
            checkpoint = run["learner"]["checkpoint"]
            if response:
                file = root / "policies" / str(seed) / "checkpoints" / checkpoint / "state.json"
                citations.append(_cite(root, file, index, attempt, learnerSeed=seed, checkpoint=checkpoint))
            total, count = 0, 0
            draws = config["training"]["episodes"] if response else len(run["final"])
            for number in range(1, draws + 1):
                try:
                    if response:
                        metrics, cite = _training_point(root, index, attempt, run, number)
                        route = (cite["trafficSeed"], metrics["scheduled"], metrics["routes_sha256"])
                        citations.append(cite)
                        for key in ("served", "superseded", "unserved"):
                            coverage[key] += cite[key]
                        count += cite["served"]
                        total += cite["waitingSeconds"]
                    else:
                        metrics = run["final"][number - 1]
                        route = (metrics["traffic_seed"], metrics["scheduled"], metrics["routes_sha256"])
                        count += 1
                        total += metrics["vehicle_time_loss_s"]
                    routes[seed, number] = route
                    coverage["verified"] += 1
                except _INVALID:
                    # The missing position is reflected in coverage and vetoes the comparison.
                    continue
            if count:
                totals[seed] = total / count
    except _INVALID:
        # A broken report or receipt invalidates the variant. Keep the verified
        # counts from the other variant and withhold the paired estimate.
        coverage["verified"] = 0
        if response:
            coverage.update(served=0, superseded=0, unserved=0)
        return coverage, {}, {}, []
    return coverage, routes, totals, citations


def measure(path, row, metric):
    """Verify one or two variant folders. Never replace missing measurements with zeros."""
    if metric not in DEFINITIONS or row["total"] not in (1, 2):
        raise ValueError("Unsupported investigation")
    path = Path(path)
    response = metric == "response"
    config_files = [adapter._local(path / f"variant-{i + 1}.yaml", path) for i in range(row["total"])]
    if [sha256(p.read_bytes()).hexdigest() for p in config_files] != row["yamlDigests"]:
        raise ValueError("Reviewed configuration changed")
    configs = [load_config(p) for p in config_files]
    baseline = configs[0]
    seeds = baseline["training"]["policy_seeds"]
    intervals = [c["environment"].get("decision_s", 3) for c in configs]
    for config in configs[1:]:
        expected_config = dict(baseline, environment=dict(baseline["environment"], decision_s=intervals[1]))
        if canonical(config) != canonical(expected_config) or intervals[0] == intervals[1]:
            raise ValueError("Only the decision interval may differ")
    expected = len(seeds) * (baseline["training"]["episodes"] if response
                             else len(baseline["evaluation"]["traffic_seeds"]))
    variants, routes, values, citations = [], [], [], []
    for index, config in enumerate(configs, 1):
        coverage, draws, means, sources = _variant(path / f"variant-{index}", index, row, config, response)
        variants.append(coverage)
        routes.append(draws)
        values.append(means)
        citations.extend(sources)
    shared = set(routes[0]).intersection(*routes[1:])
    # The same scheduled journeys must also recur across learner seeds.
    schedules = {}
    for draws in routes:
        for (_, position), fingerprint in draws.items():
            schedules.setdefault(position, set()).add(fingerprint)
    matched = sum(len(schedules[position]) == 1 for _, position in shared)
    complete = matched == expected
    coverage = dict(expected=expected, verified=len(shared), matched=matched,
                    complete=complete, variants=variants)
    limitations = []
    if response:
        limitations.append("Training signals do not measure vehicle delay. Served requests can differ by interval.")
    else:
        limitations.append("Fewer admissions can reduce total time loss. Check arrivals and admissions.")
    if len(seeds) == 1:
        limitations.append("One learner cannot establish variation across training seeds.")
    unit = "seconds" if response else "vehicle-seconds"
    findings = dict(learners=seeds, means=[], differences=[], meanDifference=None, inconclusive=True)
    if not complete:
        reason = "Missing or unverified observations" if len(shared) < expected else "Different scheduled routes"
        description = f"Inconclusive. {reason}. {matched} of {expected} positions matched."
        limitations.append(reason)
    elif any(len(v) != len(seeds) for v in values):
        description = "Inconclusive. At least one learner had no served request."
        limitations.append("A mean response requires at least one matching green per learner.")
    else:
        averages = [fmean(v.values()) for v in values]
        findings.update(means=averages, learnerMeans=[[v[s] for s in seeds] for v in values])
        description = f"Baseline mean {averages[0]:.3g} {unit}."
        if len(values) == 2:
            differences = [values[1][s] - values[0][s] for s in seeds]
            delta = fmean(differences)
            findings.update(differences=differences, meanDifference=delta, inconclusive=len(seeds) < 2)
            description += (f" Alternative mean {averages[1]:.3g} {unit}."
                            f" Paired difference {delta:+.3g} {unit}.")
    findings["description"] = description
    reference = f"Variant 1 ({intervals[0]} s)"
    if len(intervals) == 2:
        reference += f". Differences are variant 2 ({intervals[1]} s) minus variant 1."
    return dict(metric=metric, phase="training" if response else "evaluation", unit=unit,
                definition=DEFINITIONS[metric], reference=reference, coverage=coverage,
                findings=findings, limitations=limitations, citations=citations)
