"""Run the installed browser logic without a simulator, model or browser server."""
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import unittest

from junctionrl.gui import adapter


class OfflineEvidence(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js 18+ needed to exercise browser modules")
    def test_browser_modules(self):
        node = shutil.which("node")
        if int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"])) < 18:
            self.skipTest("Node.js 18+ needed to exercise browser modules")
        suite = Path(__file__).resolve().with_name("gui-evidence.cjs")
        result = subprocess.run([node, "--test", suite], cwd=Path(adapter.__file__).parent,
                                capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_held_out_evidence(self):
        run = dict(config=dict(evaluation=dict(traffic_seeds=[25, 24])),
                   learner=dict(seed=11, checkpoint="latest"))
        metrics = dict(scheduled=4, inserted=3, arrived=2, vehicle_time_loss_s=1.5,
                       mean_queue_vehicles=1, routes_sha256="a" * 64)
        pairs = [dict(traffic_seed=s, policies={"11": metrics.copy()},
                      baselines=dict(fixed=metrics.copy(), queue=metrics.copy())) for s in (25, 24)]
        data = dict(schema_version=1, phase="evaluation", checkpoints={"11": "latest"}, pairs=pairs)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            def read():
                (root / "evaluation.json").write_text(json.dumps(data))
                output = run.copy()
                adapter._scores(root, output, False)
                return output["final"]

            self.assertEqual([row["traffic_seed"] for row in read()], [25, 24])
            fixed = pairs[0]["baselines"]["fixed"]
            fixed["routes_sha256"] = "b" * 64
            with self.assertRaisesRegex(ValueError, "Scheduled routes differ"):
                read()
            del fixed["routes_sha256"]
            self.assertEqual(len(read()), 2)
            fixed["arrived"] = 4
            with self.assertRaisesRegex(ValueError, "vehicle counts"):
                read()
