"""Publish recorded training episodes alongside durable learner checkpoints."""

from dataclasses import asdict
from hashlib import sha256
import json
import os
import re
from uuid import uuid4

import gymnasium as gym

from ..collection import transition_row
from ..dataset import Dataset, DatasetWriter, RecordingLimitError
from .algorithms import REGISTRY
from .storage import lock_run, write_json


class TrainingDataset:
    """Spool episodes to disk, then publish the committed prefix on save or recovery."""

    def __init__(self, directory, run_manifest, seed, completed):
        config = run_manifest["config"]
        environment = config["environment"]
        recording = config["training"]["recording"]
        self.every = recording["every_episodes"]
        self.name = config["algorithm"]["name"]
        self.prefix = f"{self.name}:{seed}:"
        self.path = directory / "experience"
        self.limit = recording.get("byte_limit")
        self.metadata = dict(
            **environment, duration=environment["duration_s"], controller=self.name, policy_seed=seed,
            profile=recording["profile"], every_episodes=self.every,
            policy=config["algorithm"], exploration="training", runtime=run_manifest["runtime"],
            source=run_manifest["source_revision"],
            config_sha256=sha256(json.dumps(config, sort_keys=True).encode()).hexdigest(),
        )
        if "interval_reward" in environment:
            self.metadata["reward"] = "interval/" + environment["interval_reward"]["objective"]
        self.completed = completed

    def open(self, env):
        self.metadata["timing"] = asdict(env.unwrapped.timing)
        DatasetWriter(self.path, self.metadata, byte_limit=self.limit)
        self.staging = DatasetWriter(self.path / ".pending", self.metadata, byte_limit=self.limit, check_volume=True)
        self.published = sum(p.stat().st_size for p in self.path.iterdir() if p.is_file())
        expected = {self.prefix + str(i) for i in range(self.every, self.completed + 1, self.every)}
        committed = Dataset(self.path).ids()
        pending = Dataset(self.staging.path).ids()
        if committed - expected or expected - committed - pending or committed & pending:
            raise ValueError("Training dataset and checkpoint disagree. Restore the matching dataset.")
        for name in pending - expected:
            # A learner may have stopped between an episode end and a rollout update.
            # Keep its uncommitted data separate from subsequently regenerated rows.
            path = self.staging.path / _filename(name)
            path.rename(self.staging.path / f"{uuid4().hex}.discarded")
        self.commit()

    def stage(self, number, traffic_seed, rows):
        self.staging.limit = None if self.limit is None else self.limit - self.published
        scenario = self.metadata["scenario"]
        try:
            self.staging.write_episode(self.prefix + str(number), rows, seed=traffic_seed,
                                       family=f"{scenario}:{traffic_seed}")
        except RecordingLimitError as error:
            attempt = os.environ.get("JUNCTIONRL_LOCAL_ATTEMPT", "")
            if self.limit is not None and self.limit > 0 and re.fullmatch(r"[0-9a-f]{32}", attempt):
                try:
                    write_json(self.path.parent / "recording-blocked.json", dict(
                        schemaVersion=1, attemptId=attempt, totalCapBytes=self.limit,
                        requiredBytes=self.published + error.required_bytes, additionalBytes=error.additional_bytes,
                        policySeed=self.metadata["policy_seed"],
                    ))
                except OSError:
                    # Keep reporting the cap even when its observation cannot be written.
                    pass
            raise

    def commit(self):
        with lock_run(self.path):
            for source in self.staging.path.glob("*.episode"):
                target = self.path / source.name
                if target.exists():
                    raise ValueError(f"Conflicting training block {target}")
                source.rename(target)
                self.published += target.stat().st_size


def _filename(episode_id):
    return sha256(episode_id.encode()).hexdigest() + ".episode"


class TrainingRecorder(gym.Wrapper):
    """Collect the requested action, real indications and contemporaneous policy identity."""

    def __init__(self, env, dataset, plain):
        super().__init__(env)
        self.measured, self.plain = env, plain
        self.dataset = dataset
        self.number = dataset.completed
        self.masked = REGISTRY[dataset.name].masked
        self.model = None

    def reset(self, **kwargs):
        self.record = (self.number + 1) % self.dataset.every == 0
        self.env = self.measured if self.record else self.plain
        self.state, info = self.env.reset(**kwargs)
        self.traffic_seed = info["sumo_seed"]
        self.rows = []
        return self.state, info

    def step(self, action):
        if self.record:
            base = self.unwrapped
            constraints = base.decision_constraints()
            if self.masked:
                mask = base.request_mask()
        state, reward, done, truncated, info = self.env.step(action)
        if self.record:
            row = transition_row(self.state, action, constraints, state, reward, done, truncated, info)
            row["policy_updates"] = self.model._n_updates
            row["policy_decisions"] = self.model.num_timesteps
            if self.masked:
                row["action_mask"] = mask
            if hasattr(self.model, "exploration_rate"):
                row["warmup_random"] = self.model.num_timesteps < self.model.learning_starts
                row["epsilon"] = 1.0 if row["warmup_random"] else float(self.model.exploration_rate)
            self.rows.append(row)
        self.state = state
        if done:
            self.number += 1
            if self.record:
                self.dataset.stage(self.number, self.traffic_seed, self.rows)
        return state, reward, done, truncated, info
