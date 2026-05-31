"""Auto-cura por HP leído del .cam (exura / exura gran)."""

from __future__ import annotations

import time
from dataclasses import dataclass

from client_cam_hp import PlayerStatsReading

SPELL_EXURA = "exura"
SPELL_EXURA_GRAN = "exura gran"
HEAL_SPELL_OPTIONS = (
    ("exura", SPELL_EXURA),
    ("exura gran", SPELL_EXURA_GRAN),
)
DEFAULT_MIN_HP_PERCENT = 75
DEFAULT_HEAL_DELAY_MS = 900
MIN_HEAL_DELAY_MS = 200


@dataclass(frozen=True)
class AutoHealSettings:
    enabled: bool = False
    spell: str = SPELL_EXURA
    min_hp_percent: int = DEFAULT_MIN_HP_PERCENT
    delay_ms: int = DEFAULT_HEAL_DELAY_MS


@dataclass(frozen=True)
class AutoHealDecision:
    trigger: bool
    reason: str
    spell: str = ""
    hp: int | None = None
    hp_max: int | None = None
    hp_percent: int | None = None


def normalize_heal_spell(spell: str) -> str:
    lowered = spell.strip().casefold()
    for _label, value in HEAL_SPELL_OPTIONS:
        if lowered == value.casefold():
            return value
    return SPELL_EXURA


def evaluate_auto_heal(
    stats: PlayerStatsReading,
    *,
    settings: AutoHealSettings,
    last_heal_at: float,
    now: float | None = None,
) -> AutoHealDecision:
    if not settings.enabled:
        return AutoHealDecision(trigger=False, reason="auto heal apagado")
    if not stats.has_hp():
        return AutoHealDecision(trigger=False, reason="sin HP en .cam")
    hp = stats.hp
    hp_max = stats.hp_max
    assert hp is not None and hp_max is not None and hp_max > 0
    hp_percent = int(round(100.0 * hp / hp_max))
    threshold = max(1, min(int(settings.min_hp_percent), 100))
    mono = now if now is not None else time.monotonic()
    cooldown_s = max(int(settings.delay_ms), MIN_HEAL_DELAY_MS) / 1000.0
    if last_heal_at > 0 and (mono - last_heal_at) < cooldown_s:
        remaining = cooldown_s - (mono - last_heal_at)
        return AutoHealDecision(
            trigger=False,
            reason=f"cooldown {remaining:.1f}s",
            hp=hp,
            hp_max=hp_max,
            hp_percent=hp_percent,
        )
    if hp_percent >= threshold:
        return AutoHealDecision(
            trigger=False,
            reason=f"HP {hp_percent}% >= {threshold}%",
            hp=hp,
            hp_max=hp_max,
            hp_percent=hp_percent,
        )
    spell = normalize_heal_spell(settings.spell)
    return AutoHealDecision(
        trigger=True,
        reason=f"HP {hp_percent}% < {threshold}%",
        spell=spell,
        hp=hp,
        hp_max=hp_max,
        hp_percent=hp_percent,
    )
