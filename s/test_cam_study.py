"""Tests de grabaciones anotadas de tramos .cam."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cam_study import CamStudyRecorder, analyze_cam_slice, slugify


class TestCamStudyHelpers:
    def test_slugify(self) -> None:
        assert slugify("5x UHR sobre mi") == "5x-uhr-sobre-mi"
        assert slugify("   ") == "sin-descripcion"

    def test_analyze_hotkey_triplet(self) -> None:
        text = "\n".join(
            [
                "> 100 c0060f00",
                "> 120 450000000000000000d204ff040701010007",
                "> 140 c0070f00",
            ]
        )
        analysis = analyze_cam_slice(text, rich=False)
        assert analysis["line_count"] == 3
        assert analysis["hotkey_triplets"] == 1
        assert analysis["use_item_count"] == 1
        assert analysis["use_item_signatures"]["07010100"] == 1


class TestCamStudyRecorder:
    def test_start_finish_writes_files(self, tmp_path) -> None:
        cam = tmp_path / "live.cam"
        head = "> 0 a001\n"
        mid = "> 100 c0060f00\n> 120 450000000000000000d204ff040701010007\n> 140 c0070f00\n"
        tail = "< 200 6dd204ff040702\n"
        cam.write_text(head + mid + tail, encoding="utf-8")

        recorder = CamStudyRecorder(base_dir=tmp_path / "studies")
        start_offset = len(head.encode("utf-8"))
        end_offset = len((head + mid).encode("utf-8"))

        recorder.start(
            cam_path=str(cam),
            byte_offset=start_offset,
            stats={"hp": 100, "hp_max": 150, "mana": 40, "mana_max": 80},
            started_at=1000.0,
        )
        record = recorder.finish(
            "UHR en hotkey slot 15",
            cam_path=str(cam),
            byte_offset=end_offset,
            stats_end={"hp": 130, "hp_max": 150, "mana": 40, "mana_max": 80},
            stopped_at=1005.0,
        )

        assert record.description == "UHR en hotkey slot 15"
        assert record.byte_start == start_offset
        assert record.byte_end == end_offset
        assert record.analysis["use_item_count"] == 1
        assert Path(record.slice_path).is_file()
        assert Path(record.meta_path).is_file()

        meta = json.loads(Path(record.meta_path).read_text(encoding="utf-8"))
        assert meta["record_type"] == "cam_study"
        assert meta["stats_start"]["hp"] == 100
        assert meta["stats_end"]["hp"] == 130

        index_lines = (tmp_path / "studies" / "index.jsonl").read_text(encoding="utf-8").splitlines()
        assert len(index_lines) == 1
        assert json.loads(index_lines[0])["study_id"] == record.study_id

    def test_finish_requires_description(self, tmp_path) -> None:
        cam = tmp_path / "x.cam"
        cam.write_text("> 0 a001\n", encoding="utf-8")
        recorder = CamStudyRecorder(base_dir=tmp_path / "studies")
        recorder.start(cam_path=str(cam), byte_offset=0)
        with pytest.raises(ValueError, match="descripción"):
            recorder.finish("   ", cam_path=str(cam), byte_offset=10)

    def test_double_start_raises(self, tmp_path) -> None:
        cam = tmp_path / "x.cam"
        cam.write_text("> 0 a001\n", encoding="utf-8")
        recorder = CamStudyRecorder(base_dir=tmp_path / "studies")
        recorder.start(cam_path=str(cam), byte_offset=0)
        with pytest.raises(RuntimeError):
            recorder.start(cam_path=str(cam), byte_offset=0)
