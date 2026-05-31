"""Tests del progreso AIM (wizard)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aim_playbook import (
    AIM_STEPS,
    AimCheckResult,
    AimSnapshot,
    AimStepResult,
    evaluate_aim_status,
)
from aim_progress import (
    AimProgressState,
    can_advance_from,
    compute_wizard,
    first_blocking_step,
    mark_m5_probe_ok,
    next_step_id,
    probe_rune_attack,
    save_progress,
    step_passed,
    try_auto_fix,
)
from battle_auto_attack import AutoAttackResult
from client_cam_creatures import MapCreature, VisibleCreatureTracker
from macro_config import (
    ATTACK_MODE_AUTO,
    ATTACK_MODE_RUNE,
    AutoAttackSettings,
    TargetWindow,
)


def _step_result(step_id: str, passed: bool) -> AimStepResult:
    step = next(s for s in AIM_STEPS if s.id == step_id)
    checks = [
        AimCheckResult(c.id, c.label, passed, "ok" if passed else "fail")
        for c in step.checklist
    ]
    return AimStepResult(step=step, checks=checks)


def _make_snapshot(
    step_pass: dict[str, bool],
    *,
    cam_live: bool = False,
    tracker: VisibleCreatureTracker | None = None,
    settings: AutoAttackSettings | None = None,
    target: TargetWindow | None = None,
    map_click_label: str = "—",
) -> AimSnapshot:
    normalized = {"V0": True}
    normalized.update(step_pass)
    steps = [_step_result(s.id, normalized.get(s.id, False)) for s in AIM_STEPS]
    return AimSnapshot(
        steps=steps,
        tracker=tracker,
        cam_live=cam_live,
        cam_path="/tmp/test.cam" if cam_live else None,
        settings=settings or AutoAttackSettings(),
        target=target or TargetWindow(),
        map_click_label=map_click_label,
        accessibility_ok=True,
        game_front=False,
    )


def _core_pass_kwargs() -> dict:
    """Kwargs para snapshot con V0–M4 en verde (checklist del playbook)."""
    tracker = VisibleCreatureTracker()
    tracker.set_self_pos(1200, 1280, 8)
    return {
        "cam_live": True,
        "tracker": tracker,
        "map_click_label": "Dwarf @ (564,512)",
        "settings": AutoAttackSettings(mode=ATTACK_MODE_RUNE),
        "target": TargetWindow(
            owner_name="wine",
            title="Ramonia",
            pid=1,
            x=50,
            y=100,
            width=900,
            height=700,
        ),
    }


def _step_pass_dict_through(step_id: str, *, passed: bool) -> dict[str, bool]:
    """Marca pasos anteriores como OK y el indicado según `passed`."""
    ids = [s.id for s in AIM_STEPS]
    idx = ids.index(step_id)
    result = {sid: True for sid in ids[:idx]}
    result[step_id] = passed
    for sid in ids[idx + 1 :]:
        result[sid] = False
    return result


class AimProgressTests(unittest.TestCase):
    def test_first_blocking_step_m0_when_no_cam(self) -> None:
        snapshot = _make_snapshot({"M0": False})
        self.assertEqual(first_blocking_step(snapshot), "M0")

    @patch("aim_playbook._default_records")
    @patch("aim_playbook._read_cam_snapshot")
    @patch("aim_playbook.load_target_window")
    @patch("aim_playbook.load_auto_attack_settings")
    @patch("aim_playbook._accessibility_ok", return_value=True)
    @patch("aim_playbook._game_front", return_value=False)
    @patch("aim_playbook._map_click_label", return_value="—")
    def test_can_advance_m0_when_cam_live(
        self,
        _map_label,
        _front,
        _acc,
        mock_settings,
        mock_target,
        mock_cam,
        mock_records,
    ) -> None:
        from pathlib import Path

        mock_records.return_value = Path("/tmp")
        mock_cam.return_value = (None, True, "/tmp/live.cam")
        mock_target.return_value = TargetWindow()
        mock_settings.return_value = AutoAttackSettings()

        snapshot = evaluate_aim_status()
        ok, _msg = can_advance_from(snapshot, "M0")
        self.assertTrue(ok)
        self.assertTrue(step_passed(snapshot, "M0"))

    def test_first_blocking_m2_without_battle_target(self) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        snapshot = _make_snapshot(
            {"M0": True, "M1": True, "M2": False},
            cam_live=True,
            tracker=tracker,
            target=TargetWindow(
                owner_name="wine",
                title="Ramonia",
                pid=1,
                x=50,
                y=100,
                width=900,
                height=700,
            ),
        )
        self.assertEqual(first_blocking_step(snapshot), "M2")

    def test_all_core_pass_excludes_m5_m6(self) -> None:
        snapshot = _make_snapshot(
            {
                "M0": True,
                "M1": True,
                "M2": True,
                "M3": True,
                "M4": True,
                "M5": False,
                "M6": False,
            },
            cam_live=True,
            map_click_label="Dwarf @ (564,512)",
            settings=AutoAttackSettings(mode=ATTACK_MODE_RUNE),
            target=TargetWindow(pid=1, width=900, height=700),
        )
        self.assertTrue(snapshot.ready_for_rune)
        view = compute_wizard(snapshot, AimProgressState())
        self.assertTrue(view.all_core_passed)
        self.assertEqual(first_blocking_step(snapshot, include_optional=False), "M5")

    @patch("aim_progress.save_auto_attack_settings")
    @patch("aim_progress.load_auto_attack_settings")
    def test_try_auto_fix_m4_sets_rune_mode(
        self,
        mock_load,
        mock_save,
    ) -> None:
        settings = AutoAttackSettings(mode=ATTACK_MODE_AUTO)
        mock_load.return_value = settings

        ok, msg = try_auto_fix("M4")

        self.assertTrue(ok)
        self.assertEqual(settings.mode, ATTACK_MODE_RUNE)
        mock_save.assert_called_once_with(settings)
        self.assertIn(ATTACK_MODE_RUNE, msg)

    def test_next_step_id_chain(self) -> None:
        self.assertEqual(next_step_id("V0"), "M0")
        self.assertEqual(next_step_id("M0"), "M1")
        self.assertEqual(next_step_id("M1"), "M2")
        self.assertEqual(next_step_id("M2"), "M3")

    def test_compute_wizard_progress_pct(self) -> None:
        snapshot = _make_snapshot(
            {
                "M0": True,
                "M1": True,
                "M2": True,
                "M3": False,
                "M4": False,
                "M5": False,
                "M6": False,
            }
        )
        view = compute_wizard(snapshot, AimProgressState())
        # V0, M0, M1 y M2 en verde: 4 de 8 pasos núcleo = 50%
        self.assertEqual(view.progress_pct, 50)
        self.assertEqual(view.current_step_id, "M3")
        self.assertFalse(view.all_core_passed)

    def test_m5_blocks_until_probe_ok(self) -> None:
        step_pass = {
            "M0": True,
            "M1": True,
            "M2": True,
            "M3": True,
            "M4": True,
            "M5": False,
            "M6": False,
        }
        snapshot = _make_snapshot(step_pass, **_core_pass_kwargs())
        state = AimProgressState()

        self.assertFalse(step_passed(snapshot, "M5", state=state))
        self.assertEqual(first_blocking_step(snapshot, state=state), "M5")

        state.m5_probe_ok = True
        self.assertTrue(step_passed(snapshot, "M5", state=state))
        self.assertEqual(first_blocking_step(snapshot, state=state), "M6")

    def test_first_blocking_after_m4_is_m5(self) -> None:
        snapshot = _make_snapshot(
            {
                "M0": True,
                "M1": True,
                "M2": True,
                "M3": True,
                "M4": True,
                "M5": False,
                "M6": False,
            },
            **_core_pass_kwargs(),
        )
        self.assertEqual(first_blocking_step(snapshot), "M5")

    def test_compute_wizard_next_action(self) -> None:
        snapshot = _make_snapshot(
            _step_pass_dict_through("M3", passed=False),
            **_core_pass_kwargs(),
        )
        view = compute_wizard(snapshot, AimProgressState())
        m3 = next(s for s in AIM_STEPS if s.id == "M3")
        self.assertEqual(view.next_action, m3.test_how)
        self.assertEqual(view.current_step_id, "M3")

    def test_mark_m5_probe_ok_persists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            progress_path = Path(tmp) / "aim_progress.json"
            with patch("aim_progress.PROGRESS_PATH", progress_path):
                mark_m5_probe_ok(ok=True)
                self.assertTrue(progress_path.is_file())
                raw = progress_path.read_text(encoding="utf-8")
                self.assertIn('"m5_probe_ok": true', raw)

                state = AimProgressState()
                save_progress(state)
                mark_m5_probe_ok(ok=True)
                from aim_progress import load_progress

                loaded = load_progress()
                self.assertTrue(loaded.m5_probe_ok)

    @patch("aim_progress.mark_m5_probe_ok")
    @patch("aim_progress.evaluate_aim_status")
    @patch("aim_progress.load_target_window")
    @patch("aim_progress.load_auto_attack_settings")
    @patch("aim_progress.load_progress")
    @patch("battle_auto_attack.perform_auto_attack")
    def test_probe_rune_attack_success(
        self,
        mock_attack,
        mock_load_progress,
        mock_load_settings,
        mock_load_target,
        mock_evaluate,
        mock_mark_ok,
    ) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        target = TargetWindow(pid=1, x=50, y=100, width=900, height=700)
        mock_load_target.return_value = target
        mock_load_settings.return_value = AutoAttackSettings(mode=ATTACK_MODE_RUNE)
        mock_load_progress.return_value = AimProgressState(m5_probe_ok=False)

        mock_evaluate.return_value = _make_snapshot(
            {
                "M0": True,
                "M1": True,
                "M2": True,
                "M3": True,
                "M4": True,
                "M5": False,
                "M6": False,
            },
            cam_live=True,
            tracker=tracker,
            settings=AutoAttackSettings(mode=ATTACK_MODE_RUNE),
            target=target,
            map_click_label="Dwarf @ (564,512)",
        )
        mock_attack.return_value = AutoAttackResult(
            skipped=False,
            reason="runa → Dwarf (564,512)",
        )

        ok, msg = probe_rune_attack()

        self.assertTrue(ok)
        self.assertIn("runa", msg)
        mock_attack.assert_called_once()
        mock_mark_ok.assert_called_once_with(ok=True)

    @patch("aim_progress.evaluate_aim_status")
    @patch("aim_progress.load_target_window")
    @patch("aim_progress.load_auto_attack_settings")
    @patch("aim_progress.load_progress")
    def test_probe_rune_attack_blocked_on_m2(
        self,
        mock_load_progress,
        mock_load_settings,
        mock_load_target,
        mock_evaluate,
    ) -> None:
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        target = TargetWindow(pid=1, x=50, y=100, width=900, height=700)
        mock_load_target.return_value = target
        mock_load_settings.return_value = AutoAttackSettings()
        mock_load_progress.return_value = AimProgressState()

        mock_evaluate.return_value = _make_snapshot(
            {
                "M0": True,
                "M1": True,
                "M2": False,
                "M3": False,
                "M4": False,
                "M5": False,
                "M6": False,
            },
            cam_live=True,
            tracker=tracker,
            target=target,
        )

        ok, msg = probe_rune_attack()

        self.assertFalse(ok)
        self.assertIn("M2", msg)
        self.assertIn("Bloqueo", msg)

    def test_step_passed_chain_all_steps(self) -> None:
        """Cada paso bloquea hasta que los anteriores pasan (M5 vía probe)."""
        core_ids = ("V0", "M0", "M1", "M2", "M3", "M4", "M5", "M6")
        kwargs = _core_pass_kwargs()

        for step_id in core_ids:
            with self.subTest(blocking=step_id):
                step_pass = _step_pass_dict_through(step_id, passed=False)
                if step_id != "V0":
                    for prior in core_ids[: core_ids.index(step_id)]:
                        step_pass[prior] = True
                snapshot = _make_snapshot(step_pass, **kwargs)
                state = AimProgressState(m5_probe_ok=False)
                if step_id == "M5":
                    for prior in ("V0", "M0", "M1", "M2", "M3", "M4"):
                        self.assertTrue(
                            step_passed(snapshot, prior, state=state),
                            f"{prior} debe pasar antes de bloquear en M5",
                        )
                self.assertEqual(
                    first_blocking_step(snapshot, state=state),
                    step_id,
                )

        # M5 probe desbloquea hacia M6
        m5_done = {sid: True for sid in core_ids[:6]}
        m5_done.update({"M5": False, "M6": False})
        snapshot_m5 = _make_snapshot(m5_done, **kwargs)
        state_probe = AimProgressState(m5_probe_ok=True)
        self.assertEqual(first_blocking_step(snapshot_m5, state=state_probe), "M6")

        # Todos los núcleo OK (M5 vía probe)
        all_core = {sid: True for sid in core_ids}
        all_core["M5"] = False
        snapshot_all = _make_snapshot(all_core, **kwargs)
        self.assertIsNone(
            first_blocking_step(snapshot_all, state=state_probe, include_optional=False),
        )


if __name__ == "__main__":
    unittest.main()
