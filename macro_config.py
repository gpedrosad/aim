"""Config compartida del macro (ventana objetivo, lecturas HP para UI)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import AppKit
import Quartz

CONFIG_PATH = Path(__file__).resolve().parent / "macro_config.json"
MIN_BATTLE_AREA_WIDTH = 160
MIN_BATTLE_AREA_HEIGHT = 120
MIN_SCREEN_TARGET_AREA_WIDTH = 120
MIN_SCREEN_TARGET_AREA_HEIGHT = 120
MIN_RUNE_ITEM_AREA_WIDTH = 32
MIN_RUNE_ITEM_AREA_HEIGHT = 32
DEFAULT_RUNE_ITEM_AREA_X = 1825
DEFAULT_RUNE_ITEM_AREA_Y = 306
DEFAULT_RUNE_ITEM_AREA_WIDTH = 36
DEFAULT_RUNE_ITEM_AREA_HEIGHT = 36

ATTACK_MODE_AUTO = "auto"
ATTACK_MODE_INJECT = "inject"
ATTACK_MODE_HOTKEY = "hotkey"
ATTACK_MODE_MAP_TILE = "map_tile"
ATTACK_MODE_BATTLE = "battle_click"
ATTACK_MODE_RUNE = "rune_target"
ATTACK_MODES = (
    ATTACK_MODE_AUTO,
    ATTACK_MODE_INJECT,
    ATTACK_MODE_HOTKEY,
    ATTACK_MODE_MAP_TILE,
    ATTACK_MODE_BATTLE,
    ATTACK_MODE_RUNE,
)
ATTACK_MODE_OPTIONS = (
    ("Auto (.cam)", ATTACK_MODE_AUTO),
    ("Inyectar (.cam)", ATTACK_MODE_INJECT),
    ("Hotkey (.cam)", ATTACK_MODE_HOTKEY),
    ("Mapa (.cam)", ATTACK_MODE_MAP_TILE),
    ("Battle (clic)", ATTACK_MODE_BATTLE),
    ("Runa target (.cam)", ATTACK_MODE_RUNE),
)


@dataclass
class AutoAttackSettings:
    enabled: bool = False
    mode: str = ATTACK_MODE_AUTO
    cooldown_ms: int = 800
    battle_offset_x: int = 730
    battle_offset_y: int = 95
    battle_area_enabled: bool = False
    battle_area_x: int = 0
    battle_area_y: int = 0
    battle_area_width: int = 0
    battle_area_height: int = 0
    map_center_x: int = 450
    map_center_y: int = 380
    tile_px: int = 32
    double_click_battle: bool = True
    attack_key_code: int = 49
    use_attack_key: bool = True
    require_cam_target: bool = True
    rune_key_code: int = 120
    rune_activate_delay_ms: int = 60
    rune_require_battle_target: bool = True
    rune_players_only: bool = False
    rune_return_mouse: bool = True
    screen_target_area_enabled: bool = False
    screen_target_area_x: int = 0
    screen_target_area_y: int = 0
    screen_target_area_width: int = 0
    screen_target_area_height: int = 0
    rune_item_area_enabled: bool = True
    rune_item_area_x: int = DEFAULT_RUNE_ITEM_AREA_X
    rune_item_area_y: int = DEFAULT_RUNE_ITEM_AREA_Y
    rune_item_area_width: int = DEFAULT_RUNE_ITEM_AREA_WIDTH
    rune_item_area_height: int = DEFAULT_RUNE_ITEM_AREA_HEIGHT
    screen_target_hotkey_code: int = 23
    screen_target_apply_delay_ms: int = 35


@dataclass
class HpReading:
    current: int | None = None
    maximum: int | None = None
    raw_text: str = ""

    def label(self) -> str:
        if self.current is None and self.maximum is None:
            return "—"
        if self.maximum is not None and self.maximum > 0:
            cur = self.current if self.current is not None else 0
            pct = int(round(100.0 * cur / self.maximum))
            return f"{cur}/{self.maximum} ({pct}%)"
        if self.current is not None:
            return str(self.current)
        return "—"


@dataclass
class TargetWindow:
    owner_name: str = ""
    title: str = ""
    pid: int = 0
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0
    window_id: int = 0

    def is_valid(self) -> bool:
        return self.pid > 0 and self.width >= 120 and self.height >= 120

    def label(self) -> str:
        owner = self.owner_name or "App"
        title = (self.title or "").strip() or "sin titulo"
        if len(title) > 34:
            title = title[:31] + "..."
        return f"{owner} - {title} ({self.width}x{self.height})"

    def contains_screen_point(self, x: float, y: float, *, margin: int = 2) -> bool:
        if not self.is_valid():
            return False
        left = self.x + margin
        top = self.y + margin
        right = self.x + self.width - margin
        bottom = self.y + self.height - margin
        return left <= x <= right and top <= y <= bottom

    def is_frontmost(self) -> bool:
        if not self.is_valid():
            return False
        front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if front is None:
            return False
        return int(front.processIdentifier()) == self.pid


def load_target_window() -> TargetWindow:
    if not CONFIG_PATH.exists():
        return TargetWindow()
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        target = data.get("target_window", {})
        return TargetWindow(
            owner_name=str(target.get("owner_name", "") or ""),
            title=str(target.get("title", "") or ""),
            pid=int(target.get("pid", 0) or 0),
            x=int(target.get("x", 0) or 0),
            y=int(target.get("y", 0) or 0),
            width=int(target.get("width", 0) or 0),
            height=int(target.get("height", 0) or 0),
            window_id=int(target.get("window_id", 0) or 0),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return TargetWindow()


def load_auto_attack_settings() -> AutoAttackSettings:
    if not CONFIG_PATH.exists():
        return AutoAttackSettings()
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        raw = data.get("auto_attack", {})
        mode = str(raw.get("mode", ATTACK_MODE_AUTO) or ATTACK_MODE_AUTO)
        if mode not in ATTACK_MODES:
            mode = ATTACK_MODE_AUTO
        battle_area_enabled = bool(raw.get("battle_area_enabled", False))
        battle_area_width = max(int(raw.get("battle_area_width", 0) or 0), 0)
        battle_area_height = max(int(raw.get("battle_area_height", 0) or 0), 0)
        if battle_area_enabled and battle_area_width > 0:
            battle_area_width = max(battle_area_width, MIN_BATTLE_AREA_WIDTH)
        if battle_area_enabled and battle_area_height > 0:
            battle_area_height = max(battle_area_height, MIN_BATTLE_AREA_HEIGHT)
        screen_target_area_enabled = bool(raw.get("screen_target_area_enabled", False))
        screen_target_area_width = max(int(raw.get("screen_target_area_width", 0) or 0), 0)
        screen_target_area_height = max(int(raw.get("screen_target_area_height", 0) or 0), 0)
        if screen_target_area_enabled and screen_target_area_width > 0:
            screen_target_area_width = max(screen_target_area_width, MIN_SCREEN_TARGET_AREA_WIDTH)
        if screen_target_area_enabled and screen_target_area_height > 0:
            screen_target_area_height = max(screen_target_area_height, MIN_SCREEN_TARGET_AREA_HEIGHT)
        rune_item_area_enabled = bool(raw.get("rune_item_area_enabled", True))
        rune_item_area_width = max(
            int(raw.get("rune_item_area_width", DEFAULT_RUNE_ITEM_AREA_WIDTH) or DEFAULT_RUNE_ITEM_AREA_WIDTH),
            0,
        )
        rune_item_area_height = max(
            int(raw.get("rune_item_area_height", DEFAULT_RUNE_ITEM_AREA_HEIGHT) or DEFAULT_RUNE_ITEM_AREA_HEIGHT),
            0,
        )
        if rune_item_area_enabled and rune_item_area_width > 0:
            rune_item_area_width = max(rune_item_area_width, MIN_RUNE_ITEM_AREA_WIDTH)
        if rune_item_area_enabled and rune_item_area_height > 0:
            rune_item_area_height = max(rune_item_area_height, MIN_RUNE_ITEM_AREA_HEIGHT)
        return AutoAttackSettings(
            enabled=bool(raw.get("enabled", False)),
            mode=mode,
            cooldown_ms=max(int(raw.get("cooldown_ms", 800) or 800), 200),
            battle_offset_x=int(raw.get("battle_offset_x", 730) or 730),
            battle_offset_y=int(raw.get("battle_offset_y", 95) or 95),
            battle_area_enabled=battle_area_enabled,
            battle_area_x=max(int(raw.get("battle_area_x", 0) or 0), 0),
            battle_area_y=max(int(raw.get("battle_area_y", 0) or 0), 0),
            battle_area_width=battle_area_width,
            battle_area_height=battle_area_height,
            map_center_x=int(raw.get("map_center_x", 450) or 450),
            map_center_y=int(raw.get("map_center_y", 380) or 380),
            tile_px=max(int(raw.get("tile_px", 32) or 32), 8),
            double_click_battle=bool(raw.get("double_click_battle", True)),
            attack_key_code=int(raw.get("attack_key_code", 49) or 49),
            use_attack_key=bool(raw.get("use_attack_key", True)),
            require_cam_target=bool(raw.get("require_cam_target", True)),
            rune_key_code=int(raw.get("rune_key_code", 120) or 120),
            rune_activate_delay_ms=max(int(raw.get("rune_activate_delay_ms", 60) or 60), 0),
            rune_require_battle_target=bool(raw.get("rune_require_battle_target", True)),
            rune_players_only=bool(raw.get("rune_players_only", False)),
            rune_return_mouse=bool(raw.get("rune_return_mouse", True)),
            screen_target_area_enabled=screen_target_area_enabled,
            screen_target_area_x=max(int(raw.get("screen_target_area_x", 0) or 0), 0),
            screen_target_area_y=max(int(raw.get("screen_target_area_y", 0) or 0), 0),
            screen_target_area_width=screen_target_area_width,
            screen_target_area_height=screen_target_area_height,
            rune_item_area_enabled=rune_item_area_enabled,
            rune_item_area_x=max(int(raw.get("rune_item_area_x", DEFAULT_RUNE_ITEM_AREA_X) or DEFAULT_RUNE_ITEM_AREA_X), 0),
            rune_item_area_y=max(int(raw.get("rune_item_area_y", DEFAULT_RUNE_ITEM_AREA_Y) or DEFAULT_RUNE_ITEM_AREA_Y), 0),
            rune_item_area_width=rune_item_area_width,
            rune_item_area_height=rune_item_area_height,
            screen_target_hotkey_code=int(raw.get("screen_target_hotkey_code", 23) or 23),
            screen_target_apply_delay_ms=max(int(raw.get("screen_target_apply_delay_ms", 35) or 35), 0),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return AutoAttackSettings()


def refresh_target_window_geometry(window: TargetWindow) -> TargetWindow:
    """Actualiza x/y/ancho/alto desde la ventana en pantalla (mismo pid/título)."""
    if not window.is_valid():
        return window

    def _best_match(candidates: list[TargetWindow]) -> TargetWindow | None:
        if not candidates:
            return None
        title_key = window.title.strip().casefold()
        owner_key = window.owner_name.strip().casefold()
        best: tuple[int, TargetWindow] | None = None
        for candidate in candidates:
            score = 0
            candidate_title = candidate.title.strip().casefold()
            candidate_owner = candidate.owner_name.strip().casefold()
            if title_key and candidate_title == title_key:
                score += 100
            elif title_key and candidate_title and (title_key in candidate_title or candidate_title in title_key):
                score += 70
            if owner_key and candidate_owner == owner_key:
                score += 35
            if window.pid and candidate.pid == window.pid:
                score += 25
            score -= abs(candidate.width - window.width) + abs(candidate.height - window.height)
            score -= (abs(candidate.x - window.x) + abs(candidate.y - window.y)) // 2
            if best is None or score > best[0]:
                best = (score, candidate)
        return best[1] if best is not None else None

    searches = [
        {"owner_pid": window.pid} if window.pid else None,
        {"owner_name": window.owner_name} if window.owner_name else None,
        {},
    ]
    for search in searches:
        if search is None:
            continue
        candidates = list_target_windows(**search)
        match = _best_match(candidates)
        if match is not None:
            return match
    return window


def save_auto_attack_settings(settings: AutoAttackSettings) -> None:
    data: dict = {}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    data["auto_attack"] = asdict(settings)
    CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


from cam_player_guard import PlayerGuardSettings


def load_player_guard_settings() -> PlayerGuardSettings:
    if not CONFIG_PATH.exists():
        return PlayerGuardSettings()
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        raw = data.get("player_guard", {})
        return PlayerGuardSettings(
            enabled=bool(raw.get("enabled", False)),
            cooldown_s=max(float(raw.get("cooldown_s", 2) or 2), 0.5),
            require_cam_live=bool(raw.get("require_cam_live", False)),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return PlayerGuardSettings()


def save_player_guard_settings(settings: PlayerGuardSettings) -> None:
    data: dict = {}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    data["player_guard"] = asdict(settings)
    CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_auto_heal_settings() -> AutoHealSettings:
    from cam_auto_heal import (
        AutoHealSettings,
        DEFAULT_HEAL_DELAY_MS,
        DEFAULT_MIN_HP_PERCENT,
        SPELL_EXURA,
        normalize_heal_spell,
    )

    if not CONFIG_PATH.exists():
        return AutoHealSettings()
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        raw = data.get("auto_heal", {})
        return AutoHealSettings(
            enabled=bool(raw.get("enabled", False)),
            spell=normalize_heal_spell(str(raw.get("spell", SPELL_EXURA) or SPELL_EXURA)),
            min_hp_percent=max(1, min(int(raw.get("min_hp_percent", DEFAULT_MIN_HP_PERCENT) or DEFAULT_MIN_HP_PERCENT), 100)),
            delay_ms=max(int(raw.get("delay_ms", DEFAULT_HEAL_DELAY_MS) or DEFAULT_HEAL_DELAY_MS), 200),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return AutoHealSettings()


def save_auto_heal_settings(settings: AutoHealSettings) -> None:
    data: dict = {}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    data["auto_heal"] = asdict(settings)
    CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def save_target_window(window: TargetWindow | None) -> None:
    data: dict = {}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    if window is None or not window.is_valid():
        data.pop("target_window", None)
    else:
        data["target_window"] = asdict(window)
    CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def list_target_windows(
    owner_name: str | None = None,
    owner_pid: int | None = None,
) -> list[TargetWindow]:
    windows = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly,
        Quartz.kCGNullWindowID,
    ) or []

    ignored_owners = {
        "Dock",
        "Window Server",
        "Control Center",
        "Notification Center",
    }
    current_app = AppKit.NSRunningApplication.currentApplication()
    current_pid = int(current_app.processIdentifier()) if current_app is not None else -1
    targets: list[TargetWindow] = []
    seen: set[tuple[int, int, int, int, int, str]] = set()

    for info in windows:
        owner = str(info.get("kCGWindowOwnerName") or "").strip()
        if owner in ignored_owners:
            continue

        pid = int(info.get("kCGWindowOwnerPID", 0) or 0)
        if pid <= 0 or pid == current_pid:
            continue
        if owner_name and owner != owner_name:
            continue
        if owner_pid is not None and pid != owner_pid:
            continue

        layer = int(info.get("kCGWindowLayer", 0) or 0)
        if layer != 0:
            continue

        alpha = float(info.get("kCGWindowAlpha", 1.0) or 0.0)
        if alpha <= 0.0:
            continue

        bounds = info.get("kCGWindowBounds") or {}
        width = int(bounds.get("Width", 0) or 0)
        height = int(bounds.get("Height", 0) or 0)
        if width < 220 or height < 160:
            continue

        x = int(bounds.get("X", 0) or 0)
        y = int(bounds.get("Y", 0) or 0)
        title = str(info.get("kCGWindowName") or "").strip()
        window_id = int(info.get("kCGWindowNumber", 0) or 0)
        key = (pid, window_id, x, y, width, height, title)
        if key in seen:
            continue
        seen.add(key)
        targets.append(
            TargetWindow(
                owner_name=owner,
                title=title,
                pid=pid,
                x=x,
                y=y,
                width=width,
                height=height,
                window_id=window_id,
            )
        )

    return targets
