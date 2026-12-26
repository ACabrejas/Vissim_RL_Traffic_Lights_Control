"""HTTP smoke checks using only the installed public package and temp state."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
import unittest
from unittest.mock import patch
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

    def test_abandoned_preview_closes_connection_without_masking_io_errors(self):
        from unittest.mock import Mock
        handler = Mock()
        for error in (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            handler.close_connection = False
            handler.wfile.write.side_effect = error()
            Handler.reply(handler, {})
            self.assertTrue(handler.close_connection)
        handler.wfile.write.side_effect = OSError("unrelated")
        with self.assertRaises(OSError):
            Handler.reply(handler, {})

    def test_detector_window_is_specific_to_each_draw_and_outside_config(self):
        from junctionrl.detector_fault import dropout_interval
        from junctionrl.experiments.presets import get_preset

        config = get_preset("tempe_i744")
        row, = json.loads(self.fetch("/validate", {"configs": [config]}))
        self.assertEqual(row["errors"], [])
        self.assertNotIn("detectorIntervals", row["config"])
        evaluation = config["evaluation"]
        fault = evaluation["detector_dropout"]
        actual = row["detectorIntervals"]
        self.assertEqual([x["traffic_seed"] for x in actual], evaluation["traffic_seeds"])
        for x in actual:
            self.assertEqual((x["start_s"], x["end_s"]), dropout_interval(fault, x["traffic_seed"]))
            self.assertEqual(x["end_s"] - x["start_s"], 60)
        self.assertNotIn("detectorIntervals", validate_config(starter()["config"]))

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

    def _post(self, path, payload):
        try:
            return 200, json.loads(self.fetch(path, payload))
        except HTTPError as error:
            with error:
                return error.code, json.load(error)

    def test_external_question_and_order_are_approval_bound(self):
        from junctionrl import study

        config = starter()["config"]
        config["training"].update(policy_seeds=[33, 9], traffic_seeds=[106, 101, 104])
        config["validation"]["traffic_seeds"] = [23, 19]
        config["evaluation"]["traffic_seeds"] = [25, 24]
        other = deepcopy(config)
        other["environment"]["decision_s"] = 6
        request = dict(schemaVersion=1, target="local", configs=[config, other],
                       metrics=["mean_queue_vehicles"], question="First question")
        original = json.loads(self.fetch("/study/preview", request))
        self.assertEqual(original, study.preview(self.root, request))
        self.assertEqual([v["config"] for v in original["definition"]["variants"]], request["configs"])
        self.assertEqual([e["episode"]["decisions"] for e in original["exposure"]], [12, 18])
        changed = dict(request, question="Second question")
        revised = json.loads(self.fetch("/study/preview", changed))
        self.assertEqual(revised["definition"], original["definition"])
        self.assertNotEqual(revised["studyId"], original["studyId"])
        with patch("junctionrl.gui.runner.submit") as dispatch:
            with self.assertRaisesRegex(ValueError, "Approval differs"):
                study.run(self.root, changed, original["studyId"])
            dispatch.assert_not_called()
        for group, field in (("training", "policy_seeds"), ("training", "traffic_seeds"),
                             ("validation", "traffic_seeds"), ("evaluation", "traffic_seeds")):
            with self.subTest(group=group, field=field):
                reordered = deepcopy(request)
                reordered["configs"][1][group][field].reverse()
                status, result = self._post("/study/preview", reordered)
                self.assertEqual(status, 400)
                self.assertIn("ordered", result["error"])
        self.assertFalse((self.root / "jobs").exists())

    def _saved_review(self):
        from junctionrl import study

        config = starter()["config"]
        draft = dict(schema=1, id="11111111-1111-4111-8111-111111111111", source="a" * 64,
                     revision=1, name="Shared study", config=config)
        saved = json.loads(self.fetch("/drafts", dict(draft=draft)))
        definition = study.preview(self.root, dict(schemaVersion=1, target="local", configs=[config],
                                                   metrics=["arrived"]))["definition"]
        return draft, dict(definition=definition, draft=dict(id=draft["id"], token=saved["token"]))

    def _prepare(self, review):
        with patch("junctionrl.gui.execution.find_spec", return_value=object()), \
             patch("junctionrl.experiments.local_storage.check_run_headroom"):
            plan = json.loads(self.fetch("/prepare", review))
        self.assertTrue(plan["ready"], plan["reason"])
        self.assertNotIn(review["draft"]["token"], plan["yaml"][0])
        return dict(jobId=plan["jobId"], definition=review["definition"])

    def test_simultaneous_reviews_share_one_receipt_until_fresh_prepare(self):
        _, review = self._saved_review()
        first, second = self._prepare(review), self._prepare(review)
        self.assertNotEqual(first["jobId"], second["jobId"])
        barrier = Barrier(2, timeout=5)

        def confirm(request):
            barrier.wait()
            return self._post("/submit", request)

        def receipt(root, key, *args, **kwargs):
            return {"id": key}

        with patch("junctionrl.gui.runner.submit", side_effect=receipt) as dispatch:
            with ThreadPoolExecutor(max_workers=2) as pool:
                accepted, rejected = sorted(pool.map(confirm, [first, second]), key=lambda r: r[0])
            self.assertEqual(accepted[0], 200)
            winner = accepted[1]["id"]
            self.assertIn(winner, [first["jobId"], second["jobId"]])
            self.assertEqual(rejected[0], 409)
            self.assertEqual(rejected[1]["jobId"], winner)
            self.assertIn("already confirmed", rejected[1]["error"])
            for request in (first, second):
                self.assertEqual(self._post("/submit", request), rejected)
            dispatch.assert_called_once()
            repeat = self._prepare(review)
            self.assertNotIn(repeat["jobId"], [first["jobId"], second["jobId"]])
            self.assertEqual(self._post("/submit", repeat), (200, {"id": repeat["jobId"]}))
            self.assertEqual(self._post("/submit", first), rejected)
            self.assertEqual(dispatch.call_count, 2)

    def test_submission_pins_saved_revision_until_dispatch_returns(self):
        draft, review = self._saved_review()
        old = self._prepare(review)
        update = dict(draft=dict(draft, revision=2, name="New name"), token=review["draft"]["token"])
        current = json.loads(self.fetch("/drafts", update))
        with patch("junctionrl.gui.runner.submit") as dispatch:
            self.assertEqual(self._post("/prepare", review)[0], 409)
            status, error = self._post("/submit", old)
            self.assertEqual(status, 409)
            self.assertNotIn("jobId", error)
            dispatch.assert_not_called()
            review["draft"]["token"] = current["token"]
            valid = self._prepare(review)
            update.update(token=current["token"], draft=dict(draft, revision=3))
            during = []

            def save_during_dispatch(root, key, *args, **kwargs):
                during.append(self._post("/drafts", update))
                return {"id": key}

            dispatch.side_effect = save_during_dispatch
            self.assertEqual(self._post("/submit", valid), (200, {"id": valid["jobId"]}))
            self.assertEqual(during[0][0], 409)
            self.assertIn("busy", during[0][1]["error"])
            dispatch.assert_called_once()
        self.assertEqual(self._post("/drafts", update)[0], 200)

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
