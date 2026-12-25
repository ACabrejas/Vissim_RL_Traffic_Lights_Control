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

from .local_storage import ReservedWriter, check_headroom, check_run_headroom


SCHEMA_VERSION = 1


def read_json(path):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, value):
    check_headroom(path.parent)
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        temporary = Path(directory) / path.name
        with io.TextIOWrapper(io.BufferedWriter(ReservedWriter(temporary, "w"), 1024 * 1024),
                              encoding="utf-8", newline="\n") as handle:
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


def validate_measurements(config, phase, result):
    """Check coverage and matched demand. Older runs can only verify vehicle counts."""
    from .config import TEMPE_I744, dropout_reference_ids, evaluation_protocol, evaluation_reference_ids

    learners = {str(seed) for seed in config["training"]["policy_seeds"]}
    protocol = evaluation_protocol(config["evaluation"]) if phase == "evaluation" else {}
    references = set(evaluation_reference_ids(protocol)) if phase == "evaluation" else set()
    dropout = protocol.get("detector_dropout")
    pairs = result["pairs"]
    if (result["phase"] != phase or set(result["checkpoints"]) != learners
            or [row["traffic_seed"] for row in pairs] != config[phase]["traffic_seeds"]
            or result.get("evaluation_protocol", {}) != protocol):
        raise ValueError(f"Unexpected {phase} checkpoint or traffic seed coverage")
    verified = True
    for row in pairs:
        if set(row["policies"]) != learners or set(row["baselines"]) != references:
            raise ValueError(f"Incomplete {phase} policy or reference coverage")
        metrics = [*row["policies"].values(), *row["baselines"].values()]
        for name, settings in protocol.get("reference_controllers", {}).items():
            receipt = row["baselines"][name].get("reference_controller", {})
            if receipt.get("id") != name or receipt.get("settings") != settings:
                raise ValueError("Reference controller receipt differs from reviewed settings")
        if dropout is not None:
            from ..detector_fault import dropout_interval

            fault = row.get("dropout", {})
            if (fault.get("interval_s") != list(dropout_interval(dropout, row["traffic_seed"]))
                    or set(fault.get("policies", {})) != learners
                    or set(fault.get("baselines", {})) != set(dropout_reference_ids(protocol))):
                raise ValueError("Incomplete or inconsistent matched detector dropout evidence")
            affected = [*fault["policies"].values(), *fault["baselines"].values()]
            for item in affected:
                trace = item.get("detector_dropout", {})
                if (trace.get("lane_id") != dropout["lane_id"]
                        or [trace.get("start_s"), trace.get("end_s")] != fault["interval_s"]
                        or trace.get("fallback") != dropout["fallback"]
                        or type(trace.get("unavailable_decisions")) is not int
                        or type(trace.get("changed_decisions")) is not int
                        or not 0 <= trace["changed_decisions"] <= trace["unavailable_decisions"]):
                    raise ValueError("Detector observations differ from the reviewed fault evidence")
            metrics.extend(affected)
        elif "dropout" in row:
            raise ValueError("Unexpected detector dropout evidence for a clean evaluation")
        digests = {item.get("routes_sha256") for item in metrics}
        if len({item["scheduled"] for item in metrics}) != 1 or len(digests) != 1:
            raise ValueError(f"Different scheduled demand for traffic seed {row['traffic_seed']}")
        digest = digests.pop()
        environment = config.get("environment", {})
        if environment.get("scenario") == TEMPE_I744:
            from ..tempe_i744 import route_provenance

            source = route_provenance(row["traffic_seed"], environment["duration_s"])
            if any(item.get("benchmark") != source or item["scheduled"] != source["scheduled"] for item in metrics):
                raise ValueError("Evaluation differs from the pinned Tempe source window")
        if digest is None:
            if protocol:
                raise ValueError("Reviewed reference and dropout runs require a SUMO route digest")
            verified = False
        elif not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("Invalid SUMO route digest")
    return verified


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


def retained_checkpoints(final):
    """Follow committed checkpoint names. A crash can leave an unpublished directory."""
    pointer = read_json(final.parent.parent / "latest.json")
    names = pointer.get("history")
    if names is not None and (
        not isinstance(names, list) or not names or names[-1] != final.name
        or not all(isinstance(n, str) for n in names) or len(set(names)) != len(names)
    ):
        raise ValueError("Inconsistent committed checkpoint list")
    allowed = set(names) if names is not None else None
    episodes = read_json(final / "state.json")["episodes"]
    retained = {}
    for path in final.parent.glob("episode-*"):
        if allowed is not None and path.name not in allowed:
            continue
        if path.resolve().parent != final.parent.resolve():
            raise ValueError("Checkpoint must resolve within the run")
        state = read_json(path / "state.json")
        count = state["completed_episodes"]
        if not 0 < count <= len(episodes) or state["episodes"] != episodes[:count]:
            if allowed is not None:
                raise ValueError("Checkpoint history disagrees with the published learner")
            continue
        if count == len(episodes) and path != final:
            continue
        if count in retained:
            raise ValueError(f"Ambiguous legacy checkpoint at episode {count}. Keep only the committed copy.")
        retained[count] = path, count, state["decisions"]
    if names is not None and [retained[n][0].name for n in sorted(retained)] != names:
        raise ValueError("Missing or unordered committed checkpoint. Restore the original run.")
    for count in sorted(retained):
        yield retained[count]


def save_checkpoint(directory, algorithm, model, state):
    checkpoints = directory / "checkpoints"
    pointer = directory / "latest.json"
    check_run_headroom(checkpoints)
    history = []
    if pointer.exists():
        history = read_json(pointer).get("history")
        if history is None:
            # Upgrade an older run once, while latest.json still points at its last commit.
            previous, _ = latest_checkpoint(directory)
            history = [path.name for path, _, _ in retained_checkpoints(previous)]
    if history and isinstance(history[-1], str) and Path(history[-1]).name == history[-1]:
        previous_checkpoint = checkpoints / history[-1]
        previous_model = previous_checkpoint / "model.zip"
        if (previous_checkpoint.resolve().parent == checkpoints.resolve()
                and not previous_model.is_symlink() and previous_model.is_file()):
            check_headroom(checkpoints, write_bytes=previous_model.stat().st_size)
    checkpoints.mkdir(parents=True, exist_ok=True)
    name = f"episode-{state['completed_episodes']:06d}-{uuid4().hex[:10]}"
    with TemporaryDirectory(dir=checkpoints) as temporary:
        staged = Path(temporary) / "checkpoint"
        staged.mkdir()
        model.save(staged / "model.zip")
        check_headroom(staged)
        from .algorithms import REGISTRY
        if REGISTRY[algorithm].off_policy:
            replay = staged / "replay.pkl.gz"
            with io.BufferedWriter(ReservedWriter(replay, "w"), 1024 * 1024) as output:
                with gzip.GzipFile(filename=replay.name, mode="wb", compresslevel=1, fileobj=output) as zipped:
                    with io.BufferedWriter(zipped) as handle:
                        model.save_replay_buffer(handle)
        state = {**state, "checkpoint_payload_bytes": sum(p.stat().st_size for p in staged.iterdir() if p.is_file())}
        write_json(staged / "state.json", state)
        staged.rename(checkpoints / name)
    write_json(pointer, {"checkpoint": name, "history": [*history, name]})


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
