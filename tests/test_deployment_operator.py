"""Offline Google CLI transport. No credentials, network or cloud SDK required."""

from decimal import Decimal
import gzip
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import tarfile
from types import SimpleNamespace

import pytest

from junctionrl.deployment import budget, operator as batch
from junctionrl.deployment.operator import BatchOperator, _check_task
from junctionrl.experiments.reporting import _differences


TARGET = dict(project="test-project", region="us-central1", bucket="test-output",
              image="us-central1-docker.pkg.dev/test-project/repo/demo@sha256:" + "a" * 64,
              service_account="worker@test-project.iam.gserviceaccount.com")
SWEEP = dict(root="local", seed=1234, tasks=[
    dict(id="first", kind="collect", settings=dict(scenario="protected_cross", duration=12))
])
ARCHIVE = "artifacts-" + "1" * 32 + ".tar.gz"


class FakeCloud:
    """Simulate gcloud with the real command argument lists and local files."""

    def __init__(self):
        self.calls = []
        self.state = "RUNNING"
        self.fault = None

    def __call__(self, args, **options):
        assert args[0] == "gcloud" and args[-2:] == ["--project=test-project", "--quiet"]
        assert options["check"] and options["timeout"] > 0
        out = ""
        if args[1:3] == ["storage", "cp"]:
            if args[3] == "--if-generation-match=0":
                action = "stage"
                self.staged = {Path(f).name: Path(f).read_bytes() for f in args[4:-3]}
                self.prefix = args[-3]
            else:
                action = "download"
                assert args[3] == self.prefix + ARCHIVE
                path = Path(args[4])
                if self.fault == "download":
                    path.write_bytes(b"partial")
                else:
                    with tarfile.open(path, "w:gz") as tar:
                        attempt = self.prefix.rstrip("/").split("/")[-1]
                        plan = json.loads(self.staged["plan.json"])["resolved"]
                        members = {**self.staged, "exit-code.txt": b"0\n",
                                   "attempt-id.txt": (attempt + "\n").encode()}
                        if self.fault == "incomplete":
                            members["results/.lock"] = b""
                        elif "sweep.json" in self.staged:
                            row = dict(id="first", kind="collect", status="complete", result={"episodes": 1})
                            members["results/sweep.json"] = json.dumps(plan).encode()
                            members["results/summary.json"] = json.dumps({
                                "tasks": [row],
                                "counts": {"complete": 1, "failed": 0, "blocked": 0},
                            }).encode()
                            base = "results/task-first/"
                            seed = plan["tasks"][0]["seeds"]["collection"][0]
                            key = sha256(f"protected_cross:{seed}".encode()).hexdigest()
                            if self.fault != "receipt":
                                members[base + "result.json"] = json.dumps(row).encode()
                            if self.fault != "manifest":
                                members[base + "data/manifest.json"] = b"{}"
                            if self.fault != "episode":
                                members[base + "data/" + key + ".episode"] = b"block"
                        else:
                            files = ["manifest.json", "evaluation.json", "report.json", "report.html",
                                     "report.csv", "summary.md", "validation.json", "checkpoint-validation.json"]
                            members.update({"results/" + name: b"{}" for name in files})
                            learners = [str(seed) for seed in plan["training"]["policy_seeds"]]
                            metrics = {"scheduled": 3, "inserted": 2, "arrived": 1, "routes_sha256": "a" * 64}
                            evaluation = {
                                "phase": "evaluation",
                                "checkpoints": dict.fromkeys(learners, "episode-000006-test"),
                                "pairs": [
                                    {"traffic_seed": seed, "policies": dict.fromkeys(learners, metrics),
                                     "baselines": dict.fromkeys(["fixed", "queue"], metrics)}
                                    for seed in plan["evaluation"]["traffic_seeds"]
                                ],
                            }
                            if self.fault == "manifest":
                                plan["training"]["policy_seeds"].reverse()
                            if self.fault == "seed":
                                evaluation["pairs"].reverse()
                            if self.fault == "policy":
                                evaluation["pairs"][0]["policies"] = {seed: metrics for seed in learners[1:]}
                            members["results/manifest.json"] = json.dumps({"config": plan}).encode()
                            members["results/evaluation.json"] = json.dumps(evaluation).encode()
                            validation = dict(phase="validation", checkpoints=evaluation["checkpoints"], pairs=[
                                dict(traffic_seed=seed, policies=dict.fromkeys(learners, metrics), baselines={})
                                for seed in plan["validation"]["traffic_seeds"]
                            ])
                            completed = plan["training"]["episodes"]
                            decisions = completed * 12
                            scores = dict(phase="validation", checkpoints=evaluation["checkpoints"], pairs=[
                                dict(policy_seed=int(seed), checkpoint=checkpoint, completed_episodes=completed,
                                     decisions=decisions, traffic_seed=pair["traffic_seed"], metrics=metrics)
                                for seed, checkpoint in evaluation["checkpoints"].items()
                                for pair in validation["pairs"]
                            ])
                            members["results/validation.json"] = json.dumps(validation).encode()
                            members["results/checkpoint-validation.json"] = json.dumps(scores).encode()
                            report = dict(environment=plan["environment"], algorithm=plan["algorithm"]["name"],
                                          requested_episodes=completed, routes_verified=True,
                                          evaluation_traffic_seeds=plan["evaluation"]["traffic_seeds"], policies=[])
                            if self.fault != "policy":
                                for seed, checkpoint in evaluation["checkpoints"].items():
                                    report["policies"].append(dict(
                                        policy_seed=int(seed), checkpoint=checkpoint, completed_episodes=completed,
                                        decisions=decisions, paired_differences={
                                            base: _differences(evaluation["pairs"], seed, base) for base in ("fixed", "queue")
                                        },
                                    ))
                            members["results/report.json"] = json.dumps(report).encode()
                            members["results/report-checksums.json"] = json.dumps({
                                "schema_version": 1,
                                "sha256": {n: sha256(members["results/" + n]).hexdigest() for n in files}
                            }).encode()
                            for seed, checkpoint in evaluation["checkpoints"].items():
                                policy = f"results/policies/{seed}/"
                                members[policy + "latest.json"] = json.dumps({"checkpoint": checkpoint}).encode()
                                members[policy + "experience/manifest.json"] = b"{}"
                                for number in range(1, 7):
                                    key = sha256(f"ppo:{seed}:{number}".encode()).hexdigest()
                                    members[policy + f"experience/{key}.episode"] = b"episode"
                                members[policy + f"checkpoints/{checkpoint}/model.zip"] = b"model"
                                members[policy + f"checkpoints/{checkpoint}/state.json"] = json.dumps({
                                    "completed_episodes": completed, "decisions": decisions,
                                }).encode()
                            if self.fault == "model":
                                del members[policy + f"checkpoints/{checkpoint}/model.zip"]
                            if self.fault == "recording":
                                del members[policy + f"experience/{key}.episode"]
                            if self.fault == "pointer":
                                members[policy + "latest.json"] = b'{"checkpoint":"episode-000006-other"}'
                            if self.fault == "validation":
                                del members["results/checkpoint-validation.json"]
                            if self.fault == "checksum":
                                members["results/report.html"] = b"changed"
                        if self.fault == "attempt":
                            members["attempt-id.txt"] = b"another-job\n"
                        if self.fault == "changed":
                            members["plan.json"] = b"{}"
                        if self.fault == "unsafe":
                            members["../sentinel"] = b"x"
                        for name, data in members.items():
                            member = tarfile.TarInfo("./" + name)
                            member.size = len(data)
                            tar.addfile(member, BytesIO(data))
                    if self.fault == "truncated":
                        path.write_bytes(path.read_bytes()[:-4])
        else:
            assert args[1:3] == ["batch", "jobs"]
            action, attempt = args[3:5]
            assert args[5:7] == ["--location=us-central1", "--format=json"]
            assert self.prefix == f"gs://test-output/runs/{attempt}/"
            if action == "submit":
                self.job = json.loads(Path(args[7].removeprefix("--config=")).read_text())
                assert self.job["labels"]["junctionrl-attempt"] == attempt
                spec = self.job["taskGroups"][0]["taskSpec"]
                assert spec["environment"]["variables"]["JUNCTIONRL_RUN_ID"] == attempt
                plan = json.loads(self.staged["plan.json"])
                assert set(self.staged) == {"plan.json", "run.sh", plan["input"]}
                command = spec["runnables"][0]["container"]["commands"][1]
                assert sha256(self.staged["run.sh"]).hexdigest() in command
                assert sha256(self.staged["plan.json"]).hexdigest().encode() in self.staged["run.sh"]
                assert sha256(self.staged[plan["input"]]).hexdigest() == plan["input_sha256"]
                assert spec["runnables"][0]["container"]["imageUri"] == TARGET["image"]
                assert spec["volumes"][0]["gcs"]["remotePath"] == TARGET["bucket"]
            elif action == "describe":
                labels = {} if self.fault == "wrong" else self.job["labels"]
                out = json.dumps(dict(labels=labels, status=dict(state=self.state)))
            else:
                assert action == "cancel"
                self.state = "CANCELLATION_IN_PROGRESS"
        self.calls.append(action)
        if action == self.fault:
            raise subprocess.TimeoutExpired(args, 120)
        if self.fault == "denied":
            raise subprocess.CalledProcessError(1, args, stderr="permission denied")
        return SimpleNamespace(stdout=out)


@pytest.fixture
def pair(tmp_path):
    cloud = FakeCloud()
    return BatchOperator(tmp_path / "job.db", run=cloud), cloud


def approval(operator, receipt):
    workspace = operator.journal.parent
    budget.configure(workspace, enabled=True, currency="EUR", limit="100")
    budget.quote(workspace, review_sha256=receipt["review_sha256"], currency="EUR",
                 amount="1.25", assumptions="Injected gross estimate for this attempt.")
    view = operator.budget()
    assert view["allowed"] and view["approval"]
    return view["approval"]


@pytest.fixture
def succeeded(pair):
    operator, cloud = pair
    cloud.state = "SUCCEEDED"
    prepared = operator.prepare(SWEEP, **TARGET)
    return operator, cloud, operator.submit(approval(operator, prepared))


def test_observation_uses_only_valid_describes_and_resets_on_retry(pair, monkeypatch):
    operator, cloud = pair
    clock = iter(f"2026-12-24T12:00:{i:02d}+00:00" for i in range(60))
    monkeypatch.setattr(batch, "_now", lambda: next(clock))
    prepared = operator.prepare(SWEEP, **TARGET)
    attempt = prepared["review"]["attempt"]
    assert prepared["provider_observed_at"] is prepared["provider_state"] is None
    first = operator.submit(approval(operator, prepared))
    assert first["provider_state"] == "RUNNING"
    cloud.fault = "cancel"
    with pytest.raises(subprocess.TimeoutExpired):
        operator.cancel(attempt)
    uncertain = operator.current()
    assert uncertain["provider_observed_at"] == first["provider_observed_at"] < uncertain["updated"]
    cloud.fault = None
    cloud.state = "RUNNING"
    operator.refresh()
    pending = operator.cancel(attempt)
    cloud.state = "RUNNING"
    late = operator.refresh()
    assert late["state"] == "CANCELLATION_IN_PROGRESS" and late["provider_state"] == "RUNNING"
    assert late["provider_observed_at"] > pending["provider_observed_at"]
    cloud.fault = "wrong"
    with pytest.raises(ValueError):
        operator.refresh()
    assert operator.current() == late
    cloud.fault = None
    cloud.state = "CANCELLED"
    cancelled = operator.refresh()
    successor = operator.retry(attempt)
    assert successor["provider_observed_at"] is successor["provider_state"] is None
    assert operator.history()[0] == cancelled


def test_injected_retrieval_limits_and_publication(succeeded, tmp_path, monkeypatch):
    operator, cloud, receipt = succeeded
    attempt = receipt["review"]["attempt"]
    limits = [("MAX_DOWNLOAD_BYTES", 1, "verified bounds"),
              ("MAX_EXPANDED_BYTES", 1, "Expanded archive"),
              ("MAX_ARCHIVE_MEMBERS", 1, "member limit"),
              ("_MAX_METADATA_BYTES", 1, "Oversized result metadata")]
    for field, limit, message in limits:
        folder = tmp_path / field
        with monkeypatch.context() as patch:
            patch.setattr(batch, field, limit)
            with pytest.raises(ValueError, match=message):
                operator.retrieve(attempt, ARCHIVE, folder)
        assert not list(folder.iterdir()) and operator.current() == receipt
    path = operator.retrieve(attempt, ARCHIVE, tmp_path / "valid")
    assert operator.current()["archive_generation"] is None
    assert operator.current()["provider_observed_at"] == receipt["provider_observed_at"]
    assert cloud.calls == ["stage", "submit", "describe"] + ["download"] * 5
    with tarfile.open(path) as tar:
        count = len(tar.getmembers())
    expanded = len(gzip.decompress(path.read_bytes()))
    monkeypatch.setattr(batch, "MAX_ARCHIVE_MEMBERS", count)
    monkeypatch.setattr(batch, "MAX_EXPANDED_BYTES", expanded)
    assert batch._check_archive(path, receipt["review"]["files"], attempt)
    monkeypatch.setattr(batch, "MAX_ARCHIVE_MEMBERS", count - 1)
    with pytest.raises(ValueError, match="member limit"):
        batch._check_archive(path, receipt["review"]["files"], attempt)
    monkeypatch.setattr(batch, "MAX_ARCHIVE_MEMBERS", count)
    with path.open("ab") as stream:
        stream.write(gzip.compress(b"x"))
    with pytest.raises(ValueError, match="Expanded archive"):
        batch._check_archive(path, receipt["review"]["files"], attempt)


@pytest.mark.parametrize("kind", [tarfile.XHDTYPE, tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_SPARSE])
def test_reject_large_extensions_or_sparse_before_reading_body(tmp_path, kind):
    path = tmp_path / ARCHIVE
    header = tarfile.TarInfo("extension")
    header.type = kind
    header.size = 1024 * 1024 + 1
    path.write_bytes(gzip.compress(header.tobuf(format=tarfile.GNU_FORMAT)))
    with pytest.raises(ValueError, match="Oversized tar extension|Unsupported archive member"):
        batch._check_archive(path, {}, "attempt")


def test_directory_entries_count_towards_member_limit(tmp_path, monkeypatch):
    path = tmp_path / ARCHIVE
    with tarfile.open(path, "w:gz") as tar:
        for name in ("first", "second"):
            entry = tarfile.TarInfo(name)
            entry.type = tarfile.DIRTYPE
            tar.addfile(entry)
    monkeypatch.setattr(batch, "MAX_ARCHIVE_MEMBERS", 1)
    with pytest.raises(ValueError, match="member limit"):
        batch._check_archive(path, {}, "attempt")


def test_preflight_requires_bounded_object_before_copy(succeeded, tmp_path, monkeypatch):
    operator, cloud, receipt = succeeded
    real_path = BatchOperator(operator.journal)
    calls = []
    monkeypatch.setattr(batch, "_gcloud", lambda: "stub")

    def describe(args, **options):
        assert args[1:5] == ["storage", "objects", "describe", cloud.prefix + ARCHIVE]
        calls.append(args)
        if response is None:
            raise subprocess.CalledProcessError(1, args, stderr="private error")
        return SimpleNamespace(stdout=response)

    monkeypatch.setattr(subprocess, "run", describe)
    invalid = [None, "not JSON", "{}", "null", '{"size":"2"}',
               '{"size":"1","generation":"invalid"}',
               *(json.dumps(dict(size=value, generation="123")) for value in
                 (None, True, 0, -1, 1.5, "10 MB", batch.MAX_DOWNLOAD_BYTES + 1))]
    destination = tmp_path / "output"
    for response in invalid:
        with pytest.raises(ValueError, match="archive size|transfer limit"):
            real_path.retrieve(receipt["review"]["attempt"], ARCHIVE, destination)
        assert not destination.exists() and real_path.current() == receipt
    assert len(calls) == len(invalid)


def test_generation_pinned_download_and_size_recheck(succeeded, tmp_path, monkeypatch):
    operator, cloud, receipt = succeeded
    attempt = receipt["review"]["attempt"]
    # Create the small object using the injected fixture, then stub every SDK call.
    source = tmp_path / "object"
    cloud(["gcloud", "storage", "cp", cloud.prefix + ARCHIVE, str(source),
           "--project=test-project", "--quiet"], check=True, timeout=120)
    data = source.read_bytes()
    generation = "9007199254740993"  # Exact text beyond JavaScript's safe integer range.
    real_path = BatchOperator(operator.journal)
    monkeypatch.setattr(batch, "_gcloud", lambda: "stub")
    monkeypatch.setattr(batch, "MAX_DOWNLOAD_BYTES", len(data))
    calls = []

    def transport(args, **options):
        calls.append(args[2])
        if args[2] == "objects":
            assert args[3:7] == ["describe", cloud.prefix + ARCHIVE, "--raw", "--format=json"]
            return SimpleNamespace(stdout=json.dumps({"size": str(len(data)), "generation": generation}))
        assert args[2:4] == ["cp", cloud.prefix + ARCHIVE + "#" + generation]
        assert "--do-not-decompress" in args
        Path(args[4]).write_bytes(payload)
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(subprocess, "run", transport)
    with monkeypatch.context() as patch:
        patch.setattr(batch.shutil, "disk_usage", lambda path: SimpleNamespace(free=len(data) - 1))
        with pytest.raises(ValueError, match="Insufficient space"):
            real_path.retrieve(attempt, ARCHIVE, tmp_path / "full")
    payload = data[:-1]
    with pytest.raises(ValueError, match="verified bounds"):
        real_path.retrieve(attempt, ARCHIVE, tmp_path / "short")
    assert not list((tmp_path / "short").iterdir()) and real_path.current() == receipt
    payload = data
    assert real_path.retrieve(attempt, ARCHIVE, tmp_path / "ok").read_bytes() == data
    assert calls == ["objects", "objects", "cp", "objects", "cp"]
    reopened = BatchOperator(operator.journal)
    saved = reopened.current()
    assert reopened.history()[-1] == saved
    assert saved["review"]["bucket"] == TARGET["bucket"]
    assert saved["review"]["attempt"] == attempt
    assert saved["archive"] == ARCHIVE
    assert saved["archive_generation"] == generation
    assert saved["archive_sha256"] == sha256(data).hexdigest()

    generation = "9007199254740994"
    calls.clear()
    with pytest.raises(ValueError, match="generation differs"):
        reopened.retrieve(attempt, ARCHIVE, tmp_path / "replacement")
    assert calls == ["objects"] and reopened.current() == saved

    # Model a pre-generation journal without touching the verified archive.
    legacy = dict(saved)
    del legacy["archive_generation"]
    with reopened._db() as db:
        db.execute("UPDATE attempts SET receipt=?", (json.dumps(legacy),))
    older = BatchOperator(operator.journal)
    assert older.current() == older.history()[-1] == legacy
    assert older.current().get("archive_generation") is None


def test_two_operators_one_approval_one_commitment_after_lost_reply(pair):
    first, cloud = pair
    request = first.prepare(SWEEP, **TARGET)
    approved = approval(first, request)
    other = BatchOperator(first.journal, run=cloud)
    assert other.budget()["approval"] == approved

    def collide(args, **options):
        if args[1:3] == ["storage", "cp"]:
            assert other.current()["state"] == "STAGING"
            with pytest.raises(ValueError, match="busy"):
                other.submit(approved)
        return cloud(args, **options)

    first.run = collide
    cloud.fault = "submit"
    with pytest.raises(subprocess.TimeoutExpired):
        first.submit(approved)
    assert other.current()["state"] == "SUBMISSION_UNKNOWN"
    with pytest.raises(ValueError, match="pending review"):
        other.submit(approved)
    assert len(other.history()) == 1
    assert other.budget()["committed"] == "1.25"
    assert cloud.calls == ["stage", "submit"]


def test_preview_keeps_order_and_requires_review(pair):
    operator, cloud = pair
    yaml = pytest.importorskip("yaml")
    example = Path(__file__).resolve().parents[1] / "examples/configs/matched-9s.yaml"
    config = yaml.safe_load(example.read_text(encoding="utf-8"))
    config["training"]["policy_seeds"] = [12, 11, 13]
    review = operator.prepare(config, definition_id="def-123", variant=2, **TARGET)
    assert review["review"]["variant"] == 2 and review["review"]["definition_id"] == "def-123"
    files = review["review"]["files"]
    plan = json.loads(files["plan.json"])
    assert plan["input_sha256"] == sha256(files["config.yaml"].encode()).hexdigest()
    assert plan["resolved"]["training"]["policy_seeds"] == [12, 11, 13]
    approved = approval(operator, review)
    assert approved != review["review_sha256"]
    with pytest.raises(ValueError):
        operator.submit(review["review_sha256"])
    with pytest.raises(ValueError, match="Approval"):
        operator.submit("stale")
    with pytest.raises(ValueError, match="already exists"):
        operator.prepare(config, **TARGET)
    assert cloud.calls == []


@pytest.mark.parametrize("bad", [dict(project="--flag"), dict(bucket="test/no"), dict(image="image:latest"),
                                dict(definition_id="study", variant=1), dict(variant=0)])
def test_invalid_target_or_study(pair, bad):
    operator, cloud = pair
    with pytest.raises(ValueError):
        operator.prepare(SWEEP, **{**TARGET, **bad})
    assert operator.current() is None and not cloud.calls


def test_uncertain_submission_and_lost_poll(pair):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    approved = approval(operator, request)
    cloud.fault = "submit"
    with pytest.raises(subprocess.TimeoutExpired):
        operator.submit(approved)
    reopened = BatchOperator(operator.journal, run=cloud)
    assert reopened.current()["state"] == "SUBMISSION_UNKNOWN"
    with pytest.raises(ValueError):
        reopened.submit(approved)
    with pytest.raises(ValueError):
        reopened.retry(request["review"]["attempt"])
    cloud.fault = "wrong"
    with pytest.raises(ValueError):
        reopened.refresh()
    cloud.fault = None
    last = reopened.refresh()
    assert last["state"] == "RUNNING"
    cloud.fault = "denied"
    with pytest.raises(subprocess.CalledProcessError):
        reopened.refresh()
    assert reopened.current() == last
    assert cloud.calls.count("submit") == 1


def test_missing_sdk_leaves_preview_ready(tmp_path, monkeypatch):
    operator = BatchOperator(tmp_path / "new.sqlite")
    receipt = operator.prepare(SWEEP, **TARGET)
    approved = approval(operator, receipt)
    commands = []
    monkeypatch.setattr("junctionrl.deployment.operator.shutil.which", commands.append)
    with pytest.raises(FileNotFoundError, match="Google Cloud CLI"):
        operator.submit(approved)
    assert commands == ["gcloud.cmd" if os.name == "nt" else "gcloud"]
    assert operator.current() == receipt
    assert operator.budget()["approval"] == approved


def test_operator_rechecks_spending_on_reopen_and_allows_stop_while_off(pair, tmp_path):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    assert not operator.budget()["enabled"]
    approved = approval(operator, request)
    budget.configure(tmp_path, enabled=False, currency="EUR", limit="100")
    reopened = BatchOperator(operator.journal, run=cloud)
    assert not reopened.budget()["enabled"]
    with pytest.raises(ValueError):
        reopened.submit(approved)
    budget.configure(tmp_path, enabled=True, currency="EUR", limit="100")
    with pytest.raises(ValueError):
        reopened.submit(approved)
    assert reopened.current() == request and not cloud.calls
    reopened.submit(reopened.budget()["approval"])
    budget.configure(tmp_path, enabled=False, currency="EUR", limit="100")
    attempt = request["review"]["attempt"]
    assert reopened.cancel(attempt)["state"] == "CANCELLATION_IN_PROGRESS"
    assert cloud.calls == ["stage", "submit", "describe", "cancel", "describe"]


def test_operator_rechecks_spending_after_staging(pair, tmp_path):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    approved = approval(operator, request)

    def disable_after_upload(*args, **kwargs):
        result = cloud(*args, **kwargs)
        if cloud.calls[-1] == "stage":
            budget.configure(tmp_path, enabled=False, currency="EUR", limit="100")
        return result

    operator.run = disable_after_upload
    with pytest.raises(ValueError):
        operator.submit(approved)
    assert cloud.calls == ["stage"]
    assert operator.current()["state"] == "FAILED"
    assert Decimal(operator.budget()["committed"]) == Decimal("1.25")
    with pytest.raises(ValueError):
        operator.retry(request["review"]["attempt"])
    assert len(operator.history()) == 1


def test_unknown_state_does_not_override_previous_receipt(pair):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    previous = operator.submit(approval(operator, request))
    cloud.state = "STATE_UNSPECIFIED"
    with pytest.raises(ValueError, match="Unknown Batch state"):
        operator.refresh()
    assert operator.current() == previous


def test_cancel_timeout_then_stale_poll(pair):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    operator.submit(approval(operator, request))
    cloud.fault = "cancel"
    with pytest.raises(subprocess.TimeoutExpired):
        operator.cancel(request["review"]["attempt"])
    cloud.fault = None
    cloud.state = "RUNNING"
    assert operator.current()["state"] == "CANCEL_UNCERTAIN"
    assert operator.refresh()["state"] == "RUNNING"
    assert operator.cancel(request["review"]["attempt"])["state"] == "CANCELLATION_IN_PROGRESS"
    cloud.state = "SUCCEEDED"
    assert operator.refresh()["state"] == "SUCCEEDED"


def test_failed_upload_can_only_retry_with_new_review(pair):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    approved = approval(operator, request)
    cloud.fault = "denied"
    with pytest.raises(subprocess.CalledProcessError):
        operator.submit(approved)
    assert operator.current()["failure"] == "staging"
    second = operator.retry(request["review"]["attempt"])
    assert second["review_sha256"] != request["review_sha256"]
    successor = approval(operator, second)
    assert approved != successor
    with pytest.raises(ValueError):
        operator.submit(approved)
    assert cloud.calls == ["stage"]


def test_failed_cancel_can_retry_after_reconciliation(pair, monkeypatch):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    attempt = request["review"]["attempt"]
    operator.submit(approval(operator, request))
    operator.run = None
    monkeypatch.setattr("junctionrl.deployment.operator.shutil.which", lambda cmd: None)
    with pytest.raises(FileNotFoundError):
        operator.cancel(attempt)
    assert operator.current()["state"] == "RUNNING"
    operator.run = cloud
    cloud.fault = "denied"
    with pytest.raises(subprocess.CalledProcessError):
        operator.cancel(attempt)
    assert operator.current()["state"] == "CANCEL_FAILED"
    cloud.fault = None
    cloud.state = "RUNNING"
    assert operator.refresh()["state"] == "RUNNING"
    assert operator.cancel(attempt)["state"] == "CANCELLATION_IN_PROGRESS"


def test_cancel_reconnect_and_retry(pair):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    first = request["review"]["attempt"]
    operator.submit(approval(operator, request))
    assert operator.cancel(first)["state"] == "CANCELLATION_IN_PROGRESS"
    cloud.state = "RUNNING"
    assert operator.refresh()["state"] == "CANCELLATION_IN_PROGRESS"
    with pytest.raises(ValueError):
        operator.cancel(first)
    cloud.state = "CANCELLED"
    assert operator.refresh()["state"] == "CANCELLED"
    retry = operator.retry(first)
    assert retry["review"]["job_id"] == request["review"]["job_id"]
    assert retry["review"]["predecessor"] == first != retry["review"]["attempt"]
    cloud.state = "RUNNING"
    operator.submit(approval(operator, retry))
    with pytest.raises(ValueError):
        operator.cancel(first)
    assert Decimal(operator.budget()["committed"]) == Decimal("2.50")
    assert cloud.calls.count("cancel") == 1
    assert [r["state"] for r in operator.history()] == ["CANCELLED", "RUNNING"]


def test_active_upload_blocks_replacement(pair):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    other = BatchOperator(operator.journal, run=cloud)
    approved = approval(operator, request)

    def paused(*args, **kwargs):
        response = cloud(*args, **kwargs)
        if cloud.calls[-1] == "stage":
            assert other.current()["state"] == "STAGING"
            with pytest.raises(ValueError, match="busy"):
                other.submit(approved)
            with pytest.raises(ValueError, match="busy"):
                other.retry(request["review"]["attempt"])
        return response

    operator.run = paused
    assert operator.submit(approved)["state"] == "RUNNING"
    assert cloud.calls == ["stage", "submit", "describe"]
    assert len(other.history()) == 1


def test_interrupted_upload_releases_journal_for_retry(pair):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    approved = approval(operator, request)

    def interrupted(*args, **kwargs):
        cloud(*args, **kwargs)
        raise KeyboardInterrupt

    operator.run = interrupted
    with pytest.raises(KeyboardInterrupt):
        operator.submit(approved)
    other = BatchOperator(operator.journal, run=cloud)
    assert other.current()["state"] == "STAGING"
    successor = other.retry(request["review"]["attempt"])
    assert successor["state"] == "PREPARED"
    assert successor["review"]["predecessor"] == request["review"]["attempt"]
    assert successor["review_sha256"] != request["review_sha256"]
    assert cloud.calls == ["stage"]


def test_refresh_and_cancel_exclude_each_other_through_followup_poll(pair):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    attempt = request["review"]["attempt"]
    operator.submit(approval(operator, request))
    other = BatchOperator(operator.journal, run=cloud)
    observed = []

    def paused(*args, **kwargs):
        response = cloud(*args, **kwargs)
        observed.append(other.current()["state"])
        with pytest.raises(ValueError, match="busy"):
            other.refresh()
        with pytest.raises(ValueError, match="busy"):
            other.cancel(attempt)
        return response

    operator.run = paused
    assert operator.refresh()["state"] == "RUNNING"
    assert operator.cancel(attempt)["state"] == "CANCELLATION_IN_PROGRESS"
    assert observed == ["RUNNING", "CANCEL_UNCERTAIN", "CANCEL_REQUESTED"]
    assert cloud.calls == ["stage", "submit", "describe", "describe", "cancel", "describe"]
    cloud.state = "CANCELLED"
    assert other.refresh()["state"] == "CANCELLED"


def test_rename_failure_leaves_receipt_unchanged_and_allows_retrieval(pair, tmp_path, monkeypatch):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    attempt = request["review"]["attempt"]
    cloud.state = "SUCCEEDED"
    before = operator.submit(approval(operator, request))
    destination = tmp_path / "failed"

    def fail_rename(path, target):
        assert target == destination / ARCHIVE
        raise PermissionError("rename denied")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", fail_rename)
        with pytest.raises(PermissionError, match="rename denied"):
            operator.retrieve(attempt, ARCHIVE, destination)
    assert not list(destination.iterdir())
    other = BatchOperator(operator.journal, run=cloud)
    assert other.current() == before
    result = other.retrieve(attempt, ARCHIVE, tmp_path / "fresh")
    assert other.current()["archive_sha256"] == sha256(result.read_bytes()).hexdigest()
    assert cloud.calls.count("download") == 2


def test_retrieval_rejects_wrong_incomplete_or_unsafe_results(pair, tmp_path):
    operator, cloud = pair
    request = operator.prepare(SWEEP, **TARGET)
    attempt = request["review"]["attempt"]
    cloud.state = "SUCCEEDED"
    operator.submit(approval(operator, request))
    with pytest.raises(ValueError):
        operator.retry(attempt)
    with pytest.raises(ValueError):
        operator.retrieve(attempt, "../other.tar.gz", tmp_path / "other")
    for fault in ["download", "changed", "unsafe", "truncated", "incomplete", "attempt",
                  "receipt", "manifest", "episode"]:
        cloud.fault = fault
        with pytest.raises((ValueError, EOFError, subprocess.TimeoutExpired)):
            operator.retrieve(attempt, ARCHIVE, tmp_path / fault)
        assert not list((tmp_path / fault).iterdir())
    cloud.fault = None
    result = operator.retrieve(attempt, ARCHIVE, tmp_path / "verified")
    assert operator.current()["archive_sha256"] == sha256(result.read_bytes()).hexdigest()
    assert cloud.calls.count("submit") == 1


def test_training_archive_needs_complete_verified_report(pair, tmp_path):
    operator, cloud = pair
    yaml = pytest.importorskip("yaml")
    example = Path(__file__).resolve().parents[1] / "examples/configs/matched-9s.yaml"
    request = operator.prepare(yaml.safe_load(example.read_text(encoding="utf-8")), **TARGET)
    attempt = request["review"]["attempt"]
    cloud.state = "SUCCEEDED"
    operator.submit(approval(operator, request))
    for fault in ["incomplete", "checksum", "attempt", "manifest", "seed", "policy",
                  "model", "recording", "pointer", "validation"]:
        cloud.fault = fault
        with pytest.raises(ValueError):
            operator.retrieve(attempt, ARCHIVE, tmp_path / fault)
    cloud.fault = None
    assert operator.retrieve(attempt, ARCHIVE, tmp_path / "good").is_file()


@pytest.mark.parametrize("kind", ["train", "evaluate"])
def test_sweep_needs_task_receipt_and_payload(kind):
    task = dict(id=kind, kind=kind, train_task="train", config={
        "algorithm": {"name": "dqn"},
        "training": {"policy_seeds": [11], "episodes": 3, "recording": {"every_episodes": 2}},
    })
    row = dict(id=kind, kind=kind, status="complete", result={"run": "run"})
    run = "task-train/run/"
    history = ["episode-000002-first", "episode-000004-last"]
    documents = {f"task-{kind}/result.json": row,
                 run + "policies/11/latest.json": {"checkpoint": history[-1], "history": history}}
    if kind == "train":
        files = ["manifest.json", "validation.json", "policies/11/experience/manifest.json"]
        for name in history:
            for file in ["state.json", "model.zip", "replay.pkl.gz"]:
                files.append(f"policies/11/checkpoints/{name}/{file}")
        for episode in (2, 4):
            key = sha256(f"dqn:11:{episode}".encode()).hexdigest()
            files.append(f"policies/11/experience/{key}.episode")
    else:
        files = ["manifest.json", "evaluation.json", "report.json", "report.html",
                 "report.csv", "summary.md", "report-checksums.json"]
    payloads = {run + name for name in files}
    _check_task(task, row, documents, payloads)
    with pytest.raises(ValueError, match="receipt"):
        _check_task(task, row, {}, payloads)
    for path in payloads:
        with pytest.raises(ValueError, match="payload"):
            _check_task(task, row, documents, payloads - {path})
