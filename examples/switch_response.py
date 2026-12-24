"""Measure matched axis queue responses to one delayed switch across SUMO layouts."""

import json
from importlib.metadata import version
from statistics import mean

from junctionrl.control import TwoStageTiming
from junctionrl.demand import DemandProfile
from junctionrl.sumo import AXES, SingleCross


SCENARIOS = ("single_cross", "short_blocks", "right_turns", "arterial_lanes")
SEEDS = (2003, 2027, 2053, 2081)
SWITCH_TIMES = (327, 357, 417, 447)
DURATION = 720
HALF_CYCLE = 30
DELAY = 3
WINDOW_ENDS = (30, 60, 120, 180, 240)
BASELINE_WINDOWS = ((180, 300), (600, 720))
TIMING = TwoStageTiming(minimum_green_s=6, extension_s=3, amber_s=3, all_red_s=0)
DEMAND = DemandProfile(((300,),) * 4)


def rollout(scenario, seed, delay_at=None):
    """Replay the reference clock and hold green once if a switch is selected."""
    first_switch = HALF_CYCLE - TIMING.amber_s
    if delay_at is not None and delay_at not in range(first_switch, DURATION - DELAY, HALF_CYCLE):
        raise ValueError("delay must be at a scheduled switch with time to take effect")
    samples = []
    with SingleCross(
        scenario=scenario, seed=seed, duration=DURATION, timing=TIMING,
        demand=DEMAND, on_sample=samples.append,
    ) as env:
        scheduled = first_switch
        while True:
            action = env.stage
            switch = scheduled + (DELAY if scheduled == delay_at else 0)
            if env.time == switch:
                action = 1 - action
                scheduled += HALF_CYCLE
            if env.step(action).done:
                metrics = env.metrics()
                return samples, {key: metrics[key] for key in ("scheduled", "inserted", "arrived")}


def axis_queues(sample):
    north, east, south, west = sample.queues
    return north + south, east + west


def _signal(sample):
    return sample.stage, sample.indication


def response(baseline, delayed, switch_at):
    """Verify delivery of the treatment and measure its paired queue response."""
    end = switch_at + WINDOW_ENDS[-1]
    if switch_at < 0 or len(baseline) != len(delayed) or len(baseline) < end:
        raise ValueError("incomplete paired response window")
    if baseline[:switch_at] != delayed[:switch_at]:
        raise ValueError("pre-intervention samples differ")

    realigned_at = switch_at + DELAY + TIMING.amber_s
    outgoing = baseline[switch_at].stage
    expected_base = [(outgoing, "amber")] * TIMING.amber_s + [(1 - outgoing, "green")] * DELAY
    expected_delay = [(outgoing, "green")] * DELAY + [(outgoing, "amber")] * TIMING.amber_s
    if (list(map(_signal, baseline[switch_at:realigned_at])) != expected_base
            or list(map(_signal, delayed[switch_at:realigned_at])) != expected_delay):
        raise ValueError("signals did not deliver the three-second delay")
    if any(_signal(a) != _signal(b)
           for a, b in zip(baseline[realigned_at:], delayed[realigned_at:], strict=True)):
        raise ValueError("signal plans did not realign")

    differences = []
    for a, b in zip(baseline[switch_at:end], delayed[switch_at:end], strict=True):
        differences.append(tuple(y - x for x, y in zip(axis_queues(a), axis_queues(b), strict=True)))
    last_divergence = max((i for i, delta in enumerate(differences, 1) if any(delta)), default=0)
    windows = []
    for start, stop in zip((0, *WINDOW_ENDS[:-1]), WINDOW_ENDS, strict=True):
        window = differences[start:stop]
        signed = [sum(delta[axis] for delta in window) for axis in range(len(AXES))]
        absolute = [sum(abs(delta[axis]) for delta in window) for axis in range(len(AXES))]
        windows.append({
            "signed_vehicle_seconds_by_axis": dict(zip(AXES, signed, strict=True)),
            "absolute_vehicle_seconds_by_axis": dict(zip(AXES, absolute, strict=True)),
            "net_vehicle_seconds": sum(signed),
            "absolute_vehicle_seconds": sum(absolute),
        })
    return {
        "switch_s": switch_at,
        "extended_axis": AXES[outgoing],
        "last_observed_divergence_s": last_divergence,
        "right_censored": WINDOW_ENDS[-1] - last_divergence < 2 * HALF_CYCLE,
        "windows": windows,
    }


def study():
    layouts = {}
    for scenario in SCENARIOS:
        baselines, pairs = [], []
        for seed in SEEDS:
            baseline, baseline_counts = rollout(scenario, seed)
            baselines.append({
                "seed": seed,
                **baseline_counts,
                "mean_baseline_queue_by_axis": [
                    {
                        name: round(mean(axis_queues(s)[axis] for s in baseline[start:stop]), 4)
                        for axis, name in enumerate(AXES)
                    }
                    for start, stop in BASELINE_WINDOWS
                ],
            })
            for switch_at in SWITCH_TIMES:
                delayed, delayed_counts = rollout(scenario, seed, delay_at=switch_at)
                if baseline_counts["scheduled"] != delayed_counts["scheduled"]:
                    raise ValueError("paired runs did not schedule the same number of departures")
                pairs.append({
                    "seed": seed,
                    **response(baseline, delayed, switch_at),
                    **delayed_counts,
                })
        layouts[scenario] = {"baselines": baselines, "paired_responses": pairs}
    return {
        "sumo_version": version("eclipse-sumo"),
        "episode_duration_s": DURATION,
        "hourly_rates_by_approach": DEMAND.hourly_rates_by_approach,
        "cycle_s": 2 * HALF_CYCLE,
        "amber_s": TIMING.amber_s,
        "delay_s": DELAY,
        "seeds": SEEDS,
        "switch_times_s": SWITCH_TIMES,
        "response_window_end_s": WINDOW_ENDS,
        "baseline_window_endpoints_s": [(start + 1, stop) for start, stop in BASELINE_WINDOWS],
        "layouts": layouts,
    }


if __name__ == "__main__":
    print(json.dumps(study(), indent=2, allow_nan=False))
