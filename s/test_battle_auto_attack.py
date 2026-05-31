"""Tests para auto-ataque."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from battle_auto_attack import (
    BattleVisionDecision,
    battle_click_point,
    has_attackable_targets,
    map_click_point,
    pick_nearest_creature,
    pick_nearest_creature_with_id,
    perform_auto_attack,
    resolve_battle_id,
)
from client_cam_creatures import MapCreature, VisibleCreatureTracker
from inject_targets import resolve_attack_creature
from macro_config import (
    ATTACK_MODE_AUTO,
    ATTACK_MODE_INJECT,
    ATTACK_MODE_RUNE,
    AutoAttackSettings,
    TargetWindow,
)


class AutoAttackTests(unittest.TestCase):
    def test_battle_click_point_uses_window_origin(self) -> None:
        target = TargetWindow(x=100, y=200, width=900, height=700, pid=1)
        settings = AutoAttackSettings(battle_offset_x=730, battle_offset_y=95)
        self.assertEqual(battle_click_point(target, settings), (830.0, 295.0))

    def test_battle_click_point_invalid_window(self) -> None:
        self.assertIsNone(
            battle_click_point(TargetWindow(), AutoAttackSettings()),
        )

    def test_has_attackable_targets_from_battle_ids(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.battle_ids.add(0x1234)
        self.assertTrue(has_attackable_targets(tracker))

    def test_has_attackable_targets_from_named_creature(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        tracker.by_name["dwarf"] = MapCreature(
            name="Dwarf",
            x=1208,
            y=1284,
            z=8,
            stack=1,
            is_player=False,
        )
        self.assertTrue(has_attackable_targets(tracker))

    def test_has_attackable_targets_empty(self) -> None:
        self.assertFalse(has_attackable_targets(VisibleCreatureTracker()))

    def test_map_click_point_from_creature_delta(self) -> None:
        target = TargetWindow(x=50, y=100, width=900, height=700, pid=1)
        settings = AutoAttackSettings(map_center_x=450, map_center_y=380, tile_px=32)
        creature = MapCreature(name="Dwarf", x=1208, y=1284, z=8, stack=1, is_player=False)
        point = map_click_point(target, (1200, 1280, 8), creature, settings)
        self.assertEqual(point, (756.0, 608.0))

    def test_pick_nearest_creature(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        tracker.by_name["far"] = MapCreature(
            name="Far", x=1210, y=1290, z=8, stack=1, is_player=False
        )
        tracker.by_name["near"] = MapCreature(
            name="Near", x=1202, y=1281, z=8, stack=1, is_player=False
        )
        nearest = pick_nearest_creature(tracker)
        self.assertIsNotNone(nearest)
        assert nearest is not None
        self.assertEqual(nearest.name, "Near")

    def test_auto_mode_uses_battle_vision_and_not_attack_key(self) -> None:
        target = TargetWindow(x=50, y=100, width=900, height=700, pid=1)
        settings = AutoAttackSettings(mode=ATTACK_MODE_AUTO)
        tracker = VisibleCreatureTracker()

        with (
            patch.object(TargetWindow, "is_frontmost", return_value=True),
            patch(
                "battle_auto_attack._battle_vision_target",
                return_value=BattleVisionDecision(
                    point=(640.0, 280.0),
                    reason="battle visión fila 2 dist=1",
                    snapshot=None,
                ),
            ),
            patch("battle_auto_attack.click_at") as click_at,
            patch("battle_auto_attack.press_key") as press_key,
        ):
            result = perform_auto_attack(target=target, tracker=tracker, settings=settings)

        self.assertFalse(result.skipped)
        self.assertIn("auto/battle visión", result.reason)
        click_at.assert_called_once_with(640.0, 280.0, double=False)
        press_key.assert_not_called()

    def test_auto_mode_skips_when_battle_already_has_visual_target(self) -> None:
        target = TargetWindow(x=50, y=100, width=900, height=700, pid=1)
        settings = AutoAttackSettings(mode=ATTACK_MODE_AUTO)
        tracker = VisibleCreatureTracker()

        with (
            patch.object(TargetWindow, "is_frontmost", return_value=True),
            patch(
                "battle_auto_attack._battle_vision_target",
                return_value=BattleVisionDecision(
                    point=(640.0, 280.0),
                    reason="battle visión fila 2 dist=1",
                    snapshot=type("Snap", (), {"targeted_row": 2})(),
                ),
            ),
            patch("battle_auto_attack.click_at") as click_at,
            patch("battle_auto_attack.press_key") as press_key,
        ):
            result = perform_auto_attack(target=target, tracker=tracker, settings=settings)

        self.assertTrue(result.skipped)
        self.assertEqual(result.reason, "battle ya tiene target visual")
        click_at.assert_not_called()
        press_key.assert_not_called()

    def test_auto_mode_skips_when_battle_not_detected(self) -> None:
        target = TargetWindow(x=50, y=100, width=900, height=700, pid=1)
        settings = AutoAttackSettings(mode=ATTACK_MODE_AUTO)
        tracker = VisibleCreatureTracker()

        with (
            patch.object(TargetWindow, "is_frontmost", return_value=True),
            patch(
                "battle_auto_attack._battle_vision_target",
                return_value=BattleVisionDecision(
                    point=None,
                    reason="panel Battle no detectado",
                    snapshot=None,
                ),
            ),
            patch("battle_auto_attack.click_at") as click_at,
            patch("battle_auto_attack.press_key") as press_key,
        ):
            result = perform_auto_attack(target=target, tracker=tracker, settings=settings)

        self.assertTrue(result.skipped)
        self.assertEqual(result.reason, "panel Battle no detectado")
        click_at.assert_not_called()
        press_key.assert_not_called()

    def test_auto_mode_falls_back_to_map_tile_without_attack_key(self) -> None:
        target = TargetWindow(x=50, y=100, width=900, height=700, pid=1)
        settings = AutoAttackSettings(mode=ATTACK_MODE_AUTO, map_center_x=450, map_center_y=380, tile_px=32)
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        tracker.by_name["dwarf"] = MapCreature(
            name="Dwarf",
            x=1202,
            y=1281,
            z=8,
            stack=1,
            is_player=False,
        )

        with (
            patch.object(TargetWindow, "is_frontmost", return_value=True),
            patch(
                "battle_auto_attack._battle_vision_target",
                return_value=BattleVisionDecision(
                    point=None,
                    reason="panel Battle no detectado",
                    snapshot=None,
                ),
            ),
            patch("battle_auto_attack.click_at") as click_at,
            patch("battle_auto_attack.press_key") as press_key,
        ):
            result = perform_auto_attack(target=target, tracker=tracker, settings=settings)

        self.assertFalse(result.skipped)
        self.assertIn("auto/mapa Dwarf", result.reason)
        click_at.assert_called_once_with(564.0, 512.0, double=True)
        press_key.assert_not_called()

    def test_inject_mode_enqueues_attack(self) -> None:
        import tempfile
        from pathlib import Path

        from inject_combat import reset_combat_controller

        reset_combat_controller()
        target = TargetWindow(x=50, y=100, width=900, height=700, pid=1)
        settings = AutoAttackSettings(mode=ATTACK_MODE_INJECT)
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        tracker.by_name["dwarf"] = MapCreature(
            name="Dwarf",
            x=1202,
            y=1281,
            z=8,
            stack=1,
            is_player=False,
            creature_id=0x4001E0B4,
        )

        with tempfile.TemporaryDirectory() as tmp:
            records = Path(tmp) / "records"
            records.mkdir()
            cam = records / "live.cam"
            cam.touch()
            result = perform_auto_attack(
                target=target,
                tracker=tracker,
                settings=settings,
                cam_path=str(cam),
            )
            self.assertFalse(result.skipped)
            self.assertIn("inject cid=0x4001e0b4", result.reason.lower())
            pending = records / "inject_pending.hex"
            self.assertTrue(pending.exists())
            self.assertIn("a1b4e00140", pending.read_text(encoding="utf-8"))

    def test_resolve_battle_id_prefers_target(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.battle_ids.add(0x1111)
        tracker.battle_target_id = 0x2222
        self.assertEqual(resolve_battle_id(tracker), 0x2222)

    def test_resolve_attack_creature_by_battle_target_id(self) -> None:
        tracker = VisibleCreatureTracker()
        creature = MapCreature(
            name="Dwarf",
            x=1202,
            y=1281,
            z=8,
            stack=1,
            is_player=False,
            creature_id=0x4001E0B4,
        )
        tracker.battle_target_id = 0x4001E0B4
        tracker.by_id[0x4001E0B4] = creature
        resolved = resolve_attack_creature(tracker)
        self.assertIsNotNone(resolved)
        assert resolved is not None
        self.assertEqual(resolved.name, "Dwarf")
        self.assertEqual(resolved.creature_id, 0x4001E0B4)

    def test_rune_mode_skips_without_battle_target(self) -> None:
        target = TargetWindow(x=50, y=100, width=900, height=700, pid=1)
        settings = AutoAttackSettings(
            mode=ATTACK_MODE_RUNE,
            rune_require_battle_target=True,
        )
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)

        with (
            patch.object(TargetWindow, "is_frontmost", return_value=True),
            patch("battle_auto_attack.click_at") as click_at,
            patch("battle_auto_attack.press_key") as press_key,
        ):
            result = perform_auto_attack(target=target, tracker=tracker, settings=settings)

        self.assertTrue(result.skipped)
        self.assertEqual(result.reason, "sin battle target")
        click_at.assert_not_called()
        press_key.assert_not_called()

    def test_rune_mode_uses_hotkey_then_map_click(self) -> None:
        target = TargetWindow(x=50, y=100, width=900, height=700, pid=1)
        settings = AutoAttackSettings(
            mode=ATTACK_MODE_RUNE,
            rune_key_code=120,
            map_center_x=450,
            map_center_y=380,
            tile_px=32,
            rune_return_mouse=False,
        )
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        tracker.battle_target_id = 0x4001E0B4
        creature = MapCreature(
            name="Dwarf",
            x=1202,
            y=1281,
            z=8,
            stack=1,
            is_player=False,
            creature_id=0x4001E0B4,
        )
        tracker.by_id[0x4001E0B4] = creature

        with (
            patch.object(TargetWindow, "is_frontmost", return_value=True),
            patch("battle_auto_attack.click_at") as click_at,
            patch("battle_auto_attack.press_key") as press_key,
            patch("battle_auto_attack.time.sleep"),
        ):
            call_order: list[str] = []

            def _track_press(*_args: object, **_kwargs: object) -> None:
                call_order.append("press_key")

            def _track_click(*_args: object, **_kwargs: object) -> None:
                call_order.append("click_at")

            press_key.side_effect = _track_press
            click_at.side_effect = _track_click
            result = perform_auto_attack(target=target, tracker=tracker, settings=settings)

        self.assertFalse(result.skipped)
        self.assertIn("runa", result.reason.lower())
        press_key.assert_called_once_with(120)
        click_at.assert_called_once_with(564.0, 512.0, double=False)
        self.assertEqual(call_order, ["press_key", "click_at"])

    def test_rune_mode_skips_players_only_when_creature_not_player(self) -> None:
        target = TargetWindow(x=50, y=100, width=900, height=700, pid=1)
        settings = AutoAttackSettings(
            mode=ATTACK_MODE_RUNE,
            rune_players_only=True,
            rune_return_mouse=False,
        )
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        tracker.battle_target_id = 0x4001E0B4
        creature = MapCreature(
            name="Dwarf",
            x=1202,
            y=1281,
            z=8,
            stack=1,
            is_player=False,
            creature_id=0x4001E0B4,
        )
        tracker.by_id[0x4001E0B4] = creature

        with (
            patch.object(TargetWindow, "is_frontmost", return_value=True),
            patch("battle_auto_attack.click_at") as click_at,
            patch("battle_auto_attack.press_key") as press_key,
        ):
            result = perform_auto_attack(target=target, tracker=tracker, settings=settings)

        self.assertTrue(result.skipped)
        self.assertEqual(result.reason, "runa solo jugadores")
        click_at.assert_not_called()
        press_key.assert_not_called()

    def test_pick_nearest_creature_with_id(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        tracker.by_name["far"] = MapCreature(
            name="Far", x=1210, y=1290, z=8, stack=1, is_player=False, creature_id=0x10
        )
        tracker.by_name["near"] = MapCreature(
            name="Near", x=1202, y=1281, z=8, stack=1, is_player=False
        )
        tracker.by_name["near_id"] = MapCreature(
            name="NearId", x=1203, y=1282, z=8, stack=1, is_player=False, creature_id=0x20
        )
        picked = pick_nearest_creature_with_id(tracker)
        self.assertIsNotNone(picked)
        assert picked is not None
        self.assertEqual(picked.name, "NearId")


if __name__ == "__main__":
    unittest.main()
