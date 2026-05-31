"""Tests de logout automático por jugador en .cam."""

import time

from client_cam_creatures import (
    CREATURE_KIND_BYTE,
    MapCreature,
    OP_CREATURE_ADD,
    PLAYER_KIND_BYTE,
    VisibleCreatureTracker,
)

from s.test_client_cam_creatures import _player_appear
from cam_player_guard import (
    PlayerGuardSettings,
    evaluate_cam_creature_lines,
    evaluate_guard_packet,
    evaluate_player_appearance,
    evaluate_player_guard,
    guard_players,
    guard_threats,
    players_in_viewport,
)


def _player(name: str, *, x: int = 100, y: int = 100) -> MapCreature:
    return MapCreature(
        name=name, x=x, y=y, z=7, stack=1, is_player=True, last_seen=time.time()
    )


from s.test_client_cam_creatures import _player_appear


class TestPlayerGuard:
    def test_no_trigger_without_players(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(100, 100, 7, seen_at=999.0)
        decision = evaluate_player_guard(
            tracker,
            settings=PlayerGuardSettings(enabled=True),
            cam_live=True,
            last_logout_at=0.0,
        )
        assert not decision.trigger

    def test_trigger_when_player_visible(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.by_name["alice"] = _player("Alice", x=102, y=101)
        decision = evaluate_player_guard(
            tracker,
            settings=PlayerGuardSettings(enabled=True),
            cam_live=True,
            last_logout_at=0.0,
        )
        assert decision.trigger
        assert "Alice" in decision.reason

    def test_trigger_without_self_pos(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.by_name["alice"] = _player("Alice")
        decision = evaluate_player_guard(
            tracker,
            settings=PlayerGuardSettings(enabled=True),
            cam_live=True,
            last_logout_at=0.0,
        )
        assert decision.trigger

    def test_trigger_far_entity_no_distance_filter(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.by_name["alice"] = _player("Alice", x=500, y=500)
        assert guard_players(tracker)
        decision = evaluate_player_guard(
            tracker,
            settings=PlayerGuardSettings(enabled=True),
            cam_live=True,
            last_logout_at=0.0,
        )
        assert decision.trigger

    def test_named_creature_triggers(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.by_name["dwarf"] = MapCreature(
            name="Dwarf",
            x=101,
            y=100,
            z=7,
            stack=1,
            is_player=False,
            last_seen=time.time(),
        )
        assert players_in_viewport(tracker)
        decision = evaluate_player_guard(
            tracker,
            settings=PlayerGuardSettings(enabled=True),
            cam_live=True,
            last_logout_at=0.0,
        )
        assert decision.trigger
        assert "Dwarf" in decision.reason

    def test_baseline_skips_known_entities(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.by_name["alice"] = _player("Alice")
        decision = evaluate_player_guard(
            tracker,
            settings=PlayerGuardSettings(enabled=True),
            cam_live=True,
            last_logout_at=0.0,
            baseline_keys=frozenset({"alice"}),
        )
        assert not decision.trigger

    def test_baseline_prefers_new_entities(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.by_name["alice"] = _player("Alice")
        tracker.by_name["bob"] = _player("Bob", x=101, y=100)
        decision = evaluate_player_guard(
            tracker,
            settings=PlayerGuardSettings(enabled=True),
            cam_live=True,
            last_logout_at=0.0,
            baseline_keys=frozenset({"alice"}),
        )
        assert decision.trigger
        assert "Bob" in decision.reason

    def test_standing_player_still_triggers(self) -> None:
        tracker = VisibleCreatureTracker()
        old = time.time() - 30.0
        tracker.by_name["alice"] = MapCreature(
            name="Alice", x=102, y=101, z=7, stack=1, is_player=True, last_seen=old
        )
        assert guard_threats(tracker)
        decision = evaluate_player_guard(
            tracker,
            settings=PlayerGuardSettings(enabled=True),
            cam_live=False,
            last_logout_at=0.0,
        )
        assert decision.trigger

    def test_cooldown_blocks_repeat(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.by_name["bob"] = _player("Bob")
        settings = PlayerGuardSettings(enabled=True, cooldown_s=5.0)
        mono = time.monotonic()
        decision = evaluate_player_guard(
            tracker,
            settings=settings,
            cam_live=True,
            last_logout_at=mono - 0.1,
            now=mono,
        )
        assert not decision.trigger
        assert decision.reason == "debounce"

    def test_appearance_triggers_immediately(self) -> None:
        creature = _player("Bob", x=120, y=130)
        decision = evaluate_player_appearance(
            creature,
            settings=PlayerGuardSettings(enabled=True),
            last_logout_at=0.0,
        )
        assert decision.trigger
        assert "Bob" in decision.reason

    def test_raw_player_packet_triggers(self) -> None:
        payload = _player_appear("Zorg", x=120, y=130, stack=2)
        decision = evaluate_guard_packet(
            OP_CREATURE_ADD,
            payload,
            settings=PlayerGuardSettings(enabled=True),
            last_logout_at=0.0,
        )
        assert decision.trigger
        assert "Zorg" in decision.reason or "jugador" in decision.reason

    def test_raw_creature_byte_triggers(self) -> None:
        payload = bytearray(_player_appear("Rat", x=120, y=130, stack=1))
        payload[7] = CREATURE_KIND_BYTE
        decision = evaluate_guard_packet(
            OP_CREATURE_ADD,
            bytes(payload),
            settings=PlayerGuardSettings(enabled=True),
            last_logout_at=0.0,
        )
        assert decision.trigger

    def test_raw_player_byte_without_name_triggers(self) -> None:
        payload = bytes([OP_CREATURE_ADD, 0x64, 0x00, 0xC8, 0x00, 7, 1, PLAYER_KIND_BYTE])
        decision = evaluate_guard_packet(
            OP_CREATURE_ADD,
            payload,
            settings=PlayerGuardSettings(enabled=True),
            last_logout_at=0.0,
        )
        assert decision.trigger

    def test_cam_line_creature_triggers(self) -> None:
        line = "< 1234567 6ad204ff04070361000000000a004c6173742044616e6365"
        decision = evaluate_cam_creature_lines(
            [line],
            settings=PlayerGuardSettings(enabled=True),
            last_logout_at=0.0,
        )
        assert decision.trigger
        assert "0x6A" in decision.reason or "0x6a" in decision.reason.lower()

    def test_cam_line_movement_does_not_trigger(self) -> None:
        line = "< 1234567 6dd40400050402d404ff0404e803"
        decision = evaluate_cam_creature_lines(
            [line],
            settings=PlayerGuardSettings(enabled=True),
            last_logout_at=0.0,
        )
        assert not decision.trigger
