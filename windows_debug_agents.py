"""Agentes de debug/calibración — informe completo para la app (botón Logs)."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from windows_calibrate_check import CalibrationAudit, _latest_cam, read_hook_state, _run_diagnose, run_audit
from windows_inject_service import (
    MACRO,
    ROOT,
    TOOLS,
    hook_state_ready,
    resolve_frida,
    resolve_records,
)

# Cómo DEBE verse la calibración cuando está correcta (referencia para el operador).
CALIBRATION_SPEC = """
═══ ESPECIFICACIÓN CALIBRACIÓN (A4) — cómo tiene que quedar ═══

Archivo: records/inject_hook_state.json

  protocol     →  string "0xXXXXXXXX" (NO null, NO "0x0")
  bufferOffset →  número entero, típico 8 (OTClient PE32)
  writePosOffset →  típico 20
  headerSize   →  típico 2
  injectCount  →  sube tras cada INJECT ok (0 al inicio está bien)
  ts           →  unix timestamp reciente

Log Frida esperado (en orden):
  1. [ramonia-inject] module ramonia_gl.exe base=0x400000 ...
  2. [ramonia-inject] hook Protocol::send @ ...
  3. [ramonia-inject] primer send opcode=0x1e ...  (ping) u otro saliente
  4. [ramonia-inject] Protocol* capturado (auto) — inject listo
  5. [ramonia-inject] calibrado bufferOffset=8 (default validado)
     — o: calibrado bufferOffset=N (escaneo opcode 0x1E/0xC0/0xA1)

Si protocol sigue null tras 30 s:
  → Movel UN paso en el juego (genera Protocol::send)
  → O esperá ping (~30 s)
  → Si reiniciaste el juego: borrá inject_hook_state.json y recalibrá

Si INJECT falla pero protocol OK:
  → bufferOffset incorrecto — borrar hook_state y un paso en juego
  → O exe nuevo — actualizar tools/ramonia_hook_addrs.json (agente A10)
"""


@dataclass(frozen=True)
class AgentSpec:
    agent_id: str
    title: str
    ok_criteria: str
    fail_action: str


CALIBRATION_AGENT_SPECS: tuple[AgentSpec, ...] = (
    AgentSpec(
        "A4a",
        "Hook Frida enganchado",
        "Log: 'hook Protocol::send @ 0x...' sin ERROR",
        "Repetir A3 — admin, antivirus, juego abierto",
    ),
    AgentSpec(
        "A4b",
        "Protocol* capturado",
        "inject_hook_state.json → protocol: \"0x........\"",
        "Mover 1 paso en juego; esperar ping 0x1E",
    ),
    AgentSpec(
        "A4c",
        "bufferOffset válido",
        "bufferOffset: 8 (o escaneo confirmado en log)",
        "Borrar hook_state; movimiento en juego",
    ),
    AgentSpec(
        "A4d",
        "Primer inject",
        "Log: 'INJECT ok #1 → c0...' tras worker + mob visible",
        "Ver A5 cid=; ver A2 CAM live",
    ),
)


def _format_agent_specs() -> list[str]:
    lines = ["── Agentes de calibración (A4*) ──", ""]
    for spec in CALIBRATION_AGENT_SPECS:
        lines.append(f"  [{spec.agent_id}] {spec.title}")
        lines.append(f"       OK si: {spec.ok_criteria}")
        lines.append(f"       Si FAIL: {spec.fail_action}")
        lines.append("")
    return lines


def _evaluate_a4_subagents(records: Path, hook_state: dict | None, frida_log: list[str]) -> list[tuple[str, bool, str]]:
    log_text = "\n".join(frida_log).lower()
    results: list[tuple[str, bool, str]] = []

    hook_ok = "hook protocol::send" in log_text or hook_state_ready(records)
    results.append(
        (
            "A4a",
            hook_ok,
            "Hook activo (log o state)" if hook_ok else "Sin hook en log — iniciá Calibrar y atacar",
        )
    )

    protocol = hook_state.get("protocol") if hook_state else None
    protocol_ok = hook_state_ready(records)
    results.append(
        (
            "A4b",
            protocol_ok,
            f"protocol={protocol}" if protocol_ok else f"protocol={protocol or 'null'} — movel un paso",
        )
    )

    buf = hook_state.get("bufferOffset") if hook_state else None
    buf_ok = buf is not None and int(buf) >= 0
    results.append(
        (
            "A4c",
            buf_ok,
            f"bufferOffset={buf}" if buf_ok else "bufferOffset ausente — default 8 al primer send",
        )
    )

    inject_ok = "inject ok" in log_text or (
        hook_state is not None and int(hook_state.get("injectCount") or 0) > 0
    )
    results.append(
        (
            "A4d",
            inject_ok,
            f"injectCount={hook_state.get('injectCount') if hook_state else 0}"
            if inject_ok
            else "Aún no hubo INJECT ok — necesitás mob + Frida listo",
        )
    )
    return results


def _service_snapshot(service) -> list[str]:
    if service is None:
        return ["Servicio: —"]
    st = service.status
    lines = [
        "── Estado servicio (runtime) ──",
        f"  state={st.state.value}",
        f"  message={st.message}",
        f"  pid={st.pid}",
        f"  attack_count={st.attack_count}",
        f"  hook_ready={st.hook_ready}",
        f"  records={service._records}",
    ]
    return lines


def _files_snapshot(records: Path) -> list[str]:
    lines = ["── Archivos records/ ──"]
    for name in (
        "inject_hook_state.json",
        "inject_pending.hex",
        "inject_queue.jsonl",
        "inject_calibrate.log",
    ):
        path = records / name
        if path.is_file():
            lines.append(f"  {name}: {path.stat().st_size} bytes")
        else:
            lines.append(f"  {name}: —")
    cam = _latest_cam(records)
    if cam:
        age = time.time() - cam.stat().st_mtime
        lines.append(f"  .cam: {cam.name} ({cam.stat().st_size} B, hace {age:.0f}s)")
    else:
        lines.append("  .cam: —")
    return lines


def _hook_state_pretty(records: Path) -> list[str]:
    state = read_hook_state(records)
    lines = ["── inject_hook_state.json (raw) ──"]
    if state is None:
        lines.append("  (no existe)")
        return lines
    lines.append(json.dumps(state, indent=2))
    return lines


def _diagnose_full(records: Path) -> list[str]:
    code, out = _run_diagnose(records)
    lines = [f"── Worker diagnose (exit={code}) ──", out.strip() or "(vacío)"]
    return lines


def _win_game_report() -> list[str]:
    lines = ["── Proceso juego ──"]
    if sys.platform != "win32":
        lines.append("  (solo Windows)")
        return lines
    try:
        from win_game import format_discovery_report

        lines.append(format_discovery_report())
    except Exception as exc:
        lines.append(f"  error: {exc}")
    return lines


def build_debug_report(
    *,
    service=None,
    frida_log: list[str] | None = None,
    records: Path | None = None,
    quick_audit: bool = False,
) -> str:
    """Informe completo multi-agente para el botón Logs."""
    rec = resolve_records(str(records) if records else None)
    os.environ["RAMONIA_RECORDS"] = str(rec)
    frida_log = frida_log or []
    hook_state = read_hook_state(rec)

    lines: list[str] = [
        "╔══════════════════════════════════════════════════════════╗",
        "║  RAMONIA BOT — DEBUG MULTI-AGENTE (CAM + calibración)   ║",
        "╚══════════════════════════════════════════════════════════╝",
        "",
        f"timestamp={time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"platform={platform.system()} {platform.release()}",
        f"python={sys.version.split()[0]}",
        f"records={rec}",
        f"frida={resolve_frida()}",
        f"tools={TOOLS}",
        "",
    ]

    audit: CalibrationAudit = run_audit(rec, skip_frida=False, quick=quick_audit)

    lines.append("── Checkpoints agentes A0–A7 ──")
    for check in audit.checks:
        mark = "OK  " if check.ok else "FAIL"
        lines.append(f"  [{check.agent_id}] {mark} {check.name}")
        lines.append(f"         {check.detail}")
    lines.append("")
    lines.append(f"  RESULTADO AUDITORÍA: {'LISTO' if audit.passed else 'CORREGIR FAILS'}")
    lines.append("")

    lines.extend(_format_agent_specs())

    lines.append("── Evaluación calibración A4* (ahora) ──")
    for aid, ok, detail in _evaluate_a4_subagents(rec, hook_state, frida_log):
        mark = "OK  " if ok else "FAIL"
        lines.append(f"  [{aid}] {mark} {detail}")
    lines.append("")

    lines.append(CALIBRATION_SPEC.strip())
    lines.append("")

    lines.extend(_service_snapshot(service))
    lines.append("")
    lines.extend(_files_snapshot(rec))
    lines.append("")
    lines.extend(_hook_state_pretty(rec))
    lines.append("")
    lines.extend(_diagnose_full(rec))
    lines.append("")
    lines.extend(_win_game_report())
    lines.append("")

    if frida_log:
        lines.append(f"── Log Frida / servicio ({len(frida_log)} líneas) ──")
        lines.extend(frida_log[-400:])
    else:
        lines.append("── Log Frida / servicio ──")
        lines.append("  (vacío — pulsá Calibrar y atacar o Actualizar tras iniciar)")

    lines.append("")
    lines.append("── Fin informe ──")
    return "\n".join(lines)
