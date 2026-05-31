"""Agentes de preflight/calibración ejecutados en paralelo (A0–A3)."""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class AgentOutcome:
    agent_id: str
    ok: bool
    message: str
    critical: bool = True


@dataclass
class ParallelPreflightResult:
    records: Path
    outcomes: dict[str, AgentOutcome] = field(default_factory=dict)
    pid: int | None = None

    @property
    def passed(self) -> bool:
        return all(o.ok for o in self.outcomes.values() if o.critical)

    @property
    def warnings(self) -> list[AgentOutcome]:
        return [o for o in self.outcomes.values() if not o.ok and not o.critical]

    def get(self, agent_id: str) -> AgentOutcome | None:
        return self.outcomes.get(agent_id)


def _tools_dir() -> Path:
    from windows_inject_service import TOOLS

    return TOOLS


def _agent_a0_tools() -> AgentOutcome:
    from windows_inject_service import resolve_frida

    tools = _tools_dir()
    missing = []
    for name in ("frida_inject_hook.js", "frida_probe.js", "ramonia_hook_addrs.json"):
        if not (tools / name).is_file():
            missing.append(name)
    if missing:
        return AgentOutcome("A0", False, f"Faltan tools: {', '.join(missing)}")
    frida = resolve_frida()
    frida_ok = Path(frida).is_file() or frida == "frida"
    if not frida_ok:
        return AgentOutcome("A0", False, f"Frida no instalado ({frida})")
    return AgentOutcome("A0", True, f"tools OK · frida={frida}")


def _agent_a1_records(explicit: Path | None) -> tuple[Path, AgentOutcome]:
    from windows_inject_service import resolve_records

    try:
        records = resolve_records(str(explicit) if explicit else None)
    except FileNotFoundError as exc:
        return Path("."), AgentOutcome("A1", False, str(exc))
    probe = records / ".write_probe"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError as exc:
        return records, AgentOutcome("A1", False, f"Sin permisos en {records}: {exc}")
    os.environ["RAMONIA_RECORDS"] = str(records)
    return records, AgentOutcome("A1", True, f"records={records}")


def _agent_a2_cam(records: Path) -> AgentOutcome:
    from windows_calibrate_check import _run_diagnose

    _code, out = _run_diagnose(records)
    if "live=True" in out and "target=" in out:
        tail = out.split("target=", 1)[-1][:30]
        if "target=—" not in tail and "target=-" not in tail:
            return AgentOutcome(
                "A2",
                True,
                "CAM vivo + objetivo detectado",
                critical=False,
            )
    if "live=True" in out:
        for line in out.splitlines():
            if line.startswith("en_pantalla="):
                count = line.split("=", 1)[1].strip()
                if count != "0":
                    return AgentOutcome(
                        "A2",
                        True,
                        f"CAM vivo · {count} entidades",
                        critical=False,
                    )
        return AgentOutcome(
            "A2",
            False,
            "CAM vivo pero sin entidades — acercate a un mob",
            critical=False,
        )
    return AgentOutcome(
        "A2",
        False,
        "CAM quieto — activá CAM en opciones del juego",
        critical=False,
    )


def _agent_a3_frida() -> tuple[int | None, AgentOutcome]:
    from windows_inject_service import probe_attach_pid

    try:
        pid = probe_attach_pid()
        return pid, AgentOutcome("A3", True, f"Frida attach PID={pid}")
    except Exception as exc:
        return None, AgentOutcome("A3", False, str(exc))


def run_preflight_parallel(
    *,
    records: Path | None = None,
    log: Callable[[AgentOutcome], None] | None = None,
) -> ParallelPreflightResult:
    """Fase 1: A0+A1 en paralelo; fase 2: A2+A3 en paralelo."""
    result = ParallelPreflightResult(records=Path("."))
    explicit = records

    def _emit(outcome: AgentOutcome) -> None:
        result.outcomes[outcome.agent_id] = outcome
        if log:
            log(outcome)

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="ramonia-a0a1") as pool:
        f_a0 = pool.submit(_agent_a0_tools)
        f_a1 = pool.submit(_agent_a1_records, explicit)
        for fut in as_completed((f_a0, f_a1)):
            if fut is f_a0:
                _emit(fut.result())
            else:
                resolved, a1 = fut.result()
                result.records = resolved
                _emit(a1)

    a1 = result.get("A1")
    if a1 is None or not a1.ok:
        return result

    pid_holder: list[int | None] = [None]

    def _a3_wrapper() -> AgentOutcome:
        pid, outcome = _agent_a3_frida()
        pid_holder[0] = pid
        return outcome

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="ramonia-a2a3") as pool:
        f_a2 = pool.submit(_agent_a2_cam, result.records)
        f_a3 = pool.submit(_a3_wrapper)
        for fut in as_completed((f_a2, f_a3)):
            _emit(fut.result())

    result.pid = pid_holder[0]
    return result


@dataclass(frozen=True)
class CalibrationOutcome:
    ok: bool
    title: str
    summary: str
    lines: tuple[str, ...]
    hook_ready: bool
    auto_attack_started: bool = False


def evaluate_calibration(
    records: Path,
    frida_log: list[str],
    *,
    preflight: ParallelPreflightResult | None = None,
) -> CalibrationOutcome:
    """Resume éxito/fallo de calibración para GUI y messagebox."""
    from windows_calibrate_check import read_hook_state
    from windows_debug_agents import _evaluate_a4_subagents
    from windows_inject_service import hook_state_ready

    hook_state = read_hook_state(records)
    hook_ready = hook_state_ready(records)
    a4 = _evaluate_a4_subagents(records, hook_state, frida_log)
    a4_core_ok = all(ok for aid, ok, _ in a4 if aid in ("A4a", "A4b", "A4c"))

    lines: list[str] = []
    if preflight:
        for aid in ("A0", "A1", "A2", "A3"):
            o = preflight.get(aid)
            if o:
                mark = "OK" if o.ok else ("WARN" if not o.critical else "FAIL")
                lines.append(f"[{aid}] {mark} — {o.message}")

    for aid, ok, detail in a4:
        mark = "OK" if ok else "FAIL"
        lines.append(f"[{aid}] {mark} — {detail}")

    if hook_state:
        lines.append(
            f"hook_state: protocol={hook_state.get('protocol')} "
            f"bufferOffset={hook_state.get('bufferOffset')} "
            f"injectCount={hook_state.get('injectCount', 0)}"
        )

    preflight_ok = preflight.passed if preflight else True
    ok = preflight_ok and hook_ready and a4_core_ok

    if ok:
        title = "Calibración exitosa"
        protocol = hook_state.get("protocol") if hook_state else "?"
        summary = (
            f"Listo para inject. protocol={protocol} · "
            f"bufferOffset={hook_state.get('bufferOffset', 8) if hook_state else 8}"
        )
    else:
        title = "Calibración fallida"
        fails = [ln for ln in lines if "FAIL" in ln]
        summary = fails[0] if fails else "Revisá Logs — movel un paso en el juego o ejecutá como Admin"

    return CalibrationOutcome(
        ok=ok,
        title=title,
        summary=summary,
        lines=tuple(lines),
        hook_ready=hook_ready,
    )
