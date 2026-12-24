"""Compare queue visibility on matched traffic with one longest-queue controller."""

import argparse
import json
import sys
from contextlib import redirect_stdout
from dataclasses import asdict

from junctionrl.control import TwoStageTiming
from junctionrl.demand import PROFILES
from junctionrl.experiment import evaluate, longest_queue
from junctionrl.observations import with_queue_cap


def compare(*, seed: int = 1001, duration: int = 600, cap: int = 3,
            demand: str = "near_saturation") -> dict:
    """Hold scenario, timing and policy fixed while changing reported counts."""
    if type(cap) is not int or cap < 2:
        raise ValueError("The capped count must allow at least two vehicles to differ from binary")
    if demand not in PROFILES:
        raise ValueError(f"Unknown demand profile {demand!r}")
    timing = TwoStageTiming(maximum_green_s=45)
    policies = {
        "full_count": longest_queue,
        "capped_count": with_queue_cap(longest_queue, cap=cap),
        "binary_queue": with_queue_cap(longest_queue, cap=1),
    }
    return {
        "scenario": "SUMO Single Cross Straight",
        "controller": "longest_queue",
        "seed": seed,
        "duration_s": duration,
        "demand": demand,
        "timing": asdict(timing),
        "queue_cap_vehicles_per_approach": cap,
        "results": {
            name: evaluate(policy, seed=seed, duration=duration, timing=timing,
                           demand=PROFILES[demand], detailed=True)
            for name, policy in policies.items()
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1001)
    parser.add_argument("--duration", type=int, default=600, help="simulated seconds")
    parser.add_argument("--cap", type=int, default=3, help="reported vehicles per approach")
    parser.add_argument("--demand", choices=PROFILES, default="near_saturation")
    args = parser.parse_args(argv)
    try:
        with redirect_stdout(sys.stderr):
            result = compare(seed=args.seed, duration=args.duration, cap=args.cap, demand=args.demand)
    except (ValueError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
