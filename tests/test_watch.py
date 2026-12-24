"""Headless playback and GUI command construction without opening a window."""

import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from junctionrl import sumo, watch
from junctionrl.experiments.storage import SCHEMA_VERSION, write_json


def test_fixed_headless_playback(capsys):
    pytest.importorskip("gymnasium")
    pytest.importorskip("traci")
    watch.main(["--headless", "--duration", "19", "--seed", "7"])
    output = json.loads(capsys.readouterr().out)
    assert output["scenario"] == "protected_cross"
    assert output["policy"] == "fixed"
    assert output["sumo_seed"] == 7
    assert output["duration_s"] == 19
    assert output["gui"] is False
    assert output["traffic_metrics"]["scheduled"] > 0
    assert sumo._PLAYBACK_DELAY_MS.get() is None


def test_latest_checkpoint_resolution(tmp_path, capsys, monkeypatch):
    pytest.importorskip("gymnasium")
    from junctionrl.experiments import traffic

    write_json(tmp_path / "manifest.json", {
        "schema_version": SCHEMA_VERSION,
        "config": {
            "training": {"policy_seeds": [41]},
            "evaluation": {"traffic_seeds": [1001]},
            "algorithm": {"name": "ppo"},
            "environment": {
                "kind": "junction", "scenario": "protected_cross", "duration_s": 900,
                "demand": "arterial", "reward": "queue_sum",
            },
        },
    })
    policy = tmp_path / "policies" / "41"
    checkpoint = policy / "checkpoints" / "episode-000002"
    write_json(policy / "latest.json", {"checkpoint": checkpoint.name})
    write_json(checkpoint / "state.json", {"completed_episodes": 2})
    (checkpoint / "model.zip").touch()

    model = object()

    def load(path, *, device):
        assert path == checkpoint / "model.zip"
        assert device == "cpu"
        return model

    def evaluate(config, seed, loaded):
        assert config["duration_s"] == 21
        assert seed == 1001 and loaded is model
        return {"scheduled": 12}

    runner = SimpleNamespace(ALGORITHMS={"ppo": SimpleNamespace(load=load)})
    monkeypatch.setitem(sys.modules, "junctionrl.experiments.runner", runner)
    monkeypatch.setattr(traffic, "learned_metrics", evaluate)
    watch.main(["--headless", "--run", str(tmp_path), "--duration", "21"])
    result = json.loads(capsys.readouterr().out)
    assert result["checkpoint"] == checkpoint.name
    assert result["policy_seed"] == 41
    assert result["traffic_metrics"] == {"scheduled": 12}


def test_gui_paths_and_speed_are_explicit(tmp_path, monkeypatch):
    suffix = ".exe" if os.name == "nt" else ""
    executable = tmp_path / f"sumo-gui{suffix}"
    executable.touch()
    started = []
    connection = object()
    fake_traci = SimpleNamespace(
        start=lambda command, **kwargs: started.append((command, kwargs)),
        getConnection=lambda _: connection,
    )
    monkeypatch.setitem(sys.modules, "traci", fake_traci)
    monkeypatch.setenv("RL_TSC_BACKEND", "libsumo")
    token = sumo._PLAYBACK_DELAY_MS.set(100)
    try:
        assert sumo._start_connection([str(tmp_path / f"sumo{suffix}"), "--net-file", "net.xml"]) is connection
    finally:
        sumo._PLAYBACK_DELAY_MS.reset(token)
    (command, arguments), = started
    assert Path(command[0]) == executable
    assert command[1:] == ["--net-file", "net.xml", "--start", "--delay", "100"]
    assert arguments["doSwitch"] is False
