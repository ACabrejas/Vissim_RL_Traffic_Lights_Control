"""Exercise offline deployment exports without a provider, simulator or worker."""
import base64
from hashlib import sha256
import io
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

from junctionrl.gui import deploy


class DeploymentExportTests(unittest.TestCase):
    def setUp(self):
        self.configs = [dict(environment=dict(decision_s=n), training=dict(policy_seeds=[13, 11, 12]))
                        for n in (9, 6)]
        self.yaml = [json.dumps(config) + "\n" for config in self.configs]
        self.request = dict(definition={}, variant=2, target="slurm")

    def test_one_reviewed_variant_per_download(self):
        builder = Mock(return_value={"config.yaml": self.yaml[1], "run.sh": "#!/bin/sh\r\n"})
        with patch.dict(sys.modules, {"junctionrl.deployment": SimpleNamespace(build_plan=builder)}):
            for target in ("slurm", "batch"):
                result = deploy.export_plan(dict(self.request, target=target), self.configs, self.yaml)
                builder.assert_called_with(self.configs[1], target=target, workers=1)
                payload = base64.b64decode(result["archive"], validate=True)
                self.assertEqual(result["bytes"], len(payload))
                self.assertEqual(result["name"], f"junctionrl-{target}-variant-1.zip")
                with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                    self.assertEqual(archive.namelist(), ["config.yaml", "run.sh"])
                    self.assertEqual(archive.read("config.yaml").decode(), self.yaml[1])
                    self.assertEqual(archive.read("run.sh"), b"#!/bin/sh\n")
                    self.assertTrue(archive.getinfo("run.sh").external_attr >> 16 & 0o100)

    def test_explicit_seed_order_in_both_real_recipes(self):
        try:
            import yaml
            from junctionrl import deployment
        except ImportError as exc:
            self.skipTest(str(exc))
        from junctionrl.gui.execution import starter
        self.assertTrue(callable(deployment.build_plan))
        config = starter()["config"]
        config["training"]["policy_seeds"] = [12, 11, 13]
        source = yaml.safe_dump(config, sort_keys=False)
        for target, expected in (("batch", "job.json"), ("slurm", "job.sbatch")):
            request = dict(self.request, target=target, variant=1)
            result = deploy.export_plan(request, [config], [source])
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(result["archive"]))) as archive:
                self.assertIn(expected, archive.namelist())
                raw = archive.read("config.yaml")
                plan = json.loads(archive.read("plan.json"))
                self.assertEqual(yaml.safe_load(raw), config)
                self.assertEqual(plan["resolved"], config)
                self.assertEqual(plan["workers"], 1)
                self.assertEqual(plan["target"], target)
                self.assertEqual(plan["input_sha256"], sha256(raw).hexdigest())

    def test_only_target_and_variant_are_accepted(self):
        with patch.object(deploy, "_recipe") as recipe:
            for change in (dict(variant=0), dict(variant=3), dict(variant=True), dict(variant="2"),
                           dict(target="other"), dict(destination="somewhere"), dict(workers=100)):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    deploy.export_plan(dict(self.request, **change), self.configs, self.yaml)
            recipe.assert_not_called()

    def test_unavailable_builder_explains_what_is_missing(self):
        with patch.dict(sys.modules, {"junctionrl.deployment": None}):
            with self.assertRaisesRegex(ValueError, "deployment support"):
                deploy.export_plan(self.request, self.configs, self.yaml)

    def test_invalid_or_ambiguous_archive_entries(self):
        for name in ("../config", "/etc", "C:drive", "one\\two", ".", "..", "job.", "NUL.txt", "a\x00b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                deploy._bundle({name: "x"})
        for files in ({}, {"a": "a", "A": "b"}, {"run": None}, {"run": "a\x00b"}):
            with self.assertRaises(ValueError):
                deploy._bundle(files)
