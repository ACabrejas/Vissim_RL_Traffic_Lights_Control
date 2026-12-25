"""Portable study identity and result integrity, without SUMO or model loading."""

from hashlib import sha256
import json

import pytest

from junctionrl.cli import main
from junctionrl.experiments.receipts import record_report, verify_report


def test_relocated_report(tmp_path, capsys):
    run = tmp_path / "source"
    run.mkdir()
    for name in ("manifest.json", "evaluation.json", "report.json", "report.html",
                 "report.csv", "summary.md", "validation.json", "train-loss.svg"):
        (run / name).write_text(name)
    record_report(run, ["train-loss.svg"])
    moved = run.rename(tmp_path / "new location")
    main(["verify-report", "--run", str(moved)])
    assert len(json.loads(capsys.readouterr().out)["verified"]) == 8
    (moved / "evaluation.json").write_text("changed")
    with pytest.raises(SystemExit) as error:
        main(["verify-report", "--run", str(moved)])
    assert error.value.code == 2
    assert "evaluation.json" in capsys.readouterr().err
    receipt = moved / "report-checksums.json"
    record = json.loads(receipt.read_text())
    record["sha256"]["../outside.svg"] = "unknown"
    receipt.write_text(json.dumps(record, sort_keys=True))
    with pytest.raises(ValueError, match="Unexpected"):
        verify_report(moved)
    receipt.unlink()
    with pytest.raises(ValueError, match="Older reports"):
        verify_report(moved)


@pytest.mark.parametrize("corrupt", ["service", "final_validation"])
def test_versioned_report_rechecks_measurements_after_relocation(tmp_path, corrupt):
    from junctionrl.experiments.reporting import _differences, service_by_draw
    from junctionrl.experiments.storage import write_json

    config = dict(environment={"scenario": "five_leg"}, algorithm={"name": "ppo"},
                  training={"policy_seeds": [11], "episodes": 1},
                  validation={"traffic_seeds": [23]}, evaluation={"traffic_seeds": [24]})
    checkpoint = "episode-000001-aabbccddee"
    checkpoints = {"11": checkpoint}
    metric = dict(scheduled=3, inserted=2, arrived=1, routes_sha256="a" * 64,
                  vehicle_time_loss_s=7)
    pairs = [dict(traffic_seed=24, policies={"11": dict(metric)},
                  baselines={key: dict(metric) for key in ("fixed", "queue")})]
    evaluation = dict(phase="evaluation", checkpoints=checkpoints, pairs=pairs)
    validation = dict(phase="validation", checkpoints=checkpoints, pairs=[
        dict(traffic_seed=23, policies={"11": dict(metric)}, baselines={})])
    scores = dict(phase="validation", checkpoints=checkpoints, pairs=[
        dict(policy_seed=11, checkpoint=checkpoint, completed_episodes=1, decisions=6,
             traffic_seed=23, metrics=dict(metric))])
    report = dict(evidence_version=1, environment=config["environment"], algorithm="ppo",
                  routes_verified=True, requested_episodes=1, evaluation_traffic_seeds=[24],
                  independent_learner_seeds=1, checkpoint_validation_rows=1,
                  service_by_draw=service_by_draw(pairs), policies=[
                      dict(policy_seed=11, checkpoint=checkpoint, paired_differences={
                          key: _differences(pairs, "11", key) for key in ("fixed", "queue")})])
    run = tmp_path / "run"
    for name, data in (("manifest", {"schema_version": 1, "config": config}),
                       ("evaluation", evaluation), ("validation", validation),
                       ("checkpoint-validation", scores), ("report", report)):
        write_json(run / f"{name}.json", data)
    for name in ("report.html", "report.csv", "summary.md"):
        (run / name).write_text("fixture", encoding="utf-8")
    record_report(run, [], evidence_version=1)
    moved = run.rename(tmp_path / "relocated without model files")
    receipt = verify_report(moved)
    assert len(receipt["verified"]) == 8
    assert receipt["checkpoint_validation"] == {"rows": 1, "retained_inventory_checked": False}
    if corrupt == "service":
        report["service_by_draw"][0]["policies"]["11"]["arrived"] = 2
        write_json(moved / "report.json", report)
    else:
        scores["pairs"][0]["metrics"]["vehicle_time_loss_s"] = 8
        write_json(moved / "checkpoint-validation.json", scores)
    record_report(moved, [], evidence_version=1)
    with pytest.raises(ValueError, match="differs from raw evidence|scores disagree"):
        verify_report(moved)
    if corrupt == "final_validation":
        assert verify_report(moved, check_checkpoint_rows=False) == {"verified": receipt["verified"]}
    else:
        with pytest.raises(ValueError, match="differs from raw evidence"):
            verify_report(moved, check_checkpoint_rows=False)


def test_ordered_identity_and_recipe_targets():
    yaml = pytest.importorskip("yaml")
    from junctionrl.experiments.config import normalize
    from junctionrl.gui.execution import canonical, capabilities, starter, validated
    from junctionrl.gui.deploy import export_plan

    settings = starter()["config"]
    settings["training"].update(policy_seeds=[13, 11, 12], traffic_seeds=[106, 101, 109, 108, 112, 117])
    settings["evaluation"]["traffic_seeds"] = [25, 24]
    settings["validation"]["traffic_seeds"] = [23, 21]
    configs = []
    for interval in (9, 6):
        settings["environment"]["decision_s"] = interval
        configs.append(normalize(json.loads(json.dumps(settings))))
    base = dict(format="junctionrl.workbench.definition", version=1, packageVersion=capabilities()["version"])
    digest = sha256(canonical(dict(base, configs=configs)).encode()).hexdigest()
    doc = dict(base, definitionId=digest, execution="planning-only", seedMode="explicit",
               variants=[dict(config=c) for c in configs])
    checked, texts, identity = validated(doc)
    assert identity == digest
    assert list(map(yaml.safe_load, texts)) == configs
    for target in ("slurm", "batch"):
        export_plan(dict(definition=doc, target=target, variant=2), checked, texts)
        assert validated(doc)[2] == digest
    with pytest.raises(ValueError, match="identity"):
        validated(dict(doc, variants=doc["variants"][::-1]))
    configs[0]["evaluation"]["traffic_seeds"].reverse()
    with pytest.raises(ValueError, match="matching"):
        validated(doc)
    configs[1]["evaluation"]["traffic_seeds"].reverse()
    with pytest.raises(ValueError, match="identity"):
        validated(doc)
    del configs[1]["validation"]
    with pytest.raises(ValueError, match="validation"):
        validated(doc)
