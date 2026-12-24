import csv
import json
import shutil
import sys

import pytest

from junctionrl.experiments.dashboard import build, columns, differences, main, read_run, validate


def example():
    return dict(algorithm="ppo", seed=11, scenario="protected_cross", reward="queue_sum", hold=3,
                training=dict(episode=[1, 2], traffic_seed=[1, 2], **{"return": [1, -10]}),
                evaluation=dict(traffic_seed=[9, 10], scheduled=[2, 3], arrived=[2, 1],
                                vehicle_time_loss_s=[22, 12]),
                references={"queue": dict(traffic_seed=[9, 10], scheduled=[2, 3], arrived=[2, 2],
                                          vehicle_time_loss_s=[24, 20])},
                diagnostics={}, config={}, runtime={}, checkpoint="model")


def test_dashboard_from_flat_records(tmp_path):
    data = example()
    data["config"] = {"label": "</script><script>alert(1)</script>"}
    build([data], tmp_path / "result.html")
    html = (tmp_path / "result.html").read_text(encoding="utf-8")
    assert "/*DATA*/" not in html and "No optimisation history" in html
    assert "</script><script>alert(1)" not in html
    with (tmp_path / "result.csv").open(encoding="utf-8") as stream:
        rows = {v["metric"]: v for v in csv.DictReader(stream)}
    assert float(rows["vehicle_time_loss_s"]["mean_difference"]) == -5
    assert float(rows["arrived"]["mean_difference"]) == -0.5


def test_columns_keep_sparse_measurements():
    assert columns([{"a": 1, "b": None}, {"b": 0}]) == {"a": [1, None], "b": [None, 0]}
    x = example()
    x["evaluation"]["arrived"][0] = None
    row = next(r for r in differences([x]) if r[5] == "arrived")
    assert row[6:10] == (1, -1, -1, -1)


@pytest.mark.parametrize("change", ["scheduled", "traffic_seed", "episode", "leakage"])
def test_reject_unpaired_or_incomplete(change):
    x = example()
    if change == "episode":
        x["training"]["episode"].reverse()
    elif change == "leakage":
        x["training"]["traffic_seed"][0] = 10
    else:
        x["references"]["queue"][change].reverse()
    with pytest.raises(ValueError):
        validate([x])


@pytest.fixture
def completed_run(tmp_path):
    from junctionrl.experiments.storage import SCHEMA_VERSION

    run = tmp_path / "first"

    def put(relative, value):
        path = run / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    cfg = {"environment": {"scenario": "protected_cross"}, "training": {"policy_seeds": [11]},
           "algorithm": {"name": "ppo"}}
    put("manifest.json", {"schema_version": SCHEMA_VERSION, "config": cfg})
    pair = dict(traffic_seed=10, policies={"11": {"arrived": 2}}, baselines={"queue": {"arrived": 3}})
    put("evaluation.json", {"checkpoints": {"11": "ok"}, "pairs": [pair]})
    put("policies/11/latest.json", {"checkpoint": "ok"})
    data = b'{"decisions": 5, "metrics": {"train/loss": 2}}\n'
    (run / "policies/11/diagnostics.jsonl").write_bytes(data+b'{"dec')
    put("policies/11/checkpoints/ok/state.json", dict(decisions=5, episodes=[
        dict(episode=1, traffic_seed=1, traffic_metrics={"arrived": 1})], diagnostic_bytes=len(data)))
    return run


def test_only_committed_diagnostics(completed_run):
    assert list(read_run(completed_run))[0]["diagnostics"]["train/loss"] == [2]


def test_dashboard_cli_combines_runs(tmp_path, completed_run, monkeypatch):
    second = shutil.copytree(completed_run, tmp_path / "second")
    output = tmp_path / "comparison.html"
    monkeypatch.setattr(sys, "argv", ["dashboard", "--runs", str(completed_run), str(second),
                                      "--output", str(output)])
    main()
    html = output.read_text(encoding="utf-8")
    assert "<script src=" not in html and "<link rel=" not in html
    records, _ = json.JSONDecoder().raw_decode(html.split("const experiment=", 1)[1])
    assert [policy["run"] for policy in records["policies"]] == ["first", "second"]
    with output.with_suffix(".csv").open(encoding="utf-8") as stream:
        assert [(row["run"], row["mean_difference"]) for row in csv.DictReader(stream)] == [
            ("first", "-1"), ("second", "-1")]


def test_duplicate_learner_and_repeated_seeds_in_different_runs():
    with pytest.raises(ValueError, match="Duplicate learner"):
        validate([example(), example()])
    validate([dict(example(), run=name) for name in ("first", "second")])
