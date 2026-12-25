"""Validate experiment measurements without opening models or starting SUMO."""

import re

from ..traffic_accounting import admission_counts
from .storage import validate_measurements


def accounting(metrics):
    """Derive coverage metrics from known vehicle counts without changing the input."""
    if not isinstance(metrics, dict):
        raise ValueError("Expected a traffic measurement")
    fields = ("scheduled", "inserted", "arrived")
    scheduled, inserted, arrived = (metrics.get(field) for field in fields)
    supplied = [metrics[field] for field in fields if field in metrics]
    if len(supplied) == len(fields):
        derived = admission_counts(scheduled, inserted, arrived)
        for field in fields:
            del derived[field]
    else:
        if (any(type(count) is not int or count < 0 for count in supplied)
                or supplied != sorted(supplied, reverse=True)):
            raise ValueError("Vehicle counts must be integers with 0 <= arrived <= inserted <= scheduled.")
        derived = dict(
            not_inserted=scheduled - inserted if scheduled is not None and inserted is not None else None,
            inserted_without_arrival=inserted - arrived if inserted is not None and arrived is not None else None,
            scheduled_without_arrival=scheduled - arrived if scheduled is not None and arrived is not None else None,
            admission_fraction=inserted / scheduled if scheduled and inserted is not None else None,
            completion_fraction=arrived / scheduled if scheduled and arrived is not None else None,
        )
    for field, expected in derived.items():
        if field in metrics:
            value = metrics[field]
            types = (int, float) if field.endswith("_fraction") else (int,)
            if value != expected or (expected is not None and type(value) not in types):
                raise ValueError(f"Traffic measurement {field} disagrees with vehicle counts")
    return derived


def _seeds(values, label):
    if (not isinstance(values, list) or not values
            or any(type(value) is not int or value < 0 for value in values)
            or len(set(values)) != len(values)):
        raise ValueError(f"Invalid {label} seeds in run manifest")
    return set(values)


def _checkpoint_episode(name):
    match = re.fullmatch(r"episode-([0-9]+)-[a-f0-9]+", name) if isinstance(name, str) else None
    if match is None or int(match[1]) < 1:
        raise ValueError("Invalid validation checkpoint name")
    return int(match[1])


def validate_checkpoint_rows(manifest, validation, retained=None, *, decisions=None):
    """Return whether rows cover an authoritative inventory, or raise on a mismatch.

    ``retained`` maps integer learner seeds to checkpoint names and episode counts.
    ``decisions`` optionally supplies committed decision counts in the same shape.
    Without an inventory, the observed checkpoint groups and each advertised final
    checkpoint must still cover all validation draws. An absent historic checkpoint
    cannot be detected. Missing route digests are allowed consistently per draw.
    """
    try:
        config = manifest["config"]
        learners = _seeds(config["training"]["policy_seeds"], "learner")
        draws = _seeds(config["validation"]["traffic_seeds"], "validation traffic")
    except (KeyError, TypeError) as error:
        raise ValueError("Missing learner or validation traffic seeds in run manifest") from error

    if (not isinstance(validation, dict) or validation.get("phase") != "validation"
            or type(validation.get("schema_version", 1)) is not int or validation.get("schema_version", 1) != 1):
        raise ValueError("Unexpected checkpoint validation format or phase")
    latest = validation.get("checkpoints")
    if not isinstance(latest, dict) or latest.keys() != {str(seed) for seed in learners}:
        raise ValueError("Unexpected learner coverage in checkpoint validation")
    latest_episodes = {seed: _checkpoint_episode(latest[str(seed)]) for seed in learners}
    pairs = validation.get("pairs")
    if not isinstance(pairs, list) or not pairs:
        raise ValueError("Missing checkpoint validation measurements")

    checkpoints = {seed: {} for seed in learners}
    demand = {}
    for row in pairs:
        if not isinstance(row, dict):
            raise ValueError("Invalid checkpoint validation measurement")
        learner, draw = row.get("policy_seed"), row.get("traffic_seed")
        if type(learner) is not int or learner not in learners or type(draw) is not int or draw not in draws:
            raise ValueError("Unexpected learner or traffic seed in checkpoint validation")
        name = row.get("checkpoint")
        episode, count = row.get("completed_episodes"), row.get("decisions")
        if (type(episode) is not int or episode != _checkpoint_episode(name)
                or episode > latest_episodes[learner] or type(count) is not int or count < episode):
            raise ValueError(f"Invalid checkpoint episode or decisions for learner {learner}")
        saved_episode, saved_count, seen = checkpoints[learner].setdefault(name, (episode, count, set()))
        if (episode, count) != (saved_episode, saved_count) or draw in seen:
            raise ValueError(f"Duplicate or inconsistent validation measurement for learner {learner}, {name}")
        seen.add(draw)

        metrics = row.get("metrics")
        accounting(metrics)
        scheduled, route = metrics.get("scheduled"), metrics.get("routes_sha256")
        if scheduled is None or (route is not None and (
                not isinstance(route, str) or re.fullmatch(r"[a-f0-9]{64}", route) is None)):
            raise ValueError(f"Invalid scheduled demand or route digest for validation traffic seed {draw}")
        if demand.setdefault(draw, (scheduled, route)) != (scheduled, route):
            raise ValueError(f"Different scheduled demand or routes for validation traffic seed {draw}")

    for learner, history in checkpoints.items():
        if latest[str(learner)] not in history or any(seen != draws for _, _, seen in history.values()):
            raise ValueError(f"Incomplete checkpoint validation coverage for learner {learner}")
        ordered = sorted((episode, count) for episode, count, _ in history.values())
        if any(ep >= next_ep or count >= next_count
               for (ep, count), (next_ep, next_count) in zip(ordered, ordered[1:])):
            raise ValueError(f"Inconsistent checkpoint history for learner {learner}")

    if retained is not None:
        _check_inventory(retained, checkpoints, metadata=0, require_complete=True)
    if decisions is not None:
        _check_inventory(decisions, checkpoints, metadata=1, require_complete=False)
    return retained is not None


def _check_inventory(inventory, checkpoints, *, metadata, require_complete):
    label = "retained checkpoints" if metadata == 0 else "committed decisions"
    if (not isinstance(inventory, dict)
            or any(type(seed) is not int or seed not in checkpoints for seed in inventory)
            or (require_complete and inventory.keys() != checkpoints.keys())):
        raise ValueError(f"Unexpected learner coverage in {label}")
    for seed, expected in inventory.items():
        observed = checkpoints[seed]
        if (not isinstance(expected, dict) or not expected or not expected.keys() <= observed.keys()
                or (require_complete and expected.keys() != observed.keys())
                or any(type(value) is not int or observed[name][metadata] != value for name, value in expected.items())):
            raise ValueError(f"Validation rows disagree with {label} for learner {seed}")


def validate_final_scores(config, validation, checkpoints, scores=()):
    """Reconcile each checkpoint's traffic and the final checkpoint's metrics."""
    validate_measurements(config, "validation", validation)
    if validation["checkpoints"] != checkpoints:
        raise ValueError("Final validation and evaluation used different checkpoints")
    draws = {}
    for pair in validation["pairs"]:
        for seed, metrics in pair["policies"].items():
            accounting(metrics)
            draws[int(seed), pair["traffic_seed"]] = metrics
    for row in scores:
        seed, metrics = row["policy_seed"], row["metrics"]
        expected = draws[seed, row["traffic_seed"]]
        if any(metrics.get(key) != expected.get(key) for key in ("scheduled", "routes_sha256")):
            raise ValueError("Checkpoint and final validation traffic differ")
        if row["checkpoint"] == checkpoints[str(seed)] and metrics != expected:
            raise ValueError("Final checkpoint scores disagree with validation measurements")
