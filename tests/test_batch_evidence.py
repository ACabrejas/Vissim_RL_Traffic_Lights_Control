"""A trusted Batch archive opens as portable evidence without restoring a policy."""

from hashlib import sha256
from io import BytesIO
import json
import tarfile

import pytest

from junctionrl.deployment import operator
from junctionrl.experiments.receipts import record_report
from junctionrl.experiments.storage import read_json, write_json
from junctionrl.gui.adapter import load_catalog_entry
from junctionrl.gui.evidence import import_evidence


@pytest.fixture
def bundle(tmp_path):
    root = tmp_path / "run"
    config = dict(environment=dict(kind="junction", scenario="protected_cross", reward="queue_sum"),
                  algorithm=dict(name="ppo"), training=dict(policy_seeds=[11], episodes=1),
                  validation=dict(traffic_seeds=[23]), evaluation=dict(traffic_seeds=[24]))
    write_json(root / "manifest.json", dict(config=config, schema_version=1, started_at_utc="example"))
    checkpoint = "episode-000001-abcde"
    policy = root / "policies" / "11"
    saved = policy / "checkpoints" / checkpoint
    write_json(policy / "latest.json", dict(checkpoint=checkpoint))
    metrics = dict(scheduled=3, inserted=2, arrived=1, mean_queue_vehicles=1, vehicle_time_loss_s=2)
    write_json(saved / "state.json", dict(completed_episodes=1, decisions=1,
                                          episodes=[dict(episode=1, traffic_metrics=metrics)]))
    (policy / "diagnostics.jsonl").write_bytes(b"{}")
    (saved / "model.zip").write_bytes(b"never load")
    (saved / "replay.pkl.gz").write_bytes(b"never load")
    (root / "other.py").write_bytes(b"never run")
    write_json(root / "report.json", dict(schema_version=1, environment=config["environment"],
                                          algorithm="ppo", evaluation_traffic_seeds=[24],
                                          policies=[dict(policy_seed=11, checkpoint=checkpoint)]))
    validation = dict(traffic_seed=23, policy_seed=11, completed_episodes=1,
                      checkpoint=checkpoint, metrics=metrics)
    final = dict(traffic_seed=24, policies={"11": metrics}, baselines=dict(fixed=metrics, queue=metrics))
    for name, phase, row in (("evaluation", "evaluation", final),
                             ("checkpoint-validation", "validation", validation)):
        write_json(root / (name + ".json"), dict(schema_version=1, phase=phase, pairs=[row],
                                                checkpoints={"11": checkpoint}))
    for name in ("report.html", "report.csv", "summary.md", "train-loss.svg"):
        (root / name).write_bytes(b"report")
    record_report(root, ["train-loss.svg"])

    def pack(extra=None, kind=tarfile.REGTYPE):
        source = tmp_path / "artifacts.tar.gz"
        with tarfile.open(source, "w:gz") as tar:
            tar.add(root, "./results")
            for name in ["attempt-id.txt", extra]:
                if name:
                    item = tarfile.TarInfo(name)
                    item.type = kind if name == extra else tarfile.REGTYPE
                    item.size = 4
                    tar.addfile(item, BytesIO(b"job\n"))
        plan = dict(input="config.yaml", junctionrl_version="0.2.2", input_sha256="y", resolved=config)
        review = dict(files={"plan.json": json.dumps(plan)}, attempt="job", job_id="logical",
                      definition_id="study", variant=1, project="private")
        receipt = dict(state="SUCCEEDED", archive=source.name, review=review, review_sha256="r",
                       archive_sha256=sha256(source.read_bytes()).hexdigest())
        return source, receipt, tmp_path / "new" / "evidence"

    return pack


def test_offline_evidence_reopens_without_archive_or_models(bundle):
    source, receipt, destination = bundle()
    run = import_evidence(source, receipt, destination)
    assert run == destination
    assert not load_catalog_entry(run)["errors"]
    assert (run / "train-loss.svg").is_file()
    assert list(run.rglob("diagnostics.jsonl"))
    for name in ["model.zip", "replay.pkl.gz", "other.py"]:
        assert not list(run.rglob(name))
    portable = read_json(run / "job-receipt.json")
    assert portable["attemptId"] == "job" and portable["archiveSha256"] == receipt["archive_sha256"]
    assert "private" not in json.dumps(portable)
    source.unlink()
    assert import_evidence(source, receipt, destination) == destination
    with pytest.raises(ValueError, match="different job"):
        import_evidence(source, dict(receipt, review_sha256="new"), destination)
    (run / "evaluation.json").write_text("changed")
    with pytest.raises(ValueError, match="Checksum"):
        import_evidence(source, receipt, destination)


@pytest.mark.parametrize("name", ["../outside", "./results/../outside", "/absolute", "a\\b",
                                  "a:b", "results//empty", "results/CON.txt", "results/a.",
                                  "results/manifest.json", "./Results/Manifest.JSON"])
def test_reject_unsafe_and_duplicate_members(bundle, name):
    args = bundle(name)
    with pytest.raises(ValueError, match="Unsafe|Duplicate"):
        import_evidence(*args)
    assert not list(args[-1].parent.iterdir())


def test_reject_links_and_unverified_archive(bundle):
    args = bundle("linked", tarfile.SYMTYPE)
    with pytest.raises(ValueError, match="member type"):
        import_evidence(*args)
    source, receipt, dest = bundle()
    source.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        import_evidence(source, receipt, dest)
    assert not dest.exists()


@pytest.mark.parametrize("limit", ["MAX_ARCHIVE_MEMBERS", "MAX_EXPANDED_BYTES", "MAX_DOWNLOAD_BYTES"])
def test_reject_over_budget(bundle, monkeypatch, limit):
    args = bundle()
    monkeypatch.setattr(operator, limit, 3)
    with pytest.raises(ValueError):
        import_evidence(*args)
    assert not args[-1].exists()


def test_receipt_and_attempt_binding(bundle):
    source, receipt, dest = bundle()
    with pytest.raises(ValueError, match="verified"):
        import_evidence(source, dict(receipt, state="RUNNING"), dest)
    with pytest.raises(ValueError, match="different attempt"):
        import_evidence(source, dict(receipt, review=dict(receipt["review"], attempt="stale")), dest)
    files = receipt["review"]["files"]
    plan = json.loads(files["plan.json"])
    plan["resolved"]["training"]["episodes"] = 7
    files["plan.json"] = json.dumps(plan)
    with pytest.raises(ValueError, match="configuration"):
        import_evidence(source, receipt, dest)
    assert not dest.exists()


def test_truncated_download_cannot_publish(bundle):
    source, receipt, dest = bundle()
    source.write_bytes(source.read_bytes()[:-1])
    receipt["archive_sha256"] = sha256(source.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="Invalid Batch archive"):
        import_evidence(source, receipt, dest)
    assert not dest.exists()
