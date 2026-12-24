"""Train centralized PPO on a SUMO corridor and evaluate on held-out traffic seeds."""

import argparse
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

from stable_baselines3 import PPO
from stable_baselines3.common.monitor import Monitor

from junctionrl.corridor import SCENARIOS
from junctionrl.corridor_env import DECISION_INTERVAL_S, REWARD_MODES, CorridorEnv
from junctionrl.demand import PROFILES
from junctionrl.experiments.config import DEFAULTS
from junctionrl.experiments.traffic import evaluate_model
from junctionrl.sumo import MAX_SEED


def evaluate(model, environment, sumo_seed):
    return evaluate_model(CorridorEnv(**environment), sumo_seed, model)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=SCENARIOS, default="pair")
    parser.add_argument("--demand", choices=PROFILES, default="arterial")
    parser.add_argument("--duration", type=int, default=600, help="seconds per episode")
    parser.add_argument("--spacing", type=float, help="junction spacing in metres")
    parser.add_argument("--reward", choices=REWARD_MODES, default="network")
    parser.add_argument("--focus-junction", type=int, default=0, help="local reward junction index, north first")
    parser.add_argument("--steps", type=int, default=2048, help="minimum training decisions")
    parser.add_argument("--train-seed", type=int, default=42, help="learner and training seed generator")
    parser.add_argument("--eval-seed", type=int, action="append", help="repeatable held-out SUMO seed (default 1001)")
    parser.add_argument("--save-model", type=Path, help="optional path for the SB3 model archive")
    args = parser.parse_args(argv)

    evaluation_seeds = args.eval_seed or [1001]
    if args.steps < 1 or args.duration < 1:
        parser.error("steps and duration must be positive")
    if not 0 <= args.train_seed < 2**32:
        parser.error("train-seed must fit in an unsigned 32-bit integer")
    if any(not 0 <= seed <= MAX_SEED for seed in evaluation_seeds):
        parser.error(f"eval-seed must be between 0 and {MAX_SEED}")
    if len(set(evaluation_seeds)) != len(evaluation_seeds):
        parser.error("each eval-seed must occur once")
    if not 0 <= args.focus_junction < SCENARIOS[args.scenario]:
        parser.error("focus-junction must be a zero-based index in the selected scenario")

    environment = dict(
        scenario=args.scenario, demand=args.demand, duration=args.duration, spacing=args.spacing,
        reward_mode=args.reward, focus_junction=args.focus_junction,
    )
    with redirect_stdout(sys.stderr):
        with Monitor(CorridorEnv(**environment, excluded_sumo_seeds=evaluation_seeds)) as training:
            model = PPO("MlpPolicy", training, device="cpu", seed=args.train_seed, **DEFAULTS["ppo"])
            model.learn(total_timesteps=args.steps)

        evaluations = [evaluate(model, environment, seed) for seed in evaluation_seeds]
        if args.save_model is not None:
            model.save(args.save_model)

    print(json.dumps({
        "algorithm": "ppo",
        "scenario": args.scenario,
        "demand": args.demand,
        "duration_s": args.duration,
        "spacing_override_m": args.spacing,
        "reward_mode": args.reward,
        "focus_junction": args.focus_junction,
        "decision_interval_s": DECISION_INTERVAL_S,
        "training_seed": args.train_seed,
        "training_decisions": model.num_timesteps,
        "training_returns": training.get_episode_rewards(),
        "training_episode_lengths": training.get_episode_lengths(),
        "evaluations": evaluations,
    }, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
