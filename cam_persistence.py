"""Persistencia liviana de stats y eventos CAM en JSONL."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime
from pathlib import Path
from threading import Lock

HISTORY_DIR = Path(__file__).resolve().parent / "cam_history"


def history_dir() -> Path:
    return HISTORY_DIR


def _iso_time(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


class CamHistoryWriter:
    def __init__(self, base_dir: Path | None = None, *, stats_keepalive_s: float = 15.0) -> None:
        self.base_dir = (base_dir or HISTORY_DIR).resolve()
        self.stats_keepalive_s = max(1.0, float(stats_keepalive_s))
        self._lock = Lock()
        self._session_id = ""
        self._cam_path = ""
        self._cam_name = ""
        self._last_stats_key = ""
        self._last_stats_at = 0.0

    @property
    def session_id(self) -> str:
        return self._session_id

    def clear_source(self) -> None:
        with self._lock:
            self._session_id = ""
            self._cam_path = ""
            self._cam_name = ""
            self._last_stats_key = ""
            self._last_stats_at = 0.0

    def set_cam_file(self, path: Path | str | None, *, force_new_session: bool = False) -> None:
        cam_path = ""
        cam_name = ""
        if path:
            try:
                resolved = Path(path).expanduser().resolve()
            except OSError:
                resolved = Path(path)
            cam_path = str(resolved)
            cam_name = resolved.name

        started_at = time.time()
        with self._lock:
            if cam_path == self._cam_path and self._session_id and not force_new_session:
                return
            self._cam_path = cam_path
            self._cam_name = cam_name
            self._session_id = f"{int(started_at)}-{uuid.uuid4().hex[:8]}"
            self._last_stats_key = ""
            self._last_stats_at = 0.0
            self._append_locked(
                "sessions",
                {
                    "record_type": "session",
                    "ts": round(started_at, 3),
                    "at": _iso_time(started_at),
                    "session_id": self._session_id,
                    "cam_path": self._cam_path,
                    "cam_name": self._cam_name,
                    "status": "started",
                },
            )

    def record_event(self, event: dict[str, object], *, source: str = "live") -> bool:
        event_at = float(event.get("at") or time.time())
        payload = dict(event)
        payload["record_type"] = "event"
        payload["ts"] = round(event_at, 3)
        payload["at"] = _iso_time(event_at)
        payload["source"] = source
        opcode = payload.get("opcode")
        if isinstance(opcode, int):
            payload["opcode_hex"] = f"0x{opcode:02x}"

        with self._lock:
            payload["session_id"] = self._session_id
            payload["cam_path"] = self._cam_path
            payload["cam_name"] = self._cam_name
            self._append_locked("events", payload)
        return True

    def record_stats(
        self,
        stats: dict[str, int | None],
        *,
        packets_seen: int = 0,
        source: str = "live",
        force: bool = False,
    ) -> bool:
        stats_at = time.time()
        stats_key = json.dumps(stats, sort_keys=True, separators=(",", ":"), ensure_ascii=True)

        with self._lock:
            unchanged = stats_key == self._last_stats_key
            recent = (stats_at - self._last_stats_at) < self.stats_keepalive_s
            if unchanged and recent and not force:
                return False

            payload: dict[str, object] = {
                "record_type": "stats",
                "ts": round(stats_at, 3),
                "at": _iso_time(stats_at),
                "source": source,
                "session_id": self._session_id,
                "cam_path": self._cam_path,
                "cam_name": self._cam_name,
                "packets_seen": int(packets_seen),
                "stats": stats,
            }
            hp = stats.get("hp")
            hp_max = stats.get("hp_max")
            mana = stats.get("mana")
            mana_max = stats.get("mana_max")
            if isinstance(hp, int) and isinstance(hp_max, int) and hp_max > 0:
                payload["hp_pct"] = round(100.0 * hp / hp_max, 2)
            if isinstance(mana, int) and isinstance(mana_max, int) and mana_max > 0:
                payload["mana_pct"] = round(100.0 * mana / mana_max, 2)

            self._append_locked("stats", payload)
            self._last_stats_key = stats_key
            self._last_stats_at = stats_at
        return True

    def _append_locked(self, kind: str, payload: dict[str, object]) -> None:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        day = datetime.fromtimestamp(float(payload.get("ts") or time.time())).strftime("%Y-%m-%d")
        path = self.base_dir / f"{kind}-{day}.jsonl"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
