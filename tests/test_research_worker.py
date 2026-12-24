"""Injected detached-worker lifecycle. No simulator, agent or subprocess is started."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

from junctionrl import gui
from junctionrl.gui import completion, runner


class TestResearchWorker(unittest.TestCase):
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
        self.path = self.root / "study"
        self.configs = []
        for seconds in (9, 6):
            config = starter()["config"]
            config["environment"]["decision_s"] = seconds
            self.configs.append(normalize(config))
        self.texts = [yaml.safe_dump(config) for config in self.configs]
        self.context = dict(id="a" * 64, noteId="b" * 32, entryId="c" * 64,
                            childId="d" * 32, question="Did time loss change?",
                            metric="timeLoss", definitionId="e" * 64)
        metrics = ModuleType("junctionrl.gui.research_metrics")
        agent = ModuleType("junctionrl.gui.research_agent")
        self.measure = metrics.measure = Mock(return_value=dict(
            metric="timeLoss", definition="Mean time loss", unit="s", phase="evaluation",
            reference="variant-1", coverage={}, findings={"description": "No change."},
            limitations=[], citations=[{"id": "sample"}]))
        self.commentary = agent.commentary = Mock(return_value=dict(
            author="Analyst", text="No change.", citationIds=["sample"]))
        self.validate = agent.validate_commentary = Mock(side_effect=lambda summary, response: response)
        self.popen = Mock()
        self.calls = []
        self.failure = None
        for stub in (patch.dict(sys.modules, {metrics.__name__: metrics, agent.__name__: agent}),
                     patch.object(gui, "research_metrics", metrics, create=True),
                     patch.object(gui, "research_agent", agent, create=True),
                     patch.object(runner.subprocess, "Popen", self.popen),
                     patch.object(runner, "_execute", self.execute)):
            stub.start()
            self.addCleanup(stub.stop)

    def execute(self, path, row, args, stop):
        variant = row["variant"]
        self.calls.append((variant, args[0]))
        if args[0] == "train":
            folder = path / f"variant-{variant}"
            folder.mkdir()
            runner._write(folder / "manifest.json", {"config": self.configs[variant - 1]})
        if self.calls[-1] == self.failure:
            return 2
        return 0

    def submit(self, **changes):
        return runner.submit(self.root, "study", self.configs, self.texts,
                             self.context["definitionId"], investigation={**self.context, **changes})

    def test_second_variant_failure_requires_explicit_recovery_and_one_report(self):
        first = self.submit()["attemptId"]
        self.failure = (2, "evaluate")
        runner._worker(self.path, first)
        partial = self.submit()
        self.assertEqual(partial["state"], "failed")
        self.assertEqual(partial["results"], ["variant-1"])
        self.assertEqual(partial["missingVariants"], [2])
        self.assertEqual((partial["variant"], partial["stage"]), (2, "evaluate"))
        self.assertIsNone(completion.read_report(self.path))
        self.measure.assert_not_called()
        self.commentary.assert_not_called()
        self.popen.assert_called_once()
        with self.assertRaises(ValueError):
            self.submit(metric="response")

        self.failure = None
        self.calls.clear()
        second = runner.recover(self.root, "study", first)["attemptId"]
        self.assertNotEqual(first, second)
        runner._worker(self.path, first)
        self.assertFalse(self.calls)
        runner._worker(self.path, second)
        runner._worker(self.path, second)
        self.assertEqual(self.calls, [(2, "evaluate"), (2, "report")])
        self.assertEqual(self.submit()["state"], "completed")
        self.assertEqual(self.popen.call_count, 2)
        self.measure.assert_called_once()
        self.commentary.assert_called_once()
        self.validate.assert_called_once()
        report = completion.read_report(self.path)
        self.assertEqual(report["context"], self.context)
        self.assertEqual(report["jobId"], "study")
        self.assertEqual(report["attemptId"], second)
        self.assertEqual(report["attempts"], [first, second])
        self.assertEqual(report["summary"]["question"], self.context["question"])
        self.assertEqual(report["commentary"], self.commentary.return_value)

    def test_cancel_between_variants_keeps_first_result_without_finalizing(self):
        first = self.submit()["attemptId"]

        def cancel_after_report(path, row, args, stop):
            code = self.execute(path, row, args, stop)
            if args[0] == "report":
                runner.cancel(self.root, "study", first)
            return code

        with patch.object(runner, "_execute", cancel_after_report):
            runner._worker(self.path, first)
        partial = self.submit()
        self.assertEqual(partial["state"], "cancelled")
        self.assertEqual(partial["results"], ["variant-1"])
        self.assertEqual(partial["missingVariants"], [2])
        self.assertEqual((partial["variant"], partial["stage"]), (2, "train"))
        self.assertEqual(self.calls, [(1, command) for command in runner._STAGES])
        self.assertIsNone(completion.read_report(self.path))
        self.measure.assert_not_called()
        self.commentary.assert_not_called()
        self.popen.assert_called_once()
