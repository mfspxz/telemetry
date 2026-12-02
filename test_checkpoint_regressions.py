#!/usr/bin/env python3
"""Lane Q verification: planted-regression tests for checkpoint.py's
compute_regressions. Pure-function tests over synthetic snapshots —
the comparator is deterministic and reads nothing from disk.
Run: python3 -m unittest test_checkpoint_regressions -v
"""
import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "checkpoint", os.path.join(HERE, "checkpoint.py"))
ckpt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ckpt)

PREV = {
    "ts": "20261201T000000Z",
    "sections": [
        {"name": "TEST SEC", "items": [
            {"label": "Alpha", "num": 10, "den": 10, "note": ""},
            {"label": "Beta", "num": 3, "den": 5, "note": ""},
            {"label": "Gamma", "num": 1, "den": 2, "note": ""},
        ]},
    ],
    "probes": {"ledger_lines": 23183, "registry_total": 295,
               "cli_build": "ok", "disk_free": 90_000_000_000},
}


def current(alpha=10, beta_num=3, beta_den=5, ledger=23183, reg=295,
            cli="ok"):
    return ({
        "sections": [
            {"name": "TEST SEC", "items": [
                {"label": "Alpha", "num": alpha, "den": 10, "note": ""},
                {"label": "Beta", "num": beta_num, "den": beta_den,
                 "note": ""},
                {"label": "Gamma", "num": 2, "den": 2, "note": ""},
            ]},
        ],
        "operator_decisions": [],
    }, {"ledger_lines": ledger, "registry_total": reg,
        "cli_build": cli, "disk_free": 80_000_000_000})


class RegressionDiffTest(unittest.TestCase):
    def test_no_previous_snapshot_not_computable(self):
        metrics, probes = current()
        self.assertIsNone(ckpt.compute_regressions(None, metrics, probes))

    def test_no_regressions_when_nothing_moved_backward(self):
        metrics, probes = current()
        regs, compared = ckpt.compute_regressions(PREV, metrics, probes)
        self.assertEqual(regs, [])
        self.assertEqual(compared, 6)  # 3 items + 3 probe metrics

    def test_planted_regressions_all_named_with_before_after(self):
        metrics, probes = current(alpha=7, beta_den=6, ledger=23180,
                                  cli="fail rc=1")
        regs, _ = ckpt.compute_regressions(PREV, metrics, probes)
        self.assertEqual(len(regs), 4)
        joined = "; ".join(regs)
        self.assertIn("TEST SEC / Alpha: 10->7 (of 10)", joined)
        self.assertIn("TEST SEC / Beta: denominator 5->6", joined)
        self.assertIn("Proof Ledger records: 23183->23180", joined)
        self.assertIn("CLI compilation (live probe): ok->fail rc=1",
                      joined)

    def test_registry_shrink_named(self):
        metrics, probes = current(reg=294)
        regs, _ = ckpt.compute_regressions(PREV, metrics, probes)
        self.assertEqual(regs, ["Estate health / Capability registry "
                                "records: 295->294"])

    def test_inverted_item_increase_is_regression_decrease_is_not(self):
        # "Requirements UNKNOWN" counts a bad thing: 193->159 is an
        # improvement (the 20261201T232135Z production false positive);
        # 159->193 is the regression.
        prev = {"ts": "t0", "probes": {},
                "sections": [{"name": "OPERATION SUN EATER", "items": [
                    {"label": "Requirements UNKNOWN", "num": 159,
                     "den": 225, "note": ""}]}]}
        metrics = {"sections": [{"name": "OPERATION SUN EATER", "items": [
            {"label": "Requirements UNKNOWN", "num": 193, "den": 225,
             "note": ""}]}], "operator_decisions": []}
        regs, _ = ckpt.compute_regressions(prev, metrics, {})
        self.assertEqual(regs, ["OPERATION SUN EATER / Requirements "
                                "UNKNOWN: 159->193 (of 225)"])
        metrics["sections"][0]["items"][0]["num"] = 120
        regs, _ = ckpt.compute_regressions(prev, metrics, {})
        self.assertEqual(regs, [])

    def test_disk_free_drop_is_not_a_regression(self):
        # Resource level, reported as Storage change — never a
        # regression entry (see the comparator's metric-list comment).
        metrics, probes = current()
        probes["disk_free"] = 1
        regs, _ = ckpt.compute_regressions(PREV, metrics, probes)
        self.assertEqual(regs, [])

    def test_forward_progress_is_not_a_regression(self):
        metrics, probes = current(alpha=10, ledger=24000, reg=300)
        regs, _ = ckpt.compute_regressions(PREV, metrics, probes)
        self.assertEqual(regs, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
