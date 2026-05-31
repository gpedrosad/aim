"""Tests del loop de combate inject."""

import tempfile
import time
from pathlib import Path

from client_cam_creatures import MapCreature, VisibleCreatureTracker
from inject_combat import CombatPhase, InjectCombatController
from target_list import CreatureTargetRule, TargetListConfig


def _mob(name: str, *, x: int, cid: int) -> MapCreature:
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


def _cam_path(tmp: str) -> str:
    records = Path(tmp) / "records"
    records.mkdir()
    cam = records / "live.cam"
    cam.touch()
    return str(cam)


class TestInjectCombat:
    def test_maintain_while_battle_target_active(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(100, 100, 7)
        tracker.by_name["dwarf"] = _mob("Dwarf", x=101, cid=0x10)
        tracker.battle_target_id = 0x1234
        combat = InjectCombatController()
        result = combat.tick(tracker, "/tmp/records/live.cam", now=100.0)
        assert not result.injected
        assert result.phase == CombatPhase.MAINTAIN

    def test_picks_higher_danger(self) -> None:
        config = TargetListConfig.default_config()
        config.creatures["dragon"] = CreatureTargetRule(danger=10)
        combat = InjectCombatController(config=config)
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(100, 100, 7)
        tracker.by_name["dwarf"] = _mob("Dwarf", x=101, cid=0x10)
        tracker.by_name["dragon"] = _mob("Dragon", x=102, cid=0x20)
        with tempfile.TemporaryDirectory() as tmp:
            result = combat.tick(tracker, _cam_path(tmp), now=100.0)
        assert result.injected
        assert result.creature is not None
        assert result.creature.name == "Dragon"

    def test_ignore_after_failed_reach(self) -> None:
        default = CreatureTargetRule(ignore_if_not_reached_after=2)
        combat = InjectCombatController(config=TargetListConfig(default=default, creatures={}))
        combat.maintain_timeout_s = 0.0
        combat.engage_grace_s = 0.0
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(100, 100, 7)
        tracker.by_name["dwarf"] = _mob("Dwarf", x=101, cid=0x10)
        t = 100.0
        with tempfile.TemporaryDirectory() as tmp:
            cam = _cam_path(tmp)
            r1 = combat.tick(tracker, cam, now=t)
            assert r1.injected
            combat.tick(tracker, cam, now=t + 1.0)
            r3 = combat.tick(tracker, cam, now=t + 2.0)
            assert r3.phase == CombatPhase.RELEASE
            r4 = combat.tick(tracker, cam, now=t + 3.0)
            assert not r4.injected

    def test_try_engage_blocked_while_attacking(self) -> None:
        combat = InjectCombatController()
        tracker = VisibleCreatureTracker()
        tracker.battle_target_id = 0x99
        creature = _mob("Rat", x=101, cid=0x11)
        result = combat.try_engage_creature(creature, tracker, None, reason="test", now=50.0)
        assert not result.injected
        assert result.phase == CombatPhase.MAINTAIN
