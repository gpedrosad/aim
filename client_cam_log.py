"""Lector de eventos del protocolo en archivos .cam (sin captura de pantalla)."""

from __future__ import annotations

import json
import re
import time
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from cam_persistence import CamHistoryWriter
from client_cam_creatures import (
    C0_SUB_BATTLE_ADD,
    C0_SUB_BATTLE_HOVER,
    C0_SUB_BATTLE_TARGET,
    C0_SUB_HOTKEY_POST,
    C0_SUB_HOTKEY_PRE,
    OP_CREATURE_ADD,
    OP_CREATURE_MOVE,
    OP_CREATURE_TURN,
    OP_EXTENDED_CLIENT,
    OP_SELF_MOVE,
    MapCreature,
    VisibleCreatureTracker,
    _read_self_move_at,
    _select_self_moves,
    _self_move_stride,
    parse_c0_extended,
    parse_creature_appear,
    parse_self_moves_from_payload,
    resolve_self_pos_from_moves,
    should_track_named,
)
from client_cam_hp import (
    OPCODE_PLAYER_STATS,
    PLAYER_STATS_PACKET_LEN,
    PlayerStatsReading,
    parse_cam_payload,
    stats_from_player_stats_packet,
)

MAX_EVENTS = 10000
MAX_RAW_LINES = 20000
BOOTSTRAP_EVENT_LINES = 8000
VISIBLE_BOOTSTRAP_LINES = 2000
VISIBLE_LIVE_TAIL_LINES = 800
# Ventana temporal para releer nombres 0x6A del tail del .cam (10 min).
VISIBLE_LIVE_CAM_MS = 600_000
# Bytes del tail leídos en cada poll en vivo (debe cubrir la sesión reciente).
VISIBLE_LIVE_CHUNK_BYTES = 512 * 1024
CAM_MAX_POSITION_SCAN_BYTES = 32 * 1024 * 1024
MAX_EMBEDDED_SCAN_PAYLOAD = 8192

HIGHLIGHT_KINDS = frozenset(
    {
        "stats",
        "texto",
        "servidor",
        "login",
        "logout",
        "hechizo",
        "criatura",
        "json",
        "cap",
        "blob",
        "peticion",
        "saliente",
        "use_item",
        "jugador",
        "battle_sync",
        "mapa",
        "efecto",
        "tick",
        "paquete",
    }
)

# OpCodes frecuentes (entrantes <)
OP_TEXT_MESSAGE = 0xAA
OP_SERVER_MESSAGE = 0xB4
OP_LOGIN_MSG = 0xD3
OP_LOGOUT_MSG = 0xD4
OP_SPEECH = 0x8F
OP_CREATURE = OP_CREATURE_ADD
OP_MOVE = 0x6D
OP_CAPACITY = 0x84
OP_CLIENT_BLOB = 0x32
OP_PING = 0x1E
OP_USE_ITEM = 0x45
OP_MAP = 0x83

OPCODE_LABELS: dict[int, str] = {
    OPCODE_PLAYER_STATS: "stats",
    OP_TEXT_MESSAGE: "texto",
    OP_SERVER_MESSAGE: "servidor",
    OP_LOGIN_MSG: "login",
    OP_LOGOUT_MSG: "logout",
    OP_SPEECH: "hechizo",
    OP_CREATURE: "criatura",
    OP_MOVE: "movimiento",
    OP_CAPACITY: "cap",
    OP_CLIENT_BLOB: "blob",
    OP_PING: "ping",
    OP_USE_ITEM: "use_item",
    OP_CREATURE_TURN: "criatura",
    OP_CREATURE_MOVE: "criatura",
    OP_EXTENDED_CLIENT: "battle_sync",
    0x83: "mapa",
    0x82: "tick",
    0x8C: "efecto",
}


@dataclass
class CamEvent:
    at: float
    direction: str
    kind: str
    summary: str
    opcode: int | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "at": round(self.at, 3),
            "direction": self.direction,
            "kind": self.kind,
            "summary": self.summary,
            "opcode": self.opcode,
        }

    def format_line(self) -> str:
        arrow = "<<" if self.direction == "in" else ">>"
        tag = self.kind
        if self.opcode is not None:
            tag = f"{tag} 0x{self.opcode:02x}"
        ts = time.strftime("%H:%M:%S", time.localtime(self.at))
        return f"[{ts}] {arrow} {tag}: {self.summary}"


@dataclass
class CamAnnotatedLine:
    raw: str
    events: list[CamEvent]


@dataclass
class CamEventGroup:
    direction: str
    kind: str
    opcode: int | None
    label: str
    count: int = 0
    last_at: float = 0.0
    last_summary: str = ""
    samples: list[str] | None = None
    move_points: list[tuple[int, int]] | None = None

    def add(self, event: CamEvent) -> None:
        self.count += 1
        self.last_at = max(self.last_at, event.at)
        self.last_summary = event.summary
        if self.samples is None:
            self.samples = []
        if event.summary not in self.samples and len(self.samples) < 3:
            self.samples.append(event.summary)
        if self.kind == "movimiento":
            match = re.search(r"pos ~(\d+),(\d+)", event.summary)
            if match:
                if self.move_points is None:
                    self.move_points = []
                self.move_points.append((int(match.group(1)), int(match.group(2))))


def _ascii_runs(payload: bytes, min_len: int = 4) -> list[str]:
    runs: list[str] = []
    current: list[str] = []
    for byte in payload:
        if 32 <= byte < 127:
            current.append(chr(byte))
        else:
            if len(current) >= min_len:
                text = "".join(current).strip()
                if text and not re.fullmatch(r"[0-9a-fA-F]+", text):
                    runs.append(text)
            current = []
    if len(current) >= min_len:
        text = "".join(current).strip()
        if text and not re.fullmatch(r"[0-9a-fA-F]+", text):
            runs.append(text)
    return runs


def _pick_best_text(runs: list[str]) -> str | None:
    if not runs:
        return None
    scored = sorted(
        runs,
        key=lambda text: (len(text), " " in text, any(c.isalpha() for c in text)),
        reverse=True,
    )
    for text in scored:
        if len(text) >= 4 and any(c.isalpha() for c in text):
            return text[:120]
    return scored[0][:120] if scored else None


def _hex_preview(payload: bytes, limit: int = 24) -> str:
    shown = payload[:limit]
    hex_text = shown.hex(" ")
    if len(payload) > limit:
        return f"{len(payload)} bytes · hex {hex_text} ..."
    return f"{len(payload)} bytes · hex {hex_text}"


def cam_line_timestamp_ms(line: str) -> int | None:
    line = line.strip()
    if not line or line[0] not in "<>":
        return None
    parts = line.split(None, 2)
    if len(parts) < 3:
        return None
    try:
        return int(parts[1])
    except ValueError:
        return None


def anchor_cam_ms_from_lines(lines: list[str]) -> int:
    anchor_cam_ms = 0
    for row in lines:
        cam_ms = cam_line_timestamp_ms(row)
        if cam_ms is not None and cam_ms > anchor_cam_ms:
            anchor_cam_ms = cam_ms
    return anchor_cam_ms


def seen_at_from_cam_lines(
    lines: list[str],
    *,
    line: str,
    anchor_now: float | None = None,
    anchor_cam_ms: int | None = None,
) -> float:
    """Convierte timestamp interno del .cam a tiempo wall para filtros de frescura."""
    now = anchor_now if anchor_now is not None else time.time()
    if anchor_cam_ms is None:
        anchor_cam_ms = anchor_cam_ms_from_lines(lines)
    cam_ms = cam_line_timestamp_ms(line)
    if cam_ms is None or anchor_cam_ms <= 0:
        return now
    age_s = max(0.0, (anchor_cam_ms - cam_ms) / 1000.0)
    return now - age_s


def _cam_line_packet(line: str) -> tuple[str, bytes] | None:
    line = line.strip()
    if not line or line[0] not in "<>":
        return None

    direction = "in" if line.startswith("<") else "out"
    parts = line.split(" ", 2)
    if len(parts) < 3:
        return None

    payload = parse_cam_payload(parts[2])
    if not payload:
        return None
    return direction, payload


def packet_from_cam_line(line: str) -> tuple[str, bytes] | None:
    return _cam_line_packet(line)


def _json_summary_from_data(data: object) -> str | None:
    if not isinstance(data, dict):
        return None
    action = data.get("action")
    if not action:
        return None
    extra = ""
    payload = data.get("data")
    if isinstance(payload, dict) and payload:
        keys = list(payload.keys())[:4]
        extra = f" keys={','.join(str(key) for key in keys)}"
    elif isinstance(payload, list):
        extra = f" items={len(payload)}"
    elif isinstance(payload, str) and payload.strip():
        preview = payload.strip().replace("\n", " ")
        if len(preview) > 28:
            preview = preview[:28] + "..."
        extra = f" text={preview}"
    return f"action={action}{extra}"


def _parse_json_summaries(payload: bytes) -> list[str]:
    text = payload.decode("utf-8", errors="ignore")
    if "{" not in text:
        return []
    decoder = json.JSONDecoder()
    summaries: list[str] = []
    seen: set[str] = set()
    offset = 0
    while offset < len(text):
        start = text.find("{", offset)
        if start < 0:
            break
        try:
            data, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            offset = start + 1
            continue
        summary = _json_summary_from_data(data)
        if summary and summary not in seen:
            seen.add(summary)
            summaries.append(summary)
        offset = max(start + 1, end)
    return summaries


def _parse_use_item_packet(payload: bytes) -> str | None:
    if len(payload) < 18 or payload[0] != OP_USE_ITEM:
        return None
    to_x = int.from_bytes(payload[9:11], "little")
    to_y = int.from_bytes(payload[11:13], "little")
    item_sig = payload[13:17].hex()
    to_z = payload[17]
    return f"use → ({to_x},{to_y},z{to_z}) · item {item_sig}"


def _stats_summary(stats: PlayerStatsReading) -> str:
    parts = [f"HP {stats.hp}/{stats.hp_max}"]
    if stats.mana is not None:
        mm = stats.mana_max or "?"
        parts.append(f"mana {stats.mana}/{mm}")
    if stats.level is not None:
        parts.append(f"nv {stats.level}")
    return ", ".join(parts)


def _tail_group_key(event: CamEvent) -> tuple[str, str, int | None, str]:
    if event.kind == "movimiento":
        return event.direction, event.kind, event.opcode, "movimiento"
    if event.kind == "battle_sync":
        label = event.summary.split(":", 1)[0].strip()
        return event.direction, event.kind, event.opcode, label
    if event.kind in {"saliente", "paquete", "mapa", "efecto", "tick"}:
        opcode_label = f"0x{event.opcode:02x}" if event.opcode is not None else event.kind
        return event.direction, event.kind, event.opcode, opcode_label
    return event.direction, event.kind, event.opcode, event.summary


def _format_tail_group(group: CamEventGroup) -> str:
    arrow = "<<" if group.direction == "in" else ">>"
    tag = group.kind
    if group.opcode is not None:
        tag = f"{tag} 0x{group.opcode:02x}"
    ts = time.strftime("%H:%M:%S", time.localtime(group.last_at))

    if group.kind == "movimiento" and group.move_points:
        xs = [point[0] for point in group.move_points]
        ys = [point[1] for point in group.move_points]
        return (
            f"[{ts}] {arrow} {tag}: {group.count} eventos resumidos"
            f" · x {min(xs)}-{max(xs)}"
            f" · y {min(ys)}-{max(ys)}"
            f" · ultima {group.last_summary}"
        )

    if group.count == 1:
        return f"[{ts}] {arrow} {tag}: {group.last_summary}"

    sample_text = ""
    if group.samples:
        unique_samples = " | ".join(group.samples[:2])
        if unique_samples and unique_samples != group.last_summary:
            sample_text = f" · muestras {unique_samples}"
    return (
        f"[{ts}] {arrow} {tag}: {group.count} eventos resumidos"
        f" · ultimo {group.last_summary}{sample_text}"
    )


def _looks_like_coord(value: int) -> bool:
    return 0 < value <= 8191


def _looks_like_z(value: int) -> bool:
    return 0 <= value <= 15


def _embedded_move_packet(payload: bytes, offset: int) -> bytes | None:
    if _read_self_move_at(payload, offset) is None:
        return None
    size = _self_move_stride(payload, offset)
    if size <= 0:
        return None
    return payload[offset : offset + size]


def _embedded_creature_move_packet(payload: bytes, offset: int) -> bytes | None:
    remaining = len(payload) - offset
    if remaining < 7:
        return None
    opcode = payload[offset]
    if opcode in (OP_CREATURE_TURN, OP_CREATURE_MOVE) and remaining >= 13:
        from protocol_outbound import parse_creature_id_from_move

        probe = payload[offset : offset + min(remaining, 20)]
        if parse_creature_id_from_move(probe) is not None:
            x = int.from_bytes(probe[1:3], "little")
            y = int.from_bytes(probe[3:5], "little")
            z = probe[5]
            if _looks_like_coord(x) and _looks_like_coord(y) and _looks_like_z(z):
                size = 15 if remaining >= 15 else 14 if remaining >= 14 else 13
                return payload[offset : offset + size]
    if len(payload) - offset < 7:
        return None
    x = int.from_bytes(payload[offset + 1 : offset + 3], "little")
    y = int.from_bytes(payload[offset + 3 : offset + 5], "little")
    z = payload[offset + 5]
    stack = payload[offset + 6]
    if not (_looks_like_coord(x) and _looks_like_coord(y) and _looks_like_z(z)):
        return None
    if stack > 32:
        return None
    return payload[offset : offset + 7]


def _embedded_creature_packet(payload: bytes, offset: int) -> bytes | None:
    remaining = len(payload) - offset
    if remaining < 13:
        return None
    kind_byte = payload[offset + 7]
    if kind_byte not in (0x61, 0x62):
        return None
    x = int.from_bytes(payload[offset + 1 : offset + 3], "little")
    y = int.from_bytes(payload[offset + 3 : offset + 5], "little")
    z = payload[offset + 5]
    stack = payload[offset + 6]
    if not (_looks_like_coord(x) and _looks_like_coord(y) and _looks_like_z(z)):
        return None
    if stack > 10:
        return None
    min_probe = 17 if (
        kind_byte == 0x61
        and remaining >= 12
        and payload[offset + 8 : offset + 12] == b"\x00\x00\x00\x00"
    ) else 13
    if remaining < min_probe:
        return None
    probe = payload[offset : offset + min(remaining, 96)]
    if parse_creature_appear(probe) is None:
        return None
    return probe


def _embedded_stats_packet(payload: bytes, offset: int) -> bytes | None:
    remaining = len(payload) - offset
    if remaining < PLAYER_STATS_PACKET_LEN:
        return None
    probe = payload[offset : offset + PLAYER_STATS_PACKET_LEN]
    if stats_from_player_stats_packet(probe) is None:
        return None
    return probe


def _embedded_c0_packet(payload: bytes, offset: int) -> bytes | None:
    remaining = len(payload) - offset
    if remaining < 4:
        return None
    sub = payload[offset + 1]
    if sub in (C0_SUB_HOTKEY_PRE, C0_SUB_HOTKEY_POST):
        size = 4
    elif sub == C0_SUB_BATTLE_ADD:
        size = 6
    elif sub in (C0_SUB_BATTLE_HOVER, C0_SUB_BATTLE_TARGET):
        size = 7
    else:
        return None
    if remaining < size:
        return None
    probe = payload[offset : offset + size]
    if parse_c0_extended(probe) is None:
        return None
    return probe


def _embedded_use_item_packet(payload: bytes, offset: int) -> bytes | None:
    remaining = len(payload) - offset
    if remaining < 18:
        return None
    probe = payload[offset : offset + 18]
    if _parse_use_item_packet(probe) is None:
        return None
    return probe


def _embedded_packets_from_payload(payload: bytes) -> list[bytes]:
    if len(payload) < 12 or payload[0] == OP_CLIENT_BLOB:
        return []
    if len(payload) > MAX_EMBEDDED_SCAN_PAYLOAD:
        return []
    if payload[0] not in (
        OP_MOVE,
        OP_CREATURE_MOVE,
        OP_CREATURE_ADD,
        OP_CREATURE_TURN,
        OP_EXTENDED_CLIENT,
        OP_USE_ITEM,
        OP_MAP,
    ) and len(payload) > 256:
        return []

    packets: list[bytes] = []
    offset = 1
    while offset < len(payload):
        opcode = payload[offset]
        packet: bytes | None = None
        if opcode == OP_MOVE:
            if payload[0] == OP_MOVE:
                # Bloques 0x6D extra en el mismo frame son otras criaturas, no el jugador.
                offset += 1
                continue
            packet = _embedded_move_packet(payload, offset)
        elif opcode == OP_CREATURE_MOVE:
            packet = _embedded_creature_move_packet(payload, offset)
        elif opcode == OP_CREATURE_TURN:
            packet = _embedded_creature_move_packet(payload, offset)
            if packet is None:
                packet = _embedded_creature_packet(payload, offset)
        elif opcode == OP_CREATURE_ADD:
            packet = _embedded_creature_packet(payload, offset)
        elif opcode == OPCODE_PLAYER_STATS:
            packet = _embedded_stats_packet(payload, offset)
        elif opcode == OP_EXTENDED_CLIENT:
            packet = _embedded_c0_packet(payload, offset)
        elif opcode == OP_USE_ITEM:
            packet = _embedded_use_item_packet(payload, offset)
        if packet is None:
            offset += 1
            continue
        packets.append(packet)
        offset += max(1, len(packet))
    return packets


def _collect_self_moves_from_lines(lines: list[str]) -> list[tuple[int, int, int]]:
    moves: list[tuple[int, int, int]] = []
    for line in lines:
        if not line.lstrip().startswith("<"):
            continue
        packets = packets_from_cam_line(line)
        if not packets:
            continue
        direction, payload = packets[0]
        if direction != "in" or not payload or payload[0] != OP_SELF_MOVE:
            continue
        moves.extend(parse_self_moves_from_payload(payload))
    return moves


def last_self_pos_from_cam_lines(lines: list[str]) -> tuple[int, int, int] | None:
    """Ultima posicion 0x6D coherente (resolve_self_pos_from_moves filtra z fantasma)."""
    moves = _collect_self_moves_from_lines(lines)
    if not moves:
        return None
    resolved = resolve_self_pos_from_moves(moves)
    return resolved if resolved is not None else moves[-1]


def last_self_pos_from_cam_file(
    path: Path,
    *,
    chunk_bytes: int = 512 * 1024,
    max_scan_bytes: int = CAM_MAX_POSITION_SCAN_BYTES,
) -> tuple[int, int, int] | None:
    """Ultima posicion 0x6D coherente en el .cam (escaneo amplio como stats)."""
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size <= 0:
        return None

    scan_cap = size if max_scan_bytes is None else min(size, max_scan_bytes)
    start = max(0, size - scan_cap)
    try:
        with path.open("rb") as handle:
            handle.seek(start)
            data = handle.read(size - start)
    except OSError:
        return None

    text = data.decode("utf-8", errors="ignore")
    if start > 0 and text:
        text = text.split("\n", 1)[-1]
    return last_self_pos_from_cam_lines(text.splitlines())


def collect_latest_players_from_lines(lines: list[str]) -> dict[str, MapCreature]:
    """Replay 0x6A/0x6C del tramo .cam → última posición por nombre."""
    return replay_named_creatures_from_lines(lines)


def replay_named_creatures_from_lines(lines: list[str]) -> dict[str, MapCreature]:
    """Reconstruye entidades nombradas reproduciendo el tramo (incluye 0x6C y 0x6A embebidos)."""
    from client_cam_creatures import VisibleCreatureTracker, should_track_named

    tracker = VisibleCreatureTracker()
    anchor_now = time.time()
    anchor_cam_ms = anchor_cam_ms_from_lines(lines)

    for line in lines:
        if not line.lstrip().startswith("<"):
            continue
        seen_at = seen_at_from_cam_lines(
            lines,
            line=line,
            anchor_now=anchor_now,
            anchor_cam_ms=anchor_cam_ms,
        )
        for direction, payload in packets_from_cam_line(line):
            if direction != "in" or not payload:
                continue
            tracker.ingest_packet("in", payload, now=seen_at, update_self_pos=False)

    return {
        key: creature
        for key, creature in tracker.by_name.items()
        if should_track_named(creature)
    }


def _visible_lines_from_cam_chunk(lines: list[str]) -> list[str]:
    """Líneas del chunk .cam usadas para refrescar entidades con nombre (sin cap 800)."""
    if not lines:
        return []
    anchor_cam_ms = anchor_cam_ms_from_lines(lines)
    cam_cutoff = (
        anchor_cam_ms - VISIBLE_LIVE_CAM_MS if anchor_cam_ms > VISIBLE_LIVE_CAM_MS else 0
    )
    visible: list[str] = []
    for line in lines:
        cam_ms = cam_line_timestamp_ms(line)
        if cam_ms is not None and cam_ms < cam_cutoff:
            continue
        visible.append(line)
    return visible or lines[-max(VISIBLE_LIVE_TAIL_LINES, 80) :]


def sync_visible_players_from_cam_file(
    tracker: VisibleCreatureTracker,
    path: Path,
    *,
    chunk_bytes: int = VISIBLE_LIVE_CHUNK_BYTES,
    tail_lines: int = VISIBLE_LIVE_TAIL_LINES,
    live_snapshot: bool = True,
) -> int:
    """Relee entidades con nombre (0x6A/0x6C) del tail del .cam para refrescar la ventana en vivo.

    Fusiona con el tracker existente: no borra nombres que siguen en memoria pero
    ya no aparecen en las últimas líneas nuevas del .cam.
    """
    try:
        size = path.stat().st_size
    except OSError:
        return 0
    if size <= 0:
        return 0

    start = max(0, size - chunk_bytes)
    try:
        with path.open("rb") as handle:
            handle.seek(start)
            data = handle.read(size - start)
    except OSError:
        return 0

    text = data.decode("utf-8", errors="ignore")
    if start > 0 and text:
        text = text.split("\n", 1)[-1]
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return 0

    visible_lines = _visible_lines_from_cam_chunk(lines)
    anchor_now = time.time()

    latest = replay_named_creatures_from_lines(visible_lines)
    if live_snapshot:
        for creature in latest.values():
            creature.last_seen = anchor_now
    updated = tracker.merge_players_snapshot(latest)

    for line in visible_lines:
        for direction, payload in packets_from_cam_line(line):
            if direction != "out" or not payload or payload[0] != OP_EXTENDED_CLIENT:
                continue
            tracker.ingest_packet(
                direction,
                payload,
                now=anchor_now,
                update_self_pos=False,
            )

    from client_cam_creatures import PLAYERS_NEARBY_MAX_AGE_SEC

    tracker.prune_stale(now=anchor_now, max_age=PLAYERS_NEARBY_MAX_AGE_SEC)
    return updated


def packets_from_cam_line(line: str) -> list[tuple[str, bytes]]:
    packet = _cam_line_packet(line)
    if packet is None:
        return []
    direction, payload = packet
    packets = [packet]
    for embedded in _embedded_packets_from_payload(payload):
        packets.append((direction, embedded))
    return packets


def _events_from_packet(
    direction: str,
    payload: bytes,
    *,
    last_stats_key: str | None = None,
) -> tuple[list[CamEvent], PlayerStatsReading | None, str | None]:
    opcode = payload[0]
    now = time.time()
    events: list[CamEvent] = []
    new_stats: PlayerStatsReading | None = None
    new_key = last_stats_key

    if direction == "in" and opcode == OPCODE_PLAYER_STATS:
        stats = stats_from_player_stats_packet(payload)
        if stats is not None:
            new_stats = stats
            key = _stats_summary(stats)
            if key != last_stats_key:
                new_key = key
                events.append(
                    CamEvent(
                        at=now,
                        direction=direction,
                        kind="stats",
                        summary=key,
                        opcode=opcode,
                    )
                )
        return events, new_stats, new_key

    if opcode == OP_PING:
        return [], new_stats, new_key

    if direction == "out" and opcode == OPCODE_PLAYER_STATS and len(payload) <= 6:
        events.append(
            CamEvent(
                at=now,
                direction=direction,
                kind="peticion",
                summary="stats cliente",
                opcode=opcode,
            )
        )
        return events, new_stats, new_key

    if opcode == OP_CLIENT_BLOB:
        summaries = _parse_json_summaries(payload)
        if summaries:
            for summary in summaries:
                events.append(
                    CamEvent(
                        at=now,
                        direction=direction,
                        kind="json",
                        summary=summary,
                        opcode=opcode,
                    )
                )
        return events, new_stats, new_key

    if direction == "in" and opcode == OP_MOVE and len(payload) >= 5:
        return events, new_stats, new_key

    if direction == "out" and opcode == OP_USE_ITEM:
        summary = _parse_use_item_packet(payload)
        if summary:
            events.append(
                CamEvent(
                    at=now,
                    direction=direction,
                    kind="use_item",
                    summary=summary,
                    opcode=opcode,
                )
            )
            return events, new_stats, new_key

    if direction == "in" and opcode in (OP_CREATURE_ADD, OP_CREATURE_TURN):
        creature = parse_creature_appear(payload)
        if creature is not None and creature.is_player and not creature.name.startswith("criatura#"):
            events.append(
                CamEvent(
                    at=now,
                    direction=direction,
                    kind="jugador",
                    summary=creature.summary(),
                    opcode=opcode,
                )
            )
            return events, new_stats, new_key
        if creature is not None and not creature.is_player:
            text = creature.name
            if text and not text.startswith("criatura#"):
                events.append(
                    CamEvent(
                        at=now,
                        direction=direction,
                        kind="criatura",
                        summary=text,
                        opcode=opcode,
                    )
                )
                return events, new_stats, new_key

    if direction == "out" and opcode == OP_EXTENDED_CLIENT:
        c0 = parse_c0_extended(payload)
        if c0 is not None:
            label, detail = c0
            if label == "battle_add":
                return events, new_stats, new_key
            summary = detail or label
            events.append(
                CamEvent(
                    at=now,
                    direction=direction,
                    kind="battle_sync",
                    summary=f"{label}: {summary}" if detail else label,
                    opcode=opcode,
                )
            )
            return events, new_stats, new_key

    if direction == "in" and opcode == OP_CAPACITY:
        text = _pick_best_text(_ascii_runs(payload[1:], min_len=2))
        if text:
            events.append(
                CamEvent(
                    at=now,
                    direction=direction,
                    kind="cap",
                    summary=text,
                    opcode=opcode,
                )
            )
            return events, new_stats, new_key

    kind = OPCODE_LABELS.get(opcode, f"op{opcode:02x}")
    if direction == "in" and opcode in (OP_CREATURE_ADD, OP_CREATURE_TURN):
        creature = parse_creature_appear(payload)
        if creature is not None and creature.is_player:
            events.append(
                CamEvent(
                    at=now,
                    direction=direction,
                    kind="jugador",
                    summary=creature.summary(),
                    opcode=opcode,
                )
            )
            return events, new_stats, new_key
    text = _pick_best_text(_ascii_runs(payload[1:]))
    if text:
        if opcode in (OP_CREATURE_ADD, OP_CREATURE_TURN, OP_CREATURE_MOVE) and len(text) > 48:
            text = text[:48] + "…"
        events.append(
            CamEvent(
                at=now,
                direction=direction,
                kind=kind,
                summary=text,
                opcode=opcode,
            )
        )
        return events, new_stats, new_key

    if direction == "out":
        fallback_kind = "saliente"
    elif kind.startswith("op"):
        fallback_kind = "paquete"
    else:
        fallback_kind = kind

    events.append(
        CamEvent(
            at=now,
            direction=direction,
            kind=fallback_kind,
            summary=_hex_preview(payload, limit=48),
            opcode=opcode,
        )
    )
    return events, new_stats, new_key


def events_from_cam_line(
    line: str,
    *,
    last_stats_key: str | None = None,
) -> tuple[list[CamEvent], PlayerStatsReading | None, str | None]:
    packets = packets_from_cam_line(line)
    if not packets:
        return [], None, last_stats_key

    events: list[CamEvent] = []
    latest_stats: PlayerStatsReading | None = None
    current_key = last_stats_key
    seen: set[tuple[str, str, str, int | None]] = set()
    for direction, payload in packets:
        packet_events, stats, current_key = _events_from_packet(
            direction,
            payload,
            last_stats_key=current_key,
        )
        if stats is not None:
            latest_stats = stats
        for event in packet_events:
            signature = (event.direction, event.kind, event.summary, event.opcode)
            if signature in seen:
                continue
            seen.add(signature)
            events.append(event)
    return events, latest_stats, current_key


class CamEventLog:
    def __init__(
        self,
        max_events: int = MAX_EVENTS,
        persistence: CamHistoryWriter | None = None,
    ) -> None:
        self._events: deque[CamEvent] = deque(maxlen=max_events)
        self._raw_lines: deque[str] = deque(maxlen=max(MAX_RAW_LINES, max_events))
        self._annotated_lines: deque[CamAnnotatedLine] = deque(maxlen=max(MAX_RAW_LINES, max_events))
        self._packet_counts: Counter[tuple[str, int]] = Counter()
        self._last_stats_key: str | None = None
        self._seen_text: deque[str] = deque(maxlen=80)
        self._last_move: tuple[int, int, int] | None = None
        self._last_move_at = 0.0
        self._stats_packets_seen = 0
        self._skip_move = False
        self._source_path = ""
        self.visible = VisibleCreatureTracker()
        self.persistence = persistence if persistence is not None else CamHistoryWriter()
        self.on_guard_signal: Callable[..., None] | None = None
        self.on_player_appeared: Callable[[MapCreature], None] | None = None
        self._pending_guard_signals: list[tuple[MapCreature | None, int | None, bytes | None]] = []

    def _emit_guard_signal(
        self,
        creature: MapCreature | None,
        opcode: int | None,
        payload: bytes | None,
    ) -> None:
        self._pending_guard_signals.append((creature, opcode, payload))

    def drain_guard_signals(self) -> list[tuple[MapCreature | None, int | None, bytes | None]]:
        pending = self._pending_guard_signals
        self._pending_guard_signals = []
        return pending

    def clear(self) -> None:
        self._events.clear()
        self._raw_lines.clear()
        self._annotated_lines.clear()
        self._packet_counts.clear()
        self._last_stats_key = None
        self._seen_text.clear()
        self._last_move = None
        self._last_move_at = 0.0
        self._stats_packets_seen = 0
        self.visible.clear()
        self._pending_guard_signals = []

    def reset_cam_source(self) -> None:
        self._source_path = ""
        self.persistence.clear_source()

    def set_cam_source(self, path: Path | str | None, *, force_new_session: bool = False) -> None:
        self._source_path = str(path) if path else ""
        self.persistence.set_cam_file(path, force_new_session=force_new_session)

    def source_path(self) -> str:
        return self._source_path

    def record_stats_snapshot(
        self,
        stats: PlayerStatsReading,
        *,
        packets_seen: int = 0,
        source: str = "live",
        force: bool = False,
    ) -> bool:
        return self.persistence.record_stats(
            stats.as_dict(),
            packets_seen=packets_seen,
            source=source,
            force=force,
        )

    def _maybe_move_event(self, payload: bytes, *, now: float) -> CamEvent | None:
        if not payload or payload[0] != OP_SELF_MOVE:
            return None
        move = self._parse_self_move(payload, now=now)
        if move is None:
            return None
        if self._skip_move:
            return None
        x, y, z, seen_at = move
        if self._last_move is not None:
            lx, ly, lz = self._last_move
            if (x, y, z) == (lx, ly, lz):
                return None
        self._last_move = (x, y, z)
        self._last_move_at = seen_at
        return CamEvent(
            at=seen_at,
            direction="in",
            kind="movimiento",
            summary=f"pos ({x},{y},z{z})",
            opcode=OP_MOVE,
        )

    def _parse_self_move(self, payload: bytes, *, now: float) -> tuple[int, int, int, float] | None:
        if not self.visible.apply_self_moves_from_payload(payload, seen_at=now):
            return None
        x, y, z = self.visible.self_pos  # type: ignore[misc]
        return x, y, z, now

    def _ingest_packets(
        self,
        packets: list[tuple[str, bytes]],
        *,
        persist: bool,
        update_visible: bool = True,
        update_self_pos: bool = True,
        seen_at: float | None = None,
    ) -> tuple[PlayerStatsReading | None, list[CamEvent]]:
        latest_stats: PlayerStatsReading | None = None
        line_seen: set[tuple[str, str, str, int | None]] = set()
        line_events: list[CamEvent] = []
        now = seen_at if seen_at is not None else time.time()

        for direction, payload in packets:
            if not payload:
                continue
            self._packet_counts[(direction, payload[0])] += 1

            if (
                persist
                and direction == "in"
                and payload[0] in (OP_CREATURE_ADD, OP_CREATURE_TURN)
            ):
                self._emit_guard_signal(None, payload[0], payload)

            move_event = None
            if update_self_pos and direction == "in" and payload[0] == OP_SELF_MOVE:
                move_event = self._maybe_move_event(payload, now=now)
            packet_events, stats, self._last_stats_key = _events_from_packet(
                direction,
                payload,
                last_stats_key=self._last_stats_key,
            )
            if move_event is not None:
                packet_events.append(move_event)

            if update_visible:
                creature_changes = self.visible.ingest_packet(
                    direction, payload, now=now, update_self_pos=update_self_pos
                )
            elif update_self_pos and direction == "in" and payload[0] == OP_SELF_MOVE:
                creature_changes = []
                self.visible.apply_self_moves_from_payload(payload, seen_at=now)
            else:
                creature_changes = []

            for change in creature_changes:
                creature = change.creature
                if not should_track_named(creature):
                    continue
                if persist and change.is_new:
                    self._emit_guard_signal(creature, None, None)
                prefix = "" if change.is_new else "↻ "
                kind = "jugador" if creature.is_player else "criatura"
                packet_events.append(
                    CamEvent(
                        at=now,
                        direction="in",
                        kind=kind,
                        summary=f"{prefix}{creature.summary()}",
                        opcode=OP_CREATURE_ADD if change.is_new else OP_CREATURE_MOVE,
                    )
                )

            for event in packet_events:
                signature = (event.direction, event.kind, event.summary, event.opcode)
                if signature in line_seen:
                    continue
                line_seen.add(signature)
                if persist:
                    self.persistence.record_event(event.as_dict(), source="live")
                if event.kind in (
                    "texto",
                    "servidor",
                    "hechizo",
                    "login",
                    "logout",
                    "criatura",
                ):
                    if event.summary in self._seen_text:
                        continue
                    self._seen_text.append(event.summary)
                self._events.append(event)
                line_events.append(event)

            if stats is not None:
                latest_stats = stats
                self._stats_packets_seen += 1
                if persist:
                    self.record_stats_snapshot(
                        stats,
                        packets_seen=self._stats_packets_seen,
                        source="live",
                    )

        return latest_stats, line_events

    def ingest_line(self, line: str, *, seen_at: float | None = None) -> PlayerStatsReading | None:
        raw = line.strip()
        if raw:
            self._raw_lines.append(raw)
        latest_stats, events = self._ingest_packets(
            packets_from_cam_line(line),
            persist=True,
            seen_at=seen_at,
        )
        if raw:
            self._annotated_lines.append(CamAnnotatedLine(raw=raw, events=events))
        return latest_stats

    def bootstrap_file(self, lines: list[str], *, tail: int = BOOTSTRAP_EVENT_LINES) -> None:
        self._skip_move = True
        self._events.clear()
        self._raw_lines.clear()
        self._annotated_lines.clear()
        self._packet_counts.clear()
        self._last_stats_key = None
        self._seen_text.clear()
        self._last_move = None
        self._last_move_at = 0.0
        self._stats_packets_seen = 0
        self.visible.clear()
        for line in lines[-max(tail, 80) :]:
            raw = line.strip()
            if raw:
                self._raw_lines.append(raw)
        last_stats: PlayerStatsReading | None = None
        anchor_now = time.time()
        for line in lines:
            raw = line.strip()
            packet_stats, events = self._ingest_packets(
                packets_from_cam_line(line),
                persist=False,
                update_visible=False,
            )
            if raw:
                self._annotated_lines.append(CamAnnotatedLine(raw=raw, events=events))
            if packet_stats is not None:
                last_stats = packet_stats
        visible_lines = _visible_lines_from_cam_chunk(lines)
        anchor_now = time.time()
        anchor_cam_ms = anchor_cam_ms_from_lines(visible_lines)
        for line in visible_lines:
            seen_at = seen_at_from_cam_lines(
                visible_lines,
                line=line,
                anchor_now=anchor_now,
                anchor_cam_ms=anchor_cam_ms,
            )
            self._ingest_packets(
                packets_from_cam_line(line),
                persist=False,
                update_visible=True,
                update_self_pos=False,
                seen_at=seen_at,
            )
        self.visible.prune_stale(now=anchor_now)
        pos = last_self_pos_from_cam_lines(lines)
        if pos is None and self._source_path:
            pos = last_self_pos_from_cam_file(Path(self._source_path))
        if pos is not None:
            self.visible.set_self_pos(*pos, seen_at=anchor_now)
        self._skip_move = False
        if last_stats is not None:
            self.record_stats_snapshot(
                last_stats,
                packets_seen=self._stats_packets_seen,
                source="bootstrap",
                force=True,
            )

    def _format_opcode_summary(self, limit: int = 24) -> list[str]:
        rows: list[str] = []
        if not self._packet_counts:
            return rows
        items = sorted(
            self._packet_counts.items(),
            key=lambda item: (-item[1], item[0][0], item[0][1]),
        )
        for (direction, opcode), count in items[:limit]:
            arrow = "<<" if direction == "in" else ">>"
            label = OPCODE_LABELS.get(opcode, "paquete")
            rows.append(f"{arrow} 0x{opcode:02x} {label}: {count}")
        return rows

    def format_verbose(
        self,
        *,
        event_limit: int | None = None,
        raw_limit: int | None = None,
        opcode_limit: int = 24,
    ) -> str:
        lines: list[str] = []
        source = self._source_path or "—"
        lines.append(f"Archivo CAM: {source}")
        lines.append(f"Eventos parseados en memoria: {len(self._events)}")
        lines.append(f"Lineas raw en memoria: {len(self._raw_lines)}")
        lines.append(f"Paquetes 0xA0 vistos: {self._stats_packets_seen}")
        opcode_rows = self._format_opcode_summary(limit=opcode_limit)
        if opcode_rows:
            lines.extend(["", "Opcodes frecuentes:"])
            lines.extend(opcode_rows)

        player_rows = self.visible.format_players_section(live=True)
        if player_rows:
            lines.extend(["", *player_rows])

        lines.extend(["", "Eventos parseados:"])
        event_rows = [event.format_line() for event in self._events]
        if event_limit is not None and event_limit > 0:
            if len(event_rows) > event_limit:
                lines.append(f"[mostrando ultimos {event_limit} de {len(event_rows)} eventos]")
                event_rows = event_rows[-event_limit:]
        if event_rows:
            lines.extend(event_rows)
        else:
            lines.append("[sin eventos parseados]")

        lines.extend(["", "Lineas raw:"])
        raw_rows = list(self._raw_lines)
        if raw_limit is not None and raw_limit > 0:
            if len(raw_rows) > raw_limit:
                lines.append(f"[mostrando ultimas {raw_limit} de {len(raw_rows)} lineas raw]")
                raw_rows = raw_rows[-raw_limit:]
        if raw_rows:
            lines.extend(raw_rows)
        else:
            lines.append("[sin lineas raw]")
        return "\n".join(lines)

    def format_annotated(self, *, raw_limit: int | None = None, opcode_limit: int = 64) -> str:
        lines: list[str] = []
        source = self._source_path or "—"
        lines.append(f"Archivo CAM: {source}")
        lines.append(f"Eventos parseados en memoria: {len(self._events)}")
        lines.append(f"Lineas raw en memoria: {len(self._raw_lines)}")
        lines.append(f"Paquetes 0xA0 vistos: {self._stats_packets_seen}")

        opcode_rows = self._format_opcode_summary(limit=opcode_limit)
        if opcode_rows:
            lines.extend(["", "Opcodes frecuentes:"])
            lines.extend(opcode_rows)

        lines.extend(["", "Trafico anotado:"])
        annotated_rows = list(self._annotated_lines)
        if raw_limit is not None and raw_limit > 0 and len(annotated_rows) > raw_limit:
            lines.append(
                f"[mostrando ultimas {raw_limit} de {len(annotated_rows)} lineas del buffer]"
            )
            annotated_rows = annotated_rows[-raw_limit:]
        if not annotated_rows:
            lines.append("[sin lineas raw]")
            return "\n".join(lines)

        for row in annotated_rows:
            lines.append(row.raw)
            for event in row.events:
                lines.append(f"  -> {event.format_line()}")
        return "\n".join(lines)

    def format_players_live(
        self,
        *,
        cam_live: bool | None = None,
        cam_stale_seconds: float = 0.0,
        poll_interval: float | None = None,
    ) -> str:
        """Texto completo de la ventana Ramonia — Jugadores y posición."""
        from client_cam_creatures import LIVE_PLAYERS_MAX_AGE_SEC

        now = time.time()
        lines: list[str] = []
        source = self._source_path or "—"
        cam_name = Path(source).name if source not in ("", "—") else "—"
        live_tag = "CAM vivo" if cam_live else "CAM quieto" if cam_live is False else "CAM"
        lines.append(f"Archivo: {cam_name} · {live_tag}")
        updated = f"Actualizado: {time.strftime('%H:%M:%S', time.localtime(now))}"
        if poll_interval is not None:
            updated += f" · poll ~{poll_interval:.2f}s"
        lines.append(updated)
        lines.append(f"Stats 0xA0: {self._stats_packets_seen} paquetes")
        lines.append("")
        lines.extend(
            self.visible.format_on_screen_live(
                now=now,
                max_age=LIVE_PLAYERS_MAX_AGE_SEC,
                cam_live=cam_live,
                cam_stale_seconds=cam_stale_seconds,
            )
        )
        return "\n".join(lines)

    def format_all(self) -> str:
        if not self._events:
            if self._raw_lines:
                return "\n".join(self._raw_lines)
            return "Sin eventos aun. Activa CAM y juega para ver acciones del protocolo."
        return "\n".join(event.format_line() for event in self._events)

    def format_tail(self, limit: int = 35) -> str:
        from client_cam_creatures import LIVE_PLAYERS_MAX_AGE_SEC

        now = time.time()
        player_header = self.visible.format_on_screen_live(
            now=now,
            max_age=LIVE_PLAYERS_MAX_AGE_SEC,
        )
        if not self._events:
            if self._raw_lines:
                body = "\n".join(list(self._raw_lines)[-limit:])
                return "\n".join([*player_header, "", body])
            return "\n".join(
                [
                    *player_header,
                    "",
                    "Sin eventos aun. Activa CAM y juega para ver acciones del protocolo.",
                ]
            )
        rows = list(self._events)[-limit:]
        lines = [
            *player_header,
            "",
            f"— ultimos {len(rows)} de {len(self._events)} eventos —",
        ]
        lines.extend(event.format_line() for event in rows)
        if len(self._events) > limit:
            lines.append(f"[{len(self._events) - limit} eventos anteriores omitidos]")
        return "\n".join(lines)

    def event_count(self) -> int:
        return len(self._events)
