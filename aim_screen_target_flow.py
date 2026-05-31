"""Resumen mínimo del flujo screen target + item/runa.

Este helper mantiene separada la lógica de readiness/debug de la UI AppKit
para que sea fácil de probar y de leer.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScreenTargetFlowCheck:
    key: str
    label: str
    passed: bool
    detail: str
    required: bool = True


def build_screen_target_flow_checks(
    *,
    target_valid: bool,
    target_detail: str,
    screen_capture_ok: bool,
    screen_capture_detail: str,
    accessibility_ok: bool,
    accessibility_detail: str,
    game_front: bool,
    game_front_detail: str,
    screen_target_area_ready: bool,
    screen_target_area_detail: str,
    rune_item_area_ready: bool,
    rune_item_area_detail: str,
    visual_target_ready: bool,
    visual_target_detail: str,
    cam_fallback_ready: bool,
    cam_fallback_detail: str,
) -> list[ScreenTargetFlowCheck]:
    return [
        ScreenTargetFlowCheck(
            key="target_window",
            label="Ventana objetivo válida",
            passed=target_valid,
            detail=target_detail,
            required=True,
        ),
        ScreenTargetFlowCheck(
            key="screen_capture",
            label="Screen Capture disponible",
            passed=screen_capture_ok,
            detail=screen_capture_detail,
            required=True,
        ),
        ScreenTargetFlowCheck(
            key="accessibility",
            label="Accesibilidad disponible",
            passed=accessibility_ok,
            detail=accessibility_detail,
            required=True,
        ),
        ScreenTargetFlowCheck(
            key="game_front",
            label="Juego al frente",
            passed=game_front,
            detail=game_front_detail,
            required=True,
        ),
        ScreenTargetFlowCheck(
            key="screen_target_area",
            label="Zona target configurada",
            passed=screen_target_area_ready,
            detail=screen_target_area_detail,
            required=True,
        ),
        ScreenTargetFlowCheck(
            key="rune_item_area",
            label="Zona item/runa configurada",
            passed=rune_item_area_ready,
            detail=rune_item_area_detail,
            required=True,
        ),
        ScreenTargetFlowCheck(
            key="visual_target",
            label="Target rojo visible",
            passed=visual_target_ready,
            detail=visual_target_detail,
            required=False,
        ),
        ScreenTargetFlowCheck(
            key="cam_fallback",
            label="Fallback .cam disponible",
            passed=cam_fallback_ready,
            detail=cam_fallback_detail,
            required=False,
        ),
    ]


def required_ready(checks: list[ScreenTargetFlowCheck]) -> bool:
    return all(check.passed for check in checks if check.required)


def first_missing_required(
    checks: list[ScreenTargetFlowCheck],
) -> ScreenTargetFlowCheck | None:
    for check in checks:
        if check.required and not check.passed:
            return check
    return None


def required_progress(checks: list[ScreenTargetFlowCheck]) -> tuple[int, int]:
    required = [check for check in checks if check.required]
    passed = [check for check in required if check.passed]
    return len(passed), len(required)


__all__ = [
    "ScreenTargetFlowCheck",
    "build_screen_target_flow_checks",
    "first_missing_required",
    "required_progress",
    "required_ready",
]
