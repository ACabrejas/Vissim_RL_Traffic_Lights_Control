"""Run independent local traffic experiments in spawned processes."""

import argparse
import json
import multiprocessing
import random
import re
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from copy import deepcopy
from pathlib import Path

from .experiments.config import MAX_SEED, normalize
from .experiments.storage import lock_run, manifest, read_json, write_json


_VERSION = 1
_PHASES = ("training", "validation", "evaluation")
_SEED_GROUPS = ("policies", *_PHASES)
_KIND_KEYS = {
    "train": {"config", "seed_counts"},
    "evaluate": {"train_task"},
    "collect": {"settings"},
}
_COLLECTION_KEYS = {
    "scenario", "duration", "episodes", "controller", "profile", "composition", "pedestrians",
    "byte_limit", "demand", "reward", "reward_parameters", "interventions",
}


def _keys(value, required, optional, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    if required - value.keys() or value.keys() - (required | optional):
        raise ValueError(f"{label} requires {sorted(required)} and permits {sorted(optional)}")


def _identifier(value):
    if not isinstance(value, str) or re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", value) is None:
        raise ValueError("Task IDs must use 1 to 64 lowercase letters, digits, hyphens or underscores")
    return value


def _positive(value, label):
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _train_config(spec, seeds):
    config = deepcopy(spec["config"])
    _keys(config, {"environment", "algorithm", "training"}, {"validation", "evaluation"}, "train config")
    if not isinstance(config["training"], dict):
        raise ValueError("train config training must be an object")
    if any(key in config["training"] for key in ("policy_seeds", "traffic_seeds")):
        raise ValueError("Use seed_counts to derive all sweep training seeds")
    config["training"]["policy_seeds"] = seeds["policies"]
    for phase in _PHASES:
        section = config.setdefault(phase, {})
        if not isinstance(section, dict) or "traffic_seeds" in section:
            raise ValueError(f"Use seed_counts to derive sweep {phase} traffic seeds")
        section["traffic_seeds"] = seeds[phase]
    return normalize(config)


def _plan(config):
    _keys(config, {"root", "seed", "tasks"}, set(), "sweep config")
    if not isinstance(config["root"], str) or not config["root"].strip():
        raise ValueError("root must be a directory path")
    seed = config["seed"]
    if type(seed) is not int or not 0 <= seed <= MAX_SEED:
        raise ValueError(f"seed must be an integer between zero and {MAX_SEED}")
    if not isinstance(config["tasks"], list) or not config["tasks"]:
        raise ValueError("tasks must be a nonempty array")

    tasks = {}
    seed_counts = {}
    evaluation_sources = set()
    for task in config["tasks"]:
        if not isinstance(task, dict) or type(task.get("kind")) is not str or task["kind"] not in _KIND_KEYS:
            raise ValueError("Task kind must be train, evaluate or collect")
        kind = task["kind"]
        _keys(task, {"id", "kind"} | _KIND_KEYS[kind], set(), "task")
        ident = _identifier(task["id"])
        if ident in tasks:
            raise ValueError(f"Duplicate task ID {ident!r}")
        tasks[ident] = task
        if kind == "train":
            _keys(task["seed_counts"], set(_SEED_GROUPS), set(), "seed_counts")
            seed_counts[ident] = {
                group: _positive(task["seed_counts"][group], group) for group in _SEED_GROUPS
            }
        elif kind == "collect":
            _keys(task["settings"], {"scenario"}, _COLLECTION_KEYS - {"scenario"}, "collect settings")
            seed_counts[ident] = {
                "collection": _positive(task["settings"].get("episodes", 1), "collection episodes"),
            }
        else:
            source = _identifier(task["train_task"])
            if source in evaluation_sources:
                raise ValueError(f"Use a single evaluation task for training task {source!r}")
            evaluation_sources.add(source)

    budgets = [task["settings"].get("byte_limit", 1_000_000_000)
               for task in tasks.values() if task["kind"] == "collect"]
    if any(type(b) is not int or b < 65536 for b in budgets) or sum(budgets) > 100_000_000_000:
        raise ValueError("Set valid per-task byte limits totalling at most 100 GB")
    for source in evaluation_sources:
        if source not in tasks or tasks[source]["kind"] != "train":
            raise ValueError(f"Evaluation dependency {source!r} must be a sweep training task")

    count = sum(sum(groups.values()) for groups in seed_counts.values())
    if count > MAX_SEED + 1:
        raise ValueError("Sweep requests more distinct seeds than the supported range")
    # The collector consumes a contiguous range of traffic seeds. Reserve its
    # entire range before sampling disjoint policy and traffic seeds.
    collection_count = sum(groups.get("collection", 0) for groups in seed_counts.values())
    rng = random.Random(seed)
    collection_start = rng.randrange(MAX_SEED + 2 - collection_count)
    ranks = rng.sample(range(MAX_SEED + 1 - collection_count), count - collection_count)
    seed_stream = iter(rank if rank < collection_start else rank + collection_count for rank in ranks)
    collection_stream = iter(range(collection_start, collection_start + collection_count))
    plan = []
    for ident, task in sorted(tasks.items()):
        groups = {
            group: [next(collection_stream if group == "collection" else seed_stream)
                    for _ in range(size)]
            for group, size in seed_counts.get(ident, {}).items()
        }
        kind = task["kind"]
        item = {"id": ident, "kind": kind, "seeds": groups}
        if kind == "train":
            item["config"] = _train_config(task, groups)
            training = item["config"]["training"]
            if "recording" in training:
                budgets.append(training["recording"].get("byte_limit", 0) * len(training["policy_seeds"]))
        elif kind == "collect":
            item["settings"] = {**task["settings"], "seed": groups["collection"][0]}
        else:
            item["train_task"] = task["train_task"]
        plan.append(item)
    if sum(budgets) > 100_000_000_000:
        raise ValueError("Combined training and collection byte limits exceed 100 GB")
    return {"version": _VERSION, "seed": seed, "tasks": plan}


def _directory(root, ident):
    return root / f"task-{ident}"


def _read_receipt(receipt, root, task):
    """Resolve returned paths at the current mount, preserving the original receipt."""
    saved = read_json(receipt)
    result = saved["result"]
    if task["kind"] == "train":
        run = receipt.parent / "run"
        result["run"] = str(run)
        result["validation"] = str(run / "validation.json")
        for policy in result["policies"]:
            if "experience" in policy:
                result_path = run / "policies" / str(policy["policy_seed"]) / "experience"
                policy["experience"] = str(result_path)
    elif task["kind"] == "evaluate":
        # Reports use a portable filename. Rebase older absolute paths from either OS.
        if result.get("raw_measurements") != "evaluation.json":
            run = _directory(root, task["train_task"]) / "run"
            result["raw_measurements"] = str(run / "evaluation.json")
    return saved


def _result(root, task):
    directory = _directory(root, task["id"])
    directory.mkdir(parents=True, exist_ok=True)
    with lock_run(directory, initializing=True):
        receipt = directory / "result.json"
        if receipt.is_file():
            return _read_receipt(receipt, root, task)
        kind = task["kind"]
        if kind == "collect":
            from .collection import collect

            result = collect(directory / "data", **task["settings"])
        elif kind == "train":
            from .experiments.runner import resume, train

            run = directory / "run"
            if (run / "manifest.json").is_file():
                if manifest(run)["config"] != task["config"]:
                    raise ValueError(f"Saved training configuration differs in {run}")
                result = resume(run)
            else:
                result = train(run, task["config"])
        else:
            from .experiments.reporting import report
            from .experiments.runner import evaluate

            run = _directory(root, task["train_task"]) / "run"
            evaluate(run)
            result = report(run)
        result = {"id": task["id"], "kind": kind, "status": "complete", "result": result}
        write_json(receipt, result)
        return result


def _submit(executor, root, tasks, results):
    futures = {}
    for task in tasks:
        try:
            futures[executor.submit(_result, root, task)] = task
        except BrokenProcessPool as error:
            results[task["id"]] = _failure(task, error)
    for future in as_completed(futures):
        task = futures[future]
        try:
            results[task["id"]] = future.result()
        except Exception as error:
            results[task["id"]] = _failure(task, error)


def _failure(task, error):
    return {
        "id": task["id"], "kind": task["kind"], "status": "failed",
        "error": f"{type(error).__name__}: {error}",
    }


def run_sweep(config, *, workers=1, base_directory=None):
    """Run a local sweep and return its versioned per-task summary."""
    _positive(workers, "workers")
    plan = _plan(config)
    root = ((Path.cwd() if base_directory is None else Path(base_directory)) / config["root"]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with lock_run(root, initializing=True):
        saved_plan = root / "sweep.json"
        if saved_plan.exists():
            if read_json(saved_plan) != plan:
                raise ValueError(f"{root} has a different sweep plan. Choose a new root.")
        else:
            if any(path.name != ".lock" for path in root.iterdir()):
                raise ValueError(f"{root} contains existing files. Choose an empty sweep root.")
            write_json(saved_plan, plan)

        primary = [task for task in plan["tasks"] if task["kind"] != "evaluate"]
        evaluations = [task for task in plan["tasks"] if task["kind"] == "evaluate"]
        results = {}
        with ProcessPoolExecutor(
            max_workers=min(workers, len(plan["tasks"])), mp_context=multiprocessing.get_context("spawn"),
        ) as executor:
            _submit(executor, root, primary, results)
            ready = []
            for task in evaluations:
                source = task["train_task"]
                if results[source]["status"] == "complete":
                    ready.append(task)
                else:
                    results[task["id"]] = {
                        "id": task["id"], "kind": task["kind"], "status": "blocked",
                        "error": f"Training task {source!r} is incomplete",
                    }
            _submit(executor, root, ready, results)

        ordered = [results[task["id"]] for task in plan["tasks"]]
        counts = {status: sum(task["status"] == status for task in ordered)
                  for status in ("complete", "failed", "blocked")}
        # Keep portable relative paths so archives remain usable on another machine.
        datasets = []
        for task in ordered:
            if task["status"] != "complete":
                continue
            parent = Path("task-" + task["id"])
            if task["kind"] == "collect":
                datasets.append((parent / "data").as_posix())
            elif task["kind"] == "train":
                for policy in task["result"]["policies"]:
                    if "experience" in policy:
                        dataset = parent / "run" / "policies" / str(policy["policy_seed"]) / "experience"
                        datasets.append(dataset.as_posix())
        summary = {"version": _VERSION, "root": str(root), "counts": counts,
                   "tasks": ordered, "datasets": datasets}
        write_json(root / "summary.json", summary)
        return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="JSON sweep configuration")
    parser.add_argument("--workers", type=int, default=1, help="Maximum local worker processes")
    args = parser.parse_args(argv)
    try:
        summary = run_sweep(read_json(args.config), workers=args.workers,
                            base_directory=args.config.resolve().parent)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(summary, allow_nan=False))
    return int(bool(summary["counts"]["failed"] or summary["counts"]["blocked"]))


if __name__ == "__main__":
    raise SystemExit(main())
