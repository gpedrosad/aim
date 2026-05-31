"""Tests de lógica AIM sin Tk (navegación wizard + firma de open_aim_window)."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path
from unittest.mock import patch

from aim_playbook import AIM_STEPS, AimCheckResult, AimSnapshot, AimStepResult
from aim_progress import (
    AimProgressState,
    compute_wizard,
    decide_wizard_navigation,
    run_step_self_test,
    step_passed,
)
from macro_config import ATTACK_MODE_RUNE, AutoAttackSettings, TargetWindow


def _step_result(step_id: str, passed: bool) -> AimStepResult:
    step = next(s for s in AIM_STEPS if s.id == step_id)
    checks = [
        AimCheckResult(c.id, c.label, passed, "ok" if passed else "fail")
        for c in step.checklist
    ]
    return AimStepResult(step=step, checks=checks)


def _make_snapshot(step_pass: dict[str, bool]) -> AimSnapshot:
    normalized = {"V0": True}
    normalized.update(step_pass)
    steps = [_step_result(s.id, normalized.get(s.id, False)) for s in AIM_STEPS]
    return AimSnapshot(
        steps=steps,
        tracker=None,
        cam_live=True,
        cam_path="/tmp/test.cam",
        settings=AutoAttackSettings(mode=ATTACK_MODE_RUNE),
        target=TargetWindow(pid=1, x=50, y=100, width=900, height=700),
        map_click_label="Dwarf @ (564,512)",
        accessibility_ok=True,
        game_front=False,
    )


class AimWindowLogicTests(unittest.TestCase):
    def test_open_aim_window_accepts_on_probe_rune(self) -> None:
        source = Path(__file__).resolve().parents[1] / "aim_window.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        fn = next(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "open_aim_window"
        )
        arg_names = [a.arg for a in fn.args.args] + [a.arg for a in fn.args.kwonlyargs]
        self.assertIn("on_probe_rune", arg_names)

    def test_auto_follow_advances_when_step_passes(self) -> None:
        snapshot = _make_snapshot(
            {"M0": True, "M1": False, "M2": False, "M3": False, "M4": False, "M5": False, "M6": False, "M7": False}
        )
        state = AimProgressState()
        wizard = compute_wizard(snapshot, state)
        nav = decide_wizard_navigation(
            selected_step_id="M0",
            prev_step_passed={"M0": False},
            auto_follow=True,
            snapshot=snapshot,
            state=state,
            wizard=wizard,
            manual_select_at=0.0,
            now=100.0,
        )
        self.assertEqual(nav.mark_last_passed, "M0")
        self.assertEqual(nav.advance_to_step_id, "M1")

    def test_auto_follow_does_not_advance_if_already_passed(self) -> None:
        snapshot = _make_snapshot(
            {"M0": True, "M1": False, "M2": False, "M3": False, "M4": False, "M5": False, "M6": False, "M7": False}
        )
        state = AimProgressState()
        wizard = compute_wizard(snapshot, state)
        nav = decide_wizard_navigation(
            selected_step_id="M0",
            prev_step_passed={"M0": True},
            auto_follow=True,
            snapshot=snapshot,
            state=state,
            wizard=wizard,
            manual_select_at=0.0,
            now=100.0,
        )
        self.assertIsNone(nav.mark_last_passed)
        self.assertIsNone(nav.advance_to_step_id)

    def test_focus_blocking_step_after_grace_period(self) -> None:
        snapshot = _make_snapshot(
            {"M0": True, "M1": True, "M2": False, "M3": False, "M4": False, "M5": False, "M6": False, "M7": False}
        )
        state = AimProgressState()
        wizard = compute_wizard(snapshot, state)
        nav = decide_wizard_navigation(
            selected_step_id="M0",
            prev_step_passed={"M0": True, "M1": True, "M2": False},
            auto_follow=False,
            snapshot=snapshot,
            state=state,
            wizard=wizard,
            manual_select_at=0.0,
            now=20.0,
            manual_select_grace_s=10.0,
        )
        self.assertEqual(nav.focus_step_id, "M2")

    def test_no_focus_during_manual_select_grace(self) -> None:
        snapshot = _make_snapshot(
            {"M0": True, "M1": True, "M2": False, "M3": False, "M4": False, "M5": False, "M6": False, "M7": False}
        )
        state = AimProgressState()
        wizard = compute_wizard(snapshot, state)
        nav = decide_wizard_navigation(
            selected_step_id="M0",
            prev_step_passed={"M0": True, "M1": True, "M2": False},
            auto_follow=False,
            snapshot=snapshot,
            state=state,
            wizard=wizard,
            manual_select_at=100.0,
            now=105.0,
            manual_select_grace_s=10.0,
        )
        self.assertIsNone(nav.focus_step_id)

    @patch("aim_progress.load_progress")
    def test_run_step_self_test_uses_m5_probe_state(self, mock_load) -> None:
        mock_load.return_value = AimProgressState(m5_probe_ok=True)
        snapshot = _make_snapshot(
            {"M0": True, "M1": True, "M2": True, "M3": True, "M4": True, "M5": False, "M6": False, "M7": False}
        )
        state = mock_load.return_value
        self.assertTrue(step_passed(snapshot, "M5", state=state))
        ok, msg = run_step_self_test("M5", snapshot, state=state)
        self.assertTrue(ok)
        self.assertIn("probe", msg.lower())

    def test_probe_rune_attack_wired_in_launchers(self) -> None:
        windows_source = Path(__file__).resolve().parents[1] / "windows_bot_app.py"
        windows_text = windows_source.read_text(encoding="utf-8")
        self.assertIn("probe_rune_attack", windows_text)
        self.assertIn("on_probe_rune=probe_rune_attack", windows_text)

        aim_source = Path(__file__).resolve().parents[1] / "aim_standalone.py"
        aim_text = aim_source.read_text(encoding="utf-8")
        self.assertIn("probeRune_", aim_text)
        self.assertIn("copyState_", aim_text)
        self.assertIn("copyDebug_", aim_text)
        self.assertIn("Copiar estado", aim_text)
        self.assertIn("Copiar debug", aim_text)
        self.assertIn("AimBattleOverlayView", aim_text)
        self.assertIn("_overlay_drag_began", aim_text)
        self.assertIn("_overlay_drag_updated", aim_text)
        self.assertIn("_overlay_drag_ended", aim_text)
        self.assertIn("Sup-izq", aim_text)
        self.assertIn("Sup-der", aim_text)
        self.assertIn("Inf-der", aim_text)
        self.assertIn("Inf-izq", aim_text)
        self.assertIn("Mover", aim_text)
        self.assertIn("=== Uso en pantalla (tecla 5) ===", aim_text)
        self.assertIn("toggleScreenTargetOverlay_", aim_text)
        self.assertIn("toggleRuneItemOverlay_", aim_text)
        self.assertIn("screenTargetAreaFromMouse_", aim_text)
        self.assertIn("runeItemAreaFromMouse_", aim_text)
        self.assertIn("DEFAULT_RUNE_ITEM_SLOT_W = 36", aim_text)
        self.assertIn("DEFAULT_RUNE_ITEM_SLOT_H = 36", aim_text)
        self.assertIn('source="mouse_slot"', aim_text)
        self.assertIn("setRuneItemArea_", aim_text)
        self.assertIn("Set item", aim_text)
        self.assertIn("captureScreenTargetArea_", aim_text)
        self.assertIn("captureRuneItemArea_", aim_text)
        self.assertIn("triggerScreenTargetHotkey_", aim_text)
        self.assertIn("applyScreenTargetHotkeyPayload_", aim_text)
        self.assertIn("Tecla 5", aim_text)
        self.assertIn("AppKit", aim_text)
        self.assertIn("MouseCaptureTap", aim_text)
        self.assertIn("hotkey_monitor_mode", aim_text)
        self.assertIn("Monitor hotkey:", aim_text)
        self.assertIn("Mouse->Item siembra slot fijo", aim_text)
        self.assertIn("Punto click item/runa:", aim_text)
        self.assertIn("Delay runa->target:", aim_text)
        self.assertIn("delayTargetMinus10_", aim_text)
        self.assertIn("delayTargetPlus10_", aim_text)

    def test_macro_native_launches_aim_standalone(self) -> None:
        source = Path(__file__).resolve().parents[1] / "macro_native.py"
        text = source.read_text(encoding="utf-8")
        self.assertIn("aim_standalone.py", text)
        self.assertIn("AIM externo", text)


if __name__ == "__main__":
    unittest.main()
