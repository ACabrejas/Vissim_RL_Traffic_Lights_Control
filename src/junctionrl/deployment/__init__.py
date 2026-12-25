"""Export offline CPU recipes for Google Batch or Slurm."""

import argparse
from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path

from ..experiments.algorithms import REGISTRY
from ..experiments.config import demand_profile, normalize, scenario_kind
from ..sweep import _plan
from .batch import batch_files
from .resources import DEFAULT_MINIMUM_FREE_BYTES, review_resources
from .runner import runner
from .slurm import slurm_files


def _json(value):
    return json.dumps(value, indent=2, allow_nan=False, sort_keys=True) + "\n"


def _digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _yaml():
    try:
        import yaml
    except ImportError as exc:
        raise ValueError("Install PyYAML or the experiment extra for YAML plans.") from exc
    return yaml


def _limit_counts(config, sweep):
    # Check before expanding count-based seed ranges in the core planner.
    counts = []
    if sweep:
        for task in config["tasks"]:
            if task.get("kind") == "train":
                counts.extend(task["seed_counts"].values())
            elif task.get("kind") == "collect":
                counts.append(task["settings"].get("episodes", 1))
    else:
        for phase in ("training", "validation", "evaluation"):
            seeds = config[phase]["traffic_seeds"]
            counts.append(seeds["count"] if isinstance(seeds, dict) else len(seeds))
    if any(type(n) is not int or n < 1 for n in counts) or sum(counts) > 100_000:
        raise ValueError("Use positive counts and at most 100,000 expanded seeds per export.")


def _check_collector(settings):
    from ..fleet import shares
    from ..pedestrians import validate_rate
    from ..online_rewards import validate_online_reward

    scenario_kind(settings["scenario"])
    shares(settings.get("composition", "cars"))
    pedestrians = validate_rate(settings.get("pedestrians", 0))
    if settings.get("reward") is not None:
        validate_online_reward(settings["reward"], pedestrians, settings.get("reward_parameters"))
    demand_profile(settings.get("demand", "balanced"))
    if settings.get("controller", "queue") not in ("queue", "fixed", "random"):
        raise ValueError("Choose a built-in collection controller.")
    if settings.get("profile", "research") not in ("minimal", "research", "diagnostic"):
        raise ValueError("Unknown recording profile.")
    duration = settings.get("duration", 300)
    if type(duration) is not int or duration < 1:
        raise ValueError("Use a positive integer collection duration.")


def _resolve(config, workers):
    sweep = "tasks" in config
    _limit_counts(config, sweep)
    if sweep:
        if not isinstance(config.get("root"), str) or not config["root"].strip():
            raise ValueError("Sweep root must be a nonempty path.")
        config["root"] = "results"
        resolved = _plan(config)
        configs = []
        for task in resolved["tasks"]:
            if task["kind"] == "collect":
                _check_collector(task["settings"])
            elif task["kind"] == "train":
                configs.append(task["config"])
        filename, payload = "sweep.json", _json(config)
    else:
        if workers != 1:
            raise ValueError("Use one worker for explicit training. Use a sweep for parallel tasks.")
        resolved = normalize(config)
        configs = [resolved]
        filename, payload = "config.yaml", _yaml().safe_dump(config, sort_keys=False, width=100)
    extra = "experiment"
    for cfg in configs:
        if cfg["algorithm"]["device"] != "cpu":
            raise ValueError("Deployment recipes support CPU execution only.")
        model = REGISTRY[cfg["algorithm"]["name"]].model
        if isinstance(model, str) and model.startswith("sb3_contrib:"):
            extra = "advanced"
    return filename, payload, resolved, extra


def build_plan(config, *, target, workers=1, estimated_wall_seconds=None, estimated_output_bytes=None,
               minimum_free_bytes=DEFAULT_MINIMUM_FREE_BYTES):
    """Return flat filenames and UTF-8 text without writing files or running a job."""
    if target not in ("batch", "slurm"):
        raise ValueError("Choose batch or slurm.")
    if type(workers) is not int or not 1 <= workers <= 8:
        raise ValueError("Choose 1 to 8 CPU workers.")
    if not isinstance(config, dict):
        raise ValueError("Expected a training configuration or a sweep object.")
    resources = review_resources(target, workers, estimated_wall_seconds=estimated_wall_seconds,
                                 estimated_output_bytes=estimated_output_bytes,
                                 minimum_free_bytes=minimum_free_bytes)
    try:
        name, payload, resolved, extra = _resolve(deepcopy(config), workers)
        plan = _json(dict(schema_version=1, target=target, workers=workers, input=name,
                          input_sha256=_digest(payload), junctionrl_version=version("junctionrl"),
                          required_extra=extra, resolved=resolved, output="results", resources=resources))
    except (AttributeError, KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError(f"Invalid deployment configuration: {exc}") from exc
    files = {"plan.json": plan, name: payload, "run.sh": runner(_digest(plan), workers, name == "sweep.json")}
    files.update(batch_files(workers, name, files["run.sh"], resources=resources) if target == "batch"
                 else slurm_files(workers, name, resources=resources))
    return files


def main(argv=None):
    """Write a reviewable bundle to a new local directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="Training YAML or sweep JSON")
    parser.add_argument("--target", required=True, choices=("batch", "slurm"))
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--estimated-wall-seconds", type=float, help="Optional measured or operator estimate")
    parser.add_argument("--estimated-output-bytes", type=int, help="Optional estimate for retained output")
    parser.add_argument("--minimum-free-bytes", type=int, default=DEFAULT_MINIMUM_FREE_BYTES,
                        help="Minimum free space to maintain on job storage volumes")
    parser.add_argument("--out", required=True, type=Path, help="New local bundle directory")
    args = parser.parse_args(argv)
    try:
        source = args.config.read_text(encoding="utf-8-sig")
        if args.config.suffix.lower() == ".json":
            config = json.loads(source)
        else:
            yaml = _yaml()
            try:
                config = yaml.safe_load(source)
            except yaml.YAMLError as exc:
                raise ValueError(f"Invalid training YAML: {exc}") from exc
        files = build_plan(config, target=args.target, workers=args.workers,
                           estimated_wall_seconds=args.estimated_wall_seconds,
                           estimated_output_bytes=args.estimated_output_bytes,
                           minimum_free_bytes=args.minimum_free_bytes)
        args.out.mkdir(parents=True, exist_ok=False)
        for filename, content in files.items():
            (args.out / filename).write_text(content, encoding="utf-8", newline="\n")
    except (OSError, ValueError, RecursionError) as exc:
        parser.error(str(exc))
    print(f"Prepared {args.target} files in {args.out}. Nothing submitted.")
