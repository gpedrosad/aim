"""Tests informe debug multi-agente."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from windows_debug_agents import build_debug_report, _evaluate_a4_subagents


class DebugReportTest(unittest.TestCase):
    def test_build_report_contains_agents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report = build_debug_report(records=tmp, frida_log=[], quick_audit=True)
            self.assertIn("A0", report)
            self.assertIn("A4", report)
            self.assertIn("ESPECIFICACIÓN CALIBRACIÓN", report)
            self.assertIn("A4a", report)

    def test_a4_subagents_without_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rec = Path(tmp)
            results = _evaluate_a4_subagents(rec, None, [])
            ids = [r[0] for r in results]
            self.assertEqual(ids, ["A4a", "A4b", "A4c", "A4d"])


if __name__ == "__main__":
    unittest.main()
