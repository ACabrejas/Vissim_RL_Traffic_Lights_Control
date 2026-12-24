"""Estimate returns observed under the controller that collected a dataset."""

import argparse
from collections import defaultdict
from itertools import islice
import json
from math import isfinite
from pathlib import Path

from junctionrl.offline import OfflineData, signal_seconds


def observed_values(data, *, max_episodes=100, gamma_per_second=0.99):
    """Group full recorded returns by initial observation and requested action."""
    if type(max_episodes) is not int or max_episodes < 1:
        raise ValueError("max_episodes must be a positive integer")
    if not isfinite(gamma_per_second) or not 0 <= gamma_per_second <= 1:
        raise ValueError("gamma_per_second must be between zero and one")
    totals = defaultdict(lambda: [0.0, 0])
    complete = (
        episode for episode in data.episodes()
        if episode.header["branch"] is None and episode.rows[0]["time_s"] == 0
        and episode.rows[-1]["terminated"] and not episode.rows[-1]["truncated"]
    )
    for episode in islice(complete, max_episodes):
        value = 0.0
        for row in reversed(episode.rows):
            value = row["reward"] + gamma_per_second ** row["duration_s"] * value
        first = episode.rows[0]
        context = {
            "scenario": episode.metadata.get("scenario"),
            "controller": episode.metadata.get("controller"),
            "reward": episode.metadata.get("reward"),
        }
        for field in ("reward_parameters", "interval_reward", "scale", "discount_horizon_s"):
            if field in episode.metadata:
                context[field] = episode.metadata[field]
        group = json.dumps([context, first["observation"], first["action"]], sort_keys=True)
        totals[group][0] += value
        totals[group][1] += 1
    return [
        {"context": context, "observation": observation, "action": action,
         "samples": count, "observed_mean_return": total / count}
        for group, (total, count) in sorted(totals.items())
        for context, observation, action in (json.loads(group),)
    ]


def collect_example(directory, *, max_episodes=2, gamma_per_second=0.99):
    """Collect two short episodes and examine their measurements offline."""
    from junctionrl.collection import collect

    collected = collect(directory, scenario="protected_cross", duration=30, episodes=2,
                        seed=72, controller="queue", profile="research")
    data = OfflineData([directory])
    episode = next(data.episodes())
    timeline = tuple(signal_seconds(episode))
    alternative_rewards = [
        row["reward"] for row in data.transitions(
            families=[episode.header["family"]], reward="queue_mean",
        )
    ]
    return {
        "collected": collected, "episode": episode.header["episode_id"],
        "signal_timeline": timeline, "queue_mean_rewards": alternative_rewards,
        "coverage": data.coverage(),
        "observed_values": observed_values(
            data, max_episodes=max_episodes, gamma_per_second=gamma_per_second,
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("datasets", nargs="*")
    parser.add_argument("--collect", type=Path, metavar="DIRECTORY",
                        help="Collect two short episodes, reconstruct their signals and relabel their rewards")
    parser.add_argument("--max-episodes", type=int, default=100)
    parser.add_argument("--gamma-per-second", type=float, default=0.99)
    args = parser.parse_args()
    if args.collect is not None and not args.datasets:
        values = collect_example(
            args.collect, max_episodes=args.max_episodes, gamma_per_second=args.gamma_per_second,
        )
    elif args.datasets and args.collect is None:
        values = observed_values(
            OfflineData(args.datasets), max_episodes=args.max_episodes,
            gamma_per_second=args.gamma_per_second,
        )
    else:
        parser.error("Supply dataset paths or --collect DIRECTORY")
    print(json.dumps(values, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
