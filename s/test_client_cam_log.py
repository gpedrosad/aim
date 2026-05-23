"""Tests del log de eventos CAM y parseo de paquetes del protocolo."""

from __future__ import annotations

import json
import time

from cam_persistence import CamHistoryWriter
from client_cam_log import (
    CamEventLog,
    cam_line_timestamp_ms,
    events_from_cam_line,
    packet_from_cam_line,
    packets_from_cam_line,
    seen_at_from_cam_lines,
    sync_visible_players_from_cam_file,
)

from s.conftest import cam_line, make_stats_payload, use_item_payload
from client_cam_creatures import (
    OP_CREATURE_ADD,
    PLAYER_KIND_BYTE,
    VisibleCreatureTracker,
)

GENGAR_PLAYER_LONG = bytes.fromhex(
    "6ad10401050702610000000000dd3b0010060047656e6761725f0386007b8306440000000fd7df0100000500"
)


class TestPacketFromCamLine:
    def test_incoming_packet(self) -> None:
        payload = make_stats_payload()
        result = packet_from_cam_line(cam_line("in", payload))
        assert result == ("in", payload)

    def test_outgoing_packet(self) -> None:
        payload = use_item_payload()
        result = packet_from_cam_line(cam_line("out", payload))
        assert result == ("out", payload)

    def test_invalid_lines(self) -> None:
        assert packet_from_cam_line("") is None
        assert packet_from_cam_line("no arrow") is None
        assert packet_from_cam_line("< only two") is None

    def test_does_not_extract_creature_move_from_player_frame(self) -> None:
        move_a = bytes.fromhex("6dd004ff040702cf04ff0407e803")
        move_b = bytes([0x6D, 0xE2, 0x04, 0x10, 0x05, 0x07])
        packets = packets_from_cam_line(cam_line("in", move_a + move_b))
        assert packets[0] == ("in", move_a + move_b)
        assert len(packets) == 1

    def test_extracts_embedded_stats_packet_from_same_line(self) -> None:
        move = bytes.fromhex("6dd004ff040702cf04ff0407e803")
        stats = make_stats_payload(hp=111, hp_max=120, mana=44, mana_max=80)
        packets = packets_from_cam_line(cam_line("in", move + stats))
        assert ("in", stats) in packets

    def test_extracts_embedded_6b_with_creature_id(self) -> None:
        compound = bytes.fromhex(
            "6db90404050801b904030508c1026bb904030508016300a832024001"
        )
        move_id = bytes.fromhex("6bb904030508016300a832024001")
        packets = packets_from_cam_line(cam_line("in", compound))
        assert ("in", move_id) in packets


class TestEventsFromCamLine:
    def test_stats_event_on_change(self) -> None:
        line = cam_line("in", make_stats_payload(hp=150, hp_max=150, mana=50, mana_max=100, level=5))
        events, stats, key = events_from_cam_line(line)
        assert stats is not None
        assert stats.hp == 150
        assert len(events) == 1
        assert events[0].kind == "stats"
        assert "HP 150/150" in events[0].summary

    def test_embedded_stats_event_on_change(self) -> None:
        move = bytes.fromhex("6dd004ff040702cf04ff0407e803")
        line = cam_line(
            "in",
            move + make_stats_payload(hp=111, hp_max=120, mana=44, mana_max=80, level=7),
        )
        events, stats, _ = events_from_cam_line(line)
        assert stats is not None
        assert stats.hp == 111
        assert stats.mana == 44
        assert any(event.kind == "stats" for event in events)

    def test_stats_deduplicated_with_same_key(self) -> None:
        line = cam_line("in", make_stats_payload())
        first, _, key = events_from_cam_line(line)
        second, stats2, _ = events_from_cam_line(line, last_stats_key=key)
        assert stats2 is not None
        assert first
        assert second == []

    def test_use_item_event(self) -> None:
        line = cam_line("out", use_item_payload(to_x=1234, to_y=1279, to_z=7))
        events, _, _ = events_from_cam_line(line)
        assert len(events) == 1
        assert events[0].kind == "use_item"
        assert "(1234,1279,z7)" in events[0].summary
        assert "05010100" in events[0].summary

    def test_outgoing_json_blob(self) -> None:
        payload = b"\x32" + json.dumps({"action": "login", "data": []}).encode()
        events, _, _ = events_from_cam_line(cam_line("out", payload))
        assert len(events) == 1
        assert events[0].kind == "json"
        assert "action=login" in events[0].summary

    def test_incoming_blob_can_emit_multiple_json_actions(self) -> None:
        payload = (
            b"\x32"
            + json.dumps({"action": "categories", "data": {"shopType": 1}}).encode()
            + b"\x32"
            + json.dumps({"action": "login", "data": []}).encode()
        )
        events, _, _ = events_from_cam_line(cam_line("in", payload))
        summaries = [event.summary for event in events if event.kind == "json"]
        assert "action=categories keys=shopType" in summaries
        assert "action=login items=0" in summaries

    def test_ping_ignored(self) -> None:
        events, stats, _ = events_from_cam_line(cam_line("in", b"\x1e\x00"))
        assert events == []
        assert stats is None

    def test_outgoing_stats_request(self) -> None:
        events, _, _ = events_from_cam_line(cam_line("out", b"\xa0\x00"))
        assert len(events) == 1
        assert events[0].kind == "peticion"
        assert events[0].summary == "stats cliente"


class TestCamEventLog:
    def test_ingest_accumulates_stats_and_events(self, tmp_path) -> None:
        writer = CamHistoryWriter(base_dir=tmp_path)
        log = CamEventLog(persistence=writer)
        log.set_cam_source(tmp_path / "session.cam")

        stats_line = cam_line("in", make_stats_payload(hp=100, hp_max=100))
        use_line = cam_line("out", use_item_payload())

        log.ingest_line(stats_line)
        log.ingest_line(use_line)
        log.ingest_line(stats_line)

        assert log.event_count() >= 2
        kinds = {event.kind for event in log._events}
        assert "stats" in kinds
        assert "use_item" in kinds

        events_file = next(tmp_path.glob("events-*.jsonl"))
        rows = [json.loads(row) for row in events_file.read_text(encoding="utf-8").splitlines()]
        assert any(row["kind"] == "use_item" for row in rows)

    def test_bootstrap_replays_file_without_live_persistence_spam(self, tmp_path) -> None:
        writer = CamHistoryWriter(base_dir=tmp_path, stats_keepalive_s=60.0)
        log = CamEventLog(persistence=writer)
        lines = [
            cam_line("in", make_stats_payload(hp=80, hp_max=80)),
            cam_line("out", use_item_payload()),
            cam_line("in", make_stats_payload(hp=79, hp_max=80)),
        ]
        log.bootstrap_file(lines)
        assert log.event_count() >= 2
        stats_files = list(tmp_path.glob("stats-*.jsonl"))
        assert len(stats_files) == 1

    def test_stats_line_does_not_emit_embedded_move(self) -> None:
        stats = make_stats_payload(hp=120, hp_max=120)
        packets = packets_from_cam_line(cam_line("in", stats))
        move_packets = [payload for _, payload in packets if payload and payload[0] == 0x6D]
        assert move_packets == []

    def test_move_deduplication_only_exact_position(self, tmp_path) -> None:
        log = CamEventLog(persistence=CamHistoryWriter(base_dir=tmp_path))
        move1 = cam_line("in", bytes([0x6D, 0xD2, 0x04, 0xFF, 0x04, 0x07]))
        move2 = cam_line("in", bytes([0x6D, 0xD3, 0x04, 0xFF, 0x04, 0x07]))
        duplicate = cam_line("in", bytes([0x6D, 0xD3, 0x04, 0xFF, 0x04, 0x07]))
        log.ingest_line(move1)
        before = log.event_count()
        log.ingest_line(move2)
        assert log.event_count() == before + 1
        log.ingest_line(duplicate)
        assert log.event_count() == before + 1

    def test_format_tail_is_explicitly_summarized(self, tmp_path) -> None:
        log = CamEventLog(persistence=CamHistoryWriter(base_dir=tmp_path))
        log.ingest_line(cam_line("in", bytes([0x6D, 0xD2, 0x04, 0xFF, 0x04, 0x07])))
        log.ingest_line(cam_line("in", bytes([0x6D, 0xD6, 0x04, 0x00, 0x05, 0x07])))
        log.ingest_line(cam_line("out", b"\xC0\x06\x01\x00"))
        log.ingest_line(cam_line("out", b"\x14"))
        text = log.format_tail(limit=20)
        assert "Detectados:" in text
        assert "ultimos" in text
        assert "movimiento" in text.lower() or "0x6d" in text.lower()

    def test_cam_line_timestamp_ms(self) -> None:
        assert cam_line_timestamp_ms(cam_line("in", b"\x1e\x00", ts="12345")) == 12345
        assert cam_line_timestamp_ms("invalid") is None

    def test_seen_at_from_cam_lines_uses_relative_age(self) -> None:
        old = cam_line("in", b"\x1e\x00", ts="1000")
        recent = cam_line("in", b"\x1e\x00", ts="5000")
        anchor = 1_000_000.0
        assert seen_at_from_cam_lines([old, recent], line=recent, anchor_now=anchor) == anchor
        assert seen_at_from_cam_lines([old, recent], line=old, anchor_now=anchor) == anchor - 4.0

    def test_bootstrap_players_use_cam_timestamps_not_all_current(self, tmp_path) -> None:
        def player_line(name: str, ts: str) -> str:
            name_bytes = name.encode("ascii")
            payload = bytearray(60)
            payload[0] = OP_CREATURE_ADD
            payload[1:3] = (1234).to_bytes(2, "little")
            payload[3:5] = (1279).to_bytes(2, "little")
            payload[5] = 7
            payload[6] = 1
            payload[7] = PLAYER_KIND_BYTE
            payload[8:12] = b"\x00\x00\x00\x00"
            payload[12:16] = (0x003BDD00).to_bytes(4, "little")
            payload[16] = 0x10
            payload[17:19] = len(name_bytes).to_bytes(2, "little")
            payload[19 : 19 + len(name_bytes)] = name_bytes
            return cam_line("in", bytes(payload), ts=ts)

        log = CamEventLog(persistence=CamHistoryWriter(base_dir=tmp_path))
        lines = [
            player_line("OldPlayer", "1000"),
            cam_line("in", bytes([0x6D, 0xD2, 0x04, 0xFF, 0x04, 0x07]), ts="1000"),
            player_line("FreshPlayer", "200000"),
            cam_line("in", bytes([0x6D, 0xD2, 0x04, 0xFF, 0x04, 0x07]), ts="200000"),
        ]
        log.bootstrap_file(lines, tail=len(lines))
        names = {
            creature.name
            for creature in log.visible.players_on_screen_now(now=time.time(), max_age=45.0)
        }
        assert "FreshPlayer" in names
        assert "OldPlayer" not in names

    def test_sync_visible_players_from_cam_file_fills_tracker(self, tmp_path) -> None:
        cam_path = tmp_path / "test.cam"
        lines = [
            cam_line("in", make_stats_payload(hp=80, hp_max=80), ts="1000"),
            cam_line("in", bytes([0x6D, 0xD2, 0x04, 0xFF, 0x04, 0x07]), ts="1000"),
            cam_line("in", GENGAR_PLAYER_LONG, ts="50000"),
            cam_line("in", bytes([0x6D, 0xD2, 0x04, 0xFF, 0x04, 0x07]), ts="50000"),
        ]
        cam_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1234, 1279, 7)
        updated = sync_visible_players_from_cam_file(tracker, cam_path)
        assert updated >= 1
        names = {creature.name for creature in tracker.players_nearby_now(now=time.time())}
        assert "Gengar" in names

    def test_sync_visible_players_live_snapshot_freshness(self, tmp_path) -> None:
        cam_path = tmp_path / "live.cam"
        lines = [
            cam_line("in", bytes([0x6D, 0xD2, 0x04, 0xFF, 0x04, 0x07]), ts="1000"),
            cam_line("in", GENGAR_PLAYER_LONG, ts="1000"),
        ]
        cam_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1234, 1279, 7)
        before = time.time()
        sync_visible_players_from_cam_file(tracker, cam_path, live_snapshot=True)
        gengar = tracker.by_name.get("gengar")
        assert gengar is not None
        assert gengar.last_seen >= before
        assert "Gengar" in {
            c.name for c in tracker.players_on_screen_now(now=time.time(), max_age=45.0)
        }
