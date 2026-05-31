from __future__ import annotations

import os
import threading
import time
from typing import Callable

import CoreFoundation as CF
import Quartz
from ApplicationServices import (
    AXIsProcessTrusted,
    AXIsProcessTrustedWithOptions,
    kAXTrustedCheckOptionPrompt,
)

KEY_OPTIONS: list[tuple[str, int]] = [
    ("1", 18),
    ("2", 19),
    ("3", 20),
    ("4", 21),
    ("5", 23),
    ("6", 22),
    ("7", 26),
    ("8", 28),
    ("9", 25),
    ("Space", 49),
    ("Tab", 48),
    ("Enter", 36),
]

FUNCTION_KEY_OPTIONS: list[tuple[str, int]] = [
    ("F1", 122),
    ("F2", 120),
    ("F3", 99),
    ("F4", 118),
    ("F5", 96),
    ("F6", 97),
    ("F7", 98),
    ("F8", 100),
    ("F9", 101),
    ("F10", 109),
    ("F11", 103),
    ("F12", 111),
]

ASCII_KEY_CODES: dict[str, int] = {
    "a": 0,
    "b": 11,
    "c": 8,
    "d": 2,
    "e": 14,
    "f": 3,
    "g": 5,
    "h": 4,
    "i": 34,
    "j": 38,
    "k": 40,
    "l": 37,
    "m": 46,
    "n": 45,
    "o": 31,
    "p": 35,
    "q": 12,
    "r": 15,
    "s": 1,
    "t": 17,
    "u": 32,
    "v": 9,
    "w": 13,
    "x": 7,
    "y": 16,
    "z": 6,
    " ": 49,
}


def _event_source():
    return Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStateCombinedSessionState)


def _post_event(event, *, pid: int | None = None) -> None:
    if pid is not None and int(pid) > 0:
        target_pid = int(pid)
        try:
            Quartz.CGEventSetIntegerValueField(
                event,
                Quartz.kCGEventTargetUnixProcessID,
                target_pid,
            )
        except Exception:
            pass
        try:
            Quartz.CGEventSetIntegerValueField(
                event,
                Quartz.kCGEventSourceUnixProcessID,
                int(os.getpid()),
            )
        except Exception:
            pass
        Quartz.CGEventPostToPid(target_pid, event)
        return
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def post_key_event(kind: str, key_code: int, flags: int = 0, pid: int | None = None) -> None:
    source = _event_source()
    key_down = kind == "key_down"
    event = Quartz.CGEventCreateKeyboardEvent(source, int(key_code), key_down)
    if flags:
        Quartz.CGEventSetFlags(event, int(flags))
    _post_event(event, pid=pid)


def _tap_key(key_code: int, hold_delay: float = 0.03, pid: int | None = None) -> None:
    post_key_event("key_down", key_code, 0, pid=pid)
    time.sleep(hold_delay)
    post_key_event("key_up", key_code, 0, pid=pid)


def press_key(key_code: int, pid: int | None = None) -> None:
    _tap_key(key_code, hold_delay=0.03, pid=pid)


# Flechas (movimiento en cliente Tibia/OT). macOS virtual key codes.
ARROW_KEY_CODES: dict[str, int] = {
    "left": 123,
    "right": 124,
    "down": 125,
    "up": 126,
}


def press_arrow(direction: str, pid: int | None = None) -> None:
    code = ARROW_KEY_CODES.get(direction.strip().lower())
    if code is None:
        raise ValueError(f"Dirección desconocida: {direction!r}")
    press_key(code, pid=pid)


# Logout tipico en cliente Tibia/OT: Ctrl+L (vuelve a lista de personajes).
LOGOUT_KEY_CODE = 37
LOGOUT_MODIFIER = Quartz.kCGEventFlagMaskControl
CONTROL_KEY_CODE = 59  # Left Control (macOS virtual key code)


def post_key_chord(
    modifier_key_code: int,
    key_code: int,
    *,
    modifier_flag: int,
    pid: int | None = None,
) -> None:
    """Acorde completo: modifier down → key down/up → modifier up."""
    post_key_event("key_down", modifier_key_code, 0, pid=pid)
    time.sleep(0.025)
    post_key_event("key_down", key_code, modifier_flag, pid=pid)
    time.sleep(0.05)
    post_key_event("key_up", key_code, modifier_flag, pid=pid)
    time.sleep(0.025)
    post_key_event("key_up", modifier_key_code, 0, pid=pid)


def logout_from_game(pid: int | None = None) -> None:
    post_key_chord(
        CONTROL_KEY_CODE,
        LOGOUT_KEY_CODE,
        modifier_flag=LOGOUT_MODIFIER,
        pid=pid,
    )


def logout_from_game_global() -> None:
    """Ctrl+L al proceso con foco de teclado (requiere ventana del juego activa)."""
    logout_from_game(pid=None)


def type_text(text: str, pid: int | None = None) -> None:
    source = _event_source()
    for char in text:
        key_code = ASCII_KEY_CODES.get(char.lower())
        if key_code is not None:
            _tap_key(key_code, hold_delay=0.006, pid=pid)
            time.sleep(0.004)
            continue

        key_down = Quartz.CGEventCreateKeyboardEvent(source, 0, True)
        key_up = Quartz.CGEventCreateKeyboardEvent(source, 0, False)
        Quartz.CGEventKeyboardSetUnicodeString(key_down, 1, char)
        Quartz.CGEventKeyboardSetUnicodeString(key_up, 1, char)
        _post_event(key_down, pid=pid)
        _post_event(key_up, pid=pid)
        time.sleep(0.006)


def cast_spell(text: str, pid: int | None = None) -> None:
    spell = text.strip()
    if not spell:
        return
    type_text(spell, pid=pid)
    time.sleep(0.01)
    press_key(36, pid=pid)


def click_at(x: float, y: float, double: bool = False) -> None:
    point = Quartz.CGPointMake(x, y)
    source = _event_source()

    move = Quartz.CGEventCreateMouseEvent(source, Quartz.kCGEventMouseMoved, point, Quartz.kCGMouseButtonLeft)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, move)
    time.sleep(0.02)

    clicks = 2 if double else 1
    for click_num in range(1, clicks + 1):
        down = Quartz.CGEventCreateMouseEvent(
            source, Quartz.kCGEventLeftMouseDown, point, Quartz.kCGMouseButtonLeft
        )
        up = Quartz.CGEventCreateMouseEvent(
            source, Quartz.kCGEventLeftMouseUp, point, Quartz.kCGMouseButtonLeft
        )
        Quartz.CGEventSetIntegerValueField(down, Quartz.kCGMouseEventClickState, click_num)
        Quartz.CGEventSetIntegerValueField(up, Quartz.kCGMouseEventClickState, click_num)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, down)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, up)
        if click_num < clicks:
            time.sleep(0.05)


def right_click_at(x: float, y: float) -> None:
    point = Quartz.CGPointMake(x, y)
    source = _event_source()

    move = Quartz.CGEventCreateMouseEvent(source, Quartz.kCGEventMouseMoved, point, Quartz.kCGMouseButtonRight)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, move)
    time.sleep(0.02)

    down = Quartz.CGEventCreateMouseEvent(
        source, Quartz.kCGEventRightMouseDown, point, Quartz.kCGMouseButtonRight
    )
    up = Quartz.CGEventCreateMouseEvent(
        source, Quartz.kCGEventRightMouseUp, point, Quartz.kCGMouseButtonRight
    )
    Quartz.CGEventSetIntegerValueField(down, Quartz.kCGMouseEventClickState, 1)
    Quartz.CGEventSetIntegerValueField(up, Quartz.kCGMouseEventClickState, 1)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, down)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, up)


def post_mouse_event(kind: str, x: float, y: float, click_state: int = 1) -> None:
    point = Quartz.CGPointMake(x, y)
    source = _event_source()

    mapping: dict[str, tuple[int, int]] = {
        "move": (Quartz.kCGEventMouseMoved, Quartz.kCGMouseButtonLeft),
        "left_down": (Quartz.kCGEventLeftMouseDown, Quartz.kCGMouseButtonLeft),
        "left_up": (Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft),
        "left_drag": (Quartz.kCGEventLeftMouseDragged, Quartz.kCGMouseButtonLeft),
        "right_down": (Quartz.kCGEventRightMouseDown, Quartz.kCGMouseButtonRight),
        "right_up": (Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight),
        "right_drag": (Quartz.kCGEventRightMouseDragged, Quartz.kCGMouseButtonRight),
        "middle_down": (Quartz.kCGEventOtherMouseDown, Quartz.kCGMouseButtonCenter),
        "middle_up": (Quartz.kCGEventOtherMouseUp, Quartz.kCGMouseButtonCenter),
        "middle_drag": (Quartz.kCGEventOtherMouseDragged, Quartz.kCGMouseButtonCenter),
    }
    event_info = mapping.get(kind)
    if event_info is None:
        return

    event_type, button = event_info
    event = Quartz.CGEventCreateMouseEvent(source, event_type, point, button)
    if kind.endswith("_down") or kind.endswith("_up"):
        Quartz.CGEventSetIntegerValueField(
            event,
            Quartz.kCGMouseEventClickState,
            max(1, int(click_state)),
        )
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def accessibility_granted() -> bool:
    return bool(AXIsProcessTrusted())


def request_accessibility() -> None:
    options = {kAXTrustedCheckOptionPrompt: True}
    AXIsProcessTrustedWithOptions(options)


def open_privacy_settings(pane: str) -> None:
    import AppKit
    import Foundation

    candidates = [
        f"x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?{pane}",
        f"x-apple.systempreferences:com.apple.preference.security?{pane}",
    ]
    workspace = AppKit.NSWorkspace.sharedWorkspace()
    for url_str in candidates:
        url = Foundation.NSURL.URLWithString_(url_str)
        if url is not None and workspace.openURL_(url):
            return


def open_accessibility_settings() -> None:
    request_accessibility()
    open_privacy_settings("Privacy_Accessibility")


def open_screen_capture_settings() -> None:
    open_privacy_settings("Privacy_ScreenCapture")


InputCaptureCallback = Callable[[dict], None]
MouseEventCallback = InputCaptureCallback  # compat

_CG_MOUSE_EVENT_KIND: dict[int, str] = {
    Quartz.kCGEventMouseMoved: "move",
    Quartz.kCGEventLeftMouseDown: "left_down",
    Quartz.kCGEventLeftMouseUp: "left_up",
    Quartz.kCGEventLeftMouseDragged: "left_drag",
    Quartz.kCGEventRightMouseDown: "right_down",
    Quartz.kCGEventRightMouseUp: "right_up",
    Quartz.kCGEventRightMouseDragged: "right_drag",
    Quartz.kCGEventOtherMouseDown: "middle_down",
    Quartz.kCGEventOtherMouseUp: "middle_up",
    Quartz.kCGEventOtherMouseDragged: "middle_drag",
}

_CG_KEY_EVENT_KIND: dict[int, str] = {
    Quartz.kCGEventKeyDown: "key_down",
    Quartz.kCGEventKeyUp: "key_up",
}


def mouse_kind_to_button(kind: str) -> str:
    if kind.startswith("left_"):
        return "left"
    if kind.startswith("right_"):
        return "right"
    if kind.startswith("middle_"):
        return "middle"
    return ""

_CG_EVENT_MASK = sum(
    1 << event_type for event_type in (*_CG_MOUSE_EVENT_KIND, *_CG_KEY_EVENT_KIND)
)


class MouseCaptureTap:
    """Captura mouse y teclado global con CGEventTap (funciona con otra app al frente)."""

    def __init__(self) -> None:
        self._tap = None
        self._source = None
        self._loop = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._ok = False
        self._on_event: InputCaptureCallback | None = None
        self._stop_lock = threading.Lock()

    def start(self, on_event: InputCaptureCallback) -> bool:
        with self._stop_lock:
            if self._thread is not None and self._thread.is_alive():
                return self._ok
            self._on_event = on_event
            self._ready.clear()
            self._ok = False
            self._thread = threading.Thread(target=self._run_loop, name="mouse-capture-tap", daemon=True)
            self._thread.start()
        return bool(self._ready.wait(timeout=1.5) and self._ok)

    def stop(self) -> None:
        loop = None
        thread = None
        with self._stop_lock:
            loop = self._loop
            tap = self._tap
            thread = self._thread
            if tap is not None:
                try:
                    Quartz.CGEventTapEnable(tap, False)
                except Exception:
                    pass
        if loop is not None:
            CF.CFRunLoopStop(loop)
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        with self._stop_lock:
            self._thread = None
            self._tap = None
            self._source = None
            self._loop = None
            self._on_event = None
            self._ok = False

    def _run_loop(self) -> None:
        def callback(proxy, event_type, event, _refcon):
            if event_type == Quartz.kCGEventTapDisabledByTimeout:
                if self._tap is not None:
                    Quartz.CGEventTapEnable(self._tap, True)
                return event
            if event_type == Quartz.kCGEventTapDisabledByUserInput:
                if self._tap is not None:
                    Quartz.CGEventTapEnable(self._tap, True)
                return event

            if self._on_event is None:
                return event
            event_type_int = int(event_type)
            try:
                mouse_kind = _CG_MOUSE_EVENT_KIND.get(event_type_int)
                if mouse_kind is not None:
                    loc = Quartz.CGEventGetLocation(event)
                    click_state = int(
                        Quartz.CGEventGetIntegerValueField(event, Quartz.kCGMouseEventClickState) or 1
                    )
                    self._on_event(
                        {
                            "type": "mouse",
                            "kind": mouse_kind,
                            "x": float(loc.x),
                            "y": float(loc.y),
                            "click_state": max(1, click_state),
                        }
                    )
                    return event

                key_kind = _CG_KEY_EVENT_KIND.get(event_type_int)
                if key_kind is not None:
                    key_code = int(
                        Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
                    )
                    flags = int(Quartz.CGEventGetFlags(event))
                    self._on_event(
                        {
                            "type": "key",
                            "kind": key_kind,
                            "key_code": key_code,
                            "flags": flags,
                        }
                    )
            except Exception:
                pass
            return event

        try:
            tap = Quartz.CGEventTapCreate(
                Quartz.kCGSessionEventTap,
                Quartz.kCGHeadInsertEventTap,
                Quartz.kCGEventTapOptionListenOnly,
                _CG_EVENT_MASK,
                callback,
                None,
            )
            if tap is None:
                self._ok = False
                self._ready.set()
                return

            source = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
            if source is None:
                self._ok = False
                self._ready.set()
                return

            self._tap = tap
            self._source = source
            loop = CF.CFRunLoopGetCurrent()
            self._loop = loop
            CF.CFRunLoopAddSource(loop, source, CF.kCFRunLoopCommonModes)
            Quartz.CGEventTapEnable(tap, True)
            self._ok = True
            self._ready.set()
            CF.CFRunLoopRun()
            Quartz.CGEventTapEnable(tap, False)
            CF.CFRunLoopRemoveSource(loop, source, CF.kCFRunLoopCommonModes)
        except Exception:
            self._ok = False
            self._ready.set()
        finally:
            self._tap = None
            self._source = None
            self._ok = False
