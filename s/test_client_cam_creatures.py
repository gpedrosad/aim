"""Tests de seguimiento de criaturas/jugadores en paquetes CAM."""

from __future__ import annotations

from client_cam_creatures import (
    C0_SUB_BATTLE_ADD,
    C0_SUB_HOTKEY_PRE,
    C0_SUB_HOTKEY_POST,
    MapCreature,
    OP_CREATURE_ADD,
    OP_EXTENDED_CLIENT,
    PLAYER_KIND_BYTE,
    VisibleCreatureTracker,
    parse_c0_extended,
    parse_creature_appear,
)


def _player_appear(name: str, x: int = 1234, y: int = 1279, z: int = 7, stack: int = 1) -> bytes:
    name_bytes = name.encode("ascii")
    payload = bytearray(60)
    payload[0] = OP_CREATURE_ADD
    payload[1:3] = x.to_bytes(2, "little")
    payload[3:5] = y.to_bytes(2, "little")
    payload[5] = z
    payload[6] = stack
    payload[7] = PLAYER_KIND_BYTE
    payload[8:12] = b"\x00\x00\x00\x00"
    payload[12:16] = (0x003BDD00).to_bytes(4, "little")
    payload[16] = 0x10
    payload[17:19] = len(name_bytes).to_bytes(2, "little")
    payload[19 : 19 + len(name_bytes)] = name_bytes
    return bytes(payload)


TARANTULA_MOB_LONG = bytes.fromhex(
    "6abf0408050702610000000000bad801400900546172616e74756c616400db00000000000000000000d60000000001"
)
GENGAR_PLAYER_LONG = bytes.fromhex(
    "6ad10401050702610000000000dd3b0010060047656e6761725f0386007b8306440000000fd7df0100000500"
)


class TestParseCreatureAppear:
    def test_player_with_name(self) -> None:
        creature = parse_creature_appear(_player_appear("TestKnight"))
        assert creature is not None
        assert creature.is_player
        assert creature.name == "TestKnight"
        assert creature.x == 1234
        assert creature.y == 1279
        assert creature.summary() == "TestKnight @ (1234,1279,z7)"

    def test_non_player_without_name_returns_none(self) -> None:
        payload = bytes([OP_CREATURE_ADD, 0, 0, 0, 0, 7, 3, 0x62])
        assert parse_creature_appear(payload) is None

    def test_named_mob_long_form_is_not_player(self) -> None:
        creature = parse_creature_appear(TARANTULA_MOB_LONG)
        assert creature is not None
        assert creature.name == "Tarantula"
        assert not creature.is_player

    def test_real_player_long_form(self) -> None:
        creature = parse_creature_appear(GENGAR_PLAYER_LONG)
        assert creature is not None
        assert creature.name == "Gengar"
        assert creature.is_player

    def test_named_mob_stored_in_tracker(self) -> None:
        tracker = VisibleCreatureTracker()
        changed = tracker.ingest_packet("in", TARANTULA_MOB_LONG, now=1.0)
        assert len(changed) == 1
        assert "tarantula" in tracker.by_name
        assert tracker.by_name["tarantula"].name == "Tarantula"

    def test_truncated_named_mob_not_player(self) -> None:
        for size in (25, 30, 35, 39):
            truncated = TARANTULA_MOB_LONG[:size]
            creature = parse_creature_appear(truncated)
            if creature is None:
                continue
            assert not creature.is_player, f"truncated {size} bytes must not be player"

    def test_spell_name_not_player(self) -> None:
        payload = bytearray(48)
        payload[0] = OP_CREATURE_ADD
        payload[1:3] = (1516).to_bytes(2, "little")
        payload[3:5] = (2048).to_bytes(2, "little")
        payload[5] = 0
        payload[6] = 1
        payload[7] = PLAYER_KIND_BYTE
        spell = b"adori gran flam"
        payload[11:13] = len(spell).to_bytes(2, "little")
        payload[13 : 13 + len(spell)] = spell
        creature = parse_creature_appear(bytes(payload))
        assert creature is not None
        assert not creature.is_player


class TestParseC0Extended:
    def test_hotkey_pre_with_slot(self) -> None:
        payload = bytes([OP_EXTENDED_CLIENT, C0_SUB_HOTKEY_PRE, 0, 0x0F])
        label, detail = parse_c0_extended(payload)
        assert label == "hotkey_pre"
        assert detail == "slot 15"

    def test_hotkey_post(self) -> None:
        payload = bytes([OP_EXTENDED_CLIENT, C0_SUB_HOTKEY_POST, 0, 0x0F])
        label, detail = parse_c0_extended(payload)
        assert label == "hotkey_post"
        assert detail == "slot 15"

    def test_battle_add_includes_entity_id(self) -> None:
        entity_id = 0x12345678
        payload = bytes([OP_EXTENDED_CLIENT, C0_SUB_BATTLE_ADD]) + entity_id.to_bytes(4, "little")
        label, detail = parse_c0_extended(payload)
        assert label == "battle_add"
        assert "0x12345678" in detail


class TestVisibleCreatureTracker:
    def test_tracks_player_and_lists_them(self) -> None:
        tracker = VisibleCreatureTracker()
        payload = _player_appear("Alice")
        changed = tracker.ingest_packet("in", payload, now=1000.0)
        assert len(changed) == 1
        players = tracker.players()
        assert len(players) == 1
        assert players[0].name == "Alice"

    def test_position_update_on_move(self) -> None:
        tracker = VisibleCreatureTracker()
        appear = _player_appear("Bob", x=100, y=200, stack=1)
        tracker.ingest_packet("in", appear, now=1.0)
        move = bytes([0x6C, 0x65, 0x00, 0xC9, 0x00, 7, 1])
        changed = tracker.ingest_packet("in", move, now=2.0)
        assert changed
        bob = tracker.by_name["bob"]
        assert bob.x == 101
        assert bob.y == 201

    def test_prunes_far_players_from_viewport(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1000, 1000, 7)
        tracker.ingest_packet("in", _player_appear("Near", x=1005, y=1005), now=1.0)
        tracker.ingest_packet("in", _player_appear("Far", x=2000, y=2000), now=2.0)
        tracker.set_self_pos(1000, 1000, 7)
        names = {creature.name for creature in tracker.players()}
        assert "Near" in names
        assert "Far" not in names

    def test_prunes_stale_players_by_age(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1000, 1000, 7)
        tracker.ingest_packet("in", _player_appear("Old", x=1005, y=1005), now=100.0)
        tracker.ingest_packet("in", _player_appear("Fresh", x=1006, y=1006), now=160.0)
        names = {creature.name for creature in tracker.players_on_screen_now(now=165.0, max_age=45.0)}
        assert "Fresh" in names
        assert "Old" not in names

    def test_c0_battle_add_tracks_ids(self) -> None:
        tracker = VisibleCreatureTracker()
        payload = bytes([OP_EXTENDED_CLIENT, C0_SUB_BATTLE_ADD, 0x01, 0x02, 0x03, 0x04])
        tracker.ingest_packet("out", payload, now=1.0)
        assert tracker.c0_battle_add_seen == 1
        assert 0x04030201 in tracker.battle_ids

    def test_dwarf_appear_has_creature_id_from_6a(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1223, 1280, 8)
        appear = bytes.fromhex(
            "6ab80404050801610000000000a83202400500447761726664014500000000000000000000aa0000000001"
        )
        tracker.ingest_packet("in", appear, now=1.0)
        dwarf = tracker.by_name.get("dwarf")
        assert dwarf is not None
        assert dwarf.creature_id == 0x400232A8
        assert dwarf.x == 1208 and dwarf.y == 1284 and dwarf.z == 8

    def test_move_binds_creature_id_from_6b(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        tracker.by_name["dwarf"] = MapCreature(
            name="Dwarf",
            x=1212,
            y=1280,
            z=8,
            stack=1,
            is_player=False,
            last_seen=1.0,
        )
        move = bytes.fromhex("6bbd04010508016300b4e0014001")
        tracker.ingest_packet("in", move, now=2.0)
        dwarf = tracker.by_name.get("dwarf")
        assert dwarf is not None
        assert dwarf.creature_id == 0x4001E0B4
        assert tracker.by_id[0x4001E0B4] is dwarf

    def test_move_matches_nearest_player_not_global_stack(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1234, 1279, 7)
        tracker.ingest_packet("in", _player_appear("Alice", x=500, y=600, stack=1), now=1.0)
        tracker.ingest_packet("in", _player_appear("Bob", x=100, y=200, stack=1), now=2.0)
        move = bytes([0x6C, 0x65, 0x00, 0xC9, 0x00, 7, 1])
        tracker.ingest_packet("in", move, now=3.0)
        assert tracker.by_name["alice"].x == 500
        assert tracker.by_name["alice"].y == 600
        assert tracker.by_name["bob"].x == 101
        assert tracker.by_name["bob"].y == 201

    def test_creature_appear_does_not_change_self_pos(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1223, 1279, 7)
        tracker.ingest_packet("in", _player_appear("Alice", x=1233, y=1279, z=5), now=1.0)
        assert tracker.self_pos == (1223, 1279, 7)

    def test_accepts_adjacent_tile_move(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1234, 1279, 7, seen_at=1.0)
        tracker.apply_self_moves_from_payload(
            bytes([0x6D, 0xD3, 0x04, 0xFF, 0x04, 0x07]),
            seen_at=2.0,
        )
        assert tracker.self_pos == (1235, 1279, 7)

    def test_rejects_implausible_floor_jump(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1223, 1279, 7, seen_at=1.0)
        tracker.apply_self_moves_from_payload(
            bytes([0x6D, 0xC7, 0x04, 0xFF, 0x04, 0x04]),
            seen_at=2.0,
        )
        assert tracker.self_pos == (1223, 1279, 7)

    def test_resolve_self_pos_skips_implausible_tail(self) -> None:
        from client_cam_creatures import resolve_self_pos_from_moves

        moves = [(1229, 1284, 7), (1223, 1279, 4)]
        assert resolve_self_pos_from_moves(moves) == (1229, 1284, 7)

        noisy_tail = [(1231, 1279, 7), (1223, 1279, 4), (1232, 1279, 7), (1223, 1279, 4)]
        assert resolve_self_pos_from_moves(noisy_tail)[2] == 7

    def test_compound_payload_uses_player_new_position(self) -> None:
        tracker = VisibleCreatureTracker()
        compound = bytes.fromhex("6dd004ff040702cf04ff0407e803") + bytes(
            [0x6D, 0x65, 0x00, 0xC9, 0x00, 0x07]
        )
        tracker.apply_self_moves_from_payload(compound, seen_at=1.0)
        assert tracker.self_pos == (1231, 1279, 7)

    def test_ingest_cam_line_ignores_creature_move_in_compound(self) -> None:
        from s.conftest import cam_line

        tracker = VisibleCreatureTracker()
        tracker.ingest_packet("in", _player_appear("Carol", x=100, y=200, stack=1), now=1.0)
        move_b = bytes([0x6D, 0x65, 0x00, 0xC9, 0x00, 7])
        move_a = bytes.fromhex("6dd004ff040702cf04ff0407e803")
        tracker.ingest_cam_line(cam_line("in", move_a + move_b), now=2.0)
        assert tracker.self_pos == (1231, 1279, 7)
        assert tracker.by_name["carol"].x == 100
        assert tracker.by_name["carol"].y == 200


class TestSelfPosSection:
    def test_live_position_block(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1231, 1279, 7, seen_at=100.0)
        lines = tracker.format_self_pos_section(now=100.5, cam_live=True, cam_stale_seconds=0.0)
        text = "\n".join(lines)
        assert "=== Tu personaje ===" in text
        assert "1231, 1279, z7" in text
        assert "en vivo" in text
        assert "0x6D" in text

    def test_stale_cam_warning(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1224, 1278, 6, seen_at=50.0)
        lines = tracker.format_self_pos_section(now=60.0, cam_live=False, cam_stale_seconds=12.0)
        text = "\n".join(lines)
        assert "CAM sin tráfico nuevo" in text
        assert "1224, 1278, z6" in text
