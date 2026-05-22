from __future__ import annotations

from datetime import datetime
from pathlib import Path
from threading import Lock
import traceback

LOG_PATH = Path(__file__).resolve().parent / "debug.log"
MAX_FILE_BYTES = 512_000
_ui_callback = None
_lock = Lock()


def set_ui_callback(callback) -> None:
    global _ui_callback
    _ui_callback = callback


def log(message: str) -> None:
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {message}"
    with _lock:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        if LOG_PATH.stat().st_size > MAX_FILE_BYTES:
            _trim_file()
    if _ui_callback is not None:
        _ui_callback(line)


def clear() -> None:
    with _lock:
        LOG_PATH.write_text("", encoding="utf-8")
    if _ui_callback is not None:
        _ui_callback("[-- log limpiado --]")


def read_tail(limit: int = 40) -> list[str]:
    if limit <= 0:
        return []
    with _lock:
        if not LOG_PATH.exists():
            return []
        try:
            text = LOG_PATH.read_text(encoding="utf-8")
        except OSError:
            return []
    return text.splitlines()[-limit:]


def read_all() -> str:
    with _lock:
        if not LOG_PATH.exists():
            return ""
        try:
            return LOG_PATH.read_text(encoding="utf-8")
        except OSError:
            return ""


def log_exception(message: str, exc: BaseException) -> None:
    log(f"{message}: {exc.__class__.__name__}: {exc}")
    tb_lines = traceback.format_exception(type(exc), exc, exc.__traceback__)
    for line in "".join(tb_lines).splitlines()[-8:]:
        log(f"trace {line}")


def _trim_file() -> None:
    try:
        text = LOG_PATH.read_text(encoding="utf-8")
        lines = text.splitlines()
        LOG_PATH.write_text("\n".join(lines[-400:]) + "\n", encoding="utf-8")
    except OSError:
        pass
