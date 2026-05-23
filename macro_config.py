"""Config compartida del macro (ventana objetivo, lecturas HP para UI)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import AppKit
import Quartz

CONFIG_PATH = Path(__file__).resolve().parent / "macro_config.json"

ATTACK_MODE_AUTO = "auto"
ATTACK_MODE_INJECT = "inject"
ATTACK_MODE_HOTKEY = "hotkey"
ATTACK_MODE_MAP_TILE = "map_tile"
ATTACK_MODE_BATTLE = "battle_click"
ATTACK_MODES = (
    ATTACK_MODE_AUTO,
    ATTACK_MODE_INJECT,
    ATTACK_MODE_HOTKEY,
    ATTACK_MODE_MAP_TILE,
    ATTACK_MODE_BATTLE,
)
ATTACK_MODE_OPTIONS = (
    ("Auto (.cam)", ATTACK_MODE_AUTO),
    ("Inyectar (.cam)", ATTACK_MODE_INJECT),
    ("Hotkey (.cam)", ATTACK_MODE_HOTKEY),
    ("Mapa (.cam)", ATTACK_MODE_MAP_TILE),
    ("Battle (clic)", ATTACK_MODE_BATTLE),
)


@dataclass
class AutoAttackSettings:
    enabled: bool = False
    mode: str = ATTACK_MODE_AUTO
    cooldown_ms: int = 800
    battle_offset_x: int = 730
    battle_offset_y: int = 95
    map_center_x: int = 450
    map_center_y: int = 380
    tile_px: int = 32
    double_click_battle: bool = True
    attack_key_code: int = 49
    use_attack_key: bool = True
    require_cam_target: bool = True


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
        return AutoAttackSettings(
            enabled=bool(raw.get("enabled", False)),
            mode=mode,
            cooldown_ms=max(int(raw.get("cooldown_ms", 800) or 800), 200),
            battle_offset_x=int(raw.get("battle_offset_x", 730) or 730),
            battle_offset_y=int(raw.get("battle_offset_y", 95) or 95),
            map_center_x=int(raw.get("map_center_x", 450) or 450),
            map_center_y=int(raw.get("map_center_y", 380) or 380),
            tile_px=max(int(raw.get("tile_px", 32) or 32), 8),
            double_click_battle=bool(raw.get("double_click_battle", True)),
            attack_key_code=int(raw.get("attack_key_code", 49) or 49),
            use_attack_key=bool(raw.get("use_attack_key", True)),
            require_cam_target=bool(raw.get("require_cam_target", True)),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return AutoAttackSettings()


def refresh_target_window_geometry(window: TargetWindow) -> TargetWindow:
    """Actualiza x/y/ancho/alto desde la ventana en pantalla (mismo pid/título)."""
    if not window.is_valid():
        return window
    candidates = list_target_windows(owner_pid=window.pid)
    if not candidates:
        return window
    title_key = window.title.strip().casefold()
    for candidate in candidates:
        if title_key and candidate.title.strip().casefold() == title_key:
            return candidate
    for candidate in candidates:
        if candidate.width == window.width and candidate.height == window.height:
            return candidate
    return candidates[0]


def save_auto_attack_settings(settings: AutoAttackSettings) -> None:
    data: dict = {}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    data["auto_attack"] = asdict(settings)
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
        key = (pid, x, y, width, height, title)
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
            )
        )

    return targets
