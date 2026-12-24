"""Train a Stable-Baselines3 policy and evaluate it on a separate SUMO seed."""

import argparse
import json
import sys
from contextlib import redirect_stdout

from stable_baselines3.common.env_checker import check_env

from junctionrl.demand import PROFILES
from junctionrl.experiments.algorithms import REGISTRY
from junctionrl.experiments.policies import MaskedRequests
from junctionrl.experiments.runner import ALGORITHMS
from junctionrl.experiments.traffic import evaluate_model
from junctionrl.gymnasium_env import SingleCrossEnv
from junctionrl.scenarios import DEFAULT_SCENARIO, SCENARIOS
from junctionrl.sumo import MAX_SEED


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--algorithm", choices=ALGORITHMS, default="ppo")
    parser.add_argument("--scenario", choices=SCENARIOS, default=DEFAULT_SCENARIO,
                        help="SUMO road layout (default: single_cross)")
    parser.add_argument("--demand", choices=PROFILES, default="balanced",
                        help="scheduled traffic profile (default: balanced)")
    parser.add_argument("--steps", type=int, default=2048, help="training decisions")
    parser.add_argument("--duration", type=int, default=900, help="seconds per episode")
    parser.add_argument("--eval-seed", type=int, default=1001, help="SUMO demand seed")
    args = parser.parse_args(argv)
    if args.steps < 1 or args.duration < 1:
        parser.error("steps and duration must be positive")
    if not 0 <= args.eval_seed <= MAX_SEED:
        parser.error(f"eval-seed must be between 0 and {MAX_SEED}")

    algorithm = ALGORITHMS[args.algorithm]
    spec = REGISTRY[args.algorithm]
    environment = dict(duration=args.duration, scenario=args.scenario, demand=PROFILES[args.demand])
    with redirect_stdout(sys.stderr):
        training = SingleCrossEnv(**environment)
        try:
            check_env(training)
            if spec.masked:
                training = MaskedRequests(training)
            model = algorithm(spec.policy, training, device="cpu", seed=42, **spec.defaults)
            model.learn(total_timesteps=args.steps)
        finally:
            training.close()

        evaluation = evaluate_model(SingleCrossEnv(**environment), args.eval_seed, model)

    print(json.dumps({
        "algorithm": args.algorithm,
        "scenario": args.scenario,
        "demand": args.demand,
        "training_decisions": model.num_timesteps,
        "training_seed": 42,
        "sumo_seed": evaluation["sumo_seed"],
        "evaluation_seconds": evaluation["evaluation_seconds"],
        "traffic_metrics": evaluation["traffic_metrics"],
    }, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
