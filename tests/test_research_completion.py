"""Report recovery using injected measurements and no worker subprocesses."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

from junctionrl.gui import completion, research_agent, runner


class TestCompletion(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve() / "job"
        self.path.mkdir()
        self.first = "a" * 32
        self.context = dict(id="plan", noteId="note", entryId="entry", childId=None,
                            question="How long?", metric="response", definitionId="definition")
        runner._save(self.path, dict(id="job", createdAt=runner._now(), state="queued",
                     stage="analysis", variant=1, total=1, results=["variant-1"],
                     definitionId="definition", investigation=self.context, yamlDigests=["digest"],
                     attempt=1, attemptId=self.first, attempts=[self.first]))
        metrics = ModuleType("junctionrl.gui.research_metrics")
        self.measure = metrics.measure = Mock(return_value=dict(
            metric="response", definition="Delay", unit="seconds", phase="training",
            reference="variant-1", coverage={"complete": False}, findings={"description": "Partial"},
            limitations=["Missing evidence"], citations=[{"id": "ref", "artifact": "evidence.json"}]))
        self.execute = Mock(side_effect=AssertionError("Unexpected command"))
        self.launch = Mock()
        for stub in (patch.dict(sys.modules, {metrics.__name__: metrics}),
                     patch.object(runner, "_execute", self.execute),
                     patch.object(runner.subprocess, "Popen", self.launch)):
            stub.start()
            self.addCleanup(stub.stop)

    def recover(self):
        row = runner.recover(self.path.parent, "job", self.first)
        runner._worker(self.path, row["attemptId"])
        self.execute.assert_not_called()
        self.launch.assert_called_once()
        return completion.read_report(self.path)

    def test_validation_failure_retries_only_saved_aggregates(self):
        invalid = dict(author="JunctionRL comparison agent", text="Claim", citationIds=["wrong"])
        with patch.object(research_agent, "commentary", return_value=invalid) as analyst:
            runner._worker(self.path, self.first)
            report = completion.read_report(self.path)
            self.assertTrue(report["commentaryError"])
            self.assertIsNone(report["commentary"])
            self.assertEqual(report["summary"]["citations"][0]["artifact"], "evidence.json")
            analyst.assert_called_once_with(dict(report["summary"], citations=[{"id": "ref"}]))
        with patch.object(research_agent, "commentary", wraps=research_agent.commentary) as retry:
            saved = completion.retry_commentary(self.path)
            self.assertIsNone(saved["commentaryError"])
            self.assertEqual(saved["summary"], report["summary"])
            self.assertEqual(saved["commentary"]["citationIds"], ["ref"])
            self.assertEqual(completion.retry_commentary(self.path), saved)
            retry.assert_called_once()
        self.measure.assert_called_once()
        self.launch.assert_not_called()
        self.execute.assert_not_called()

    def test_modified_checkpoint_cannot_reach_analyst(self):
        with patch.object(research_agent, "commentary", side_effect=RuntimeError()) as analyst:
            runner._worker(self.path, self.first)
            row = runner._record(self.path)
            row["measurement"]["question"] = "changed"
            runner._save(self.path, row)
            with self.assertRaisesRegex(ValueError, "verified"):
                completion.retry_commentary(self.path)
            analyst.assert_called_once()

    def test_interruption_inside_commentary_requires_explicit_retry(self):
        with patch.object(research_agent, "commentary", side_effect=KeyboardInterrupt) as analyst:
            with self.assertRaises(KeyboardInterrupt):
                runner._worker(self.path, self.first)
            self.assertIsNone(completion.read_report(self.path))
            report = self.recover()
            analyst.assert_called_once()
            self.assertTrue(report["commentaryError"])
            self.assertEqual(report["attempts"], [self.first, report["attemptId"]])
        self.assertTrue(completion.retry_commentary(self.path)["commentary"])
        self.measure.assert_called_once()

    def test_measurement_failure_resumes_only_analysis(self):
        self.measure.side_effect = [dict(self.measure.return_value, coverage={"bad": float("nan")})]
        runner._worker(self.path, self.first)
        self.assertIsNone(completion.read_report(self.path))
        self.assertEqual(runner.status(self.path.parent, "job")["state"], "failed")
        self.assertEqual(runner.status(self.path.parent, "job")["missingVariants"], [])
        with self.assertRaises(ValueError):
            completion.retry_commentary(self.path)
        self.measure.side_effect = None
        self.assertTrue(self.recover()["commentary"])
        self.assertEqual(self.measure.call_count, 2)

    def test_cancel_during_measurement_retains_checkpoint_for_explicit_recovery(self):
        def stop(*args):
            runner.cancel(self.path.parent, "job", self.first)
            return self.measure.return_value

        self.measure.side_effect = stop
        with patch.object(research_agent, "commentary", wraps=research_agent.commentary) as analyst:
            runner._worker(self.path, self.first)
            status = runner.status(self.path.parent, "job")
            self.assertEqual(status["state"], "cancelled")
            self.assertNotIn("measurement", status)
            self.assertIsNone(completion.read_report(self.path))
            analyst.assert_not_called()
            self.assertTrue(self.recover()["commentary"])
            analyst.assert_called_once()
        self.measure.assert_called_once()
