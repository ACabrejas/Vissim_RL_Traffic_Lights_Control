"""Exact local spending controls with no provider, credentials or simulation."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from junctionrl.deployment import budget


def receipt(attempt="first", definition="study", variant=1):
    review = dict(job_id=f"job-{variant}", attempt=attempt, definition_id=definition, variant=variant)
    return review, sha256(json.dumps(review, sort_keys=True).encode()).hexdigest()


class TestCloudBudget(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.first = receipt()

    def configure(self, limit="1", enabled=True, currency="EUR", **kwargs):
        return budget.configure(self.root, currency=currency, limit=limit, enabled=enabled, **kwargs)

    def quote(self, item, amount="1", currency="EUR"):
        budget.quote(self.root, review_sha256=item[1], amount=amount, currency=currency,
                     assumptions="Gross compute, storage, networking and logging before credits.")
        return budget.view(self.root, *item)

    def test_switch_is_independent_persistent_and_revision_guarded(self):
        self.assertEqual(budget.read(self.root), dict(enabled=False, currency="EUR", limit="0", revision=0))
        saved = self.configure("3.200000", False, expected_revision=0)
        self.assertEqual(saved["limit"], "3.2")
        self.assertEqual(saved, budget.read(Path(str(self.root))))
        self.assertIsNone(self.quote(self.first)["approval"])
        with self.assertRaises(ValueError):
            self.configure(expected_revision=0)
        with self.assertRaises(ValueError):
            self.configure(expected_revision=True)
        self.configure("0")
        self.assertFalse(budget.view(self.root, *self.first)["allowed"])
        self.configure("1")
        self.assertTrue(budget.view(self.root, *self.first)["allowed"])
        self.assertFalse(budget.reserved(self.root, self.first[1]))

    def test_reject_unknown_or_invalid_costs_and_settings(self):
        self.configure()
        self.assertIsNone(budget.view(self.root, *self.first)["estimated"])
        with self.assertRaises(ValueError):
            budget.reserve(self.root, *self.first, None)
        for value in (None, False, 3, 1.0, float("nan"), "NaN", "Inf", "-0", "-1",
                      "0.0000001", "1e2", " 1", "9,99", "1.", "1" * 13):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.configure(value)
                with self.assertRaises(ValueError):
                    self.quote(self.first, value)
        for flag in (0, 1, None, "true"):
            with self.assertRaises(ValueError):
                self.configure(enabled=flag)
        with self.assertRaises(ValueError):
            self.configure(currency="ZZZ")
        with self.assertRaises(ValueError):
            self.quote(self.first, "0")
        with self.assertRaises(ValueError):
            self.quote(self.first, currency="GBP")
        with self.assertRaises(ValueError):
            budget.quote(self.root, review_sha256=self.first[1], amount="1", currency="EUR", assumptions=" ")

    def test_cap_and_quote_reversals_invalidate_approval(self):
        self.configure()
        for change in ("switch", "cap", "estimate"):
            with self.subTest(change=change):
                approval = self.quote(self.first)["approval"]
                if change == "switch":
                    self.configure(enabled=False)
                    with self.assertRaises(ValueError):
                        budget.reserve(self.root, *self.first, approval)
                    self.configure()
                elif change == "cap":
                    self.configure("0.5")
                    self.configure()
                else:
                    self.quote(self.first, "0.9")
                    self.quote(self.first)
                with self.assertRaises(ValueError):
                    budget.reserve(self.root, *self.first, approval)
        changed = dict(self.first[0], variant=3)
        with self.assertRaises(ValueError):
            budget.reserve(self.root, changed, self.first[1], budget.view(self.root, *self.first)["approval"])

    def test_retries_and_variants_share_the_same_exact_allowance(self):
        self.configure("0.300001")
        for item, cost in [(self.first, "0.1"), (receipt("retry"), "0.2"), (receipt("second", variant=2), "0.000001")]:
            view = self.quote(item, cost)
            self.assertTrue(view["allowed"])
            budget.reserve(self.root, *item, view["approval"])
            self.assertTrue(budget.reserved(self.root, item[1]))
            budget.recheck(self.root, item[1], view["approval"])
            with self.assertRaises(ValueError):
                budget.reserve(self.root, *item, view["approval"])
            with self.assertRaises(ValueError):
                self.quote(item, "0.01")
        latest = budget.view(self.root, *self.first)
        self.assertEqual((latest["estimated"], latest["committed"], latest["remaining"]), ("0.1", "0.300001", "0"))
        self.assertFalse(self.quote(receipt("over"), "0.000001")["allowed"])
        self.assertTrue(self.quote(receipt("independent", "different"), "0.300001")["allowed"])
        self.configure("0.2")
        self.assertEqual(budget.view(self.root, *self.first)["remaining"], "0")
        self.configure(currency="USD")
        unknown = self.quote(receipt("other"), currency="USD")
        self.assertIsNone(unknown["committed"])
        self.assertIsNone(unknown["remaining"])
        self.assertFalse(unknown["allowed"])

    def test_recheck_after_staging_rejects_off_even_if_reenabled(self):
        self.configure()
        approval = self.quote(self.first)["approval"]
        budget.reserve(self.root, *self.first, approval)
        for enabled in (False, True):
            self.configure(enabled=enabled)
            with self.assertRaises(ValueError):
                budget.recheck(self.root, self.first[1], approval)

    def test_concurrent_variant_reservations_cannot_exceed_limit(self):
        self.configure()
        barrier = Barrier(2)
        items = [self.first, receipt("sibling", variant=2)]
        approvals = [self.quote(item, "0.51")["approval"] for item in items]

        def reserve(index):
            barrier.wait(timeout=10)
            try:
                budget.reserve(self.root, *items[index], approvals[index])
                return True
            except ValueError:
                return False

        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertEqual(sum(workers.map(reserve, [0, 1])), 1)
        self.assertEqual(budget.view(self.root, *self.first)["remaining"], "0.49")

    def test_corrupt_or_linked_ledger_cannot_enable_or_reserve(self):
        self.configure()
        approval = self.quote(self.first)["approval"]
        file = self.root / "cloud-budget.sqlite"
        os.link(file, self.root / "linked")
        self.assertFalse(budget.read(self.root)["enabled"])
        with self.assertRaises(ValueError):
            budget.reserve(self.root, *self.first, approval)
        (self.root / "linked").unlink()
        file.write_bytes(b"corrupt")
        self.assertFalse(budget.read(self.root)["enabled"])
        self.assertFalse(budget.view(self.root, *self.first)["allowed"])
        with self.assertRaises(ValueError):
            budget.reserve(self.root, *self.first, approval)
