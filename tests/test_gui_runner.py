"""Local job lifecycle checks. No simulation, policies or external programs."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from junctionrl.gui import runner


class TestRunner(unittest.TestCase):
    def setUp(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML required for job preparation")
        from junctionrl.experiments.config import normalize
        from junctionrl.gui.execution import starter
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "job"
        self.config = normalize(starter()["config"])
        self.text = yaml.safe_dump(self.config)
        self.popen = patch.object(runner.subprocess, "Popen").start()
        self.addCleanup(patch.stopall)

    def submit(self):
        return runner.submit(self.root, "job", [self.config], [self.text], "definition")

    def run_attempt(self, row, result):
        calls = []

        def simulate(path, current, args, stop):
            calls.append(args[0])
            if args[0] == "train":
                run = path / f"variant-{current['variant']}"
                run.mkdir()
                runner._write(run / "manifest.json", {"config": self.config})
            return result.get(args[0], 0)

        with patch.object(runner, "_execute", simulate):
            runner._worker(self.path, row["attemptId"])
        return calls

    def test_worker_accepts_an_equivalent_parent_path(self):
        first = self.submit()
        alias = self.root / "alias"
        alias.mkdir()
        self.path = alias / ".." / "job"
        self.assertEqual(self.run_attempt(first, {}), ["train", "validate-checkpoints", "evaluate", "report"])

    def test_idempotent_submission_and_reconnect(self):
        first = self.submit()
        self.assertEqual(first["attemptId"], self.submit()["attemptId"])
        self.assertEqual(runner.jobs(self.root)[0]["state"], "queued")
        self.popen.assert_called_once()
        self.assertEqual(self.run_attempt(first, {}), list(runner._STAGES))
        self.assertEqual(self.submit()["results"], ["variant-1"])
        self.popen.assert_called_once()
        with self.assertRaises(ValueError):
            runner.recover(self.root, "job", first["attemptId"])
        with self.assertRaises(ValueError):
            runner.submit(self.root, "job", [self.config], [self.text], "other")

    def test_cancel_only_terminates_owned_handle(self):
        first = self.submit()
        runner.cancel(self.root, "job", first["attemptId"])
        self.assertEqual(self.run_attempt(first, {}), [])
        self.assertEqual(runner.status(self.root, "job")["state"], "cancelled")
        stop = self.path / ("cancel-" + first["attemptId"])
        child = self.popen.return_value.__enter__.return_value
        child.poll.return_value = None
        self.assertIsNone(runner._execute(self.path, first, ["train"], stop))
        child.terminate.assert_called_once()
        child.wait.assert_called_once()
        self.assertIn("train", runner.logs(self.root, "job")["stderr"])

    def test_resume_uses_manifest_and_retains_previous_attempt(self):
        first = self.submit()
        self.assertEqual(self.run_attempt(first, {"train": None}), ["train"])
        with patch("importlib.metadata.version", return_value="other-version"):
            with self.assertRaisesRegex(ValueError, "original JunctionRL version"):
                runner.recover(self.root, "job", first["attemptId"])
        second = runner.recover(self.root, "job", first["attemptId"])
        self.assertEqual(second["attempt"], 2)
        self.assertEqual(second["previousAttemptId"], first["attemptId"])
        self.assertEqual(self.run_attempt(first, {}), [])
        self.assertEqual(self.run_attempt(second, {}), ["resume", "validate-checkpoints", "evaluate", "report"])
        receipt = runner._read(self.path / "variant-1" / "job-receipt.json")
        self.assertEqual(receipt["previousAttemptId"], first["attemptId"])
        self.assertEqual(receipt["attemptId"], second["attemptId"])
        self.assertEqual(receipt["yamlSha256"], second["yamlDigests"][0])
        self.assertEqual(receipt["definitionId"], "definition")
        self.assertEqual(runner.status(self.root, "job")["state"], "completed")

    def test_failed_stage_retries_without_retraining(self):
        first = self.submit()
        self.assertEqual(self.run_attempt(first, {"evaluate": 2}), ["train", "validate-checkpoints", "evaluate"])
        self.assertEqual(runner.status(self.root, "job")["exitCode"], 2)
        second = runner.recover(self.root, "job", first["attemptId"])
        self.assertEqual(self.run_attempt(second, {}), ["evaluate", "report"])

    def test_changed_yaml_is_rejected_before_training(self):
        row = self.submit()
        (self.path / "variant-1.yaml").write_text(self.text + "\n", encoding="utf-8")
        self.assertEqual(self.run_attempt(row, {}), [])
        self.assertIn("YAML changed", runner.status(self.root, "job")["message"])

    def test_invalid_ids_and_unexpected_worker_loss(self):
        for name in ("..", "a/b", "CON", "", "x" * 65, "path:stream"):
            with self.assertRaises(ValueError):
                runner.status(self.root, name)
        row = self.submit()
        runner._save(self.path, row, state="running")
        with runner._lease(self.path / ".worker") as locked:
            self.assertTrue(locked)
            self.assertEqual(runner.status(self.root, "job")["state"], "running")
        self.assertEqual(runner.status(self.root, "job")["state"], "interrupted")


    def test_failed_report_does_not_hide_successful_evaluation(self):
        first = self.submit()
        self.run_attempt(first, {"report": 2})
        runner._write(self.path / "variant-1" / "evaluation.json", {"phase": "evaluation"})
        self.assertEqual(runner.status(self.root, "job")["results"], ["variant-1"])
        second = runner.recover(self.root, "job", first["attemptId"])
        self.assertEqual(self.run_attempt(second, {}), ["report"])
        self.assertEqual(runner.status(self.root, "job")["results"], ["variant-1"])


    def test_preflight_failure_does_not_repeat_previous_variant(self):
        first = runner.submit(self.root, "job", [self.config]*2, [self.text]*2, "definition")
        missing = self.path / "variant-2.yaml"
        original = missing.read_bytes()
        missing.unlink()
        self.assertEqual(self.run_attempt(first, {}), list(runner._STAGES))
        failed = runner.status(self.root, "job")
        self.assertEqual((failed["state"], failed["variant"], failed["stage"]), ("failed", 2, "train"))
        self.assertEqual(failed["results"], ["variant-1"])
        missing.write_bytes(original)
        second = runner.recover(self.root, "job", first["attemptId"])
        self.assertEqual(self.run_attempt(second, {}), list(runner._STAGES))
        self.assertEqual(runner.status(self.root, "job")["results"], ["variant-1", "variant-2"])

    def test_stale_attempt_cannot_cancel_or_recover_another(self):
        first = self.submit()
        self.run_attempt(first, {"train": None})
        second = runner.recover(self.root, "job", first["attemptId"])
        with self.assertRaisesRegex(ValueError, "attempt has changed"):
            runner.cancel(self.root, "job", first["attemptId"])
        self.assertFalse((self.path / ("cancel-" + second["attemptId"])).exists())
        self.assertEqual(self.run_attempt(second, {"resume": 2}), ["resume"])
        with self.assertRaisesRegex(ValueError, "attempt has changed"):
            runner.recover(self.root, "job", first["attemptId"])
        self.assertEqual(runner.status(self.root, "job")["attempt"], 2)

    def test_malformed_neighbor_keeps_valid_job_visible(self):
        row = self.submit()
        row.update(id="damaged", state="completed")
        del row["createdAt"]
        directory = self.root / "damaged"
        directory.mkdir()
        runner._write(directory / "status.json", row)
        history = runner.jobs(self.root)
        self.assertEqual([r["id"] for r in history], ["job", "damaged"])
        self.assertEqual(history[1]["state"], "unreadable")
        self.assertIn("status.json", history[1]["message"])
        with self.assertRaisesRegex(ValueError, "incomplete"):
            runner.recover(self.root, "damaged", row["attemptId"])
