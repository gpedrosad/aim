"""Lector de eventos del protocolo en archivos .cam (sin captura de pantalla)."""

from __future__ import annotations

import json
import re
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from cam_persistence import CamHistoryWriter
from client_cam_hp import (
    OPCODE_PLAYER_STATS,
    PlayerStatsReading,
    parse_cam_payload,
    stats_from_player_stats_packet,
)

MAX_EVENTS = 200
BOOTSTRAP_EVENT_LINES = 400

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
    }
)

# OpCodes frecuentes (entrantes <)
OP_TEXT_MESSAGE = 0xAA
OP_SERVER_MESSAGE = 0xB4
OP_LOGIN_MSG = 0xD3
OP_LOGOUT_MSG = 0xD4
OP_SPEECH = 0x8F
OP_CREATURE = 0x6A
OP_MOVE = 0x6D
OP_CAPACITY = 0x84
OP_CLIENT_BLOB = 0x32
OP_PING = 0x1E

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
    0x6B: "criatura",
    0x6C: "criatura",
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


def _parse_outgoing_json(payload: bytes) -> str | None:
    text = payload.decode("utf-8", errors="ignore")
    start = text.find("{")
    if start < 0:
        return None
    try:
        data = json.loads(text[start:])
    except json.JSONDecodeError:
        return None
    action = data.get("action")
    if not action:
        return None
    extra = ""
    if isinstance(data.get("data"), dict) and data["data"]:
        keys = list(data["data"].keys())[:3]
        extra = f" keys={','.join(keys)}"
    elif isinstance(data.get("data"), list):
        extra = f" items={len(data['data'])}"
    return f"action={action}{extra}"


def _stats_summary(stats: PlayerStatsReading) -> str:
    parts = [f"HP {stats.hp}/{stats.hp_max}"]
    if stats.mana is not None:
        mm = stats.mana_max or "?"
        parts.append(f"mana {stats.mana}/{mm}")
    if stats.level is not None:
        parts.append(f"nv {stats.level}")
    return ", ".join(parts)


def events_from_cam_line(
    line: str,
    *,
    last_stats_key: str | None = None,
) -> tuple[list[CamEvent], PlayerStatsReading | None, str | None]:
    line = line.strip()
    if not line or line[0] not in "<>":
        return [], None, last_stats_key

    direction = "in" if line.startswith("<") else "out"
    parts = line.split(" ", 2)
    if len(parts) < 3:
        return [], None, last_stats_key

    payload = parse_cam_payload(parts[2])
    if not payload:
        return [], None, last_stats_key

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

    if direction == "out" and opcode == OP_CLIENT_BLOB:
        summary = _parse_outgoing_json(payload)
        if summary:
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
    text = _pick_best_text(_ascii_runs(payload[1:]))
    if text:
        if opcode in (OP_CREATURE, 0x6B, 0x6C) and len(text) > 48:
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

    if len(payload) > 120 and opcode == OP_CLIENT_BLOB:
        events.append(
            CamEvent(
                at=now,
                direction=direction,
                kind="blob",
                summary=f"{len(payload)} bytes",
                opcode=opcode,
            )
        )
    return events, new_stats, new_key


class CamEventLog:
    def __init__(
        self,
        max_events: int = MAX_EVENTS,
        persistence: CamHistoryWriter | None = None,
    ) -> None:
        self._events: deque[CamEvent] = deque(maxlen=max_events)
        self._last_stats_key: str | None = None
        self._seen_text: deque[str] = deque(maxlen=80)
        self._last_move: tuple[int, int] | None = None
        self._last_move_at = 0.0
        self._stats_packets_seen = 0
        self._skip_move = False
        self.persistence = persistence if persistence is not None else CamHistoryWriter()

    def clear(self) -> None:
        self._events.clear()
        self._last_stats_key = None
        self._seen_text.clear()
        self._last_move = None
        self._last_move_at = 0.0
        self._stats_packets_seen = 0

    def reset_cam_source(self) -> None:
        self.persistence.clear_source()

    def set_cam_source(self, path: Path | str | None, *, force_new_session: bool = False) -> None:
        self.persistence.set_cam_file(path, force_new_session=force_new_session)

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

    def _maybe_move_event(self, line: str) -> CamEvent | None:
        if self._skip_move:
            return None
        line = line.strip()
        if not line.startswith("< "):
            return None
        parts = line.split(" ", 2)
        if len(parts) < 3:
            return None
        payload = parse_cam_payload(parts[2])
        if not payload or payload[0] != OP_MOVE or len(payload) < 5:
            return None
        x = int.from_bytes(payload[1:3], "little")
        y = int.from_bytes(payload[3:5], "little")
        now = time.time()
        if self._last_move is not None:
            lx, ly = self._last_move
            if abs(x - lx) + abs(y - ly) < 3 and (now - self._last_move_at) < 2.0:
                return None
        self._last_move = (x, y)
        self._last_move_at = now
        return CamEvent(
            at=now,
            direction="in",
            kind="movimiento",
            summary=f"pos ~{x},{y}",
            opcode=OP_MOVE,
        )

    def ingest_line(self, line: str) -> PlayerStatsReading | None:
        move_event = self._maybe_move_event(line)
        events, stats, self._last_stats_key = events_from_cam_line(
            line,
            last_stats_key=self._last_stats_key,
        )
        if move_event is not None:
            events.append(move_event)
        for event in events:
            self.persistence.record_event(event.as_dict(), source="live")
            if event.kind in ("texto", "servidor", "hechizo", "login", "logout", "criatura"):
                if event.summary in self._seen_text:
                    continue
                self._seen_text.append(event.summary)
            self._events.append(event)
        if stats is not None:
            self._stats_packets_seen += 1
            self.record_stats_snapshot(stats, packets_seen=self._stats_packets_seen, source="live")
        return stats

    def bootstrap_file(self, lines: list[str], *, tail: int = BOOTSTRAP_EVENT_LINES) -> None:
        self._skip_move = True
        highlights: list[CamEvent] = []
        last_stats: PlayerStatsReading | None = None
        for line in lines:
            events, stats, self._last_stats_key = events_from_cam_line(
                line,
                last_stats_key=self._last_stats_key,
            )
            if stats is not None:
                last_stats = stats
            for event in events:
                if event.kind not in HIGHLIGHT_KINDS:
                    continue
                if event.kind in ("texto", "servidor", "hechizo", "login", "logout", "criatura"):
                    if event.summary in self._seen_text:
                        continue
                    self._seen_text.append(event.summary)
                highlights.append(event)
        self._events.clear()
        for event in highlights[-MAX_EVENTS:]:
            self._events.append(event)
        self._skip_move = False
        if last_stats is not None:
            self.record_stats_snapshot(last_stats, source="bootstrap", force=True)

    def format_tail(self, limit: int = 35) -> str:
        if not self._events:
            return "Sin eventos aun. Activa CAM y juega para ver acciones del protocolo."
        rows = list(self._events)
        highlights = [event for event in rows if event.kind in HIGHLIGHT_KINDS]
        moves = [event for event in rows if event.kind == "movimiento"]
        chosen = highlights[-max(limit - 6, 12) :] + moves[-6:]
        if len(chosen) < 8:
            chosen = rows[-limit:]
        else:
            chosen = chosen[-limit:]
        return "\n".join(event.format_line() for event in chosen)

    def event_count(self) -> int:
        return len(self._events)
