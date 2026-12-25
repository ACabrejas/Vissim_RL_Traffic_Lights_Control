"""Frozen and traffic-responsive reference controllers on the junction stage clock."""

from hashlib import sha256
from json import dumps
from math import fsum, isclose
from re import fullmatch
from xml.etree import ElementTree as ET

from .junctions import JUNCTIONS


REFERENCE_IDS = ("webster", "detector_actuated", "max_pressure")
TEMPE_SCENARIO = "tempe_i744"


def _fields(value, expected, label):
    if not isinstance(value, dict) or value.keys() != expected:
        raise ValueError(f"{label} requires {', '.join(sorted(expected))}")


def reference_stage_order(environment):
    """Return the effective cyclic order in original scenario stage indices."""
    if environment["scenario"] == TEMPE_SCENARIO:
        from .tempe_i744 import CYCLE

        cycle = CYCLE
    else:
        cycle = JUNCTIONS[environment["scenario"]].cycle
    return tuple(environment.get("stage_indices", cycle))


def webster_plan_sha256(environment, green_s):
    """Digest the effective executable plan with its original scenario stage indices."""
    from .experiments.config import junction_timing

    timing = junction_timing(environment)
    plan = dict(schema_version=1, scenario=environment["scenario"], stages=reference_stage_order(environment),
                green_s=list(green_s), amber_s=timing.amber_s, all_red_s=timing.all_red_s)
    return sha256(dumps(plan, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _digest(value):
    return isinstance(value, str) and fullmatch(r"[a-f0-9]{64}", value) is not None


def _webster(settings, environment, timing):
    _fields(settings, {"green_s", "cycle_s", "plan_sha256", "source"}, "webster")
    greens = settings["green_s"]
    if (not isinstance(greens, list) or len(greens) != len(reference_stage_order(environment))
            or any(type(green) is not int or not timing.minimum_green_s <= green <= timing.maximum_green_s
                   for green in greens)):
        raise ValueError("webster.green_s must contain one integer per cyclic stage within the green bounds")
    cycle = sum(greens) + len(greens) * (timing.amber_s + timing.all_red_s)
    if type(settings["cycle_s"]) is not int or settings["cycle_s"] != cycle:
        raise ValueError("webster.cycle_s must equal the sum of all greens and clearances")
    if settings["plan_sha256"] != webster_plan_sha256(environment, greens):
        raise ValueError("webster.plan_sha256 does not match the effective plan")
    source = settings["source"]
    _fields(source, {"tool_revision", "calibration_routes_sha256"}, "webster.source")
    revision = source["tool_revision"]
    if not isinstance(revision, str) or not revision.strip() or not _digest(source["calibration_routes_sha256"]):
        raise ValueError("webster.source requires the upstream tool revision and calibration route SHA-256")
    return dict(settings, green_s=list(greens), source=dict(source))


def freeze_webster_plan(program, environment, network, *, tool_revision, calibration_routes_sha256):
    """Freeze the single TLS program emitted by SUMO tlsCycleAdaptation.py.

    Accept only the checked cyclic states and the clearance durations that the
    stage clock can execute. Take the calibration digest from the actual input
    file supplied to the upstream tool.
    """
    from .experiments.config import junction_timing

    timing = junction_timing(environment)
    programs = ET.parse(program).getroot().findall("tlLogic")
    if (len(programs) != 1 or programs[0].get("id") != network.tls or programs[0].get("type") != "static"
            or programs[0].get("offset", "0") != "0"):
        raise ValueError("Webster output must contain one zero-offset static program for the controlled junction")
    phases = programs[0].findall("phase")
    order = reference_stage_order(environment)
    count = 2 + int(bool(timing.all_red_s))
    if len(phases) != count * len(order):
        raise ValueError("Webster output does not contain one green and clearance per cyclic stage")
    greens = []
    for i, stage in enumerate(order):
        green = network.greens[stage]
        group = phases[i * count:(i + 1) * count]
        expected = [green, green.replace("G", "y")]
        clearance = [timing.amber_s]
        if timing.all_red_s:
            expected.append("r" * len(green))
            clearance.append(timing.all_red_s)
        try:
            durations = [int(phase.get("duration", "")) for phase in group]
        except ValueError as exc:
            raise ValueError("Webster phases require integer durations") from exc
        if ([phase.get("state") for phase in group] != expected or durations[1:] != clearance
                or any("next" in phase.attrib for phase in group)):
            raise ValueError("Webster output does not match the checked stages and clearances")
        greens.append(durations[0])
    settings = dict(green_s=greens, cycle_s=sum(greens) + len(greens) * (timing.amber_s + timing.all_red_s),
                    plan_sha256=webster_plan_sha256(environment, greens),
                    source=dict(tool_revision=tool_revision, calibration_routes_sha256=calibration_routes_sha256))
    return normalize_reference_controllers({"webster": settings}, environment)["webster"]


def _actuated(settings, timing):
    _fields(settings, {"gap_s", "detector_distance_m"}, "detector_actuated")
    gap, distance = settings["gap_s"], settings["detector_distance_m"]
    if type(gap) is not int or not 1 <= gap <= timing.maximum_green_s:
        raise ValueError("detector_actuated.gap_s must be an integer within the maximum green")
    if type(distance) not in (int, float) or not 0 < distance < float("inf"):
        raise ValueError("detector_actuated.detector_distance_m must be positive and finite")
    return dict(settings)


def controlled_lane_pairs(scenario):
    """Return allowed vehicle connections using the checked scenario geometry."""
    if scenario == TEMPE_SCENARIO:
        from .tempe_i744 import controlled_links

        return {(link.incoming_lane, link.outgoing_lane) for link in controlled_links()}
    return {(f"i{arm.name}_{a}", f"o{move.destination}_{b}")
            for arm in JUNCTIONS[scenario].approaches for move in arm.movements for a, b in move.lanes}


def _pressure(settings, scenario):
    _fields(settings, {"movements"}, "max_pressure")
    movements = settings["movements"]
    expected = controlled_lane_pairs(scenario)
    if not isinstance(movements, list) or len(movements) != len(expected):
        raise ValueError("max_pressure.movements must cover every controlled lane pair exactly once")
    ratios = {}
    for movement in movements:
        _fields(movement, {"incoming_lane", "outgoing_lane", "turn_ratio", "service_weight"}, "max_pressure movement")
        incoming, outgoing = movement["incoming_lane"], movement["outgoing_lane"]
        if not isinstance(incoming, str) or not isinstance(outgoing, str) or (incoming, outgoing) not in expected:
            raise ValueError("max_pressure movements must be distinct controlled lane pairs")
        expected.remove((incoming, outgoing))
        ratio, weight = movement["turn_ratio"], movement["service_weight"]
        if type(ratio) not in (int, float) or type(weight) not in (int, float) or not (0 <= ratio <= 1 and 0 < weight <= 1):
            raise ValueError("max_pressure requires turn ratios in [0, 1] and service weights in (0, 1] vehicles/second")
        ratios.setdefault(incoming, []).append(ratio)
    if any(not isclose(fsum(values), 1, rel_tol=0, abs_tol=1e-9) for values in ratios.values()):
        raise ValueError("max_pressure turn ratios from each incoming lane must sum to one")
    return {"movements": [dict(movement) for movement in sorted(
        movements, key=lambda row: (row["incoming_lane"], row["outgoing_lane"]))]}


def normalize_reference_controllers(entries, environment):
    """Validate opt-in settings without simulator or package-extra dependencies."""
    from .experiments.config import junction_timing

    if not isinstance(entries, dict) or set(entries) - set(REFERENCE_IDS):
        raise ValueError("reference_controllers accepts webster, detector_actuated and max_pressure")
    if not entries:
        return {}
    if environment["kind"] != "junction" or environment.get("pedestrians", 0) or environment.get("decision_s", 3) != 1:
        raise ValueError("reference_controllers requires a vehicle-only junction with decision_s=1")
    timing = junction_timing(environment)
    if timing.maximum_green_s is None:
        raise ValueError("reference_controllers requires a finite maximum green")
    validators = {
        "webster": lambda settings: _webster(settings, environment, timing),
        "detector_actuated": lambda settings: _actuated(settings, timing),
        "max_pressure": lambda settings: _pressure(settings, environment["scenario"]),
    }
    return {name: validators[name](entries[name]) for name in REFERENCE_IDS if name in entries}


def cyclic_next(stage, cycle):
    return cycle[(cycle.index(stage) + 1) % len(cycle)]


def webster_request(clock, cycle, greens):
    target = clock.target_stage
    if clock.clearance_left_s or clock.green_age_s < greens[cycle.index(target)]:
        return target
    return cyclic_next(target, cycle)


def actuated_request(clock, cycle, gap_s, absent_s):
    target = clock.target_stage
    if clock.clearance_left_s or clock.green_age_s < clock.timing.minimum_green_s:
        return target, None
    if clock.green_age_s >= clock.timing.maximum_green_s:
        return cyclic_next(target, cycle), "max_out"
    if absent_s >= gap_s:
        return cyclic_next(target, cycle), "gap_out"
    return target, None


def pressure_request(clock, links, greens, upstream, downstream):
    """Score feasible stages with weighted upstream movement and receiving-lane queues."""
    feasible = clock.constraints()["feasible_stages"]
    if len(feasible) == 1:
        return feasible[0]
    scores = {stage: fsum(weight * (ratio * upstream[incoming] - downstream[outgoing])
                          for (incoming, outgoing, ratio, weight), state in zip(links, greens[stage], strict=True)
                          if state == "G") for stage in feasible}
    best = max(scores.values())
    tied = [stage for stage in feasible if isclose(scores[stage], best, rel_tol=0, abs_tol=1e-12)]
    return clock.target_stage if clock.target_stage in tied else tied[0]
