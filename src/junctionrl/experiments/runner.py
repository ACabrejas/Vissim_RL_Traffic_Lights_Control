"""Train a policy per seed and evaluate completed checkpoints."""

from collections import deque
from datetime import datetime, timezone
from importlib import import_module
import os
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from tempfile import mkdtemp
from time import monotonic, sleep
from uuid import uuid4

import gymnasium as gym
import torch
from stable_baselines3.common.callbacks import BaseCallback
from stable_baselines3.common.logger import TensorBoardOutputFormat

from .algorithms import ALGORITHMS, REGISTRY
from .config import dropout_reference_ids, evaluation_protocol, evaluation_reference_ids
from .diagnostics import Diagnostics
from .policies import MaskedRequests
from .features import model_parameters
from .local_storage import check_run_headroom
from .progress import TrainingProgress
from .recording import TrainingDataset, TrainingRecorder
from .storage import (
    SCHEMA_VERSION, latest_checkpoint, load_replay, lock_run, manifest, policy_directory, read_json,
    retained_checkpoints, runtime, save_checkpoint, source_revision, validate_measurements, write_json,
)
from .traffic import baseline_metrics, decision_bound, learned_metrics, make_environment


class SeededEpisodes(gym.Wrapper):
    """Cycle through the configured training traffic in the same order for every policy."""

    def __init__(self, env, traffic_seeds, completed, duration):
        super().__init__(env)
        self.traffic_seeds = traffic_seeds
        self.completed = completed
        self.duration = duration
        self.episode_decisions = 0
        self.episode_return = 0.0

    def reset(self, *, seed=None, options=None):
        traffic_seed = self.traffic_seeds[self.completed % len(self.traffic_seeds)]
        state, info = self.env.reset(seed=seed, options={"sumo_seed": traffic_seed})
        if info["sumo_seed"] != traffic_seed:
            raise RuntimeError("The environment did not use the requested SUMO seed")
        self.episode_decisions = 0
        self.episode_return = 0.0
        self.raw_sum = 0.0
        return state, info

    def step(self, action):
        state, reward, terminated, truncated, info = self.env.step(action)
        self.episode_decisions += 1
        self.episode_return += float(reward)
        if "second_scores" in info:
            self.raw_sum += sum(info["second_scores"])
        if truncated:
            raise RuntimeError("The SUMO episode ended before reaching the configured horizon")
        if terminated:
            if info["sim_time_s"] != self.duration:
                raise RuntimeError("The SUMO episode ended before reaching the configured horizon")
            traffic_seed = self.traffic_seeds[self.completed % len(self.traffic_seeds)]
            self.completed += 1
            info["completed_episode"] = {
                "episode": self.completed, "traffic_seed": traffic_seed,
                "episode_decisions": self.episode_decisions, "return": self.episode_return,
                "traffic_metrics": info["traffic_metrics"],
            }
            if "second_scores" in info:
                info["completed_episode"]["raw_sum"] = self.raw_sum
        return state, reward, terminated, truncated, info


class _BudgetReached(Exception):
    """Stop before collecting another rollout, after the previous learner update."""


class TrainingCheckpoints(BaseCallback):
    """Record actual terminals, then save only after a native SB3 rollout update."""

    def __init__(self, directory, algorithm, training, env, previous, run_runtime, dataset, stopped=None,
                 progress=None):
        super().__init__()
        self.directory = directory
        self.dataset = dataset
        self.diagnostics = Diagnostics(directory, previous, algorithm)
        self.algorithm = algorithm
        self.training = training
        self.env = env
        self.records = [] if previous is None else previous["episodes"]
        self.saved_episodes = self.env.completed
        self.discarded = 0
        self.resume_count = 0
        if previous is not None:
            self.discarded = previous["discarded_decisions_on_resume"] + previous["partial_episode_decisions"]
            self.resume_count = previous["resume_count"] + 1
        self.run_runtime = run_runtime
        self.stopped = stopped
        self.progress = progress
        self.next_headroom_check = None

    def _on_step(self):
        self._check_parent()
        self._check_space()
        record = self.locals["infos"][0].get("completed_episode")
        if record is not None:
            self.records.append({**record, "decisions": self.num_timesteps})
            if self.training["tensorboard"]:
                # Emit each terminal without clearing SB3's pending update scalars.
                fields = {"completed_episodes": record["episode"], "episode_return": record["return"]}
                for name in ("mean_queue_vehicles", "arrived", "scheduled", "vehicle_time_loss_s", "teleports"):
                    value = record["traffic_metrics"].get(name)
                    if value is not None:
                        fields[name] = value
                for output in self.logger.output_formats:
                    if isinstance(output, TensorBoardOutputFormat):
                        for name, value in fields.items():
                            output.writer.add_scalar(f"traffic/{name}", value, self.num_timesteps)
        if self.progress is not None:
            self.progress.publish(self.env.completed, self.num_timesteps, self.env.episode_decisions)
        return True

    def _save_if_due(self):
        completed = self.env.completed
        if self.n_calls:
            self.diagnostics.capture(self.model, completed, self.resume_count)
        budget = self.training["episodes"]
        interval = self.training["checkpoint_every_episodes"]
        next_target = min(budget, (self.saved_episodes // interval + 1) * interval)
        if completed <= self.saved_episodes or completed < next_target:
            return
        save_checkpoint(self.directory, self.algorithm, self.model, {
            "completed_episodes": completed,
            "requested_episodes": budget,
            "overshoot_episodes": max(0, completed - budget),
            "decisions": self.model.num_timesteps,
            "partial_episode_decisions": self.env.episode_decisions,
            "discarded_decisions_on_resume": self.discarded,
            "resume_count": self.resume_count,
            "device": str(self.model.device),
            "training_elapsed_s": self.diagnostics.elapsed(),
            "diagnostic_bytes": self.diagnostics.sync(),
            "optimizer_updates": self.diagnostics.last,
            "runtime": self.run_runtime,
            "episodes": self.records,
        })
        if self.dataset:
            self.dataset.commit()
        self.saved_episodes = completed
        if self.progress is not None:
            self.progress.publish(completed, self.model.num_timesteps, self.env.episode_decisions, committed=True)
        print(f"Policy {self.directory.name} checkpoint saved after {completed} episodes", file=sys.stderr)

    def _on_rollout_start(self):
        self._check_parent()
        self._check_space()
        self._save_if_due()
        if self.env.completed >= self.training["episodes"]:
            raise _BudgetReached

    def _on_training_end(self):
        self._check_parent()
        self._check_space()
        self._save_if_due()

    def _check_parent(self):
        if self.stopped is not None and self.stopped.is_set():
            raise RuntimeError("The learner's coordinator stopped. Resume from the latest checkpoint.")

    def _check_space(self):
        now = monotonic()
        if self.next_headroom_check is None or now >= self.next_headroom_check:
            check_run_headroom(self.directory)
            self.next_headroom_check = now + 2


def _device(config):
    device = config["algorithm"]["device"]
    if device != "auto":
        selected = torch.device(device)
        if selected.type == "cuda" and not torch.cuda.is_available():
            raise ValueError(f"The configured device {device} requires CUDA")
    return device


def _require_tensorboard(training):
    if training["tensorboard"]:
        try:
            import_module("torch.utils.tensorboard")
        except ImportError as error:
            raise ValueError("Install the experiment dependencies with pip install 'junctionrl[experiment]'") from error


def _train_policy(run, config, seed, run_runtime, *, stopped=None):
    directory = policy_directory(run, seed)
    checkpoint, previous = latest_checkpoint(directory)
    training = config["training"]
    completed = 0 if previous is None else previous["completed_episodes"]
    recording = training.get("recording")
    progress = TrainingProgress.for_local_attempt(directory, seed, training["episodes"], previous)
    if progress is not None:
        progress.publish(completed, progress.committed_decisions, 0)
    if completed >= training["episodes"] and not recording:
        if progress is not None:
            progress.finish(previous)
        return previous
    _require_tensorboard(training)
    environment = config["environment"]
    name = config["algorithm"]["name"]
    algorithm = ALGORITHMS[name]
    spec = REGISTRY[name]
    options = {"profile": recording["profile"]} if recording else {}
    env = make_environment(environment, **options)
    dataset = None
    try:
        if recording:
            dataset = TrainingDataset(directory, manifest(run), seed, completed)
            dataset.open(env)
            if completed >= training["episodes"]:
                if progress is not None:
                    progress.finish(previous)
                return previous
            # A skipped episode should avoid collecting unused measurements.
            plain = make_environment(environment) if dataset.every > 1 else None
            env = recorder = TrainingRecorder(env, dataset, plain)
        if spec.masked:
            env = MaskedRequests(env)
        env = SeededEpisodes(env, training["traffic_seeds"], completed, environment["duration_s"])
        logging = None
        if training["tensorboard"]:
            log_directory = directory / "tensorboard"
            log_directory.mkdir(parents=True, exist_ok=True)
            logging = mkdtemp(prefix="attempt-", dir=log_directory)
        if checkpoint is None:
            model = algorithm(
                spec.policy, env, seed=seed, device=_device(config), tensorboard_log=logging,
                **model_parameters(config),
            )
        else:
            model = algorithm.load(checkpoint / "model.zip", env=env, device=_device(config), tensorboard_log=logging)
            if spec.off_policy:
                load_replay(model, checkpoint)
                if previous["partial_episode_decisions"]:
                    # The resumed episode starts from a reset. Prevent n-step
                    # replay from concatenating its rewards with the old prefix.
                    replay = model.replay_buffer
                    replay.dones[replay.pos - 1] = 1
                    replay.timeouts[replay.pos - 1] = 1
        if recording:
            recorder.model = model
        callback = TrainingCheckpoints(directory, name, training, env, previous, run_runtime, dataset, stopped,
                                       progress)
        # Keep the decision-based SB3 schedules on one upper bound across checkpoint resumes.
        total = training["episodes"] * decision_bound(environment) + callback.discarded
        # A large prior rollout can leave a partial episode after the latest completion.
        remaining = max(1, total - model.num_timesteps)
        try:
            callback.diagnostics.attach(model)
            model.learn(total_timesteps=remaining, callback=callback, reset_num_timesteps=False)
        except _BudgetReached:
            pass
        finally:
            callback.diagnostics.close()
            logger = getattr(model, "logger", None)
            if logger is not None:
                logger.close()
    finally:
        env.close()
    _, state = latest_checkpoint(directory)
    if state is None or state["completed_episodes"] < training["episodes"]:
        raise RuntimeError(f"Policy seed {seed} did not reach the configured episode budget")
    if progress is not None:
        progress.finish(state)
    return state


def _finished_checkpoints(run, config):
    checkpoints = {}
    for seed in config["training"]["policy_seeds"]:
        directory = policy_directory(run, seed)
        if not directory.is_dir():
            raise RuntimeError(f"Policy seed {seed} has an incomplete budget. Resume the run first.")
        # A coordinator may have crashed before its child noticed EOF.
        with lock_run(directory, initializing=True):
            checkpoint, state = latest_checkpoint(directory)
        if state is None or state["completed_episodes"] < config["training"]["episodes"]:
            raise RuntimeError(f"Policy seed {seed} has an incomplete budget. Resume the run first.")
        checkpoints[str(seed)] = checkpoint
    return checkpoints


def _measure(run, config, phase, run_runtime):
    checkpoints = _finished_checkpoints(run, config)
    checkpoint_names = {seed: checkpoint.name for seed, checkpoint in checkpoints.items()}
    output = run / f"{phase}.json"
    if phase == "validation" and output.exists():
        try:
            cached = read_json(output)
            if cached["checkpoints"] == checkpoint_names:
                validate_measurements(config, phase, cached)
                return
        except (ValueError, KeyError, TypeError, AttributeError):
            # A partial validation file is recoverable from the committed models.
            pass
    algorithm = ALGORITHMS[config["algorithm"]["name"]]
    models = {seed: algorithm.load(path / "model.zip", device=_device(config)) for seed, path in checkpoints.items()}
    environment = config["environment"]
    protocol = evaluation_protocol(config["evaluation"]) if phase == "evaluation" else {}
    references = protocol.get("reference_controllers", {})
    dropout = protocol.get("detector_dropout")
    pairs = []
    for traffic_seed in config[phase]["traffic_seeds"]:
        policies = {seed: learned_metrics(environment, traffic_seed, model) for seed, model in models.items()}
        baselines = {}
        if phase == "evaluation":
            baselines = {name: (baseline_metrics(environment, traffic_seed, name, reference=references[name])
                                if name in references else baseline_metrics(environment, traffic_seed, name))
                         for name in evaluation_reference_ids(protocol)}
        pair = {"traffic_seed": traffic_seed, "policies": policies, "baselines": baselines}
        if dropout is not None:
            from ..detector_fault import dropout_interval

            pair["dropout"] = {
                "interval_s": list(dropout_interval(dropout, traffic_seed)),
                "policies": {seed: learned_metrics(environment, traffic_seed, model, dropout=dropout)
                             for seed, model in models.items()},
                "baselines": {name: baseline_metrics(environment, traffic_seed, name,
                                                      reference=references.get(name), dropout=dropout)
                              for name in dropout_reference_ids(protocol)},
            }
        pairs.append(pair)
    result = {
        "schema_version": SCHEMA_VERSION, "phase": phase, "checkpoints": checkpoint_names,
        "runtime": run_runtime, "pairs": pairs,
    }
    if protocol:
        result["evaluation_protocol"] = protocol
    validate_measurements(config, phase, result)
    write_json(output, result)


def _leased_policy(run, config, seed, run_runtime, *, stopped=None):
    directory = policy_directory(run, seed)
    directory.mkdir(parents=True, exist_ok=True)
    with lock_run(directory, initializing=True):
        if stopped is None:
            return _train_policy(run, config, seed, run_runtime)
        if stopped.is_set():
            raise RuntimeError("The learner's coordinator stopped before training.")
        return _train_policy(run, config, seed, run_runtime, stopped=stopped)


def _worker_count(config, workers):
    from .worker_limits import check_worker_limit

    check_worker_limit(workers)
    effective = min(workers, len(config["training"]["policy_seeds"]))
    if effective > 1 and config["algorithm"]["device"] != "cpu":
        raise ValueError("Parallel learners require algorithm.device: cpu")
    return effective


def _stop_workers(active):
    """Ask every owned worker to stop before waiting on any one of them."""
    for process in active.values():
        process.stdin.close()
    deadline = monotonic() + 3
    for process in active.values():
        try:
            process.wait(timeout=max(0, deadline - monotonic()))
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def _parallel_policies(run, seeds, workers):
    """Schedule independent seeds without sharing models, simulator state or RNGs."""
    pending = deque(seeds)
    active, errors = {}, {}
    env = dict(os.environ, OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               NUMEXPR_NUM_THREADS="1")
    session = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
               else {"start_new_session": True})
    cancellation = os.environ.get("JUNCTIONRL_LOCAL_CANCEL_FILE")
    stop = Path(cancellation) if cancellation else None
    try:
        while pending or active:
            if stop is not None and stop.exists():
                raise RuntimeError("The local study was cancelled. Resume from the latest checkpoints.")
            while pending and len(active) < workers:
                if stop is not None and stop.exists():
                    raise RuntimeError("The local study was cancelled. Resume from the latest checkpoints.")
                seed = pending.popleft()
                try:
                    active[seed] = subprocess.Popen(
                        [sys.executable, "-B", "-m", "junctionrl.experiments.policy_worker",
                         str(run.resolve()), str(seed)], stdin=subprocess.PIPE, stdout=2, env=env, **session)
                except OSError as error:
                    errors[seed] = f"worker launch failed ({error})"
            for seed, process in list(active.items()):
                code = process.poll()
                if code is not None:
                    process.stdin.close()
                    del active[seed]
                    if code:
                        errors[seed] = f"worker exited with status {code}"
            if active:
                sleep(0.05)
    finally:
        _stop_workers(active)
    if errors:
        failures = ", ".join(f"{seed}: {errors[seed]}" for seed in seeds if seed in errors)
        raise RuntimeError(f"Parallel learner failures ({failures}). See stderr and resume the run.")


def _continue(run, config, workers=1):
    run_runtime = runtime()
    policies = []
    seeds = config["training"]["policy_seeds"]
    if workers > 1:
        _parallel_policies(run, seeds, workers)
        _finished_checkpoints(run, config)
    for seed in seeds:
        if workers > 1:
            _, state = latest_checkpoint(policy_directory(run, seed))
        else:
            state = _leased_policy(run, config, seed, run_runtime)
        policy = {
            "policy_seed": seed, "completed_episodes": state["completed_episodes"],
            "decisions": state["decisions"], "overshoot_episodes": state["overshoot_episodes"],
        }
        if "recording" in config["training"]:
            policy["experience"] = str(policy_directory(run, seed) / "experience")
        policies.append(policy)
    _measure(run, config, "validation", run_runtime)
    return {"run": str(run), "policies": policies, "validation": str(run / "validation.json")}


def train(run, config, *, workers=1):
    """Create a run. An explicit worker count changes scheduling only."""
    workers = _worker_count(config, workers)
    REGISTRY[config["algorithm"]["name"]].resolve()
    _require_tensorboard(config["training"])
    _device(config)
    check_run_headroom(run)
    run.mkdir(parents=True, exist_ok=True)
    if any(path.name != ".lock" for path in run.iterdir()):
        raise ValueError(f"{run} already contains a run or other files. Use resume or choose a new directory.")
    with lock_run(run, initializing=True):
        if any(path.name != ".lock" for path in run.iterdir()):
            raise ValueError(f"{run} already contains a run or other files. Use resume or choose a new directory.")
        write_json(run / "manifest.json", {
            "schema_version": SCHEMA_VERSION, "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "config": config, "runtime": runtime(), "source_revision": source_revision(),
        })
        return _continue(run, config, workers)


def _continuation_config(run):
    document = manifest(run)
    config = document["config"]
    if document["runtime"].get("lane_occupancy_unit") != "fraction":
        recording = config["training"].get("recording") or {}
        if (config["environment"]["reward"] == "downstream_occupancy"
                or recording.get("profile") == "diagnostic"):
            raise ValueError("Earlier runs used a different downstream occupancy scale. "
                             "Keep the original records and start a new run.")
    return config


def resume(run, *, workers=1):
    """Resume the saved definition using the requested local worker count."""
    check_run_headroom(run)
    with lock_run(run):
        config = _continuation_config(run)
        return _continue(run, config, _worker_count(config, workers))


def validate_checkpoints(run, *, refresh_final_validation=False):
    """Score retained training checkpoints without consuming held-out test traffic."""
    from .evidence import validate_final_scores

    with lock_run(run):
        config = _continuation_config(run)
        latest = _finished_checkpoints(run, config)
        algorithm = ALGORITHMS[config["algorithm"]["name"]]
        seeds = config["validation"]["traffic_seeds"]
        rows = []
        for seed, final in latest.items():
            for path, count, decisions in retained_checkpoints(final):
                model = algorithm.load(path / "model.zip", device=_device(config))
                for traffic in seeds:
                    metrics = learned_metrics(config["environment"], traffic, model)
                    rows.append(dict(policy_seed=int(seed), checkpoint=path.name,
                                     completed_episodes=count, decisions=decisions,
                                     traffic_seed=traffic, metrics=metrics))
        output = run / "checkpoint-validation.json"
        final_path = run / "validation.json"
        names = {seed: path.name for seed, path in latest.items()}
        run_runtime = runtime()
        result = {"validation": str(output), "measurements": len(rows)}
        if refresh_final_validation:
            final_metrics = {(str(row["policy_seed"]), row["traffic_seed"]): row["metrics"]
                             for row in rows if row["checkpoint"] == names[str(row["policy_seed"])]}
            final = dict(schema_version=SCHEMA_VERSION, phase="validation", checkpoints=names,
                         runtime=run_runtime, pairs=[
                             dict(traffic_seed=traffic, policies={seed: final_metrics[seed, traffic]
                                                                 for seed in names}, baselines={})
                             for traffic in seeds
                         ])
            validate_final_scores(config, final, names, rows)
            history = run / "validation-history" / uuid4().hex
            previous = [path for path in (final_path, output) if path.is_file()]
            if previous:
                if history.parent.resolve() != run.resolve() / history.parent.name:
                    raise ValueError("Validation history cannot use a redirected directory.")
                history.mkdir(parents=True)
                for path in previous:
                    copyfile(path, history / path.name)
                result["previousValidation"] = str(history)
            write_json(final_path, final)
        elif final_path.is_file():
            try:
                validate_final_scores(config, read_json(final_path), names, rows)
            except (ValueError, KeyError, TypeError) as error:
                raise ValueError("Cached final validation differs from current checkpoint scoring. "
                                 "Review the mismatch before using --refresh-final-validation.") from error
        write_json(output, dict(phase="validation", checkpoints=names, runtime=run_runtime, pairs=rows))
    return result


def evaluate(run):
    with lock_run(run):
        _measure(run, _continuation_config(run), "evaluation", runtime())
    return {"run": str(run), "evaluation": str(run / "evaluation.json")}
