"""HTTP smoke checks using only the installed public package and temp state."""
from hashlib import sha256
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from junctionrl.gui import main
from junctionrl.gui.app import Handler, initialize
from junctionrl.gui.execution import starter, canonical, validated, capabilities, validate_config


class InstalledWorkbench(unittest.TestCase):
    def setUp(self):
        self.assertTrue(callable(main))
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        initialize(server, [], self.root)
        self.base = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)

    def fetch(self, path, doc=None, origin=None):
        data = json.dumps(doc).encode() if doc is not None else None
        request = Request(self.base + path, data=data, headers={
            "Origin": origin or self.base, "Content-Type": "application/json"})
        with urlopen(request, timeout=10) as response:
            return response.read()

    def test_assets_and_empty_workspace(self):
        self.assertIn(b"JunctionRL", self.fetch("/"))
        for name in ("workbench.js", "jobs.js", "deploy.js", "mark.svg", "jobs.css", "settings.js", "settings.css", "guide"):
            self.assertTrue(self.fetch("/" + name))
        self.assertEqual(json.loads(self.fetch("/jobs")), [])
        self.assertTrue(json.loads(self.fetch("/catalog/0"))["template"])
        self.assertFalse((self.root/"jobs").exists())

    def test_designer_uses_the_public_presets_and_preview(self):
        from junctionrl import study

        presets = json.loads(self.fetch("/presets"))
        self.assertEqual(presets, study.discover()["presets"])
        request = dict(schemaVersion=1, target="local", configs=[presets["demo"]["config"]],
                       metrics=["mean_queue_vehicles"])
        response = json.loads(self.fetch("/study/preview", request))
        self.assertEqual(response, study.preview(self.root, request))
        self.assertFalse((self.root / "jobs").exists())

    def test_cross_origin_rejected(self):
        with self.assertRaises(HTTPError) as ctx:
            self.fetch("/submit", {}, "https://example.org")
        self.assertEqual(ctx.exception.code, 403)

    def test_stage_validation_without_run(self):
        config = starter()["config"]
        config["environment"]["stage_indices"] = [0, 1, 2, 3]
        self.assertEqual(validate_config(config)["errors"], [])

    def test_prepare_without_execution(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("Install PyYAML for local preparation")
        configs = []
        for interval in (9, 6):
            config = starter()["config"]
            config["training"]["policy_seeds"] = [13, 11, 12]
            config["environment"]["decision_s"] = interval
            configs.append(config)
        identity = dict(format="junctionrl.workbench.definition", version=1,
                        packageVersion=capabilities()["version"])
        digest = sha256(canonical(dict(**identity, configs=configs)).encode()).hexdigest()
        definition = dict(**identity, seedMode="explicit", execution="planning-only",
                          definitionId=digest, variants=[{"config": c} for c in configs])
        result = json.loads(self.fetch("/prepare", {"definition": definition}))
        self.assertEqual([yaml.safe_load(text) for text in result["yaml"]], configs)
        self.assertFalse(Path(result["output"]).exists())
        with self.assertRaises(HTTPError):
            self.fetch("/submit", {"jobId": "unconfirmed", "definition": definition})
        configs[-1]["training"]["policy_seeds"].reverse()
        with self.assertRaises(ValueError):
            validated(definition)
        self.assertFalse((self.root/"jobs").exists())

    def test_partial_results_and_repeat_registration(self):
        from unittest.mock import patch
        from junctionrl.gui.app import results
        from types import SimpleNamespace
        from threading import RLock
        server = SimpleNamespace(jobs_root=self.root, runs=[None], seeds=[None], guard=RLock())
        job = dict(id="demo", total=2, state="completed", results=["variant-1","variant-2"])
        first, second = [self.root/"demo"/name for name in job["results"]]
        for path in (first, second):
            path.mkdir(parents=True)
        with patch("junctionrl.gui.runner.status", return_value=job), \
             patch("junctionrl.gui.adapter._run_manifest", return_value=starter()):
            (first/"manifest.json").touch()
            with self.assertRaisesRegex(ValueError, "variant-2"):
                results(server, "demo")
            self.assertEqual(server.runs,[None])
            job.update(state="running", results=["variant-1"])
            self.assertEqual(results(server,"demo")["indices"],[1])
            (second/"manifest.json").touch()
            job.update(state="completed", results=["variant-1","variant-2"])
            for _ in range(2):
                self.assertEqual(results(server,"demo")["indices"],[1,2])
            self.assertEqual(server.runs,[None,first,second])

    def test_workbench_prepare_binds_worker_ceiling(self):
        from unittest.mock import patch
        from junctionrl.gui import runner

        config = starter()["config"]
        config["training"]["policy_seeds"] = [11, 12]
        identity = dict(format="junctionrl.workbench.definition", version=1,
                        packageVersion=capabilities()["version"])
        digest = sha256(canonical(dict(**identity, configs=[config])).encode()).hexdigest()
        definition = dict(**identity, seedMode="explicit", execution="planning-only",
                          definitionId=digest, variants=[{"config": config}])
        with patch("os.sched_getaffinity", return_value={0, 1}, create=True), patch.object(runner, "_start",
                                                                                      side_effect=lambda _, row: row):
            prepared = json.loads(self.fetch("/prepare", dict(definition=definition, workers=2)))
            if not prepared["ready"]:
                self.skipTest(prepared["reason"])
            self.assertEqual(prepared["effectiveLearnerWorkers"], 2)
            request = dict(definition=definition, jobId=prepared["jobId"])
            with self.assertRaises(HTTPError) as exc:
                self.fetch("/submit", request)
            self.assertEqual(exc.exception.code, 400)
            self.assertFalse(Path(prepared["output"]).exists())
            submitted = json.loads(self.fetch("/submit", dict(request, workers=2)))
            self.assertEqual(submitted["workers"], 2)
