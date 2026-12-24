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
