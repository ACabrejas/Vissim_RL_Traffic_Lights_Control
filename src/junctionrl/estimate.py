"""Project collection time and disk usage from a local measurement report."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
from math import ceil, isfinite
from pathlib import Path


GB = 1_000_000_000
MAX_GLOBAL_BYTES = 100 * GB


@dataclass(frozen=True)
class Estimate:
    episodes: int
    workers: int
    speedup: float
    wall_seconds: float
    existing_bytes: int
    projected_dataset_bytes: int
    temporary_margin_bytes: int
    projected_total_bytes: int
    global_limit_bytes: int
    maximum_episodes_under_limit: int
    fits: bool


def project(
    *, episodes: int, seconds_per_episode: float, bytes_per_episode: int,
    workers: int = 1, worker_efficiency: float = 1.0,
    existing_bytes: int = 0, temporary_margin_bytes: int = 0,
    fixed_dataset_bytes_per_worker: int = 0, global_limit_bytes: int = MAX_GLOBAL_BYTES,
) -> Estimate:
    """Estimate from a serial rate, parallel efficiency and a global disk budget."""
    for name, value, minimum in (
        ("episodes", episodes, 1), ("workers", workers, 1), ("bytes_per_episode", bytes_per_episode, 1),
        ("existing_bytes", existing_bytes, 0), ("temporary_margin_bytes", temporary_margin_bytes, 0),
        ("fixed_dataset_bytes_per_worker", fixed_dataset_bytes_per_worker, 0),
        ("global_limit_bytes", global_limit_bytes, 1),
    ):
        if type(value) is not int or value < minimum:
            raise ValueError(f"{name} must be an integer of at least {minimum}.")
    if global_limit_bytes > MAX_GLOBAL_BYTES:
        raise ValueError("The global limit cannot exceed 100 GB.")
    for name, value in (("seconds_per_episode", seconds_per_episode), ("worker_efficiency", worker_efficiency)):
        if isinstance(value, bool) or not isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be positive and finite.")
    if worker_efficiency > 1:
        raise ValueError("worker_efficiency must be at most 1.")

    active_workers = min(workers, episodes)
    speedup = 1.0 if active_workers == 1 else active_workers * worker_efficiency
    fixed_bytes = active_workers * fixed_dataset_bytes_per_worker
    dataset = episodes * bytes_per_episode + fixed_bytes
    reserved = existing_bytes + temporary_margin_bytes
    total = reserved + dataset
    available = global_limit_bytes - reserved
    bytes_per_single_episode_shard = bytes_per_episode + fixed_dataset_bytes_per_worker
    if available < workers * bytes_per_single_episode_shard:
        maximum = available // bytes_per_single_episode_shard
    else:
        maximum = (available - workers * fixed_dataset_bytes_per_worker) // bytes_per_episode
    return Estimate(
        episodes, active_workers, speedup, episodes * seconds_per_episode / speedup, existing_bytes,
        dataset, temporary_margin_bytes, total, global_limit_bytes, max(0, maximum),
        total <= global_limit_bytes,
    )


def _bytes(value):
    if not isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("GB must be finite and nonnegative.")
    return ceil(value * GB)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True, help="JSON from examples/profile_collection.py")
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--profile", choices=("minimal", "research", "diagnostic"), default="research")
    parser.add_argument("--episodes", type=int, default=10_000)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--worker-efficiency", type=float, help="sustained speedup divided by active workers")
    parser.add_argument("--existing-gb", type=float, required=True, help="current footprint in decimal GB")
    parser.add_argument("--temporary-gb", type=float, default=0, help="temporary-space allowance in decimal GB")
    parser.add_argument("--limit-gb", type=float, default=100, help="global ceiling in decimal GB")
    args = parser.parse_args(argv)
    try:
        report = json.loads(args.report.read_text(encoding="utf-8-sig"))
        measurement = report["scenarios"][args.scenario][args.profile]
        efficiency = args.worker_efficiency
        observed = report.get("parallel", {})
        if efficiency is None:
            efficiency = 1.0
            if args.workers > 1:
                if observed.get("scenario") != args.scenario or observed.get("profile") != args.profile:
                    raise ValueError("Provide --worker-efficiency for a scenario and profile without a worker benchmark.")
                if args.workers != observed["workers"]:
                    raise ValueError("Provide --worker-efficiency for a worker count outside the local benchmark.")
                if observed.get("active_worker_processes", args.workers) != args.workers:
                    raise ValueError("The selected benchmark did not exercise every requested worker process.")
                efficiency = min(1.0, observed["serial_wall_s"] / (observed["parallel_wall_s"] * args.workers))
        result = project(
            episodes=args.episodes, seconds_per_episode=measurement["wall_seconds"] / measurement["episodes"],
            bytes_per_episode=measurement["max_episode_bytes"], workers=args.workers,
            worker_efficiency=efficiency, existing_bytes=_bytes(args.existing_gb),
            temporary_margin_bytes=_bytes(args.temporary_gb),
            fixed_dataset_bytes_per_worker=measurement["fixed_dataset_bytes"],
            global_limit_bytes=_bytes(args.limit_gb),
        )
    except (OSError, KeyError, ValueError, ArithmeticError, TypeError, argparse.ArgumentTypeError) as error:
        parser.error(f"Cannot project collection. {error}")
    print(json.dumps({
        "scenario": args.scenario, "profile": args.profile,
        "duration_s": report["duration_s"], "traffic_seed_start": report["seed"],
        **asdict(result),
    }, indent=2))


if __name__ == "__main__":
    main()
