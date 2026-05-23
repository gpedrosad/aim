"""Descubrir proceso Wine/Ramonia (Porting Kit / Wineskin) y conexión TCP."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

GAME_EXE_NAMES = ("ramonia_gl.exe", "ramonia_dx.exe")

# Procesos Wine/Porting Kit reales (no confundir con Cursor/macro por "RamoniaSpring26" en la ruta).
WINE_PROCESS_MARKERS = (
    "ramonia_gl.exe",
    "ramonia_dx.exe",
    "wineskinlauncher",
    "wineserver",
    "winedevice.exe",
    "wine64-preloader",
    "wine-preloader",
)

# Falsos positivos frecuentes en Mac (Cursor, macro Python, shells, UI de Porting Kit).
EXCLUDE_PROCESS_MARKERS = (
    "cursor helper",
    "extension-host",
    "macro_native.py",
    "/macro/.venv",
    "grep ",
    "run_inject_hook",
    "frida ",
    "python -",
    "porting kit helper",
    "porting kit.app/contents/macos/porting kit",
)


@dataclass(frozen=True)
class GameConnection:
    pid: int
    local: str
    remote: str
    state: str


@dataclass(frozen=True)
class GameProcess:
    pid: int
    command: str
    exe_name: str
    is_game_exe: bool
    is_porting_kit: bool


def _run_ps() -> str:
    try:
        proc = subprocess.run(["ps", "ax", "-o", "pid=,command="], capture_output=True, text=True, check=False)
        return proc.stdout or ""
    except OSError:
        return ""


def _run_lsof() -> str:
    try:
        proc = subprocess.run(
            ["lsof", "-nP", "-iTCP", "-sTCP:ESTABLISHED"],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.stdout or ""
    except OSError:
        return ""


def _detect_game_exe(command: str) -> tuple[str, bool]:
    """Nombre del binario y si es el .exe del juego (no el launcher)."""
    lower = command.lower()
    tokens = command.split()
    if not tokens:
        return "", False

    first = tokens[0].lower()
    if "wineskinlauncher" in first:
        return "wineskinlauncher", False
    if "wineserver" in first:
        return "wineserver", False

    for name in GAME_EXE_NAMES:
        if first.endswith(name) or first.endswith(name.replace(".exe", "")):
            return name, True

    if "wine64-preloader" in first or "wine-preloader" in first:
        for tok in tokens[1:]:
            for name in GAME_EXE_NAMES:
                if name in tok.lower():
                    return name, True

    for name in GAME_EXE_NAMES:
        if name in lower:
            return name, True

    return tokens[0].split("/")[-1][:48], False


def _parse_ps_line(line: str) -> GameProcess | None:
    stripped = line.strip()
    if not stripped:
        return None
    match = re.match(r"^(\d+)\s+(.*)$", stripped)
    if not match:
        return None
    pid = int(match.group(1))
    command = match.group(2).strip()
    lower = command.lower()

    if any(marker in lower for marker in EXCLUDE_PROCESS_MARKERS):
        return None

    exe_name, is_game = _detect_game_exe(command)
    is_wine = is_game or any(marker in lower for marker in WINE_PROCESS_MARKERS)
    if not is_wine:
        return None

    return GameProcess(
        pid=pid,
        command=command,
        exe_name=exe_name,
        is_game_exe=is_game,
        is_porting_kit="wineskin" in lower or "winedevice" in lower,
    )


def find_game_processes() -> list[GameProcess]:
    rows: list[GameProcess] = []
    for line in _run_ps().splitlines():
        parsed = _parse_ps_line(line)
        if parsed is not None:
            rows.append(parsed)
    return sorted(rows, key=lambda row: row.pid)


def find_wine_pids() -> list[int]:
    """Compat: PIDs Wine/Porting Kit (sin Cursor ni macro)."""
    return [proc.pid for proc in find_game_processes()]


def find_game_connections(*, pid: int | None = None) -> list[GameConnection]:
    """Conexiones TCP establecidas (puerto remoto ≠ localhost)."""
    allowed_pids = {proc.pid for proc in find_game_processes()} if pid is None else {pid}
    text = _run_lsof()
    rows: list[GameConnection] = []
    for line in text.splitlines():
        if "ESTABLISHED" not in line:
            continue
        parts = line.split()
        if len(parts) < 9:
            continue
        try:
            row_pid = int(parts[1])
        except ValueError:
            continue
        if row_pid not in allowed_pids:
            continue
        name = parts[-1]
        if "->" not in name:
            continue
        local, remote = name.split("->", 1)
        if remote.startswith("127.") or remote.startswith("[::1]"):
            continue
        rows.append(
            GameConnection(
                pid=row_pid,
                local=local.strip(),
                remote=remote.strip(),
                state="ESTABLISHED",
            )
        )
    return rows


def _wineskin_bundle_key(command: str) -> str | None:
    """Agrupa procesos del mismo .app temporal de Porting Kit."""
    match = re.search(r"(/var/folders/[^/]+/[^/]+/[^/]+/T/[^/]+\.app)", command, re.I)
    if match:
        return match.group(1).lower()
    match = re.search(r"(/private/var/folders/[^/]+/[^/]+/[^/]+/T/[^/]+\.app)", command, re.I)
    if match:
        return match.group(1).lower()
    return None


def _bundle_for_game(processes: list[GameProcess]) -> str | None:
    for proc in processes:
        if proc.is_game_exe:
            key = _wineskin_bundle_key(proc.command)
            if key:
                return key
    for proc in processes:
        if "wineskinlauncher" in proc.command.lower():
            return _wineskin_bundle_key(proc.command)
    return None


def find_frida_attach_candidates(*, preferred_pid: int | None = None) -> list[int]:
    """
    PIDs a probar con Frida, en orden.
    Wine/macOS a veces no deja leer ramonia_gl.exe; probamos el stack del wrapper.
    """
    processes = find_game_processes()
    if not processes:
        return []

    bundle = _bundle_for_game(processes)
    if bundle:
        scoped = [p for p in processes if _wineskin_bundle_key(p.command) == bundle]
    else:
        scoped = processes

    def rank(proc: GameProcess) -> tuple[int, int]:
        name = proc.exe_name.lower()
        if proc.is_game_exe:
            order = 0
        elif "wine64-preloader" in name or "wine-preloader" in proc.command.lower():
            order = 1
        elif "wineskinlauncher" in name:
            order = 2
        elif "wineserver" in name:
            order = 3
        else:
            order = 4
        return (order, proc.pid)

    ordered = sorted(scoped, key=rank)
    pids = [p.pid for p in ordered]

    if preferred_pid is not None:
        rest = [pid for pid in pids if pid != preferred_pid]
        if preferred_pid in pids or any(p.pid == preferred_pid for p in processes):
            return [preferred_pid, *rest]
        return [preferred_pid, *pids]

    return pids


def find_best_attach_pid() -> int | None:
    """PID preferido para Frida (ramonia_gl.exe si existe)."""
    candidates = find_frida_attach_candidates()
    return candidates[0] if candidates else None


def format_discovery_report() -> str:
    lines = ["Descubrimiento Porting Kit / Wine / Ramonia", ""]
    processes = find_game_processes()
    if not processes:
        lines.append("Procesos: ninguno (¿Porting Kit + juego abierto?)")
    else:
        lines.append("Procesos:")
        for proc in processes:
            tag = []
            if proc.is_game_exe:
                tag.append("JUEGO")
            if proc.is_porting_kit:
                tag.append("PK")
            label = f" [{', '.join(tag)}]" if tag else ""
            lines.append(f"  pid={proc.pid} {proc.exe_name}{label}")
            lines.append(f"    {proc.command[:120]}")

    attach = find_best_attach_pid()
    lines.append(f"PID Frida recomendado: {attach or '—'}")
    candidates = find_frida_attach_candidates()
    if len(candidates) > 1:
        lines.append(f"PIDs alternativos (probe): {', '.join(str(p) for p in candidates[1:])}")

    conns = find_game_connections()
    if not conns:
        lines.append("Conexiones TCP al servidor: ninguna (¿logueado?)")
    else:
        lines.append("Conexiones TCP al servidor:")
        for conn in conns:
            lines.append(f"  pid={conn.pid} {conn.local} -> {conn.remote}")

    lines.append("")
    lines.append("Si attach falla con 'unable to read from process memory':")
    lines.append("  tools/frida_probe.sh   # prueba todos los PIDs del wrapper")
    lines.append("Hook Frida: necesitás ver módulo ramonia_gl en el probe.")
    return "\n".join(lines)
