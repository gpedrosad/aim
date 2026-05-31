#!/usr/bin/env python3
"""Orquestador multi-agente: auto ataque inject en Windows (A0–A6)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MACRO = ROOT / "macro"
TOOLS = ROOT / "tools"
VENV_PYTHON = MACRO / ".venv" / "Scripts" / "python.exe"
HOOK_STATE = "inject_hook_state.json"


@dataclass
class AgentResult:
    agent_id: str
    ok: bool
    message: str


def _python() -> str:
    if VENV_PYTHON.is_file():
        return str(VENV_PYTHON)
    return sys.executable


def _frida_exe() -> str | None:
    macro_frida = MACRO / ".venv" / "Scripts" / "frida.exe"
    if macro_frida.is_file():
        return str(macro_frida)
    return "frida"


def agent_a1_paths(records: Path) -> AgentResult:
    records.mkdir(parents=True, exist_ok=True)
    probe = records / ".write_probe"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError as exc:
        return AgentResult("A1", False, f"sin permisos en {records}: {exc}")
    os.environ["RAMONIA_RECORDS"] = str(records)
    return AgentResult("A1", True, f"records={records}")


def agent_a2_cam(records: Path, *, timeout_s: float) -> AgentResult:
    env = {**os.environ, "RAMONIA_RECORDS": str(records)}
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        proc = subprocess.run(
            [_python(), str(MACRO / "windows_inject_worker.py"), "--records", str(records), "--diagnose"],
            capture_output=True,
            text=True,
            cwd=str(MACRO),
            env=env,
        )
        out = proc.stdout + proc.stderr
        if "live=True" in out and "target=" in out and "target=—" not in out.split("target=")[-1][:20]:
            return AgentResult("A2", True, "CAM vivo + objetivo detectado")
        if "live=True" in out and "en_pantalla=" in out:
            for line in out.splitlines():
                if line.startswith("en_pantalla="):
                    count = line.split("=", 1)[1].strip()
                    if count != "0":
                        return AgentResult("A2", True, f"CAM vivo · {count} entidades en pantalla")
        time.sleep(0.5)
    return AgentResult(
        "A2",
        False,
        "CAM quieto o sin entidades — activá CAM en el juego y acercate a alguien/algo",
    )


def agent_a3_frida() -> AgentResult:
    probe_ps1 = TOOLS / "frida_probe.ps1"
    if not probe_ps1.is_file():
        return AgentResult("A3", False, f"no existe {probe_ps1}")
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(probe_ps1)],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    out = proc.stdout + proc.stderr
    if proc.returncode == 0 and "GAME ramonia_gl" in out:
        return AgentResult("A3", True, "Frida attach OK")
    return AgentResult("A3", False, out.strip() or "Frida no pudo enganchar (¿admin?)")


def agent_a4_calibrate(records: Path) -> AgentResult:
    state_path = records / HOOK_STATE
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            protocol = state.get("protocol")
            if protocol and str(protocol).lower() not in ("null", "none", ""):
                return AgentResult("A4", True, f"calibración previa protocol={protocol}")
        except (OSError, json.JSONDecodeError):
            pass
    log_path = records / "inject_calibrate.log"
    if log_path.is_file() and ("c0" in log_path.read_text(encoding="utf-8", errors="ignore").lower()):
        return AgentResult("A4", True, "inject_calibrate.log presente")
    return AgentResult(
        "A4",
        False,
        "sin calibración — corré run_inject_hook.ps1 -Mode calibrate y atacá 1× manual",
    )


def agent_a5_launch(records: Path, *, skip_calibrate_check: bool) -> AgentResult:
    if not skip_calibrate_check:
        cal = agent_a4_calibrate(records)
        if not cal.ok:
            return cal

    hook_ps1 = TOOLS / "run_inject_hook.ps1"
    if not hook_ps1.is_file():
        return AgentResult("A5", False, f"no existe {hook_ps1}")

    env = {**os.environ, "RAMONIA_RECORDS": str(records)}
    subprocess.Popen(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(hook_ps1),
            "-Records",
            str(records),
            "-Mode",
            "inject",
        ],
        cwd=str(ROOT),
        env=env,
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
    )
    time.sleep(2.0)
    return AgentResult("A5", True, "Frida inject lanzado en terminal nueva")


def agent_a6_worker(records: Path, *, cooldown_ms: int, poll_ms: int, mobs_only: bool) -> int:
    env = {**os.environ, "RAMONIA_RECORDS": str(records)}
    cmd = [
        _python(),
        str(MACRO / "windows_inject_worker.py"),
        "--records",
        str(records),
        "--cooldown-ms",
        str(cooldown_ms),
        "--poll-ms",
        str(poll_ms),
    ]
    if mobs_only:
        cmd.append("--mobs-only")
    print(f"[A6] worker: {' '.join(cmd)}")
    return subprocess.call(cmd, cwd=str(MACRO), env=env)


def resolve_records(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("RAMONIA_RECORDS")
    if env:
        return Path(env).expanduser().resolve()
    default = Path.home() / "AppData" / "Roaming" / "Ramonia" / "RamoniaSpring26" / "records"
    return default


def run_agents(
    records: Path,
    *,
    skip_a2: bool,
    skip_a3: bool,
    skip_calibrate_check: bool,
    cam_timeout_s: float,
) -> bool:
    agents: list[tuple[str, AgentResult]] = []

    r1 = agent_a1_paths(records)
    agents.append(("A1 Paths", r1))
    print(f"[{r1.agent_id}] {'OK' if r1.ok else 'FAIL'} — {r1.message}")
    if not r1.ok:
        return False

    if not skip_a2:
        r2 = agent_a2_cam(records, timeout_s=cam_timeout_s)
        agents.append(("A2 CAM", r2))
        print(f"[{r2.agent_id}] {'OK' if r2.ok else 'WARN'} — {r2.message}")
        if not r2.ok:
            print("[A2] continuando igual — el worker atacará cuando aparezca alguien")

    if not skip_a3:
        r3 = agent_a3_frida()
        agents.append(("A3 Frida", r3))
        print(f"[{r3.agent_id}] {'OK' if r3.ok else 'FAIL'} — {r3.message}")
        if not r3.ok:
            return False

    r5 = agent_a5_launch(records, skip_calibrate_check=skip_calibrate_check)
    agents.append(("A5 Hook", r5))
    print(f"[{r5.agent_id}] {'OK' if r5.ok else 'FAIL'} — {r5.message}")
    return r5.ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Orquestador multi-agente auto ataque inject")
    parser.add_argument("--records", help="Ruta a records/")
    parser.add_argument("--cooldown-ms", type=int, default=400)
    parser.add_argument("--poll-ms", type=int, default=100)
    parser.add_argument("--mobs-only", action="store_true")
    parser.add_argument("--skip-a2", action="store_true", help="No esperar CAM/objetivo")
    parser.add_argument("--skip-a3", action="store_true", help="No verificar Frida probe")
    parser.add_argument("--skip-calibrate", action="store_true", help="No exigir calibración previa")
    parser.add_argument("--cam-timeout-s", type=float, default=30.0)
    parser.add_argument("--agents-only", action="store_true", help="Solo checkpoints, no worker")
    args = parser.parse_args()

    records = resolve_records(args.records)
    print(f"=== Auto ataque inject (multi-agente) ===\nrecords={records}\n")

    ok = run_agents(
        records,
        skip_a2=args.skip_a2,
        skip_a3=args.skip_a3,
        skip_calibrate_check=args.skip_calibrate,
        cam_timeout_s=args.cam_timeout_s,
    )
    if not ok:
        return 1
    if args.agents_only:
        return 0
    return agent_a6_worker(
        records,
        cooldown_ms=args.cooldown_ms,
        poll_ms=args.poll_ms,
        mobs_only=args.mobs_only,
    )


if __name__ == "__main__":
    sys.exit(main())
