"""Loop de combate inject: descubrir → enganchar → mantener → soltar (estilo oldbot)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from client_cam_creatures import MapCreature, VisibleCreatureTracker
from inject_targets import (
    on_screen_targets,
    resolve_battle_id,
    resolve_creature_id,
)
from target_list import CreatureTargetRule, TargetListConfig


class CombatPhase(str, Enum):
    DISCOVER = "discover"
    ENGAGE = "engage"
    MAINTAIN = "maintain"
    RELEASE = "release"


@dataclass
class LockedTarget:
    key: str
    name: str
    creature_id: int | None
    battle_id: int | None
    engaged_at: float
    failed_attempts: int = 0


@dataclass
class CombatTickResult:
    phase: CombatPhase
    injected: bool
    reason: str
    creature: MapCreature | None = None


@dataclass
class InjectCombatController:
    config: TargetListConfig = field(default_factory=TargetListConfig.default_config)
    locked: LockedTarget | None = None
    ignore_until: dict[str, float] = field(default_factory=dict)
    last_attack_at: float = 0.0
    attack_count: int = 0
    engage_grace_s: float = 1.5
    maintain_timeout_s: float = 0.6
    cooldown_ms: int = 400

    @classmethod
    def with_config_path(cls, path: Path | None) -> InjectCombatController:
        return cls(config=TargetListConfig.load(path))

    def _cooldown_ready(self, now: float) -> bool:
        return (now - self.last_attack_at) * 1000 >= self.cooldown_ms

    def _distance(self, tracker: VisibleCreatureTracker, creature: MapCreature) -> int:
        if tracker.self_pos is None:
            return 0
        sx, sy, _ = tracker.self_pos
        return abs(creature.x - sx) + abs(creature.y - sy)

    def _creature_by_key(
        self,
        tracker: VisibleCreatureTracker,
        key: str,
    ) -> MapCreature | None:
        return tracker.by_name.get(key)

    def _is_ignored(self, key: str, now: float) -> bool:
        until = self.ignore_until.get(key)
        return until is not None and now < until

    def _ignore(self, key: str, rule: CreatureTargetRule, now: float) -> None:
        self.ignore_until[key] = now + rule.ignore_after_s

    def is_attacking(
        self,
        tracker: VisibleCreatureTracker,
        *,
        now: float,
        visual_attacking: bool | None = None,
    ) -> bool:
        if visual_attacking is True:
            return True
        if tracker.battle_target_id is not None:
            return True
        if self.locked is not None and (now - self.locked.engaged_at) < self.engage_grace_s:
            return True
        return False

    def _pick_best(
        self,
        tracker: VisibleCreatureTracker,
        *,
        include_players: bool,
        now: float,
    ) -> MapCreature | None:
        candidates: list[tuple[int, int, MapCreature]] = []
        for creature in on_screen_targets(tracker, include_players=include_players):
            key = creature.key()
            if self._is_ignored(key, now):
                continue
            rule = self.config.for_creature(creature.name)
            dist = self._distance(tracker, creature)
            if dist > rule.max_distance:
                continue
            cid = resolve_creature_id(creature, tracker)
            if cid is None:
                continue
            candidates.append((rule.danger, -dist, creature))
        if not candidates:
            return None
        candidates.sort(key=lambda row: (-row[0], row[1], row[2].name.casefold()))
        return candidates[0][2]

    def _release(self, reason: str) -> CombatTickResult:
        self.locked = None
        return CombatTickResult(phase=CombatPhase.RELEASE, injected=False, reason=reason)

    def _maintain(self, reason: str, creature: MapCreature | None = None) -> CombatTickResult:
        return CombatTickResult(
            phase=CombatPhase.MAINTAIN,
            injected=False,
            reason=reason,
            creature=creature,
        )

    def _engage(
        self,
        creature: MapCreature,
        tracker: VisibleCreatureTracker,
        cam_path: str | None,
        *,
        reason: str,
        now: float,
    ) -> CombatTickResult:
        cid = resolve_creature_id(creature, tracker)
        if cid is None:
            return CombatTickResult(
                phase=CombatPhase.DISCOVER,
                injected=False,
                reason="sin creature_id",
                creature=creature,
            )
        if not self._cooldown_ready(now):
            return CombatTickResult(
                phase=CombatPhase.ENGAGE,
                injected=False,
                reason="cooldown",
                creature=creature,
            )
        battle_id = resolve_battle_id(tracker)
        from inject_queue import enqueue_attack

        path = enqueue_attack(
            cam_path=cam_path,
            creature_id=cid,
            battle_id=battle_id,
            name=creature.name,
            x=creature.x,
            y=creature.y,
            z=creature.z,
        )
        if path is None:
            return CombatTickResult(
                phase=CombatPhase.ENGAGE,
                injected=False,
                reason="sin cola inject",
                creature=creature,
            )

        key = creature.key()
        if self.locked is not None and self.locked.key == key:
            prev_failed = self.locked.failed_attempts
            engaged_at = self.locked.engaged_at
        else:
            prev_failed = 0
            engaged_at = now
        self.locked = LockedTarget(
            key=key,
            name=creature.name,
            creature_id=cid,
            battle_id=battle_id,
            engaged_at=engaged_at,
            failed_attempts=prev_failed,
        )
        self.attack_count += 1
        self.last_attack_at = now
        return CombatTickResult(
            phase=CombatPhase.ENGAGE,
            injected=True,
            reason=reason,
            creature=creature,
        )

    def _update_locked_failures(
        self,
        tracker: VisibleCreatureTracker,
        *,
        now: float,
        visual_attacking: bool | None,
    ) -> CombatTickResult | None:
        if self.locked is None:
            return None
        creature = self._creature_by_key(tracker, self.locked.key)
        rule = self.config.for_creature(self.locked.name)

        if creature is None:
            return self._release(f"{self.locked.name} desapareció")

        attacking = self.is_attacking(tracker, now=now, visual_attacking=visual_attacking)
        confirmed = visual_attacking is True or tracker.battle_target_id is not None
        since_engage = now - self.locked.engaged_at

        if confirmed:
            self.locked.failed_attempts = 0
            return self._maintain(
                f"atacando {self.locked.name}",
                creature=creature,
            )

        if attacking and since_engage < self.engage_grace_s:
            return self._maintain(
                f"esperando confirmación {self.locked.name}",
                creature=creature,
            )

        if since_engage < self.maintain_timeout_s:
            return self._maintain(
                f"esperando confirmación {self.locked.name}",
                creature=creature,
            )

        self.locked.failed_attempts += 1
        if self.locked.failed_attempts >= rule.ignore_if_not_reached_after:
            self._ignore(self.locked.key, rule, now)
            return self._release(
                f"ignore {self.locked.name} ({self.locked.failed_attempts} intentos sin target battle)"
            )

        return None

    def tick(
        self,
        tracker: VisibleCreatureTracker,
        cam_path: str | None,
        *,
        include_players: bool = True,
        visual_attacking: bool | None = None,
        now: float | None = None,
    ) -> CombatTickResult:
        mono = now if now is not None else time.monotonic()

        if self.locked is not None:
            maintain = self._update_locked_failures(
                tracker,
                now=mono,
                visual_attacking=visual_attacking,
            )
            if maintain is not None:
                return maintain

        if self.is_attacking(tracker, now=mono, visual_attacking=visual_attacking):
            creature = None
            if self.locked is not None:
                creature = self._creature_by_key(tracker, self.locked.key)
            label = self.locked.name if self.locked else "objetivo"
            return self._maintain(f"battle target activo · {label}", creature=creature)

        if self.locked is not None:
            creature = self._creature_by_key(tracker, self.locked.key)
            if creature is not None:
                return self._engage(
                    creature,
                    tracker,
                    cam_path,
                    reason=f"re-engage {creature.name}",
                    now=mono,
                )
            self.locked = None

        creature = self._pick_best(tracker, include_players=include_players, now=mono)
        if creature is None:
            visible = on_screen_targets(tracker, include_players=include_players)
            if visible:
                return CombatTickResult(
                    phase=CombatPhase.DISCOVER,
                    injected=False,
                    reason=f"{len(visible)} en pantalla sin id/ignore",
                )
            return CombatTickResult(phase=CombatPhase.DISCOVER, injected=False, reason="pantalla vacía")

        return self._engage(
            creature,
            tracker,
            cam_path,
            reason=f"engage {creature.name} (danger={self.config.for_creature(creature.name).danger})",
            now=mono,
        )

    def try_engage_creature(
        self,
        creature: MapCreature,
        tracker: VisibleCreatureTracker,
        cam_path: str | None,
        *,
        reason: str,
        include_players: bool = True,
        visual_attacking: bool | None = None,
        now: float | None = None,
    ) -> CombatTickResult:
        """Enganche prioritario (aparición 0x6A) respetando gate de combate."""
        mono = now if now is not None else time.monotonic()
        if not include_players and creature.is_player:
            return CombatTickResult(
                phase=CombatPhase.DISCOVER,
                injected=False,
                reason="jugador excluido",
                creature=creature,
            )
        if self.is_attacking(tracker, now=mono, visual_attacking=visual_attacking):
            return self._maintain("ya atacando", creature=creature)
        if self._is_ignored(creature.key(), mono):
            return CombatTickResult(
                phase=CombatPhase.DISCOVER,
                injected=False,
                reason=f"ignore {creature.name}",
                creature=creature,
            )
        return self._engage(creature, tracker, cam_path, reason=reason, now=mono)

    def status_line(self, tracker: VisibleCreatureTracker | None) -> str:
        if self.locked is None:
            ignored = sum(1 for until in self.ignore_until.values() if until > time.monotonic())
            extra = f" · ignore={ignored}" if ignored else ""
            return f"combate: buscando{extra}"
        creature = None
        if tracker is not None:
            creature = self._creature_by_key(tracker, self.locked.key)
        pos = creature.pos_label() if creature else "—"
        return (
            f"combate: lock={self.locked.name} @ {pos} "
            f"intentos={self.locked.failed_attempts}"
        )


_shared_controller: InjectCombatController | None = None


def shared_combat_controller() -> InjectCombatController:
    global _shared_controller
    if _shared_controller is None:
        _shared_controller = InjectCombatController.with_config_path(None)
    return _shared_controller


def reset_combat_controller() -> None:
    global _shared_controller
    _shared_controller = None
