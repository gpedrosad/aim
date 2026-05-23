"""Debug de parseo CAM (posición, jugadores). Ver CAM_DEBUG_POS / CAM_DEBUG_PLAYERS."""

from __future__ import annotations

import os

import debug_log

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})


def _env_flag(name: str, *, default: str) -> bool:
    raw = os.environ.get(name, default).strip().lower()
    if raw in _FALSY:
        return False
    return raw in _TRUTHY or default not in _FALSY


def cam_debug_pos_enabled() -> bool:
    return _env_flag("CAM_DEBUG_POS", default="1")


def cam_debug_players_enabled() -> bool:
    return _env_flag("CAM_DEBUG_PLAYERS", default="0")


def log_cam_pos(message: str) -> None:
    if cam_debug_pos_enabled():
        debug_log.log(f"cam pos {message}")


def log_cam_player(message: str) -> None:
    if cam_debug_players_enabled():
        debug_log.log(f"cam player {message}")
