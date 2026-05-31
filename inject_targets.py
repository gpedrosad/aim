"""Selección de objetivos para inyección de ataque (jugadores + criaturas en pantalla)."""

from __future__ import annotations

from cam_player_guard import incoming_creature_lines, is_guard_threat
from client_cam_creatures import (
    VIEWPORT_PRUNE_TILES,
    MapCreature,
    VisibleCreatureTracker,
    should_track_named,
)


def is_inject_target(creature: MapCreature, *, include_players: bool = True) -> bool:
    if not is_guard_threat(creature):
        return False
    if not include_players and creature.is_player:
        return False
    return should_track_named(creature) or creature.name.startswith("criatura#")


def on_screen_targets(
    tracker: VisibleCreatureTracker,
    *,
    include_players: bool = True,
) -> list[MapCreature]:
    if tracker.self_pos is None:
        rows = [
            creature
            for creature in tracker.by_name.values()
            if is_inject_target(creature, include_players=include_players)
        ]
        return sorted(rows, key=lambda row: row.name.casefold())

    sx, sy, sz = tracker.self_pos
    rows: list[MapCreature] = []
    for creature in tracker.by_name.values():
        if not is_inject_target(creature, include_players=include_players):
            continue
        if abs(creature.z - sz) > 1:
            continue
        if abs(creature.x - sx) + abs(creature.y - sy) > VIEWPORT_PRUNE_TILES:
            continue
        rows.append(creature)
    return sorted(
        rows,
        key=lambda row: (
            abs(row.x - sx) + abs(row.y - sy),
            row.y,
            row.x,
            row.name.casefold(),
        ),
    )


def pick_nearest_inject_target(
    tracker: VisibleCreatureTracker,
    *,
    include_players: bool = True,
    require_creature_id: bool = True,
) -> MapCreature | None:
    best: MapCreature | None = None
    best_dist = 10**9
    sx = sy = 0
    if tracker.self_pos is not None:
        sx, sy, _ = tracker.self_pos
    for creature in on_screen_targets(tracker, include_players=include_players):
        if require_creature_id and creature.creature_id is None:
            continue
        if tracker.self_pos is None:
            dist = 0
        else:
            dist = abs(creature.x - sx) + abs(creature.y - sy)
        if dist < best_dist:
            best_dist = dist
            best = creature
    return best


def resolve_creature_id(
    creature: MapCreature,
    tracker: VisibleCreatureTracker,
) -> int | None:
    if creature.creature_id is not None:
        return creature.creature_id
    stored = tracker.by_name.get(creature.key())
    if stored is not None and stored.creature_id is not None:
        return stored.creature_id
    for mapped in tracker.by_id.values():
        if mapped.key() == creature.key() and mapped.creature_id is not None:
            return mapped.creature_id
    return None


def resolve_battle_id(tracker: VisibleCreatureTracker) -> int | None:
    if tracker.battle_target_id is not None:
        return tracker.battle_target_id
    if tracker.battle_ids:
        return min(tracker.battle_ids)
    return None


def _creature_by_battle_id(tracker: VisibleCreatureTracker, battle_id: int) -> MapCreature | None:
    mapped = tracker.by_id.get(battle_id)
    if mapped is not None:
        return mapped
    for creature in tracker.by_name.values():
        if creature.creature_id == battle_id:
            return creature
    for creature in tracker.by_id.values():
        if creature.creature_id == battle_id:
            return creature
    return None


def _has_valid_attack_position(
    tracker: VisibleCreatureTracker,
    creature: MapCreature,
) -> bool:
    if tracker.self_pos is None:
        return True
    sx, sy, sz = tracker.self_pos
    if abs(creature.z - sz) > 1:
        return False
    return abs(creature.x - sx) + abs(creature.y - sy) <= VIEWPORT_PRUNE_TILES


def resolve_attack_creature(tracker: VisibleCreatureTracker) -> MapCreature | None:
    if tracker.battle_target_id is not None:
        creature = _creature_by_battle_id(tracker, tracker.battle_target_id)
        if creature is not None:
            return creature

    if not tracker.battle_ids or tracker.self_pos is None:
        return None

    sx, sy, sz = tracker.self_pos
    best: MapCreature | None = None
    best_dist = 10**9
    for battle_id in tracker.battle_ids:
        creature = _creature_by_battle_id(tracker, battle_id)
        if creature is None or not _has_valid_attack_position(tracker, creature):
            continue
        dist = abs(creature.x - sx) + abs(creature.y - sy)
        if dist < best_dist:
            best_dist = dist
            best = creature
    return best


def appearance_lines(lines: list[str]) -> list[str]:
    return incoming_creature_lines(lines)
