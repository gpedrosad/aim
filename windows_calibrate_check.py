#!/usr/bin/env python3
"""Auditoría de calibración inject — checkpoints para agentes Windows (CAM + Frida)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from windows_inject_service import (
    hook_state_ready,
    probe_attach_pid,
    resolve_frida,
    resolve_records,
)

MACRO = Path(os.environ.get("RAMONIA_MACRO", str(Path(__file__).resolve().parent)))
_venv_base = Path(os.environ.get("RAMONIA_VENV", str(MACRO / ".venv")))
VENV_PYTHON = _venv_base / "Scripts" / "python.exe"
PYTHON = str(VENV_PYTHON) if VENV_PYTHON.is_file() else sys.executable


def _latest_cam(records: Path) -> Path | None:
    cams = [p for p in records.glob("*.cam") if p.is_file()]
    if not cams:
        return None
    return max(cams, key=lambda p: p.stat().st_mtime)


def _run_diagnose(records: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [PYTHON, str(MACRO / "windows_inject_worker.py"), "--records", str(records), "--diagnose"],
        capture_output=True,
        text=True,
        cwd=str(MACRO),
        env={**os.environ, "RAMONIA_RECORDS": str(records)},
    )
    return proc.returncode, proc.stdout + proc.stderr


@dataclass
class CheckResult:
    agent_id: str
    name: str
    ok: bool
    detail: str


@dataclass
class CalibrationAudit:
    records: Path
    checks: list[CheckResult] = field(default_factory=list)

    def add(self, agent_id: str, name: str, ok: bool, detail: str) -> None:
        self.checks.append(CheckResult(agent_id, name, ok, detail))

    @property
    def passed(self) -> bool:
        return all(c.ok for c in self.checks)

    def format_report(self) -> str:
        lines = [
            "=== Auditoría calibración inject (Windows + CAM) ===",
            f"records={self.records}",
            "",
        ]
        for check in self.checks:
            mark = "OK" if check.ok else "FAIL"
            lines.append(f"[{check.agent_id}] {mark} — {check.name}")
            lines.append(f"       {check.detail}")
        lines.append("")
        lines.append("RESULTADO: " + ("LISTO PARA ATACAR" if self.passed else "CORREGIR FAILS"))
        return "\n".join(lines)


def read_hook_state(records: Path) -> dict | None:
    return _read_hook_state(records)


def _read_hook_state(records: Path) -> dict | None:
    path = records / "inject_hook_state.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def run_audit(records: Path | None = None, *, skip_frida: bool = False, quick: bool = False) -> CalibrationAudit:
    audit = CalibrationAudit(records=resolve_records(str(records) if records else None))
    rec = audit.records
    os.environ["RAMONIA_RECORDS"] = str(rec)

    # A0 — entorno
    venv_frida = Path(__file__).resolve().parent / ".venv" / "Scripts" / "frida.exe"
    frida = resolve_frida()
    audit.add(
        "A0",
        "Frida instalado",
        Path(frida).is_file() or frida == "frida",
        f"frida={frida} existe={Path(frida).is_file()}",
    )
    addrs = Path(__file__).resolve().parent.parent / "tools" / "ramonia_hook_addrs.json"
    audit.add(
        "A0",
        "RVAs del exe",
        addrs.is_file(),
        str(addrs) if addrs.is_file() else "Falta tools/ramonia_hook_addrs.json",
    )

    # A1 — records
    writable = False
    try:
        probe = rec / ".calibrate_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        writable = True
    except OSError as exc:
        audit.add("A1", "records/ escribible", False, str(exc))
    else:
        audit.add("A1", "records/ escribible", True, str(rec))

    # A2 — CAM vivo (sin importar client_cam_hp)
    cam_path = _latest_cam(rec)
    size_before = cam_path.stat().st_size if cam_path else 0
    if quick:
        size_after = size_before
        mtime_after = cam_path.stat().st_mtime if cam_path else 0
    else:
        time.sleep(1.2)
        if cam_path and cam_path.is_file():
            size_after = cam_path.stat().st_size
            mtime_after = cam_path.stat().st_mtime
        else:
            size_after = 0
            mtime_after = 0
    cam_growing = size_after > size_before
    live = cam_path is not None and (time.time() - mtime_after) < 45.0
    audit.add(
        "A2",
        "Archivo .cam presente",
        cam_path is not None,
        str(cam_path or "—"),
    )
    audit.add(
        "A2",
        "CAM en vivo (crece o mtime reciente)",
        live or cam_growing,
        f"live~={live} size {size_before}→{size_after} (movel personaje si FAIL)",
    )

    # A5 — parseo criaturas (subprocess)
    diag_code, diag_out = _run_diagnose(rec)
    diag_ok = diag_code == 0 and "target=" in diag_out and "target=—" not in diag_out.split("target=")[-1][:12]
    audit.add(
        "A5",
        "Worker diagnose (cid/target)",
        diag_ok,
        (diag_out.strip().splitlines()[-1] if diag_out.strip() else "sin salida")[:120],
    )

    # A3 — Frida attach
    if not skip_frida:
        try:
            pid = probe_attach_pid()
            audit.add("A3", "Frida attach ramonia_gl.exe", True, f"PID={pid}")
        except (RuntimeError, FileNotFoundError) as exc:
            audit.add("A3", "Frida attach ramonia_gl.exe", False, str(exc))
    else:
        audit.add("A3", "Frida attach", True, "omitido (--skip-frida)")

    # A4 — calibración hook
    state = read_hook_state(rec)
    protocol_ok = hook_state_ready(rec)
    buffer_off = state.get("bufferOffset") if state else None
    audit.add(
        "A4",
        "inject_hook_state.json protocol*",
        protocol_ok,
        f"protocol={state.get('protocol') if state else '—'}",
    )
    audit.add(
        "A4",
        "bufferOffset guardado",
        buffer_off is not None and int(buffer_off) >= 0,
        f"bufferOffset={buffer_off if buffer_off is not None else '—'} (default 8 si falta)",
    )

    pending = rec / "inject_pending.hex"
    queue = rec / "inject_queue.jsonl"
    audit.add(
        "A7",
        "Cola inject escribible",
        rec.is_dir(),
        f"pending={pending.name} queue={queue.name}",
    )

    return audit


def main() -> int:
    parser = argparse.ArgumentParser(description="Auditoría calibración inject Windows")
    parser.add_argument("--records", help="Ruta records/")
    parser.add_argument("--skip-frida", action="store_true")
    parser.add_argument("--watch", type=float, default=0, help="Repetir cada N segundos")
    args = parser.parse_args()

    while True:
        audit = run_audit(args.records, skip_frida=args.skip_frida)
        print(audit.format_report())
        if args.watch <= 0:
            return 0 if audit.passed else 1
        time.sleep(args.watch)


if __name__ == "__main__":
    sys.exit(main())
