"""Tests para cola de inyección protocolo."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from inject_queue import (
    INJECT_PENDING_NAME,
    INJECT_QUEUE_NAME,
    InjectAttackCommand,
    enqueue_attack,
    inject_pending_path,
    inject_queue_path,
    packets_for_command,
    read_last_command,
)


class InjectQueueTests(unittest.TestCase):
    def test_paths_from_cam(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            records = Path(tmp) / "records"
            records.mkdir()
            cam = records / "test.cam"
            cam.write_text("", encoding="utf-8")
            self.assertEqual(
                inject_queue_path(str(cam)).resolve(),
                (records / INJECT_QUEUE_NAME).resolve(),
            )
            self.assertEqual(
                inject_pending_path(str(cam)).resolve(),
                (records / INJECT_PENDING_NAME).resolve(),
            )

    def test_enqueue_writes_queue_and_pending(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            records = Path(tmp) / "records"
            records.mkdir()
            cam = records / "live.cam"
            cam.touch()
            path = enqueue_attack(
                cam_path=str(cam),
                creature_id=0x4001E0B4,
                battle_id=0x1FC42225,
                name="Dwarf",
                x=1208,
                y=1284,
                z=8,
            )
            assert path is not None
            lines = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            raw = json.loads(lines[0])
            self.assertEqual(raw["creature_id"], 0x4001E0B4)
            self.assertEqual(raw["battle_id"], 0x1FC42225)
            self.assertEqual(raw["name"], "Dwarf")

            pending = inject_pending_path(str(cam))
            assert pending is not None
            hex_lines = pending.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(hex_lines), 3)
            self.assertEqual(hex_lines[-1], "a1b4e00140")

    def test_attack_without_battle_id(self) -> None:
        cmd = InjectAttackCommand(action="attack", creature_id=0x4001E0B4)
        pkts = packets_for_command(cmd)
        self.assertEqual(len(pkts), 1)
        self.assertEqual(pkts[0].hex, "a1b4e00140")

    def test_read_last_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            records = Path(tmp) / "records"
            records.mkdir()
            cam = records / "live.cam"
            cam.touch()
            enqueue_attack(cam_path=str(cam), creature_id=1, name="A")
            enqueue_attack(cam_path=str(cam), creature_id=2, name="B")
            last = read_last_command(str(cam))
            assert last is not None
            self.assertEqual(last.creature_id, 2)
            self.assertEqual(last.name, "B")


if __name__ == "__main__":
    unittest.main()
