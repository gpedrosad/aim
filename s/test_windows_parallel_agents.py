"""Tests agentes paralelos y resultado calibración."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from windows_parallel_agents import (
    AgentOutcome,
    ParallelPreflightResult,
    evaluate_calibration,
    run_preflight_parallel,
)


class EvaluateCalibrationTest(unittest.TestCase):
    def test_success_with_hook_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rec = Path(tmp)
            (rec / "inject_hook_state.json").write_text(
                json.dumps({"protocol": "0xABCD", "bufferOffset": 8}),
                encoding="utf-8",
            )
            pre = ParallelPreflightResult(
                records=rec,
                outcomes={
                    "A0": AgentOutcome("A0", True, "ok"),
                    "A1": AgentOutcome("A1", True, "ok"),
                    "A3": AgentOutcome("A3", True, "ok"),
                },
                pid=1234,
            )
            out = evaluate_calibration(
                rec,
                ["[ramonia-inject] hook Protocol::send @ 0x1"],
                preflight=pre,
            )
            self.assertTrue(out.ok)
            self.assertIn("exitosa", out.title.lower())

    def test_fail_without_protocol(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rec = Path(tmp)
            out = evaluate_calibration(rec, [], preflight=None)
            self.assertFalse(out.ok)


class PreflightParallelTest(unittest.TestCase):
    @patch("windows_parallel_agents._agent_a3_frida")
    @patch("windows_parallel_agents._agent_a2_cam")
    @patch("windows_parallel_agents._agent_a1_records")
    @patch("windows_parallel_agents._agent_a0_tools")
    def test_runs_both_phases(
        self,
        mock_a0,
        mock_a1,
        mock_a2,
        mock_a3,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rec = Path(tmp)
            mock_a0.return_value = AgentOutcome("A0", True, "tools")
            mock_a1.return_value = (rec, AgentOutcome("A1", True, "records"))
            mock_a2.return_value = AgentOutcome("A2", True, "cam", critical=False)
            mock_a3.return_value = (999, AgentOutcome("A3", True, "frida"))

            result = run_preflight_parallel(records=rec)
            self.assertTrue(result.passed)
            self.assertEqual(result.pid, 999)
            self.assertEqual(len(result.outcomes), 4)


if __name__ == "__main__":
    unittest.main()
