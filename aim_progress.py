"""Progreso del wizard AIM — avance automático con mínima acción del usuario."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

from aim_playbook import AIM_STEPS, AimSnapshot, AimStepResult, evaluate_aim_status
from macro_config import (
    ATTACK_MODE_RUNE,
    AutoAttackSettings,
    load_auto_attack_settings,
    load_target_window,
    save_auto_attack_settings,
)

CORE_STEP_IDS: tuple[str, ...] = ("V0", "M0", "M1", "M2", "M3", "M4", "M5", "M6")
OPTIONAL_STEP_IDS: tuple[str, ...] = ("M7",)
ALL_STEP_IDS: tuple[str, ...] = CORE_STEP_IDS + OPTIONAL_STEP_IDS
RUNE_CORE_STEP_IDS: tuple[str, ...] = ("V0", "M0", "M1", "M2", "M3", "M4")

PROGRESS_PATH = Path(__file__).resolve().parent / "aim_progress.json"


@dataclass
class AimProgressState:
    current_step_id: str = "V0"
    last_passed_step_id: str | None = None
    m5_probe_ok: bool = False
    updated_at: str = ""

    @staticmethod
    def default() -> AimProgressState:
        return AimProgressState(updated_at=_now_iso())


@dataclass
class AimWizardView:
    current_step_id: str
    current_passed: bool
    next_step_id: str | None
    blocking_reason: str
    next_action: str
    all_core_passed: bool
    progress_pct: int
    step_statuses: dict[str, bool] = field(default_factory=dict)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load_progress() -> AimProgressState:
    if not PROGRESS_PATH.is_file():
        return AimProgressState.default()
    try:
        raw = json.loads(PROGRESS_PATH.read_text(encoding="utf-8"))
        step_id = str(raw.get("current_step_id", "V0") or "V0")
        if step_id not in ALL_STEP_IDS:
            step_id = "V0"
        last = raw.get("last_passed_step_id")
        last_passed = str(last) if last in ALL_STEP_IDS else None
        return AimProgressState(
            current_step_id=step_id,
            last_passed_step_id=last_passed,
            m5_probe_ok=bool(raw.get("m5_probe_ok", False)),
            updated_at=str(raw.get("updated_at", "") or _now_iso()),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return AimProgressState.default()


def save_progress(state: AimProgressState) -> None:
    state.updated_at = _now_iso()
    PROGRESS_PATH.write_text(
        json.dumps(asdict(state), indent=2),
        encoding="utf-8",
    )


def step_result(snapshot: AimSnapshot, step_id: str) -> AimStepResult | None:
    for sr in snapshot.steps:
        if sr.step.id == step_id:
            return sr
    return None


def step_passed(snapshot: AimSnapshot, step_id: str, *, state: AimProgressState | None = None) -> bool:
    if step_id == "M5" and state is not None and state.m5_probe_ok:
        return True
    sr = step_result(snapshot, step_id)
    return sr.passed if sr is not None else False


def mark_m5_probe_ok(*, ok: bool = True) -> None:
    state = load_progress()
    state.m5_probe_ok = ok
    save_progress(state)


def _ordered_step_ids(*, include_optional: bool) -> tuple[str, ...]:
    if include_optional:
        return ALL_STEP_IDS
    return CORE_STEP_IDS


def first_blocking_step(
    snapshot: AimSnapshot,
    *,
    include_optional: bool = False,
    state: AimProgressState | None = None,
) -> str | None:
    for step_id in _ordered_step_ids(include_optional=include_optional):
        if not step_passed(snapshot, step_id, state=state):
            return step_id
    return None


def can_advance_from(snapshot: AimSnapshot, from_step_id: str) -> tuple[bool, str]:
    sr = step_result(snapshot, from_step_id)
    if sr is None:
        return False, f"Paso desconocido: {from_step_id}"
    if sr.passed:
        return True, "Todos los checks del paso pasaron"
    failed = [c for c in sr.checks if not c.passed]
    if not failed:
        return False, "Sin checks evaluados"
    detail = failed[0].detail or failed[0].label
    return False, detail


def next_step_id(step_id: str) -> str | None:
    ids = list(ALL_STEP_IDS)
    try:
        idx = ids.index(step_id)
    except ValueError:
        return None
    if idx + 1 >= len(ids):
        return None
    return ids[idx + 1]


def _core_passed(snapshot: AimSnapshot) -> bool:
    return all(step_passed(snapshot, sid) for sid in RUNE_CORE_STEP_IDS)


def compute_wizard(snapshot: AimSnapshot, state: AimProgressState) -> AimWizardView:
    step_statuses = {
        sr.step.id: step_passed(snapshot, sr.step.id, state=state) for sr in snapshot.steps
    }
    blocking = first_blocking_step(snapshot, include_optional=False, state=state)
    current = blocking or state.current_step_id
    if current not in ALL_STEP_IDS:
        current = "V0"
    current_passed = step_passed(snapshot, current, state=state)
    nxt = next_step_id(current) if current_passed else None
    step = next((s for s in AIM_STEPS if s.id == (blocking or current)), None)
    if blocking:
        sr = step_result(snapshot, blocking)
        if blocking == "M5" and not state.m5_probe_ok:
            blocking_reason = "Falta probe runa — botón «Probar runa» en pestaña Progreso"
        elif sr is not None:
            failed = [c for c in sr.checks if not c.passed]
            blocking_reason = failed[0].detail if failed else sr.step.if_fail
        else:
            blocking_reason = "Paso bloqueante sin evaluar"
    elif not _core_passed(snapshot):
        blocking_reason = "Completá los pasos núcleo V0–M4"
    else:
        blocking_reason = "Núcleo listo — seguí con M5/M6 si querés"

    next_action = step.test_how if step else "Completá el paso actual."

    core_done = sum(1 for sid in CORE_STEP_IDS if step_statuses.get(sid))
    progress_pct = int(round(100.0 * core_done / len(CORE_STEP_IDS)))

    return AimWizardView(
        current_step_id=current,
        current_passed=current_passed,
        next_step_id=nxt,
        blocking_reason=blocking_reason,
        next_action=next_action,
        all_core_passed=_core_passed(snapshot),
        progress_pct=progress_pct,
        step_statuses=step_statuses,
    )


@dataclass
class WizardNavigationDecision:
    """Qué paso seleccionar tras evaluar el wizard (sin Tk)."""

    focus_step_id: str | None = None
    advance_to_step_id: str | None = None
    mark_last_passed: str | None = None


def decide_wizard_navigation(
    *,
    selected_step_id: str,
    prev_step_passed: dict[str, bool],
    auto_follow: bool,
    snapshot: AimSnapshot,
    state: AimProgressState,
    wizard: AimWizardView,
    manual_select_at: float,
    now: float,
    manual_select_grace_s: float = 10.0,
) -> WizardNavigationDecision:
    """Auto-avance y foco en el primer paso bloqueante (lógica de aim_window._apply_wizard)."""
    decision = WizardNavigationDecision()
    now_passed = step_passed(snapshot, selected_step_id, state=state)
    was_passed = prev_step_passed.get(selected_step_id, False)
    if auto_follow and now_passed and not was_passed:
        decision.mark_last_passed = selected_step_id
        nxt = wizard.next_step_id or next_step_id(selected_step_id)
        if nxt:
            decision.advance_to_step_id = nxt
    if now - manual_select_at >= manual_select_grace_s:
        focus_id = first_blocking_step(snapshot, state=state) or wizard.current_step_id
        if focus_id and focus_id != selected_step_id:
            decision.focus_step_id = focus_id
    return decision


def try_auto_fix(step_id: str) -> tuple[bool, str]:
    if step_id == "M4":
        settings = load_auto_attack_settings()
        if settings.mode == ATTACK_MODE_RUNE:
            return True, f"Modo ya es {ATTACK_MODE_RUNE}"
        settings.mode = ATTACK_MODE_RUNE
        save_auto_attack_settings(settings)
        return True, f"Modo cambiado a {ATTACK_MODE_RUNE}"
    if step_id == "M6":
        return False, "Activá auto ataque manualmente en el macro (no se puede forzar)"
    step = next((s for s in AIM_STEPS if s.id == step_id), None)
    hint = step.if_fail if step else "Sin auto-fix para este paso"
    return False, hint


def run_step_self_test(
    step_id: str,
    snapshot: AimSnapshot,
    *,
    state: AimProgressState | None = None,
) -> tuple[bool, str]:
    if step_id == "M5" and state is not None and state.m5_probe_ok:
        return True, "M5 OK — probe runa registrado"
    sr = step_result(snapshot, step_id)
    if sr is None:
        return False, f"Paso {step_id} no encontrado"
    if step_passed(snapshot, step_id, state=state):
        return True, f"{step_id} OK — {len(sr.checks)} checks verdes"
    failed = [c for c in sr.checks if not c.passed]
    parts = [f"{c.label}: {c.detail}" for c in failed[:3]]
    return False, "; ".join(parts)


def probe_rune_attack() -> tuple[bool, str]:
    """Un tick de runa target; marca M5 si no fue skipped."""
    settings = load_auto_attack_settings()
    target = load_target_window()
    if not target.is_valid():
        return False, "M1 pendiente: elegí ventana del juego en macro_config.json"
    snapshot = evaluate_aim_status()
    blocking = first_blocking_step(snapshot, state=load_progress())
    if blocking and blocking not in ("M5", "M6"):
        ok, msg = can_advance_from(snapshot, blocking)
        return False, f"Bloqueo {blocking}: {msg}"
    if snapshot.tracker is None:
        return False, "M0 pendiente: sin tracker .cam"
    rune_settings = replace(settings, mode=ATTACK_MODE_RUNE)
    try:
        from battle_auto_attack import perform_auto_attack
    except ImportError as exc:
        return False, f"No se pudo importar battle_auto_attack: {exc}"
    result = perform_auto_attack(
        target=target,
        tracker=snapshot.tracker,
        settings=rune_settings,
    )
    if result.skipped:
        return False, result.reason
    mark_m5_probe_ok(ok=True)
    return True, result.reason


def format_wizard_report(view: AimWizardView) -> str:
    lines = [
        "AIM — Progreso wizard",
        "═" * 40,
        f"Paso actual: {view.current_step_id} ({'OK' if view.current_passed else 'pendiente'})",
        f"Progreso núcleo: {view.progress_pct}%",
        f"Bloqueo: {view.blocking_reason}",
        f"Siguiente acción: {view.next_action}",
        f"Núcleo V0–M4: {'SÍ' if view.all_core_passed else 'NO'}",
    ]
    if view.next_step_id:
        lines.append(f"Siguiente: {view.next_step_id}")
    lines.append("")
    lines.append("Estado por paso:")
    for sid in ALL_STEP_IDS:
        mark = "✓" if view.step_statuses.get(sid) else "○"
        opt = " (opt.)" if sid in OPTIONAL_STEP_IDS else ""
        lines.append(f"  {mark} {sid}{opt}")
    return "\n".join(lines)


__all__ = [
    "ALL_STEP_IDS",
    "CORE_STEP_IDS",
    "OPTIONAL_STEP_IDS",
    "AimProgressState",
    "AimWizardView",
    "WizardNavigationDecision",
    "can_advance_from",
    "compute_wizard",
    "decide_wizard_navigation",
    "evaluate_aim_status",
    "first_blocking_step",
    "format_wizard_report",
    "load_progress",
    "mark_m5_probe_ok",
    "probe_rune_attack",
    "run_step_self_test",
    "save_progress",
    "step_passed",
    "step_result",
    "try_auto_fix",
]
