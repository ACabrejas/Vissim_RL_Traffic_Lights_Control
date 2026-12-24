"""Small CPU reference learners for recorded observations and discrete stage requests.

Import this module with the batch extra installed. No simulator is imported.
"""

from collections import Counter
from copy import deepcopy
import hashlib
import json
from math import hypot, isfinite, sqrt
from numbers import Integral
from pathlib import Path
from tempfile import NamedTemporaryFile

import torch
from torch import nn
from torch.nn import functional as F

from .junctions import JUNCTIONS
from .offline import FamilySplit, OfflineData
from .scenarios import SCENARIOS

METHODS = ("bc", "fqi", "cql", "bcq", "iql", "fqe")


def _heads(method, width, n_actions):
    def net(outputs):
        return nn.Sequential(nn.Linear(width, 64), nn.ReLU(), nn.Linear(64, outputs))

    heads = nn.ModuleDict()
    if method != "bc":
        heads["q"] = net(n_actions)
    if method in ("bc", "bcq", "iql"):
        heads["policy"] = net(n_actions)
    if method == "iql":
        heads["value"] = net(1)
    return heads


def _support(logits, threshold):
    probabilities = logits.softmax(dim=1)
    return probabilities >= threshold * probabilities.amax(dim=1, keepdim=True)


def _requested(logits, q, threshold):
    """BCQ keeps requests with likelihood at least threshold times the modal likelihood."""
    mask = _support(logits, threshold)
    return q.masked_fill(~mask, -torch.inf).argmax(dim=1)


def _choice(heads, state, config):
    method = config["method"]
    if method == "fqe":
        raise ValueError("FQE estimates the supplied policy. It cannot select actions.")
    if method in ("bc", "iql"):
        return heads["policy"](state).argmax(dim=1)
    q = heads["q"](state)
    if method == "bcq":
        return _requested(heads["policy"](state), q, config["threshold"])
    return q.argmax(dim=1)


def _action_index(action, n):
    if isinstance(action, bool) or not isinstance(action, Integral) or not 0 <= action < n:
        raise ValueError(f"Expected one discrete request in [0, {n})")
    return int(action)


def _states(values, width):
    try:
        states = torch.as_tensor(values, dtype=torch.float32)
    except (TypeError, RuntimeError, ValueError, OverflowError) as exc:
        raise ValueError("Expected equal-width numeric observations") from exc
    if (states.ndim != 2 or states.shape[1] != width or not torch.isfinite(states).all()):
        raise ValueError(f"Expected finite flat observations of width {width}")
    return states


class BatchModel:
    """A callable deterministic policy, or a fixed-policy Q estimator for FQE."""

    def __init__(self, heads, config, split, mean, scale, history):
        self._heads = heads.eval()
        self.config, self.split, self.history = config, split, history
        self._mean, self._scale = mean, scale

    def _normalise(self, states):
        return (states - self._mean) / self._scale

    def _input(self, observation):
        return self._normalise(_states([list(observation)], self.config["width"]))

    @torch.no_grad()
    def __call__(self, observation):
        """Return one stage request from an observation in its original units."""
        return int(_choice(self._heads, self._input(observation), self.config).item())

    @torch.no_grad()
    def action_values(self, observation):
        """Return estimated Q values in request order. Some requests may be unsupported."""
        if self.config["method"] == "bc":
            raise ValueError("Behavioural cloning has no Q estimates")
        estimates = self._heads["q"](self._input(observation))[0].tolist()
        return tuple(v * self.config["reward_divisor"] for v in estimates)

    def save(self, path):
        """Atomically save inference weights, normalisation, provenance and history."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temp = Path(handle.name)
        try:
            torch.save(dict(version=2, config=self.config, history=self.history,
                            split={k: sorted(getattr(self.split, k))
                                   for k in ("train", "validation", "evaluation")},
                            mean=self._mean, scale=self._scale, weights=self._heads.state_dict()), temp)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def load(path):
    """Load a trusted local batch model for CPU inference."""
    state = torch.load(path, map_location="cpu", weights_only=True)
    if state["version"] not in (1, 2) or state["config"]["method"] not in METHODS:
        raise ValueError("Unsupported batch model")
    cfg = state["config"]
    if state["version"] == 1:
        cfg.update(reward_scale="recorded", reward_divisor=1.0)
    with torch.random.fork_rng(devices=[]):
        heads = _heads(cfg["method"], cfg["width"], cfg["n_actions"])
    heads.load_state_dict(state["weights"])
    split = FamilySplit(**{k: frozenset(v) for k, v in state["split"].items()})
    return BatchModel(heads, cfg, split, state["mean"], state["scale"], state["history"])


def _compatibility(data, n_actions):
    # A matching vector width cannot establish equivalent observation or action semantics.
    fields = ("scenario", "stage_indices", "timing", "decision_s", "reward", "reward_parameters",
              "scale", "discount_horizon_s", "interval_reward")
    specs = [{k: d.metadata.get(k) for k in fields} for d in data.datasets]
    if not specs or any(spec != specs[0] for spec in specs):
        raise ValueError("Select datasets with one scenario, timing, action and reward definition")
    spec = specs[0]
    scenario = spec["scenario"]
    expected = None
    if spec["stage_indices"] is not None:
        expected = len(spec["stage_indices"])
    elif scenario in JUNCTIONS:
        expected = len(JUNCTIONS[scenario].stages)
    elif scenario in SCENARIOS:
        expected = 2
    if expected is not None and n_actions != expected:
        raise ValueError(f"{scenario} requires n_actions={expected}")
    return spec


def _prepare(data, split, config):
    """Fit observation statistics on training observations only, with bounded memory."""
    count, counts = 0, Counter()
    reward_norm = 0.0
    digest = hashlib.sha256()
    for rows in data.batches(1024, families=split.train):
        if count == 0:
            sample = rows[0]["observation"]
            if not isinstance(sample, list) or not sample:
                raise ValueError("Expected non-empty flat observations")
            width = config["width"] = len(sample)
            sums = torch.zeros(width, dtype=torch.float64)
            squares = torch.zeros_like(sums)
        x = _states([r["observation"] for r in rows], width).double()
        _states([r["next_observation"] for r in rows], width)
        sums += x.sum(dim=0)
        squares += x.square().sum(dim=0)
        count += len(rows)
        for row in rows:
            counts[_action_index(row["action"], config["n_actions"])] += 1
            if config["reward_scale"] == "rms":
                reward_norm = hypot(reward_norm, row["reward"])
            sample = [row[k] for k in ("observation", "next_observation", "action", "reward",
                                        "duration_s", "terminated", "truncated")]
            digest.update(json.dumps(sample, separators=(",", ":")).encode())
    if not count:
        raise ValueError("Empty training partition")
    divisor = reward_norm / sqrt(count) if reward_norm else 1.0
    if not isfinite(divisor) or divisor <= 0:
        raise ValueError("Invalid training reward scale")
    config.update(rows=count, training_sha256=digest.hexdigest(), reward_divisor=divisor,
                  action_counts=[counts[i] for i in range(config["n_actions"])])
    mean = sums / count
    # A scale floor of one protects rare flags and constant lanes.
    scale = (squares / count - mean.square()).clamp_min(1).sqrt()
    return mean.float(), scale.float()


def _gather(q, action):
    return q.gather(1, action[:, None]).squeeze(1)


@torch.no_grad()
def _target(heads, frozen, successor, reward, discount, config, next_actions):
    method = config["method"]
    if method == "iql":
        continuation = frozen["value"](successor).squeeze(1)
    else:
        q = frozen["q"](successor)
        if method == "fqe":
            continuation = _gather(q, next_actions)
        elif method == "bcq":
            continuation = _gather(q, _choice(heads, successor, config))
        else:
            continuation = q.amax(dim=1)
    return reward + discount * continuation


def _losses(model, frozen, rows, target_policy, diagnostics=None):
    cfg, heads = model.config, model._heads
    method = cfg["method"]
    x = model._normalise(_states([r["observation"] for r in rows], cfg["width"]))
    action = torch.tensor([_action_index(r["action"], cfg["n_actions"]) for r in rows])
    if method in ("bc", "bcq"):
        logits = heads["policy"](x)
        if diagnostics is not None:
            diagnostics["cloning_accuracy"] = (logits.argmax(1) == action).float().mean()
            if method == "bcq":
                mask = _support(logits, cfg["threshold"])
                diagnostics["support_size"] = mask.float().sum(1).mean()
                diagnostics["supported_fraction"] = _gather(mask, action).float().mean()
    if method == "bc":
        return {"policy_loss": F.cross_entropy(logits, action)}
    successor = model._normalise(_states([r["next_observation"] for r in rows], cfg["width"]))
    # A truncated trajectory still supplies a valid successor for bootstrapping.
    discount = torch.tensor([0.0 if r["terminated"] else cfg["gamma_per_second"] ** r["duration_s"]
                             for r in rows])
    reward = torch.tensor([r["reward"] / cfg["reward_divisor"] for r in rows], dtype=torch.float32)
    next_actions = None
    if method == "fqe":
        next_actions = torch.tensor([
            _action_index(target_policy(tuple(r["next_observation"])), cfg["n_actions"])
            if not r["terminated"] else 0 for r in rows])
    target = _target(heads, frozen, successor, reward, discount, cfg, next_actions)
    q = heads["q"](x)
    observed = _gather(q, action)
    losses = {"q_loss": F.mse_loss(observed, target)}
    if method == "cql":
        losses["conservative_penalty"] = cfg["alpha"] * (q.logsumexp(1) - observed).mean()
    elif method == "bcq":
        losses["behaviour_loss"] = F.cross_entropy(logits, action)
    elif method == "iql":
        residual = _gather(frozen["q"](x), action) - heads["value"](x).squeeze(1)
        weights = torch.where(residual >= 0, cfg["expectile"], 1 - cfg["expectile"])
        losses["value_loss"] = (weights * residual.square()).mean()
        importance = (cfg["beta"] * residual.detach()).exp().clamp(max=100)
        if diagnostics is not None:
            diagnostics["weight_cap_fraction"] = (importance >= 100).float().mean()
        nll = F.cross_entropy(heads["policy"](x), action, reduction="none")
        losses["policy_loss"] = (importance * nll).mean()
    return losses


@torch.no_grad()
def _validate(model, data, target_policy):
    """Measure fixed-point residuals and imitation on disjoint validation families."""
    totals = Counter()
    count = 0
    for rows in data.batches(model.config["batch_size"], families=model.split.validation):
        metrics = {}
        metrics.update(_losses(model, model._heads, rows, target_policy, metrics))
        count += len(rows)
        totals.update({k: v.item() * len(rows) for k, v in metrics.items()})
        totals["unseen_request_fraction"] += sum(model.config["action_counts"][r["action"]] == 0 for r in rows)
    if not count or not all(isfinite(value) for value in totals.values()):
        raise ValueError("Empty validation partition or non-finite validation metrics")
    return {f"validation/{k}": v / count for k, v in totals.items()}


def fit(data: OfflineData, method: str, *, n_actions: int, seed=7, epochs=10, batch_size=64,
        learning_rate=0.001, gamma_per_second=0.99, held_out=0.2, validation=0.0,
        target_policy=None, target_name=None, reward_scale="recorded", **options) -> BatchModel:
    """Fit on training families only. FQE requires a deterministic callable target policy."""
    if method not in METHODS:
        raise ValueError(f"Choose one of {METHODS}")
    if reward_scale not in ("recorded", "rms") or (method == "bc" and reward_scale != "recorded"):
        raise ValueError("Use recorded rewards, or rms for a value learner")
    for name, value in (("n_actions", n_actions), ("epochs", epochs), ("batch_size", batch_size)):
        if type(value) is not int or value < (2 if name == "n_actions" else 1):
            raise ValueError(f"Invalid {name}")
    if type(seed) is not int or not 0 <= seed < 2**63:
        raise ValueError("Use a nonnegative integer seed below 2**63")
    if method == "fqe":
        if not callable(target_policy) or not isinstance(target_name, str) or not target_name.strip():
            raise ValueError("FQE needs a deterministic target_policy and its target_name")
    elif target_policy is not None or target_name is not None:
        raise ValueError("Only FQE accepts a target policy")
    defaults = {"bcq": {"threshold": 0.3}, "iql": {"expectile": 0.7, "beta": 3.0},
                "cql": {"alpha": 1.0}}.get(method, {})
    if set(options) - defaults.keys():
        raise ValueError(f"Unsupported options for {method}: {sorted(set(options) - defaults.keys())}")
    params = {**defaults, **options}
    for name, value in dict(learning_rate=learning_rate, gamma_per_second=gamma_per_second, **params).items():
        if (type(value) not in (float, int) or not isfinite(value) or value <= 0
                or (name in ("threshold", "gamma_per_second") and value > 1)
                or (name == "expectile" and value >= 1)):
            raise ValueError(f"Invalid {name}")
    split = data.split(seed=seed, held_out=held_out, validation=validation)
    config = dict(method=method, n_actions=n_actions, seed=seed, epochs=epochs, batch_size=batch_size,
                  learning_rate=learning_rate, gamma_per_second=gamma_per_second, held_out=held_out,
                  validation=validation, target_name=target_name, torch_version=str(torch.__version__),
                  reward_scale=reward_scale,
                  task=_compatibility(data, n_actions), **params)
    mean, scale = _prepare(data, split, config)
    with torch.random.fork_rng(devices=[]):
        torch.random.default_generator.manual_seed(seed)
        heads = _heads(method, config["width"], n_actions)
        model = BatchModel(heads, config, split, mean, scale, [])
        heads.train()
        optimiser = torch.optim.Adam(heads.parameters(), lr=learning_rate)
        for epoch in range(epochs):
            frozen = deepcopy(heads).requires_grad_(False) if method != "bc" else None
            totals = Counter()
            seen = 0
            for block in data.batches(batch_size * 8, families=split.train):
                seen += len(block)
                order = torch.randperm(len(block)).tolist()
                for i in range(0, len(block), batch_size):
                    rows = [block[j] for j in order[i:i + batch_size]]
                    diagnostics = {}
                    losses = _losses(model, frozen, rows, target_policy, diagnostics)
                    losses["loss"] = sum(losses.values())
                    if not torch.isfinite(losses["loss"]):
                        raise ValueError("Non-finite loss. Check rewards and optimisation settings.")
                    optimiser.zero_grad()
                    losses["loss"].backward()
                    nn.utils.clip_grad_norm_(heads.parameters(), 10, error_if_nonfinite=True)
                    optimiser.step()
                    totals.update({k: v.item() * len(rows) for k, v in losses.items()})
                    totals.update({k: v.item() * len(rows) for k, v in diagnostics.items()})
            if seen != config["rows"]:
                raise ValueError("Dataset size changed during fitting")
            history = dict(epoch=epoch + 1, **{k: v / config["rows"] for k, v in totals.items()})
            if split.validation:
                heads.eval()
                history.update(_validate(model, data, target_policy))
                heads.train()
            model.history.append(history)
    heads.eval()
    return model
