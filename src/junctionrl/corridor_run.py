"""Run matched SUMO corridor examples and optionally retain one-second traces."""

from __future__ import annotations

import argparse
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path
from time import perf_counter

from .corridor import SCENARIOS, Corridor, mean_rates
from .demand import PROFILES, DemandProfile
from .plans import POLICIES, Plan, SignalBank


def run(policy, *, scenario="pair", demand="arterial", seed=1001, duration=600,
        spacing=None, offsets=None, trace=False, model=None, composition='cars', pedestrians=0):
    """Run one policy on a fresh set of seeded departures. Times label interval ends."""
    learned = policy == "ppo"
    if learned != (model is not None):
        raise ValueError("Supply a trained model only for ppo.")
    if offsets is not None and policy != "coordinated":
        raise ValueError("Offsets require the coordinated plan.")
    if learned:
        from .corridor_env import DECISION_INTERVAL_S, corridor_observation

    with Corridor(scenario=scenario, demand=demand, seed=seed, duration=duration,
                  spacing=spacing, composition=composition, pedestrians=pedestrians) as sim:
        if learned:
            bank = SignalBank(sim.count)
        else:
            plan = Plan(policy, sim.count, sim.spacing, rates=mean_rates(scenario, demand),
                        offsets=offsets)
        samples = []
        controller_s = 0.0
        requests = None

        def next_signals():
            nonlocal controller_s, requests
            start = perf_counter()
            if learned:
                if requests is None or sim.time % DECISION_INTERVAL_S == 0:
                    requests, _ = model.predict(corridor_observation(sim, bank), deterministic=True)
                signals = bank.step(requests)
            else:
                signals = plan.step(sim.queues, sim.downstream)
            controller_s += perf_counter() - start
            return signals

        for _ in range(duration):
            sim.advance(next_signals)
            if trace:
                samples.append({
                    "signals": sim._indications, "queues": [sum(q) for q in sim.queues],
                    "positions": sim.positions(),
                })
        result = {
            "scenario": scenario, "spacing_m": sim.spacing,
            "demand": demand.hourly_rates_by_approach if isinstance(demand, DemandProfile) else demand,
            "seed": seed, "duration_s": duration, "policy": policy,
            "offsets_s": None if learned else plan.offsets,
            "greens_s": None if learned else plan.green_lengths,
            "metrics": sim.metrics(), "controller_wall_s": controller_s,
        }
        if trace:
            result.update(stop_lines_m=sim.stop_lines, samples=samples)
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(prog="junctionrl-corridor", description=__doc__)
    parser.add_argument("--scenario", choices=SCENARIOS, default="pair")
    parser.add_argument("--demand", choices=PROFILES, default="arterial")
    parser.add_argument("--seeds", nargs="+", type=int, default=[1001])
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--spacing", type=float, help="Distance between signal centres in metres")
    parser.add_argument("--policies", nargs="+", choices=POLICIES, default=POLICIES)
    parser.add_argument("--offsets", nargs="+", type=int, help="Coordinated green starts in seconds")
    parser.add_argument("--model", type=Path, help="Also evaluate a trusted local PPO checkpoint")
    parser.add_argument("--trace", action="store_true", help="Save second-by-second plot data")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if len(set(args.seeds)) != len(args.seeds) or len(set(args.policies)) != len(args.policies):
        parser.error("Each seed and policy must occur once.")
    if args.offsets and "coordinated" not in args.policies:
        parser.error("--offsets requires the coordinated policy.")
    with redirect_stdout(sys.stderr):
        model = None
        policies = list(args.policies)
        if args.model:
            from stable_baselines3 import PPO

            model = PPO.load(args.model, device="cpu")
            policies.append("ppo")
        records = [
            run(policy, scenario=args.scenario, demand=args.demand, seed=seed,
                duration=args.seconds, spacing=args.spacing, trace=args.trace,
                offsets=args.offsets if policy == "coordinated" else None,
                model=model if policy == "ppo" else None)
            for seed in args.seeds for policy in policies
        ]
    output = json.dumps({"schema": 1, "runs": records}, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(output + "\n", encoding="utf-8")
    else:
        print(output)


if __name__ == "__main__":
    main()
