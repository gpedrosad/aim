"""Servicio de auto ataque inject para Windows (Frida + worker). Usado por la GUI."""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable

from windows_parallel_agents import (
    CalibrationOutcome,
    ParallelPreflightResult,
    evaluate_calibration,
    run_preflight_parallel,
)

ROOT = Path(__file__).resolve().parent.parent
MACRO = Path(os.environ.get("RAMONIA_MACRO", str(Path(__file__).resolve().parent)))
TOOLS = Path(os.environ.get("RAMONIA_TOOLS", str(ROOT / "tools")))
HOOK_SCRIPT = TOOLS / "frida_inject_hook.js"
PROBE_SCRIPT = TOOLS / "frida_probe.js"
HOOK_STATE_NAME = "inject_hook_state.json"

StatusCallback = Callable[[str], None]
LogCallback = Callable[[str], None]
CalibrationCallback = Callable[[CalibrationOutcome], None]


class BotState(str, Enum):
    IDLE = "idle"
    CALIBRATING = "calibrating"
    CALIBRATED = "calibrated"
    RUNNING = "running"
    ERROR = "error"


@dataclass
class BotStatus:
    state: BotState
    message: str
    pid: int | None = None
    attack_count: int = 0
    hook_ready: bool = False


def resolve_records(explicit: str | None = None) -> Path:
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if not path.is_dir():
            raise FileNotFoundError(f"records/ no existe: {path}")
        return path
    env = os.environ.get("RAMONIA_RECORDS", "").strip()
    if env:
        path = Path(env).expanduser().resolve()
        if path.is_dir():
            return path
    default = (
        Path.home() / "AppData" / "Roaming" / "Ramonia" / "RamoniaSpring26" / "records"
    )
    if default.is_dir():
        return default
    for pattern in (
        "AppData/Roaming/Ramonia/*/records",
        "AppData/Roaming/Ramonia/*/*/records",
        "Downloads/RamoniaSpring26*/records",
    ):
        for candidate in Path.home().glob(pattern):
            if candidate.is_dir():
                return candidate
    repo_records = MACRO.parent / "records"
    if repo_records.is_dir():
        return repo_records
    default.mkdir(parents=True, exist_ok=True)
    return default


def resolve_frida() -> str:
    venv_base = Path(os.environ.get("RAMONIA_VENV", str(MACRO / ".venv")))
    venv_frida = venv_base / "Scripts" / "frida.exe"
    if venv_frida.is_file():
        return str(venv_frida)
    return "frida"


def hook_state_ready(records: Path) -> bool:
    state_path = records / HOOK_STATE_NAME
    if not state_path.is_file():
        return False
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    protocol = data.get("protocol")
    if protocol is None:
        return False
    text = str(protocol).strip().lower()
    return text not in ("", "null", "none")


def probe_attach_pid(*, preferred_pid: int | None = None) -> int:
    from win_game import find_frida_attach_candidates

    frida = resolve_frida()
    if not PROBE_SCRIPT.is_file():
        raise FileNotFoundError(f"No existe {PROBE_SCRIPT}")
    candidates = find_frida_attach_candidates(preferred_pid=preferred_pid)
    if not candidates:
        raise RuntimeError(
            "No hay ramonia_gl.exe. Abrí Ramonia, logueate y activá CAM en opciones."
        )
    last_err = ""
    for pid in candidates:
        proc = subprocess.run(
            [frida, "-p", str(pid), "-l", str(PROBE_SCRIPT), "-q"],
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            return pid
        last_err = (proc.stderr or proc.stdout or "").strip()
    raise RuntimeError(
        "Frida no pudo enganchar el juego. Ejecutá la app como Administrador "
        "o excluí Frida del antivirus."
        + (f" ({last_err})" if last_err else "")
    )


def start_frida_hook(*, records: Path, pid: int) -> subprocess.Popen[str]:
    if not HOOK_SCRIPT.is_file():
        raise FileNotFoundError(f"No existe {HOOK_SCRIPT}")
    frida = resolve_frida()
    records_s = str(records).replace("\\", "\\\\").replace("'", "\\'")
    tools_s = str(TOOLS).replace("\\", "\\\\").replace("'", "\\'")
    cmd = [
        frida,
        "-p",
        str(pid),
        "-e",
        f"globalThis.RAMONIA_RECORDS='{records_s}'; globalThis.RAMONIA_TOOLS='{tools_s}';",
        "-l",
        str(HOOK_SCRIPT),
    ]
    return subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


class WindowsInjectService:
    """Frida + worker en background; GUI llama iniciar() / atacar() / detener()."""

    def __init__(
        self,
        *,
        on_status: StatusCallback | None = None,
        on_log: LogCallback | None = None,
        on_calibration: CalibrationCallback | None = None,
    ) -> None:
        self._on_status = on_status or (lambda _msg: None)
        self._on_log = on_log or (lambda _msg: None)
        self._on_calibration = on_calibration or (lambda _o: None)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._frida_proc: subprocess.Popen[str] | None = None
        self._state = BotState.IDLE
        self._message = "Listo — abrí Ramonia con CAM activo."
        self._pid: int | None = None
        self._attack_count = 0
        self._records: Path | None = None
        self._log_history: list[str] = []
        self._log_history_max = 3000
        self._last_calibration: CalibrationOutcome | None = None
        self._last_preflight: ParallelPreflightResult | None = None
        self._worker_opts: dict = {}

    @property
    def log_history(self) -> list[str]:
        with self._lock:
            return list(self._log_history)

    @property
    def last_calibration(self) -> CalibrationOutcome | None:
        with self._lock:
            return self._last_calibration

    def _push_log(self, line: str) -> None:
        with self._lock:
            self._log_history.append(line)
            if len(self._log_history) > self._log_history_max:
                self._log_history = self._log_history[-self._log_history_max :]

    @property
    def status(self) -> BotStatus:
        with self._lock:
            return BotStatus(
                state=self._state,
                message=self._message,
                pid=self._pid,
                attack_count=self._attack_count,
                hook_ready=hook_state_ready(self._records) if self._records else False,
            )

    @property
    def active(self) -> bool:
        with self._lock:
            return self._state in (
                BotState.CALIBRATING,
                BotState.CALIBRATED,
                BotState.RUNNING,
            )

    def _set_state(self, state: BotState, message: str) -> None:
        with self._lock:
            self._state = state
            self._message = message
        self._on_status(message)

    def _log(self, line: str) -> None:
        self._push_log(line)
        self._on_log(line)

    def _log_agent(self, agent_id: str, message: str, *, ok: bool | None = None) -> None:
        if ok is True:
            prefix = f"[{agent_id}] OK — "
        elif ok is False:
            prefix = f"[{agent_id}] FAIL — "
        else:
            prefix = f"[{agent_id}] … — "
        self._log(prefix + message)

    def _emit_calibration(self, outcome: CalibrationOutcome) -> None:
        with self._lock:
            self._last_calibration = outcome
        self._on_calibration(outcome)

    def calibrar_y_atacar(
        self,
        *,
        records: Path | None = None,
        mobs_only: bool = True,
        auto_attack: bool = True,
        cooldown_ms: int = 400,
        poll_ms: int = 100,
        calibrate_timeout_s: float = 90.0,
    ) -> None:
        self.iniciar(
            records=records,
            mobs_only=mobs_only,
            auto_attack=auto_attack,
            cooldown_ms=cooldown_ms,
            poll_ms=poll_ms,
            calibrate_timeout_s=calibrate_timeout_s,
        )

    def iniciar(
        self,
        *,
        records: Path | None = None,
        mobs_only: bool = True,
        auto_attack: bool = True,
        cooldown_ms: int = 400,
        poll_ms: int = 100,
        calibrate_timeout_s: float = 90.0,
    ) -> None:
        with self._lock:
            if self._state in (BotState.CALIBRATING, BotState.RUNNING):
                return
            if self._state == BotState.CALIBRATED:
                if auto_attack:
                    self._worker_opts = {
                        "mobs_only": mobs_only,
                        "cooldown_ms": cooldown_ms,
                        "poll_ms": poll_ms,
                    }
                    self._stop.clear()
                    self._thread = threading.Thread(
                        target=self._run_worker_only,
                        daemon=True,
                    )
                    self._thread.start()
                return
            self._stop.clear()
            self._attack_count = 0
        self._worker_opts = {
            "records": records,
            "mobs_only": mobs_only,
            "auto_attack": auto_attack,
            "cooldown_ms": cooldown_ms,
            "poll_ms": poll_ms,
            "calibrate_timeout_s": calibrate_timeout_s,
        }
        self._thread = threading.Thread(
            target=self._run,
            kwargs=self._worker_opts.copy(),
            daemon=True,
        )
        self._thread.start()

    def atacar(
        self,
        *,
        mobs_only: bool = True,
        cooldown_ms: int = 400,
        poll_ms: int = 100,
    ) -> None:
        """Inicia el worker si ya hay calibración exitosa y Frida activo."""
        self.iniciar(
            mobs_only=mobs_only,
            auto_attack=True,
            cooldown_ms=cooldown_ms,
            poll_ms=poll_ms,
        )

    def detener(self) -> None:
        self._stop.set()
        self._terminate_frida()
        self._set_state(BotState.IDLE, "Detenido.")

    def _terminate_frida(self) -> None:
        proc = self._frida_proc
        self._frida_proc = None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    def _relay_frida(self, proc: subprocess.Popen[str]) -> None:
        if proc.stdout is None:
            return
        for line in proc.stdout:
            text = line.rstrip()
            if text:
                self._log(text)

    def _wait_calibration(self, records: Path, timeout_s: float) -> bool:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self._stop.is_set():
                return False
            if hook_state_ready(records):
                return True
            proc = self._frida_proc
            if proc is not None and proc.poll() is not None:
                return False
            time.sleep(0.25)
        return hook_state_ready(records)

    def _run_worker_only(self) -> None:
        try:
            with self._lock:
                records = self._records
                opts = dict(self._worker_opts)
            if records is None:
                raise RuntimeError("Sin records — calibrá primero.")
            self._set_state(BotState.RUNNING, "Atacando monstruos en pantalla...")
            self._worker_loop(
                records,
                mobs_only=opts.get("mobs_only", True),
                cooldown_ms=opts.get("cooldown_ms", 400),
                poll_ms=opts.get("poll_ms", 100),
            )
        except Exception as exc:
            self._set_state(BotState.ERROR, str(exc))
            self._log(f"ERROR: {exc}")
        finally:
            self._terminate_frida()
            with self._lock:
                if self._state != BotState.ERROR:
                    self._state = BotState.IDLE
                    self._message = "Detenido."

    def _worker_loop(
        self,
        records: Path,
        *,
        mobs_only: bool,
        cooldown_ms: int,
        poll_ms: int,
    ) -> None:
        from windows_inject_worker import InjectWorker

        worker = InjectWorker(
            records=records,
            cooldown_ms=cooldown_ms,
            poll_ms=poll_ms,
            include_players=not mobs_only,
            mobs_only=mobs_only,
            target_list=None,
        )
        while not self._stop.is_set():
            if worker.combat.attack_count != self._attack_count:
                self._attack_count = worker.combat.attack_count
                self._set_state(
                    BotState.RUNNING,
                    f"Atacando · {self._attack_count} inject(s)",
                )
            worker.tick()
            proc = self._frida_proc
            if proc is not None and proc.poll() is not None:
                raise RuntimeError("Frida se desconectó del juego.")
            time.sleep(max(0.02, poll_ms / 1000.0))

    def _run(
        self,
        *,
        records: Path | None,
        mobs_only: bool,
        auto_attack: bool,
        cooldown_ms: int,
        poll_ms: int,
        calibrate_timeout_s: float,
    ) -> None:
        try:
            self._set_state(BotState.CALIBRATING, "Agentes en paralelo (A0–A3)...")
            self._log("=== Preflight paralelo A0–A3 ===")

            def _preflight_log(outcome) -> None:
                self._log_agent(outcome.agent_id, outcome.message, ok=outcome.ok)

            preflight = run_preflight_parallel(records=records, log=_preflight_log)
            self._last_preflight = preflight
            resolved = preflight.records
            self._records = resolved

            critical_fail = next(
                (
                    o
                    for o in preflight.outcomes.values()
                    if o.critical and not o.ok
                ),
                None,
            )
            if critical_fail:
                raise RuntimeError(f"[{critical_fail.agent_id}] {critical_fail.message}")

            if preflight.pid is None:
                raise RuntimeError("Frida no enganchó (A3).")
            self._pid = preflight.pid
            self._set_state(
                BotState.CALIBRATING,
                f"Enganchado PID {self._pid} — lanzando hook A4a...",
            )

            self._log_agent("A4a", "Lanzando hook Protocol::send", ok=None)
            self._frida_proc = start_frida_hook(records=resolved, pid=self._pid)
            threading.Thread(
                target=self._relay_frida,
                args=(self._frida_proc,),
                daemon=True,
            ).start()
            time.sleep(0.6)
            if self._frida_proc.poll() is not None:
                self._log_agent("A4a", "Frida terminó al arrancar", ok=False)
                raise RuntimeError("Frida no arrancó. ¿Antivirus o falta frida-tools?")
            self._log_agent("A4a", "Hook en ejecución", ok=True)

            self._set_state(
                BotState.CALIBRATING,
                "Calibrando A4b/c — movel un paso o esperá ping...",
            )
            self._log_agent("A4b", "Esperando Protocol*...", ok=None)
            calibrated = self._wait_calibration(resolved, calibrate_timeout_s)
            if calibrated and hook_state_ready(resolved):
                state = json.loads((resolved / HOOK_STATE_NAME).read_text(encoding="utf-8"))
                self._log_agent(
                    "A4b",
                    f"protocol={state.get('protocol')} bufferOffset={state.get('bufferOffset')}",
                    ok=True,
                )
                self._log_agent("A4c", f"bufferOffset={state.get('bufferOffset', 8)}", ok=True)
            else:
                if self._stop.is_set():
                    return
                self._log_agent(
                    "A4b",
                    "Timeout — movel un paso en el juego",
                    ok=False,
                )

            outcome = evaluate_calibration(
                resolved,
                self.log_history,
                preflight=preflight,
            )
            if not calibrated:
                outcome = CalibrationOutcome(
                    ok=False,
                    title="Calibración fallida",
                    summary=outcome.summary,
                    lines=outcome.lines,
                    hook_ready=hook_state_ready(resolved),
                )
            self._emit_calibration(outcome)
            self._log(f"=== {outcome.title.upper()}: {outcome.summary} ===")
            for line in outcome.lines:
                self._log(f"  {line}")

            if not outcome.ok:
                raise RuntimeError(outcome.summary)

            self._set_state(BotState.CALIBRATED, f"✓ {outcome.summary}")

            if not auto_attack:
                self._log("Calibración OK — esperando «Atacar automáticamente» o Detener.")
                while not self._stop.is_set():
                    proc = self._frida_proc
                    if proc is not None and proc.poll() is not None:
                        raise RuntimeError("Frida se desconectó del juego.")
                    time.sleep(0.5)
                return

            outcome_started = CalibrationOutcome(
                ok=True,
                title=outcome.title,
                summary=outcome.summary,
                lines=outcome.lines,
                hook_ready=True,
                auto_attack_started=True,
            )
            self._emit_calibration(outcome_started)
            self._worker_loop(
                resolved,
                mobs_only=mobs_only,
                cooldown_ms=cooldown_ms,
                poll_ms=poll_ms,
            )

        except Exception as exc:
            fail = CalibrationOutcome(
                ok=False,
                title="Calibración fallida",
                summary=str(exc),
                lines=tuple(self.log_history[-20:]),
                hook_ready=hook_state_ready(self._records) if self._records else False,
            )
            self._emit_calibration(fail)
            self._set_state(BotState.ERROR, str(exc))
            self._log(f"ERROR: {exc}")
        finally:
            with self._lock:
                stay_hooked = (
                    self._state == BotState.CALIBRATED and not self._stop.is_set()
                )
            if not stay_hooked:
                self._terminate_frida()
            with self._lock:
                if self._state == BotState.RUNNING and self._stop.is_set():
                    self._state = BotState.IDLE
                    self._message = "Detenido."
                elif self._state == BotState.CALIBRATING:
                    if not stay_hooked and self._state != BotState.ERROR:
                        self._state = BotState.IDLE
                        self._message = "Detenido."
