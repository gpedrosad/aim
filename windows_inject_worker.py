#!/usr/bin/env python3
"""Worker Windows: loop de combate inject (descubrir → enganchar → mantener → soltar)."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from cam_player_guard import is_guard_threat
from client_cam_creatures import (
    CREATURE_KIND_BYTE,
    MapCreature,
    OP_CREATURE_ADD,
    OP_CREATURE_TURN,
    PLAYER_KIND_BYTE,
    VisibleCreatureTracker,
    parse_creature_appear,
)
from client_cam_hp import CamStatsWatcher, cam_watch_directories
from inject_combat import CombatPhase, InjectCombatController
from inject_queue import inject_pending_path, inject_queue_path, read_last_command
from inject_targets import on_screen_targets, pick_nearest_inject_target, resolve_battle_id

DEFAULT_COOLDOWN_MS = 400
DEFAULT_POLL_MS = 100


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


class InjectWorker:
    def __init__(
        self,
        *,
        records: Path,
        cooldown_ms: int,
        poll_ms: int,
        include_players: bool,
        mobs_only: bool,
        target_list: Path | None,
    ) -> None:
        self.records = records
        self.poll_ms = poll_ms
        self.include_players = include_players and not mobs_only
        self.combat = InjectCombatController.with_config_path(target_list)
        self.combat.cooldown_ms = cooldown_ms
        self.watcher = CamStatsWatcher()
        self._pending_signals: list[tuple[MapCreature | None, int | None, bytes | None]] = []

    def refresh_cam(self) -> tuple[VisibleCreatureTracker | None, str | None]:
        self.watcher.poll()
        log = self.watcher.event_log
        cam_path = self.watcher.current_cam_path() or None
        if log is None:
            return None, cam_path
        self._pending_signals.extend(log.drain_guard_signals())
        return log.visible, cam_path

    def _log_result(self, result) -> None:
        creature = result.creature
        if result.injected and creature is not None:
            kind = "jugador" if creature.is_player else "criatura"
            cid = resolve_creature_id_display(creature)
            print(
                f"[#{self.combat.attack_count}] inject {kind} {creature.name} "
                f"cid={cid} · {result.reason}"
            )
        elif result.phase == CombatPhase.MAINTAIN:
            if self.combat.attack_count == 0 or self.combat.attack_count % 20 == 0:
                print(f"[hold] {result.reason}")
        else:
            print(f"[skip] {result.reason}")

    def _parse_signal_creature(
        self,
        creature: MapCreature | None,
        opcode: int | None,
        payload: bytes | None,
    ) -> MapCreature | None:
        if creature is not None and is_guard_threat(creature):
            return creature
        if opcode is None or payload is None or opcode not in (OP_CREATURE_ADD, OP_CREATURE_TURN):
            return None
        parsed = parse_creature_appear(payload)
        if parsed is None and len(payload) >= 8:
            kind_byte = payload[7]
            if kind_byte in (PLAYER_KIND_BYTE, CREATURE_KIND_BYTE):
                x = int.from_bytes(payload[1:3], "little")
                y = int.from_bytes(payload[3:5], "little")
                z = payload[5]
                parsed = MapCreature(
                    name=f"entidad@({x},{y},z{z})",
                    x=x,
                    y=y,
                    z=z,
                    stack=payload[6],
                    is_player=kind_byte == PLAYER_KIND_BYTE,
                )
        return parsed if parsed is not None and is_guard_threat(parsed) else None

    def tick(self) -> bool:
        tracker, cam_path = self.refresh_cam()
        if tracker is None:
            print("[skip] sin .cam")
            return False

        cam_file = cam_path or str(self.records / "worker.cam")

        for creature, opcode, payload in self._pending_signals:
            parsed = self._parse_signal_creature(creature, opcode, payload)
            if parsed is None:
                continue
            result = self.combat.try_engage_creature(
                parsed,
                tracker,
                cam_file,
                reason="aparición .cam",
                include_players=self.include_players,
            )
            if result.injected:
                self._log_result(result)
                self._pending_signals.clear()
                return True
        self._pending_signals.clear()

        result = self.combat.tick(
            tracker,
            cam_file,
            include_players=self.include_players,
        )
        self._log_result(result)
        return result.injected

    def diagnose(self) -> int:
        tracker, cam_path = self.refresh_cam()
        print(f"records={self.records}")
        print(f"cam={cam_path or '—'} live={self.watcher.is_live}")
        print(f"queue={inject_queue_path(cam_path) or self.records / 'inject_queue.jsonl'}")
        print(f"pending={inject_pending_path(cam_path) or self.records / 'inject_pending.hex'}")
        print(f"include_players={self.include_players} poll={self.poll_ms}ms")
        print(f"combate={self.combat.status_line(tracker)}")
        if tracker is None:
            print("tracker=—")
            return 1
        visible = on_screen_targets(tracker, include_players=self.include_players)
        creature = pick_nearest_inject_target(
            tracker,
            include_players=self.include_players,
            require_creature_id=True,
        )
        print(f"self_pos={tracker.self_pos} battle_ids={sorted(tracker.battle_ids)}")
        if tracker.battle_target_id is not None:
            print(f"battle_target=0x{tracker.battle_target_id:08x}")
        else:
            print("battle_target=—")
        print(f"en_pantalla={len(visible)}")
        for row in visible[:6]:
            cid = f"0x{row.creature_id:08x}" if row.creature_id else "—"
            kind = "jugador" if row.is_player else "criatura"
            rule = self.combat.config.for_creature(row.name)
            print(
                f"  · {kind} {row.name} danger={rule.danger} cid={cid} @ {row.pos_label()}"
            )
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


def resolve_creature_id_display(creature: MapCreature) -> str:
    if creature.creature_id is None:
        return "—"
    return f"0x{creature.creature_id:08x}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Auto ataque inject con loop de combate (estilo oldbot)",
    )
    parser.add_argument("--records", help="Ruta absoluta a records/")
    parser.add_argument("--target-list", help="JSON de prioridades (default macro/target_list.json)")
    parser.add_argument("--cooldown-ms", type=int, default=DEFAULT_COOLDOWN_MS)
    parser.add_argument("--poll-ms", type=int, default=DEFAULT_POLL_MS)
    parser.add_argument("--once", action="store_true", help="Un solo tick y salir")
    parser.add_argument("--diagnose", action="store_true", help="Imprimir estado y salir")
    parser.add_argument("--mobs-only", action="store_true", help="Solo monstruos")
    parser.add_argument("--include-players", action="store_true", default=True)
    args = parser.parse_args()

    records = resolve_records_dir(args.records)
    os.environ["RAMONIA_RECORDS"] = str(records)
    target_list = Path(args.target_list).expanduser() if args.target_list else None
    worker = InjectWorker(
        records=records,
        cooldown_ms=args.cooldown_ms,
        poll_ms=args.poll_ms,
        include_players=args.include_players,
        mobs_only=args.mobs_only,
        target_list=target_list,
    )

    if args.diagnose:
        return worker.diagnose()

    scope = "jugadores+criaturas" if worker.include_players else "solo criaturas"
    print(
        f"Worker combate ON records={records} scope={scope} "
        f"poll={args.poll_ms}ms cooldown={args.cooldown_ms}ms"
    )
    print("Loop: descubrir → enganchar → mantener (battle target) → soltar")
    print("Asegurate de tener Frida enganchado (tools\\run_inject_hook.ps1)")

    while True:
        worker.tick()
        if args.once:
            break
        time.sleep(max(0.02, args.poll_ms / 1000.0))

    return 0


if __name__ == "__main__":
    sys.exit(main())
