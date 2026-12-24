import json

import pytest

from junctionrl.demand import PROFILES, iter_departures


def test_train_then_evaluate_on_one_libsumo_connection(monkeypatch, capsys):
    libsumo = pytest.importorskip("libsumo")
    pytest.importorskip("stable_baselines3")
    from examples import train_sb3

    monkeypatch.setenv("RL_TSC_BACKEND", "libsumo")
    constructor = train_sb3.SingleCrossEnv
    configurations = []

    def make_environment(**settings):
        assert not libsumo.isLoaded()
        configurations.append(settings)
        print("simulator startup")
        return constructor(**settings)

    monkeypatch.setattr(train_sb3, "SingleCrossEnv", make_environment)
    train_sb3.main([
        "--algorithm", "dqn", "--steps", "16", "--duration", "60", "--eval-seed", "1087",
        "--scenario", "short_blocks", "--demand", "arterial",
    ])
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert "simulator startup" in captured.err
    assert configurations == [dict(duration=60, scenario="short_blocks", demand=PROFILES["arterial"])] * 2
    assert (result["scenario"], result["demand"], result["sumo_seed"]) == ("short_blocks", "arterial", 1087)
    assert result["evaluation_seconds"] == 60
    assert result["traffic_metrics"]["scheduled"] == len(list(iter_departures(PROFILES["arterial"], 1087, 60)))
    assert not libsumo.isLoaded()
