"""Bounded learner probes, using no traffic simulator."""

import json
from types import SimpleNamespace

import pytest

torch = pytest.importorskip("torch")

from junctionrl.experiments import diagnostics as diagnostics_module
from junctionrl.experiments.diagnostics import Diagnostics, _probe_values


@pytest.mark.parametrize("quantiles", [True, False])
def test_recent_probe_preserves_training_mode_and_raw_quantile_order(quantiles):
    class Network(torch.nn.Module):
        def forward(self, x):
            assert not self.training
            return torch.stack((x + 1, x - 1), dim=1) if quantiles else x

    net = Network()
    buffer = SimpleNamespace(size=lambda: 2, buffer_size=3, pos=2,
                             observations=torch.tensor([[[1., 2.]], [[3., 4.]], [[500., 500.]]]))
    model = SimpleNamespace(replay_buffer=buffer, device="cpu")
    setattr(model, "quantile_net" if quantiles else "q_net", net)
    stats = _probe_values(model)
    assert net.training
    assert stats["probe/q_p05"] == pytest.approx(1.15)
    assert stats["probe/q_p50"] == 2.5
    assert stats["probe/q_p95"] == pytest.approx(3.85)
    if quantiles:
        assert stats["probe/quantile_000"] == 3.5
        assert stats["probe/quantile_001"] == 1.5


def test_double_dueling_logs_training_q_without_replay_probe(tmp_path, monkeypatch):
    def reject_probe(_model):
        pytest.fail("Custom agents must not run another forward for diagnostics")

    monkeypatch.setattr(diagnostics_module, "_probe_values", reject_probe)
    model = SimpleNamespace(_n_updates=1, num_timesteps=4,
                            logger=SimpleNamespace(name_to_value={"train/mean_q": -2.0, "train/loss": 0.25}))
    diagnostic = Diagnostics(tmp_path, None, "double_dueling_dqn")
    try:
        diagnostic.capture(model, 1, 0)
    finally:
        diagnostic.close()
    stats = json.loads((tmp_path / "diagnostics.jsonl").read_text())["metrics"]
    assert stats["train/mean_q"] == -2.0 and stats["train/loss"] == 0.25
    assert not any(name.startswith("probe/") for name in stats)


def test_minibatch_lengths_and_resumed_throughput(tmp_path, monkeypatch):
    times = iter([10., 12., 13.])
    monkeypatch.setattr("junctionrl.experiments.diagnostics.perf_counter", lambda: next(times))
    previous = dict(training_elapsed_s=40, decisions=100)
    diagnostics = Diagnostics(tmp_path, previous, "recurrent_ppo")
    sample = SimpleNamespace(lstm_states=SimpleNamespace(pi=(torch.zeros(1, 2, 4),)),
                             mask=torch.tensor([1, 1, 1, 1, 0, 0]),
                             episode_starts=torch.tensor([0, 0, 0, 1, 0, 0]))

    class Buffer:
        def get(self, batch_size):
            assert batch_size == 4
            yield sample

    buffer = Buffer()
    model = SimpleNamespace(rollout_buffer=buffer, _n_updates=1, num_timesteps=104,
                            logger=SimpleNamespace(name_to_value={}))
    diagnostics.attach(model)
    assert list(buffer.get(4))[0] is sample
    diagnostics.capture(model, 1, 1)
    assert diagnostics.elapsed() == 43
    diagnostics.close()
    assert buffer.get.__func__ == Buffer.get
    stats = json.loads((tmp_path / "diagnostics.jsonl").read_text())["metrics"]
    assert stats["sequence/count"] == 2
    assert stats["sequence/min"] == 1 and stats["sequence/max"] == 3
    assert stats["sequence/mean"] == 2
    assert stats["sequence/padding_fraction"] == pytest.approx(1 / 3)
    assert stats["sequence/episode_starts"] == 1
    assert stats["resource/training_s"] == 42
    assert stats["resource/decisions_per_s"] == 2


def test_actual_recurrent_ppo_buffer_and_checkpoint(tmp_path):
    contrib = pytest.importorskip("sb3_contrib")
    model = contrib.RecurrentPPO("MlpLstmPolicy", "CartPole-v1", device="cpu", seed=2,
                                n_steps=8, batch_size=4, n_epochs=2,
                                policy_kwargs={"lstm_hidden_size": 8})
    diagnostics = Diagnostics(tmp_path, None, "recurrent_ppo")
    try:
        diagnostics.attach(model)
        model.learn(8)
        diagnostics.capture(model, 0, 0)
        model.save(tmp_path / "model.zip")
    finally:
        diagnostics.close()
        model.get_env().close()
    stats = json.loads((tmp_path / "diagnostics.jsonl").read_text())["metrics"]
    assert stats["sequence/count"] * stats["sequence/mean"] == pytest.approx(16)
    assert stats["sequence/episode_starts"] == 2
    assert stats["sequence/max"] <= 4
    assert 0 <= stats["sequence/padding_fraction"] < 1
    assert stats["resource/decisions_per_s"] > 0
