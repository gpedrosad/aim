#!/usr/bin/env python3
"""App standalone de AIM para macOS."""

from __future__ import annotations

from dataclasses import dataclass
import threading
import time
from typing import Any
from datetime import datetime
from pathlib import Path

import AppKit
import objc
from AppKit import (
    NSApp,
    NSApplication,
    NSBackingStoreBuffered,
    NSBezelBorder,
    NSBezelStyleRounded,
    NSButton,
    NSButtonTypeSwitch,
    NSColor,
    NSFont,
    NSMakeRect,
    NSScreen,
    NSScrollView,
    NSTextField,
    NSTextView,
    NSView,
    NSWindow,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject, NSTimer

from aim_history import (
    LATEST_DEBUG_SUMMARY_PATH,
    LATEST_STATUS_PATH,
    append_event,
    append_status_payload,
    history_dir,
)
from aim_screen_target_flow import (
    ScreenTargetFlowCheck,
    build_screen_target_flow_checks,
    first_missing_required,
    required_progress,
    required_ready,
)
from battle_auto_attack import calibrate_battle_offset_from_mouse, calibrate_offset_from_mouse, map_click_point
from battle_vision import BattleRegion, capture_region
from client_cam_hp import CamStatsWatcher
from inject_targets import resolve_attack_creature
from input_sim import MouseCaptureTap, accessibility_granted, request_accessibility
from macro_config import (
    DEFAULT_RUNE_ITEM_AREA_HEIGHT,
    DEFAULT_RUNE_ITEM_AREA_WIDTH,
    DEFAULT_RUNE_ITEM_AREA_X,
    DEFAULT_RUNE_ITEM_AREA_Y,
    MIN_BATTLE_AREA_HEIGHT,
    MIN_BATTLE_AREA_WIDTH,
    MIN_RUNE_ITEM_AREA_HEIGHT,
    MIN_RUNE_ITEM_AREA_WIDTH,
    MIN_SCREEN_TARGET_AREA_HEIGHT,
    MIN_SCREEN_TARGET_AREA_WIDTH,
    load_auto_attack_settings,
    load_target_window,
    refresh_target_window_geometry,
    save_auto_attack_settings,
    save_target_window,
)
from screen_target_action import (
    DEFAULT_SCREEN_TARGET_H,
    DEFAULT_SCREEN_TARGET_W,
    infer_screen_target_viewport_region,
    inspect_screen_target_visual,
    perform_screen_target_item_use_live,
    rune_item_region,
    screen_target_region,
)

WIN_W = 1040
WIN_H = 760
LEFT_W = 260
PAD = 14
LOG_PATH = Path(__file__).resolve().with_name("aim_standalone.log")
SELECTION_CAPTURE_PATH = Path(__file__).resolve().parent / "aim_history" / "latest-selected-battle-zone.png"
SCREEN_TARGET_CAPTURE_PATH = Path(__file__).resolve().parent / "aim_history" / "latest-selected-screen-target-zone.png"
RUNE_ITEM_CAPTURE_PATH = Path(__file__).resolve().parent / "aim_history" / "latest-selected-rune-item-zone.png"
DEFAULT_BATTLE_AREA_W = 240
DEFAULT_BATTLE_AREA_H = 360
DEFAULT_RUNE_ITEM_SLOT_W = 36
DEFAULT_RUNE_ITEM_SLOT_H = 36

ZONE_BATTLE = "battle"
ZONE_SCREEN_TARGET = "screen_target"
ZONE_RUNE_ITEM = "rune_item"
ZONE_LABELS = {
    ZONE_SCREEN_TARGET: "Target pantalla",
    ZONE_RUNE_ITEM: "Item/runa",
}
ZONE_OVERLAY_TITLES = {
    ZONE_SCREEN_TARGET: "TARGET",
    ZONE_RUNE_ITEM: "ITEM",
}
ZONE_OVERLAY_COLORS = {
    ZONE_SCREEN_TARGET: NSColor.systemOrangeColor(),
    ZONE_RUNE_ITEM: NSColor.systemBlueColor(),
}


def _log(message: str) -> None:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(f"[{timestamp}] {message}\n")
    except OSError:
        pass


def _bounds_from_center(
    center_x: int,
    center_y: int,
    *,
    width: int,
    height: int,
) -> tuple[int, int, int, int]:
    half_w = int(width) // 2
    half_h = int(height) // 2
    return (
        int(center_x) - half_w,
        int(center_y) - half_h,
        int(center_x) + (int(width) - half_w),
        int(center_y) + (int(height) - half_h),
    )


def _bounds_center(bounds: tuple[int, int, int, int] | None) -> tuple[float, float] | None:
    if bounds is None:
        return None
    x_pos, y_pos, width, height = bounds
    return (float(x_pos) + (float(width) / 2.0), float(y_pos) + (float(height) / 2.0))


@dataclass(frozen=True)
class ScreenTargetSnapshot:
    target: object
    settings: object
    tracker: object | None
    cam_live: bool
    cam_path: str | None
    accessibility_ok: bool
    game_front: bool
    map_click_label: str


def _screen_target_accessibility_ok() -> bool:
    try:
        return accessibility_granted()
    except Exception:
        return True


def _screen_target_game_front(target) -> bool:
    if not target.is_valid():
        return False
    try:
        return target.is_frontmost()
    except Exception:
        return False


def _screen_target_map_click_label(target, tracker, settings) -> str:
    if tracker is None or getattr(tracker, "self_pos", None) is None:
        return "—"
    creature = resolve_attack_creature(tracker)
    if creature is None:
        return "—"
    try:
        point = map_click_point(target, tracker.self_pos, creature, settings)
    except Exception:
        return "—"
    if point is None:
        return "—"
    return f"{creature.name} @ ({point[0]:.0f},{point[1]:.0f})"


def evaluate_screen_target_status() -> ScreenTargetSnapshot:
    settings = load_auto_attack_settings()
    target = load_target_window()
    refreshed_target = refresh_target_window_geometry(target)
    if refreshed_target != target:
        target = refreshed_target
        try:
            save_target_window(target)
        except OSError:
            pass
    watcher = CamStatsWatcher()
    watcher.poll()
    tracker = watcher.event_log.visible if watcher.event_log is not None else None
    cam_path = watcher.current_cam_path() or None
    return ScreenTargetSnapshot(
        target=target,
        settings=settings,
        tracker=tracker,
        cam_live=bool(watcher.is_live),
        cam_path=cam_path,
        accessibility_ok=_screen_target_accessibility_ok(),
        game_front=_screen_target_game_front(target),
        map_click_label=_screen_target_map_click_label(target, tracker, settings),
    )


def make_label(
    text: str,
    x: float,
    y: float,
    w: float,
    *,
    size: float = 12,
    bold: bool = False,
    color=None,
) -> NSTextField:
    label = NSTextField.labelWithString_(text)
    label.setFrame_(NSMakeRect(x, y, w, 20))
    label.setFont_(NSFont.boldSystemFontOfSize_(size) if bold else NSFont.systemFontOfSize_(size))
    if color is not None:
        label.setTextColor_(color)
    return label


def make_button(title: str, x: float, y: float, w: float, action: str, target) -> NSButton:
    btn = NSButton.alloc().initWithFrame_(NSMakeRect(x, y, w, 28))
    btn.setTitle_(title)
    btn.setBezelStyle_(NSBezelStyleRounded)
    btn.setTarget_(target)
    btn.setAction_(action)
    return btn


def make_checkbox(title: str, x: float, y: float, w: float, action: str, target) -> NSButton:
    btn = NSButton.alloc().initWithFrame_(NSMakeRect(x, y, w, 22))
    btn.setButtonType_(NSButtonTypeSwitch)
    btn.setTitle_(title)
    btn.setFont_(NSFont.systemFontOfSize_(11))
    btn.setTarget_(target)
    btn.setAction_(action)
    return btn


class AimBattleOverlayView(NSView):
    HANDLE_SIZE = 24.0

    def initWithFrame_(self, frame):
        self = objc.super(AimBattleOverlayView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.controller = None
        self.drag_mode = None
        self.drag_start_point = None
        self.drag_start_bounds = None
        self.labels: dict[str, NSTextField] = {}
        self.zone_title_label = None
        self.editing = False
        self.setWantsLayer_(True)
        self._apply_zone_style("BATTLE", NSColor.systemRedColor(), editing=False)
        self._build_labels()
        return self

    def isFlipped(self) -> bool:
        return True

    def hitTest_(self, _point):
        return self

    @objc.python_method
    def attach_controller(self, controller) -> None:
        self.controller = controller

    @objc.python_method
    def _build_labels(self) -> None:
        title = NSTextField.labelWithString_("BATTLE")
        title.setFont_(NSFont.boldSystemFontOfSize_(12))
        title.setTextColor_(NSColor.whiteColor())
        title.setAlignment_(AppKit.NSTextAlignmentCenter)
        title.setSelectable_(False)
        title.setBezeled_(False)
        title.setEditable_(False)
        title.setDrawsBackground_(False)
        title.setWantsLayer_(True)
        layer = title.layer()
        if layer is not None:
            layer.setCornerRadius_(5.0)
            layer.setBackgroundColor_(NSColor.blackColor().colorWithAlphaComponent_(0.75).CGColor())
        self.addSubview_(title)
        self.zone_title_label = title
        for key, title in (
            ("top_left", "Sup-izq"),
            ("top_right", "Sup-der"),
            ("bottom_left", "Inf-izq"),
            ("bottom_right", "Inf-der"),
            ("move", "Mover"),
        ):
            label = NSTextField.labelWithString_(title)
            label.setFont_(NSFont.boldSystemFontOfSize_(11))
            label.setTextColor_(NSColor.whiteColor())
            label.setAlignment_(AppKit.NSTextAlignmentCenter)
            label.setSelectable_(False)
            label.setBezeled_(False)
            label.setEditable_(False)
            label.setDrawsBackground_(False)
            label.setWantsLayer_(True)
            layer = label.layer()
            if layer is not None:
                layer.setCornerRadius_(4.0)
                layer.setBackgroundColor_(NSColor.blackColor().colorWithAlphaComponent_(0.62).CGColor())
            self.addSubview_(label)
            self.labels[key] = label
        self.layout_labels()

    @objc.python_method
    def layout_labels(self) -> None:
        width = float(self.frame().size.width)
        height = float(self.frame().size.height)
        label_w = min(72.0, max(54.0, width / 3.0))
        label_h = 18.0
        pad = 6.0
        if self.zone_title_label is not None:
            title_w = min(max(90.0, width / 2.4), max(120.0, width - 16.0))
            self.zone_title_label.setFrame_(
                NSMakeRect(max(8.0, (width - title_w) / 2.0), pad, float(title_w), 20.0)
            )
        placements = {
            "top_left": (pad, pad + 24.0),
            "top_right": (max(pad, width - label_w - pad), pad + 24.0),
            "bottom_left": (pad, max(pad, height - label_h - pad)),
            "bottom_right": (max(pad, width - label_w - pad), max(pad, height - label_h - pad)),
            "move": (max(pad, (width - label_w) / 2.0), max(pad, (height - label_h) / 2.0)),
        }
        for key, label in self.labels.items():
            x_pos, y_pos = placements[key]
            label.setFrame_(NSMakeRect(float(x_pos), float(y_pos), float(label_w), float(label_h)))

    def setFrame_(self, frame) -> None:
        objc.super(AimBattleOverlayView, self).setFrame_(frame)
        self.layout_labels()

    @objc.python_method
    def _apply_zone_style(self, title: str, color, *, editing: bool) -> None:
        layer = self.layer()
        if layer is not None:
            layer.setCornerRadius_(4.0)
            layer.setBorderWidth_(3.0 if editing else 2.0)
            layer.setBorderColor_(color.CGColor())
            layer.setBackgroundColor_(color.colorWithAlphaComponent_(0.12 if editing else 0.04).CGColor())
        if self.zone_title_label is not None:
            self.zone_title_label.setStringValue_(title if editing else f"{title} · PASIVO")
            title_layer = self.zone_title_label.layer()
            if title_layer is not None:
                title_layer.setBackgroundColor_(
                    NSColor.blackColor().colorWithAlphaComponent_(0.78 if editing else 0.38).CGColor()
                )
        move_only = False
        if self.controller is not None and getattr(self.controller, "_overlay_kind_forces_move_only", None):
            try:
                move_only = bool(self.controller._overlay_kind_forces_move_only())
            except Exception:
                move_only = False
        for key, label in self.labels.items():
            label.setHidden_(not editing or (move_only and key != "move"))

    @objc.python_method
    def set_zone_style(self, title: str, color, *, editing: bool) -> None:
        self.editing = editing
        self._apply_zone_style(title, color, editing=editing)

    @objc.python_method
    def _handle_rects(self) -> dict[str, tuple[float, float, float, float]]:
        width = float(self.frame().size.width)
        height = float(self.frame().size.height)
        size = self.HANDLE_SIZE
        return {
            "top_left": (0.0, 0.0, size, size),
            "top_right": (max(0.0, width - size), 0.0, size, size),
            "bottom_left": (0.0, max(0.0, height - size), size, size),
            "bottom_right": (max(0.0, width - size), max(0.0, height - size), size, size),
        }

    @objc.python_method
    def _rect_contains(self, rect: tuple[float, float, float, float], point) -> bool:
        x_pos, y_pos, width, height = rect
        return x_pos <= point.x <= x_pos + width and y_pos <= point.y <= y_pos + height

    @objc.python_method
    def _drag_mode_for_point(self, point) -> str:
        if self.controller is not None and getattr(self.controller, "_overlay_kind_forces_move_only", None):
            try:
                if bool(self.controller._overlay_kind_forces_move_only()):
                    return "move"
            except Exception:
                pass
        for key, rect in self._handle_rects().items():
            if self._rect_contains(rect, point):
                return key
        return "move"

    @objc.python_method
    def _bounds_for_drag(self, point) -> tuple[int, int, int, int] | None:
        if self.drag_start_bounds is None or self.drag_start_point is None or self.drag_mode is None:
            return None
        start_x, start_y, width, height = self.drag_start_bounds
        left = float(start_x)
        top = float(start_y)
        right = float(start_x + width)
        bottom = float(start_y + height)
        dx = float(point.x - self.drag_start_point[0])
        dy = float(point.y - self.drag_start_point[1])
        if self.drag_mode == "move":
            left += dx
            right += dx
            top += dy
            bottom += dy
        elif self.drag_mode == "top_left":
            left += dx
            top += dy
        elif self.drag_mode == "top_right":
            right += dx
            top += dy
        elif self.drag_mode == "bottom_left":
            left += dx
            bottom += dy
        elif self.drag_mode == "bottom_right":
            right += dx
            bottom += dy
        return (int(round(left)), int(round(top)), int(round(right - left)), int(round(bottom - top)))

    def mouseDown_(self, event) -> None:
        if self.controller is None:
            return
        point = self.convertPoint_fromView_(event.locationInWindow(), None)
        bounds = self.controller._overlay_active_screen_bounds()
        if bounds is None:
            return
        self.drag_mode = self._drag_mode_for_point(point)
        self.drag_start_point = (float(point.x), float(point.y))
        self.drag_start_bounds = bounds
        self.controller._overlay_drag_began(bounds, self.drag_mode)

    def mouseDragged_(self, event) -> None:
        if self.controller is None:
            return
        point = self.convertPoint_fromView_(event.locationInWindow(), None)
        bounds = self._bounds_for_drag(point)
        if bounds is not None:
            self.controller._overlay_drag_updated(bounds, self.drag_mode or "move")

    def mouseUp_(self, event) -> None:
        if self.controller is not None:
            point = self.convertPoint_fromView_(event.locationInWindow(), None)
            bounds = self._bounds_for_drag(point)
            if bounds is not None:
                self.controller._overlay_drag_updated(bounds, self.drag_mode or "move")
            self.controller._overlay_drag_ended(self.drag_mode or "move")
        self.drag_mode = None
        self.drag_start_point = None
        self.drag_start_bounds = None


class AimStandaloneApp(NSObject):
    def init(self):
        self = objc.super(AimStandaloneApp, self).init()
        if self is None:
            return None
        self.window = None
        self.text_view = None
        self.status_label = None
        self.feedback_label = None
        self.auto_refresh_checkbox = None
        self.probe_button = None
        self.copy_state_button = None
        self.copy_debug_button = None
        self.delay_value_label = None
        self.set_rune_item_button = None
        self.zone_action_buttons: list[NSButton] = []
        self.overlay_window = None
        self.overlay_view = None
        self.overlay_visible = False
        self.overlay_kind = ZONE_SCREEN_TARGET
        self.overlay_interactive = False
        self.overlay_dragging = False
        self.overlay_preview_screen_bounds = None
        self.last_capture_paths = {
            ZONE_SCREEN_TARGET: str(SCREEN_TARGET_CAPTURE_PATH) if SCREEN_TARGET_CAPTURE_PATH.exists() else None,
            ZONE_RUNE_ITEM: str(RUNE_ITEM_CAPTURE_PATH) if RUNE_ITEM_CAPTURE_PATH.exists() else None,
        }
        self.hotkey_capture_tap = None
        self.global_key_monitor = None
        self.local_key_monitor = None
        self.hotkey_monitor_mode = "pending"
        self.hotkey_monitor_detail = "Monitor pendiente"
        self.hotkey_accessibility_prompted = False
        self.last_hotkey_dispatch_at = 0.0
        self.screen_target_action_busy = False
        self.timer = None
        self.last_snapshot = None
        self.last_screen_target_visual = None
        self.last_screen_target_flow = None
        self.last_error = None
        self.last_rendered_body = ""
        self.last_screen_target_action = "Todavía no se disparó la tecla 5."
        self.refresh_seq = 0
        self.last_refresh_reason = "startup"
        self.last_blocking_key = ""
        self.last_screen_target_key = ""
        self.refresh_in_progress = False
        self.refresh_started_at = 0.0
        self.refresh_inflight_seq = 0
        self.refresh_inflight_reason = ""
        self.refresh_stuck_logged = False
        return self

    def applicationDidFinishLaunching_(self, _notification) -> None:
        _log("applicationDidFinishLaunching")
        self._history_event("app_start", "AIM standalone iniciado")
        self._build_window()
        self._install_hotkeys()
        self._start_timer()
        self._request_refresh("startup")
        if self.window is not None:
            self.window.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)

    def applicationShouldTerminateAfterLastWindowClosed_(self, _sender) -> bool:
        return True

    def windowWillClose_(self, _notification) -> None:
        self._history_event("app_close", "AIM standalone cerrado")
        self._hide_overlay_window()
        self._remove_hotkeys()
        self._stop_timer()
        NSApp().terminate_(None)

    @objc.python_method
    def _build_window(self) -> None:
        _log("_build_window start")
        screen = NSScreen.mainScreen().frame()
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(
                (screen.size.width - WIN_W) / 2,
                (screen.size.height - WIN_H) / 2,
                WIN_W,
                WIN_H,
            ),
            NSWindowStyleMaskTitled
            | NSWindowStyleMaskClosable
            | NSWindowStyleMaskMiniaturizable
            | NSWindowStyleMaskResizable,
            NSBackingStoreBuffered,
            False,
        )
        self.window.setTitle_("Ramonia Screen Target")
        self.window.setMinSize_((820, 560))
        self.window.setReleasedWhenClosed_(False)
        self.window.setDelegate_(self)

        content = self.window.contentView()

        left = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, LEFT_W, WIN_H))
        left.setAutoresizingMask_(AppKit.NSViewHeightSizable)
        content.addSubview_(left)

        right_x = LEFT_W + 1
        right = NSView.alloc().initWithFrame_(NSMakeRect(right_x, 0, WIN_W - right_x, WIN_H))
        right.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        content.addSubview_(right)

        title = make_label("Screen Target", PAD, WIN_H - 38, LEFT_W - 2 * PAD, size=14, bold=True)
        left.addSubview_(title)
        easy = make_label("Flujo único", PAD, WIN_H - 64, LEFT_W - 2 * PAD, size=11)
        left.addSubview_(easy)
        helper = make_label(
            "1. Ventana fijada\n2. Screen Capture + Accesibilidad\n3. Zona target\n4. Zona item/runa\n5. Juego al frente\n6. Probar ahora o tecla 5",
            PAD,
            WIN_H - 220,
            LEFT_W - 2 * PAD,
            size=11,
            color=NSColor.secondaryLabelColor(),
        )
        helper.setFrame_(NSMakeRect(PAD, WIN_H - 236, LEFT_W - 2 * PAD, 176))
        helper.setUsesSingleLineMode_(False)
        helper.setAllowsDefaultTighteningForTruncation_(False)
        helper.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        left.addSubview_(helper)

        status = make_label("Evaluando AIM...", PAD, WIN_H - 34, WIN_W - right_x - 220, size=12, bold=True)
        right.addSubview_(status)
        self.status_label = status

        refresh_btn = make_button("Actualizar", WIN_W - right_x - 192, WIN_H - 42, 90, "refresh:", self)
        refresh_btn.setAutoresizingMask_(AppKit.NSViewMinXMargin | AppKit.NSViewMinYMargin)
        right.addSubview_(refresh_btn)

        trigger_btn = make_button("Probar ahora", WIN_W - right_x - 96, WIN_H - 42, 90, "probeCurrentFlow:", self)
        trigger_btn.setAutoresizingMask_(AppKit.NSViewMinXMargin | AppKit.NSViewMinYMargin)
        right.addSubview_(trigger_btn)

        auto_refresh = make_checkbox("Auto (2 s)", PAD, WIN_H - 62, 100, "toggleAutoRefresh:", self)
        auto_refresh.setState_(1)
        right.addSubview_(auto_refresh)
        self.auto_refresh_checkbox = auto_refresh

        feedback = make_label(
            "App enfocada solo en target en pantalla + item/runa, con fallback .cam visible para debug.",
            PAD,
            WIN_H - 88,
            WIN_W - right_x - 2 * PAD,
            size=11,
            color=NSColor.secondaryLabelColor(),
        )
        feedback.setFrame_(NSMakeRect(PAD, WIN_H - 94, WIN_W - right_x - 2 * PAD, 40))
        feedback.setUsesSingleLineMode_(False)
        feedback.setAllowsDefaultTighteningForTruncation_(False)
        feedback.setLineBreakMode_(AppKit.NSLineBreakByWordWrapping)
        right.addSubview_(feedback)
        self.feedback_label = feedback

        btn_row_y = WIN_H - 134
        probe_btn = make_button("Probar ahora", PAD, btn_row_y, 108, "probeCurrentFlow:", self)
        right.addSubview_(probe_btn)
        self.probe_button = probe_btn
        copy_state_btn = make_button("Copiar estado", PAD + 120, btn_row_y, 110, "copyState:", self)
        right.addSubview_(copy_state_btn)
        self.copy_state_button = copy_state_btn
        copy_debug_btn = make_button("Copiar debug", PAD + 238, btn_row_y, 110, "copyDebug:", self)
        right.addSubview_(copy_debug_btn)
        self.copy_debug_button = copy_debug_btn

        screen_target_row_y = WIN_H - 168
        right.addSubview_(
            make_label(
                "Target pantalla:",
                PAD,
                screen_target_row_y + 4,
                104,
                size=11,
                color=NSColor.secondaryLabelColor(),
            )
        )
        screen_target_specs = (
            ("Editar target", PAD + 108, 100, "toggleScreenTargetOverlay:"),
            ("Mouse->Target", PAD + 216, 118, "screenTargetAreaFromMouse:"),
            ("Reset target", PAD + 342, 96, "resetScreenTargetArea:"),
            ("Foto target", PAD + 446, 96, "captureScreenTargetArea:"),
        )
        for title, x_pos, width, action in screen_target_specs:
            btn = make_button(title, x_pos, screen_target_row_y, width, action, self)
            right.addSubview_(btn)
            self.zone_action_buttons.append(btn)

        rune_item_row_y = WIN_H - 202
        right.addSubview_(
            make_label(
                "Item/runa:",
                PAD,
                rune_item_row_y + 4,
                88,
                size=11,
                color=NSColor.secondaryLabelColor(),
            )
        )
        rune_item_specs = (
            ("Editar item", PAD + 108, 94, "toggleRuneItemOverlay:"),
            ("Set item", PAD + 210, 76, "setRuneItemArea:"),
            ("Mouse->Item", PAD + 294, 98, "runeItemAreaFromMouse:"),
            ("Reset item", PAD + 400, 84, "resetRuneItemArea:"),
            ("Foto item", PAD + 492, 84, "captureRuneItemArea:"),
        )
        for title, x_pos, width, action in rune_item_specs:
            btn = make_button(title, x_pos, rune_item_row_y, width, action, self)
            right.addSubview_(btn)
            self.zone_action_buttons.append(btn)
            if action == "setRuneItemArea:":
                self.set_rune_item_button = btn

        delay_row_y = WIN_H - 236
        right.addSubview_(
            make_label(
                "Delay runa->target:",
                PAD,
                delay_row_y + 4,
                118,
                size=11,
                color=NSColor.secondaryLabelColor(),
            )
        )
        delay_specs = (
            ("-10", PAD + 126, 46, "delayTargetMinus10:"),
            ("-1", PAD + 180, 42, "delayTargetMinus1:"),
            ("+1", PAD + 320, 42, "delayTargetPlus1:"),
            ("+10", PAD + 370, 46, "delayTargetPlus10:"),
        )
        for title, x_pos, width, action in delay_specs:
            right.addSubview_(make_button(title, x_pos, delay_row_y, width, action, self))
        delay_value = make_label("35 ms", PAD + 232, delay_row_y + 4, 78, size=12, bold=True)
        right.addSubview_(delay_value)
        self.delay_value_label = delay_value

        hotkey_hint = make_label(
            "Tecla 5: click derecho en item/runa -> click izquierdo al target. Si no ve rojo, cae a .cam.",
            PAD,
            WIN_H - 268,
            WIN_W - right_x - 2 * PAD,
            size=10,
            color=NSColor.secondaryLabelColor(),
        )
        right.addSubview_(hotkey_hint)

        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(PAD, PAD, WIN_W - right_x - 2 * PAD, WIN_H - 286))
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        scroll.setBorderType_(NSBezelBorder)
        scroll.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        right.addSubview_(scroll)

        text = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, WIN_W - right_x - 48, WIN_H - 216))
        text.setEditable_(False)
        text.setSelectable_(True)
        text.setFont_(NSFont.monospacedSystemFontOfSize_weight_(12, 0.0))
        scroll.setDocumentView_(text)
        self.text_view = text

        self._update_probe_button()
        self._update_zone_action_buttons()
        self._update_delay_controls()
        _log("_build_window done")

    @objc.python_method
    def _update_probe_button(self) -> None:
        if self.probe_button is None:
            return
        self.probe_button.setEnabled_(True)

    @objc.python_method
    def _update_zone_action_buttons(self) -> None:
        target = self._current_target()
        enabled = target.is_valid()
        for btn in self.zone_action_buttons:
            btn.setEnabled_(enabled)
        if self.set_rune_item_button is not None:
            self.set_rune_item_button.setEnabled_(enabled and self._pending_rune_item_preview_ready())

    @objc.python_method
    def _update_delay_controls(self) -> None:
        if self.delay_value_label is None:
            return
        delay_ms = max(int(getattr(self._current_settings(), "screen_target_apply_delay_ms", 35) or 35), 0)
        self.delay_value_label.setStringValue_(f"{delay_ms} ms")

    @objc.python_method
    def _update_battle_hint_buttons(self) -> None:
        self._update_zone_action_buttons()

    @objc.python_method
    def _overlay_kind_forces_move_only(self) -> bool:
        return self.overlay_kind == ZONE_RUNE_ITEM

    @objc.python_method
    def _pending_rune_item_preview_ready(self) -> bool:
        if self.overlay_kind != ZONE_RUNE_ITEM:
            return False
        target = self._current_target()
        if not target.is_valid():
            return False
        local = self._screen_to_local_bounds(target, self.overlay_preview_screen_bounds)
        return local is not None

    @objc.python_method
    def _current_settings(self):
        if self.last_snapshot is not None:
            return self.last_snapshot.settings
        return load_auto_attack_settings()

    @objc.python_method
    def _current_target(self):
        if self.last_snapshot is not None and self.last_snapshot.target.is_valid():
            return self.last_snapshot.target
        return load_target_window()

    @objc.python_method
    def _current_manual_battle_area(self, settings=None) -> tuple[int, int, int, int] | None:
        settings = settings or self._current_settings()
        if not bool(getattr(settings, "battle_area_enabled", False)):
            return None
        width = int(getattr(settings, "battle_area_width", 0) or 0)
        height = int(getattr(settings, "battle_area_height", 0) or 0)
        if width < MIN_BATTLE_AREA_WIDTH or height < MIN_BATTLE_AREA_HEIGHT:
            return None
        return (
            int(getattr(settings, "battle_area_x", 0) or 0),
            int(getattr(settings, "battle_area_y", 0) or 0),
            width,
            height,
        )

    @objc.python_method
    def _current_manual_screen_target_area(self, settings=None) -> tuple[int, int, int, int] | None:
        settings = settings or self._current_settings()
        if not bool(getattr(settings, "screen_target_area_enabled", False)):
            return None
        width = int(getattr(settings, "screen_target_area_width", 0) or 0)
        height = int(getattr(settings, "screen_target_area_height", 0) or 0)
        if width < MIN_SCREEN_TARGET_AREA_WIDTH or height < MIN_SCREEN_TARGET_AREA_HEIGHT:
            return None
        return (
            int(getattr(settings, "screen_target_area_x", 0) or 0),
            int(getattr(settings, "screen_target_area_y", 0) or 0),
            width,
            height,
        )

    @objc.python_method
    def _current_manual_rune_item_area(self, settings=None) -> tuple[int, int, int, int] | None:
        settings = settings or self._current_settings()
        if not bool(getattr(settings, "rune_item_area_enabled", False)):
            return None
        width = int(getattr(settings, "rune_item_area_width", 0) or 0)
        height = int(getattr(settings, "rune_item_area_height", 0) or 0)
        if width < MIN_RUNE_ITEM_AREA_WIDTH or height < MIN_RUNE_ITEM_AREA_HEIGHT:
            return None
        return (
            int(getattr(settings, "rune_item_area_x", 0) or 0),
            int(getattr(settings, "rune_item_area_y", 0) or 0),
            width,
            height,
        )

    @objc.python_method
    def _local_to_screen_bounds(self, target, bounds: tuple[int, int, int, int] | None) -> tuple[int, int, int, int] | None:
        if bounds is None or not target.is_valid():
            return None
        x, y, width, height = bounds
        return (target.x + x, target.y + y, width, height)

    @objc.python_method
    def _screen_to_local_bounds(self, target, bounds: tuple[int, int, int, int] | None) -> tuple[int, int, int, int] | None:
        if bounds is None or not target.is_valid():
            return None
        x, y, width, height = bounds
        return (x - target.x, y - target.y, width, height)

    @objc.python_method
    def _default_battle_area(self, target, settings) -> tuple[int, int, int, int] | None:
        if not target.is_valid():
            return None
        left = int(getattr(settings, "battle_offset_x", 0) or 0) - 140
        top = int(getattr(settings, "battle_offset_y", 0) or 0) - 150
        return self._normalize_local_area(
            target,
            left=left,
            top=top,
            right=left + DEFAULT_BATTLE_AREA_W,
            bottom=top + DEFAULT_BATTLE_AREA_H,
        )

    @objc.python_method
    def _default_screen_target_area(self, target, settings) -> tuple[int, int, int, int] | None:
        if not target.is_valid():
            return None
        center_x = int(getattr(settings, "map_center_x", target.width // 2) or (target.width // 2))
        center_y = int(getattr(settings, "map_center_y", target.height // 2) or (target.height // 2))
        return self._normalize_local_area(
            target,
            left=center_x - (DEFAULT_SCREEN_TARGET_W // 2),
            top=center_y - (DEFAULT_SCREEN_TARGET_H // 2),
            right=center_x + (DEFAULT_SCREEN_TARGET_W // 2),
            bottom=center_y + (DEFAULT_SCREEN_TARGET_H // 2),
            min_width=MIN_SCREEN_TARGET_AREA_WIDTH,
            min_height=MIN_SCREEN_TARGET_AREA_HEIGHT,
        )

    @objc.python_method
    def _default_rune_item_area(self, target, settings) -> tuple[int, int, int, int] | None:
        if not target.is_valid():
            return None
        left = int(getattr(settings, "rune_item_area_x", DEFAULT_RUNE_ITEM_AREA_X) or DEFAULT_RUNE_ITEM_AREA_X)
        top = int(getattr(settings, "rune_item_area_y", DEFAULT_RUNE_ITEM_AREA_Y) or DEFAULT_RUNE_ITEM_AREA_Y)
        width = int(
            getattr(settings, "rune_item_area_width", DEFAULT_RUNE_ITEM_AREA_WIDTH) or DEFAULT_RUNE_ITEM_AREA_WIDTH
        )
        height = int(
            getattr(settings, "rune_item_area_height", DEFAULT_RUNE_ITEM_AREA_HEIGHT) or DEFAULT_RUNE_ITEM_AREA_HEIGHT
        )
        return self._normalize_local_area(
            target,
            left=left,
            top=top,
            right=left + width,
            bottom=top + height,
            min_width=MIN_RUNE_ITEM_AREA_WIDTH,
            min_height=MIN_RUNE_ITEM_AREA_HEIGHT,
        )

    @objc.python_method
    def _fixed_rune_item_area_from_center(self, target, center_x: int, center_y: int) -> tuple[int, int, int, int] | None:
        left, top, right, bottom = _bounds_from_center(
            center_x,
            center_y,
            width=DEFAULT_RUNE_ITEM_SLOT_W,
            height=DEFAULT_RUNE_ITEM_SLOT_H,
        )
        return self._normalize_local_area(
            target,
            left=left,
            top=top,
            right=right,
            bottom=bottom,
            min_width=MIN_RUNE_ITEM_AREA_WIDTH,
            min_height=MIN_RUNE_ITEM_AREA_HEIGHT,
        )

    @objc.python_method
    def _seed_rune_item_preview(self, area: tuple[int, int, int, int] | None, *, source: str) -> bool:
        target = self._current_target()
        if not target.is_valid() or area is None:
            return False
        screen_bounds = self._local_to_screen_bounds(target, area)
        if screen_bounds is None:
            return False
        self.overlay_kind = ZONE_RUNE_ITEM
        self.overlay_visible = True
        self.overlay_preview_screen_bounds = screen_bounds
        self._set_overlay_interactive(True)
        self._update_overlay_window()
        center_local = _bounds_center(area)
        self._history_event(
            "rune_item_preview_seed",
            f"Preview item/runa listo desde {source}",
            preview_source=source,
            local_x=int(area[0]),
            local_y=int(area[1]),
            width=int(area[2]),
            height=int(area[3]),
            center_local=[round(center_local[0], 2), round(center_local[1], 2)] if center_local is not None else None,
            screen_bounds=list(screen_bounds),
        )
        self._set_feedback(
            (
                f"Cuadrado item/runa 36x36 listo en local ({area[0]}, {area[1]}). "
                "Arrastralo y después presioná Set item."
            ),
            ok=True,
        )
        self._render_current_state()
        self._update_zone_action_buttons()
        return True

    @objc.python_method
    def _current_area_bounds_for(
        self,
        kind: str,
    ) -> tuple[object, tuple[int, int, int, int] | None, tuple[int, int, int, int] | None]:
        target = self._current_target()
        settings = self._current_settings()
        if not target.is_valid():
            return target, None, None
        if self.overlay_preview_screen_bounds is not None:
            local_preview = self._screen_to_local_bounds(target, self.overlay_preview_screen_bounds)
            if local_preview is not None:
                return target, local_preview, self.overlay_preview_screen_bounds
        if kind == ZONE_BATTLE:
            local = self._current_manual_battle_area(settings)
            default_local = self._default_battle_area(target, settings)
            min_width = MIN_BATTLE_AREA_WIDTH
            min_height = MIN_BATTLE_AREA_HEIGHT
        elif kind == ZONE_SCREEN_TARGET:
            local = self._current_manual_screen_target_area(settings)
            default_local = self._default_screen_target_area(target, settings)
            min_width = MIN_SCREEN_TARGET_AREA_WIDTH
            min_height = MIN_SCREEN_TARGET_AREA_HEIGHT
        else:
            local = self._current_manual_rune_item_area(settings)
            default_local = self._default_rune_item_area(target, settings)
            min_width = MIN_RUNE_ITEM_AREA_WIDTH
            min_height = MIN_RUNE_ITEM_AREA_HEIGHT
        if local is not None:
            normalized_local = self._normalize_local_area(
                target,
                left=local[0],
                top=local[1],
                right=local[0] + local[2],
                bottom=local[1] + local[3],
                min_width=min_width,
                min_height=min_height,
            )
            if normalized_local is not None:
                local = normalized_local
        if local is None and kind == ZONE_BATTLE and self.last_snapshot is not None:
            visual = self.last_snapshot.visual_targeting
            local = self._screen_to_local_bounds(target, visual.battle_bounds)
            if local is None and visual.candidate_bounds:
                local = self._screen_to_local_bounds(target, visual.candidate_bounds[0])
        if local is None:
            local = default_local
        screen_bounds = self._local_to_screen_bounds(target, local)
        return target, local, screen_bounds

    @objc.python_method
    def _current_area_bounds(self) -> tuple[object, tuple[int, int, int, int] | None, tuple[int, int, int, int] | None]:
        return self._current_area_bounds_for(self.overlay_kind)

    @objc.python_method
    def _overlay_active_screen_bounds(self) -> tuple[int, int, int, int] | None:
        _target, _local, screen_bounds = self._current_area_bounds()
        return screen_bounds

    @objc.python_method
    def _normalize_local_area(
        self,
        target,
        *,
        left: int,
        top: int,
        right: int,
        bottom: int,
        min_width: int = MIN_BATTLE_AREA_WIDTH,
        min_height: int = MIN_BATTLE_AREA_HEIGHT,
    ) -> tuple[int, int, int, int] | None:
        if not target.is_valid():
            return None
        max_x = max(target.width - 4, 0)
        max_y = max(target.height - 4, 0)
        left = max(0, min(int(left), max_x))
        top = max(0, min(int(top), max_y))
        right = max(0, min(int(right), target.width))
        bottom = max(0, min(int(bottom), target.height))
        if right - left < min_width:
            if left + min_width <= target.width:
                right = left + min_width
            else:
                left = max(0, target.width - min_width)
                right = target.width
        if bottom - top < min_height:
            if top + min_height <= target.height:
                bottom = top + min_height
            else:
                top = max(0, target.height - min_height)
                bottom = target.height
        width = max(0, right - left)
        height = max(0, bottom - top)
        if width < max(int(min_width), 1) or height < max(int(min_height), 1):
            return None
        return left, top, width, height

    @objc.python_method
    def _persist_battle_hint(self, offset_x: int, offset_y: int, *, source: str) -> None:
        target = self._current_target()
        if not target.is_valid():
            self._history_event("battle_hint_update_failed", "Sin ventana objetivo valida", hint_source=source)
            self._set_feedback("Primero fijá una ventana del juego valida.", ok=False)
            return
        max_x = max(target.width - 4, 0)
        max_y = max(target.height - 4, 0)
        local_x = max(0, min(int(offset_x), max_x))
        local_y = max(0, min(int(offset_y), max_y))
        try:
            settings = load_auto_attack_settings()
            settings.battle_offset_x = local_x
            settings.battle_offset_y = local_y
            save_auto_attack_settings(settings)
        except OSError as exc:
            self._history_event(
                "battle_hint_update_failed",
                f"No se pudo guardar zona Battle: {exc}",
                hint_source=source,
                local_x=local_x,
                local_y=local_y,
            )
            self._set_feedback(f"No se pudo guardar zona Battle: {exc}", ok=False)
            return
        if self.last_snapshot is not None:
            self.last_snapshot.settings.battle_offset_x = local_x
            self.last_snapshot.settings.battle_offset_y = local_y
        screen_x = target.x + local_x
        screen_y = target.y + local_y
        message = f"Zona Battle -> local ({local_x}, {local_y}) · pantalla ({screen_x}, {screen_y})"
        self._history_event(
            "battle_hint_update",
            message,
            hint_source=source,
            local_x=local_x,
            local_y=local_y,
            screen_x=screen_x,
            screen_y=screen_y,
            target_window_id=int(getattr(target, "window_id", 0) or 0),
        )
        self._update_battle_hint_buttons()
        self._render_current_state()
        self._update_overlay_window()
        self._set_feedback(message, ok=True)
        self._request_refresh("battle_hint_update")

    @objc.python_method
    def _persist_battle_area(self, area: tuple[int, int, int, int] | None, *, source: str) -> None:
        self._persist_area(ZONE_BATTLE, area, source=source)

    @objc.python_method
    def _persist_screen_target_area(self, area: tuple[int, int, int, int] | None, *, source: str) -> None:
        self._persist_area(ZONE_SCREEN_TARGET, area, source=source)

    @objc.python_method
    def _persist_rune_item_area(self, area: tuple[int, int, int, int] | None, *, source: str) -> None:
        self._persist_area(ZONE_RUNE_ITEM, area, source=source)

    @objc.python_method
    def _persist_area(self, kind: str, area: tuple[int, int, int, int] | None, *, source: str) -> None:
        target = self._current_target()
        label = ZONE_LABELS.get(kind, "Zona")
        if not target.is_valid():
            self._history_event(f"{kind}_area_update_failed", "Sin ventana objetivo valida", area_source=source)
            self._set_feedback("Primero fijá una ventana del juego valida.", ok=False)
            return
        self.overlay_dragging = False
        self.overlay_preview_screen_bounds = None
        self.overlay_kind = kind
        self.overlay_visible = kind != ZONE_RUNE_ITEM
        self._set_overlay_interactive(False)
        try:
            settings = load_auto_attack_settings()
            if area is None:
                if kind == ZONE_BATTLE:
                    settings.battle_area_enabled = False
                    settings.battle_area_x = 0
                    settings.battle_area_y = 0
                    settings.battle_area_width = 0
                    settings.battle_area_height = 0
                elif kind == ZONE_SCREEN_TARGET:
                    settings.screen_target_area_enabled = False
                    settings.screen_target_area_x = 0
                    settings.screen_target_area_y = 0
                    settings.screen_target_area_width = 0
                    settings.screen_target_area_height = 0
                else:
                    settings.rune_item_area_enabled = False
                    settings.rune_item_area_x = 0
                    settings.rune_item_area_y = 0
                    settings.rune_item_area_width = 0
                    settings.rune_item_area_height = 0
            else:
                if kind == ZONE_BATTLE:
                    settings.battle_area_enabled = True
                    settings.battle_area_x = int(area[0])
                    settings.battle_area_y = int(area[1])
                    settings.battle_area_width = int(area[2])
                    settings.battle_area_height = int(area[3])
                elif kind == ZONE_SCREEN_TARGET:
                    settings.screen_target_area_enabled = True
                    settings.screen_target_area_x = int(area[0])
                    settings.screen_target_area_y = int(area[1])
                    settings.screen_target_area_width = int(area[2])
                    settings.screen_target_area_height = int(area[3])
                else:
                    settings.rune_item_area_enabled = True
                    settings.rune_item_area_x = int(area[0])
                    settings.rune_item_area_y = int(area[1])
                    settings.rune_item_area_width = int(area[2])
                    settings.rune_item_area_height = int(area[3])
            save_auto_attack_settings(settings)
        except OSError as exc:
            self._history_event(
                f"{kind}_area_update_failed",
                f"No se pudo guardar área {label}: {exc}",
                area_source=source,
            )
            self._set_feedback(f"No se pudo guardar área {label}: {exc}", ok=False)
            return
        if self.last_snapshot is not None:
            if kind == ZONE_BATTLE:
                self.last_snapshot.settings.battle_area_enabled = bool(area is not None)
                self.last_snapshot.settings.battle_area_x = int(area[0]) if area is not None else 0
                self.last_snapshot.settings.battle_area_y = int(area[1]) if area is not None else 0
                self.last_snapshot.settings.battle_area_width = int(area[2]) if area is not None else 0
                self.last_snapshot.settings.battle_area_height = int(area[3]) if area is not None else 0
            elif kind == ZONE_SCREEN_TARGET:
                self.last_snapshot.settings.screen_target_area_enabled = bool(area is not None)
                self.last_snapshot.settings.screen_target_area_x = int(area[0]) if area is not None else 0
                self.last_snapshot.settings.screen_target_area_y = int(area[1]) if area is not None else 0
                self.last_snapshot.settings.screen_target_area_width = int(area[2]) if area is not None else 0
                self.last_snapshot.settings.screen_target_area_height = int(area[3]) if area is not None else 0
            else:
                self.last_snapshot.settings.rune_item_area_enabled = bool(area is not None)
                self.last_snapshot.settings.rune_item_area_x = int(area[0]) if area is not None else 0
                self.last_snapshot.settings.rune_item_area_y = int(area[1]) if area is not None else 0
                self.last_snapshot.settings.rune_item_area_width = int(area[2]) if area is not None else 0
                self.last_snapshot.settings.rune_item_area_height = int(area[3]) if area is not None else 0
        if area is None:
            self._history_event(f"{kind}_area_reset", f"Área manual {label} limpiada", area_source=source)
            self._set_feedback(f"Área manual {label} limpiada.", ok=True)
        else:
            screen_bounds = self._local_to_screen_bounds(target, area)
            center_local = _bounds_center(area)
            center_screen = _bounds_center(screen_bounds)
            if kind == ZONE_RUNE_ITEM:
                prefix = "Slot fijo por defecto" if source == "reset_default" else "Slot fijo"
                message = (
                    f"{prefix} {label} -> local ({area[0]}, {area[1]}, {area[2]}x{area[3]})"
                    f" · centro local ({int(center_local[0])}, {int(center_local[1])})"
                    " · cuadro oculto"
                )
            else:
                message = f"Área {label} manual -> local ({area[0]}, {area[1]}, {area[2]}x{area[3]})"
            self._history_event(
                f"{kind}_area_update",
                message,
                area_source=source,
                local_x=int(area[0]),
                local_y=int(area[1]),
                width=int(area[2]),
                height=int(area[3]),
                screen_bounds=list(screen_bounds) if screen_bounds is not None else None,
                center_local=[round(center_local[0], 2), round(center_local[1], 2)] if center_local is not None else None,
                center_screen=[round(center_screen[0], 2), round(center_screen[1], 2)] if center_screen is not None else None,
            )
            self._set_feedback(message, ok=True)
        if kind == ZONE_RUNE_ITEM:
            self.overlay_visible = False
            self._hide_overlay_window()
        self._update_overlay_window()
        self._render_current_state()
        self._request_refresh(f"{kind}_area_update")

    @objc.python_method
    def _screen_bounds_to_ns_rect(self, bounds: tuple[int, int, int, int]) -> object:
        x, y, width, height = bounds
        screen = NSScreen.mainScreen()
        screen_height = float(screen.frame().size.height) if screen is not None else float(y + height + 100)
        return NSMakeRect(float(x), screen_height - float(y) - float(height), float(width), float(height))

    @objc.python_method
    def _ensure_overlay_window(self) -> None:
        if self.overlay_window is not None and self.overlay_view is not None:
            return
        overlay = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 120, 120),
            NSWindowStyleMaskBorderless,
            NSBackingStoreBuffered,
            False,
        )
        overlay.setReleasedWhenClosed_(False)
        overlay.setOpaque_(False)
        overlay.setBackgroundColor_(NSColor.clearColor())
        overlay.setHasShadow_(False)
        overlay.setIgnoresMouseEvents_(not self.overlay_interactive)
        overlay.setLevel_(AppKit.NSStatusWindowLevel)
        try:
            overlay.setCollectionBehavior_(
                AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
            )
        except Exception:
            pass
        view = AimBattleOverlayView.alloc().initWithFrame_(NSMakeRect(0, 0, 120, 120))
        view.attach_controller(self)
        overlay.setContentView_(view)
        self.overlay_window = overlay
        self.overlay_view = view

    @objc.python_method
    def _set_overlay_interactive(self, interactive: bool) -> None:
        self.overlay_interactive = bool(interactive)
        if self.overlay_window is not None:
            self.overlay_window.setIgnoresMouseEvents_(not self.overlay_interactive)
        if self.overlay_view is not None and hasattr(self.overlay_view, "set_zone_style"):
            self.overlay_view.set_zone_style(
                ZONE_OVERLAY_TITLES.get(self.overlay_kind, "ZONA"),
                ZONE_OVERLAY_COLORS.get(self.overlay_kind, NSColor.systemRedColor()),
                editing=self.overlay_interactive,
            )

    @objc.python_method
    def _update_overlay_window(self) -> None:
        if not self.overlay_visible:
            self._hide_overlay_window()
            return
        _target, _local, screen_bounds = self._current_area_bounds()
        if screen_bounds is None:
            self._hide_overlay_window()
            return
        self._ensure_overlay_window()
        if self.overlay_window is None or self.overlay_view is None:
            return
        ns_rect = self._screen_bounds_to_ns_rect(screen_bounds)
        self.overlay_window.setFrame_display_(ns_rect, True)
        self.overlay_view.setFrame_(NSMakeRect(0, 0, float(screen_bounds[2]), float(screen_bounds[3])))
        if hasattr(self.overlay_view, "set_zone_style"):
            self.overlay_view.set_zone_style(
                ZONE_OVERLAY_TITLES.get(self.overlay_kind, "ZONA"),
                ZONE_OVERLAY_COLORS.get(self.overlay_kind, NSColor.systemRedColor()),
                editing=self.overlay_interactive,
            )
        self.overlay_window.setIgnoresMouseEvents_(not self.overlay_interactive)
        if hasattr(self.overlay_view, "layout_labels"):
            self.overlay_view.layout_labels()
        self.overlay_window.orderFrontRegardless()
        self._update_battle_hint_buttons()

    @objc.python_method
    def _hide_overlay_window(self) -> None:
        self.overlay_interactive = False
        if self.overlay_window is not None:
            self.overlay_window.setIgnoresMouseEvents_(True)
            self.overlay_window.orderOut_(None)

    @objc.python_method
    def _overlay_drag_began(self, bounds: tuple[int, int, int, int], drag_mode: str) -> None:
        self._set_overlay_interactive(True)
        self.overlay_dragging = True
        self.overlay_preview_screen_bounds = bounds
        self._history_event("overlay_drag_begin", f"Overlay drag {drag_mode}", drag_mode=drag_mode)

    @objc.python_method
    def _overlay_drag_updated(self, bounds: tuple[int, int, int, int], drag_mode: str) -> None:
        target = self._current_target()
        if not target.is_valid():
            return
        local = self._screen_to_local_bounds(target, bounds)
        if local is None:
            return
        if self.overlay_kind == ZONE_BATTLE:
            min_width = MIN_BATTLE_AREA_WIDTH
            min_height = MIN_BATTLE_AREA_HEIGHT
        elif self.overlay_kind == ZONE_SCREEN_TARGET:
            min_width = MIN_SCREEN_TARGET_AREA_WIDTH
            min_height = MIN_SCREEN_TARGET_AREA_HEIGHT
        else:
            min_width = MIN_RUNE_ITEM_AREA_WIDTH
            min_height = MIN_RUNE_ITEM_AREA_HEIGHT
        normalized = self._normalize_local_area(
            target,
            left=local[0],
            top=local[1],
            right=local[0] + local[2],
            bottom=local[1] + local[3],
            min_width=min_width,
            min_height=min_height,
        )
        if normalized is None:
            return
        self.overlay_dragging = True
        self.overlay_preview_screen_bounds = self._local_to_screen_bounds(target, normalized)
        self._update_overlay_window()
        if normalized is not None:
            self._set_feedback(
                f"Arrastrando {ZONE_LABELS.get(self.overlay_kind, 'zona')} {drag_mode}: local ({normalized[0]}, {normalized[1]}, {normalized[2]}x{normalized[3]})",
                ok=None,
            )

    @objc.python_method
    def _overlay_drag_ended(self, drag_mode: str) -> None:
        target = self._current_target()
        preview = self.overlay_preview_screen_bounds
        self.overlay_dragging = False
        if self.overlay_kind != ZONE_RUNE_ITEM:
            self._set_overlay_interactive(False)
        if not target.is_valid() or preview is None:
            if self.overlay_kind != ZONE_RUNE_ITEM:
                self.overlay_preview_screen_bounds = None
            self._update_overlay_window()
            return
        local = self._screen_to_local_bounds(target, preview)
        if self.overlay_kind != ZONE_RUNE_ITEM:
            self.overlay_preview_screen_bounds = None
        if local is None:
            self._update_overlay_window()
            return
        if self.overlay_kind == ZONE_RUNE_ITEM:
            normalized = self._fixed_rune_item_area_from_center(
                target,
                int(round(local[0] + (local[2] / 2.0))),
                int(round(local[1] + (local[3] / 2.0))),
            )
            if normalized is None:
                self._update_overlay_window()
                return
            self.overlay_preview_screen_bounds = self._local_to_screen_bounds(target, normalized)
            self._update_overlay_window()
            self._set_feedback(
                (
                    f"Item/runa seleccionado en local ({normalized[0]}, {normalized[1]}, {normalized[2]}x{normalized[3]}). "
                    "Presioná Set item para guardar."
                ),
                ok=True,
            )
            self._history_event(
                "rune_item_preview_move",
                "Preview item/runa movido",
                drag_mode=drag_mode,
                local_x=int(normalized[0]),
                local_y=int(normalized[1]),
                width=int(normalized[2]),
                height=int(normalized[3]),
            )
            self._update_zone_action_buttons()
            return
        if self.overlay_kind == ZONE_BATTLE:
            min_width = MIN_BATTLE_AREA_WIDTH
            min_height = MIN_BATTLE_AREA_HEIGHT
        elif self.overlay_kind == ZONE_SCREEN_TARGET:
            min_width = MIN_SCREEN_TARGET_AREA_WIDTH
            min_height = MIN_SCREEN_TARGET_AREA_HEIGHT
        else:
            min_width = MIN_RUNE_ITEM_AREA_WIDTH
            min_height = MIN_RUNE_ITEM_AREA_HEIGHT
        normalized = self._normalize_local_area(
            target,
            left=local[0],
            top=local[1],
            right=local[0] + local[2],
            bottom=local[1] + local[3],
            min_width=min_width,
            min_height=min_height,
        )
        if normalized is None:
            self._update_overlay_window()
            return
        self._persist_area(self.overlay_kind, normalized, source=f"overlay_{drag_mode}")

    @objc.python_method
    def _save_capture_to_path(self, captured, path: Path) -> str | None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            image = captured[4]
            rep = AppKit.NSBitmapImageRep.alloc().initWithCGImage_(image)
            if rep is None:
                return None
            data = rep.representationUsingType_properties_(AppKit.NSPNGFileType, None)
            if data is None:
                return None
            ok = bool(data.writeToFile_atomically_(str(path), True))
            return str(path) if ok else None
        except Exception:
            return None

    @objc.python_method
    def _capture_selected_battle_area(self) -> str | None:
        return self._capture_selected_area_for_kind(ZONE_BATTLE)

    @objc.python_method
    def _capture_selected_area_for_kind(self, kind: str) -> str | None:
        target, _local, screen_bounds = self._current_area_bounds_for(kind)
        if screen_bounds is None or not target.is_valid():
            return None
        region = BattleRegion(
            x=int(screen_bounds[0]),
            y=int(screen_bounds[1]),
            width=int(screen_bounds[2]),
            height=int(screen_bounds[3]),
            window_id=int(getattr(target, "window_id", 0) or 0),
        )
        captured = capture_region(region)
        if captured is None:
            return None
        if kind == ZONE_BATTLE:
            capture_path = SELECTION_CAPTURE_PATH
        elif kind == ZONE_SCREEN_TARGET:
            capture_path = SCREEN_TARGET_CAPTURE_PATH
        else:
            capture_path = RUNE_ITEM_CAPTURE_PATH
        saved = self._save_capture_to_path(captured, capture_path)
        if saved is not None:
            self.last_capture_paths[kind] = saved
        return saved

    @objc.python_method
    def _format_bounds_screen(self, bounds: tuple[int, int, int, int] | None) -> str:
        if bounds is None:
            return "—"
        x, y, width, height = bounds
        return f"{width}x{height} @ ({x}, {y})"

    @objc.python_method
    def _format_bounds_local(self, bounds: tuple[int, int, int, int] | None, target) -> str:
        if bounds is None or not target.is_valid():
            return "—"
        x, y, width, height = bounds
        return f"{width}x{height} @ ({x - target.x}, {y - target.y})"

    @objc.python_method
    def _auto_refresh_enabled(self) -> bool:
        return bool(self.auto_refresh_checkbox is not None and self.auto_refresh_checkbox.state() == 1)

    @objc.python_method
    def _set_feedback(self, text: str, *, ok: bool | None = None) -> None:
        if self.feedback_label is None:
            return
        self.feedback_label.setStringValue_(text)
        color = NSColor.secondaryLabelColor()
        if ok is True:
            color = NSColor.systemGreenColor()
        elif ok is False:
            color = NSColor.systemRedColor()
        self.feedback_label.setTextColor_(color)

    @objc.python_method
    def _persist_screen_target_apply_delay_ms(self, delay_ms: int, *, source: str) -> None:
        delay_ms = max(int(delay_ms), 0)
        try:
            settings = load_auto_attack_settings()
            settings.screen_target_apply_delay_ms = delay_ms
            save_auto_attack_settings(settings)
        except OSError as exc:
            self._history_event(
                "screen_target_delay_update_failed",
                f"No se pudo guardar delay runa->target: {exc}",
                delay_source=source,
                delay_ms=delay_ms,
            )
            self._set_feedback(f"No se pudo guardar delay runa->target: {exc}", ok=False)
            return
        if self.last_snapshot is not None:
            self.last_snapshot.settings.screen_target_apply_delay_ms = delay_ms
        self._history_event(
            "screen_target_delay_update",
            f"Delay runa->target -> {delay_ms} ms",
            delay_source=source,
            delay_ms=delay_ms,
        )
        self._update_delay_controls()
        self._render_current_state()
        self._set_feedback(f"Delay runa->target ajustado a {delay_ms} ms.", ok=True)
        self._request_refresh("screen_target_delay_update")

    @objc.python_method
    def _adjust_screen_target_apply_delay_ms(self, delta: int, *, source: str) -> None:
        current = max(int(getattr(self._current_settings(), "screen_target_apply_delay_ms", 35) or 35), 0)
        self._persist_screen_target_apply_delay_ms(current + int(delta), source=source)

    @objc.python_method
    def _screen_target_flow_state(self, snapshot, screen_target_visual) -> dict[str, object]:
        target_label = snapshot.target.label() if snapshot.target.is_valid() else "Sin ventana fijada"
        screen_target_region_obj = screen_target_region(snapshot.target, snapshot.settings)
        screen_target_bounds_screen = (
            (
                int(screen_target_region_obj.x),
                int(screen_target_region_obj.y),
                int(screen_target_region_obj.width),
                int(screen_target_region_obj.height),
            )
            if screen_target_region_obj is not None
            else None
        )
        screen_target_bounds_local = self._screen_to_local_bounds(snapshot.target, screen_target_bounds_screen)
        rune_item_region_obj = rune_item_region(snapshot.target, snapshot.settings)
        rune_item_bounds_screen = (
            (
                int(rune_item_region_obj.x),
                int(rune_item_region_obj.y),
                int(rune_item_region_obj.width),
                int(rune_item_region_obj.height),
            )
            if rune_item_region_obj is not None
            else None
        )
        rune_item_bounds_local = self._screen_to_local_bounds(snapshot.target, rune_item_bounds_screen)
        visual_target_bounds_screen = (
            tuple(int(value) for value in screen_target_visual.target_bounds)
            if screen_target_visual is not None and screen_target_visual.target_bounds is not None
            else None
        )
        visual_target_bounds_local = self._screen_to_local_bounds(snapshot.target, visual_target_bounds_screen)
        visual_area_bounds_screen = (
            tuple(int(value) for value in screen_target_visual.area_bounds)
            if screen_target_visual is not None and screen_target_visual.area_bounds is not None
            else None
        )
        visual_area_bounds_local = self._screen_to_local_bounds(snapshot.target, visual_area_bounds_screen)

        if snapshot.tracker is None:
            fallback_detail = "Sin tracker .cam cargado"
        elif snapshot.map_click_label == "—":
            fallback_detail = "Tracker .cam activo pero sin punto de fallback"
        else:
            fallback_detail = f"Fallback listo: {snapshot.map_click_label}"

        checks = build_screen_target_flow_checks(
            target_valid=snapshot.target.is_valid(),
            target_detail=target_label,
            screen_capture_ok=bool(screen_target_visual.screen_capture_ok) if screen_target_visual is not None else False,
            screen_capture_detail=(
                screen_target_visual.reason
                if screen_target_visual is not None
                else "Sin evaluación de captura"
            ),
            accessibility_ok=bool(snapshot.accessibility_ok),
            accessibility_detail=(
                "macOS puede enviar clicks"
                if snapshot.accessibility_ok
                else "Falta permiso de Accesibilidad"
            ),
            game_front=bool(snapshot.game_front),
            game_front_detail=(
                "El juego está al frente"
                if snapshot.game_front
                else "Traé el juego al frente antes de probar"
            ),
            screen_target_area_ready=screen_target_bounds_local is not None,
            screen_target_area_detail=(
                f"local ({screen_target_bounds_local[0]}, {screen_target_bounds_local[1]}, {screen_target_bounds_local[2]}x{screen_target_bounds_local[3]})"
                if screen_target_bounds_local is not None
                else "Definí la zona target con overlay o Mouse->Target"
            ),
            rune_item_area_ready=rune_item_bounds_local is not None,
            rune_item_area_detail=(
                f"local ({rune_item_bounds_local[0]}, {rune_item_bounds_local[1]}, {rune_item_bounds_local[2]}x{rune_item_bounds_local[3]})"
                if rune_item_bounds_local is not None
                else "Definí la zona item/runa con overlay o Mouse->Item"
            ),
            visual_target_ready=bool(screen_target_visual.target_visible) if screen_target_visual is not None else False,
            visual_target_detail=(
                screen_target_visual.reason
                if screen_target_visual is not None
                else "Sin evaluación visual del target"
            ),
            cam_fallback_ready=bool(snapshot.cam_live and snapshot.tracker is not None and snapshot.map_click_label != "—"),
            cam_fallback_detail=fallback_detail,
        )
        blocker = first_missing_required(checks)
        passed_required, total_required = required_progress(checks)
        ready = required_ready(checks)
        next_action = (
            blocker.detail
            if blocker is not None
            else "Usá Probar ahora o la tecla 5 para validar el flujo real."
        )
        return {
            "checks": checks,
            "blocker": blocker,
            "passed_required": passed_required,
            "total_required": total_required,
            "ready": ready,
            "next_action": next_action,
            "target_label": target_label,
            "screen_target_bounds_screen": screen_target_bounds_screen,
            "screen_target_bounds_local": screen_target_bounds_local,
            "rune_item_bounds_screen": rune_item_bounds_screen,
            "rune_item_bounds_local": rune_item_bounds_local,
            "visual_target_bounds_screen": visual_target_bounds_screen,
            "visual_target_bounds_local": visual_target_bounds_local,
            "visual_area_bounds_screen": visual_area_bounds_screen,
            "visual_area_bounds_local": visual_area_bounds_local,
            "fallback_detail": fallback_detail,
        }

    @objc.python_method
    def _screen_target_flow_payload(self, flow_state: dict[str, object], screen_target_visual) -> dict[str, object]:
        checks = flow_state.get("checks") or []
        blocker = flow_state.get("blocker")
        serial_checks = []
        failed = []
        for check in checks:
            if not isinstance(check, ScreenTargetFlowCheck):
                continue
            row = {
                "key": check.key,
                "label": check.label,
                "passed": bool(check.passed),
                "detail": check.detail,
                "required": bool(check.required),
            }
            serial_checks.append(row)
            if not check.passed:
                failed.append(
                    {
                        "check_id": check.key,
                        "label": check.label,
                        "detail": check.detail,
                        "required": bool(check.required),
                    }
                )
        return {
            "ready": bool(flow_state.get("ready")),
            "required_passed": int(flow_state.get("passed_required") or 0),
            "required_total": int(flow_state.get("total_required") or 0),
            "blocking_key": getattr(blocker, "key", None),
            "blocking_label": getattr(blocker, "label", ""),
            "blocking_detail": getattr(blocker, "detail", ""),
            "next_action": str(flow_state.get("next_action", "") or ""),
            "checks": serial_checks,
            "failed_checks": failed,
            "last_action": self.last_screen_target_action,
            "visual": {
                "screen_capture_ok": bool(screen_target_visual.screen_capture_ok) if screen_target_visual is not None else False,
                "target_visible": bool(screen_target_visual.target_visible) if screen_target_visual is not None else False,
                "reason": screen_target_visual.reason if screen_target_visual is not None else "Sin evaluación visual del target",
                "detection_source": getattr(screen_target_visual, "detection_source", "") if screen_target_visual is not None else "",
                "area_bounds": list(screen_target_visual.area_bounds) if screen_target_visual is not None and screen_target_visual.area_bounds is not None else None,
                "target_bounds": list(screen_target_visual.target_bounds) if screen_target_visual is not None and screen_target_visual.target_bounds is not None else None,
                "target_point": list(screen_target_visual.target_point) if screen_target_visual is not None and screen_target_visual.target_point is not None else None,
                "debug_capture_path": getattr(screen_target_visual, "debug_capture_path", None) if screen_target_visual is not None else None,
            },
        }

    @objc.python_method
    def _history_event(self, event_type: str, message: str, **extra: object) -> None:
        try:
            if "source" in extra:
                extra = dict(extra)
                extra["detail_source"] = extra.pop("source")
            append_event(event_type, message, source="aim_standalone", **extra)
        except Exception as exc:
            _log(f"history_event_error {event_type}: {exc.__class__.__name__}: {exc}")

    @objc.python_method
    def _log_status_snapshot(self, *, error: str | None = None, refresh_elapsed_ms: int | None = None) -> None:
        snapshot = self.last_snapshot
        if snapshot is None:
            return
        try:
            flow_state = self.last_screen_target_flow or {}
            screen_target_visual = self.last_screen_target_visual
            flow_payload = self._screen_target_flow_payload(flow_state, screen_target_visual)
            attack_creature = resolve_attack_creature(snapshot.tracker) if snapshot.tracker is not None else None
            now_ts = time.time()
            payload = {
                "record_type": "status",
                "ts": round(now_ts, 3),
                "at": datetime.fromtimestamp(now_ts).astimezone().isoformat(timespec="seconds"),
                "source": "aim_standalone",
                "refresh_reason": self.last_refresh_reason,
                "refresh_seq": int(self.refresh_seq),
                "refresh_elapsed_ms": refresh_elapsed_ms,
                "error": error,
                "selected_step_id": "screen_target_flow",
                "ready_for_rune": bool(flow_payload["ready"]),
                "wizard": {
                    "current_step_id": "screen_target_flow",
                    "blocking_reason": str(flow_payload.get("blocking_detail", "") or ""),
                    "next_action": str(flow_payload.get("next_action", "") or ""),
                    "next_step_id": None,
                    "progress_pct": int(
                        round(
                            100.0
                            * (int(flow_payload.get("required_passed", 0) or 0))
                            / max(int(flow_payload.get("required_total", 0) or 0), 1)
                        )
                    ),
                    "all_core_passed": bool(flow_payload.get("ready")),
                },
                "cam": {
                    "live": bool(snapshot.cam_live),
                    "path": snapshot.cam_path,
                },
                "target_window": {
                    "valid": bool(snapshot.target.is_valid()),
                    "label": snapshot.target.label() if snapshot.target.is_valid() else "Sin ventana fijada",
                    "pid": int(getattr(snapshot.target, "pid", 0) or 0),
                    "window_id": int(getattr(snapshot.target, "window_id", 0) or 0),
                    "owner_name": str(getattr(snapshot.target, "owner_name", "") or ""),
                    "title": str(getattr(snapshot.target, "title", "") or ""),
                    "bounds": {
                        "x": int(getattr(snapshot.target, "x", 0) or 0),
                        "y": int(getattr(snapshot.target, "y", 0) or 0),
                        "width": int(getattr(snapshot.target, "width", 0) or 0),
                        "height": int(getattr(snapshot.target, "height", 0) or 0),
                    },
                },
                "visual": dict(flow_payload["visual"]),
                "tracker": {
                    "self_pos": list(snapshot.tracker.self_pos) if snapshot.tracker is not None and getattr(snapshot.tracker, "self_pos", None) is not None else None,
                    "tracked_names_count": len(getattr(snapshot.tracker, "by_name", {})) if snapshot.tracker is not None else 0,
                    "attack_creature": attack_creature.summary() if attack_creature is not None else None,
                    "attack_creature_is_player": bool(attack_creature.is_player) if attack_creature is not None else None,
                },
                "settings": {
                    "mode": str(snapshot.settings.mode),
                    "enabled": bool(snapshot.settings.enabled),
                    "cooldown_ms": int(snapshot.settings.cooldown_ms),
                    "screen_target_area_enabled": bool(getattr(snapshot.settings, "screen_target_area_enabled", False)),
                    "screen_target_area_x": int(getattr(snapshot.settings, "screen_target_area_x", 0) or 0),
                    "screen_target_area_y": int(getattr(snapshot.settings, "screen_target_area_y", 0) or 0),
                    "screen_target_area_width": int(getattr(snapshot.settings, "screen_target_area_width", 0) or 0),
                    "screen_target_area_height": int(getattr(snapshot.settings, "screen_target_area_height", 0) or 0),
                    "rune_item_area_enabled": bool(getattr(snapshot.settings, "rune_item_area_enabled", False)),
                    "rune_item_area_x": int(getattr(snapshot.settings, "rune_item_area_x", 0) or 0),
                    "rune_item_area_y": int(getattr(snapshot.settings, "rune_item_area_y", 0) or 0),
                    "rune_item_area_width": int(getattr(snapshot.settings, "rune_item_area_width", 0) or 0),
                    "rune_item_area_height": int(getattr(snapshot.settings, "rune_item_area_height", 0) or 0),
                    "map_center_x": int(getattr(snapshot.settings, "map_center_x", 0) or 0),
                    "map_center_y": int(getattr(snapshot.settings, "map_center_y", 0) or 0),
                    "tile_px": int(getattr(snapshot.settings, "tile_px", 0) or 0),
                    "rune_key_code": int(getattr(snapshot.settings, "rune_key_code", 0) or 0),
                    "rune_activate_delay_ms": int(getattr(snapshot.settings, "rune_activate_delay_ms", 0) or 0),
                    "screen_target_hotkey_code": int(getattr(snapshot.settings, "screen_target_hotkey_code", 23) or 23),
                    "screen_target_apply_delay_ms": int(getattr(snapshot.settings, "screen_target_apply_delay_ms", 35) or 35),
                    "rune_return_mouse": bool(getattr(snapshot.settings, "rune_return_mouse", False)),
                    "rune_players_only": bool(getattr(snapshot.settings, "rune_players_only", False)),
                    "rune_require_battle_target": bool(getattr(snapshot.settings, "rune_require_battle_target", False)),
                },
                "map_click_label": str(snapshot.map_click_label),
                "accessibility_ok": bool(snapshot.accessibility_ok),
                "game_front": bool(snapshot.game_front),
                "hotkey_monitor": {
                    "mode": self.hotkey_monitor_mode,
                    "detail": self.hotkey_monitor_detail,
                },
                "step_statuses": {"screen_target_flow": bool(flow_payload["ready"])},
                "failed_checks": (
                    {"screen_target_flow": flow_payload["failed_checks"]}
                    if flow_payload["failed_checks"]
                    else {}
                ),
                "selected_step_failed_checks": flow_payload["failed_checks"],
                "screen_target_flow": flow_payload,
            }
            append_status_payload(payload, report_text=self.last_rendered_body)
            blocking_key = ""
            if flow_payload["blocking_label"] or flow_payload["blocking_detail"]:
                blocking_key = f"{flow_payload['blocking_label']}|{flow_payload['blocking_detail']}"
            if blocking_key and blocking_key != self.last_blocking_key:
                self._history_event(
                    "screen_target_blocking_change",
                    (
                        f"Bloqueo -> {flow_payload['blocking_label']}: {flow_payload['blocking_detail']}"
                        if flow_payload["blocking_label"] or flow_payload["blocking_detail"]
                        else "Bloqueo actualizado"
                    ),
                    current_step_id="screen_target_flow",
                    blocking_label=flow_payload["blocking_label"],
                    blocking_reason=flow_payload["blocking_detail"],
                    refresh_seq=self.refresh_seq,
                )
                self.last_blocking_key = blocking_key
            if screen_target_visual is not None:
                screen_target_key = (
                    f"{screen_target_visual.reason}|{screen_target_visual.target_visible}|"
                    f"{screen_target_visual.area_bounds}|{screen_target_visual.target_bounds}"
                )
                if screen_target_key != self.last_screen_target_key:
                    self._history_event(
                        "screen_target_visual_change",
                        screen_target_visual.reason,
                        target_visible=screen_target_visual.target_visible,
                        area_bounds=list(screen_target_visual.area_bounds)
                        if screen_target_visual.area_bounds is not None
                        else None,
                        target_bounds=list(screen_target_visual.target_bounds)
                        if screen_target_visual.target_bounds is not None
                        else None,
                        debug_capture_path=screen_target_visual.debug_capture_path,
                        refresh_seq=self.refresh_seq,
                    )
                    self.last_screen_target_key = screen_target_key
        except Exception as exc:
            _log(f"history_status_error: {exc.__class__.__name__}: {exc}")

    @objc.python_method
    def _request_refresh(self, reason: str) -> None:
        now = time.monotonic()
        if self.refresh_in_progress:
            age = now - self.refresh_started_at
            self._log(
                f"refresh skip reason={reason} inflight_seq={self.refresh_inflight_seq} age={age:.1f}s"
            )
            if age >= 8.0 and not self.refresh_stuck_logged:
                self.refresh_stuck_logged = True
                self._history_event(
                    "refresh_stuck",
                    f"Refresh {self.refresh_inflight_reason or 'desconocido'} sigue en vuelo",
                    inflight_seq=self.refresh_inflight_seq,
                    inflight_reason=self.refresh_inflight_reason,
                    age_s=round(age, 2),
                )
            return
        self.refresh_seq += 1
        self.last_refresh_reason = reason
        seq = self.refresh_seq
        self.refresh_in_progress = True
        self.refresh_started_at = now
        self.refresh_inflight_seq = seq
        self.refresh_inflight_reason = reason
        self.refresh_stuck_logged = False
        self._log(f"refresh request reason={reason} seq={seq}")
        self._history_event(
            "refresh_started",
            f"Refresh {reason}",
            refresh_reason=reason,
            refresh_seq=seq,
        )
        def _work() -> None:
            payload: dict[str, Any]
            started_at = time.monotonic()
            try:
                snapshot = evaluate_screen_target_status()
                try:
                    screen_target_visual = inspect_screen_target_visual(snapshot.target, snapshot.settings)
                except Exception as exc:
                    _log(f"screen_target_visual_error {exc.__class__.__name__}: {exc}")
                    screen_target_visual = None
                payload = {
                    "snapshot": snapshot,
                    "screen_target_visual": screen_target_visual,
                    "error": None,
                    "refresh_reason": reason,
                    "refresh_seq": seq,
                    "refresh_elapsed_ms": int((time.monotonic() - started_at) * 1000.0),
                }
            except Exception as exc:
                payload = {
                    "snapshot": None,
                    "screen_target_visual": None,
                    "error": f"{exc.__class__.__name__}: {exc}",
                    "refresh_reason": reason,
                    "refresh_seq": seq,
                    "refresh_elapsed_ms": int((time.monotonic() - started_at) * 1000.0),
                }
            self.performSelectorOnMainThread_withObject_waitUntilDone_(
                "applyRefreshPayload:",
                payload,
                False,
            )

        threading.Thread(target=_work, daemon=True).start()

    @objc.python_method
    def _log(self, message: str) -> None:
        _log(message)

    @objc.python_method
    def _copy_text_to_pasteboard(self, text: str) -> bool:
        if not text:
            return False
        try:
            pasteboard = AppKit.NSPasteboard.generalPasteboard()
            pasteboard.clearContents()
            return bool(pasteboard.setString_forType_(text, AppKit.NSPasteboardTypeString))
        except Exception as exc:
            _log(f"copy_to_pasteboard_error {exc.__class__.__name__}: {exc}")
            return False

    @objc.python_method
    def _latest_status_text(self) -> str:
        path = history_dir() / LATEST_STATUS_PATH.name
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    @objc.python_method
    def _latest_debug_summary_text(self) -> str:
        path = history_dir() / LATEST_DEBUG_SUMMARY_PATH.name
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    @objc.python_method
    def _recent_log_text(self, *, max_lines: int = 80) -> str:
        try:
            lines = LOG_PATH.read_text(encoding="utf-8").splitlines()
        except OSError:
            return ""
        if max_lines > 0:
            lines = lines[-max_lines:]
        return "\n".join(lines)

    @objc.python_method
    def _debug_bundle_text(self) -> str:
        screen_target_visual = self.last_screen_target_visual
        parts = [
            "=== Screen target debug bundle ===",
            "Flujo: target en pantalla + item/runa",
            f"Refresh: {self.last_refresh_reason} #{self.refresh_seq}",
            f"Error: {self.last_error or '—'}",
            "",
            "=== Reporte visible ===",
            self.last_rendered_body or (str(self.text_view.string()) if self.text_view is not None else ""),
        ]
        latest_status = self._latest_status_text()
        latest_summary = self._latest_debug_summary_text()
        if latest_summary:
            parts.extend(
                [
                    "",
                    "=== latest-debug-summary.md ===",
                    latest_summary,
                ]
            )
        if latest_status:
            parts.extend(
                [
                    "",
                    "=== latest-status.json ===",
                    latest_status,
                ]
            )
        recent_log = self._recent_log_text()
        if recent_log:
            parts.extend(
                [
                    "",
                    "=== aim_standalone.log (ultimas lineas) ===",
                    recent_log,
                ]
            )
        parts.extend(
            [
                "",
                "=== Rutas ===",
                f"Historial: {history_dir()}",
                f"Resumen debug: {history_dir() / LATEST_DEBUG_SUMMARY_PATH.name}",
                f"Log: {LOG_PATH}",
                f"Foto target: {self.last_capture_paths.get(ZONE_SCREEN_TARGET) or '—'}",
                f"Foto item: {self.last_capture_paths.get(ZONE_RUNE_ITEM) or '—'}",
                f"Captura analisis target: {screen_target_visual.debug_capture_path if screen_target_visual is not None else '—'}",
            ]
        )
        return "\n".join(parts)

    @objc.python_method
    def _remove_hotkeys(self) -> None:
        if self.hotkey_capture_tap is not None:
            try:
                self.hotkey_capture_tap.stop()
            except Exception as exc:
                _log(f"hotkey_tap_stop_error {exc.__class__.__name__}: {exc}")
            self.hotkey_capture_tap = None
        if self.global_key_monitor is not None:
            AppKit.NSEvent.removeMonitor_(self.global_key_monitor)
            self.global_key_monitor = None
        if self.local_key_monitor is not None:
            AppKit.NSEvent.removeMonitor_(self.local_key_monitor)
            self.local_key_monitor = None
        self.hotkey_monitor_mode = "off"
        self.hotkey_monitor_detail = "Monitores detenidos"

    @objc.python_method
    def _dispatch_hotkey_trigger(self, key_code: int, *, source: str) -> bool:
        now = time.monotonic()
        if (now - self.last_hotkey_dispatch_at) < 0.25:
            return False
        self.last_hotkey_dispatch_at = now
        self._history_event(
            "screen_target_hotkey_seen",
            "Tecla 5 capturada",
            hotkey_code=int(key_code),
            monitor_source=source,
        )
        self.performSelectorOnMainThread_withObject_waitUntilDone_(
            "triggerScreenTargetHotkey:",
            {"source": source, "hotkey_code": int(key_code)},
            False,
        )
        return True

    @objc.python_method
    def _handle_capture_tap_event(self, payload: dict[str, object]) -> None:
        if not isinstance(payload, dict):
            return
        if str(payload.get("type", "") or "") != "key":
            return
        if str(payload.get("kind", "") or "") != "key_down":
            return
        try:
            key_code = int(payload.get("key_code", 0) or 0)
        except Exception:
            return
        settings = self._current_settings()
        hotkey_code = int(getattr(settings, "screen_target_hotkey_code", 23) or 23)
        if key_code != hotkey_code:
            return
        self._dispatch_hotkey_trigger(key_code, source="event_tap")

    @objc.python_method
    def _handle_key_event(self, event, *, source: str) -> bool:
        try:
            if bool(event.isARepeat()):
                return False
            key_code = int(event.keyCode())
        except Exception:
            return False
        settings = self._current_settings()
        hotkey_code = int(getattr(settings, "screen_target_hotkey_code", 23) or 23)
        if key_code != hotkey_code:
            return False
        self._dispatch_hotkey_trigger(key_code, source=source)
        return True

    @objc.python_method
    def _install_hotkeys(self) -> None:
        self._remove_hotkeys()
        access_ok = _screen_target_accessibility_ok()
        if not access_ok and not self.hotkey_accessibility_prompted:
            try:
                request_accessibility()
                self.hotkey_accessibility_prompted = True
                self._history_event(
                    "accessibility_prompt_requested",
                    "Prompt de Accesibilidad solicitado",
                    trigger="aim_hotkey_install",
                )
            except Exception as exc:
                _log(f"request_accessibility_error {exc.__class__.__name__}: {exc}")
        tap_started = False
        if access_ok:
            tap = MouseCaptureTap()
            tap_started = bool(tap.start(self._handle_capture_tap_event))
            if tap_started:
                self.hotkey_capture_tap = tap
            else:
                self._history_event(
                    "hotkey_monitor_warning",
                    "CGEventTap no se pudo iniciar; usando fallback NSEvent",
                    requested_mode="event_tap",
                )
        if not tap_started and access_ok:
            self.global_key_monitor = AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
                AppKit.NSEventMaskKeyDown,
                lambda event: self._handle_key_event(event, source="global_monitor"),
            )
        self.local_key_monitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            AppKit.NSEventMaskKeyDown,
            lambda event: None if self._handle_key_event(event, source="local_monitor") else event,
        )
        if tap_started:
            self.hotkey_monitor_mode = "event_tap + local"
            self.hotkey_monitor_detail = "Captura global activa: tecla 5 funciona con el juego o AIM al frente."
        elif access_ok:
            self.hotkey_monitor_mode = "global_monitor + local"
            self.hotkey_monitor_detail = "Fallback NSEvent global activo; tecla 5 deberia entrar aun con el juego al frente."
        else:
            self.hotkey_monitor_mode = "local_only"
            self.hotkey_monitor_detail = "Sin Accesibilidad: tecla 5 solo funciona con la ventana AIM al frente."
        self._history_event(
            "hotkey_monitor_install",
            "Monitor hotkey instalado",
            mode=self.hotkey_monitor_mode,
            detail=self.hotkey_monitor_detail,
        )

    @objc.python_method
    def _stop_timer(self) -> None:
        if self.timer is not None:
            self.timer.invalidate()
            self.timer = None

    @objc.python_method
    def _start_timer(self) -> None:
        self._stop_timer()
        self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            2.0,
            self,
            "timerTick:",
            None,
            True,
        )

    def timerTick_(self, _sender) -> None:
        if self._auto_refresh_enabled():
            self._request_refresh("timer")

    def toggleAutoRefresh_(self, _sender) -> None:
        self._history_event("toggle_auto_refresh", "Auto refresh actualizado", enabled=self._auto_refresh_enabled())
        if self._auto_refresh_enabled():
            self._request_refresh("auto_refresh_toggle")

    def refresh_(self, _sender) -> None:
        self._request_refresh("manual")

    def delayTargetMinus10_(self, _sender) -> None:
        self._adjust_screen_target_apply_delay_ms(-10, source="button_minus_10")

    def delayTargetMinus1_(self, _sender) -> None:
        self._adjust_screen_target_apply_delay_ms(-1, source="button_minus_1")

    def delayTargetPlus1_(self, _sender) -> None:
        self._adjust_screen_target_apply_delay_ms(1, source="button_plus_1")

    def delayTargetPlus10_(self, _sender) -> None:
        self._adjust_screen_target_apply_delay_ms(10, source="button_plus_10")

    def copyState_(self, _sender) -> None:
        text = self.last_rendered_body or (str(self.text_view.string()) if self.text_view is not None else "")
        ok = self._copy_text_to_pasteboard(text)
        self._history_event(
            "copy_state",
            "Estado AIM copiado" if ok else "No se pudo copiar estado AIM",
            ok=bool(ok),
        )
        self._set_feedback("Estado AIM copiado al portapapeles." if ok else "No se pudo copiar el estado.", ok=ok)

    def copyDebug_(self, _sender) -> None:
        text = self._debug_bundle_text()
        ok = self._copy_text_to_pasteboard(text)
        self._history_event(
            "copy_debug",
            "Bundle de debug copiado" if ok else "No se pudo copiar bundle de debug",
            ok=bool(ok),
        )
        self._set_feedback(
            "Debug AIM copiado al portapapeles." if ok else "No se pudo copiar el debug.",
            ok=ok,
        )

    def battleHintLeft_(self, _sender) -> None:
        settings = self._current_settings()
        self._persist_battle_hint(settings.battle_offset_x - 8, settings.battle_offset_y, source="left")

    def battleHintRight_(self, _sender) -> None:
        settings = self._current_settings()
        self._persist_battle_hint(settings.battle_offset_x + 8, settings.battle_offset_y, source="right")

    def battleHintUp_(self, _sender) -> None:
        settings = self._current_settings()
        self._persist_battle_hint(settings.battle_offset_x, settings.battle_offset_y - 8, source="up")

    def battleHintDown_(self, _sender) -> None:
        settings = self._current_settings()
        self._persist_battle_hint(settings.battle_offset_x, settings.battle_offset_y + 8, source="down")

    def battleHintFromMouse_(self, _sender) -> None:
        target = self._current_target()
        if not target.is_valid():
            self._history_event("battle_hint_capture_failed", "Sin ventana objetivo valida")
            self._set_feedback("Primero fijá una ventana del juego valida.", ok=False)
            return
        offset = calibrate_battle_offset_from_mouse(target)
        if offset is None:
            self._history_event(
                "battle_hint_capture_failed",
                "Mouse fuera de la ventana del juego",
                target_window_id=int(getattr(target, "window_id", 0) or 0),
            )
            self._set_feedback("Poné el mouse arriba del Battle dentro del juego y reintentá.", ok=False)
            return
        self._persist_battle_hint(offset[0], offset[1], source="mouse")

    def toggleOverlay_(self, _sender) -> None:
        self._toggle_overlay_for(ZONE_BATTLE, interactive=False)

    def setBattleAreaTopLeft_(self, _sender) -> None:
        target, local_bounds, _screen_bounds = self._current_area_bounds()
        if not target.is_valid() or local_bounds is None:
            self._set_feedback("No hay una zona Battle base para ajustar.", ok=False)
            return
        point = calibrate_battle_offset_from_mouse(target)
        if point is None:
            self._set_feedback("Poné el mouse en el extremo superior izquierdo dentro del juego.", ok=False)
            return
        left = int(point[0])
        top = int(point[1])
        right = local_bounds[0] + local_bounds[2]
        bottom = local_bounds[1] + local_bounds[3]
        area = self._normalize_local_area(target, left=left, top=top, right=right, bottom=bottom)
        if area is None:
            self._set_feedback("No se pudo ajustar el extremo superior izquierdo.", ok=False)
            return
        self._persist_battle_area(area, source="top_left")

    def setBattleAreaBottomRight_(self, _sender) -> None:
        target, local_bounds, _screen_bounds = self._current_area_bounds()
        if not target.is_valid() or local_bounds is None:
            self._set_feedback("No hay una zona Battle base para ajustar.", ok=False)
            return
        point = calibrate_battle_offset_from_mouse(target)
        if point is None:
            self._set_feedback("Poné el mouse en el extremo inferior derecho dentro del juego.", ok=False)
            return
        right = int(point[0])
        bottom = int(point[1])
        left = local_bounds[0]
        top = local_bounds[1]
        area = self._normalize_local_area(target, left=left, top=top, right=right, bottom=bottom)
        if area is None:
            self._set_feedback("No se pudo ajustar el extremo inferior derecho.", ok=False)
            return
        self._persist_battle_area(area, source="bottom_right")

    def resetBattleArea_(self, _sender) -> None:
        self._persist_battle_area(None, source="reset")

    def captureBattleArea_(self, _sender) -> None:
        saved = self._capture_selected_battle_area()
        if saved is None:
            self._history_event("battle_area_capture_failed", "No se pudo capturar el área Battle seleccionada")
            self._set_feedback("No se pudo capturar la zona Battle actual.", ok=False)
            return
        self._history_event("battle_area_capture", "Foto de zona Battle guardada", path=saved)
        self._render_current_state()
        self._set_feedback(f"Foto de zona Battle guardada en {saved}.", ok=True)

    @objc.python_method
    def _toggle_overlay_for(self, kind: str, *, interactive: bool) -> None:
        same_zone = self.overlay_visible and self.overlay_kind == kind
        if same_zone and (not interactive or self.overlay_interactive):
            self.overlay_visible = False
            if kind == ZONE_RUNE_ITEM:
                self.overlay_preview_screen_bounds = None
            self._set_overlay_interactive(False)
            self._hide_overlay_window()
            self._set_feedback(f"Overlay {ZONE_LABELS.get(kind, 'zona')} oculto.", ok=True)
        else:
            self.overlay_kind = kind
            self.overlay_visible = True
            if kind == ZONE_RUNE_ITEM and interactive:
                target, local, screen_bounds = self._current_area_bounds_for(kind)
                if target.is_valid() and local is not None:
                    center_local = _bounds_center(local)
                    if center_local is not None:
                        fixed_local = self._fixed_rune_item_area_from_center(
                            target,
                            int(round(center_local[0])),
                            int(round(center_local[1])),
                        )
                        if fixed_local is not None:
                            self.overlay_preview_screen_bounds = self._local_to_screen_bounds(target, fixed_local)
            self._set_overlay_interactive(interactive)
            self._update_overlay_window()
            if self.overlay_window is None:
                self.overlay_visible = False
                self._set_feedback(f"No hay una zona {ZONE_LABELS.get(kind, 'zona')} visible para superponer.", ok=False)
            else:
                if interactive:
                    if kind == ZONE_RUNE_ITEM:
                        self._set_feedback(
                            "Arrastrá el cuadrado item/runa y después presioná Set item para guardarlo.",
                            ok=True,
                        )
                    else:
                        self._set_feedback(
                            f"Overlay {ZONE_LABELS.get(kind, 'zona')} en edición. Al soltar vuelve a modo pasivo.",
                            ok=True,
                        )
                else:
                    self._set_feedback(
                        f"Overlay {ZONE_LABELS.get(kind, 'zona')} visible sobre la pantalla (click-through).",
                        ok=True,
                    )
        self._history_event(
            "toggle_overlay",
            f"Overlay {ZONE_LABELS.get(kind, 'zona')} {'visible' if self.overlay_visible and self.overlay_kind == kind else 'oculto'}",
            visible=bool(self.overlay_visible and self.overlay_kind == kind),
            overlay_kind=kind,
            overlay_interactive=bool(self.overlay_interactive and self.overlay_kind == kind),
        )
        self._update_battle_hint_buttons()
        self._render_current_state()

    @objc.python_method
    def _mouse_seed_area(self, kind: str) -> tuple[int, int, int, int] | None:
        target = self._current_target()
        if not target.is_valid():
            return None
        offset = calibrate_offset_from_mouse(target)
        if offset is None:
            return None
        local_x, local_y = int(offset[0]), int(offset[1])
        if kind == ZONE_SCREEN_TARGET:
            width = DEFAULT_SCREEN_TARGET_W
            height = DEFAULT_SCREEN_TARGET_H
            min_width = MIN_SCREEN_TARGET_AREA_WIDTH
            min_height = MIN_SCREEN_TARGET_AREA_HEIGHT
        else:
            return self._fixed_rune_item_area_from_center(target, local_x, local_y)
        left, top, right, bottom = _bounds_from_center(local_x, local_y, width=width, height=height)
        return self._normalize_local_area(
            target,
            left=left,
            top=top,
            right=right,
            bottom=bottom,
            min_width=min_width,
            min_height=min_height,
        )

    @objc.python_method
    def _infer_screen_target_viewport_area(self) -> tuple[int, int, int, int] | None:
        target = self._current_target()
        if not target.is_valid():
            return None
        region = infer_screen_target_viewport_region(target)
        if region is None:
            return None
        return (
            int(region.x - target.x),
            int(region.y - target.y),
            int(region.width),
            int(region.height),
        )

    def toggleScreenTargetOverlay_(self, _sender) -> None:
        self._toggle_overlay_for(ZONE_SCREEN_TARGET, interactive=True)

    def toggleRuneItemOverlay_(self, _sender) -> None:
        self._toggle_overlay_for(ZONE_RUNE_ITEM, interactive=True)

    def screenTargetAreaFromMouse_(self, _sender) -> None:
        viewport_area = self._infer_screen_target_viewport_area()
        if viewport_area is not None:
            self._persist_screen_target_area(viewport_area, source="viewport_seed")
            return
        area = self._mouse_seed_area(ZONE_SCREEN_TARGET)
        if area is None:
            self._set_feedback("Poné el mouse dentro del juego, arriba de la zona target.", ok=False)
            return
        self._persist_screen_target_area(area, source="mouse_seed")

    def runeItemAreaFromMouse_(self, _sender) -> None:
        area = self._mouse_seed_area(ZONE_RUNE_ITEM)
        if area is None:
            self._set_feedback("Poné el mouse dentro del juego, arriba del item/runa.", ok=False)
            return
        self._seed_rune_item_preview(area, source="mouse_slot")

    def setRuneItemArea_(self, _sender) -> None:
        target = self._current_target()
        if not target.is_valid():
            self._set_feedback("Primero fijá una ventana del juego valida.", ok=False)
            return
        local = self._screen_to_local_bounds(target, self.overlay_preview_screen_bounds)
        if local is None:
            self._set_feedback("Primero posicioná el cuadrado item/runa y después presioná Set item.", ok=False)
            return
        normalized = self._fixed_rune_item_area_from_center(
            target,
            int(round(local[0] + (local[2] / 2.0))),
            int(round(local[1] + (local[3] / 2.0))),
        )
        if normalized is None:
            self._set_feedback("No se pudo fijar el cuadrado item/runa 36x36.", ok=False)
            return
        self._persist_rune_item_area(normalized, source="set_button")

    def resetScreenTargetArea_(self, _sender) -> None:
        self._persist_screen_target_area(None, source="reset")

    def resetRuneItemArea_(self, _sender) -> None:
        target = self._current_target()
        settings = self._current_settings()
        default_area = self._default_rune_item_area(target, settings)
        if default_area is None:
            self._persist_rune_item_area(None, source="reset")
            return
        self._persist_rune_item_area(default_area, source="reset_default")

    def captureScreenTargetArea_(self, _sender) -> None:
        saved = self._capture_selected_area_for_kind(ZONE_SCREEN_TARGET)
        if saved is None:
            self._history_event("screen_target_area_capture_failed", "No se pudo capturar la zona target")
            self._set_feedback("No se pudo capturar la zona target actual.", ok=False)
            return
        self._history_event("screen_target_area_capture", "Foto de zona target guardada", path=saved)
        self._render_current_state()
        self._set_feedback(f"Foto de zona target guardada en {saved}.", ok=True)

    def captureRuneItemArea_(self, _sender) -> None:
        saved = self._capture_selected_area_for_kind(ZONE_RUNE_ITEM)
        if saved is None:
            self._history_event("rune_item_area_capture_failed", "No se pudo capturar la zona item/runa")
            self._set_feedback("No se pudo capturar la zona item/runa actual.", ok=False)
            return
        self._history_event("rune_item_area_capture", "Foto de zona item/runa guardada", path=saved)
        self._render_current_state()
        self._set_feedback(f"Foto de zona item/runa guardada en {saved}.", ok=True)

    def applyRefreshPayload_(self, payload) -> None:
        refresh_reason = payload.get("refresh_reason") or self.last_refresh_reason
        refresh_seq = int(payload.get("refresh_seq") or self.refresh_seq)
        refresh_elapsed_ms = int(payload.get("refresh_elapsed_ms") or 0)
        self.last_refresh_reason = str(refresh_reason)
        self.refresh_seq = refresh_seq
        self.refresh_in_progress = False
        self.refresh_started_at = 0.0
        self.refresh_inflight_seq = 0
        self.refresh_inflight_reason = ""
        self.refresh_stuck_logged = False
        _log(
            f"applyRefreshPayload seq={refresh_seq} reason={refresh_reason} "
            f"elapsed_ms={refresh_elapsed_ms} error={payload.get('error')!r}"
        )
        self.last_snapshot = payload.get("snapshot")
        self.last_screen_target_visual = payload.get("screen_target_visual")
        self.last_screen_target_flow = None
        self.last_error = payload.get("error")
        self._update_probe_button()
        self._render_current_state()
        self._update_zone_action_buttons()
        self._update_overlay_window()
        if self.last_snapshot is not None:
            self._log_status_snapshot(error=self.last_error, refresh_elapsed_ms=refresh_elapsed_ms)
            if refresh_elapsed_ms >= 3000:
                self._history_event(
                    "refresh_slow",
                    f"Refresh lento: {refresh_elapsed_ms}ms",
                    refresh_reason=self.last_refresh_reason,
                    refresh_seq=self.refresh_seq,
                    elapsed_ms=refresh_elapsed_ms,
                )
        elif self.last_error:
            self._history_event(
                "refresh_error",
                self.last_error,
                refresh_reason=self.last_refresh_reason,
                refresh_seq=self.refresh_seq,
                elapsed_ms=refresh_elapsed_ms,
            )

    def probeRune_(self, _sender) -> None:
        self.probeCurrentFlow_(_sender)

    def probeCurrentFlow_(self, _sender) -> None:
        settings = self._current_settings()
        hotkey_code = int(getattr(settings, "screen_target_hotkey_code", 23) or 23)
        self._history_event(
            "screen_target_probe_request",
            "Prueba manual solicitada",
            hotkey_code=hotkey_code,
        )
        self.triggerScreenTargetHotkey_({"source": "manual_probe", "hotkey_code": hotkey_code})

    def triggerScreenTargetHotkey_(self, _sender) -> None:
        if self.screen_target_action_busy:
            self._set_feedback("Tecla 5 ignorada: ya hay una acción en curso.", ok=None)
            return
        self.screen_target_action_busy = True
        settings = self._current_settings()
        hotkey_code = int(getattr(settings, "screen_target_hotkey_code", 23) or 23)
        trigger_source = "manual"
        if isinstance(_sender, dict):
            trigger_source = str(_sender.get("source", "") or trigger_source)
            try:
                hotkey_code = int(_sender.get("hotkey_code", hotkey_code) or hotkey_code)
            except Exception:
                hotkey_code = int(getattr(settings, "screen_target_hotkey_code", 23) or 23)
        self._history_event(
            "screen_target_hotkey",
            "Tecla 5 disparada",
            hotkey_code=hotkey_code,
            monitor_source=trigger_source,
        )

        def _work() -> None:
            try:
                result = perform_screen_target_item_use_live()
                payload = {
                    "ok": bool(result.ok),
                    "message": result.reason,
                    "source": result.source,
                    "target_point": list(result.target_point) if result.target_point is not None else None,
                    "item_point": list(result.item_point) if result.item_point is not None else None,
                    "visual_reason": result.visual.reason if result.visual is not None else "",
                }
            except Exception as exc:
                payload = {
                    "ok": False,
                    "message": f"{exc.__class__.__name__}: {exc}",
                    "source": "error",
                    "target_point": None,
                    "item_point": None,
                    "visual_reason": "",
                }
            self.performSelectorOnMainThread_withObject_waitUntilDone_(
                "applyScreenTargetHotkeyPayload:",
                payload,
                False,
            )

        threading.Thread(target=_work, daemon=True).start()

    def applyScreenTargetHotkeyPayload_(self, payload) -> None:
        self.screen_target_action_busy = False
        ok = bool(payload.get("ok"))
        message = str(payload.get("message", "") or "")
        source = str(payload.get("source", "") or "")
        visual_reason = str(payload.get("visual_reason", "") or "")
        item_point = payload.get("item_point")
        target_point = payload.get("target_point")
        extra = []
        if source:
            extra.append(f"fuente={source}")
        if item_point:
            extra.append(f"item=({int(item_point[0])},{int(item_point[1])})")
        if target_point:
            extra.append(f"target=({int(target_point[0])},{int(target_point[1])})")
        suffix = f" [{' · '.join(extra)}]" if extra else ""
        self.last_screen_target_action = message + suffix
        self._history_event(
            "screen_target_hotkey_result",
            message,
            ok=ok,
            action_source=source,
            visual_reason=visual_reason,
            item_point=item_point,
            target_point=target_point,
        )
        self._render_current_state()
        self._set_feedback(self.last_screen_target_action, ok=ok)
        self._request_refresh("screen_target_action")

    @objc.python_method
    def _render_current_state(self) -> None:
        if self.text_view is None or self.status_label is None:
            return
        self._update_delay_controls()
        if self.last_snapshot is None:
            self.last_screen_target_flow = None
            self.status_label.setStringValue_("Screen target no disponible.")
            body = [
                "No se pudo evaluar el flujo de screen target.",
                "",
                self.last_error or "Revisá ventana del juego, permisos y configuración.",
                "",
                "Pulsá Actualizar para reintentar.",
            ]
            self.last_rendered_body = "\n".join(body)
            self.text_view.setString_("\n".join(body))
            return

        snapshot = self.last_snapshot
        screen_target_visual = self.last_screen_target_visual
        flow_state = self._screen_target_flow_state(snapshot, screen_target_visual)
        self.last_screen_target_flow = flow_state
        target_label = str(flow_state["target_label"])
        checks = flow_state["checks"]
        blocker = flow_state["blocker"]
        passed_required = int(flow_state["passed_required"])
        total_required = int(flow_state["total_required"])
        flow_ready = bool(flow_state["ready"])
        screen_target_bounds_local = flow_state["screen_target_bounds_local"]
        screen_target_bounds_screen = flow_state["screen_target_bounds_screen"]
        rune_item_bounds_local = flow_state["rune_item_bounds_local"]
        rune_item_bounds_screen = flow_state["rune_item_bounds_screen"]
        rune_item_click_local = _bounds_center(rune_item_bounds_local)
        rune_item_click_screen = _bounds_center(rune_item_bounds_screen)
        visual_area_bounds_local = flow_state["visual_area_bounds_local"]
        visual_area_bounds_screen = flow_state["visual_area_bounds_screen"]
        visual_target_bounds_local = flow_state["visual_target_bounds_local"]
        visual_target_bounds_screen = flow_state["visual_target_bounds_screen"]

        if flow_ready:
            self.status_label.setStringValue_("Listo para probar target + runa.")
        elif blocker is not None:
            self.status_label.setStringValue_(
                f"Setup pendiente ({passed_required}/{total_required}): {blocker.label}."
            )
        else:
            self.status_label.setStringValue_("Setup pendiente.")

        lines = [
            "=== Flujo actual ===",
            f"Estado: {'LISTO' if flow_ready else 'PENDIENTE'} · requeridos {passed_required}/{total_required}",
            (
                f"Siguiente acción: {blocker.detail}"
                if blocker is not None
                else "Usá Probar ahora o la tecla 5 para validar el flujo real."
            ),
            f"Última acción: {self.last_screen_target_action}",
            f"Ventana: {target_label}",
            f"Juego al frente: {'sí' if snapshot.game_front else 'no'} · Accesibilidad: {'OK' if snapshot.accessibility_ok else 'pendiente'}",
            (
                f"Hotkey: tecla 5 · keycode {int(getattr(snapshot.settings, 'screen_target_hotkey_code', 23) or 23)}"
                f" · delay {int(getattr(snapshot.settings, 'screen_target_apply_delay_ms', 35) or 35)}ms"
                f" · monitor {self.hotkey_monitor_mode}"
            ),
            f"Monitor hotkey: {self.hotkey_monitor_detail}",
            "",
            "=== Pasos mínimos ===",
            "1. Fijá la ventana del juego desde el macro.",
            "2. Habilitá Screen Capture y Accesibilidad en macOS.",
            "3. Marcá la zona donde aparece el target en pantalla.",
            "4. Marcá la zona del item/runa en la action bar o inventario.",
            "5. Traé el juego al frente.",
            "6. Probá con el botón o con la tecla 5.",
            "",
            "=== Checklist en vivo ===",
        ]
        for check in checks:
            mark = "✓" if check.passed else "✗"
            suffix = "" if check.required else " (opcional)"
            lines.append(f"[{mark}] {check.label}{suffix}")
            lines.append(f"    {check.detail}")

        lines.extend(
            [
                "",
                "=== Uso en pantalla (tecla 5) ===",
                (
                    f"Target pantalla: local ({screen_target_bounds_local[0]}, {screen_target_bounds_local[1]}, {screen_target_bounds_local[2]}x{screen_target_bounds_local[3]})"
                    f" · pantalla {self._format_bounds_screen(screen_target_bounds_screen)}"
                )
                if screen_target_bounds_local is not None
                else "Target pantalla: OFF",
                f"Selector target mínimo: {MIN_SCREEN_TARGET_AREA_WIDTH}x{MIN_SCREEN_TARGET_AREA_HEIGHT}",
                "Mouse->Target intenta sembrar el viewport grande del juego; si falla, cae a una caja centrada.",
                f"Foto target manual: {self.last_capture_paths.get(ZONE_SCREEN_TARGET) or '—'}",
                (
                    f"Item/runa: local ({rune_item_bounds_local[0]}, {rune_item_bounds_local[1]}, {rune_item_bounds_local[2]}x{rune_item_bounds_local[3]})"
                    f" · pantalla {self._format_bounds_screen(rune_item_bounds_screen)}"
                )
                if rune_item_bounds_local is not None
                else "Item/runa: OFF",
                f"Selector item mínimo: {MIN_RUNE_ITEM_AREA_WIDTH}x{MIN_RUNE_ITEM_AREA_HEIGHT}",
                f"Mouse->Item siembra slot fijo {DEFAULT_RUNE_ITEM_SLOT_W}x{DEFAULT_RUNE_ITEM_SLOT_H} alrededor del cursor; arrastralo y confirmá con Set item.",
                f"Foto item/runa manual: {self.last_capture_paths.get(ZONE_RUNE_ITEM) or '—'}",
                (
                    f"Punto click item/runa: local ({int(rune_item_click_local[0])}, {int(rune_item_click_local[1])})"
                    f" · pantalla ({int(rune_item_click_screen[0])}, {int(rune_item_click_screen[1])})"
                )
                if rune_item_click_local is not None and rune_item_click_screen is not None
                else "Punto click item/runa: —",
                (
                    "Item/runa fija: cuadro visible solo mientras la editás."
                    if self.overlay_kind == ZONE_RUNE_ITEM and self.overlay_visible
                    else "Item/runa fija: usando slot guardado; cuadro oculto."
                ),
                "Controles: Editar target, Mouse->Target, Reset target, Foto target, Editar item, Set item, Mouse->Item, Reset item y Foto item.",
                "",
                "=== Detección del target ===",
                f"Resultado visual: {screen_target_visual.reason if screen_target_visual is not None else 'Sin evaluación visual'}",
                f"Target rojo visible: {'sí' if screen_target_visual is not None and screen_target_visual.target_visible else 'no'}",
                (
                    f"Área analizada: local ({visual_area_bounds_local[0]}, {visual_area_bounds_local[1]}, {visual_area_bounds_local[2]}x{visual_area_bounds_local[3]})"
                    f" · pantalla {self._format_bounds_screen(visual_area_bounds_screen)}"
                )
                if visual_area_bounds_local is not None
                else "Área analizada: —",
                (
                    f"Marco detectado: local ({visual_target_bounds_local[0]}, {visual_target_bounds_local[1]}, {visual_target_bounds_local[2]}x{visual_target_bounds_local[3]})"
                    f" · pantalla {self._format_bounds_screen(visual_target_bounds_screen)}"
                )
                if visual_target_bounds_local is not None
                else "Marco detectado: —",
                (
                    f"Punto target: ({int(screen_target_visual.target_point[0])}, {int(screen_target_visual.target_point[1])})"
                    if screen_target_visual is not None and screen_target_visual.target_point is not None
                    else "Punto target: —"
                ),
                f"Captura análisis target: {screen_target_visual.debug_capture_path if screen_target_visual is not None else '—'}",
                "",
                "=== Fallback .cam ===",
                f"CAM: {'vivo' if snapshot.cam_live else 'sin actividad'} · {snapshot.cam_path or 'sin .cam'}",
                f"Tracker: {'OK' if snapshot.tracker is not None else 'sin tracker'}",
                f"Clic fallback: {snapshot.map_click_label}",
                "El flujo intenta rojo en pantalla primero; si no encuentra rojo, cae al target resuelto por .cam.",
                "",
                "=== Registros ===",
                f"Historial: {history_dir()}",
                f"Resumen debug: {history_dir() / LATEST_DEBUG_SUMMARY_PATH.name}",
                f"Estado último: {history_dir() / LATEST_STATUS_PATH.name}",
                f"Reporte último: {history_dir() / 'latest-report.txt'}",
                f"Log app: {LOG_PATH}",
                f"Captura análisis target: {screen_target_visual.debug_capture_path if screen_target_visual is not None else '—'}",
                f"Foto target manual: {self.last_capture_paths.get(ZONE_SCREEN_TARGET) or '—'}",
                f"Foto item manual: {self.last_capture_paths.get(ZONE_RUNE_ITEM) or '—'}",
            ]
        )

        self.last_rendered_body = "\n".join(lines)
        self.text_view.setString_(self.last_rendered_body)


def main() -> None:
    _log("main start")
    AppKit.NSApplication.sharedApplication()
    AppKit.NSApp.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    AppKit.NSApp.setDelegate_(AimStandaloneApp.alloc().init())
    _log("NSApp configured")
    AppKit.NSApp.run()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        _log(f"fatal {exc.__class__.__name__}: {exc}")
        raise
