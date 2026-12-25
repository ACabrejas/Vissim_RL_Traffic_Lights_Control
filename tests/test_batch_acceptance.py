"""Loopback acceptance for the offline Batch workbench. No workers or provider."""
from base64 import b64decode
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import tarfile
from threading import Thread
from zipfile import ZipFile

import pytest

from junctionrl.deployment import budget
from junctionrl.experiments.reporting import _differences
from junctionrl.gui.app import Handler, initialize, main

pytest.importorskip("yaml")

TARGET = dict(project="demo-project", region="us-central1", bucket="demo-results",
              image="us-central1-docker.pkg.dev/demo-project/repo/demo@sha256:" + "a" * 64,
              service_account="worker@demo-project.iam.gserviceaccount.com")
ARCHIVE = "artifacts-" + "b" * 32 + ".tar.gz"


class Transport:
    state = "RUNNING"
    fail = None

    def __init__(self):
        self.calls = []

    def __call__(self, args, **kwargs):
        assert args[0] == "gcloud" and kwargs["check"]
        out = ""
        if args[1:3] == ["storage", "cp"]:
            if args[3] == "--if-generation-match=0":
                action = "stage"
                self.prefix = args[-3]
                self.files = {Path(p).name: Path(p).read_bytes() for p in args[4:-3]}
            else:
                action = "download"
                assert args[3] == self.prefix + ARCHIVE
                if self.fail == "partial":
                    Path(args[4]).write_bytes(b"partial")
                else:
                    write_archive(Path(args[4]), self.files, self.prefix.rstrip("/").split("/")[-1])
        else:
            assert args[1:3] == ["batch", "jobs"]
            action, attempt = args[3:5]
            assert self.prefix == f"gs://demo-results/runs/{attempt}/"
            if action == "describe":
                out = json.dumps({"labels": {"junctionrl-attempt": attempt},
                                  "status": {"state": self.state}})
            elif action == "cancel":
                self.state = "CANCELLED"
            else:
                assert action == "submit"
        self.calls.append(action)
        if self.fail == action:
            raise subprocess.TimeoutExpired(["private-command"], 5, stderr="private-stderr")
        return subprocess.CompletedProcess(args, 0, stdout=out)


def write_archive(path, files, attempt):
    """Synthetic evidence for the starter study. No executable model content."""
    config = json.loads(files["plan.json"])["resolved"]
    checkpoint = "episode-000006-abcd"
    metrics = dict(scheduled=4, inserted=3, arrived=2, routes_sha256="c" * 64,
                   mean_queue_vehicles=1, vehicle_time_loss_s=3)
    evaluation = dict(schema_version=1, phase="evaluation", checkpoints={"11": checkpoint}, pairs=[
        dict(traffic_seed=seed, policies={"11": metrics}, baselines=dict(queue=metrics, fixed=metrics))
        for seed in config["evaluation"]["traffic_seeds"]])
    validation = dict(schema_version=1, phase="validation", checkpoints={"11": checkpoint}, pairs=[
        dict(traffic_seed=seed, policies={"11": metrics}, baselines={})
        for seed in config["validation"]["traffic_seeds"]])
    report = {"manifest.json": json.dumps(dict(schema_version=1, config=config,
                                                started_at_utc="2026-12-24T00:00:00Z")).encode(),
              "evaluation.json": json.dumps(evaluation).encode(), "report.html": b"demo",
              "report.csv": b"demo", "summary.md": b"demo", "validation.json": json.dumps(validation).encode()}
    report["report.json"] = json.dumps(dict(
        schema_version=1, environment=config["environment"], algorithm="ppo",
        requested_episodes=6, routes_verified=True,
        evaluation_traffic_seeds=config["evaluation"]["traffic_seeds"],
        policies=[dict(policy_seed=11, checkpoint=checkpoint, completed_episodes=6, decisions=108,
                       paired_differences={base: _differences(evaluation["pairs"], "11", base)
                                           for base in ("fixed", "queue")})]
    )).encode()
    report["checkpoint-validation.json"] = json.dumps(dict(
        phase="validation", checkpoints={"11": checkpoint},
        pairs=[dict(policy_seed=11, completed_episodes=6, decisions=108, metrics=metrics,
                    traffic_seed=seed, checkpoint=checkpoint)
               for seed in config["validation"]["traffic_seeds"]]
    )).encode()
    hashes = {k: sha256(v).hexdigest() for k, v in report.items()}
    report["report-checksums.json"] = json.dumps(dict(schema_version=1, sha256=hashes)).encode()
    policy = "policies/11/"
    report[policy + "latest.json"] = json.dumps(dict(checkpoint=checkpoint)).encode()
    report[policy + f"checkpoints/{checkpoint}/model.zip"] = b"inert"
    report[policy + f"checkpoints/{checkpoint}/state.json"] = json.dumps(dict(
        completed_episodes=6, decisions=108,
        episodes=[dict(episode=i, traffic_metrics=metrics) for i in range(1, 7)]
    )).encode()
    members = {**files, "attempt-id.txt": (attempt + "\n").encode(), "exit-code.txt": b"0\n"}
    members.update({"results/" + k: v for k, v in report.items()})
    with tarfile.open(path, "w:gz") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, BytesIO(data))


@pytest.fixture(autouse=True)
def no_processes(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("Unexpected subprocess")
    monkeypatch.setattr(subprocess, "Popen", blocked)


@contextmanager
def session(workspace, transport, enabled=True, *, live=False):
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        initialize(server, [], workspace, batch_preview=enabled and not live, batch_live=live)
        server.batch_run = transport
        worker = Thread(target=server.serve_forever, args=(0.02,))
        worker.start()
        try:
            yield Client(server)
        finally:
            server.shutdown()
            worker.join()


class Client:
    def __init__(self, server):
        self.server = server
        self.headers = {}

    def request(self, path, body=None, *, status=200, **headers):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        fields = {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{conn.port}"}
        if path.startswith("/batch/"):
            fields.update(self.headers)
        try:
            conn.request("GET" if body is None else "POST", path,
                         None if body is None else json.dumps(body), {**fields, **headers})
            response = conn.getresponse()
            raw = response.read()
            assert response.status == status, raw[:400]
            assert b"private-command" not in raw and b"private-stderr" not in raw
            if response.status in (403, 404):
                return
            data = json.loads(raw)
            if response.status in (400, 409):
                assert data["error"]
            elif path.startswith("/batch/"):
                assert data["live"] is self.server.batch_live
            return data
        finally:
            conn.close()

    def batch(self, action, **body):
        return self.request("/batch/" + action, body)

    def reject(self, action, **body):
        self.request("/batch/" + action, body, status=400)

    def study(self):
        config = self.request("/data/0")["config"]
        other = json.loads(json.dumps(config))
        other["environment"]["decision_s"] = 6
        configs = [row["config"] for row in self.request("/validate", dict(configs=[config, other]))]
        return definition(configs, self.request("/capabilities")["version"])


def definition(configs, version):
    fields = dict(format="junctionrl.workbench.definition", version=1, packageVersion=version)
    encoded = json.dumps(dict(fields, configs=configs), sort_keys=True, separators=(",", ":"))
    return dict(fields, seedMode="explicit", execution="planning-only",
                definitionId=sha256(encoded.encode()).hexdigest(),
                variants=[dict(config=c) for c in configs])


def ids(receipt):
    return dict(jobId=receipt["review"]["job_id"], attemptId=receipt["review"]["attempt"])


def approval(receipt):
    return dict(**ids(receipt), approved_sha256=receipt["budget"]["approval"])


def quoted(client, receipt):
    workspace = client.server.batch_root.parent
    if not budget.read(workspace)["enabled"]:
        budget.configure(workspace, enabled=True, currency="EUR", limit="100")
    budget.quote(workspace, review_sha256=receipt["review_sha256"], currency="EUR",
                 amount="1.25", assumptions="Simulated gross cost for this attempt.")
    return client.batch("current", jobId=ids(receipt)["jobId"])


def prepare(client):
    return client.batch("prepare", definition=client.study(), variant=2, target=TARGET)


@pytest.mark.parametrize("flags,enabled,live", [
    ([], False, False), (["--batch-preview"], True, False), (["--batch-live"], True, True),
])
def test_cli_batch_startup(tmp_path, monkeypatch, flags, enabled, live):
    started = []

    def inspect(server):
        assert server.server_address[0] == "127.0.0.1"
        assert server.batch_run is None
        assert bool(server.batch_session) is live
        started.append((server.batch_enabled, server.batch_live))

    monkeypatch.setattr(ThreadingHTTPServer, "serve_forever", inspect)
    monkeypatch.setattr("junctionrl.deployment.operator._gcloud", lambda: pytest.fail("CLI on startup"))
    main(["--workspace", str(tmp_path), "--no-browser", *flags])
    assert started == [(enabled, live)]


@pytest.mark.parametrize("flags", [["--batch-preview", "--batch-live"], ["--batch-l"]])
def test_live_requires_exact_exclusive_option(monkeypatch, flags):
    monkeypatch.setattr(ThreadingHTTPServer, "serve_forever", lambda server: pytest.fail("Unexpected server"))
    with pytest.raises(SystemExit) as error:
        main(["--no-browser", *flags])
    assert error.value.code == 2


def test_live_rejects_stale_modes_before_dispatch(tmp_path, monkeypatch):
    transport = Transport()
    monkeypatch.setattr("junctionrl.deployment.operator._gcloud", lambda: "gcloud")
    monkeypatch.setattr(subprocess, "run", transport)
    header = "X-JunctionRL-Batch-Session"
    with session(tmp_path, None) as preview:
        receipt = quoted(preview, prepare(preview))
        assert "session" not in preview.request("/batch-capabilities")
    with session(tmp_path, transport) as simulated:
        assert prepare(simulated) == receipt
        assert "session" not in simulated.request("/batch-capabilities")

    with session(tmp_path, None, live=True) as api:
        mode = api.request("/batch-capabilities")
        token = mode["session"]
        assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)
        assert mode == dict(enabled=True, live=True, simulated=False, session=token)
        assert api.request("/batch-capabilities") == mode
        # An otherwise valid approval cannot promote an old tab to live mode.
        api.request("/batch/list", {}, status=409)
        api.request("/batch/prepare", dict(definition=api.study(), variant=1, target=TARGET), status=409)
        api.request("/batch/submit", approval(receipt), status=409)
        api.request("/batch/submit", approval(receipt), status=409,
                    **{header: token, header.lower(): token})
        for stale in ("preview", "simulated", "", "live", "x" * 43):
            api.request("/batch/submit", approval(receipt), status=409, **{header: stale})
        for action in ("refresh", "cancel", "retry", "retrieve", "open"):
            api.request("/batch/" + action, ids(receipt), status=409, **{header: "simulated"})
        api.headers[header] = token
        assert [ids(r) for r in api.batch("list")["jobs"]] == [ids(receipt)]
        for headers in ({"Origin": "http://invalid.invalid"}, {"Host": "invalid.invalid"},
                        {"Content-Type": "text/plain"}):
            api.request("/batch/submit", approval(receipt), status=403, **headers)
        assert api.batch("current", jobId=ids(receipt)["jobId"])["state"] == "PREPARED"
        assert not transport.calls

    with session(tmp_path, None, live=True) as api:
        api.headers[header] = token
        api.request("/batch/submit", approval(receipt), status=409)
        fresh = api.request("/batch-capabilities")["session"]
        assert fresh != token
        api.headers[header] = fresh
        api.reject("submit", **ids(receipt), approved_sha256="0" * 64)
        assert not transport.calls
        assert api.batch("submit", **approval(receipt))["state"] == "RUNNING"
        api.reject("submit", **approval(receipt))
        assert api.batch("cancel", **ids(receipt))["state"] == "CANCELLED"
        assert transport.calls == ["stage", "submit", "describe", "cancel", "describe"]

    with session(tmp_path, transport) as simulated:
        simulated.headers[header] = fresh
        simulated.request("/batch/retry", ids(receipt), status=409)
        simulated.headers.clear()
        assert simulated.batch("current", jobId=ids(receipt)["jobId"])["state"] == "CANCELLED"


def test_disabled_and_local_paths(tmp_path):
    transport = Transport()
    for enabled in (False, True):
        with session(tmp_path, transport, enabled) as api:
            capabilities = api.request("/batch-capabilities")
            assert capabilities == dict(enabled=enabled, live=False, simulated=True)
            assert capabilities["simulated"] is True
            if not enabled:
                api.request("/batch/list", {}, status=404)
            else:
                assert api.batch("list")["jobs"] == []
            doc = api.study()
            local = api.request("/prepare", dict(definition=doc))
            assert local["definitionId"] == doc["definitionId"]
            assert Path(local["output"]) == tmp_path / "jobs" / local["jobId"]
            assert len(local["yaml"]) == 2
            assert api.request("/jobs") == []
            for target, script in (("batch", "job.json"), ("slurm", "job.sbatch")):
                result = api.request("/deploy", dict(definition=doc, variant=2, target=target))
                with ZipFile(BytesIO(b64decode(result["archive"]))) as archive:
                    assert script in archive.namelist()
                    plan = json.loads(archive.read("plan.json"))
                    assert plan["resolved"] == doc["variants"][1]["config"]
                    assert plan["target"] == target
    assert transport.calls == []


def test_preview_and_reopen(tmp_path):
    with session(tmp_path, None) as api:
        capabilities = api.request("/batch-capabilities")
        assert capabilities == dict(enabled=True, live=False, simulated=False)
        assert capabilities["simulated"] is False
        receipt = quoted(api, prepare(api))
        assert receipt["state"] == "PREPARED" and receipt["local_verified"] is False
        review = receipt["review"]
        plan = json.loads(review["files"]["plan.json"])
        assert plan["workers"] == 1 and review["variant"] == 2
        assert plan["resolved"] == api.study()["variants"][1]["config"]
        assert prepare(api) == receipt
        api.reject("submit", **approval(receipt))
        for action in ("refresh", "cancel", "open"):
            api.reject(action, **ids(receipt))
        api.reject("retrieve", **ids(receipt), archive=ARCHIVE)
    transport = Transport()
    with session(tmp_path, transport) as api:
        assert prepare(api) == receipt
        job = dict(jobId=review["job_id"])
        assert api.batch("current", **job) == receipt
        assert [ids(r) for r in api.batch("list")["jobs"]] == [ids(receipt)]
        assert [ids(r) for r in api.batch("history", **job)["attempts"]] == [ids(receipt)]
    assert transport.calls == []


def test_spending_toggle_reconnect_and_cancel(tmp_path):
    transport = Transport()
    with session(tmp_path, None, enabled=False) as normal:
        settings = normal.request("/budget/read", {})
        assert settings["enabled"] is False
        normal.request("/budget/save", dict(enabled=False, currency="EUR", limit="100",
                                           revision=settings["revision"]),
                       **{"X-JunctionRL-Settings-Session": settings["session"]})
    with session(tmp_path, transport) as api:
        initial = prepare(api)
        assert initial["budget"]["enabled"] is False
        assert initial["budget"]["limit"] == "100"
        api.batch("quote", **ids(initial), review_sha256=initial["review_sha256"],
                  currency="EUR", amount="1.25", assumptions="Gross cost before credits.")
        api.reject("submit", **ids(initial), approved_sha256=initial["review_sha256"])
        budget.configure(tmp_path, enabled=True, currency="EUR", limit="100")
        reviewed = prepare(api)
        assert reviewed["budget"]["allowed"]
        assert transport.calls == []

    with session(tmp_path, transport) as api:
        assert prepare(api) == reviewed
        budget.configure(tmp_path, enabled=False, currency="EUR", limit="100")
        api.reject("submit", **approval(reviewed))

    with session(tmp_path, transport) as api:
        assert prepare(api)["budget"]["enabled"] is False
        budget.configure(tmp_path, enabled=True, currency="EUR", limit="100")
        api.reject("submit", **approval(reviewed))
        assert transport.calls == []
        current = prepare(api)
        assert current["budget"]["approval"] != reviewed["budget"]["approval"]
        assert api.batch("submit", **approval(current))["state"] == "RUNNING"
        budget.configure(tmp_path, enabled=False, currency="EUR", limit="100")
        assert api.batch("cancel", **ids(current))["state"] == "CANCELLED"
        api.reject("retry", **ids(current))
        history = api.batch("history", jobId=ids(current)["jobId"])["attempts"]
        assert [item["state"] for item in history] == ["CANCELLED"]
        assert transport.calls == ["stage", "submit", "describe", "cancel", "describe"]


def test_reject_invalid_reviews(tmp_path):
    transport = Transport()
    with session(tmp_path, transport) as api:
        doc = api.study()
        request = dict(definition=doc, variant=1, target=TARGET)
        for headers in ({"Origin": "http://invalid.invalid"}, {"Host": "invalid.invalid"},
                        {"Content-Type": "text/plain"}):
            api.request("/batch/prepare", request, status=403, **headers)
        for change in (dict(variant=True), dict(variant=3), dict(workers=2),
                       dict(target=dict(TARGET, image="demo:latest")),
                       dict(definition=dict(doc, definitionId="0" * 64))):
            api.reject("prepare", **{**request, **change})
        config = doc["variants"][0]["config"]
        config["algorithm"]["device"] = "cuda"
        api.reject("prepare", definition=definition([config], doc["packageVersion"]),
                   variant=1, target=TARGET)
        assert api.batch("list")["jobs"] == []
    assert transport.calls == []


def test_cancel_retry_and_stale_requests(tmp_path):
    transport = Transport()
    with session(tmp_path, transport) as api:
        first = quoted(api, prepare(api))
        old = ids(first)
        api.reject("submit", **old, approved_sha256="0" * 64)
        api.reject("submit", **old)
        api.reject("retry", **old)
        assert transport.calls == []
        assert api.batch("submit", **approval(first))["state"] == "RUNNING"
        api.reject("submit", **approval(first))
        api.reject("retry", **old)
        assert transport.calls == ["stage", "submit", "describe"]
        assert api.batch("cancel", **old)["state"] == "CANCELLED"
        calls = transport.calls.copy()
        second = quoted(api, api.batch("retry", **old))
        assert second["state"] == "PREPARED"
        assert ids(second)["jobId"] == old["jobId"]
        assert ids(second)["attemptId"] != old["attemptId"]
        api.reject("submit", **ids(second), approved_sha256=first["budget"]["approval"])
        api.reject("submit", **old, approved_sha256=second["budget"]["approval"])
        for action in ("refresh", "cancel", "retry", "open"):
            api.reject(action, **old)
        api.reject("retrieve", **old, archive=ARCHIVE)
        history = api.batch("history", jobId=old["jobId"])["attempts"]
        assert [ids(r) for r in history] == [old, ids(second)]
        assert [ids(r) for r in api.batch("list")["jobs"]] == [ids(second)]
        assert transport.calls == calls


def test_uncertain_submission(tmp_path):
    transport = Transport()
    transport.fail = "submit"
    with session(tmp_path, transport) as api:
        first = quoted(api, prepare(api))
        api.reject("submit", **approval(first))
    with session(tmp_path, transport) as api:
        assert api.batch("list")["jobs"][0]["state"] == "SUBMISSION_UNKNOWN"
        api.reject("retry", **ids(first))
        api.reject("submit", **approval(first))
        assert transport.calls == ["stage", "submit"]
        assert api.batch("refresh", **ids(first))["state"] == "RUNNING"
        assert transport.calls == ["stage", "submit", "describe"]


def test_retrieve_and_verify(tmp_path):
    transport = Transport()
    with session(tmp_path, transport) as api:
        doc = api.study()
        configs = [row["config"] for row in doc["variants"]]
        for config in configs:
            del config["training"]["recording"]
        study = definition(configs, doc["packageVersion"])
        first = quoted(api, api.batch("prepare", definition=study, variant=2, target=TARGET))
        key = ids(first)
        api.batch("submit", **approval(first))
        api.reject("retrieve", **key, archive=ARCHIVE)
        transport.state = "SUCCEEDED"
        assert api.batch("refresh", **key)["state"] == "SUCCEEDED"
        api.reject("open", **key)
        for name in ("../" + ARCHIVE, "nested\\" + ARCHIVE, "result.tar.gz", ARCHIVE + ".tmp"):
            api.reject("retrieve", **key, archive=name)
        api.reject("retrieve", **key, archive=ARCHIVE, destination=str(tmp_path))
        assert "download" not in transport.calls
        transport.fail = "partial"
        api.reject("retrieve", **key, archive=ARCHIVE)
        assert transport.calls.count("download") == 1
        assert api.batch("current", jobId=key["jobId"])["local_verified"] is False
        api.reject("open", **key)
        transport.fail = None
        receipt = api.batch("retrieve", **key, archive=ARCHIVE)
        path = api.server.batch_root / "downloads" / key["jobId"] / key["attemptId"] / ARCHIVE
        assert receipt["local_verified"] is True
        assert sha256(path.read_bytes()).hexdigest() == receipt["archive_sha256"]
        assert transport.calls.count("download") == 2
        calls = transport.calls.copy()
        api.reject("open", **key, directory=str(tmp_path))
        opened = api.batch("open", **key)
        assert opened["indices"] == [1] and opened["available"] == opened["total"] == 1
        assert api.batch("open", **key) == opened
        assert api.request("/catalog/1")["errors"] == []
        assert api.request("/data/0")["template"] is True
        assert not list(tmp_path.rglob("model.zip"))
        path.write_bytes(b"changed")
        assert api.batch("current", jobId=key["jobId"])["local_verified"] is False
        api.reject("open", **key)
        assert len(api.request("/runs")) == 2
        assert transport.calls == calls


def test_reopen_without_transport(tmp_path):
    transport = Transport()
    with session(tmp_path, transport) as api:
        first = quoted(api, prepare(api))
        key = ids(first)
        api.batch("submit", **approval(first))
    with session(tmp_path, None) as api:
        api.reject("refresh", **key)
        api.reject("cancel", **key)
        assert api.batch("current", jobId=key["jobId"])["state"] == "RUNNING"
    transport.state = "SUCCEEDED"
    with session(tmp_path, transport) as api:
        assert api.batch("refresh", **key)["state"] == "SUCCEEDED"
    with session(tmp_path, None) as api:
        api.reject("retrieve", **key, archive=ARCHIVE)
        assert not (api.server.batch_root / "downloads").exists()
    assert transport.calls == ["stage", "submit", "describe", "describe"]
