"""Tests de persistencia JSONL de sesiones, eventos y stats CAM."""

from __future__ import annotations

import json
import time

from cam_persistence import CamHistoryWriter


class TestCamHistoryWriter:
    def test_new_session_on_cam_change(self, tmp_path) -> None:
        writer = CamHistoryWriter(base_dir=tmp_path)
        writer.set_cam_file(tmp_path / "a.cam")
        first_id = writer.session_id
        writer.set_cam_file(tmp_path / "b.cam")
        second_id = writer.session_id
        assert first_id
        assert second_id
        assert first_id != second_id

        sessions = [
            json.loads(line)
            for line in (tmp_path / f"sessions-{time.strftime('%Y-%m-%d')}.jsonl").read_text().splitlines()
        ]
        assert len(sessions) == 2
        assert sessions[0]["cam_name"] == "a.cam"
        assert sessions[1]["cam_name"] == "b.cam"

    def test_same_cam_reuses_session(self, tmp_path) -> None:
        writer = CamHistoryWriter(base_dir=tmp_path)
        cam = tmp_path / "same.cam"
        writer.set_cam_file(cam)
        first = writer.session_id
        writer.set_cam_file(cam)
        assert writer.session_id == first

    def test_record_stats_deduplicates_unchanged(self, tmp_path) -> None:
        writer = CamHistoryWriter(base_dir=tmp_path, stats_keepalive_s=30.0)
        writer.set_cam_file(tmp_path / "x.cam")
        stats = {"hp": 100, "hp_max": 100, "mana": 50, "mana_max": 80}
        assert writer.record_stats(stats) is True
        assert writer.record_stats(stats) is False
        assert writer.record_stats(stats, force=True) is True

        stats_file = tmp_path / f"stats-{time.strftime('%Y-%m-%d')}.jsonl"
        rows = [json.loads(line) for line in stats_file.read_text().splitlines()]
        assert len(rows) == 2

    def test_record_stats_includes_hp_pct(self, tmp_path) -> None:
        writer = CamHistoryWriter(base_dir=tmp_path)
        writer.set_cam_file(tmp_path / "x.cam")
        writer.record_stats({"hp": 50, "hp_max": 100, "mana": 25, "mana_max": 50})
        row = json.loads(next(tmp_path.glob("stats-*.jsonl")).read_text().splitlines()[0])
        assert row["hp_pct"] == 50.0
        assert row["mana_pct"] == 50.0

    def test_record_event_writes_opcode_hex(self, tmp_path) -> None:
        writer = CamHistoryWriter(base_dir=tmp_path)
        writer.set_cam_file(tmp_path / "x.cam")
        writer.record_event(
            {"direction": "out", "kind": "use_item", "summary": "test", "opcode": 0x45, "at": 1.0}
        )
        row = json.loads(next(tmp_path.glob("events-*.jsonl")).read_text().splitlines()[0])
        assert row["opcode_hex"] == "0x45"
        assert row["session_id"] == writer.session_id

    def test_clear_source_resets_session(self, tmp_path) -> None:
        writer = CamHistoryWriter(base_dir=tmp_path)
        writer.set_cam_file(tmp_path / "x.cam")
        assert writer.session_id
        writer.clear_source()
        assert writer.session_id == ""
