"""Measure headless SUMO collection overhead and worker scaling with bounded fixtures."""

from __future__ import annotations

# The legacy imports let this profiler measure source trees on either side of the rename.

import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import redirect_stdout
from dataclasses import asdict
from hashlib import sha256
import json
from multiprocessing import get_context
import os
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
import zlib


_PROFILES = ("baseline", "minimal", "research", "diagnostic")
_SCENARIOS = ("protected_cross", "pair")


def _simulate(scenario, duration, seed, episodes):
    from rl_tsc.experiments.traffic import queue_baseline
    from rl_tsc.demand import PROFILES
    from rl_tsc.simulators.sumo import make_env

    env = make_env(scenario, duration=duration, demand=PROFILES["near_saturation"])
    decisions = 0
    try:
        for number in range(seed, seed + episodes):
            observation, _ = env.reset(seed=number, options={"sumo_seed": number})
            done = False
            while not done:
                action = queue_baseline(env, observation)
                observation, _, done, truncated, _ = env.step(action)
                if truncated:
                    raise RuntimeError("Benchmark episode truncated.")
                decisions += 1
    finally:
        env.close()
    return decisions


def _measure(directory, scenario, profile, duration, seed, episodes):
    from rl_tsc.collection import collect

    start = perf_counter()
    if profile == "baseline":
        transitions = _simulate(scenario, duration, seed, episodes)
        stats = {"episodes": episodes, "transitions": transitions, "simulated_seconds": duration * episodes,
                 "bytes": 0}
    else:
        stats = collect(directory, scenario=scenario, duration=duration, seed=seed, episodes=episodes,
                        controller="queue", profile=profile, demand="near_saturation")
    wall = perf_counter() - start
    # Exclude analysis from the timed collection, including decompression here.
    shards = list(directory.glob("*.episode"))
    blocks = tuple(file.stat().st_size for file in shards)
    payloads = [file.read_bytes().split(b"\n", 1)[1] for file in shards]
    raw = sum(len(zlib.decompress(data)) for data in payloads)
    return {**stats, "wall_seconds": wall, "max_episode_bytes": max(blocks, default=0),
            "bytes_per_transition": stats["bytes"] / stats["transitions"],
            "transitions_per_second": stats["transitions"] / wall,
            "raw_column_bytes": raw, "compressed_column_bytes": sum(map(len, payloads)),
            "fixed_dataset_bytes": stats["bytes"] - sum(blocks)}


def _worker(parameters):
    directory, scenario, profile, duration, seed, episodes = parameters
    directory = Path(directory)
    result = _measure(directory, scenario, profile, duration, seed, episodes)
    result["worker_pid"] = os.getpid()
    result["block_digests"] = {path.name: sha256(path.read_bytes()).hexdigest()
                               for path in directory.glob("*.episode")}
    return result


def _pooled(directory, workers, duration, seed, episodes_per_shard):
    jobs = [
        (directory / f"shard-{index}", "protected_cross", "research",
         duration, seed + index * episodes_per_shard, episodes_per_shard)
        for index in range(2)
    ]
    start = perf_counter()
    with ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn")) as pool:
        stats = tuple(pool.map(_worker, jobs))
    return perf_counter() - start, stats


def _measure_branch(directory):
    from rl_tsc.counterfactual import run_counterfactual, write_branch
    from rl_tsc.dataset import Dataset, DatasetWriter
    from rl_tsc.reconstruction import ReplayConfig, check_reconstruction, record_episode

    start = perf_counter()
    source = record_episode(ReplayConfig(7, 91), "fixed")
    source_wall = perf_counter() - start
    restores = check_reconstruction(source, 15)
    start = perf_counter()
    branch = run_counterfactual(source, 18, 4, horizon_s=29)
    branch_wall = perf_counter() - start
    writer = DatasetWriter(directory, {"scenario": "protected_cross", "purpose": "benchmark"})
    start = perf_counter()
    write_branch(writer, source, branch)
    write_wall = perf_counter() - start
    return {
        "source_wall_s": source_wall, "branch_wall_s": branch_wall, "branch_write_wall_s": write_wall,
        "branch_start_s": branch.start_s, "branch_end_s": branch.end_s,
        "branch_dataset": Dataset(directory).validate(),
        "restore_methods": [asdict(result) for result in restores],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=int, default=300)
    parser.add_argument("--episodes", type=int, default=4, help="episodes per scenario/profile or worker shard")
    parser.add_argument("--seed", type=int, default=1021)
    parser.add_argument("--output", type=Path, help="write the JSON calibration report to this path")
    args = parser.parse_args(argv)
    if not (1 <= args.duration <= 900 and 1 <= args.episodes <= 12 and 0 <= args.seed < 2**31 - 24):
        parser.error("Choose a bounded benchmark of 1–900 seconds and 1–12 episodes per fixture and a valid seed.")
    from rl_tsc.experiments.storage import runtime

    report = {"duration_s": args.duration, "seed": args.seed, "host": platform.platform(),
              "logical_cpus": os.cpu_count(), "runtime": runtime(), "scenarios": {}}
    if os.name == "nt" and report["runtime"]["sumo_backend"] != "libsumo":
        parser.error("The Windows benchmark uses in-process libsumo.")
    with TemporaryDirectory(prefix="junctionrl-benchmark-") as root, redirect_stdout(sys.stderr):
        directory = Path(root)
        for scenario in _SCENARIOS:
            _simulate(scenario, min(args.duration, 31), args.seed, 1)
            report["scenarios"][scenario] = {
                mode: _measure(directory / scenario / mode, scenario, mode, args.duration, args.seed, args.episodes)
                for mode in _PROFILES
            }
        serial_wall, serial = _pooled(directory / "serial", 1, args.duration, args.seed, args.episodes)
        parallel_wall, parallel = _pooled(directory / "parallel", 2, args.duration, args.seed, args.episodes)
        for left, right in zip(serial, parallel, strict=True):
            if any(left[key] != right[key] for key in ("episodes", "transitions", "simulated_seconds")):
                raise RuntimeError("The worker timing runs produced different workload counts.")
            if left["block_digests"] != right["block_digests"]:
                raise RuntimeError("The worker timing runs produced different episode shard contents.")
        report["parallel"] = {
            "scenario": "protected_cross", "profile": "research", "workers": 2,
            "episodes": 2 * args.episodes, "serial_wall_s": serial_wall,
            "parallel_wall_s": parallel_wall, "speedup": serial_wall / parallel_wall,
            "serial_bytes": sum(shard["bytes"] for shard in serial),
            "parallel_bytes": sum(shard["bytes"] for shard in parallel),
            "active_worker_processes": len({shard["worker_pid"] for shard in parallel}),
            "identical_episode_shards": True,
        }
        if report["runtime"]["sumo_backend"] == "libsumo" and os.name == "nt":
            report["reconstruction"] = _measure_branch(directory / "branch")
    rendered = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
