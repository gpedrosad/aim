"""Tests de selección de objetivos inject."""

import time

from client_cam_creatures import MapCreature, VisibleCreatureTracker
from inject_targets import (
    is_inject_target,
    on_screen_targets,
    pick_nearest_inject_target,
    resolve_creature_id,
)


def _mob(name: str, *, x: int, cid: int | None = None) -> MapCreature:
    return MapCreature(
        name=name,
        x=x,
        y=100,
        z=7,
        stack=1,
        is_player=False,
        creature_id=cid,
        last_seen=time.time(),
    )


def _player(name: str, *, x: int, cid: int | None = None) -> MapCreature:
    return MapCreature(
        name=name,
        x=x,
        y=100,
        z=7,
        stack=1,
        is_player=True,
        creature_id=cid,
        last_seen=time.time(),
    )


class TestInjectTargets:
    def test_includes_players_by_default(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(100, 100, 7)
        tracker.by_name["alice"] = _player("Alice", x=102, cid=0x10)
        tracker.by_name["dwarf"] = _mob("Dwarf", x=103, cid=0x20)
        rows = on_screen_targets(tracker, include_players=True)
        assert len(rows) == 2

    def test_mobs_only_excludes_players(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(100, 100, 7)
        tracker.by_name["alice"] = _player("Alice", x=102, cid=0x10)
        tracker.by_name["dwarf"] = _mob("Dwarf", x=103, cid=0x20)
        rows = on_screen_targets(tracker, include_players=False)
        assert len(rows) == 1
        assert rows[0].name == "Dwarf"

    def test_pick_nearest_with_id(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(100, 100, 7)
        tracker.by_name["far"] = _mob("Far", x=120, cid=0x11)
        tracker.by_name["near"] = _mob("Near", x=101, cid=0x22)
        picked = pick_nearest_inject_target(tracker)
        assert picked is not None
        assert picked.name == "Near"

    def test_resolve_creature_id_from_tracker(self) -> None:
        tracker = VisibleCreatureTracker()
        stored = _mob("Dwarf", x=100, cid=0xABCD)
        tracker.by_name["dwarf"] = stored
        probe = MapCreature(
            name="Dwarf",
            x=101,
            y=100,
            z=7,
            stack=1,
            is_player=False,
        )
        assert resolve_creature_id(probe, tracker) == 0xABCD

    def test_is_inject_target_named_creature(self) -> None:
        creature = _mob("Dwarf", x=100)
        assert is_inject_target(creature)
