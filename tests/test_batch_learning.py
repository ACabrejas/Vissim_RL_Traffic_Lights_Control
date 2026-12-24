"""Offline references use synthetic records and CPU tensors only."""

import math
import sys
from pathlib import Path
import subprocess

import pytest

torch = pytest.importorskip("torch", minversion="2.6")

from junctionrl.batch_learning import METHODS, _losses, _requested, fit, load
from junctionrl.dataset import DatasetWriter
from junctionrl.offline import OfflineData


def decision(action, **changes):
    row = dict(observation=[3, 1], next_observation=[2, 0], time_s=0, duration_s=3,
               action=action, reward=2.0, executed=[], terminated=True, truncated=False)
    return {**row, **changes}


def collection(path, *, scenario="fixture", modify=None, **metadata):
    writer = DatasetWriter(path, {"scenario": scenario, "reward": "fixture", **metadata})
    for i in range(10):
        rows = [decision(i % 2, observation=[i, 0])]
        if modify is not None:
            modify(i, rows[0])
        writer.write_episode(str(i), rows, seed=i, family=f"root-{i}")
        writer.write_episode(f"{i}a", [decision(1 - i % 2)], seed=i, family=f"root-{i}",
                             parent=str(i), branch="alternate")
        writer.write_episode(f"{i}b", [decision(1 - i % 2)], seed=i, family=f"same-seed-{i}")
    return OfflineData([path])


@pytest.mark.parametrize("change", [{"scale": 2}, {"discount_s": 15}])
def test_nested_interval_reward_compatibility(tmp_path, change):
    interval = dict(objective="queue", scale=1, discount_s=30)
    for path, options in (("a", interval), ("b", {**interval, **change}), ("c", interval)):
        collection(tmp_path / path, reward="interval/queue", interval_reward=options)
    with pytest.raises(ValueError, match="reward definition"):
        fit(OfflineData([tmp_path / "a", tmp_path / "b"]), "fqi", n_actions=2, epochs=1)
    model = fit(OfflineData([tmp_path / "a", tmp_path / "c"]), "fqi", n_actions=2, epochs=1)
    assert model.config["task"]["interval_reward"] == interval


@pytest.mark.parametrize("method", METHODS)
def test_fit_round_trip_determinism_and_family_partitions(method, tmp_path):
    data = collection(tmp_path / "one")
    options = dict(n_actions=2, epochs=2, batch_size=4, validation=0.2)
    if method == "fqe":
        options.update(target_policy=lambda _: 1, target_name="constant-1")

    state = torch.random.get_rng_state()
    model = fit(data, method, **options)
    assert torch.equal(state, torch.random.get_rng_state())
    assert model.config["rows"] == sum(model.config["action_counts"]) == 18
    assert len(model.history) == 2
    assert all(math.isfinite(x) for epoch in model.history for x in epoch.values())
    last = model.history[-1]
    assert last["validation/unseen_request_fraction"] == 0
    if method in ("bc", "bcq"):
        assert 0 <= last["validation/cloning_accuracy"] <= 1
    if method == "bcq":
        assert 1 <= last["validation/support_size"] <= 2
        assert 0 <= last["validation/supported_fraction"] <= 1
    if method == "iql":
        assert 0 <= last["weight_cap_fraction"] <= 1
    if method == "cql":
        assert last["validation/conservative_penalty"] >= 0
    for group in [model.split.train, model.split.validation, model.split.evaluation]:
        assert group
        for i in range(10):
            assert (f"root-{i}" in group) == (f"same-seed-{i}" in group)

    # Changing an evaluation observation must not affect scaling, hashes or training.
    def change_held_out(i, row):
        if f"root-{i}" in model.split.evaluation:
            row["observation"] = [10000, -10000]

    other = fit(collection(tmp_path / "two", modify=change_held_out), method, **options)
    assert other.config == model.config and other.history == model.history
    target = tmp_path / "models" / "checkpoint.pt"
    model.save(target)
    restored = load(target)
    assert restored.config == model.config and restored.split == model.split
    assert restored.history == model.history
    if method == "fqe":
        with pytest.raises(ValueError, match="cannot select"):
            restored([1, 2])
    else:
        assert restored([1, 2]) == model([1, 2]) == other([1, 2])
        with pytest.raises(ValueError, match="finite"):
            restored([1.0, float("nan")])
    if method == "bc":
        with pytest.raises(ValueError, match="no Q"):
            restored.action_values([1, 2])
    else:
        assert restored.action_values([1, 2]) == model.action_values([1, 2]) == other.action_values([1, 2])


def test_validation_metrics_use_held_out_families_without_fitting(tmp_path):
    kwargs = dict(n_actions=2, validation=.2, epochs=2)
    model = fit(collection(tmp_path / "one"), "bc", **kwargs)

    def change_validation(i, row):
        if f"root-{i}" in model.split.validation:
            row["observation"] = [10000, -10000]

    other = fit(collection(tmp_path / "two", modify=change_validation), "bc", **kwargs)
    assert model.config == other.config
    for first, second in zip(model.history, other.history):
        assert first["loss"] == second["loss"]
        assert first["validation/policy_loss"] != second["validation/policy_loss"]
    for first, second in zip(model._heads.parameters(), other._heads.parameters()):
        assert torch.equal(first, second)


def test_rms_uses_training_rewards_and_preserves_recorded_units(tmp_path):
    options = dict(n_actions=2, validation=.2, epochs=1, reward_scale="rms")
    model = fit(collection(tmp_path / "one"), "fqi", **options)

    def change_held_out(i, row):
        if f"root-{i}" not in model.split.train:
            row["reward"] = 1000.

    other = fit(collection(tmp_path / "two", modify=change_held_out), "fqi", **options)
    assert model.config["reward_divisor"] == pytest.approx(2.)
    assert model.config == other.config
    assert model.history[0]["q_loss"] == other.history[0]["q_loss"]
    constant_heads(model)
    assert _losses(model, model._heads, [decision(0)], None)["q_loss"].item() == 0.
    model.save(tmp_path / "scaled.pt")
    assert load(tmp_path / "scaled.pt").action_values([0, 0]) == pytest.approx((2., 8.))


def constant_heads(model):
    # A known Q vector makes each bootstrapped target hand-checkable.
    with torch.no_grad():
        for p in model._heads.parameters():
            p.zero_()
        model._heads["q"][-1].bias.copy_(torch.tensor([1., 4.]))


def test_target_actions_terminal_and_truncation(tmp_path):
    data = collection(tmp_path / "records")
    target = lambda obs: 0
    model = fit(data, "fqe", n_actions=2, gamma_per_second=0.5, epochs=1,
                target_policy=target, target_name="hold")
    constant_heads(model)
    terminal = [decision(0)]
    truncated = [decision(0, terminated=False, truncated=True)]

    def q_loss(rows, policy):
        return _losses(model, model._heads, rows, policy)["q_loss"].item()

    # A terminal successor has no action. A time limit bootstraps the supplied action only.
    assert q_loss(terminal, None) == 1.
    assert q_loss(truncated, target) == (2 + .5**3 * 1 - 1)**2
    assert q_loss(truncated, lambda _: 1) == (2 + .5**3 * 4 - 1)**2
    with pytest.raises(ValueError, match="discrete"):
        q_loss(truncated, lambda _: 5)
    model = fit(data, "fqi", n_actions=2, gamma_per_second=.5, epochs=1)
    constant_heads(model)
    assert q_loss(truncated, None) == (2 + .5**3 * 4 - 1)**2


def test_conservative_penalty_expectile_and_bcq_support(tmp_path):
    data = collection(tmp_path / "records")
    model = fit(data, "cql", n_actions=2, epochs=1, alpha=2)
    constant_heads(model)
    losses = _losses(model, model._heads, [decision(0)], None)
    assert losses["conservative_penalty"].item() == pytest.approx(2 * math.log1p(math.exp(3)))
    model = fit(data, "iql", n_actions=2, epochs=1, expectile=.75, beta=1)
    constant_heads(model)
    with torch.no_grad():
        model._heads["value"][-1].bias.fill_(2)
    losses = _losses(model, model._heads, [decision(0), decision(1)], None)
    # Residuals are -1 and +2.
    assert losses["value_loss"].item() == pytest.approx((.25 + .75 * 4)/2)
    assert losses["policy_loss"].item() == pytest.approx((math.exp(-1) + math.exp(2)) * math.log(2)/2)
    logits = torch.tensor([[0.9, 0.1], [0.7, 0.3]]).log()
    assert _requested(logits, torch.tensor([[1., 4.], [1., 4.]]), .3).tolist() == [0, 1]


@pytest.mark.parametrize("method,kwargs", [
    ("cql", {"alpha": -1}), ("bcq", {"threshold": 2}), ("iql", {"expectile": 1}),
    ("iql", {"beta": math.inf}), ("fqe", {}), ("bc", {"target_name": "x"}),
    ("fqi", {"gamma_per_second": 1.5}), ("unknown", {}), ("fqi", {"alpha": 1}),
    ("bc", {"batch_size": 0}), ("cql", {"learning_rate": True}),
    ("bc", {"reward_scale": "rms"}), ("fqi", {"reward_scale": "bad"}),
])
def test_bad_options(method, kwargs, tmp_path):
    with pytest.raises(ValueError):
        fit(collection(tmp_path), method, n_actions=2, **kwargs)


def test_reject_mixed_task_and_vector_actions(tmp_path):
    wrong = collection(tmp_path / "wrong", scenario="protected_cross")
    with pytest.raises(ValueError, match="n_actions=8"):
        fit(wrong, "bc", n_actions=2)
    vector = collection(tmp_path / "vector", modify=lambda _, row: row.update(action=[0, 1]))
    with pytest.raises(ValueError, match="discrete"):
        fit(vector, "bc", n_actions=2)
    mixed = OfflineData(wrong.datasets + vector.datasets)
    with pytest.raises(ValueError, match="one scenario"):
        fit(mixed, "bc", n_actions=2)


def test_example_without_simulator():
    root = Path(__file__).resolve().parents[1]
    script = """import runpy, sys
for mod in ('traci', 'sumo', 'libsumo', 'gymnasium', 'stable_baselines3'):
    sys.modules[mod] = None
sys.argv = ['batch_learning.py', '--epochs', '1']
runpy.run_path('examples/batch_learning.py', run_name='__main__')
"""
    result = subprocess.run([sys.executable, "-c", script], cwd=root, capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stderr
    assert len(result.stdout.splitlines()) == len(METHODS)
