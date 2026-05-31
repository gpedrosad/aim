"""Tests del playbook AIM."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from aim_playbook import AIM_STEPS, evaluate_aim_status, format_aim_report
from aim_targeting_visual import AimTargetingVisual, AimTemplateMatch
from aim_progress import step_passed, step_result
from client_cam_creatures import MapCreature, VisibleCreatureTracker
from inject_targets import resolve_attack_creature
from macro_config import ATTACK_MODE_AUTO, ATTACK_MODE_RUNE, AutoAttackSettings, TargetWindow


def _visual_targeting(*, target_visible: bool = True) -> AimTargetingVisual:
    return AimTargetingVisual(
        screen_capture_ok=True,
        battle_bounds=(120, 140, 180, 260),
        battle_rows=4,
        targeted_row=1 if target_visible else None,
        target_point=(564.0, 512.0) if target_visible else None,
        title_match=AimTemplateMatch(
            template_name="battle_list.png",
            score=0.95,
            x=4,
            y=2,
            width=82,
            height=11,
        ),
        reason="Target visual detectado en fila 1" if target_visible else "Battle visible pero sin target rojo",
    )


class AimPlaybookTests(unittest.TestCase):
    def test_aim_steps_count(self) -> None:
        self.assertEqual(len(AIM_STEPS), 9)
        ids = [s.id for s in AIM_STEPS]
        self.assertEqual(ids[0], "V0")
        self.assertEqual(ids[-1], "M7")

    def test_resolve_attack_creature_by_battle_target(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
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
        tracker.battle_target_id = 0x4001E0B4
        resolved = resolve_attack_creature(tracker)
        self.assertIsNotNone(resolved)
        assert resolved is not None
        self.assertEqual(resolved.name, "Dwarf")

    @patch("aim_playbook.inspect_targeting_visual")
    @patch("aim_playbook._read_cam_snapshot")
    @patch("aim_playbook.load_target_window")
    @patch("aim_playbook.load_auto_attack_settings")
    @patch("aim_playbook._accessibility_ok", return_value=True)
    @patch("aim_playbook._game_front", return_value=True)
    @patch("aim_playbook._map_click_label", return_value="Dwarf @ (564,512)")
    def test_evaluate_ready_when_core_steps_pass(
        self,
        _map_label,
        _front,
        _acc,
        mock_settings,
        mock_target,
        mock_cam,
        mock_visual,
    ) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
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
        tracker.battle_target_id = 0x4001E0B4
        mock_cam.return_value = (tracker, True, "/tmp/live.cam")
        mock_target.return_value = TargetWindow(
            owner_name="wine",
            title="Ramonia",
            pid=1,
            x=50,
            y=100,
            width=900,
            height=700,
        )
        mock_settings.return_value = AutoAttackSettings(
            mode=ATTACK_MODE_RUNE,
            map_center_x=450,
            map_center_y=380,
            tile_px=32,
            enabled=True,
        )
        mock_visual.return_value = _visual_targeting(target_visible=True)
        snapshot = evaluate_aim_status()
        self.assertTrue(snapshot.ready_for_rune)
        report = format_aim_report(snapshot)
        self.assertIn("Listo (V0–M4): SÍ", report)
        self.assertIn("V0", report)
        self.assertIn("M4", report)

    def test_each_step_has_difficulty_resolved_test_how_fields(self) -> None:
        for step in AIM_STEPS:
            with self.subTest(step_id=step.id):
                self.assertTrue(step.difficulty.strip(), f"{step.id} sin difficulty")
                self.assertTrue(step.resolved_when.strip(), f"{step.id} sin resolved_when")
                self.assertTrue(step.test_how.strip(), f"{step.id} sin test_how")
                self.assertIn(step.difficulty, ("facil", "medio", "dificil"))

    @patch("aim_playbook.inspect_targeting_visual")
    @patch("aim_playbook._read_cam_snapshot")
    @patch("aim_playbook.load_target_window")
    @patch("aim_playbook.load_auto_attack_settings")
    @patch("aim_playbook._accessibility_ok", return_value=True)
    @patch("aim_playbook._game_front", return_value=True)
    @patch("aim_playbook._map_click_label", return_value="Dwarf @ (564,512)")
    def test_evaluate_aim_status_emits_trace_events(
        self,
        _map_label,
        _front,
        _acc,
        mock_settings,
        mock_target,
        mock_cam,
        mock_visual,
    ) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        mock_cam.return_value = (tracker, True, "/tmp/live.cam")
        mock_target.return_value = TargetWindow(
            owner_name="wine",
            title="Ramonia",
            pid=1,
            x=50,
            y=100,
            width=900,
            height=700,
        )
        mock_settings.return_value = AutoAttackSettings(mode=ATTACK_MODE_RUNE)
        mock_visual.return_value = _visual_targeting(target_visible=True)

        seen: list[str] = []

        def _trace(event: str, details: dict[str, object]) -> None:
            seen.append(event)
            self.assertIsInstance(details, dict)

        evaluate_aim_status(on_trace=_trace)

        self.assertIn("read_cam_snapshot_start", seen)
        self.assertIn("visual_targeting_start", seen)
        self.assertIn("visual_targeting_done", seen)
        self.assertIn("snapshot_ready", seen)

    @patch("aim_playbook.inspect_targeting_visual")
    @patch("aim_playbook._read_cam_snapshot")
    @patch("aim_playbook.load_target_window")
    @patch("aim_playbook.load_auto_attack_settings")
    @patch("aim_playbook._accessibility_ok", return_value=True)
    @patch("aim_playbook._game_front", return_value=True)
    @patch("aim_playbook._map_click_label", return_value="Dwarf @ (564,512)")
    def test_step_passed_helpers(
        self,
        _map_label,
        _front,
        _acc,
        mock_settings,
        mock_target,
        mock_cam,
        mock_visual,
    ) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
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
        tracker.battle_target_id = 0x4001E0B4
        mock_cam.return_value = (tracker, True, "/tmp/live.cam")
        mock_target.return_value = TargetWindow(
            owner_name="wine",
            title="Ramonia",
            pid=1,
            x=50,
            y=100,
            width=900,
            height=700,
        )
        mock_settings.return_value = AutoAttackSettings(
            mode=ATTACK_MODE_RUNE,
            map_center_x=450,
            map_center_y=380,
            tile_px=32,
            enabled=True,
        )
        mock_visual.return_value = _visual_targeting(target_visible=True)
        snapshot = evaluate_aim_status()

        self.assertTrue(step_passed(snapshot, "V0"))
        self.assertTrue(step_passed(snapshot, "M0"))
        self.assertTrue(step_passed(snapshot, "M2"))
        m2 = step_result(snapshot, "M2")
        self.assertIsNotNone(m2)
        assert m2 is not None
        self.assertTrue(m2.passed)
        self.assertFalse(step_passed(snapshot, "M99"))

    def test_each_step_checklist_non_empty(self) -> None:
        seen_ids: set[str] = set()
        for step in AIM_STEPS:
            with self.subTest(step_id=step.id):
                self.assertGreaterEqual(len(step.checklist), 1)
                step_ids = [c.id for c in step.checklist]
                self.assertEqual(
                    len(step_ids),
                    len(set(step_ids)),
                    f"{step.id}: ids de checklist duplicados",
                )
                for check_id in step_ids:
                    self.assertNotIn(
                        check_id,
                        seen_ids,
                        f"id de checklist duplicado globalmente: {check_id}",
                    )
                    seen_ids.add(check_id)

    @patch("aim_playbook.inspect_targeting_visual")
    @patch("aim_playbook._default_records")
    @patch("aim_playbook._read_cam_snapshot")
    @patch("aim_playbook.load_target_window")
    @patch("aim_playbook.load_auto_attack_settings")
    @patch("aim_playbook._accessibility_ok", return_value=True)
    @patch("aim_playbook._game_front", return_value=True)
    @patch("aim_playbook._map_click_label", return_value="Dwarf @ (564,512)")
    def test_m0_fails_without_cam(
        self,
        _map_label,
        _front,
        _acc,
        mock_settings,
        mock_target,
        mock_cam,
        mock_records,
        mock_visual,
    ) -> None:
        from pathlib import Path

        mock_records.return_value = Path("/tmp")
        mock_cam.return_value = (None, False, None)
        mock_target.return_value = TargetWindow(
            owner_name="wine",
            title="Ramonia",
            pid=1,
            x=50,
            y=100,
            width=900,
            height=700,
        )
        mock_settings.return_value = AutoAttackSettings(
            mode=ATTACK_MODE_RUNE,
            map_center_x=450,
            map_center_y=380,
            tile_px=32,
            enabled=True,
        )
        mock_visual.return_value = _visual_targeting(target_visible=True)
        snapshot = evaluate_aim_status()
        sr = step_result(snapshot, "M0")
        self.assertIsNotNone(sr)
        assert sr is not None
        self.assertFalse(sr.passed)
        self.assertFalse(step_passed(snapshot, "M0"))
        self.assertEqual(step_passed(snapshot, "M0"), sr.passed)
        self.assertGreaterEqual(len(sr.checks), 1)

    @patch("aim_playbook.inspect_targeting_visual")
    @patch("aim_playbook._default_records")
    @patch("aim_playbook._read_cam_snapshot")
    @patch("aim_playbook.load_target_window")
    @patch("aim_playbook.load_auto_attack_settings")
    @patch("aim_playbook._accessibility_ok", return_value=True)
    @patch("aim_playbook._game_front", return_value=True)
    @patch("aim_playbook._map_click_label", return_value="Dwarf @ (564,512)")
    def test_v0_fails_without_visual_target(
        self,
        _map_label,
        _front,
        _acc,
        mock_settings,
        mock_target,
        mock_cam,
        mock_records,
        mock_visual,
    ) -> None:
        from pathlib import Path

        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        mock_records.return_value = Path("/tmp")
        mock_cam.return_value = (tracker, True, "/tmp/live.cam")
        mock_target.return_value = TargetWindow(
            owner_name="wine",
            title="Ramonia",
            pid=1,
            x=50,
            y=100,
            width=900,
            height=700,
        )
        mock_settings.return_value = AutoAttackSettings(
            mode=ATTACK_MODE_RUNE,
            map_center_x=450,
            map_center_y=380,
            tile_px=32,
            enabled=True,
        )
        mock_visual.return_value = _visual_targeting(target_visible=False)

        snapshot = evaluate_aim_status()

        sr = step_result(snapshot, "V0")
        self.assertIsNotNone(sr)
        assert sr is not None
        self.assertFalse(sr.passed)
        self.assertFalse(snapshot.ready_for_rune)
        self.assertFalse(step_passed(snapshot, "V0"))

    @patch("aim_playbook.inspect_targeting_visual")
    @patch("aim_playbook._default_records")
    @patch("aim_playbook._read_cam_snapshot")
    @patch("aim_playbook.load_target_window")
    @patch("aim_playbook.load_auto_attack_settings")
    @patch("aim_playbook._accessibility_ok", return_value=True)
    @patch("aim_playbook._game_front", return_value=True)
    @patch("aim_playbook._map_click_label", return_value="Dwarf @ (564,512)")
    def test_m1_fails_without_target(
        self,
        _map_label,
        _front,
        _acc,
        mock_settings,
        mock_target,
        mock_cam,
        mock_records,
        mock_visual,
    ) -> None:
        from pathlib import Path

        mock_records.return_value = Path("/tmp")
        mock_cam.return_value = (None, True, "/tmp/live.cam")
        mock_target.return_value = TargetWindow()
        mock_settings.return_value = AutoAttackSettings(
            mode=ATTACK_MODE_RUNE,
            map_center_x=450,
            map_center_y=380,
            tile_px=32,
            enabled=True,
        )
        mock_visual.return_value = _visual_targeting(target_visible=False)
        snapshot = evaluate_aim_status()
        sr = step_result(snapshot, "M1")
        self.assertIsNotNone(sr)
        assert sr is not None
        self.assertFalse(sr.passed)
        self.assertFalse(step_passed(snapshot, "M1"))
        self.assertEqual(step_passed(snapshot, "M1"), sr.passed)

    @patch("aim_playbook.inspect_targeting_visual")
    @patch("aim_playbook._default_records")
    @patch("aim_playbook._read_cam_snapshot")
    @patch("aim_playbook.load_target_window")
    @patch("aim_playbook.load_auto_attack_settings")
    @patch("aim_playbook._accessibility_ok", return_value=True)
    @patch("aim_playbook._game_front", return_value=True)
    @patch("aim_playbook._map_click_label", return_value="Dwarf @ (564,512)")
    def test_m4_fails_without_rune_mode(
        self,
        _map_label,
        _front,
        _acc,
        mock_settings,
        mock_target,
        mock_cam,
        mock_records,
        mock_visual,
    ) -> None:
        from pathlib import Path

        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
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
        tracker.battle_target_id = 0x4001E0B4
        mock_records.return_value = Path("/tmp")
        mock_cam.return_value = (tracker, True, "/tmp/live.cam")
        mock_target.return_value = TargetWindow(
            owner_name="wine",
            title="Ramonia",
            pid=1,
            x=50,
            y=100,
            width=900,
            height=700,
        )
        mock_settings.return_value = AutoAttackSettings(
            mode=ATTACK_MODE_AUTO,
            map_center_x=450,
            map_center_y=380,
            tile_px=32,
            enabled=True,
        )
        mock_visual.return_value = _visual_targeting(target_visible=True)
        snapshot = evaluate_aim_status()
        sr = step_result(snapshot, "M4")
        self.assertIsNotNone(sr)
        assert sr is not None
        self.assertFalse(sr.passed)
        self.assertFalse(step_passed(snapshot, "M4"))
        self.assertEqual(step_passed(snapshot, "M4"), sr.passed)

    @patch("aim_playbook.inspect_targeting_visual")
    @patch("aim_playbook._default_records")
    @patch("aim_playbook._read_cam_snapshot")
    @patch("aim_playbook.load_target_window")
    @patch("aim_playbook.load_auto_attack_settings")
    @patch("aim_playbook._accessibility_ok", return_value=True)
    @patch("aim_playbook._game_front", return_value=True)
    @patch("aim_playbook._map_click_label", return_value="Dwarf @ (564,512)")
    def test_format_aim_report_includes_all_step_ids(
        self,
        _map_label,
        _front,
        _acc,
        mock_settings,
        mock_target,
        mock_cam,
        mock_records,
        mock_visual,
    ) -> None:
        from pathlib import Path

        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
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
        tracker.battle_target_id = 0x4001E0B4
        mock_records.return_value = Path("/tmp")
        mock_cam.return_value = (tracker, True, "/tmp/live.cam")
        mock_target.return_value = TargetWindow(
            owner_name="wine",
            title="Ramonia",
            pid=1,
            x=50,
            y=100,
            width=900,
            height=700,
        )
        mock_settings.return_value = AutoAttackSettings(
            mode=ATTACK_MODE_RUNE,
            map_center_x=450,
            map_center_y=380,
            tile_px=32,
            enabled=True,
        )
        mock_visual.return_value = _visual_targeting(target_visible=True)
        snapshot = evaluate_aim_status()
        report = format_aim_report(snapshot)
        for step in AIM_STEPS:
            with self.subTest(step_id=step.id):
                self.assertIn(step.id, report)
                sr = step_result(snapshot, step.id)
                self.assertIsNotNone(sr)
                assert sr is not None
                self.assertEqual(len(sr.checks), len(step.checklist))
                self.assertEqual(step_passed(snapshot, step.id), sr.passed)


if __name__ == "__main__":
    unittest.main()
