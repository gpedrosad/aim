"""Auto logout ante cualquier señal de otra entidad en el .cam."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from client_cam_creatures import (
    CREATURE_KIND_BYTE,
    MapCreature,
    OP_CREATURE_ADD,
    OP_CREATURE_TURN,
    PLAYER_KIND_BYTE,
    VisibleCreatureTracker,
    parse_creature_appear,
)

GUARD_STALE_MAX_AGE_SEC = 600.0
DEFAULT_COOLDOWN_S = 1.0
_INCOMING_CREATURE_LINE = re.compile(r"^<\s+\d+\s+(6[ab][0-9a-f]+)", re.IGNORECASE)


@dataclass(frozen=True)
class PlayerGuardSettings:
    enabled: bool = False
    cooldown_s: float = DEFAULT_COOLDOWN_S
    require_cam_live: bool = False


@dataclass(frozen=True)
class PlayerGuardDecision:
    trigger: bool
    reason: str
    players: tuple[MapCreature, ...] = ()


def is_guard_threat(creature: MapCreature | None) -> bool:
    """Cualquier entidad trackeada cuenta (jugador, NPC, monstruo nombrado, criatura#)."""
    if creature is None:
        return False
    name = (creature.name or "").strip()
    if not name:
        return False
    return True


def incoming_creature_lines(lines: list[str]) -> list[str]:
    """Líneas .cam entrantes con aparición 0x6A/0x6B (detección directa en texto)."""
    hits: list[str] = []
    for line in lines:
        stripped = line.strip()
        if _INCOMING_CREATURE_LINE.match(stripped):
            hits.append(stripped)
    return hits


def evaluate_cam_creature_lines(
    lines: list[str],
    *,
    settings: PlayerGuardSettings,
    last_logout_at: float,
    now: float | None = None,
) -> PlayerGuardDecision:
    if not settings.enabled:
        return PlayerGuardDecision(trigger=False, reason="guard apagado")
    creature_lines = incoming_creature_lines(lines)
    if not creature_lines:
        return PlayerGuardDecision(trigger=False, reason="sin lineas 0x6a")
    mono = now if now is not None else time.monotonic()
    if _cooldown_blocks(last_logout_at, settings.cooldown_s, mono):
        return PlayerGuardDecision(trigger=False, reason="debounce")
    sample = creature_lines[0][:80]
    extra = f" (+{len(creature_lines) - 1})" if len(creature_lines) > 1 else ""
    return PlayerGuardDecision(
        trigger=True,
        reason=f"linea .cam 0x6A/0x6B{extra}: {sample}",
    )


def guard_threats(tracker: VisibleCreatureTracker | None) -> list[MapCreature]:
    if tracker is None:
        return []
    tracker.prune_stale(max_age=GUARD_STALE_MAX_AGE_SEC)
    rows = [creature for creature in tracker.by_name.values() if is_guard_threat(creature)]
    return sorted(rows, key=lambda row: row.name.casefold())


def guard_new_threats(
    tracker: VisibleCreatureTracker | None,
    baseline_keys: set[str] | frozenset[str] | None,
) -> list[MapCreature]:
    rows = guard_threats(tracker)
    if not baseline_keys:
        return rows
    return [creature for creature in rows if creature.key() not in baseline_keys]


def is_trackable_player(creature: MapCreature) -> bool:
    """Compat: jugador humano explícito."""
    return creature.is_player and is_guard_threat(creature)


def players_in_viewport(tracker: VisibleCreatureTracker | None) -> list[MapCreature]:
    return guard_threats(tracker)


def guard_players(tracker: VisibleCreatureTracker | None) -> list[MapCreature]:
    return guard_threats(tracker)


def _cooldown_blocks(last_logout_at: float, cooldown_s: float, now: float) -> bool:
    debounce = max(float(cooldown_s), 0.35)
    return last_logout_at > 0 and (now - last_logout_at) < debounce


def _finish_decision(
    *,
    settings: PlayerGuardSettings,
    last_logout_at: float,
    reason: str,
    creatures: list[MapCreature],
    now: float | None = None,
) -> PlayerGuardDecision:
    if not settings.enabled:
        return PlayerGuardDecision(trigger=False, reason="guard apagado")
    if not creatures and not reason:
        return PlayerGuardDecision(trigger=False, reason="sin señales")
    mono = now if now is not None else time.monotonic()
    if _cooldown_blocks(last_logout_at, settings.cooldown_s, mono):
        return PlayerGuardDecision(
            trigger=False,
            reason="debounce",
            players=tuple(creatures),
        )
    return PlayerGuardDecision(
        trigger=True,
        reason=reason,
        players=tuple(creatures),
    )


def evaluate_player_guard(
    tracker: VisibleCreatureTracker | None,
    *,
    settings: PlayerGuardSettings,
    cam_live: bool,
    last_logout_at: float,
    baseline_keys: set[str] | frozenset[str] | None = None,
    now: float | None = None,
) -> PlayerGuardDecision:
    if not settings.enabled:
        return PlayerGuardDecision(trigger=False, reason="guard apagado")
    if settings.require_cam_live and not cam_live:
        return PlayerGuardDecision(trigger=False, reason="CAM quieto")

    threats = guard_new_threats(tracker, baseline_keys)
    if not threats:
        return PlayerGuardDecision(trigger=False, reason="sin señales")

    names = ", ".join(p.name for p in threats[:3])
    extra = f" (+{len(threats) - 3})" if len(threats) > 3 else ""
    return _finish_decision(
        settings=settings,
        last_logout_at=last_logout_at,
        reason=f"entidad en .cam: {names}{extra}",
        creatures=threats,
        now=now,
    )


def evaluate_player_appearance(
    creature: MapCreature,
    *,
    settings: PlayerGuardSettings,
    last_logout_at: float,
    now: float | None = None,
    hint: str = "",
) -> PlayerGuardDecision:
    """Dispara logout ante aparición/movimiento en vivo."""
    if not settings.enabled:
        return PlayerGuardDecision(trigger=False, reason="guard apagado")
    if not is_guard_threat(creature):
        return PlayerGuardDecision(trigger=False, reason="señal vacía")
    label = creature.summary()
    prefix = hint or "aparición en .cam"
    return _finish_decision(
        settings=settings,
        last_logout_at=last_logout_at,
        reason=f"{prefix}: {label}",
        creatures=[creature],
        now=now,
    )


def evaluate_guard_packet(
    opcode: int,
    payload: bytes,
    *,
    settings: PlayerGuardSettings,
    last_logout_at: float,
    now: float | None = None,
) -> PlayerGuardDecision:
    """Dispara logout ante cualquier paquete 0x6A/0x6B/0x6C entrante."""
    if not settings.enabled:
        return PlayerGuardDecision(trigger=False, reason="guard apagado")
    if opcode in (OP_CREATURE_ADD, OP_CREATURE_TURN):
        parsed = parse_creature_appear(payload)
        if parsed is not None:
            kind = "jugador" if parsed.is_player else "entidad"
            return evaluate_player_appearance(
                parsed,
                settings=settings,
                last_logout_at=last_logout_at,
                now=now,
                hint=f"0x{opcode:02x} {kind}",
            )
        if len(payload) >= 8:
            kind_byte = payload[7]
            kind = "jugador" if kind_byte == PLAYER_KIND_BYTE else "criatura"
            if kind_byte in (PLAYER_KIND_BYTE, CREATURE_KIND_BYTE):
                x = int.from_bytes(payload[1:3], "little")
                y = int.from_bytes(payload[3:5], "little")
                z = payload[5]
                stack = payload[6]
                synthetic = MapCreature(
                    name=f"{kind}@({x},{y},z{z})",
                    x=x,
                    y=y,
                    z=z,
                    stack=stack,
                    is_player=kind_byte == PLAYER_KIND_BYTE,
                )
                return evaluate_player_appearance(
                    synthetic,
                    settings=settings,
                    last_logout_at=last_logout_at,
                    now=now,
                    hint=f"0x{opcode:02x} crudo",
                )
    return PlayerGuardDecision(trigger=False, reason="paquete ignorado")


def format_guard_status(
    *,
    settings: PlayerGuardSettings,
    tracker: VisibleCreatureTracker | None,
    cam_live: bool,
    last_logout_at: float,
    baseline_keys: set[str] | frozenset[str] | None = None,
) -> str:
    threats = guard_new_threats(tracker, baseline_keys)
    if not settings.enabled:
        return "Auto logout jugador: OFF"
    if threats:
        names = ", ".join(p.name for p in threats[:4])
        return f"Auto logout jugador: ¡{names}!"
    if settings.require_cam_live and not cam_live:
        return "Auto logout jugador: ON · CAM quieto"
    return "Auto logout jugador: ON · vigilando"
