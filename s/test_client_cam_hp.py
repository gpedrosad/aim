"""Tests de parseo de stats HP/mana desde paquetes .cam (0xA0)."""

from __future__ import annotations

import macro_config  # noqa: F401

from client_cam_hp import (
    OPCODE_PLAYER_STATS,
    CamStatsWatcher,
    PlayerStatsReading,
    ingest_cam_line,
    iter_cam_lines_from_bytes,
    last_stats_from_cam_file,
    parse_cam_payload,
    stats_from_cam_line,
    stats_from_player_stats_packet,
)

from s.conftest import cam_line, make_stats_payload


class TestParseCamPayload:
    def test_valid_hex(self) -> None:
        assert parse_cam_payload("a0 0102") == bytes.fromhex("a00102")

    def test_strips_whitespace(self) -> None:
        assert parse_cam_payload("  a001  ") == bytes.fromhex("a001")

    def test_invalid_hex_returns_none(self) -> None:
        assert parse_cam_payload("not-hex") is None
        assert parse_cam_payload("") is None


class TestStatsFromPlayerStatsPacket:
    def test_full_packet(self) -> None:
        payload = make_stats_payload(
            hp=150,
            hp_max=150,
            capacity=400,
            experience=99_999,
            level=42,
            level_percent=75,
            mana=80,
            mana_max=100,
            magic_level=100,
        )
        stats = stats_from_player_stats_packet(payload)
        assert stats is not None
        assert stats.hp == 150
        assert stats.hp_max == 150
        assert stats.capacity == 400
        assert stats.experience == 99_999
        assert stats.level == 42
        assert stats.level_percent == 75
        assert stats.mana == 80
        assert stats.mana_max == 100
        assert stats.magic_level == 100

    def test_rejects_wrong_opcode(self) -> None:
        payload = make_stats_payload()
        assert stats_from_player_stats_packet(b"\x00" + payload[1:]) is None

    def test_rejects_zero_hp(self) -> None:
        payload = make_stats_payload(hp=0, hp_max=150)
        assert stats_from_player_stats_packet(payload) is None

    def test_rejects_zero_hp_max(self) -> None:
        payload = make_stats_payload(hp=150, hp_max=0)
        assert stats_from_player_stats_packet(payload) is None

    def test_rejects_hp_above_hp_max(self) -> None:
        payload = make_stats_payload(hp=200, hp_max=150)
        assert stats_from_player_stats_packet(payload) is None

    def test_rejects_mana_above_mana_max(self) -> None:
        payload = make_stats_payload(mana=200, mana_max=100)
        assert stats_from_player_stats_packet(payload) is None

    def test_short_packet_still_parses_hp(self) -> None:
        payload = bytes([OPCODE_PLAYER_STATS, 0x96, 0x00, 0x96, 0x00])
        stats = stats_from_player_stats_packet(payload)
        assert stats is not None
        assert stats.hp == 150
        assert stats.mana is None


class TestPlayerStatsReading:
    def test_labels_and_hp_reading(self) -> None:
        stats = PlayerStatsReading(hp=75, hp_max=150, mana=40, mana_max=80, level=10, level_percent=50)
        assert stats.has_hp()
        assert stats.has_mana()
        assert stats.hp_label() == "75/150 (50%)"
        assert stats.mana_label() == "40/80 (50%)"
        assert stats.level_label() == "10 (50%)"
        reading = stats.to_hp_reading()
        assert reading.current == 75
        assert reading.maximum == 150

    def test_empty_labels(self) -> None:
        stats = PlayerStatsReading()
        assert not stats.has_hp()
        assert stats.hp_label() == "—"
        assert stats.to_hp_reading().current is None


class TestIngestCamLine:
    def test_parses_incoming_stats_line(self) -> None:
        line = cam_line("in", make_stats_payload(hp=120, hp_max=120))
        stats = ingest_cam_line(line)
        assert stats is not None
        assert stats.hp == 120

    def test_parses_embedded_stats_on_same_line(self) -> None:
        move = bytes.fromhex("6dd004ff040702cf04ff0407e803")
        line = cam_line("in", move + make_stats_payload(hp=110, hp_max=120, mana=45, mana_max=80))
        stats = stats_from_cam_line(line)
        assert stats is not None
        assert stats.hp == 110
        assert stats.hp_max == 120
        assert stats.mana == 45
        assert stats.mana_max == 80

    def test_parses_concatenated_stats_on_one_line(self) -> None:
        first = make_stats_payload(hp=120, hp_max=120, mana=50, mana_max=100)
        second = make_stats_payload(hp=120, hp_max=120, mana=60, mana_max=100)
        line = cam_line("in", first + second)
        stats = stats_from_cam_line(line)
        assert stats is not None
        assert stats.mana == 60

    def test_stats_from_cam_line_ignores_short_packets_by_default(self) -> None:
        short = bytes([OPCODE_PLAYER_STATS, 0x96, 0x00, 0x96, 0x00])
        line = cam_line("in", short)
        assert stats_from_cam_line(line) is None
        relaxed = stats_from_cam_line(line, require_full_packet=False)
        assert relaxed is not None
        assert relaxed.hp == 150

    def test_ignores_outgoing_and_garbage(self) -> None:
        assert ingest_cam_line(cam_line("out", make_stats_payload())) is None
        assert ingest_cam_line("garbage line") is None


class TestIterCamLinesFromBytes:
    def test_splits_complete_lines(self) -> None:
        data = b"< 0 a001\n> 1 ff\n"
        lines, pending = iter_cam_lines_from_bytes(data, "")
        assert lines == ["< 0 a001", "> 1 ff"]
        assert pending == ""

    def test_keeps_incomplete_tail(self) -> None:
        data = b"< 0 a001\n> 1 ff"
        lines, pending = iter_cam_lines_from_bytes(data, "")
        assert lines == ["< 0 a001"]
        assert pending == "> 1 ff"

    def test_appends_to_pending(self) -> None:
        lines, pending = iter_cam_lines_from_bytes(b" rest\n", "partial")
        assert lines == ["partial rest"]
        assert pending == ""


class TestCamStatsWatcherPoll:
    def test_open_existing_file_seeks_to_eof_without_live_replay(self, tmp_path, monkeypatch) -> None:
        cam = tmp_path / "live.cam"
        stats = cam_line("in", make_stats_payload(hp=100, hp_max=100, mana=40, mana_max=80))
        tail = cam_line("out", b"\x14")
        cam.write_text(
            "\n".join(["> 0 a001", stats, tail]) + "\n",
            encoding="utf-8",
        )
        end_offset = cam.stat().st_size
        monkeypatch.setattr("client_cam_hp.find_latest_cam_file", lambda: cam)

        watcher = CamStatsWatcher()
        status = watcher.poll()
        assert status.stats.hp == 100
        assert status.stats.mana == 40
        assert watcher.current_byte_offset() == end_offset

        cam.write_text(
            cam.read_text(encoding="utf-8")
            + cam_line("in", make_stats_payload(hp=95, hp_max=100, mana=50, mana_max=80))
            + "\n",
            encoding="utf-8",
        )
        status2 = watcher.poll()
        assert status2.stats.hp == 95
        assert status2.stats.mana == 50
        assert status2.is_live is True

    def test_reads_embedded_stats_from_live_growth(self, tmp_path, monkeypatch) -> None:
        cam = tmp_path / "live.cam"
        move = bytes.fromhex("6dd004ff040702cf04ff0407e803")
        cam.write_text(
            cam_line("in", move + make_stats_payload(hp=100, hp_max=100, mana=40, mana_max=80)) + "\n",
            encoding="utf-8",
        )
        monkeypatch.setattr("client_cam_hp.find_latest_cam_file", lambda: cam)

        watcher = CamStatsWatcher()
        status = watcher.poll()
        assert status.stats.hp == 100
        assert status.stats.mana == 40

        cam.write_text(
            cam.read_text(encoding="utf-8")
            + cam_line("in", move + make_stats_payload(hp=92, hp_max=100, mana=55, mana_max=80))
            + "\n",
            encoding="utf-8",
        )
        status2 = watcher.poll()
        assert status2.stats.hp == 92
        assert status2.stats.mana == 55

    def test_bootstrap_finds_stats_outside_tail_window(self, tmp_path, monkeypatch) -> None:
        cam = tmp_path / "big.cam"
        stats = cam_line("in", make_stats_payload(hp=100, hp_max=100, mana=40, mana_max=80))
        filler = (cam_line("out", b"\x14") + "\n") * 80_000
        cam.write_text(stats + "\n" + filler, encoding="utf-8")
        assert cam.stat().st_size > 512 * 1024
        assert last_stats_from_cam_file(cam) is not None
        assert last_stats_from_cam_file(cam).hp == 100

        monkeypatch.setattr("client_cam_hp.find_latest_cam_file", lambda: cam)
        watcher = CamStatsWatcher()
        status = watcher.poll()
        assert status.stats.hp == 100
        assert status.stats.mana == 40
        assert watcher.current_byte_offset() == cam.stat().st_size

    def test_last_stats_from_cam_file_ignores_late_short_false_positive(self, tmp_path) -> None:
        cam = tmp_path / "mixed.cam"
        valid = cam_line("in", make_stats_payload(hp=100, hp_max=100, mana=40, mana_max=80))
        bogus_tail = cam_line("in", bytes.fromhex("6dd004ff040702a001001000"))
        cam.write_text(valid + "\n" + bogus_tail + "\n", encoding="utf-8")

        latest = last_stats_from_cam_file(cam)
        assert latest is not None
        assert latest.hp == 100
        assert latest.mana == 40
