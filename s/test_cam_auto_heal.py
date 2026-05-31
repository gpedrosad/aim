"""Tests de auto-cura por .cam."""

from __future__ import annotations

import time

from cam_auto_heal import (
    AutoHealSettings,
    SPELL_EXURA,
    SPELL_EXURA_GRAN,
    evaluate_auto_heal,
    normalize_heal_spell,
)
from client_cam_hp import PlayerStatsReading


def _stats(hp: int, hp_max: int = 1000) -> PlayerStatsReading:
    return PlayerStatsReading(hp=hp, hp_max=hp_max)


def test_normalize_heal_spell():
    assert normalize_heal_spell("EXURA") == SPELL_EXURA
    assert normalize_heal_spell(" exura gran ") == SPELL_EXURA_GRAN
    assert normalize_heal_spell("otro") == SPELL_EXURA


def test_heal_triggers_below_threshold():
    settings = AutoHealSettings(enabled=True, min_hp_percent=80, delay_ms=900)
    decision = evaluate_auto_heal(
        _stats(700, 1000),
        settings=settings,
        last_heal_at=0.0,
        now=100.0,
    )
    assert decision.trigger is True
    assert decision.spell == SPELL_EXURA
    assert decision.hp_percent == 70


def test_heal_skips_above_threshold():
    settings = AutoHealSettings(enabled=True, min_hp_percent=80)
    decision = evaluate_auto_heal(
        _stats(850, 1000),
        settings=settings,
        last_heal_at=0.0,
        now=100.0,
    )
    assert decision.trigger is False
    assert "80%" in decision.reason


def test_heal_respects_cooldown():
    settings = AutoHealSettings(enabled=True, min_hp_percent=90, delay_ms=1000)
    now = 100.0
    decision = evaluate_auto_heal(
        _stats(500, 1000),
        settings=settings,
        last_heal_at=now - 0.4,
        now=now,
    )
    assert decision.trigger is False
    assert "cooldown" in decision.reason


def test_heal_uses_exura_gran():
    settings = AutoHealSettings(
        enabled=True,
        spell=SPELL_EXURA_GRAN,
        min_hp_percent=95,
    )
    decision = evaluate_auto_heal(
        _stats(900, 1000),
        settings=settings,
        last_heal_at=0.0,
        now=100.0,
    )
    assert decision.trigger is True
    assert decision.spell == SPELL_EXURA_GRAN
