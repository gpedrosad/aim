#!/usr/bin/env python3
"""Decodifica una línea .cam y explica qué es cada campo."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from client_cam_creatures import (
    LONG_FORM_NAMED_MOB_SUBTYPE,
    LONG_FORM_PLAYER_SUBTYPE,
    OP_CREATURE_ADD,
    OP_CREATURE_MOVE,
    OP_SELF_MOVE,
    PLAYER_KIND_BYTE,
    _is_long_form_named,
    parse_creature_appear,
    parse_self_moves_from_payload,
)
from client_cam_hp import OPCODE_PLAYER_STATS, stats_from_player_stats_packet
from client_cam_log import OPCODE_LABELS, events_from_cam_line, packet_from_cam_line

KIND_NAMES = {
    0x61: "player (jugador)",
    0x62: "monster (criatura)",
    0x63: "npc",
}


def _hex_preview(payload: bytes, limit: int = 48) -> str:
    hx = payload[:limit].hex()
    if len(payload) > limit:
        return f"{hx}… ({len(payload)} bytes)"
    return f"{hx} ({len(payload)} bytes)"


def decode_move(payload: bytes) -> list[str]:
    lines = [f"  opcode 0x6D — tu movimiento ({len(payload)} bytes)"]
    moves = parse_self_moves_from_payload(payload)
    if not moves:
        lines.append("  ⚠ no se pudo leer posición (¿empieza en 0x6D?)")
        return lines
    x, y, z = moves[-1]
    lines.append(f"  · pos destino (macro): ({x}, {y}, z{z})")
    if len(payload) >= 12:
        ox = int.from_bytes(payload[1:3], "little")
        oy = int.from_bytes(payload[3:5], "little")
        oz = payload[5]
        lines.append(f"  · pos origen (bytes 1-5): ({ox}, {oy}, z{oz})")
    if len(payload) >= 14:
        stack = int.from_bytes(payload[12:14], "little")
        lines.append(f"  · stack/speed (bytes 12-13): {stack}")
    if len(payload) > 14:
        extra = payload[14:].find(bytes([0x6D]))
        if extra >= 0:
            lines.append(f"  · otro 0x6D en offset {14 + extra} (criatura, no tu pos)")
    return lines


def decode_creature(payload: bytes) -> list[str]:
    label = "0x6A aparición" if payload[0] == OP_CREATURE_ADD else f"0x{payload[0]:02X} criatura"
    lines = [f"  opcode {label} ({len(payload)} bytes)"]
    if len(payload) < 8:
        lines.append("  ⚠ paquete muy corto")
        return lines
    x = int.from_bytes(payload[1:3], "little")
    y = int.from_bytes(payload[3:5], "little")
    z = payload[5]
    stack = payload[6]
    kind = payload[7]
    kind_label = KIND_NAMES.get(kind, f"tipo 0x{kind:02x}")
    lines.append(f"  · pos: ({x}, {y}, z{z}) stack={stack}")
    lines.append(f"  · byte 7 = 0x{kind:02x} → {kind_label}")
    if _is_long_form_named(payload) and len(payload) > 16:
        subtype = payload[16]
        if subtype == LONG_FORM_PLAYER_SUBTYPE:
            sub_label = "player (forma larga)"
        elif subtype == LONG_FORM_NAMED_MOB_SUBTYPE:
            sub_label = "criatura con nombre (forma larga)"
        else:
            sub_label = f"subtipo 0x{subtype:02x}"
        lines.append(f"  · byte 16 = 0x{subtype:02x} → {sub_label}")
    parsed = parse_creature_appear(payload)
    if parsed is None:
        lines.append("  · macro: no parseado (sin nombre o no-player)")
    else:
        who = "JUGADOR" if parsed.is_player else "criatura"
        lines.append(f"  · macro: {who} «{parsed.name}»")
    return lines


def decode_creature_move(payload: bytes) -> list[str]:
    lines = [f"  opcode 0x6C — movimiento criatura ({len(payload)} bytes)"]
    if len(payload) >= 7:
        x = int.from_bytes(payload[1:3], "little")
        y = int.from_bytes(payload[3:5], "little")
        z = payload[5]
        stack = payload[6]
        lines.append(f"  · destino: ({x}, {y}, z{z}) stack={stack}")
    embedded = payload.find(bytes([OP_CREATURE_ADD]), 1)
    if embedded > 0:
        lines.append(f"  · contiene 0x6A embebido en offset {embedded}")
        lines.extend(decode_creature(payload[embedded:]))
    else:
        lines.append("  · forma corta: solo actualiza player ya conocido en el tracker")
    return lines


def decode_stats(payload: bytes) -> list[str]:
    lines = [f"  opcode 0xA0 — stats HP/mana ({len(payload)} bytes)"]
    stats = stats_from_player_stats_packet(payload)
    if stats is None:
        lines.append("  ⚠ no parseado como stats válidos")
    else:
        lines.append(f"  · {stats.summary_line()}")
    return lines


def decode_use_item(payload: bytes) -> list[str]:
    lines = [f"  opcode 0x45 — usar item ({len(payload)} bytes)"]
    if len(payload) >= 18:
        tx = int.from_bytes(payload[9:11], "little")
        ty = int.from_bytes(payload[11:13], "little")
        tz = payload[17]
        sig = payload[13:17].hex()
        lines.append(f"  · destino: ({tx}, {ty}, z{tz}) · firma item {sig}")
    return lines


def decode_line(line: str) -> str:
    stripped = line.strip()
    if not stripped:
        return "Línea vacía"
    packet = packet_from_cam_line(stripped)
    if packet is None:
        return f"Formato inválido. Esperado: < ts hex  o  > ts hex\n  recibido: {stripped[:80]}"
    direction, payload = packet
    arrow = "entrante (servidor→cliente)" if direction == "in" else "saliente (cliente→servidor)"
    parts = stripped.split(None, 2)
    ts = parts[1] if len(parts) >= 2 else "?"
    opcode = payload[0]
    label = OPCODE_LABELS.get(opcode, f"desconocido")

    out = [
        f"Dirección: {arrow}",
        f"Timestamp CAM: {ts}",
        f"Primer byte: 0x{opcode:02x} ({label})",
        f"Hex: {_hex_preview(payload)}",
        "",
    ]

    if opcode == OP_SELF_MOVE:
        out.extend(decode_move(payload))
    elif opcode in (OP_CREATURE_ADD, 0x6B):
        out.extend(decode_creature(payload))
    elif opcode == OP_CREATURE_MOVE:
        out.extend(decode_creature_move(payload))
    elif opcode == OPCODE_PLAYER_STATS:
        out.extend(decode_stats(payload))
    elif opcode == 0x45:
        out.extend(decode_use_item(payload))
    elif opcode == 0xC0 and len(payload) >= 2:
        sub = payload[1]
        subs = {0x01: "battle hover", 0x02: "battle target", 0x03: "battle add", 0x06: "hotkey pre", 0x07: "hotkey post"}
        out.append(f"  opcode 0xC0 extendido · sub 0x{sub:02x} = {subs.get(sub, '?')}")
        if len(payload) >= 6:
            eid = int.from_bytes(payload[2:6], "little")
            out.append(f"  · entity id 0x{eid:08x}")
    else:
        out.append(f"  (sin decodificador detallado; ver docs/CAM_IDENTIFICAR.md)")

    events, stats, _ = events_from_cam_line(stripped)
    if events:
        out.append("")
        out.append("Eventos que genera el macro:")
        for event in events[:6]:
            out.append(f"  · [{event.kind}] {event.summary}")
        if len(events) > 6:
            out.append(f"  · … +{len(events) - 6} más")
    return "\n".join(out)


def main() -> None:
    if len(sys.argv) < 2:
        print(
            "Uso:\n"
            "  python cam_decode_line.py '< 2637288 6dd40400050402d404ff0404e803'\n"
            "  python cam_decode_line.py --tail 5   # últimas 5 líneas del .cam activo\n",
            file=sys.stderr,
        )
        sys.exit(1)

    if sys.argv[1] == "--tail":
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 3
        from client_cam_hp import find_latest_cam_file

        path = find_latest_cam_file()
        if path is None:
            print("No hay .cam", file=sys.stderr)
            sys.exit(1)
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
        for line in lines:
            print("=" * 60)
            print(line[:100])
            print(decode_line(line))
        return

    print(decode_line(" ".join(sys.argv[1:])))


if __name__ == "__main__":
    main()
