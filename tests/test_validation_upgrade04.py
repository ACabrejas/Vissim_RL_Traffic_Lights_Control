"""Test explicit revalidation of legacy measurements without simulator jobs."""
from types import SimpleNamespace

import pytest

from junctionrl import cli
from junctionrl.experiments import runner
from junctionrl.experiments.storage import read_json, write_json
from junctionrl.gui.execution import starter


def test_refresh_preserves_legacy_validation_and_uses_fresh_final_scores(tmp_path, monkeypatch):
    config = starter()["config"]
    latest = tmp_path / "episode-000006-abc"
    legacy = dict(scheduled=10, inserted=8, arrived=7, routes_sha256="a" * 64)
    current = dict(legacy, not_inserted=2, admission_fraction=0.8)
    final = tmp_path / "validation.json"
    scores = tmp_path / "checkpoint-validation.json"
    write_json(tmp_path / "manifest.json", {"config": config})
    write_json(final, dict(phase="validation", checkpoints={"11": latest.name},
                          pairs=[dict(traffic_seed=23, policies={"11": legacy}, baselines={})]))
    write_json(scores, {"legacy": True})
    previous = {path.name: path.read_bytes() for path in (final, scores)}
    monkeypatch.setattr(runner, "_continuation_config", lambda _: config)
    monkeypatch.setattr(runner, "_finished_checkpoints", lambda *_: {"11": latest})
    monkeypatch.setattr(runner, "retained_checkpoints", lambda _: [(latest, 6, 72)])
    monkeypatch.setattr(runner, "ALGORITHMS", {"ppo": SimpleNamespace(load=lambda *_, **__: object())})
    monkeypatch.setattr(runner, "learned_metrics", lambda *_: current)

    with pytest.raises(ValueError, match="--refresh-final-validation"):
        runner.validate_checkpoints(tmp_path)
    assert {path.name: path.read_bytes() for path in (final, scores)} == previous

    receipt = runner.validate_checkpoints(tmp_path, refresh_final_validation=True)
    history = tmp_path / "validation-history"
    assert str(next(history.iterdir())) == receipt["previousValidation"]
    assert {p.name: p.read_bytes() for p in next(history.iterdir()).iterdir()} == previous
    assert read_json(final)["pairs"][0]["policies"]["11"] == read_json(scores)["pairs"][0]["metrics"] == current
    assert runner.validate_checkpoints(tmp_path)["measurements"] == 1
    assert len(list(history.iterdir())) == 1


def test_cli_only_opts_in_when_requested(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(runner, "validate_checkpoints", lambda run, **kwargs: calls.append((run, kwargs)) or {})
    cli.main(["validate-checkpoints", "--run", str(tmp_path), "--refresh-final-validation"])
    assert calls == [(tmp_path, {"refresh_final_validation": True})]
    assert capsys.readouterr().out.strip() == "{}"
