"""Ejecuta secuencias de pasos (flechas) confirmadas por posición .cam."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Sequence

# Patrón del estudio 20260522-170051 (3 derecha + 3 izquierda).
STUDY_WALK_3R3L: tuple[str, ...] = ("right", "right", "right", "left", "left", "left")

# Estudio 20260522-170051: ~465-582 ms entre pasos (humano en teclado).
STUDY_STEP_INTERVAL_MS = 549

# Modo hold (botón 3→3←): confirmación CAM breve + piso mínimo por paso.
HOLD_CONFIRM_TIMEOUT_S = 0.28
HOLD_MIN_STEP_S = 0.30
HOLD_POLL_S = 0.02

_DIRECTION_DELTA: dict[str, tuple[int, int, int]] = {
    "right": (1, 0, 0),
    "left": (-1, 0, 0),
    "down": (0, 1, 0),
    "up": (0, -1, 0),
}


@dataclass(frozen=True)
class WalkResult:
    steps_done: int
    total_steps: int
    message: str
    ok: bool


def _apply_delta(pos: tuple[int, int, int], direction: str) -> tuple[int, int, int]:
    dx, dy, dz = _DIRECTION_DELTA[direction]
    x, y, z = pos
    return x + dx, y + dy, z + dz


def _is_active(is_active: Callable[[], bool] | None) -> bool:
    return is_active is None or is_active()


def _wait_step_confirm(
    *,
    expected: tuple[int, int, int],
    get_position: Callable[[], tuple[int, int, int] | None],
    refresh_cam: Callable[[], None],
    timeout_s: float,
    poll_s: float,
    is_active: Callable[[], bool] | None = None,
) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if not _is_active(is_active):
            return False
        refresh_cam()
        pos = get_position()
        if pos == expected:
            return True
        time.sleep(poll_s)
    return False


def run_walk_sequence(
    steps: Sequence[str],
    *,
    press_step: Callable[[str], None],
    get_position: Callable[[], tuple[int, int, int] | None],
    refresh_cam: Callable[[], None],
    step_timeout_s: float = 2.5,
    fallback_step_s: float = 0.48,
    gap_after_step_s: float = 0.03,
    poll_s: float = 0.05,
    min_step_s: float | None = None,
    is_active: Callable[[], bool] | None = None,
) -> WalkResult:
    """Pulsa flechas en secuencia; espera confirmación 0x6D vía posición .cam.

    Si ``min_step_s`` está definido (modo hold del botón), cada paso dura al menos
    ese tiempo: primero intenta confirmar por CAM hasta ``step_timeout_s`` y
    completa el resto con sleep (sin sumar ``fallback_step_s`` extra).
    """
    total = len(steps)
    if total == 0:
        return WalkResult(0, 0, "Secuencia vacía", ok=False)

    refresh_cam()
    current = get_position()
    done = 0

    for direction in steps:
        if not _is_active(is_active):
            return WalkResult(done, total, "Detenido", ok=False)
        if direction not in _DIRECTION_DELTA:
            return WalkResult(done, total, f"Dirección inválida: {direction!r}", ok=False)

        step_started = time.monotonic()
        press_step(direction)
        if current is not None:
            expected = _apply_delta(current, direction)
            confirmed = _wait_step_confirm(
                expected=expected,
                get_position=get_position,
                refresh_cam=refresh_cam,
                timeout_s=step_timeout_s,
                poll_s=poll_s,
                is_active=is_active,
            )
            if not _is_active(is_active):
                return WalkResult(done, total, "Detenido", ok=False)
            if confirmed:
                current = expected
            else:
                refresh_cam()
                pos = get_position()
                if pos is not None:
                    current = pos
                if min_step_s is None:
                    time.sleep(fallback_step_s)
        else:
            if min_step_s is None:
                time.sleep(fallback_step_s)
            refresh_cam()
            current = get_position()

        done += 1
        if min_step_s is not None and _is_active(is_active):
            elapsed = time.monotonic() - step_started
            remaining = min_step_s - elapsed
            if remaining > 0:
                time.sleep(remaining)
        elif done < total and gap_after_step_s > 0 and _is_active(is_active):
            time.sleep(gap_after_step_s)

    label = f"{done} pasos"
    if total == 6 and tuple(steps) == STUDY_WALK_3R3L:
        label = "3→ + 3←"
    return WalkResult(done, total, f"Caminata {label} completada", ok=done == total)
