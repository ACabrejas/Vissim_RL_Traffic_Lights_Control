"""Contrast recurring queue patterns with a three-second switch delay."""

import json
from math import fsum

from junctionrl.control import discounted_interval
from junctionrl.sumo import SingleCross


def correlation(values, lag):
    """Biased autocorrelation of a demeaned one-second series."""
    if not 0 < lag < len(values):
        raise ValueError("lag must be inside the trace")
    mean = fsum(values) / len(values)
    centered = [x - mean for x in values]
    variance = fsum(x * x for x in centered)
    if not variance:
        return None
    return fsum(x * y for x, y in zip(centered, centered[lag:])) / variance


def rollout(seed, half_cycle=30, delay_at=None):
    """Use amber for the last three seconds of each half cycle."""
    if half_cycle < 12 or half_cycle % 3:
        raise ValueError("half cycle must span at least 12 seconds in multiples of three")
    if delay_at is not None and delay_at not in range(half_cycle - 3, 900, half_cycle):
        raise ValueError("intervention must be at a scheduled switch")
    samples = []
    with SingleCross(seed=seed, duration=900, on_sample=samples.append) as env:
        scheduled = half_cycle - 3
        while True:
            switch = scheduled + (3 if scheduled == delay_at else 0)
            action = env.stage
            if env.time == switch:
                action = 1 - action
                # Return to the original clock at the following change.
                scheduled += half_cycle
            if env.step(action).done:
                return samples


def response(base, delayed, start):
    """Measure changes over 120 s, from the instant of intervention."""
    if base[:start] != delayed[:start]:
        raise ValueError("pre-intervention states differ")
    for a, b in zip(base[start + 6:], delayed[start + 6:], strict=True):
        if (a.stage, a.indication) != (b.stage, b.indication):
            raise ValueError("signal plans did not realign")
    window = slice(start, start + 120)
    differences = [
        sum(b.queues) - sum(a.queues)
        for a, b in zip(base[window], delayed[window], strict=True)
    ]
    if len(differences) != 120:
        raise ValueError("incomplete response window")
    return {
        "switch_s": start,
        "delta_vehicle_seconds_by_30s": [
            sum(differences[i:i + 30]) for i in range(0, 120, 30)
        ],
        "discounted_delta_vehicle_seconds": {
            str(h): round(discounted_interval(differences, half_life_s=h)[0], 6)
            for h in (15, 60, 120)
        },
    }


def study():
    results = []
    for seed in (1001, 1002, 1003):
        base = rollout(seed)
        for cycle, samples in ((60, base), (84, rollout(seed, 42))):
            ns = [s.queues[0] + s.queues[2] for s in samples]
            results.append({
                "seed": seed, "cycle_s": cycle,
                "ns_autocorrelation": {
                    str(lag): round(correlation(ns, lag), 5) for lag in (30, 42, 60, 84)
                },
                "interventions": [
                    response(base, rollout(seed, delay_at=t), t) for t in (267, 447, 717)
                ] if cycle == 60 else [],
            })
    return results


if __name__ == "__main__":
    print(json.dumps(study(), indent=2, allow_nan=False))
