"""Descubrir proceso Ramonia en Windows (nativo, sin Wine)."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

GAME_EXE_NAMES = ("ramonia_gl.exe", "ramonia_dx.exe")

EXCLUDE_MARKERS = (
    "frida.exe",
    "python.exe",
    "cmd.exe",
    "powershell.exe",
    "windows_inject_worker",
)


@dataclass(frozen=True)
class GameProcess:
    pid: int
    name: str
    command: str


def _run_tasklist() -> str:
    try:
        proc = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.stdout or ""
    except OSError:
        return ""


def _parse_tasklist_csv(text: str) -> list[GameProcess]:
    rows: list[GameProcess] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('"Image Name"'):
            continue
        parts = [part.strip('"') for part in re.findall(r'"[^"]*"|[^,]+', line)]
        if len(parts) < 2:
            continue
        name = parts[0].strip()
        if name.lower() not in GAME_EXE_NAMES:
            continue
        try:
            pid = int(parts[1].strip().replace('"', ""))
        except ValueError:
            continue
        command = name
        lower = command.lower()
        if any(marker in lower for marker in EXCLUDE_MARKERS):
            continue
        rows.append(GameProcess(pid=pid, name=name, command=command))
    return sorted(rows, key=lambda row: row.pid)


def find_game_processes() -> list[GameProcess]:
    return _parse_tasklist_csv(_run_tasklist())


def find_best_attach_pid() -> int | None:
    processes = find_game_processes()
    return processes[0].pid if processes else None


def find_frida_attach_candidates(*, preferred_pid: int | None = None) -> list[int]:
    pids = [p.pid for p in find_game_processes()]
    if preferred_pid is not None:
        rest = [pid for pid in pids if pid != preferred_pid]
        if preferred_pid in pids:
            return [preferred_pid, *rest]
        return [preferred_pid, *pids]
    return pids


def format_discovery_report() -> str:
    lines = ["Descubrimiento Windows / Ramonia", ""]
    processes = find_game_processes()
    if not processes:
        lines.append("Procesos: ninguno (¿ramonia_gl.exe abierto?)")
    else:
        lines.append("Procesos:")
        for proc in processes:
            lines.append(f"  pid={proc.pid} {proc.name}")
    lines.append(f"PID Frida recomendado: {find_best_attach_pid() or '—'}")
    lines.append("")
    lines.append("Hook: frida -p <pid> -l tools/frida_inject_hook.js")
    return "\n".join(lines)
