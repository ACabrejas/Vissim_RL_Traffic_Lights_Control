"""Scalar histories at native SB3 update boundaries."""

import json
from math import isfinite
from numbers import Real
import os
import sys
from time import perf_counter


def _peak_rss():
    """High-water mark for the learner process, including prior work in this process."""
    if sys.platform in ("linux", "darwin"):
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1024 if sys.platform == "linux" else 1)
    if sys.platform == "win32":
        try:
            import psutil
        except ImportError:
            return None
        try:
            return psutil.Process().memory_info().peak_wset
        except (psutil.Error, OSError):
            return None
    return None


def _probe_values(model):
    """Read recent observations directly from replay, without sampling a minibatch."""
    import numpy as np
    import torch

    buffer = model.replay_buffer
    count = min(buffer.size(), 32)
    if not count:
        return {}
    indices = (buffer.pos - 1 - np.arange(count)) % buffer.buffer_size
    observations = torch.as_tensor(buffer.observations[indices, 0], device=model.device)
    quantiles = hasattr(model, "quantile_net")
    net = model.quantile_net if quantiles else model.q_net
    mode = net.training
    try:
        net.eval()
        with torch.no_grad():
            output = net(observations)
            q = output.mean(dim=1) if quantiles else output
            values = {"probe/q_mean": q.mean().item(), "probe/q_min": q.min().item(),
                      "probe/q_max": q.max().item(), "probe/sample_count": count}
            levels = (5, 25, 50, 75, 95)
            percentiles = np.percentile(q.cpu().numpy(), levels)
            values.update({f"probe/q_p{p:02d}": float(v) for p, v in zip(levels, percentiles)})
            if quantiles:
                values["probe/quantile_sd"] = output.std(dim=1, unbiased=False).mean().item()
                # Head i estimates tau=(i+0.5)/N. Sorting would conceal quantile crossings.
                means = output.mean(dim=(0, 2)).tolist()
                values.update({f"probe/quantile_{i:03d}": v for i, v in enumerate(means)})
            return values
    finally:
        net.train(mode)


class Diagnostics:
    """Checkpoint the committed byte offset so replayed updates do not count twice."""

    def __init__(self, directory, previous, algorithm):
        self.algorithm = algorithm
        self.path = directory / "diagnostics.jsonl"
        directory.mkdir(parents=True, exist_ok=True)
        self.offset = (previous or {}).get("diagnostic_bytes", 0)
        if self.offset and (not self.path.exists() or self.path.stat().st_size < self.offset):
            raise ValueError("The diagnostics file is shorter than its checkpoint")
        self.handle = self.path.open("a+b")
        self.handle.truncate(self.offset)
        self.handle.seek(self.offset)
        self.last = (previous or {}).get("optimizer_updates", 0)
        self.started = perf_counter()
        self.prior_time = (previous or {}).get("training_elapsed_s", 0)
        self.prior_steps = (previous or {}).get("decisions", 0)
        self.buffer = None
        self.lengths = []
        self.slots = self.starts = 0

    def elapsed(self):
        return self.prior_time + (perf_counter() - self.started)

    def attach(self, model):
        """Inspect the actual recurrent samples without requesting a second shuffle."""
        if self.algorithm != "recurrent_ppo":
            return
        self.buffer = model.rollout_buffer
        original = self.buffer.get

        def observed(*args, **kwargs):
            for batch in original(*args, **kwargs):
                sequences = batch.lstm_states.pi[0].shape[1]
                mask = batch.mask.reshape(sequences, -1)
                self.lengths.extend(mask.sum(1).tolist())
                self.slots += mask.numel()
                self.starts += int((batch.episode_starts * batch.mask).sum().item())
                yield batch

        self.buffer.get = observed

    def _resources(self, model, seconds):
        values = {"resource/training_s": self.prior_time + seconds}
        if seconds > 0:
            values["resource/decisions_per_s"] = (model.num_timesteps - self.prior_steps) / seconds
        memory = _peak_rss()
        if memory is not None:
            values["resource/peak_process_bytes"] = memory
        if str(getattr(model, "device", "")).startswith("cuda"):
            import torch
            values["resource/peak_cuda_allocated_bytes"] = torch.cuda.max_memory_allocated(model.device)
        return values

    def capture(self, model, completed, attempt):
        updates = int(model._n_updates)
        if updates <= self.last:
            return
        seconds = perf_counter() - self.started
        values, invalid = self._resources(model, seconds), []
        if self.lengths:
            values.update({"sequence/count": len(self.lengths),
                           "sequence/min": min(self.lengths), "sequence/max": max(self.lengths),
                           "sequence/mean": sum(self.lengths) / len(self.lengths),
                           "sequence/episode_starts": self.starts,
                           "sequence/padding_fraction": 1 - sum(self.lengths) / self.slots})
            self.lengths.clear()
            self.slots = self.starts = 0
        for name, value in model.logger.name_to_value.items():
            if name.startswith(("train/", "rollout/")) and isinstance(value, Real):
                if isfinite(value):
                    values[name] = float(value)
                else:
                    invalid.append(name)
        # Custom agents contribute their native metrics without an extra network forward.
        if self.algorithm in ("dqn", "qrdqn") and (not self.last or updates // 100 > self.last // 100):
            for name, value in _probe_values(model).items():
                if isfinite(value):
                    values[name] = value
                else:
                    invalid.append(name)
        row = dict(decisions=model.num_timesteps, updates=updates, completed_episodes=completed,
                   attempt=attempt, elapsed_s=seconds, metrics=values)
        if invalid:
            row["nonfinite"] = sorted(invalid)
        self.handle.write((json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n").encode())
        self.handle.flush()
        self.last = updates

    def sync(self):
        os.fsync(self.handle.fileno())
        return self.handle.tell()

    def close(self):
        if self.buffer is not None:
            del self.buffer.get
            self.buffer = None
        self.handle.close()
