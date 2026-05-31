"""Historial persistente de AIM para depurar setup y detección visual."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from threading import Lock

from inject_targets import resolve_attack_creature

HISTORY_DIR = Path(__file__).resolve().parent / "aim_history"
LATEST_STATUS_PATH = HISTORY_DIR / "latest-status.json"
LATEST_REPORT_PATH = HISTORY_DIR / "latest-report.txt"
LATEST_DEBUG_SUMMARY_PATH = HISTORY_DIR / "latest-debug-summary.md"
_LOCK = Lock()


def history_dir() -> Path:
    return HISTORY_DIR


def _iso_time(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _hour_slug(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().strftime("%Y-%m-%d-%H")


def _target_payload(target) -> dict[str, object]:
    return {
        "valid": bool(target.is_valid()),
        "label": target.label() if target.is_valid() else "Sin ventana fijada",
        "pid": int(target.pid or 0),
        "window_id": int(getattr(target, "window_id", 0) or 0),
        "owner_name": str(target.owner_name or ""),
        "title": str(target.title or ""),
        "bounds": {
            "x": int(target.x or 0),
            "y": int(target.y or 0),
            "width": int(target.width or 0),
            "height": int(target.height or 0),
        },
    }


def _settings_payload(settings) -> dict[str, object]:
    return {
        "mode": str(settings.mode),
        "enabled": bool(settings.enabled),
        "cooldown_ms": int(settings.cooldown_ms),
        "battle_area_enabled": bool(getattr(settings, "battle_area_enabled", False)),
        "battle_area_x": int(getattr(settings, "battle_area_x", 0) or 0),
        "battle_area_y": int(getattr(settings, "battle_area_y", 0) or 0),
        "battle_area_width": int(getattr(settings, "battle_area_width", 0) or 0),
        "battle_area_height": int(getattr(settings, "battle_area_height", 0) or 0),
        "screen_target_area_enabled": bool(getattr(settings, "screen_target_area_enabled", False)),
        "screen_target_area_x": int(getattr(settings, "screen_target_area_x", 0) or 0),
        "screen_target_area_y": int(getattr(settings, "screen_target_area_y", 0) or 0),
        "screen_target_area_width": int(getattr(settings, "screen_target_area_width", 0) or 0),
        "screen_target_area_height": int(getattr(settings, "screen_target_area_height", 0) or 0),
        "rune_item_area_enabled": bool(getattr(settings, "rune_item_area_enabled", False)),
        "rune_item_area_x": int(getattr(settings, "rune_item_area_x", 0) or 0),
        "rune_item_area_y": int(getattr(settings, "rune_item_area_y", 0) or 0),
        "rune_item_area_width": int(getattr(settings, "rune_item_area_width", 0) or 0),
        "rune_item_area_height": int(getattr(settings, "rune_item_area_height", 0) or 0),
        "map_center_x": int(settings.map_center_x),
        "map_center_y": int(settings.map_center_y),
        "tile_px": int(settings.tile_px),
        "rune_key_code": int(settings.rune_key_code),
        "rune_activate_delay_ms": int(settings.rune_activate_delay_ms),
        "screen_target_hotkey_code": int(getattr(settings, "screen_target_hotkey_code", 23) or 23),
        "screen_target_apply_delay_ms": int(getattr(settings, "screen_target_apply_delay_ms", 35) or 35),
        "rune_return_mouse": bool(settings.rune_return_mouse),
        "rune_players_only": bool(settings.rune_players_only),
        "rune_require_battle_target": bool(settings.rune_require_battle_target),
    }


def _visual_payload(visual) -> dict[str, object]:
    title_match = visual.title_match
    compact_match = visual.compact_match
    return {
        "screen_capture_ok": bool(visual.screen_capture_ok),
        "panel_detected": bool(visual.panel_detected),
        "target_visible": bool(visual.target_visible),
        "reason": str(visual.reason),
        "template_label": str(visual.template_label),
        "panel_detail": str(visual.panel_detail),
        "target_detail": str(visual.target_detail),
        "battle_bounds": list(visual.battle_bounds) if visual.battle_bounds is not None else None,
        "candidate_bounds": [list(bounds) for bounds in getattr(visual, "candidate_bounds", ())],
        "battle_rows": int(visual.battle_rows),
        "targeted_row": visual.targeted_row,
        "target_point": list(visual.target_point) if visual.target_point is not None else None,
        "debug_capture_path": str(visual.debug_capture_path) if visual.debug_capture_path else None,
        "title_match": (
            {
                "template_name": title_match.template_name,
                "score": round(float(title_match.score), 4),
                "x": int(title_match.x),
                "y": int(title_match.y),
                "width": int(title_match.width),
                "height": int(title_match.height),
            }
            if title_match is not None
            else None
        ),
        "compact_match": (
            {
                "template_name": compact_match.template_name,
                "score": round(float(compact_match.score), 4),
                "x": int(compact_match.x),
                "y": int(compact_match.y),
                "width": int(compact_match.width),
                "height": int(compact_match.height),
            }
            if compact_match is not None
            else None
        ),
    }


def _tracker_payload(tracker) -> dict[str, object] | None:
    if tracker is None:
        return None
    attack_creature = resolve_attack_creature(tracker)
    tracked_names = sorted(creature.name for creature in tracker.by_name.values())
    return {
        "self_pos": list(tracker.self_pos) if tracker.self_pos is not None else None,
        "battle_target_id": (
            f"0x{tracker.battle_target_id:08x}" if tracker.battle_target_id is not None else None
        ),
        "battle_ids_count": len(tracker.battle_ids),
        "tracked_names": tracked_names[:12],
        "tracked_names_count": len(tracked_names),
        "attack_creature": attack_creature.summary() if attack_creature is not None else None,
        "attack_creature_is_player": bool(attack_creature.is_player) if attack_creature is not None else None,
    }


def _step_status_payload(snapshot) -> tuple[dict[str, bool], dict[str, list[dict[str, str]]]]:
    statuses: dict[str, bool] = {}
    failed: dict[str, list[dict[str, str]]] = {}
    for sr in snapshot.steps:
        statuses[sr.step.id] = bool(sr.passed)
        if sr.passed:
            continue
        failed[sr.step.id] = [
            {
                "check_id": str(check.check_id),
                "label": str(check.label),
                "detail": str(check.detail),
            }
            for check in sr.checks
            if not check.passed
        ]
    return statuses, failed


def build_status_payload(
    snapshot,
    *,
    wizard=None,
    selected_step_id: str | None = None,
    refresh_reason: str = "",
    refresh_seq: int = 0,
    refresh_elapsed_ms: int | None = None,
    source: str = "aim_standalone",
    error: str | None = None,
) -> dict[str, object]:
    now_ts = time.time()
    statuses, failed_checks = _step_status_payload(snapshot)
    current_step_failed = failed_checks.get(selected_step_id or "", [])
    return {
        "record_type": "status",
        "ts": round(now_ts, 3),
        "at": _iso_time(now_ts),
        "source": source,
        "refresh_reason": refresh_reason,
        "refresh_seq": int(refresh_seq),
        "refresh_elapsed_ms": refresh_elapsed_ms,
        "error": error,
        "selected_step_id": selected_step_id,
        "ready_for_rune": bool(snapshot.ready_for_rune),
        "wizard": {
            "current_step_id": getattr(wizard, "current_step_id", None),
            "blocking_reason": getattr(wizard, "blocking_reason", ""),
            "next_action": getattr(wizard, "next_action", ""),
            "next_step_id": getattr(wizard, "next_step_id", None),
            "progress_pct": getattr(wizard, "progress_pct", 0),
            "all_core_passed": bool(getattr(wizard, "all_core_passed", False)),
        },
        "cam": {
            "live": bool(snapshot.cam_live),
            "path": snapshot.cam_path,
        },
        "target_window": _target_payload(snapshot.target),
        "visual": _visual_payload(snapshot.visual_targeting),
        "tracker": _tracker_payload(snapshot.tracker),
        "settings": _settings_payload(snapshot.settings),
        "map_click_label": str(snapshot.map_click_label),
        "accessibility_ok": bool(snapshot.accessibility_ok),
        "game_front": bool(snapshot.game_front),
        "step_statuses": statuses,
        "failed_checks": failed_checks,
        "selected_step_failed_checks": current_step_failed,
    }


def _value(payload: dict[str, object], key: str, default=None):
    value = payload.get(key, default)
    return value if value is not None else default


def _dict_value(payload: dict[str, object], key: str) -> dict[str, object]:
    value = payload.get(key)
    return value if isinstance(value, dict) else {}


def _path_line(label: str, value: object) -> str:
    text = str(value or "").strip()
    return f"- {label}: `{text}`" if text else f"- {label}: -"


def build_debug_summary(
    payload: dict[str, object],
    *,
    report_text: str | None = None,
    history_root: Path | None = None,
) -> str:
    """Resumen legible del último estado AIM para abrir y saber qué falta."""
    root = (history_root or HISTORY_DIR).resolve()
    flow = _dict_value(payload, "screen_target_flow")
    wizard = _dict_value(payload, "wizard")
    cam = _dict_value(payload, "cam")
    target_window = _dict_value(payload, "target_window")
    target_bounds = _dict_value(target_window, "bounds")
    visual = _dict_value(payload, "visual")
    settings = _dict_value(payload, "settings")
    tracker = _dict_value(payload, "tracker")
    hotkey_monitor = _dict_value(payload, "hotkey_monitor")
    failed_checks = _dict_value(payload, "failed_checks")
    step_statuses = _dict_value(payload, "step_statuses")
    current_step = str(_value(wizard, "current_step_id", _value(payload, "selected_step_id", "")) or "")
    blocking_reason = str(_value(wizard, "blocking_reason", "") or "")
    next_action = str(_value(wizard, "next_action", "") or "")
    ready = bool(_value(payload, "ready_for_rune", False))

    if flow:
        checks = flow.get("checks")
        check_rows = [row for row in checks if isinstance(row, dict)] if isinstance(checks, list) else []
        failed_rows = [row for row in check_rows if not bool(row.get("passed"))]
        required_rows = [row for row in failed_rows if bool(row.get("required", False))]
        blocking_label = str(flow.get("blocking_label", "") or "")
        blocking_detail = str(flow.get("blocking_detail", "") or "")
        visual = _dict_value(flow, "visual") or visual
        lines = [
            "# AIM Standalone Debug Summary",
            "",
            f"- Generado: {_value(payload, 'at', 'sin fecha')}",
            f"- Refresh: {_value(payload, 'refresh_reason', '-')} #{_value(payload, 'refresh_seq', 0)}",
            f"- Estado flujo pantalla: {'LISTO' if bool(flow.get('ready')) else 'PENDIENTE'}",
            f"- Bloqueo actual: {blocking_label or '-'} - {blocking_detail or '-'}",
            f"- Siguiente accion: {flow.get('next_action', '-') or '-'}",
            f"- Ultima accion: {flow.get('last_action', '-') or '-'}",
            "",
            "## Lo Mas Importante Faltante",
        ]
        for row in required_rows or failed_rows:
            lines.append(f"- {row.get('label', row.get('key', 'check'))} -> {row.get('detail', '-')}")
        if not (required_rows or failed_rows):
            lines.append("- No hay checks faltantes en el ultimo payload.")

        lines.extend(["", "## Checklist En Vivo"])
        for row in check_rows:
            mark = "OK" if bool(row.get("passed")) else "PENDIENTE"
            suffix = " (opcional)" if not bool(row.get("required", False)) else ""
            lines.append(f"- {row.get('label', row.get('key', 'check'))}: {mark}{suffix}")

        lines.extend(
            [
                "",
                "## Evidencia Visual",
                f"- Screen Capture: {'OK' if visual.get('screen_capture_ok') else 'PENDIENTE'}",
                f"- Target rojo visible: {'si' if visual.get('target_visible') else 'no'}",
                f"- Motivo visual: {visual.get('reason', '-')}",
                f"- Fuente visual: {visual.get('detection_source', '-')}",
                f"- Area analizada: {visual.get('area_bounds') or '-'}",
                f"- Marco detectado: {visual.get('target_bounds') or '-'}",
                f"- Punto target: {visual.get('target_point') or '-'}",
                _path_line("Captura analisis target", visual.get("debug_capture_path")),
                "",
                "## Juego Y Permisos",
                f"- Ventana: {target_window.get('label', '-')}",
                (
                    f"- Bounds ventana: {target_bounds.get('width', 0)}x{target_bounds.get('height', 0)} "
                    f"@ ({target_bounds.get('x', 0)}, {target_bounds.get('y', 0)})"
                ),
                f"- Juego al frente: {'si' if payload.get('game_front') else 'no'}",
                f"- Accesibilidad: {'OK' if payload.get('accessibility_ok') else 'PENDIENTE'}",
                f"- Hotkey monitor: {hotkey_monitor.get('mode', '-') or '-'}",
                f"- Hotkey detalle: {hotkey_monitor.get('detail', '-') or '-'}",
                "",
                "## Fallback .cam",
                f"- CAM live: {'si' if cam.get('live') else 'no'}",
                _path_line("CAM path", cam.get("path")),
                f"- Self pos: {tracker.get('self_pos') or '-'}",
                f"- Attack creature: {tracker.get('attack_creature') or '-'}",
                f"- Clic fallback: {payload.get('map_click_label') or '-'}",
                "",
                "## Config AIM",
                f"- Mode: {settings.get('mode', '-')}",
                f"- Auto ataque: {'ON' if settings.get('enabled') else 'OFF'}",
                f"- Mapa: centro ({settings.get('map_center_x', 0)}, {settings.get('map_center_y', 0)}) tile={settings.get('tile_px', 0)}",
                f"- Target area: {'ON' if settings.get('screen_target_area_enabled') else 'OFF'} "
                f"({settings.get('screen_target_area_x', 0)}, {settings.get('screen_target_area_y', 0)}, "
                f"{settings.get('screen_target_area_width', 0)}x{settings.get('screen_target_area_height', 0)})",
                f"- Item/runa area: {'ON' if settings.get('rune_item_area_enabled') else 'OFF'} "
                f"({settings.get('rune_item_area_x', 0)}, {settings.get('rune_item_area_y', 0)}, "
                f"{settings.get('rune_item_area_width', 0)}x{settings.get('rune_item_area_height', 0)})",
                "",
                "## Archivos Para Leer",
                _path_line("Resumen", root / LATEST_DEBUG_SUMMARY_PATH.name),
                _path_line("Reporte visible", root / LATEST_REPORT_PATH.name),
                _path_line("Estado JSON", root / LATEST_STATUS_PATH.name),
                _path_line("Historial", root),
                _path_line("Log app", Path(__file__).resolve().with_name("aim_standalone.log")),
            ]
        )
        if report_text:
            preview = "\n".join(report_text.splitlines()[:40])
            lines.extend(["", "## Preview Del Reporte Visible", "```text", preview, "```"])
        return "\n".join(lines).rstrip() + "\n"

    lines = [
        "# AIM Standalone Debug Summary",
        "",
        f"- Generado: {_value(payload, 'at', 'sin fecha')}",
        f"- Refresh: {_value(payload, 'refresh_reason', '-')} #{_value(payload, 'refresh_seq', 0)}",
        f"- Estado core V0-M4: {'LISTO' if ready else 'PENDIENTE'}",
        f"- Bloqueo actual: {current_step or '-'} - {blocking_reason or '-'}",
        f"- Siguiente accion: {next_action or '-'}",
        "",
        "## Lo Mas Importante Faltante",
    ]

    current_failed = failed_checks.get(current_step) if current_step else None
    if isinstance(current_failed, list) and current_failed:
        for item in current_failed:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label", item.get("check_id", "check")))
            detail = str(item.get("detail", "-"))
            lines.append(f"- {current_step}: {label} -> {detail}")
    elif failed_checks:
        for step_id, items in failed_checks.items():
            if not isinstance(items, list):
                continue
            first = next((item for item in items if isinstance(item, dict)), None)
            if first is None:
                continue
            lines.append(f"- {step_id}: {first.get('label', 'check')} -> {first.get('detail', '-')}")
    else:
        lines.append("- No hay checks fallando en el ultimo payload.")

    lines.extend(
        [
            "",
            "## Estado Por Paso",
        ]
    )
    for step_id in ("V0", "M0", "M1", "M2", "M3", "M4", "M5", "M6", "M7"):
        if step_id in step_statuses:
            mark = "OK" if bool(step_statuses.get(step_id)) else "PENDIENTE"
            lines.append(f"- {step_id}: {mark}")

    lines.extend(
        [
            "",
            "## Evidencia Visual",
            f"- Screen Capture: {'OK' if visual.get('screen_capture_ok') else 'PENDIENTE'}",
            f"- Battle detectado: {'si' if visual.get('panel_detected') else 'no'}",
            f"- Target visible: {'si' if visual.get('target_visible') else 'no'}",
            f"- Motivo visual: {visual.get('reason', '-')}",
            f"- Plantilla: {visual.get('template_label', '-')}",
            f"- Battle bounds: {visual.get('battle_bounds') or '-'}",
            f"- Candidatos: {len(visual.get('candidate_bounds') or [])}",
            _path_line("Captura analisis Battle", visual.get("debug_capture_path")),
            "",
            "## Juego Y Permisos",
            f"- Ventana: {target_window.get('label', '-')}",
            (
                f"- Bounds ventana: {target_bounds.get('width', 0)}x{target_bounds.get('height', 0)} "
                f"@ ({target_bounds.get('x', 0)}, {target_bounds.get('y', 0)})"
            ),
            f"- Juego al frente: {'si' if payload.get('game_front') else 'no'}",
            f"- Accesibilidad: {'OK' if payload.get('accessibility_ok') else 'PENDIENTE'}",
            "",
            "## CAM Y Target",
            f"- CAM live: {'si' if cam.get('live') else 'no'}",
            _path_line("CAM path", cam.get("path")),
            f"- Self pos: {tracker.get('self_pos') or '-'}",
            f"- Battle target id: {tracker.get('battle_target_id') or '-'}",
            f"- Attack creature: {tracker.get('attack_creature') or '-'}",
            f"- Clic objetivo: {payload.get('map_click_label') or '-'}",
            "",
            "## Config AIM",
            f"- Mode: {settings.get('mode', '-')}",
            f"- Auto ataque: {'ON' if settings.get('enabled') else 'OFF'}",
            f"- Mapa: centro ({settings.get('map_center_x', 0)}, {settings.get('map_center_y', 0)}) tile={settings.get('tile_px', 0)}",
            f"- Battle area: {'ON' if settings.get('battle_area_enabled') else 'OFF'} "
            f"({settings.get('battle_area_x', 0)}, {settings.get('battle_area_y', 0)}, "
            f"{settings.get('battle_area_width', 0)}x{settings.get('battle_area_height', 0)})",
            f"- Target area: {'ON' if settings.get('screen_target_area_enabled') else 'OFF'} "
            f"({settings.get('screen_target_area_x', 0)}, {settings.get('screen_target_area_y', 0)}, "
            f"{settings.get('screen_target_area_width', 0)}x{settings.get('screen_target_area_height', 0)})",
            f"- Item/runa area: {'ON' if settings.get('rune_item_area_enabled') else 'OFF'} "
            f"({settings.get('rune_item_area_x', 0)}, {settings.get('rune_item_area_y', 0)}, "
            f"{settings.get('rune_item_area_width', 0)}x{settings.get('rune_item_area_height', 0)})",
            "",
            "## Archivos Para Leer",
            _path_line("Resumen", root / LATEST_DEBUG_SUMMARY_PATH.name),
            _path_line("Reporte visible", root / LATEST_REPORT_PATH.name),
            _path_line("Estado JSON", root / LATEST_STATUS_PATH.name),
            _path_line("Historial", root),
            _path_line("Log app", Path(__file__).resolve().with_name("aim_standalone.log")),
        ]
    )

    if report_text:
        preview = "\n".join(report_text.splitlines()[:40])
        lines.extend(["", "## Preview Del Reporte Visible", "```text", preview, "```"])

    return "\n".join(lines).rstrip() + "\n"


def _append_jsonl(kind: str, payload: dict[str, object], *, base_dir: Path | None = None) -> Path:
    ts = float(payload.get("ts") or time.time())
    root = (base_dir or HISTORY_DIR).resolve()
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{kind}-{_hour_slug(ts)}.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
    return path


def append_status_payload(
    payload: dict[str, object],
    *,
    base_dir: Path | None = None,
    report_text: str | None = None,
) -> Path:
    root = (base_dir or HISTORY_DIR).resolve()
    with _LOCK:
        path = _append_jsonl("status", payload, base_dir=root)
        root.mkdir(parents=True, exist_ok=True)
        (root / LATEST_STATUS_PATH.name).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        if report_text is not None:
            (root / LATEST_REPORT_PATH.name).write_text(report_text, encoding="utf-8")
        (root / LATEST_DEBUG_SUMMARY_PATH.name).write_text(
            build_debug_summary(payload, report_text=report_text, history_root=root),
            encoding="utf-8",
        )
    return path


def append_event(
    event_type: str,
    message: str,
    *,
    source: str = "aim_standalone",
    base_dir: Path | None = None,
    **extra: object,
) -> Path:
    now_ts = time.time()
    payload: dict[str, object] = {
        "record_type": "event",
        "ts": round(now_ts, 3),
        "at": _iso_time(now_ts),
        "source": source,
        "event_type": str(event_type),
        "message": str(message),
    }
    payload.update(extra)
    with _LOCK:
        return _append_jsonl("events", payload, base_dir=base_dir)


__all__ = [
    "HISTORY_DIR",
    "LATEST_REPORT_PATH",
    "LATEST_STATUS_PATH",
    "append_event",
    "append_status_payload",
    "build_status_payload",
    "history_dir",
]
