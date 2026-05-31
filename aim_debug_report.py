#!/usr/bin/env python3
"""Genera/actualiza el resumen legible del AIM standalone."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from aim_history import (
    LATEST_DEBUG_SUMMARY_PATH,
    LATEST_REPORT_PATH,
    LATEST_STATUS_PATH,
    build_debug_summary,
    history_dir,
)

ROOT = Path(__file__).resolve().parent
APP_LOG_PATH = ROOT / "aim_standalone.log"


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _tail(path: Path, limit: int) -> str:
    if limit <= 0:
        return ""
    text = _read_text(path)
    if not text:
        return ""
    return "\n".join(text.splitlines()[-limit:])


def build_report(*, log_lines: int = 80) -> str:
    root = history_dir()
    status_path = root / LATEST_STATUS_PATH.name
    raw_status = _read_text(status_path)
    if not raw_status:
        return (
            "# AIM Standalone Debug Summary\n\n"
            f"No existe `{status_path}`. Abrí Ramonia AIM y pulsá Actualizar.\n"
        )
    payload = json.loads(raw_status)
    report_text = _read_text(root / LATEST_REPORT_PATH.name)
    summary = build_debug_summary(payload, report_text=report_text, history_root=root)
    log_tail = _tail(APP_LOG_PATH, log_lines)
    if log_tail:
        summary += "\n## Tail aim_standalone.log\n```text\n" + log_tail + "\n```\n"
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Resumen legible del estado AIM standalone.")
    parser.add_argument("--log-lines", type=int, default=80, help="Lineas finales de aim_standalone.log")
    parser.add_argument(
        "--output",
        type=Path,
        default=history_dir() / LATEST_DEBUG_SUMMARY_PATH.name,
        help="Archivo Markdown de salida",
    )
    parser.add_argument("--print", action="store_true", help="Imprimir tambien en stdout")
    args = parser.parse_args()

    text = build_report(log_lines=args.log_lines)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding="utf-8")
    if args.print:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
