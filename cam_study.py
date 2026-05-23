"""Grabaciones anotadas de tramos .cam para análisis de patrones de protocolo."""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

STUDIES_DIR = Path(__file__).resolve().parent / "cam_history" / "studies"

_CAM_LINE_RE = re.compile(r"^([<>])\s+(\d+)\s+([0-9a-fA-F]+)\s*$")
_OP_USE_ITEM = 0x45
_OP_EXTENDED = 0xC0
_C0_HOTKEY_PRE = 0x06
_C0_HOTKEY_POST = 0x07


def studies_dir() -> Path:
    return STUDIES_DIR


def _iso_time(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def slugify(text: str, *, max_len: int = 48) -> str:
    lowered = text.strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", lowered).strip("-")
    if not slug:
        return "sin-descripcion"
    return slug[:max_len].strip("-") or "sin-descripcion"


def extract_cam_bytes(path: Path | str, start: int, end: int) -> bytes:
    cam_path = Path(path)
    start = max(0, int(start))
    end = max(start, int(end))
    with cam_path.open("rb") as handle:
        handle.seek(start)
        return handle.read(end - start)


def _parse_use_item(payload: bytes) -> dict[str, object] | None:
    if len(payload) < 18 or payload[0] != _OP_USE_ITEM:
        return None
    return {
        "dest_x": int.from_bytes(payload[9:11], "little"),
        "dest_y": int.from_bytes(payload[11:13], "little"),
        "dest_z": payload[17],
        "item_sig": payload[13:17].hex(),
        "flag": payload[1],
    }


def _analyze_basic(text: str) -> dict[str, object]:
    lines = [line for line in text.splitlines() if line.strip()]
    opcode_counts: dict[str, int] = {}
    use_items: list[dict[str, object]] = []
    hotkey_triplets = 0
    cam_ts_start: int | None = None
    cam_ts_end: int | None = None
    parsed_packets: list[tuple[str, int, bytes]] = []

    for line in lines:
        match = _CAM_LINE_RE.match(line.strip())
        if not match:
            continue
        direction = "in" if match.group(1) == "<" else "out"
        cam_ts = int(match.group(2))
        if cam_ts_start is None or cam_ts < cam_ts_start:
            cam_ts_start = cam_ts
        if cam_ts_end is None or cam_ts > cam_ts_end:
            cam_ts_end = cam_ts
        try:
            payload = bytes.fromhex(match.group(3))
        except ValueError:
            continue
        if not payload:
            continue
        parsed_packets.append((direction, cam_ts, payload))
        key = f"{direction}:0x{payload[0]:02x}"
        opcode_counts[key] = opcode_counts.get(key, 0) + 1
        if direction == "out" and payload[0] == _OP_USE_ITEM:
            item = _parse_use_item(payload)
            if item is not None:
                use_items.append({"cam_ts": cam_ts, **item})

    for index in range(len(parsed_packets) - 2):
        a, b, c = parsed_packets[index], parsed_packets[index + 1], parsed_packets[index + 2]
        if (
            a[0] == "out"
            and a[2][0] == _OP_EXTENDED
            and len(a[2]) >= 2
            and a[2][1] == _C0_HOTKEY_PRE
            and b[0] == "out"
            and b[2][0] == _OP_USE_ITEM
            and c[0] == "out"
            and c[2][0] == _OP_EXTENDED
            and len(c[2]) >= 2
            and c[2][1] == _C0_HOTKEY_POST
        ):
            hotkey_triplets += 1

    sig_counts: dict[str, int] = {}
    for item in use_items:
        sig = str(item.get("item_sig", ""))
        sig_counts[sig] = sig_counts.get(sig, 0) + 1

    return {
        "line_count": len(lines),
        "packet_count": len(parsed_packets),
        "cam_ts_start": cam_ts_start,
        "cam_ts_end": cam_ts_end,
        "cam_duration_ms": (cam_ts_end - cam_ts_start) if cam_ts_start is not None and cam_ts_end is not None else None,
        "opcode_counts": dict(sorted(opcode_counts.items(), key=lambda item: (-item[1], item[0]))),
        "use_item_count": len(use_items),
        "use_item_signatures": dict(sorted(sig_counts.items(), key=lambda item: (-item[1], item[0]))),
        "use_items_sample": use_items[:12],
        "hotkey_triplets": hotkey_triplets,
    }


def _analyze_rich(text: str) -> dict[str, object]:
    try:
        from client_cam_log import events_from_cam_line, packets_from_cam_line
    except ImportError:
        return _analyze_basic(text)

    basic = _analyze_basic(text)
    event_kinds: dict[str, int] = {}
    parsed_events: list[dict[str, object]] = []
    last_stats_key: str | None = None

    for line in text.splitlines():
        if not line.strip():
            continue
        events, _stats, last_stats_key = events_from_cam_line(line, last_stats_key=last_stats_key)
        for event in events:
            event_kinds[event.kind] = event_kinds.get(event.kind, 0) + 1
            if event.kind in {"use_item", "stats", "movimiento", "jugador", "battle_sync", "mapa"}:
                if len(parsed_events) < 40:
                    parsed_events.append(event.as_dict())

        for direction, payload in packets_from_cam_line(line):
            if direction == "in" and payload and payload[0] == 0xA0 and len(payload) >= 5:
                basic.setdefault("hp_first", int.from_bytes(payload[1:3], "little"))
                basic["hp_last"] = int.from_bytes(payload[1:3], "little")
                basic["hp_max_last"] = int.from_bytes(payload[3:5], "little")

    basic["event_kinds"] = dict(sorted(event_kinds.items(), key=lambda item: (-item[1], item[0])))
    basic["parsed_events_sample"] = parsed_events
    return basic


def analyze_cam_slice(text: str, *, rich: bool = True) -> dict[str, object]:
    if not text.strip():
        return {
            "line_count": 0,
            "packet_count": 0,
            "opcode_counts": {},
            "use_item_count": 0,
            "use_item_signatures": {},
            "use_items_sample": [],
            "hotkey_triplets": 0,
        }
    if rich:
        return _analyze_rich(text)
    return _analyze_basic(text)


@dataclass
class CamStudyActive:
    study_id: str
    cam_path: str
    byte_start: int
    started_at: float
    stats_start: dict[str, int | None] | None = None


@dataclass
class CamStudyRecord:
    study_id: str
    description: str
    started_at: float
    stopped_at: float
    cam_path: str
    cam_name: str
    byte_start: int
    byte_end: int
    byte_size: int
    stats_start: dict[str, int | None] | None
    stats_end: dict[str, int | None] | None
    analysis: dict[str, object] = field(default_factory=dict)
    slice_path: str = ""
    meta_path: str = ""


class CamStudyRecorder:
    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = (base_dir or STUDIES_DIR).resolve()
        self._active: CamStudyActive | None = None

    @property
    def is_recording(self) -> bool:
        return self._active is not None

    @property
    def active(self) -> CamStudyActive | None:
        return self._active

    def start(
        self,
        *,
        cam_path: str,
        byte_offset: int,
        stats: dict[str, int | None] | None = None,
        started_at: float | None = None,
    ) -> str:
        if self._active is not None:
            raise RuntimeError("Ya hay una grabación activa")
        if not cam_path:
            raise ValueError("cam_path vacío")
        now = started_at if started_at is not None else time.time()
        study_id = f"{int(now)}-{uuid.uuid4().hex[:8]}"
        self._active = CamStudyActive(
            study_id=study_id,
            cam_path=str(Path(cam_path).expanduser().resolve()),
            byte_start=max(0, int(byte_offset)),
            started_at=now,
            stats_start=stats,
        )
        return study_id

    def cancel(self) -> None:
        self._active = None

    def finish(
        self,
        description: str,
        *,
        cam_path: str,
        byte_offset: int,
        stats_end: dict[str, int | None] | None = None,
        stopped_at: float | None = None,
    ) -> CamStudyRecord:
        if self._active is None:
            raise RuntimeError("No hay grabación activa")
        text = description.strip()
        if not text:
            raise ValueError("La descripción no puede estar vacía")

        active = self._active
        end_path = str(Path(cam_path).expanduser().resolve()) if cam_path else active.cam_path
        byte_end = max(active.byte_start, int(byte_offset))
        now = stopped_at if stopped_at is not None else time.time()

        slice_bytes = extract_cam_bytes(active.cam_path, active.byte_start, byte_end)
        slice_text = slice_bytes.decode("utf-8", errors="replace")
        analysis = analyze_cam_slice(slice_text)

        cam_name = Path(active.cam_path).name
        stamp = datetime.fromtimestamp(active.started_at).strftime("%Y%m%d-%H%M%S")
        base_name = f"{stamp}_{slugify(text)}"
        self.base_dir.mkdir(parents=True, exist_ok=True)

        slice_path = self.base_dir / f"{base_name}.camslice"
        meta_path = self.base_dir / f"{base_name}.json"
        slice_path.write_text(slice_text, encoding="utf-8")

        record = CamStudyRecord(
            study_id=active.study_id,
            description=text,
            started_at=active.started_at,
            stopped_at=now,
            cam_path=active.cam_path,
            cam_name=cam_name,
            byte_start=active.byte_start,
            byte_end=byte_end,
            byte_size=len(slice_bytes),
            stats_start=active.stats_start,
            stats_end=stats_end,
            analysis=analysis,
            slice_path=str(slice_path),
            meta_path=str(meta_path),
        )

        payload = {
            "record_type": "cam_study",
            "study_id": record.study_id,
            "description": record.description,
            "started_at": record.started_at,
            "stopped_at": record.stopped_at,
            "at_start": _iso_time(record.started_at),
            "at_stop": _iso_time(record.stopped_at),
            "duration_s": round(record.stopped_at - record.started_at, 3),
            "cam_path": record.cam_path,
            "cam_name": record.cam_name,
            "byte_start": record.byte_start,
            "byte_end": record.byte_end,
            "byte_size": record.byte_size,
            "cam_path_at_stop": end_path,
            "cam_changed": end_path != active.cam_path,
            "stats_start": record.stats_start,
            "stats_end": record.stats_end,
            "analysis": record.analysis,
            "slice_path": record.slice_path,
            "meta_path": record.meta_path,
        }
        meta_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        index_path = self.base_dir / "index.jsonl"
        with index_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")

        self._active = None
        return record
