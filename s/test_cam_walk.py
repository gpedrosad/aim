"""Tests para cam_walk.run_walk_sequence."""

from __future__ import annotations

import time

from cam_walk import STUDY_WALK_3R3L, run_walk_sequence


def test_walk_sequence_confirms_each_step() -> None:
    pos = [1227, 1281, 7]
    pressed: list[str] = []

    def press_step(direction: str) -> None:
        pressed.append(direction)
        if direction == "right":
            pos[0] += 1
        elif direction == "left":
            pos[0] -= 1

    def get_position() -> tuple[int, int, int]:
        return pos[0], pos[1], pos[2]

    result = run_walk_sequence(
        STUDY_WALK_3R3L,
        press_step=press_step,
        get_position=get_position,
        refresh_cam=lambda: None,
        gap_after_step_s=0.0,
    )

    assert result.ok
    assert result.steps_done == 6
    assert pressed == list(STUDY_WALK_3R3L)
    assert pos == [1227, 1281, 7]


def test_walk_fallback_without_position() -> None:
    pressed: list[str] = []

    result = run_walk_sequence(
        ("right", "right"),
        press_step=pressed.append,
        get_position=lambda: None,
        refresh_cam=lambda: None,
        fallback_step_s=0.001,
        gap_after_step_s=0.0,
    )

    assert result.ok
    assert pressed == ["right", "right"]


def test_walk_stops_when_inactive() -> None:
    active = {"on": False}

    result = run_walk_sequence(
        ("right", "right", "right"),
        press_step=lambda _d: None,
        get_position=lambda: (1227, 1281, 7),
        refresh_cam=lambda: None,
        is_active=lambda: active["on"],
        gap_after_step_s=0.0,
    )

    assert result.steps_done == 0
    assert result.message == "Detenido"
    assert not result.ok


def test_min_step_s_caps_fast_confirm() -> None:
    pos = [1227, 1281, 7]
    t0 = time.monotonic()

    def press_step(direction: str) -> None:
        if direction == "right":
            pos[0] += 1

    result = run_walk_sequence(
        ("right",),
        press_step=press_step,
        get_position=lambda: (pos[0], pos[1], pos[2]),
        refresh_cam=lambda: None,
        step_timeout_s=0.05,
        min_step_s=0.12,
        poll_s=0.01,
        gap_after_step_s=0.0,
    )

    elapsed = time.monotonic() - t0
    assert result.ok
    assert elapsed >= 0.11
    assert elapsed < 0.25
