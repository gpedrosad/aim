#!/usr/bin/env python3
"""Worker Windows: lee .cam en vivo y escribe inject_pending.hex (sin UI macOS)."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from client_cam_creatures import MapCreature, VisibleCreatureTracker, should_track_named
from client_cam_hp import CamStatsWatcher, cam_watch_directories
from inject_queue import enqueue_attack, inject_pending_path, inject_queue_path, read_last_command

DEFAULT_COOLDOWN_MS = 800
VIEWPORT_PRUNE_TILES = 24


def _nearby(tracker: VisibleCreatureTracker) -> list[MapCreature]:
    if tracker.self_pos is None:
        return []
    sx, sy, sz = tracker.self_pos
    rows: list[MapCreature] = []
    for creature in tracker.by_name.values():
        if creature.is_player or not should_track_named(creature):
            continue
        if abs(creature.z - sz) > 1:
            continue
        if abs(creature.x - sx) + abs(creature.y - sy) > VIEWPORT_PRUNE_TILES:
            continue
        rows.append(creature)
    return rows


def pick_nearest_with_id(tracker: VisibleCreatureTracker) -> MapCreature | None:
    if tracker.self_pos is None:
        return None
    sx, sy, _ = tracker.self_pos
    best: MapCreature | None = None
    best_dist = 10**9
    for creature in _nearby(tracker):
        if creature.creature_id is None:
            continue
        dist = abs(creature.x - sx) + abs(creature.y - sy)
        if dist < best_dist:
            best_dist = dist
            best = creature
    return best


def resolve_battle_id(tracker: VisibleCreatureTracker) -> int | None:
    if tracker.battle_target_id is not None:
        return tracker.battle_target_id
    if tracker.battle_ids:
        return min(tracker.battle_ids)
    return None


def resolve_records_dir(explicit: str | None) -> Path:
    if explicit:
        path = Path(explicit).expanduser().resolve()
        if not path.is_dir():
            raise SystemExit(f"records/ no existe: {path}")
        return path
    for candidate in cam_watch_directories():
        if candidate.is_dir():
            return candidate
    raise SystemExit("No se encontró records/. Pasá --records C:\\...\\records")


def main() -> int:
    parser = argparse.ArgumentParser(description="Auto ataque inject (.cam → inject_pending.hex)")
    parser.add_argument("--records", help="Ruta absoluta a records/ (ej. ...\\RamoniaSpring26\\records)")
    parser.add_argument("--cooldown-ms", type=int, default=DEFAULT_COOLDOWN_MS)
    parser.add_argument("--once", action="store_true", help="Un solo tick y salir")
    parser.add_argument("--diagnose", action="store_true", help="Imprimir estado y salir")
    args = parser.parse_args()

    records = resolve_records_dir(args.records)
    os.environ["RAMONIA_RECORDS"] = str(records)
    watcher = CamStatsWatcher()
    last_attack_at = 0.0
    attack_count = 0

    def refresh_cam() -> tuple[VisibleCreatureTracker | None, str | None]:
        watcher.poll()
        log = watcher.event_log
        if log is None:
            return None, watcher.current_cam_path() or None
        cam_path = watcher.current_cam_path() or None
        return log.visible, cam_path

    if args.diagnose:
        tracker, cam_path = refresh_cam()
        print(f"records={records}")
        print(f"cam={cam_path or '—'} live={watcher.is_live}")
        print(f"queue={inject_queue_path(cam_path) or records / 'inject_queue.jsonl'}")
        print(f"pending={inject_pending_path(cam_path) or records / 'inject_pending.hex'}")
        if tracker is None:
            print("tracker=—")
            return 1
        creature = pick_nearest_with_id(tracker)
        print(f"self_pos={tracker.self_pos} battle_ids={sorted(tracker.battle_ids)}")
        print(f"criaturas_cercanas={len(_nearby(tracker))}")
        if creature:
            bid = resolve_battle_id(tracker)
            print(
                f"target={creature.name} cid=0x{creature.creature_id:08x} "
                f"bid={f'0x{bid:08x}' if bid else '—'}"
            )
        else:
            print("target=— (esperá 0x6B/0x6C en .cam)")
        last = read_last_command(cam_path)
        if last:
            print(f"ultimo_comando cid=0x{last.creature_id:08x} → {last.name}")
        return 0

    print(f"Worker inject ON records={records} cooldown={args.cooldown_ms}ms")
    print("Asegurate de tener Frida enganchado (tools\\run_inject_hook.ps1)")

    while True:
        tracker, cam_path = refresh_cam()
        if tracker is None:
            print("[skip] sin .cam")
        else:
            creature = pick_nearest_with_id(tracker)
            if creature is None or creature.creature_id is None:
                print("[skip] sin creature_id")
            else:
                now = time.monotonic()
                if (now - last_attack_at) * 1000 >= args.cooldown_ms:
                    battle_id = resolve_battle_id(tracker)
                    path = enqueue_attack(
                        cam_path=cam_path or str(records / "worker.cam"),
                        creature_id=creature.creature_id,
                        battle_id=battle_id,
                        name=creature.name,
                        x=creature.x,
                        y=creature.y,
                        z=creature.z,
                    )
                    if path is not None:
                        attack_count += 1
                        last_attack_at = now
                        bid = f"0x{battle_id:08x}" if battle_id else "—"
                        print(
                            f"[#{attack_count}] inject {creature.name} "
                            f"cid=0x{creature.creature_id:08x} bid={bid}"
                        )
                    else:
                        print("[skip] no pude escribir cola")

        if args.once:
            break
        time.sleep(max(0.05, args.cooldown_ms / 1000.0))

    return 0


if __name__ == "__main__":
    sys.exit(main())
