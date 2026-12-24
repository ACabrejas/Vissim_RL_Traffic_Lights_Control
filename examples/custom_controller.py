"""Compare a queue threshold controller with longest-queue on matched demand."""

import argparse
import json
import sys
from contextlib import redirect_stdout
from dataclasses import asdict

from junctionrl.control import TwoStageTiming
from junctionrl.experiment import evaluate, longest_queue
from junctionrl.sumo import Observation


def threshold_queue(observation: Observation, *, margin: int = 2) -> int:
    """Request a switch when the opposing queue leads by more than the margin."""
    if type(margin) is not int or margin < 0:
        raise ValueError("margin must be a nonnegative integer")
    active = observation.queues[observation.stage] + observation.queues[observation.stage + 2]
    other_stage = 1 - observation.stage
    other = observation.queues[other_stage] + observation.queues[other_stage + 2]
    return other_stage if other > active + margin else observation.stage


def compare(*, seed: int = 1001, duration: int = 600, margin: int = 2) -> dict:
    """Run baseline and custom policy with identical scenario settings."""
    if type(margin) is not int or margin < 0:
        raise ValueError("margin must be a nonnegative integer")
    timing = TwoStageTiming(maximum_green_s=45)
    baseline = evaluate(longest_queue, seed=seed, duration=duration, timing=timing)
    custom = evaluate(
        lambda observation: threshold_queue(observation, margin=margin),
        seed=seed, duration=duration, timing=timing,
    )
    return {
        "scenario": "SUMO Single Cross Straight",
        "seed": seed,
        "duration_s": duration,
        "demand": "balanced",
        "timing": asdict(timing),
        "custom_margin_vehicles": margin,
        "baseline_longest_queue": baseline,
        "custom_threshold_queue": custom,
        "custom_minus_baseline": {
            key: custom[key] - baseline[key]
            for key in ("arrived", "mean_queue_vehicles", "vehicle_time_loss_s")
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1001)
    parser.add_argument("--duration", type=int, default=600)
    parser.add_argument("--margin", type=int, default=2)
    args = parser.parse_args(argv)
    try:
        with redirect_stdout(sys.stderr):
            result = compare(seed=args.seed, duration=args.duration, margin=args.margin)
    except (ValueError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
