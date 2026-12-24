"""Read verified local study reports without starting a simulator or loading models."""

from hashlib import sha256
from itertools import combinations
from math import isfinite
from pathlib import Path
import re
from statistics import mean

from .experiments.config import load_config
from .experiments.receipts import verify_report
from .experiments.storage import manifest, read_json, validate_measurements


METRICS = {
    "scheduled": "vehicles", "inserted": "vehicles", "arrived": "vehicles",
    "mean_queue_vehicles": "vehicles", "mean_side_queue_vehicles": "vehicles",
    "mean_arrival_time_loss_s": "seconds", "mean_arrival_wait_s": "seconds",
    "mean_arrival_travel_time_s": "seconds", "vehicle_time_loss_s": "vehicle-seconds",
    "vehicle_wait_s": "vehicle-seconds", "stops": "stops", "teleports": "teleports",
    "colliding_vehicles": "vehicles", "blocked_internal_link_seconds": "link-seconds",
}


def supported_metrics(kind: str) -> list[str]:
    """Held-out measurements emitted by the chosen environment."""
    common = ["scheduled", "inserted", "arrived", "mean_queue_vehicles"]
    if kind == "corridor":
        return common + ["mean_side_queue_vehicles", "mean_arrival_travel_time_s", "stops",
                         "teleports", "blocked_internal_link_seconds"]
    if kind not in ("junction", "single_cross"):
        raise ValueError(f"Unknown environment kind {kind}")
    return common + ["mean_arrival_time_loss_s", "mean_arrival_wait_s", "vehicle_time_loss_s",
                     "vehicle_wait_s"] + (["teleports", "colliding_vehicles"] if kind == "junction" else [])


def _origin(folder, job, receipt):
    """A completed variant can belong to an earlier attempt after recovery."""
    row = job
    while receipt["attemptId"] != row["attemptId"]:
        previous = row.get("previousAttemptId")
        if row["attempt"] <= 1 or not previous or not re.fullmatch("[a-f0-9]{32}", previous):
            raise ValueError("Unknown attempt in job receipt")
        path = folder / f"attempt-{previous}.json"
        if path.is_symlink():
            raise ValueError("Redirected attempt record")
        prior = read_json(path)
        if (prior["attemptId"] != previous or prior["attempt"] != row["attempt"] - 1
                or any(prior[key] != job[key] for key in ("id", "definitionId", "yamlDigests"))):
            raise ValueError("Broken attempt history")
        row = prior
    if (receipt.get("previousAttemptId") != row.get("previousAttemptId")
            or f"variant-{receipt['variant']}" not in row["results"]):
        raise ValueError("Missing result in originating attempt")


def _reviewed(folder, job, index):
    root = folder / f"variant-{index}"
    yaml = root.with_suffix(".yaml")
    receipt = root / "job-receipt.json"
    if root.name not in job["results"]:
        raise ValueError("Report pending")
    if any(path.resolve() != path for path in (root, yaml, receipt)):
        raise ValueError("Redirected study files")
    record = read_json(receipt)
    digest = job["yamlDigests"][index - 1]
    if (record["schemaVersion"] != 1 or record["target"] != "local" or record["variant"] != index
            or record["jobId"] != job["id"] or record["definitionId"] != job["definitionId"]
            or record["yamlSha256"] != digest or sha256(yaml.read_bytes()).hexdigest() != digest):
        raise ValueError("Variant receipt or YAML differs from approved job")
    _origin(folder, job, record)
    config = load_config(yaml)
    names = verify_report(root)["verified"]
    if "validation.json" not in names or "checkpoint-validation.json" not in names:
        raise ValueError("Missing validation receipts")
    if manifest(root)["config"] != config:
        raise ValueError("Manifest differs from approved configuration")
    hashes = read_json(root / "report-checksums.json")["sha256"]
    citations = [dict(path=f"{root.name}/{name}", sha256=hashes[name]) for name in names]
    return root, record["attemptId"], config, citations


def _evaluation(root, config):
    evaluation = read_json(root / "evaluation.json")
    validation = read_json(root / "validation.json")
    scores = read_json(root / "checkpoint-validation.json")
    if (not validate_measurements(config, "validation", validation)
            or validation["checkpoints"] != evaluation["checkpoints"]
            or scores["checkpoints"] != evaluation["checkpoints"]):
        raise ValueError("Unverified validation traffic or checkpoints")
    if not validate_measurements(config, "evaluation", evaluation):
        raise ValueError("Missing route fingerprints")
    report = read_json(root / "report.json")
    seeds = config["training"]["policy_seeds"]
    policies = report["policies"]
    checkpoints = evaluation["checkpoints"]
    if (report["routes_verified"] is not True or report["environment"] != config["environment"]
            or report["algorithm"] != config["algorithm"]["name"]
            or report["evaluation_traffic_seeds"] != config["evaluation"]["traffic_seeds"]
            or [p["policy_seed"] for p in policies] != seeds
            or any(not p["checkpoint"] or p["checkpoint"] != checkpoints[str(p["policy_seed"])]
                   or p["completed_episodes"] < config["training"]["episodes"] for p in policies)):
        raise ValueError("Report and evaluated checkpoints disagree")
    exposure = [dict(policySeed=p["policy_seed"], checkpoint=p["checkpoint"],
                     episodes=p["completed_episodes"], decisions=p["decisions"]) for p in policies]
    return evaluation["pairs"], exposure


def _summary(values):
    return dict(mean=mean(values), learnerMeans=values, min=min(values), max=max(values))


def _measure(variant, config, pairs, metrics):
    seeds = config["training"]["policy_seeds"]
    traffic = config["evaluation"]["traffic_seeds"]
    variant.update(algorithm=config["algorithm"]["name"], environment=config["environment"],
                   policySeeds=seeds, trafficSeeds=traffic, metrics={},
                   coverage=dict(expected=len(seeds) * len(traffic), verified=0))
    missing = {}
    rows = {seed: [] for seed in seeds}
    for pair in pairs:
        for seed in seeds:
            data = pair["policies"][str(seed)]
            valid = True
            for name in metrics:
                value = data.get(name)
                if type(value) not in (int, float) or not isfinite(value) or value < 0:
                    missing.setdefault(name, f"{name} for learner {seed}, traffic {pair['traffic_seed']}")
                    valid = False
            rows[seed].append(data)
            variant["coverage"]["verified"] += int(valid)
    for name in metrics:
        if name not in missing:
            variant["metrics"][name] = _summary([mean(r[name] for r in rows[s]) for s in seeds])
    if missing:
        raise ValueError("Missing or invalid measurements including " + ", ".join(missing.values()))
    # Reward, decision interval and learning algorithm may be experimental factors.
    physical = ("kind", "scenario", "duration_s", "demand", "spacing_m", "composition", "pedestrians")
    routes = [(p["baselines"]["fixed"]["routes_sha256"], p["baselines"]["fixed"]["scheduled"])
              for p in pairs]
    training = config["training"]
    return (seeds, traffic, training["episodes"], training["traffic_seeds"], config["validation"],
            [config["environment"].get(k) for k in physical], routes)


def results(job_dir: Path, job: dict, metrics: list[str]) -> dict:
    """Return held-out measurements and matched contrasts for one local runner job."""
    if (not isinstance(metrics, list) or not metrics
            or any(not isinstance(m, str) or m not in METRICS for m in metrics)
            or len(set(metrics)) != len(metrics)):
        raise ValueError("Choose one or more distinct held-out metrics from the study catalogue")
    folder = job_dir.resolve()
    if folder.name != job["id"] or job["target"] != "local" or job["total"] < 1:
        raise ValueError("Expected the matching local job directory")
    variants, match = [], {}
    for index in range(1, job["total"] + 1):
        variant = dict(variant=index, verified=False, exclusion=None)
        variants.append(variant)
        try:
            root, attempt, config, citations = _reviewed(folder, job, index)
            pairs, exposure = _evaluation(root, config)
            variant.update(attemptId=attempt, citations=citations, training=exposure)
            match[index] = _measure(variant, config, pairs, metrics)
            variant["verified"] = True
        except OSError as error:
            variant["exclusion"] = f"Missing or unreadable evidence: {Path(error.filename or 'report').name}"
        except ValueError as error:
            variant["exclusion"] = str(error)
        except (KeyError, IndexError, AttributeError, TypeError, OverflowError):
            variant["exclusion"] = "Malformed variant evidence"

    complete = job["state"] == "completed" and job["exitCode"] == 0 and all(v["verified"] for v in variants)
    limitations = [
        "Each learner mean weights held-out draws equally. The study mean weights learners equally.",
        "Min and max span the observed learner means. They do not estimate confidence limits.",
        "Check actual training episodes and decisions per learner before attributing differences to a treatment.",
        "Differences are right minus left for the same ordered seeds and matched traffic.",
    ]
    comparisons = []
    if not complete:
        limitations.append("Incomplete study. All comparisons withheld.")
    else:
        for a, b in combinations(variants, 2):
            left, right = a["variant"], b["variant"]
            if match[left] != match[right]:
                limitations.append(f"Variants {left} and {right} differ in design, seeds or scheduled traffic. "
                                   "Paired comparison withheld.")
                continue
            differences = {}
            for metric in metrics:
                x, y = (v["metrics"][metric]["learnerMeans"] for v in (a, b))
                differences[metric] = _summary([right_value - left_value
                                                for left_value, right_value in zip(x, y, strict=True)])
            comparisons.append(dict(left=left, right=right, differences=differences))
    return dict(schemaVersion=1, jobId=job["id"], attemptId=job["attemptId"], state=job["state"],
                units={m: METRICS[m] for m in metrics}, complete=complete, variants=variants,
                comparisons=comparisons, limitations=limitations)
