"""Local run metadata and atomic checkpoint publication."""

import gzip
import io
import json
import os
import platform
import shutil
import subprocess
from contextlib import contextmanager
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4


SCHEMA_VERSION = 1


def read_json(path):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        temporary = Path(directory) / path.name
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)


@contextmanager
def lock_run(run, *, initializing=False):
    """Exclude concurrent writers. An interrupted process releases its OS lock."""
    if not initializing and not (run / "manifest.json").is_file():
        raise ValueError(f"No run manifest at {run}")
    with (run / ".lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            def lock():
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

            def unlock():
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            def lock():
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

            def unlock():
                fcntl.flock(handle, fcntl.LOCK_UN)
        try:
            lock()
        except OSError as error:
            raise RuntimeError(f"Another command is writing to {run}") from error
        try:
            yield
        finally:
            unlock()


def runtime():
    packages = {}
    for name in ("junctionrl", "eclipse-sumo", "libsumo", "traci", "gymnasium", "stable-baselines3",
                 "torch", "numpy", "PyYAML", "tensorboard", "sb3-contrib"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "sumo_backend": os.environ.get("RL_TSC_BACKEND", "libsumo" if os.name == "nt" else "traci"),
        "packages": packages,
        "lane_occupancy_unit": "fraction",
    }


def source_revision():
    root = Path(__file__).resolve().parents[3]
    git = shutil.which("git")
    if git is None or not (root / ".git").exists():
        return None
    try:
        commit = subprocess.check_output(
            [git, "rev-parse", "HEAD"], cwd=root, text=True, stderr=subprocess.DEVNULL, timeout=5,
        ).strip()
        changes = subprocess.check_output(
            [git, "status", "--porcelain"], cwd=root, text=True, stderr=subprocess.DEVNULL, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return {"commit": commit, "has_local_changes": bool(changes)}


def manifest(run):
    document = read_json(run / "manifest.json")
    if document["schema_version"] != SCHEMA_VERSION:
        raise ValueError(f"Unsupported run manifest schema at {run}")
    return document


def policy_directory(run, seed):
    return run / "policies" / str(seed)


def latest_checkpoint(directory):
    pointer = directory / "latest.json"
    if not pointer.exists():
        return None, None
    document = read_json(pointer)
    name = document.get("checkpoint") if isinstance(document, dict) else None
    if (not isinstance(name, str) or not name or name.endswith((".", " "))
            or any(character in name for character in "/\\:\0")):
        raise ValueError(f"Invalid checkpoint name in {pointer}")
    checkpoint = directory / "checkpoints" / name
    if checkpoint.resolve().parent != directory.resolve() / "checkpoints":
        raise ValueError(f"Checkpoint in {pointer} must resolve to a direct child of checkpoints")
    return checkpoint, read_json(checkpoint / "state.json")


def load_replay(model, checkpoint):
    with io.BufferedReader(gzip.open(checkpoint / "replay.pkl.gz", "rb")) as handle:
        model.load_replay_buffer(handle)


def save_checkpoint(directory, algorithm, model, state):
    checkpoints = directory / "checkpoints"
    checkpoints.mkdir(parents=True, exist_ok=True)
    name = f"episode-{state['completed_episodes']:06d}-{uuid4().hex[:10]}"
    with TemporaryDirectory(dir=checkpoints) as temporary:
        staged = Path(temporary) / "checkpoint"
        staged.mkdir()
        model.save(staged / "model.zip")
        from .algorithms import REGISTRY
        if REGISTRY[algorithm].off_policy:
            with io.BufferedWriter(gzip.open(staged / "replay.pkl.gz", "wb", compresslevel=1)) as handle:
                model.save_replay_buffer(handle)
        state = {**state, "checkpoint_payload_bytes": sum(p.stat().st_size for p in staged.iterdir() if p.is_file())}
        write_json(staged / "state.json", state)
        staged.rename(checkpoints / name)
    write_json(directory / "latest.json", {"checkpoint": name})


def select_checkpoint(run, config, seed=None, checkpoint='latest'):
    """Select one trusted local policy for playback or dataset collection."""

    seeds = config["training"]["policy_seeds"]
    if seed is None:
        if len(seeds) != 1:
            raise ValueError("Choose --policy-seed from " + ", ".join(map(str, seeds)))
        seed = seeds[0]
    if seed not in seeds:
        raise ValueError(f"Policy seed {seed} is outside this run.")
    directory = policy_directory(run, seed)
    if checkpoint == "latest":
        path, _ = latest_checkpoint(directory)
    else:
        name = checkpoint
        if name in (".", "..") or Path(name).name != name:
            raise ValueError("Choose a checkpoint directory name from the run.")
        path = directory / "checkpoints" / name
    if path is None or not (path / "model.zip").is_file():
        raise ValueError(f"No model checkpoint {checkpoint!r} for policy seed {seed}.")
    return path, seed
