#!/usr/bin/env python3
"""Replay del .cam para debug de detección de jugadores (0x6A/0x6B/0x6C).

Uso:
  .venv/bin/python cam_debug_players.py --tail 300
  .venv/bin/python cam_debug_players.py /path/test1.cam --only-players
  .venv/bin/python cam_debug_players.py --tail 100 --only-rejects
  CAM_DEBUG_PLAYERS=1 .venv/bin/python macro_native.py   # log en vivo → debug.log
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from client_cam_creatures import (
    OP_CREATURE_ADD,
    OP_CREATURE_MOVE,
    OP_CREATURE_TURN,
    OP_SELF_MOVE,
    VisibleCreatureTracker,
    explain_creature_decision,
    parse_creature_appear,
)
from client_cam_hp import find_latest_cam_file
from client_cam_log import packets_from_cam_line, seen_at_from_cam_lines, sync_visible_players_from_cam_file

CREATURE_OPS = frozenset({OP_CREATURE_ADD, OP_CREATURE_TURN, OP_CREATURE_MOVE})


def _load_lines(path: Path, *, tail: int | None) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = [line for line in text.splitlines() if line.strip()]
    if tail is not None and tail > 0:
        lines = lines[-tail:]
    return lines


def _replay(
    lines: list[str],
    *,
    only_players: bool,
    only_rejects: bool,
    verbose: bool,
) -> VisibleCreatureTracker:
    tracker = VisibleCreatureTracker()
    anchor_now = time.time()
    anchor_cam_ms = None
    shown = 0

    for line in lines:
        if not line.lstrip().startswith("<"):
            continue
        seen_at = seen_at_from_cam_lines(
            lines,
            line=line,
            anchor_now=anchor_now,
            anchor_cam_ms=anchor_cam_ms,
        )
        if anchor_cam_ms is None:
            anchor_cam_ms = seen_at

        for direction, payload in packets_from_cam_line(line):
            if direction != "in" or not payload:
                continue

            opcode = payload[0]
            if opcode == OP_SELF_MOVE:
                tracker.apply_self_moves_from_payload(payload, seen_at=seen_at)
                continue

            if opcode not in CREATURE_OPS:
                continue

            if opcode in (OP_CREATURE_ADD, OP_CREATURE_TURN):
                parsed = parse_creature_appear(payload)
                is_player = parsed is not None and parsed.is_player
                is_reject = parsed is None or not parsed.is_player

                if only_players and not is_player:
                    continue
                if only_rejects and not is_reject:
                    tracker.ingest_packet("in", payload, now=seen_at, update_self_pos=False)
                    continue

                shown += 1
                ts = time.strftime("%H:%M:%S", time.localtime(seen_at))
                op = f"0x{opcode:02x}"
                print(f"\n--- [{ts}] {op} ({len(payload)} B) ---")
                if verbose:
                    print(f"hex: {payload[:48].hex()}{'…' if len(payload) > 48 else ''}")
                for row in explain_creature_decision(payload):
                    print(row)

            tracker.ingest_packet("in", payload, now=seen_at, update_self_pos=False)

    if shown == 0 and (only_players or only_rejects):
        print("(sin paquetes que coincidan con el filtro en este tramo)")
    return tracker


def _print_summary(tracker: VisibleCreatureTracker) -> None:
    now = time.time()
    print("\n" + "=" * 60)
    print("ESTADO FINAL DEL TRACKER")
    print("=" * 60)
    print(tracker.format_self_pos_line(now=now))
    print()

    all_players = list(tracker.by_name.values())
    player_rows = [c for c in all_players if c.is_player and not c.name.startswith("criatura#")]
    nearby = tracker.players_nearby_now(now=now)
    on_screen = tracker.players_on_screen_now(now=now)

    print(f"En memoria (is_player=True): {len(player_rows)}")
    for creature in sorted(player_rows, key=lambda c: c.name.casefold()):
        age = max(0.0, now - creature.last_seen)
        print(f"  · {creature.summary()} · hace {age:.0f}s")

    print(f"\nTras filtro distancia/viewport (players()): {len(tracker.players())}")
    print(f"En pantalla ahora (≤{45}s): {len(on_screen)}")
    for creature in on_screen:
        dist = tracker._distance_tiles(creature)
        print(f"  · {creature.summary()} · ~{dist} tiles")
    print(f"\nEn radio 90 s (players_nearby_now): {len(nearby)}")

    if tracker.c0_battle_add_seen:
        print(
            f"\nBattle list (0xC0): {len(tracker.battle_ids)} ids "
            f"(sin nombre — no reemplaza jugadores 0x6A)"
        )

    if tracker.self_pos is None:
        print("\n⚠ Sin posición 0x6D: el filtro por distancia no aplica.")
        print("  Caminá un tile o revisá: tail -f debug.log | grep 'cam pos'")


def main() -> None:
    parser = argparse.ArgumentParser(description="Debug de jugadores desde .cam")
    parser.add_argument("cam", nargs="?", help="Ruta al .cam (default: último activo)")
    parser.add_argument("--tail", type=int, metavar="N", help="Solo últimas N líneas")
    parser.add_argument(
        "--only-players",
        action="store_true",
        help="Mostrar solo 0x6A/0x6B clasificados como jugador",
    )
    parser.add_argument(
        "--only-rejects",
        action="store_true",
        help="Mostrar solo apariciones descartadas (monstruos, hechizos, coords basura)",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Incluir hex de cada paquete")
    parser.add_argument(
        "--live-sync",
        action="store_true",
        default=True,
        help="Al final, simula sync del poll en vivo (default: sí)",
    )
    parser.add_argument(
        "--no-live-sync",
        action="store_true",
        help="No aplicar sync_visible_players_from_cam_file al final",
    )
    args = parser.parse_args()

    if args.cam:
        path = Path(args.cam)
    else:
        found = find_latest_cam_file()
        if found is None:
            print("No se encontró .cam. Pasá la ruta o activá CAM en Ramonia.", file=sys.stderr)
            sys.exit(1)
        path = found

    if not path.is_file():
        print(f"No existe: {path}", file=sys.stderr)
        sys.exit(1)

    lines = _load_lines(path, tail=args.tail)
    print(f"Archivo: {path}")
    print(f"Líneas analizadas: {len(lines)}")

    tracker = _replay(
        lines,
        only_players=args.only_players,
        only_rejects=args.only_rejects,
        verbose=args.verbose,
    )
    if not args.no_live_sync:
        sync_visible_players_from_cam_file(tracker, path)
        from client_cam_log import last_self_pos_from_cam_file

        pos = last_self_pos_from_cam_file(path)
        if pos is not None:
            tracker.set_self_pos(*pos, seen_at=time.time())
    _print_summary(tracker)


if __name__ == "__main__":
    main()
