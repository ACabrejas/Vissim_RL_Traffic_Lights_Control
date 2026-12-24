"""Watch a fixed controller or a trusted local experiment checkpoint in SUMO."""

import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys


_SPEED_MS = {"slow": 350, "normal": 100, "fast": 25, "unlimited": 0}


def _settings(args, parser):
    from .experiments.config import normalize_environment, scenario_kind
    from .sumo import MAX_SEED

    policy = args.policy or ("learned" if args.run else "fixed")
    config = None
    if args.run:
        if args.scenario or args.demand or args.composition or args.pedestrians is not None:
            parser.error("--run uses the scenario and demand recorded by the experiment")
        from .experiments.storage import manifest

        config = manifest(args.run)["config"]
        environment = dict(config["environment"])
    else:
        scenario = args.scenario or "protected_cross"
        environment = {
            "scenario": scenario, "kind": scenario_kind(scenario), "duration_s": 300,
        }
        for name in ("demand", "composition", "pedestrians"):
            value = getattr(args, name)
            if value is not None:
                environment[name] = value
        environment = normalize_environment(environment)
    if policy == "learned" and config is None:
        parser.error("Learned playback requires --run")
    if policy == "fixed" and (args.policy_seed is not None or args.checkpoint != "latest"):
        parser.error("--policy-seed and --checkpoint apply to learned playback")
    if args.duration is not None:
        if args.duration < 1:
            parser.error("--duration must be a positive integer")
        environment["duration_s"] = args.duration
    seed = args.seed
    if seed is None:
        seed = config["evaluation"]["traffic_seeds"][0] if config else 1001
    if not 0 <= seed <= MAX_SEED:
        parser.error(f"--seed must be between 0 and {MAX_SEED}")
    return policy, config, environment, seed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", choices=("fixed", "learned"), help="fixed by default, learned with --run")
    parser.add_argument("--run", type=Path, help="experiment directory with checkpoints you trust")
    parser.add_argument("--policy-seed", type=int, help="learner seed in the run")
    parser.add_argument("--checkpoint", default="latest", help="checkpoint directory name or latest")
    parser.add_argument("--scenario", help="SUMO layout for fixed playback without a run")
    parser.add_argument("--demand", help="demand profile for fixed playback without a run")
    parser.add_argument("--pedestrians", type=int, help="persons per hour per junction")
    parser.add_argument("--composition", help="cars, mixed_urban, bus_corridor or freight")
    parser.add_argument("--duration", type=int, help="override episode duration in simulated seconds")
    parser.add_argument("--seed", type=int, help="SUMO traffic seed")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--gui", action="store_true", help="open a visible SUMO GUI via TraCI")
    mode.add_argument("--headless", action="store_true", help="use the default headless backend")
    parser.add_argument("--speed", choices=_SPEED_MS, default="normal", help="initial GUI playback speed")
    args = parser.parse_args(argv)

    try:
        policy, config, environment, seed = _settings(args, parser)
        from .experiments.traffic import baseline_metrics, learned_metrics
        from .sumo import _PLAYBACK_DELAY_MS

        token = _PLAYBACK_DELAY_MS.set(_SPEED_MS[args.speed] if args.gui else None)
        result = {
            "policy": policy, "scenario": environment["scenario"], "sumo_seed": seed,
            "duration_s": environment["duration_s"], "gui": args.gui,
        }
        try:
            with redirect_stdout(sys.stderr):
                if policy == "fixed":
                    metrics = baseline_metrics(environment, seed, "fixed")
                else:
                    from .experiments.storage import select_checkpoint
                    path, policy_seed = select_checkpoint(args.run, config, args.policy_seed, args.checkpoint)
                    from .experiments.runner import ALGORITHMS

                    algorithm = config["algorithm"]["name"]
                    model = ALGORITHMS[algorithm].load(path / "model.zip", device="cpu")
                    metrics = learned_metrics(environment, seed, model)
                    result.update(algorithm=algorithm, checkpoint=path.name, policy_seed=policy_seed)
        finally:
            _PLAYBACK_DELAY_MS.reset(token)
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    except ModuleNotFoundError as error:
        if error.name in {"gymnasium", "numpy", "stable_baselines3", "torch", "yaml", "tensorboard"}:
            parser.error("Install junctionrl[gymnasium] for fixed playback or junctionrl[experiment] for checkpoints")
        raise
    result["traffic_metrics"] = metrics
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
