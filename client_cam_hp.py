"""Lee stats del jugador desde grabaciones .cam (protocolo OT, opcode 0xA0)."""

from __future__ import annotations

import json
import os
import struct
import time
from dataclasses import dataclass
from pathlib import Path

import debug_log
from cam_debug import log_cam_pos
from macro_config import HpReading

OPCODE_PLAYER_STATS = 0xA0
PLAYER_STATS_PACKET_LEN = 29
CAM_TAIL_SCAN_BYTES = 512 * 1024
CAM_MAX_STATS_SCAN_BYTES = 32 * 1024 * 1024

CAM_WATCH_DIRS: list[Path] = [
    Path.home() / ".wine/drive_c/users/gonzalo/AppData/Roaming/Ramonia/RamoniaSpring26/records",
    Path("/Users/gonzalo/Downloads/RamoniaSpring26 2/records"),
    Path("/Users/gonzalo/Downloads/RamoniaSpring26/records"),
    Path(__file__).resolve().parent.parent / "RamoniaSpring26 2" / "records",
]


@dataclass
class PlayerStatsReading:
    hp: int | None = None
    hp_max: int | None = None
    capacity: int | None = None
    experience: int | None = None
    level: int | None = None
    level_percent: int | None = None
    mana: int | None = None
    mana_max: int | None = None
    magic_level: int | None = None

    def as_dict(self) -> dict[str, int | None]:
        return {
            "hp": self.hp,
            "hp_max": self.hp_max,
            "capacity": self.capacity,
            "experience": self.experience,
            "level": self.level,
            "level_percent": self.level_percent,
            "mana": self.mana,
            "mana_max": self.mana_max,
            "magic_level": self.magic_level,
        }

    def has_hp(self) -> bool:
        return self.hp is not None and self.hp_max is not None

    def has_mana(self) -> bool:
        return self.mana is not None

    def hp_label(self) -> str:
        if not self.has_hp():
            return "—"
        pct = int(round(100.0 * self.hp / self.hp_max))
        return f"{self.hp}/{self.hp_max} ({pct}%)"

    def mana_label(self) -> str:
        if self.mana is None:
            return "—"
        if self.mana_max is not None and self.mana_max > 0:
            pct = int(round(100.0 * self.mana / self.mana_max))
            return f"{self.mana}/{self.mana_max} ({pct}%)"
        return str(self.mana)

    def level_label(self) -> str:
        if self.level is None:
            return "—"
        if self.level_percent is not None:
            return f"{self.level} ({self.level_percent}%)"
        return str(self.level)

    def summary_line(self) -> str:
        parts = [f"HP {self.hp_label()}", f"Mana {self.mana_label()}"]
        if self.level is not None:
            parts.append(f"Nv {self.level_label()}")
        if self.experience is not None:
            parts.append(f"Exp {self.experience}")
        if self.magic_level is not None:
            parts.append(f"ML {self.magic_level}")
        return " · ".join(parts)

    def to_hp_reading(self) -> HpReading:
        if not self.has_hp():
            return HpReading()
        return HpReading(
            current=self.hp,
            maximum=self.hp_max,
            raw_text=f"0xA0 {self.hp}/{self.hp_max}",
        )


@dataclass
class CamStatsStatus:
    stats: PlayerStatsReading
    message: str
    cam_path: str = ""
    packets_seen: int = 0
    is_live: bool = False
    stale_seconds: float = 0.0

    @property
    def reading(self) -> HpReading:
        return self.stats.to_hp_reading()


# Alias retrocompatible
CamHpStatus = CamStatsStatus


def _discover_extra_cam_dirs() -> list[Path]:
    home = Path.home()
    patterns = [
        ".wine/drive_c/users/*/AppData/Roaming/Ramonia/*/records",
        ".wine-ramonia/drive_c/users/*/AppData/Roaming/Ramonia/*/records",
        ".wine-ramonia-clean/drive_c/users/*/AppData/Roaming/Ramonia/*/records",
        "Downloads/RamoniaSpring26*/records",
        "Downloads/*Ramonia*/records",
        "AppData/Roaming/Ramonia/*/records",
        "AppData/Roaming/Ramonia/*/*/records",
    ]
    found: list[Path] = []
    for pattern in patterns:
        for path in home.glob(pattern):
            if path.is_dir():
                found.append(path)
    macro_parent = Path(__file__).resolve().parent.parent
    for path in macro_parent.glob("**/records"):
        if path.is_dir() and "node_modules" not in path.parts:
            found.append(path)
    return found


def cam_watch_directories() -> list[Path]:
    seen: set[Path] = set()
    dirs: list[Path] = []
    env_records = os.environ.get("RAMONIA_RECORDS", "").strip()
    if env_records:
        candidates: list[Path] = [Path(env_records)]
    else:
        candidates = [*CAM_WATCH_DIRS, *_discover_extra_cam_dirs()]
    for raw in candidates:
        try:
            path = raw.expanduser().resolve()
        except OSError:
            continue
        if path in seen or not path.is_dir():
            continue
        seen.add(path)
        dirs.append(path)
    return dirs


def cam_file_has_stats_packets(path: Path, *, tail_bytes: int = CAM_TAIL_SCAN_BYTES) -> bool:
    _ = tail_bytes
    return last_stats_from_cam_file(path) is not None


def last_stats_from_cam_file(
    path: Path,
    *,
    chunk_bytes: int = CAM_TAIL_SCAN_BYTES,
    max_scan_bytes: int | None = CAM_MAX_STATS_SCAN_BYTES,
    require_full_packet: bool = True,
) -> PlayerStatsReading | None:
    """Ultimo paquete 0xA0 valido en el .cam (puede estar lejos del final del archivo)."""
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size <= 0:
        return None

    scan_cap = size if max_scan_bytes is None else min(size, max_scan_bytes)
    end = size
    scanned = 0
    line_suffix = ""
    while end > 0 and scanned < scan_cap:
        start = max(0, end - chunk_bytes)
        scanned += end - start
        try:
            with path.open("rb") as handle:
                handle.seek(start)
                block = handle.read(end - start)
        except OSError:
            break

        text = block.decode("utf-8", errors="ignore")
        lines = text.splitlines()
        if line_suffix:
            if lines:
                lines[-1] = lines[-1] + line_suffix
            else:
                lines = [line_suffix]
            line_suffix = ""

        if start > 0 and lines:
            line_suffix = lines.pop(0)

        for line in reversed(lines):
            parsed = stats_from_cam_line(line, require_full_packet=require_full_packet)
            if parsed is not None:
                return parsed

        end = start

    if line_suffix:
        parsed = stats_from_cam_line(line_suffix, require_full_packet=require_full_packet)
        if parsed is not None:
            return parsed
    return None


def find_latest_cam_file() -> Path | None:
    now = time.time()
    best: Path | None = None
    best_score: tuple[int, float, int] = (-1, -1.0, -1)
    for directory in cam_watch_directories():
        for cam in directory.glob("*.cam"):
            if not cam.is_file():
                continue
            try:
                mtime = cam.stat().st_mtime
            except OSError:
                continue
            recent = 1 if (now - mtime) < 600 else 0
            has_stats = 1 if cam_file_has_stats_packets(cam) else 0
            score = (recent, mtime, has_stats)
            if score > best_score:
                best_score = score
                best = cam
    return best


def parse_cam_payload(hex_payload: str) -> bytes | None:
    cleaned = hex_payload.strip()
    if not cleaned:
        return None
    try:
        return bytes.fromhex(cleaned)
    except ValueError:
        return None


def _valid_u16(value: int, *, max_value: int = 99999) -> bool:
    return 0 < value <= max_value


def stats_from_player_stats_packet(payload: bytes) -> PlayerStatsReading | None:
    if len(payload) < 5 or payload[0] != OPCODE_PLAYER_STATS:
        return None

    hp = int.from_bytes(payload[1:3], "little")
    hp_max = int.from_bytes(payload[3:5], "little")
    if not _valid_u16(hp) or not _valid_u16(hp_max) or hp > hp_max:
        return None

    stats = PlayerStatsReading(hp=hp, hp_max=hp_max)

    if len(payload) >= PLAYER_STATS_PACKET_LEN:
        stats.capacity = int.from_bytes(payload[5:7], "little")
        stats.experience = struct.unpack_from("<I", payload, 7)[0]
        stats.level = int.from_bytes(payload[11:13], "little")
        stats.level_percent = payload[13]
        mana = int.from_bytes(payload[14:16], "little")
        mana_max = int.from_bytes(payload[16:18], "little")
        if _valid_u16(mana):
            stats.mana = mana
        if _valid_u16(mana_max):
            stats.mana_max = mana_max
        if stats.mana is not None and stats.mana_max is not None and stats.mana > stats.mana_max:
            return None
        if stats.level is not None and stats.level > 3000:
            return None
        if stats.level_percent is not None and stats.level_percent > 100:
            return None
        stats.magic_level = payload[18]

    return stats


def stats_packets_from_payload(
    payload: bytes,
    *,
    require_full_packet: bool = False,
) -> list[PlayerStatsReading]:
    """Extrae todos los paquetes 0xA0 validos, incluso si vienen embebidos."""
    if not payload:
        return []

    parsed_packets: list[PlayerStatsReading] = []
    if not require_full_packet or len(payload) >= PLAYER_STATS_PACKET_LEN:
        top_level = stats_from_player_stats_packet(payload)
    else:
        top_level = None
    if top_level is not None:
        parsed_packets.append(top_level)

    for offset in range(1, len(payload) - 4):
        if payload[offset] != OPCODE_PLAYER_STATS:
            continue
        if require_full_packet and (len(payload) - offset) < PLAYER_STATS_PACKET_LEN:
            continue
        parsed = stats_from_player_stats_packet(
            payload[offset : offset + PLAYER_STATS_PACKET_LEN]
        )
        if parsed is not None:
            parsed_packets.append(parsed)
    return parsed_packets


def stats_from_cam_line(
    line: str,
    *,
    require_full_packet: bool = True,
) -> PlayerStatsReading | None:
    """Stats desde lineas entrantes, con soporte para 0xA0 top-level o embebido."""
    line = line.strip()
    if not line.startswith("< "):
        return None
    parts = line.split(" ", 2)
    if len(parts) < 3:
        return None
    payload = parse_cam_payload(parts[2])
    if payload is None or not payload:
        return None
    packets = stats_packets_from_payload(payload, require_full_packet=require_full_packet)
    return packets[-1] if packets else None


def ingest_cam_line(line: str) -> PlayerStatsReading | None:
    return stats_from_cam_line(line, require_full_packet=True)


def iter_cam_lines_from_bytes(data: bytes, pending: str) -> tuple[list[str], str]:
    text = pending + data.decode("utf-8", errors="ignore")
    if not text:
        return [], ""
    lines = text.splitlines()
    if text[-1] in "\r\n":
        return lines, ""
    if not lines:
        return [], text
    return lines[:-1], lines[-1]


CAM_STALE_AFTER_S = 8.0
CAM_STATS_KEEPALIVE_S = 1.0


class CamStatsWatcher:
    def __init__(self) -> None:
        self._path: Path | None = None
        self._offset = 0
        self._pending_line = ""
        self._file_has_stats = False
        self.stats = PlayerStatsReading()
        self._packets_seen = 0
        self._message = "Sin grabacion .cam activa"
        self._last_growth_at = 0.0
        self._last_stats_keepalive_at = 0.0
        self._bootstrapped_path = ""
        self.event_log = None
        self._on_guard_signal = None
        self._last_live_lines: list[str] = []

    def set_on_guard_signal(self, callback) -> None:
        self._on_guard_signal = callback
        if self.event_log is not None:
            self.event_log.on_guard_signal = callback

    def set_on_player_appeared(self, callback) -> None:
        self.set_on_guard_signal(callback)

    def last_live_lines(self) -> list[str]:
        return list(self._last_live_lines)

    def _debug_state(self, key: str, message: str) -> None:
        debug_log.log_state(f"cam.{key}", f"cam {message}")

    def _debug_growth(
        self,
        path: Path,
        *,
        byte_count: int,
        line_count: int,
        stats_delta: int,
        had_pending: bool,
    ) -> None:
        suffix = ""
        if stats_delta > 0:
            suffix = f" last={self.stats.summary_line()}"
        debug_log.log(
            f"cam grow file={path.name} bytes={byte_count} lines={line_count} "
            f"stats_delta={stats_delta} pending={int(had_pending)} total={self._packets_seen}{suffix}"
        )
        if log := self.event_log:
            pos = log.visible.self_pos
            log_cam_pos(
                f"after grow pos={pos} offset={self._offset} live={int(self.is_live)}"
            )

    @property
    def is_live(self) -> bool:
        if self._path is None:
            return False
        if self._last_growth_at <= 0:
            return False
        return (time.monotonic() - self._last_growth_at) < CAM_STALE_AFTER_S

    def stale_seconds(self) -> float:
        if self._path is None or self._last_growth_at <= 0:
            return 0.0
        return max(0.0, time.monotonic() - self._last_growth_at)

    def _ensure_event_log(self):
        if self.event_log is None:
            from client_cam_log import CamEventLog

            self.event_log = CamEventLog()
            if self._on_guard_signal is not None:
                self.event_log.on_guard_signal = self._on_guard_signal
        return self.event_log

    @property
    def current_mana(self) -> int | None:
        return self.stats.mana

    def current_cam_path(self) -> str:
        return str(self._path) if self._path is not None else ""

    def current_byte_offset(self) -> int:
        return self._offset

    def current_packets_seen(self) -> int:
        return self._packets_seen

    def current_file_has_stats(self) -> bool:
        return self._file_has_stats

    def _ingest_lines(self, lines: list[str], log) -> None:
        if not lines:
            return

        for line in lines:
            updated = log.ingest_line(line, seen_at=time.time())
            if updated is not None:
                self.stats = updated
                self._packets_seen += 1

    def _maybe_record_stats_keepalive(self) -> None:
        if not (self.stats.has_hp() or self.stats.has_mana()):
            return
        log = self.event_log
        if log is None:
            return
        now = time.monotonic()
        if (now - self._last_stats_keepalive_at) < CAM_STATS_KEEPALIVE_S:
            return
        log.record_stats_snapshot(
            self.stats,
            packets_seen=self._packets_seen,
            source="keepalive",
        )
        self._last_stats_keepalive_at = now

    def _sync_latest_stats_from_file(self, path: Path) -> bool:
        latest = last_stats_from_cam_file(path)
        if latest is None or not latest.has_hp():
            return False
        current_key = json.dumps(self.stats.as_dict(), sort_keys=True, default=str)
        latest_key = json.dumps(latest.as_dict(), sort_keys=True, default=str)
        if current_key == latest_key:
            return False
        self.stats = latest
        self._file_has_stats = True
        self._packets_seen = max(self._packets_seen, 1)
        return True

    def _sync_latest_position_from_file(self, path: Path) -> bool:
        from client_cam_log import last_self_pos_from_cam_file

        log = self.event_log
        if log is None:
            return False
        pos = last_self_pos_from_cam_file(path)
        if pos is None:
            return False
        if log.visible.self_pos == pos:
            return False
        prev = log.visible.self_pos
        log.visible.set_self_pos(*pos, seen_at=time.time())
        log_cam_pos(f"sync file {pos} prev={prev}")
        return True

    def _sync_visible_players_from_file(self, path: Path) -> int:
        from client_cam_log import sync_visible_players_from_cam_file

        log = self.event_log
        if log is None:
            return 0
        return sync_visible_players_from_cam_file(log.visible, path)

    def poll(self) -> CamStatsStatus:
        path = find_latest_cam_file()
        if path is None:
            self._path = None
            self._offset = 0
            self._pending_line = ""
            self._file_has_stats = False
            self._packets_seen = 0
            self.stats = PlayerStatsReading()
            self._last_growth_at = 0.0
            self._last_stats_keepalive_at = 0.0
            if self.event_log is not None:
                self.event_log.clear()
                self.event_log.reset_cam_source()
            directories = cam_watch_directories()
            dirs = "\n".join(f"  · {d}" for d in directories) or "  (ninguna)"
            self._message = f"Sin .cam. Activa CAM en el juego.\nCarpetas:\n{dirs}"
            self._debug_state(
                "source",
                f"sin-archivo dirs={len(directories)}",
            )
            return CamStatsStatus(
                stats=PlayerStatsReading(),
                message=self._message,
                cam_path="",
                packets_seen=self._packets_seen,
                is_live=False,
                stale_seconds=0.0,
            )

        log = self._ensure_event_log()
        path_changed = path != self._path
        if path_changed:
            self._path = path
            self._offset = 0
            self._pending_line = ""
            self._packets_seen = 0
            self.stats = PlayerStatsReading()
            self._file_has_stats = cam_file_has_stats_packets(path)
            self._last_growth_at = time.monotonic()
            self._last_stats_keepalive_at = 0.0
            self._bootstrapped_path = ""
            log.clear()
            log.set_cam_source(path)
            self._bootstrap_from_file(path)
            self._bootstrapped_path = str(path)

        log.set_cam_source(path)

        try:
            size = path.stat().st_size
        except OSError as exc:
            self._message = f"No se pudo leer {path.name}: {exc}"
            self._debug_state("read-error", f"read-error file={path.name} error={exc}")
            return CamStatsStatus(
                stats=self.stats,
                message=self._message,
                cam_path=str(path),
                packets_seen=self._packets_seen,
                is_live=False,
                stale_seconds=self.stale_seconds(),
            )

        if path_changed:
            self._debug_state(
                "selected",
                f"selected file={path.name} size={size} has_stats_tail={int(self._file_has_stats)}",
            )
            self._offset = size
        elif size < self._offset:
            previous_offset = self._offset
            self._offset = 0
            self._pending_line = ""
            self._packets_seen = 0
            self.stats = PlayerStatsReading()
            self._file_has_stats = cam_file_has_stats_packets(path)
            self._last_growth_at = time.monotonic()
            log.clear()
            log.set_cam_source(path, force_new_session=True)
            self._bootstrap_from_file(path)
            self._offset = size
            self._debug_state(
                "rewind",
                f"rewind file={path.name} old_offset={previous_offset} new_size={size}",
            )

        grew = False
        if size > self._offset:
            start_offset = self._offset
            previous_packets_seen = self._packets_seen
            had_pending = bool(self._pending_line)
            try:
                with path.open("rb") as handle:
                    handle.seek(self._offset)
                    chunk = handle.read(size - self._offset)
            except OSError as exc:
                self._message = f"Error leyendo {path.name}: {exc}"
                return CamStatsStatus(
                    stats=self.stats,
                    message=self._message,
                    cam_path=str(path),
                    packets_seen=self._packets_seen,
                    is_live=False,
                    stale_seconds=self.stale_seconds(),
                )

            self._offset = size
            self._last_growth_at = time.monotonic()
            grew = True
            lines, self._pending_line = iter_cam_lines_from_bytes(chunk, self._pending_line)
            self._last_live_lines = lines
            self._ingest_lines(lines, log)
            self._debug_growth(
                path,
                byte_count=size - start_offset,
                line_count=len(lines),
                stats_delta=self._packets_seen - previous_packets_seen,
                had_pending=had_pending,
            )
        else:
            self._last_live_lines = []

        if not self.stats.has_hp() and self._packets_seen == 0:
            cam_key = str(path)
            if self._bootstrapped_path != cam_key:
                self._bootstrap_from_file(path)
                self._bootstrapped_path = cam_key
            recovered = last_stats_from_cam_file(path)
            if recovered is not None:
                self.stats = recovered
                self._file_has_stats = True
                self._packets_seen = max(self._packets_seen, 1)
            if self.stats.has_hp():
                self._file_has_stats = True
            if self._offset == 0:
                self._offset = size

        self._sync_latest_stats_from_file(path)
        # Re-sincroniza posición y jugadores desde el tail en cada poll (también si creció).
        # Ver macro/docs/CAM_PROTOCOLO_JUGADORES.md § "Actualización en vivo".
        self._sync_latest_position_from_file(path)
        self._sync_visible_players_from_file(path)

        stale = self.stale_seconds()
        live = grew or self.is_live
        self._message = self._format_ok(path, live=live, stale_seconds=stale)
        self._maybe_record_stats_keepalive()
        self._debug_state(
            "status",
            f"status file={path.name} live={int(live)} stale={int(stale)} "
            f"packets={self._packets_seen} hp={self.stats.hp} mana={self.stats.mana} "
            f"msg={self._message.splitlines()[0]}",
        )
        return CamStatsStatus(
            stats=self.stats,
            message=self._message,
            cam_path=str(path),
            packets_seen=self._packets_seen,
            is_live=live,
            stale_seconds=stale,
        )

    def _format_ok(self, path: Path, *, live: bool, stale_seconds: float) -> str:
        if self.stats.has_hp():
            base = f"0xA0 OK · {path.name} · paquetes: {self._packets_seen}"
            if live:
                return base
            if stale_seconds >= CAM_STALE_AFTER_S:
                return (
                    f"{base}\n"
                    f"CAM sin tráfico nuevo ({int(stale_seconds)}s). "
                    "Los stats pueden no coincidir con el juego.\n"
                    "Inicia grabación CAM en vivo (no replay)."
                )
            return f"{base}\nEsperando tráfico nuevo en {path.name}…"
        if self._file_has_stats:
            return f"{path.name} tiene 0xA0 en el archivo; esperando paquete nuevo…"
        return (
            f"{path.name} sin stats del personaje.\n"
            "Entra al MUNDO (no solo lista de chars) con CAM activo."
        )

    def _bootstrap_from_file(self, path: Path) -> None:
        try:
            size = path.stat().st_size
            with path.open("rb") as handle:
                if size > CAM_TAIL_SCAN_BYTES:
                    handle.seek(size - CAM_TAIL_SCAN_BYTES)
                data = handle.read()
        except OSError:
            return
        lines, _pending = iter_cam_lines_from_bytes(data, "")
        log = self._ensure_event_log()
        log.bootstrap_file(lines)

        last = last_stats_from_cam_file(path)
        if last is not None:
            self.stats = last
            self._file_has_stats = True
            self._packets_seen = max(self._packets_seen, 1)
            self._debug_state(
                "bootstrap",
                f"bootstrap file={path.name} tail_lines={len(lines)} last={last.summary_line()}",
            )
            return

        self._file_has_stats = cam_file_has_stats_packets(path)
        self._debug_state(
            "bootstrap",
            f"bootstrap file={path.name} lines={len(lines)} without-stats",
        )

    def rebootstrap_events(self) -> None:
        if self._path is None:
            return
        self._bootstrapped_path = ""
        self._bootstrap_from_file(self._path)
        self._bootstrapped_path = str(self._path)


# Alias retrocompatible
CamHpWatcher = CamStatsWatcher
