"""Compare fixed timing and queue-responsive control on matched SUMO demand."""

import argparse
import json
import sys
from contextlib import redirect_stdout
from dataclasses import asdict
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .control import TwoStageTiming
from .demand import DEMAND, PROFILES, DemandProfile
from .scenarios import DEFAULT_SCENARIO, SCENARIOS, get_scenario
from .sumo import MAX_SEED, Observation, SingleCross


def longest_queue(observation: Observation) -> int:
    """Serve the busier axis and keep the active green on ties."""
    north, east, south, west = observation.queues
    difference = north + south - east - west
    if difference == 0:
        return observation.stage
    return 0 if difference > 0 else 1


def actuated(observation: Observation) -> int:
    """Yield to opposing demand when the active queue clears.

    After 15 seconds of green, a larger opposing queue also calls for a
    changeover. This gives the active queue time to discharge before paying
    clearance again. Configure maximum_green_s in the timing to guarantee
    service to both axes even when one queue stays larger.
    """
    stage = observation.stage
    active = observation.queues[stage] + observation.queues[stage + 2]
    opposing_stage = 1 - stage
    opposing = observation.queues[opposing_stage] + observation.queues[opposing_stage + 2]
    if opposing and (active == 0 or (observation.green_age_s >= 15 and opposing > active)):
        return opposing_stage
    return stage


def evaluate(
    policy, *, seed: int, duration: int, timing: TwoStageTiming = TwoStageTiming(),
    demand: DemandProfile = PROFILES["balanced"], detailed: bool = False,
    scenario: str = DEFAULT_SCENARIO, composition='cars', pedestrians=0,
):
    """Run a callable observation -> action, or pass None for fixed timing."""
    with SingleCross(seed=seed, duration=duration, timing=timing, demand=demand, scenario=scenario,
                     composition=composition, pedestrians=pedestrians) as env:
        while True:
            if policy is None:
                step = env.fixed_step()
            else:
                step = env.step(policy(env.observe()))
            if step.done:
                return env.metrics(detailed=detailed)


def compare(
    *, evaluation_seeds=(1001, 1002, 1003), evaluation_duration=3600,
    scenario: str = DEFAULT_SCENARIO, demand: str = "balanced",
):
    """Compare fixed timing with longest queue on the same layout and demand."""
    layout = get_scenario(scenario)
    if not isinstance(demand, str) or demand not in PROFILES:
        raise ValueError(f"demand must be one of {', '.join(PROFILES)}")
    seeds = tuple(evaluation_seeds)
    if not seeds or len(set(seeds)) != len(seeds):
        raise ValueError("Provide one or more distinct evaluation seeds.")
    if any(type(seed) is not int or not 0 <= seed <= MAX_SEED for seed in seeds):
        raise ValueError(f"Seeds must be integers between 0 and {MAX_SEED}.")
    if type(evaluation_duration) is not int or evaluation_duration < 1:
        raise ValueError("Duration must be a positive number of seconds.")

    try:
        sumo_version = version("eclipse-sumo")
    except PackageNotFoundError:
        sumo_version = None

    timing = TwoStageTiming()
    pairs = []
    for seed in seeds:
        settings = dict(seed=seed, duration=evaluation_duration, timing=timing,
                        scenario=scenario, demand=PROFILES[demand])
        fixed = evaluate(None, **settings)
        responsive = evaluate(longest_queue, **settings)
        pairs.append({"evaluation_seed": seed, "fixed_time": fixed, "longest_queue": responsive})
    # Keep the published single-cross reference byte-for-byte reproducible.
    reference = scenario == DEFAULT_SCENARIO and demand == "balanced"
    rates = PROFILES[demand].hourly_rates_by_approach
    inputs = (
        {"hourly_rate_per_approach": list(DEMAND)} if reference else
        {"profile": demand, "hourly_rates_by_approach": {k: list(v) for k, v in rates.items()}}
    )
    result = {
        "schema_version": 2 if reference else 3,
        "scenario": "SUMO Single Cross Straight" if reference else scenario,
        "sumo": {"eclipse_sumo_package_version": sumo_version, "time_to_teleport_s": -1},
        "demand": {
            **inputs,
            "arrivals": "independent Bernoulli trials by approach and second in equal time bins",
        },
        "timing": {key: value for key, value in asdict(timing).items() if value is not None},
        "evaluation_duration_s": evaluation_duration,
        "pairs": pairs,
    }
    if not reference:
        result["layout"] = {
            "network_filename": layout.network_filename,
            "arm_length_m": layout.arm_length_m,
            "lanes_per_approach_nesw": list(layout.lanes_per_approach),
            "right_turn_share": layout.right_turn_share,
        }
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(prog="junctionrl-compare", description=__doc__)
    parser.add_argument("--scenario", choices=SCENARIOS, default=DEFAULT_SCENARIO,
                        help="SUMO road layout (default: single_cross)")
    parser.add_argument("--demand", choices=PROFILES, default="balanced",
                        help="scheduled traffic profile (default: balanced)")
    parser.add_argument("--eval-seeds", type=int, nargs="+", default=(1001, 1002, 1003))
    parser.add_argument("--eval-seconds", type=int, default=3600)
    parser.add_argument("--output", type=Path, help="write JSON here instead of stdout")
    args = parser.parse_args(argv)
    try:
        with redirect_stdout(sys.stderr):
            result = compare(evaluation_seeds=args.eval_seeds, evaluation_duration=args.eval_seconds,
                             scenario=args.scenario, demand=args.demand)
    except (ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    payload = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.output is None:
        sys.stdout.write(payload)
    else:
        args.output.write_text(payload, encoding="utf-8")


if __name__ == "__main__":
    main()
