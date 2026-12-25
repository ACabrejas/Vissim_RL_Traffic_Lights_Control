"""Compare serial five-leg replay and PPO across two local source checkouts."""

import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import pstats
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter


LEGACY_TRAFFIC_FIELDS = (
    "scheduled", "inserted", "arrived", "routes_sha256", "mean_queue_vehicles",
    "mean_arrival_time_loss_s", "mean_arrival_wait_s", "vehicle_time_loss_s",
    "vehicle_wait_s", "teleports", "colliding_vehicles",
)
STAGES = ("train", "validate-checkpoints", "evaluate", "report")


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _config(duration, episodes):
    return {
        "environment": dict(kind="junction", scenario="five_leg", duration_s=duration,
                            demand="arterial", reward="queue_pln", decision_s=6),
        "algorithm": dict(name="ppo", inputs="traffic_v1", device="cpu",
                          parameters=dict(n_steps=6, batch_size=32)),
        "training": dict(episodes=episodes, policy_seeds=[11], traffic_seeds=list(range(101, 107)),
                         checkpoint_every_episodes=5, tensorboard=False,
                         recording=dict(profile="research", every_episodes=1, byte_limit=32_000_000)),
        "validation": dict(traffic_seeds=[23]), "evaluation": dict(traffic_seeds=[24, 25]),
    }


def _legacy(metrics):
    return {key: metrics[key] for key in LEGACY_TRAFFIC_FIELDS}


def _row(row):
    # Compare decoded baseline data while allowing additive signal and traffic evidence.
    keys = ("time_s", "duration_s", "observation", "next_observation", "action", "executed",
            "constraints", "reward", "terminated", "truncated", "measurements", "policy_updates",
            "policy_decisions")
    result = {key: row[key] for key in keys if key in row}
    if row.get("traffic_metrics") is not None:
        result["traffic_metrics"] = _legacy(row["traffic_metrics"])
    return result


def _replay(config):
    from junctionrl.collection import _episode
    from junctionrl.experiments.traffic import make_environment

    start = perf_counter()
    environment = make_environment(config["environment"], profile="research")
    actions = iter((0, 3, 1, 4, 2) * (config["environment"]["duration_s"] // 30 + 1))
    try:
        rows = _episode(environment, lambda _: next(actions), seed=104)
    finally:
        environment.close()
    seconds = perf_counter() - start
    if not rows[-1]["terminated"] or rows[-1]["truncated"]:
        raise ValueError("Replay failed to reach the configured horizon.")
    return dict(seconds=seconds, decisions=len(rows), decisionsPerSecond=len(rows) / seconds,
                simulatedSecondsPerSecond=config["environment"]["duration_s"] / seconds,
                digest=sha256(_encoded([_row(row) for row in rows])).hexdigest())


def _evidence(run):
    from junctionrl.dataset import Dataset
    from junctionrl.experiments.algorithms import REGISTRY

    policy_dir = run / "policies" / "11"
    history = _read(policy_dir / "latest.json")["history"]
    checkpoints = []
    for name in history:
        folder = policy_dir / "checkpoints" / name
        state = _read(folder / "state.json")
        model = REGISTRY["ppo"].resolve().load(folder / "model.zip", device="cpu")
        weights = sha256()
        for key, tensor in sorted(model.policy.state_dict().items()):
            array = tensor.detach().cpu().contiguous().numpy()
            weights.update(_encoded([key, str(array.dtype), list(array.shape)]))
            weights.update(array.tobytes())
        checkpoints.append(dict(weights=weights.hexdigest(), decisions=state["decisions"],
                                completed=state["completed_episodes"], updates=state["optimizer_updates"],
                                partial=state["partial_episode_decisions"]))
    episodes = sorted((meta["episode_id"], [_row(row) for row in rows])
                      for meta, rows in Dataset(policy_dir / "experience").episodes())
    phases = {}
    for phase in ("validation", "checkpoint-validation", "evaluation"):
        pairs = _read(run / f"{phase}.json")["pairs"]
        if phase == "checkpoint-validation":
            phases[phase] = [dict(learner=r["policy_seed"], traffic=r["traffic_seed"], decisions=r["decisions"],
                                  episodes=r["completed_episodes"], metrics=_legacy(r["metrics"])) for r in pairs]
        else:
            phases[phase] = [
                dict(traffic=r["traffic_seed"], policies={k: _legacy(v) for k, v in r["policies"].items()},
                     baselines={k: _legacy(v) for k, v in r["baselines"].items()}) for r in pairs
            ]
    return dict(checkpoints=checkpoints, recordingDigest=sha256(_encoded(episodes)).hexdigest(),
                outcomeDigests={phase: sha256(_encoded(rows)).hexdigest() for phase, rows in phases.items()})


def _child(interpreter, checkout, scratch, arguments, timeout):
    env = dict(os.environ, PYTHONPATH=str(checkout / "src"), PYTHONHASHSEED="0",
               OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               RL_TSC_BACKEND="libsumo", PYTHONIOENCODING="utf-8", TMP=str(scratch), TEMP=str(scratch))
    start = perf_counter()
    completed = subprocess.run([str(interpreter), "-B", *arguments], cwd=scratch, env=env,
                               capture_output=True, encoding="utf-8", timeout=timeout, check=False)
    elapsed = perf_counter() - start
    if completed.returncode:
        raise RuntimeError(f"{' '.join(map(str, arguments))} failed: {completed.stderr[-4000:]}")
    return json.loads(completed.stdout), elapsed


def _measure(interpreter, checkout, scratch, config, timeout, *, replay_only=False):
    scratch.mkdir()
    path = scratch / "trial.yaml"
    path.write_bytes(_encoded(config))  # JSON is valid input for the YAML loader.
    script = str(Path(__file__).resolve())
    replay, replay_wall = _child(interpreter, checkout, scratch, [script, "_replay", str(path)], timeout)
    if replay_only:
        return dict(replay=replay, replayProcessSeconds=replay_wall)
    run = scratch / "run"
    stages = {}
    train_started = datetime.now(timezone.utc)
    for stage in STAGES:
        command = ["-m", "junctionrl.cli", stage, "--run", str(run)]
        if stage == "train":
            command += ["--config", str(path)]
        _, stages[stage] = _child(interpreter, checkout, scratch, command, timeout)
    evidence, _ = _child(interpreter, checkout, scratch, [script, "_evidence", str(run)], timeout)
    manifest = _read(run / "manifest.json")
    startup = (datetime.fromisoformat(manifest["started_at_utc"]) - train_started).total_seconds()
    learner = run / "policies" / "11"
    final = _read(learner / "latest.json")["checkpoint"]
    state = _read(learner / "checkpoints" / final / "state.json")
    training_seconds = state["training_elapsed_s"]
    peak = None
    with (learner / "diagnostics.jsonl").open(encoding="utf-8") as diagnostics:
        for line in diagnostics:
            sample = json.loads(line)["metrics"].get("resource/peak_process_bytes")
            if sample is not None:
                peak = max(peak or 0, sample)
    return dict(replay=replay, replayProcessSeconds=replay_wall, stages=stages, runtime=manifest["runtime"],
                trainStartupToManifestSeconds=startup,
                committedTrainingSeconds=training_seconds,
                committedDecisionsPerSecond=state["decisions"] / training_seconds,
                trainingPeakProcessBytes=peak,
                bytes=sum(p.stat().st_size for p in run.rglob("*") if p.is_file()), evidence=evidence)


def _timing(row, field):
    if field == "replay":
        return row["replay"]["seconds"]
    if field == "throughReport":
        return sum(row["stages"].values())
    return row["stages"][field]


def _environment_identity(runtime):
    packages = {key: value for key, value in runtime["packages"].items() if key != "junctionrl"}
    return runtime["python"], runtime["platform"], runtime["sumo_backend"], packages


def _profile_training(interpreter, checkout, scratch, config, timeout):
    """Profile a separate run so instrumentation does not affect paired timings."""
    scratch.mkdir()
    config_file = scratch / "trial.yaml"
    config_file.write_bytes(_encoded(config))
    profile = scratch / "train.prof"
    _child(interpreter, checkout, scratch,
           ["-m", "cProfile", "-o", str(profile), "-m", "junctionrl.cli", "train",
            "--config", str(config_file), "--run", str(scratch / "run")], timeout)
    stats = pstats.Stats(str(profile))
    selected = sorted(stats.stats.items(), key=lambda item: item[1][3], reverse=True)[:50]
    return [dict(file=Path(file).name, line=line, function=name, calls=data[1],
                 selfSeconds=data[2], cumulativeSeconds=data[3])
            for (file, line, name), data in selected]


def main():
    if len(sys.argv) == 3 and sys.argv[1] in {"_replay", "_evidence"}:
        path = Path(sys.argv[2])
        with redirect_stdout(sys.stderr):
            result = _replay(_read(path)) if sys.argv[1] == "_replay" else _evidence(path)
        print(_encoded(result).decode())
        return

    parser = argparse.ArgumentParser(description=__doc__)
    for side in ("baseline", "candidate"):
        parser.add_argument(f"--{side}", type=Path, required=True, help="Local source checkout")
        parser.add_argument(f"--{side}-python", type=Path, required=True, help="Local Python executable")
    parser.add_argument("--duration", type=int, default=108, help="Simulated seconds per episode")
    parser.add_argument("--episodes", type=int, default=6, help="Requested PPO training episodes")
    parser.add_argument("--pairs", type=int, default=1, help="Number of alternating baseline/candidate pairs")
    parser.add_argument("--replay-only", action="store_true", help="Compare fixed actions without training")
    parser.add_argument("--profile-train", action="store_true", help="Run a separate candidate cProfile sample")
    parser.add_argument("--timeout", type=int, default=180, help="Seconds allowed per child process")
    args = parser.parse_args()
    if args.replay_only and args.profile_train:
        parser.error("Choose fixed-action replay only or include training profiles.")
    if not (1 <= args.duration <= 3600 and 1 <= args.episodes <= 20
            and 1 <= args.pairs <= 5 and 1 <= args.timeout <= 600):
        parser.error("Use 1–3600 seconds, 1–20 episodes, 1–5 pairs and a timeout of 1–600 seconds.")
    sides = {}
    for name in ("baseline", "candidate"):
        checkout = getattr(args, name).resolve()
        interpreter = getattr(args, name + "_python").expanduser().absolute()
        if not (checkout / "src" / "junctionrl").is_dir() or not interpreter.is_file():
            parser.error(f"Check the {name} source checkout and interpreter.")
        sides[name] = interpreter, checkout
    config = _config(args.duration, args.episodes)
    results = []
    profile = None
    with TemporaryDirectory(prefix="junctionrl-serial-profile-") as temp:
        for index in range(args.pairs):
            order = ("baseline", "candidate") if index % 2 == 0 else ("candidate", "baseline")
            pair = {name: _measure(*sides[name], Path(temp) / f"{index}-{name}", config, args.timeout,
                                   replay_only=args.replay_only)
                    for name in order}
            base, new = pair["baseline"], pair["candidate"]
            parity = dict(replay=base["replay"]["digest"] == new["replay"]["digest"])
            if not args.replay_only:
                parity.update(training=base["evidence"] == new["evidence"],
                              runtime=_environment_identity(base["runtime"]) == _environment_identity(new["runtime"]))
            results.append(dict(order=order, parity=parity, **pair))
        if args.profile_train:
            profile = _profile_training(*sides["candidate"], Path(temp) / "profile", config, args.timeout)
    speedup = {}
    for field in (("replay",) if args.replay_only else ("replay", *STAGES, "throughReport")):
        samples = [_timing(pair["baseline"], field) / _timing(pair["candidate"], field) for pair in results]
        speedup[field] = dict(median=median(samples), min=min(samples), max=max(samples))
    print(json.dumps(dict(config=config, pairs=results, speedup=speedup, candidateTrainingProfile=profile),
                     indent=2, allow_nan=False))
    return 0 if all(all(pair["parity"].values()) for pair in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
