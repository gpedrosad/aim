"""Tests del historial persistente de AIM."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from aim_history import (
    LATEST_DEBUG_SUMMARY_PATH,
    append_event,
    append_status_payload,
    build_debug_summary,
    build_status_payload,
)
from aim_playbook import AIM_STEPS, AimCheckResult, AimSnapshot, AimStepResult
from aim_progress import AimWizardView
from aim_targeting_visual import AimTargetingVisual, AimTemplateMatch
from client_cam_creatures import VisibleCreatureTracker
from macro_config import ATTACK_MODE_RUNE, AutoAttackSettings, TargetWindow


def _step_result(step_id: str, passed: bool) -> AimStepResult:
    step = next(s for s in AIM_STEPS if s.id == step_id)
    checks = [
        AimCheckResult(c.id, c.label, passed, "ok" if passed else "fail")
        for c in step.checklist
    ]
    return AimStepResult(step=step, checks=checks)


def _snapshot() -> AimSnapshot:
    tracker = VisibleCreatureTracker()
    tracker.set_self_pos(1200, 1280, 8)
    tracker.battle_target_id = 0x4001E0B4
    steps = []
    for step in AIM_STEPS:
        passed = step.id not in {"M3", "M5", "M6", "M7"}
        steps.append(_step_result(step.id, passed))
    return AimSnapshot(
        steps=steps,
        tracker=tracker,
        cam_live=True,
        cam_path="/tmp/test.cam",
        settings=AutoAttackSettings(mode=ATTACK_MODE_RUNE),
        target=TargetWindow(
            owner_name="wine",
            title="Ramonia",
            pid=1,
            x=50,
            y=100,
            width=900,
            height=700,
        ),
        map_click_label="Dwarf @ (564,512)",
        accessibility_ok=True,
        game_front=False,
        visual_targeting=AimTargetingVisual(
            screen_capture_ok=True,
            battle_bounds=(120, 140, 180, 260),
            battle_rows=4,
            targeted_row=1,
            target_point=(564.0, 512.0),
            title_match=AimTemplateMatch(
                template_name="battle_list.png",
                score=0.95,
                x=4,
                y=2,
                width=82,
                height=11,
            ),
            reason="Target visual detectado en fila 1",
        ),
    )


class AimHistoryTests(unittest.TestCase):
    def test_build_status_payload_includes_visual_and_failures(self) -> None:
        snapshot = _snapshot()
        wizard = AimWizardView(
            current_step_id="M3",
            current_passed=False,
            next_step_id=None,
            blocking_reason="map_center sin calibrar",
            next_action="Calibrar mapa",
            all_core_passed=False,
            progress_pct=62,
            step_statuses={sr.step.id: sr.passed for sr in snapshot.steps},
        )

        payload = build_status_payload(
            snapshot,
            wizard=wizard,
            selected_step_id="M3",
            refresh_reason="timer",
            refresh_seq=7,
        )

        self.assertEqual(payload["selected_step_id"], "M3")
        self.assertEqual(payload["refresh_reason"], "timer")
        self.assertEqual(payload["refresh_seq"], 7)
        self.assertEqual(payload["wizard"]["current_step_id"], "M3")
        self.assertTrue(payload["visual"]["target_visible"])
        self.assertEqual(payload["visual"]["template_label"], "battle_list.png (0.95)")
        self.assertFalse(payload["step_statuses"]["M3"])
        self.assertIn("M3", payload["failed_checks"])
        self.assertEqual(payload["selected_step_failed_checks"], payload["failed_checks"]["M3"])

    def test_append_status_payload_writes_jsonl_and_latest_files(self) -> None:
        snapshot = _snapshot()
        payload = build_status_payload(snapshot, selected_step_id="V0", refresh_reason="manual", refresh_seq=1)

        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            path = append_status_payload(payload, base_dir=base_dir, report_text="AIM report body")

            self.assertTrue(path.is_file())
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            row = json.loads(lines[0])
            self.assertEqual(row["selected_step_id"], "V0")
            self.assertTrue((base_dir / "latest-status.json").is_file())
            self.assertEqual((base_dir / "latest-report.txt").read_text(encoding="utf-8"), "AIM report body")
            summary = (base_dir / LATEST_DEBUG_SUMMARY_PATH.name).read_text(encoding="utf-8")
            self.assertIn("AIM Standalone Debug Summary", summary)
            self.assertIn("M3: map_center_x/y configurados -> fail", summary)

    def test_append_event_writes_hourly_event_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp)
            path = append_event(
                "visual_change",
                "Target visual detectado en fila 1",
                base_dir=base_dir,
                target_visible=True,
            )

            self.assertTrue(path.is_file())
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            row = json.loads(lines[0])
            self.assertEqual(row["event_type"], "visual_change")
            self.assertTrue(row["target_visible"])

    def test_build_debug_summary_prefers_screen_target_flow_when_present(self) -> None:
        snapshot = _snapshot()
        payload = build_status_payload(snapshot, selected_step_id="V0", refresh_reason="manual", refresh_seq=1)
        payload["screen_target_flow"] = {
            "ready": False,
            "required_passed": 4,
            "required_total": 6,
            "blocking_key": "screen_target_area",
            "blocking_label": "Zona target configurada",
            "blocking_detail": "Definí la zona target con overlay o Mouse->Target",
            "next_action": "Definí la zona target con overlay o Mouse->Target",
            "checks": [
                {
                    "key": "target_window",
                    "label": "Ventana objetivo válida",
                    "passed": True,
                    "detail": "wine - Ramonia (900x700)",
                    "required": True,
                },
                {
                    "key": "screen_target_area",
                    "label": "Zona target configurada",
                    "passed": False,
                    "detail": "Definí la zona target con overlay o Mouse->Target",
                    "required": True,
                },
            ],
            "failed_checks": [
                {
                    "check_id": "screen_target_area",
                    "label": "Zona target configurada",
                    "detail": "Definí la zona target con overlay o Mouse->Target",
                    "required": True,
                }
            ],
            "last_action": "Juego no al frente",
            "visual": {
                "screen_capture_ok": True,
                "target_visible": False,
                "reason": "No se detectó marco rojo del target",
                "detection_source": "color",
                "area_bounds": [300, 200, 340, 280],
                "target_bounds": None,
                "target_point": None,
                "debug_capture_path": "/tmp/latest-screen-target-candidate.png",
            },
        }
        payload["visual"] = dict(payload["screen_target_flow"]["visual"])

        summary = build_debug_summary(payload, report_text="AIM report body")

        self.assertIn("Estado flujo pantalla: PENDIENTE", summary)
        self.assertIn("Zona target configurada -> Definí la zona target con overlay o Mouse->Target", summary)
        self.assertIn("Target rojo visible: no", summary)
        self.assertNotIn("Battle detectado", summary)


if __name__ == "__main__":
    unittest.main()
