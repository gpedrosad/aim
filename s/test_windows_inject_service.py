"""Tests del servicio inject Windows."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from windows_inject_service import (
    BotState,
    WindowsInjectService,
    hook_state_ready,
    resolve_records,
)


class HookStateReadyTest(unittest.TestCase):
    def test_empty_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(hook_state_ready(Path(tmp)))

    def test_with_protocol(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "inject_hook_state.json").write_text(
                json.dumps({"protocol": "0x12345678"}),
                encoding="utf-8",
            )
            self.assertTrue(hook_state_ready(path))


class ServiceIdleTest(unittest.TestCase):
    def test_starts_idle(self) -> None:
        svc = WindowsInjectService()
        self.assertEqual(svc.status.state, BotState.IDLE)
        self.assertFalse(svc.active)


class ResolveRecordsTest(unittest.TestCase):
    def test_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(resolve_records(tmp), Path(tmp).resolve())


if __name__ == "__main__":
    unittest.main()
