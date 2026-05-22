"""Lee stats del jugador desde grabaciones .cam (protocolo OT, opcode 0xA0)."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from battle_retaliate import HpReading

OPCODE_PLAYER_STATS = 0xA0
PLAYER_STATS_PACKET_LEN = 29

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
    soul: int | None = None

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
            "soul": self.soul,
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
        if self.soul is not None:
            parts.append(f"Soul {self.soul}")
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

    @property
    def reading(self) -> HpReading:
        return self.stats.to_hp_reading()


# Alias retrocompatible
CamHpStatus = CamStatsStatus


def cam_watch_directories() -> list[Path]:
    seen: set[Path] = set()
    dirs: list[Path] = []
    for raw in CAM_WATCH_DIRS:
        path = raw.expanduser().resolve()
        if path in seen or not path.is_dir():
            continue
        seen.add(path)
        dirs.append(path)
    return dirs


def find_latest_cam_file() -> Path | None:
    best: Path | None = None
    best_mtime = -1.0
    for directory in cam_watch_directories():
        for cam in directory.glob("*.cam"):
            if not cam.is_file():
                continue
            try:
                mtime = cam.stat().st_mtime
            except OSError:
                continue
            if mtime > best_mtime:
                best_mtime = mtime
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
    if not _valid_u16(hp) or not _valid_u16(hp_max):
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
        stats.soul = payload[18]

    return stats


def ingest_cam_line(line: str) -> PlayerStatsReading | None:
    line = line.strip()
    if not line.startswith("< "):
        return None
    parts = line.split(" ", 2)
    if len(parts) < 3:
        return None
    payload = parse_cam_payload(parts[2])
    if payload is None:
        return None
    return stats_from_player_stats_packet(payload)


class CamStatsWatcher:
    def __init__(self) -> None:
        self._path: Path | None = None
        self._offset = 0
        self.stats = PlayerStatsReading()
        self._packets_seen = 0
        self._message = "Sin grabacion .cam activa"
        self.event_log = None

    def _ensure_event_log(self):
        if self.event_log is None:
            from client_cam_log import CamEventLog

            self.event_log = CamEventLog()
        return self.event_log

    @property
    def current_mana(self) -> int | None:
        return self.stats.mana

    def poll(self) -> CamStatsStatus:
        path = find_latest_cam_file()
        if path is None:
            self._path = None
            self._offset = 0
            self._packets_seen = 0
            self.stats = PlayerStatsReading()
            if self.event_log is not None:
                self.event_log.clear()
                self.event_log.reset_cam_source()
            dirs = ", ".join(str(d) for d in cam_watch_directories()) or "ninguna"
            self._message = f"Activa grabacion CAM en el juego. Carpetas: {dirs}"
            return CamStatsStatus(
                stats=PlayerStatsReading(),
                message=self._message,
                cam_path="",
                packets_seen=self._packets_seen,
            )

        log = self._ensure_event_log()
        if path != self._path:
            self._path = path
            self._offset = 0
            self._packets_seen = 0
            self.stats = PlayerStatsReading()
            log.clear()
        log.set_cam_source(path)

        try:
            size = path.stat().st_size
        except OSError as exc:
            self._message = f"No se pudo leer {path.name}: {exc}"
            return CamStatsStatus(
                stats=self.stats,
                message=self._message,
                cam_path=str(path),
                packets_seen=self._packets_seen,
            )

        if size < self._offset:
            self._offset = 0
            self._packets_seen = 0
            self.stats = PlayerStatsReading()
            log.clear()
            log.set_cam_source(path, force_new_session=True)

        if size > self._offset:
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
                )

            self._offset = size
            for line in chunk.decode("utf-8", errors="ignore").splitlines():
                updated = log.ingest_line(line)
                if updated is not None:
                    self.stats = updated
                    self._packets_seen += 1

        if not self.stats.has_hp() and self._packets_seen == 0:
            self._bootstrap_from_file(path)

        self._message = self._format_ok(path)
        return CamStatsStatus(
            stats=self.stats,
            message=self._message,
            cam_path=str(path),
            packets_seen=self._packets_seen,
        )

    def _format_ok(self, path: Path) -> str:
        if self.stats.has_hp():
            return f"Protocolo 0xA0 · {path.name} · paquetes: {self._packets_seen}"
        return f"Leyendo {path.name} — sin 0xA0 aun (entra al personaje)"

    def _bootstrap_from_file(self, path: Path) -> None:
        try:
            data = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return
        lines = data.splitlines()
        log = self._ensure_event_log()
        log.bootstrap_file(lines)
        last: PlayerStatsReading | None = None
        for line in lines:
            parsed = ingest_cam_line(line)
            if parsed is not None:
                last = parsed
        if last is not None:
            self.stats = last


# Alias retrocompatible
CamHpWatcher = CamStatsWatcher
