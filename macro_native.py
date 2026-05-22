#!/usr/bin/env python3
"""Macro nativo para Battle y entrenamiento de mana."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import AppKit
import Foundation
import objc
from AppKit import (
    NSAlert,
    NSAlertStyleInformational,
    NSAlertStyleWarning,
    NSBackingStoreBuffered,
    NSBezierPath,
    NSBezelStyleRounded,
    NSBezelBorder,
    NSButton,
    NSColor,
    NSFont,
    NSMakeRect,
    NSMenu,
    NSMenuItem,
    NSPasteboard,
    NSPasteboardTypeString,
    NSPopUpButton,
    NSScreen,
    NSScrollView,
    NSTextAlignmentCenter,
    NSTextField,
    NSTextView,
    NSView,
    NSWindow,
    NSWindowStyleMaskBorderless,
    NSWindowStyleMaskTitled,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable,
)
from Foundation import NSObject, NSTimer

import debug_log
from client_cam_hp import CamHpWatcher
from battle_retaliate import (
    BattleRegion,
    HpReading,
    TargetWindow,
    detect_battle_region,
    load_battle_region,
    load_target_window,
    list_target_windows,
    probe_battle_region,
    save_battle_region,
    save_target_window,
    screen_capture_granted,
    analyze_battle,
    row_screen_point,
)
from input_sim import (
    KEY_OPTIONS,
    MouseCaptureTap,
    accessibility_granted,
    cast_spell,
    click_at,
    logout_from_game,
    mouse_kind_to_button,
    open_accessibility_settings,
    open_screen_capture_settings,
    post_key_event,
    post_mouse_event,
    press_key,
)

RECORDER_SHOW_WINDOW_KEY = 101  # F9
RECORDER_STOP_LOOP_KEY = 53  # Escape (kVK_Escape)
RECORDER_SKIP_KEY_CODES = {RECORDER_STOP_LOOP_KEY, RECORDER_SHOW_WINDOW_KEY}

WIN_W, WIN_H = 400, 960
WIN_MIN_W, WIN_MIN_H = 360, 520
LAYOUT_BASE_H = WIN_H
STATS_CAM_H = 108
CAM_LOG_H = 128
MARGIN = 20
INNER = WIN_W - 2 * MARGIN
GAP = 10
MODE_MANA = "mana"
MODE_BATTLE = "battle"
MODE_RECORDER = "recorder"
MODE_OPTIONS = [
    ("Mana con utevo lux", MODE_MANA),
    ("Ataque Battle", MODE_BATTLE),
    ("Recorder mouse", MODE_RECORDER),
]
DEFAULT_MANA_TEXT = "utevo lux"
DEFAULT_MANA_THRESHOLD = 20
DEFAULT_MANA_INTERVAL_MS = 3000


def label(
    text: str,
    x: float,
    y: float,
    w: float,
    size: float = 13,
    bold: bool = False,
    secondary: bool = False,
) -> NSTextField:
    f = NSTextField.labelWithString_(text)
    f.setFont_(NSFont.boldSystemFontOfSize_(size) if bold else NSFont.systemFontOfSize_(size))
    if secondary:
        f.setTextColor_(NSColor.secondaryLabelColor())
    f.setFrame_(NSMakeRect(x, y, w, 20))
    return f


def field(x: float, y: float, w: float, value: str = "") -> NSTextField:
    f = NSTextField.alloc().initWithFrame_(NSMakeRect(x, y, w, 28))
    f.setStringValue_(value)
    f.setFont_(NSFont.systemFontOfSize_(14))
    return f


def card(parent: NSView, x: float, y: float, w: float, h: float) -> NSView:
    v = NSView.alloc().initWithFrame_(NSMakeRect(x, y, w, h))
    v.setWantsLayer_(True)
    layer = v.layer()
    layer.setBackgroundColor_(NSColor.controlBackgroundColor().CGColor())
    layer.setCornerRadius_(10.0)
    layer.setBorderWidth_(1.0)
    layer.setBorderColor_(NSColor.separatorColor().CGColor())
    parent.addSubview_(v)
    return v


class AppController(NSObject):
    def init(self):
        self = objc.super(AppController, self).init()
        if self is None:
            return None

        self.active = False
        self.action_count = 0
        self.selected_index = 0
        self.interval_ms = DEFAULT_MANA_INTERVAL_MS
        self.mode = MODE_MANA
        self.mana_text = DEFAULT_MANA_TEXT
        self.min_mana = DEFAULT_MANA_THRESHOLD
        self.timer = None
        self.battle_region = load_battle_region()
        self.last_hp_reading = HpReading()
        self.last_hp_cam_at = 0.0
        self.last_hp_status = ""
        self.cam_hp_watcher = CamHpWatcher()
        self.target_window = load_target_window()
        self.target_windows: list[TargetWindow] = []
        self.last_targeted_row = None
        self.last_targeted_at = 0.0
        self.mana_cast_lock = threading.Lock()
        self.battle_tick_lock = threading.Lock()
        self.battle_preparing = False
        self.run_token = 0
        self.pending_battle_start_token = 0
        self.pending_battle_start_message = ""
        self.tracked_app = None
        self.tracked_app_name = "—"
        self.mouse_recording = False
        self.mouse_replaying = False
        self.mouse_capture_tap: MouseCaptureTap | None = None
        self.recorder_start_timer = None
        self.recording_flash_windows: list[object] = []
        self.recorded_mouse_events: list[dict] = []
        self.recorded_mouse_duration_ms = 0
        self.recording_started_at = 0.0
        self.last_recorded_move_at = 0.0
        self.last_recorded_point = None
        self._last_recorded_key: tuple[int, str, float] | None = None
        self.last_visible_mana = None
        self.last_visible_mana_at = 0.0
        self.ui_timer = None
        self.last_event = "Inicializado"
        self.last_tick_reason = "Esperando inicio"
        self.last_error = "—"
        self.last_action_ms = 0
        self.last_action_started_at = 0.0
        self.last_action_finished_at = 0.0
        self.busy_skip_count = 0
        self.tick_counter = 0
        self.slow_worker_warned = False
        self.window = None
        self.ui_panel = None
        self.ui_scroll = None
        self._panel_inner = float(INNER)
        self.hp_card = None
        self.cam_log_card = None
        self.clear_cam_log_button = None
        self.mode_card = None
        self.cfg_card = None
        self.battle_card = None
        self.log_card = None
        self.debug_scroll = None
        self.cam_protocol_scroll = None
        self._relayout_in_progress = False
        self._last_layout_size = (0.0, 0.0)

        self.title_label = None
        self.status_label = None
        self.count_label = None
        self.mode_popup = None
        self.target_window_popup = None
        self.refresh_windows_button = None
        self.key_label = None
        self.key_popup = None
        self.spell_label = None
        self.spell_field = None
        self.interval_label = None
        self.interval_field = None
        self.min_mana_label = None
        self.min_mana_field = None
        self.row_height_label = None
        self.row_height_field = None
        self.battle_section_label = None
        self.calibration_label = None
        self.detect_button = None
        self.auto_detect_button = None
        self.probe_button = None
        self.start_button = None
        self.stop_button = None
        self.logout_button = None
        self.screen_button = None
        self.copy_logs_button = None
        self.warning_label = None
        self.log_view = None
        self.hp_status_field = None
        self.hp_value_label = None
        self.hp_region_label = None
        self.cam_log_view = None

        return self

    def current_mode(self) -> str:
        if self.mode_popup is None:
            return self.mode
        idx = self.mode_popup.indexOfSelectedItem()
        if 0 <= idx < len(MODE_OPTIONS):
            return MODE_OPTIONS[idx][1]
        return self.mode

    def current_mode_label(self) -> str:
        mode = self.current_mode()
        if mode == MODE_MANA:
            return "Mana con utevo lux"
        if mode == MODE_BATTLE:
            return "Ataque Battle"
        return "Recorder mouse"

    def current_mana_text(self) -> str:
        if self.spell_field is None:
            return self.mana_text
        text = self.spell_field.stringValue().strip()
        return text or DEFAULT_MANA_TEXT

    def target_window_display(self) -> str:
        if self.target_window.is_valid():
            return self.target_window.label()
        return self.tracked_app_name

    def recorded_mouse_summary(self) -> str:
        if not self.recorded_mouse_events:
            return "Sin grabacion"
        mouse_events = [
            item for item in self.recorded_mouse_events if item.get("type", "mouse") == "mouse"
        ]
        key_events = [item for item in self.recorded_mouse_events if item.get("type") == "key"]
        left_down = sum(
            1 for item in mouse_events if item.get("button") == "left" and item.get("kind") == "left_down"
        )
        right_down = sum(
            1 for item in mouse_events if item.get("button") == "right" and item.get("kind") == "right_down"
        )
        key_down = sum(1 for item in key_events if item.get("kind") == "key_down")
        return (
            f"{len(self.recorded_mouse_events)} eventos · "
            f"mouse {len(mouse_events)} · teclas {len(key_events)} (↓{key_down}) · "
            f"clic izq {left_down} · clic der {right_down} · {self.recorded_mouse_duration_ms} ms"
        )

    def current_visible_mana_text(self) -> str:
        cam_mana = self.cam_hp_watcher.current_mana
        if cam_mana is not None:
            return str(cam_mana)
        return str(self.last_visible_mana) if self.last_visible_mana is not None else "—"

    def mana_source_label(self) -> str:
        return ".cam" if self.cam_hp_watcher.current_mana is not None else "—"

    def _cam_mana_summary(self) -> str:
        path = self.cam_hp_watcher._path
        name = path.name if path is not None else "sin .cam"
        return f"{name} · {self.cam_hp_watcher.stats.summary_line()}"

    def _ensure_cam_mana(self) -> bool:
        self._refresh_cam_stats(force=True)
        return self.cam_hp_watcher.current_mana is not None

    def _clear_hp_cam(self, message: str) -> None:
        self.last_hp_reading = HpReading()
        self.last_hp_status = message
        if self.hp_value_label is not None:
            self.hp_value_label.setStringValue_(message)
        if self.hp_region_label is not None:
            self.hp_region_label.setStringValue_("—")
        if self.hp_status_field is not None:
            self.hp_status_field.setStringValue_(message)
        self._update_cam_protocol_log()

    def _refresh_cam_stats(self, force: bool = False) -> None:
        if self.hp_value_label is None:
            return
        now = time.monotonic()
        if not force and (now - self.last_hp_cam_at) < 0.45:
            self._apply_cam_stats_labels(self.cam_hp_watcher.stats, self.last_hp_status)
            self._update_cam_protocol_log()
            return

        status = self.cam_hp_watcher.poll()
        self.last_hp_reading = status.reading
        self.last_hp_status = status.message
        self.last_hp_cam_at = now
        if status.stats.has_mana():
            self.last_visible_mana = status.stats.mana
            self.last_visible_mana_at = now
        self._apply_cam_stats_labels(status.stats, status.message)
        if status.cam_path and self.hp_region_label is not None:
            name = Path(status.cam_path).name
            self.hp_region_label.setStringValue_(
                f"{name} · Nv {status.stats.level_label()} · Exp {status.stats.experience or '—'} · Soul {status.stats.soul or '—'}"
            )
        self._update_cam_protocol_log()

    def _apply_cam_stats_labels(self, stats, message: str) -> None:
        if self.hp_value_label is not None:
            if stats.has_hp() or stats.has_mana():
                self.hp_value_label.setStringValue_(
                    f"HP {stats.hp_label()} · Mana {stats.mana_label()}"
                )
            else:
                self.hp_value_label.setStringValue_("HP — · Mana —")
        if self.hp_status_field is not None:
            self.hp_status_field.setStringValue_(message)

    def _update_cam_protocol_log(self) -> None:
        if self.cam_log_view is None:
            return
        log = self.cam_hp_watcher.event_log
        if log is None:
            body = "Sin eventos. Activa grabacion CAM en el cliente."
        else:
            body = log.format_tail(limit=40)
            body += f"\n\n— {log.event_count()} eventos en buffer —"
        self.cam_log_view.setEditable_(True)
        self.cam_log_view.setString_(body)
        end = len(self.cam_log_view.string())
        self.cam_log_view.scrollRangeToVisible_((max(0, end - 1), 0))
        self.cam_log_view.setEditable_(False)

    def clearCamLog_(self, _sender) -> None:
        log = self.cam_hp_watcher.event_log
        if log is not None:
            log.clear()
        self._update_cam_protocol_log()

    def _same_target_window(self, left: TargetWindow, right: TargetWindow) -> bool:
        return (
            left.pid == right.pid
            and left.x == right.x
            and left.y == right.y
            and left.width == right.width
            and left.height == right.height
            and left.title == right.title
            and left.owner_name == right.owner_name
        )

    def _set_target_window(self, target: TargetWindow | None, persist: bool = True) -> None:
        previous = self.target_window
        self.target_window = target if target is not None else TargetWindow()
        if persist:
            save_target_window(self.target_window if self.target_window.is_valid() else None)
        if self.target_window.is_valid():
            app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(self.target_window.pid)
            self.tracked_app = app
            self.tracked_app_name = self.target_window.label()
            self.last_event = f"Ventana objetivo: {self.target_window.label()}"
            self.last_tick_reason = "Ventana fijada desde lista"
            self.last_error = "—"
            debug_log.log(f"ventana objetivo pid={self.target_window.pid} {self.target_window.label()}")
            return
        self.last_event = "Ventana objetivo liberada"
        self.last_tick_reason = "Usando foco actual"
        debug_log.log("ventana objetivo liberada")

    def refreshWindowTargets_(self, _sender) -> None:
        windows = list_target_windows()
        self.target_windows = windows
        popup = self.target_window_popup
        if popup is None:
            return

        selected_index = 0
        popup.removeAllItems()
        popup.addItemWithTitle_("Foco actual")
        for idx, target in enumerate(windows, start=1):
            popup.addItemWithTitle_(target.label())
            if self.target_window.is_valid() and self._same_target_window(self.target_window, target):
                selected_index = idx

        if selected_index == 0 and self.target_window.is_valid():
            matched_saved = False
            for idx, target in enumerate(windows, start=1):
                if (
                    target.pid == self.target_window.pid
                    and target.owner_name == self.target_window.owner_name
                    and target.title == self.target_window.title
                ):
                    selected_index = idx
                    self.target_window = target
                    matched_saved = True
                    break
            if not matched_saved:
                self.target_window = TargetWindow()

        popup.selectItemAtIndex_(selected_index)
        if selected_index > 0:
            matched = windows[selected_index - 1]
            self.target_window = matched
            self.tracked_app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(matched.pid)
            self.tracked_app_name = matched.label()
        if self.refresh_windows_button is not None:
            self.refresh_windows_button.setEnabled_(
                not self.active
                and not self.battle_preparing
                and not self.mouse_recording
                and not self.mouse_replaying
            )
        self.refresh_log()

    def targetWindowChanged_(self, _sender) -> None:
        popup = self.target_window_popup
        if popup is None:
            return
        idx = popup.indexOfSelectedItem()
        if idx <= 0:
            self._set_target_window(None)
            self.refresh_log()
            return
        window_idx = idx - 1
        if 0 <= window_idx < len(self.target_windows):
            self._set_target_window(self.target_windows[window_idx])
            self.refresh_log()

    def tracked_app_pid(self) -> int | None:
        if self.target_window.is_valid():
            return self.target_window.pid
        app = self.tracked_app
        if app is None:
            return None
        try:
            return int(app.processIdentifier())
        except Exception:
            return None

    def tracked_app_owner_name(self) -> str | None:
        if self.target_window.is_valid():
            return self.target_window.owner_name or None
        app = self.tracked_app
        if app is None:
            return None
        name = app.localizedName() or app.bundleIdentifier()
        return str(name) if name else None

    def rememberExternalApplication_(self, app) -> None:
        if app is None:
            return
        current = AppKit.NSRunningApplication.currentApplication()
        try:
            pid = int(app.processIdentifier())
        except Exception:
            return
        if current is not None and pid == int(current.processIdentifier()):
            return
        if self.target_window.is_valid() and pid != self.target_window.pid:
            return
        self.tracked_app = app
        if self.target_window.is_valid():
            name = self.target_window.label()
        else:
            name = app.localizedName() or app.bundleIdentifier() or f"PID {pid}"
        self.tracked_app_name = str(name)

    def read_min_mana(self) -> int:
        if self.min_mana_field is None:
            return self.min_mana
        raw = self.min_mana_field.stringValue().strip()
        return max(int(raw), 1) if raw.isdigit() else self.min_mana

    def modeChanged_(self, _sender) -> None:
        self.mode = self.current_mode()
        self.last_event = f"Modo seleccionado: {self.current_mode_label()}"
        self.last_tick_reason = "Esperando inicio manual"
        debug_log.log(f"Modo cambiado: {self.current_mode_label()}")
        self.refresh_log()

    def receiveLogLine_(self, line: str) -> None:
        if not AppKit.NSThread.isMainThread():
            self.performSelectorOnMainThread_withObject_waitUntilDone_("receiveLogLine:", line, False)
            return
        if self.log_view is None:
            return
        tv = self.log_view
        tv.setEditable_(True)
        current = tv.string() or ""
        tv.setString_(current + ("\n" if current else "") + line)
        tv.setEditable_(False)
        end = len(tv.string())
        tv.scrollRangeToVisible_((max(0, end - 1), 0))

    def _build_log_lines(self, recent_limit: int = 12) -> list[str]:
        acc = accessibility_granted()
        mode = self.current_mode()
        is_mana = mode == MODE_MANA
        is_recorder = mode == MODE_RECORDER
        if is_mana:
            self._refresh_visible_mana()
            lines = [
                f"Modo actual: {self.current_mode_label()}",
                f"Accesibilidad: {'OK' if acc else 'FALTA'}",
                f"Conjuro: {self.current_mana_text()}",
                f"Mana actual: {self.current_visible_mana_text()} ({self.mana_source_label()})",
                f"Mana minimo: {self.read_min_mana()}",
                f"Stats .cam: {self.cam_hp_watcher.stats.summary_line()}",
                f"Delay: {self.read_mana_interval()} ms",
                f"App objetivo: {self.target_window_display()}",
                f"Fuente mana: {self.mana_source_label()} (.cam)",
                "",
                "1. Activa grabacion CAM en el cliente Ramonia",
                "2. Entra al personaje (paquete 0xA0 con mana)",
                "3. Probar .cam o Refrescar .cam para ver stats",
                "4. Iniciar si mana >= minimo",
            ]
        elif is_recorder:
            lines = [
                f"Modo actual: {self.current_mode_label()}",
                f"Accesibilidad: {'OK' if acc else 'FALTA'}",
                f"App objetivo: {self.target_window_display()}",
                f"Grabacion: {self.recorded_mouse_summary()}",
                "",
                "1. Elige Ventana juego en la lista",
                "2. Grabar: flash naranja y REC; mouse, clics y teclas; Detener para parar",
                "3. Play repite mouse+teclas en loop; solo Escape lo detiene (F9 ventana)",
                "4. Hotkeys: F8 iniciar/detener, F9 mostrar ventana",
            ]
        else:
            screen = screen_capture_granted()
            r = self.battle_region
            lines = [
                f"Modo actual: {self.current_mode_label()}",
                f"Accesibilidad: {'OK' if acc else 'FALTA'}",
                f"Pantalla: {'OK' if screen else 'FALTA'}",
                f"App objetivo: {self.target_window_display()}",
                f"Battle: {r.width}x{r.height} @ {r.x},{r.y}",
                "",
                "1. Activa permisos (botones abajo)",
                "2. Elige Ventana juego en la lista y abre el panel Battle",
                "3. Detectar o Probar -> Iniciar",
                "4. Hotkeys: F8 iniciar/detener, F9 mostrar ventana",
            ]
        lines.extend(
            [
                f"Stats (.cam): {self.cam_hp_watcher.stats.summary_line()} — {self.last_hp_status}",
                "",
                f"Estado interno: {self._worker_state_label()}",
                f"Ultimo evento: {self.last_event}",
                f"Ultimo tick: {self.last_tick_reason}",
                f"Ultima duracion: {self.last_action_ms} ms",
                f"Saltos por ocupado: {self.busy_skip_count}",
                f"Ultimo error: {self.last_error}",
                f"Archivo log: {debug_log.LOG_PATH.name}",
                f"Historial CAM: {Path(__file__).resolve().parent / 'cam_history'}",
                "",
                "Eventos recientes:",
            ]
        )
        tail = debug_log.read_tail(recent_limit)
        if tail:
            lines.extend(tail)
        else:
            lines.append("[sin eventos todavia]")
        return lines

    def _build_debug_report(self) -> str:
        lines = self._build_log_lines(recent_limit=40)
        full_log = debug_log.read_all().strip()
        lines.extend(["", "debug.log completo:", ""])
        if full_log:
            lines.append(full_log)
        else:
            lines.append("[sin eventos todavia]")
        return "\n".join(lines)

    def copyLogs_(self, _sender) -> None:
        report = self._build_debug_report()
        pasteboard = NSPasteboard.generalPasteboard()
        pasteboard.clearContents()
        pasteboard.setString_forType_(report, NSPasteboardTypeString)
        self.last_event = "Logs copiados"
        self.last_tick_reason = f"{len(report.splitlines())} lineas al portapapeles"
        self.last_error = "—"
        debug_log.log(f"logs copiados lineas={len(report.splitlines())}")
        self.refresh_log()

    def refresh_log(self) -> None:
        if self.log_view is None:
            return
        lines = self._build_log_lines(recent_limit=12)
        self.log_view.setEditable_(True)
        self.log_view.setString_("\n".join(lines))
        self.log_view.setEditable_(False)
        self.update_ui()

    def refreshUi_(self, _sender) -> None:
        self.refresh_log()

    def _worker_state_label(self) -> str:
        if self.recorder_start_timer is not None:
            return "Flash naranja (grabando en breve)"
        if self.mouse_recording:
            age = time.monotonic() - self.recording_started_at if self.recording_started_at else 0.0
            return f"Grabando mouse ({age:.2f}s)"
        if self.mouse_replaying:
            age = time.monotonic() - self.last_action_started_at if self.last_action_started_at else 0.0
            return f"Replay mouse ({age:.2f}s)"
        if self.mode == MODE_BATTLE:
            if self.battle_preparing:
                age = time.monotonic() - self.last_action_started_at if self.last_action_started_at else 0.0
                return f"Battle preparando ({age:.2f}s)"
            if not self.battle_tick_lock.locked():
                return "Battle libre"
            age = time.monotonic() - self.last_action_started_at if self.last_action_started_at else 0.0
            return f"Battle ocupado ({age:.2f}s)"
        if not self.mana_cast_lock.locked():
            return "Mana libre"
        age = time.monotonic() - self.last_action_started_at if self.last_action_started_at else 0.0
        return f"Mana ocupado ({age:.2f}s)"

    def _next_run_token(self) -> int:
        self.run_token += 1
        return self.run_token

    def _is_token_current(self, token: int) -> bool:
        return token == self.run_token

    def finishBattleStart_(self, _sender) -> None:
        if self.pending_battle_start_token != self.run_token:
            return
        self.battle_preparing = False
        self._start_timer(self.pending_battle_start_message)

    def update_ui(self) -> None:
        if self.status_label is None:
            return

        mode = self.current_mode()
        is_mana = mode == MODE_MANA
        is_battle = mode == MODE_BATTLE
        is_recorder = mode == MODE_RECORDER

        if self.title_label is not None:
            if is_mana:
                self.title_label.setStringValue_("Entrenador utevo lux")
            elif is_battle:
                self.title_label.setStringValue_("Ataque Battle")
            else:
                self.title_label.setStringValue_("Recorder mouse")
        if self.window is not None:
            if is_mana:
                self.window.setTitle_("Ramonia — Mana")
            elif is_battle:
                self.window.setTitle_("Ramonia — Battle")
            else:
                self.window.setTitle_("Ramonia — Recorder")

        if self.recorder_start_timer is not None:
            self.status_label.setStringValue_("SALTO")
            self.status_label.setTextColor_(NSColor.systemOrangeColor())
        elif self.mouse_recording:
            self.status_label.setStringValue_("REC")
            self.status_label.setTextColor_(NSColor.systemOrangeColor())
        elif self.mouse_replaying:
            self.status_label.setStringValue_("LOOP")
            self.status_label.setTextColor_(NSColor.systemGreenColor())
        elif self.battle_preparing and not self.active:
            self.status_label.setStringValue_("PREP")
            self.status_label.setTextColor_(NSColor.systemOrangeColor())
        elif self.active:
            self.status_label.setStringValue_("ACTIVO")
            self.status_label.setTextColor_(NSColor.systemGreenColor())
        else:
            self.status_label.setStringValue_("PAUSADO")
            self.status_label.setTextColor_(NSColor.secondaryLabelColor())

        if is_mana:
            self.count_label.setStringValue_(
                f"Mana: {self.current_visible_mana_text()} ({self.mana_source_label()}) · "
                f"Lanzamientos: {self.action_count}"
            )
        elif is_battle:
            self.count_label.setStringValue_(f"Ataques: {self.action_count}")
        else:
            self.count_label.setStringValue_(
                f"Eventos: {len(self.recorded_mouse_events)} · Vueltas: {self.action_count}"
            )

        if self.start_button is not None:
            if is_recorder:
                self.start_button.setTitle_("Play")
                self.start_button.setEnabled_(
                    bool(self.recorded_mouse_events)
                    and not self.mouse_recording
                    and self.recorder_start_timer is None
                    and not self.mouse_replaying
                )
            else:
                self.start_button.setTitle_("Iniciar")
                self.start_button.setEnabled_(
                    not self.active
                    and not self.battle_preparing
                    and not self.mouse_recording
                    and self.recorder_start_timer is None
                    and not self.mouse_replaying
                )
        self.stop_button.setEnabled_(
            self.active
            or self.battle_preparing
            or self.mouse_recording
            or self.recorder_start_timer is not None
            or self.mouse_replaying
        )

        locked = (
            self.active
            or self.battle_preparing
            or self.mouse_recording
            or self.recorder_start_timer is not None
            or self.mouse_replaying
        )
        if self.mode_popup:
            self.mode_popup.setEnabled_(not locked)
        if self.target_window_popup:
            self.target_window_popup.setEnabled_(not locked)
        if self.refresh_windows_button:
            self.refresh_windows_button.setEnabled_(not locked)
        if self.key_label:
            self.key_label.setHidden_(not is_battle)
        self.key_popup.setEnabled_(not locked)
        self.key_popup.setHidden_(not is_battle)
        if self.spell_label:
            self.spell_label.setHidden_(not is_mana)
        if self.spell_field:
            self.spell_field.setEnabled_(not locked)
            self.spell_field.setHidden_(not is_mana)
        if self.interval_label:
            self.interval_label.setHidden_(is_recorder)
        self.interval_field.setEnabled_(not locked)
        self.interval_field.setHidden_(is_recorder)
        if self.min_mana_label:
            self.min_mana_label.setHidden_(not is_mana)
        if self.min_mana_field:
            self.min_mana_field.setEnabled_(not locked)
            self.min_mana_field.setHidden_(not is_mana)
        if self.row_height_label:
            self.row_height_label.setHidden_(not is_battle)
        if self.row_height_field:
            self.row_height_field.setEnabled_(not locked)
            self.row_height_field.setHidden_(not is_battle)

        if self.battle_section_label is not None:
            if is_mana:
                self.battle_section_label.setStringValue_("Mana (.cam)")
            elif is_battle:
                self.battle_section_label.setStringValue_("Lista Battle")
            else:
                self.battle_section_label.setStringValue_("Recorder mouse")
        if self.calibration_label is not None:
            if is_mana:
                self.calibration_label.setStringValue_(self._cam_mana_summary())
            elif is_battle:
                r = self.battle_region
                self.calibration_label.setStringValue_(f"{r.width}x{r.height} @ {r.x},{r.y}")
            else:
                self.calibration_label.setStringValue_(self.recorded_mouse_summary())
        if self.detect_button is not None:
            inner = self._panel_inner
            if is_mana:
                self.detect_button.setHidden_(True)
            else:
                self.detect_button.setHidden_(False)
            if is_battle:
                self.detect_button.setTitle_("Detectar")
                self.detect_button.setFrame_(NSMakeRect(14, 14, (inner - 28 - GAP) / 2, 32))
            else:
                self.detect_button.setTitle_("Grabar")
                self.detect_button.setFrame_(NSMakeRect(14, 14, (inner - 28 - GAP) / 2, 32))
        if self.auto_detect_button is not None:
            inner = self._panel_inner
            if is_mana:
                self.auto_detect_button.setHidden_(False)
                self.auto_detect_button.setEnabled_(not locked)
                self.auto_detect_button.setTitle_("Refrescar .cam")
                self.auto_detect_button.setFrame_(NSMakeRect(14, 50, inner - 28, 32))
            else:
                self.auto_detect_button.setHidden_(True)
        if self.probe_button is not None:
            inner = self._panel_inner
            self.probe_button.setHidden_(False)
            if is_mana:
                self.probe_button.setTitle_("Probar .cam")
                self.probe_button.setFrame_(NSMakeRect(14, 14, inner - 28, 32))
            elif is_battle:
                self.probe_button.setTitle_("Probar")
                self.probe_button.setFrame_(NSMakeRect(14 + (inner - 28 - GAP) / 2 + GAP, 14, (inner - 28 - GAP) / 2, 32))
            else:
                self.probe_button.setTitle_("Borrar")
                self.probe_button.setFrame_(NSMakeRect(14 + (inner - 28 - GAP) / 2 + GAP, 14, (inner - 28 - GAP) / 2, 32))
        if self.screen_button is not None:
            self.screen_button.setHidden_(False)

        if self.warning_label is not None:
            ok = accessibility_granted() and (True if is_recorder else screen_capture_granted())
            self.warning_label.setHidden_(ok)
            if not ok:
                missing = []
                if not accessibility_granted():
                    missing.append("Accesibilidad")
                if not is_recorder and not screen_capture_granted():
                    missing.append("Pantalla")
                self.warning_label.setStringValue_(f"Faltan: {', '.join(missing)}")

        self._refresh_cam_stats()

    def read_interval(self) -> int:
        raw = self.interval_field.stringValue().strip()
        return max(int(raw), 100) if raw.isdigit() else self.interval_ms

    def read_mana_interval(self) -> int:
        return max(self.read_interval(), DEFAULT_MANA_INTERVAL_MS)

    def read_row_height(self) -> int:
        raw = self.row_height_field.stringValue().strip()
        return max(int(raw), 8) if raw.isdigit() else self.battle_region.row_height

    def save_region(self) -> None:
        self.battle_region.row_height = self.read_row_height()
        save_battle_region(self.battle_region)

    def _read_mana_for_cast(self) -> tuple[int | None, str]:
        cam_mana = self.cam_hp_watcher.current_mana
        if cam_mana is not None:
            return cam_mana, ".cam"
        return None, "—"

    def _refresh_visible_mana(self, force: bool = False) -> int | None:
        if self.current_mode() != MODE_MANA:
            return self.last_visible_mana
        if self.mana_cast_lock.locked():
            return self.last_visible_mana

        now = time.monotonic()
        if not force and (now - self.last_visible_mana_at) < 0.8:
            return self.last_visible_mana

        if not force and (now - self.last_hp_cam_at) < 0.45:
            cam_mana = self.cam_hp_watcher.current_mana
            if cam_mana is not None:
                self.last_visible_mana = cam_mana
                return cam_mana

        self._refresh_cam_stats(force=force)
        cam_mana = self.cam_hp_watcher.current_mana
        self.last_visible_mana = cam_mana
        self.last_visible_mana_at = now
        return cam_mana

    def _restore_main_window(self) -> None:
        if self.window is None:
            return
        self.window.deminiaturize_(None)
        self.window.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)

    def _jump_screen_for_recording(self) -> None:
        app = self.tracked_app
        if app is None and self.target_window.is_valid():
            app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(self.target_window.pid)
            self.tracked_app = app
        if self.window is not None:
            self.window.miniaturize_(None)
        if app is not None:
            try:
                app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
                self.last_event = f"Juego al frente ({self.tracked_app_name})"
                self.last_tick_reason = "Grabacion en breve"
                self.last_error = "—"
                debug_log.log(f"recorder salto pantalla app={self.tracked_app_name}")
            except Exception as exc:
                self.last_error = f"{exc.__class__.__name__}: {exc}"
                debug_log.log_exception("ERROR salto pantalla recorder", exc)

    def _close_recording_flash(self) -> None:
        while self.recording_flash_windows:
            window = self.recording_flash_windows.pop()
            try:
                window.orderOut_(None)
                window.close()
            except Exception:
                pass

    def _show_recording_flash(self) -> None:
        self._close_recording_flash()
        for screen in AppKit.NSScreen.screens() or []:
            frame = screen.frame()
            window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
                frame,
                NSWindowStyleMaskBorderless,
                NSBackingStoreBuffered,
                False,
            )
            window.setOpaque_(False)
            window.setBackgroundColor_(NSColor.systemOrangeColor().colorWithAlphaComponent_(0.40))
            window.setLevel_(AppKit.NSStatusWindowLevel + 2)
            window.setIgnoresMouseEvents_(True)
            window.setReleasedWhenClosed_(False)
            window.orderFrontRegardless()
            self.recording_flash_windows.append(window)

    def closeRecordingFlash_(self, _timer) -> None:
        self._close_recording_flash()

    def _cancel_recorder_pending_start(self, reason: str) -> None:
        if self.recorder_start_timer is not None:
            self.recorder_start_timer.invalidate()
            self.recorder_start_timer = None
        self._close_recording_flash()
        self.last_event = reason
        self.last_tick_reason = (
            "Pulsa Play para repetir"
            if self.recorded_mouse_events
            else "Pulsa Grabar otra vez"
        )
        debug_log.log(f"mouse record pending cancel reason={reason}")
        self._restore_macro_window()
        self.refresh_log()

    def recorderStartAfterFlash_(self, _timer) -> None:
        self.recorder_start_timer = None
        self._close_recording_flash()
        if self.current_mode() != MODE_RECORDER:
            return
        self._start_mouse_recording()

    def _begin_recorder_sequence(self) -> None:
        if self.mouse_recording or self.recorder_start_timer is not None:
            return
        self.last_event = "Preparando grabacion"
        self.last_tick_reason = "Flash naranja — grabando en 0.2s"
        self.last_error = "—"
        debug_log.log("mouse record prepare (salto pantalla)")
        self._jump_screen_for_recording()
        self._show_recording_flash()
        self.refresh_log()
        self.recorder_start_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.2, self, "recorderStartAfterFlash:", None, False
        )
        Foundation.NSRunLoop.currentRunLoop().addTimer_forMode_(
            self.recorder_start_timer, Foundation.NSRunLoopCommonModes
        )

    def _restore_macro_window(self) -> None:
        if self.window is None:
            return
        self.window.deminiaturize_(None)
        self.window.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)

    def _current_mouse_quartz_point(self) -> tuple[float, float]:
        loc = AppKit.NSEvent.mouseLocation()
        return float(loc.x), self._cocoa_to_quartz(float(loc.y))

    def _seed_initial_mouse_event(self) -> None:
        x, y = self._current_mouse_quartz_point()
        self.recorded_mouse_events.append(
            {
                "type": "mouse",
                "t": 0.0,
                "kind": "move",
                "button": "",
                "x": x,
                "y": y,
                "click_state": 1,
            }
        )
        self.last_recorded_point = (x, y)
        self.recorded_mouse_duration_ms = 0

    def _cocoa_to_quartz(self, cocoa_y: float) -> float:
        screens = AppKit.NSScreen.screens()
        if not screens:
            return float(cocoa_y)
        top = max(float(screen.frame().origin.y + screen.frame().size.height) for screen in screens)
        return top - float(cocoa_y)

    def _stop_mouse_capture_tap(self) -> None:
        if self.mouse_capture_tap is not None:
            self.mouse_capture_tap.stop()
            self.mouse_capture_tap = None

    def _capture_input_sample(self, payload: dict) -> None:
        if not self.mouse_recording:
            return
        now = time.monotonic()
        event_type = str(payload.get("type", "mouse"))

        if event_type == "key":
            key_code = int(payload.get("key_code", -1))
            kind = str(payload.get("kind", ""))
            if key_code in RECORDER_SKIP_KEY_CODES:
                return
            last_key = self._last_recorded_key
            if (
                last_key is not None
                and last_key[0] == key_code
                and last_key[1] == kind
                and (now - last_key[2]) < 0.018
            ):
                return
            self._last_recorded_key = (key_code, kind, now)
            event_data = {
                "type": "key",
                "t": 0.0,
                "kind": kind,
                "key_code": key_code,
                "flags": int(payload.get("flags", 0)),
            }
        elif event_type == "mouse":
            kind = str(payload.get("kind", "move"))
            x = float(payload.get("x", 0.0))
            y = float(payload.get("y", 0.0))
            click_state = max(1, int(payload.get("click_state", 1)))
            if kind in {"move", "left_drag", "right_drag", "middle_drag"}:
                last = self.last_recorded_point
                if last is not None:
                    dx = abs(x - last[0])
                    dy = abs(y - last[1])
                    if (now - self.last_recorded_move_at) < 0.010 and dx < 2 and dy < 2:
                        return
                self.last_recorded_move_at = now
                self.last_recorded_point = (x, y)
            else:
                self.last_recorded_point = (x, y)
            event_data = {
                "type": "mouse",
                "t": 0.0,
                "kind": kind,
                "button": mouse_kind_to_button(kind),
                "x": x,
                "y": y,
                "click_state": click_state,
            }
        else:
            return

        if self.recording_started_at <= 0.0:
            self.recording_started_at = now
        event_data["t"] = max(0.0, now - self.recording_started_at)
        self.recorded_mouse_events.append(event_data)
        self.recorded_mouse_duration_ms = int(event_data["t"] * 1000)
        if len(self.recorded_mouse_events) == 1 or len(self.recorded_mouse_events) % 25 == 0:
            self.last_event = f"Grabando ({len(self.recorded_mouse_events)} eventos)"
            self.last_tick_reason = self.recorded_mouse_summary()
            self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)

    def _post_recorded_event(self, item: dict) -> None:
        if item.get("type", "mouse") == "key":
            key_code = int(item.get("key_code", -1))
            if key_code in RECORDER_SKIP_KEY_CODES:
                return
            post_key_event(
                str(item.get("kind", "key_down")),
                key_code,
                int(item.get("flags", 0)),
            )
            return
        post_mouse_event(
            str(item.get("kind", "move")),
            float(item.get("x", 0.0)),
            float(item.get("y", 0.0)),
            int(item.get("click_state", 1)),
        )

    def _finish_mouse_recording(self, reason: str) -> None:
        if not self.mouse_recording:
            return
        self.mouse_recording = False
        self.active = False
        self.mouse_replaying = False
        self._stop_mouse_capture_tap()
        self.recorded_mouse_duration_ms = (
            int((time.monotonic() - self.recording_started_at) * 1000) if self.recording_started_at else 0
        )
        self.last_event = reason
        if self.recorded_mouse_events:
            self.last_tick_reason = "Pulsa Play; Escape detiene el loop"
        else:
            self.last_tick_reason = "Sin eventos — vuelve a Grabar con Accesibilidad activa"
        self.last_error = "—" if self.recorded_mouse_events else "Sin eventos grabados"
        debug_log.log(
            f"mouse record stop eventos={len(self.recorded_mouse_events)} duracion={self.recorded_mouse_duration_ms}ms"
        )
        self.performSelectorOnMainThread_withObject_waitUntilDone_("_restore_macro_window", None, True)
        self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, True)
        self.refresh_log()

    def _start_mouse_recording(self) -> None:
        if self.mouse_recording:
            return
        self.mouse_recording = True
        self._next_run_token()
        self.recorded_mouse_events = []
        self.recorded_mouse_duration_ms = 0
        self.action_count = 0
        self.recording_started_at = time.monotonic()
        self.last_recorded_move_at = 0.0
        self.last_recorded_point = None
        self._last_recorded_key = None
        self.mouse_replaying = False
        self.active = False
        self.last_error = "—"
        self.last_event = "Grabando mouse y teclas"
        self.last_tick_reason = "Detener para parar; luego pulsa Play"
        debug_log.log("mouse record start")
        self._stop_mouse_capture_tap()
        tap = MouseCaptureTap()
        self.mouse_capture_tap = tap
        if not tap.start(self._capture_input_sample):
            self.mouse_recording = False
            self.mouse_capture_tap = None
            self.last_error = "Sin captura de mouse"
            self.last_tick_reason = "Activa Accesibilidad (Python del venv)"
            debug_log.log("mouse record CGEventTap fallo (falta Accesibilidad)")
            open_accessibility_settings()
            self.showAlertWithTitle_andText_(
                "Accesibilidad necesaria",
                "Activa Ramonia (o Python del macro) en Privacidad > Accesibilidad para grabar el mouse en el juego.",
            )
            self._restore_macro_window()
            self.refresh_log()
            return
        self._seed_initial_mouse_event()
        debug_log.log("input record CGEventTap ok (mouse+teclado)")
        self.refresh_log()

    def _clear_mouse_recording(self) -> None:
        self.recorded_mouse_events = []
        self.recorded_mouse_duration_ms = 0
        self.action_count = 0
        self.last_event = "Grabacion borrada"
        self.last_tick_reason = "Sin grabacion"
        self.last_error = "—"
        debug_log.log("mouse record clear")
        self.refresh_log()

    def _finish_mouse_replay(self, reason: str) -> None:
        if not self.mouse_replaying and not self.active:
            return
        self.mouse_replaying = False
        self.active = False
        self.last_event = reason
        self.last_tick_reason = f"Vueltas: {self.action_count}"
        self.last_error = "—"
        debug_log.log(f"mouse replay stop vueltas={self.action_count}")
        self.refresh_log()

    def _run_mouse_replay(self, token: int) -> None:
        try:
            while self.mouse_replaying and self._is_token_current(token):
                try:
                    loop_started_at = time.monotonic()
                    self.last_action_started_at = loop_started_at
                    for item in self.recorded_mouse_events:
                        if not self.mouse_replaying or not self._is_token_current(token):
                            break
                        target_at = loop_started_at + float(item.get("t", 0.0))
                        delay = target_at - time.monotonic()
                        if delay > 0:
                            time.sleep(delay)
                        self._post_recorded_event(item)
                    else:
                        if not self.mouse_replaying or not self._is_token_current(token):
                            break
                        self.action_count += 1
                        self.last_action_finished_at = time.monotonic()
                        self.last_action_ms = int((self.last_action_finished_at - loop_started_at) * 1000)
                        self.last_event = f"Replay mouse vuelta {self.action_count}"
                        self.last_tick_reason = (
                            f"{len(self.recorded_mouse_events)} eventos ({self.last_action_ms} ms) — Escape para parar"
                        )
                        if self.action_count == 1 or self.action_count % 5 == 0:
                            debug_log.log(
                                f"mouse replay loop={self.action_count} eventos={len(self.recorded_mouse_events)} "
                                f"duracion={self.last_action_ms}ms"
                            )
                        self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)
                        continue
                    break
                except Exception as exc:
                    self.last_error = f"{exc.__class__.__name__}: {exc}"
                    self.last_event = "Error en replay (sigue en loop)"
                    self.last_tick_reason = "Escape para parar"
                    debug_log.log_exception("ERROR mouse replay (continua)", exc)
                    time.sleep(0.05)
        finally:
            self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)

    def stopMouseReplayFromKey_(self, event) -> None:
        if not self.mouse_replaying:
            return
        key_code = int(event.keyCode()) if event is not None else -1
        self._next_run_token()
        self._finish_mouse_replay("Replay detenido por Escape")
        self._restore_macro_window()

    def requestAccessibility_(self, _sender) -> None:
        debug_log.log("Pidiendo Accesibilidad...")
        open_accessibility_settings()
        self.refresh_log()

    def requestScreenCapture_(self, _sender) -> None:
        debug_log.log("Pidiendo Pantalla...")
        open_screen_capture_settings()
        _ = screen_capture_granted()
        self.refresh_log()

    def _update_region_label(self) -> None:
        if self.calibration_label is None:
            return
        r = self.battle_region
        self.calibration_label.setStringValue_(f"{r.width}x{r.height} @ {r.x},{r.y}")

    def _delayed_return_focus(self) -> None:
        time.sleep(0.12)
        self.performSelectorOnMainThread_withObject_waitUntilDone_("returnFocusToTrackedApp:", None, False)

    def requestReturnFocus(self) -> None:
        threading.Thread(target=self._delayed_return_focus, daemon=True).start()

    def returnFocusToTrackedApp_(self, _sender) -> None:
        app = self.tracked_app
        if app is None and self.target_window.is_valid():
            app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(self.target_window.pid)
            self.tracked_app = app
        if app is None:
            self.last_tick_reason = "Sin app objetivo para devolver foco"
            debug_log.log("foco sin app objetivo")
            self.refresh_log()
            return
        if self.window is not None:
            self.window.miniaturize_(None)
        try:
            ok = bool(app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps))
        except Exception as exc:
            ok = False
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            debug_log.log_exception("ERROR devolviendo foco", exc)
        if ok:
            self.last_event = f"Foco devuelto a {self.tracked_app_name}"
            self.last_tick_reason = "Juego al frente"
            self.last_error = "—"
            debug_log.log(f"foco devuelto a {self.tracked_app_name}")
        else:
            self.last_error = f"No se pudo activar {self.tracked_app_name}"
            debug_log.log(f"foco fallo {self.tracked_app_name}")
        self.refresh_log()

    def showWindow_(self, _sender) -> None:
        if self.window is None:
            return
        self.refreshWindowTargets_(None)
        self.window.deminiaturize_(None)
        self.window.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)
        self.last_event = "Ventana mostrada"
        self.last_tick_reason = "Macro al frente"
        debug_log.log("ventana mostrada")
        self.refresh_log()

    def toggleFromHotkey_(self, _sender) -> None:
        if self.mouse_replaying:
            debug_log.log("hotkey F8 ignorado durante replay (usa Escape)")
            return
        if (
            self.active
            or self.battle_preparing
            or self.mouse_recording
            or self.recorder_start_timer is not None
        ):
            debug_log.log("hotkey F8 detener")
            self.stop_(None)
            return
        debug_log.log("hotkey F8 iniciar")
        self.start_(None)

    def _start_timer(self, log_message: str) -> None:
        self.active = True
        self.battle_preparing = False
        self.action_count = 0
        self.last_targeted_row = None
        self.last_targeted_at = 0.0
        self.last_event = log_message
        self.last_tick_reason = "Timer iniciado"
        self.last_error = "—"
        self.last_action_ms = 0
        self.last_action_started_at = 0.0
        self.last_action_finished_at = 0.0
        self.busy_skip_count = 0
        self.tick_counter = 0
        self.slow_worker_warned = False
        debug_log.log(log_message)
        self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            self.interval_ms / 1000.0, self, "tick:", None, True
        )
        Foundation.NSRunLoop.currentRunLoop().addTimer_forMode_(
            self.timer, Foundation.NSRunLoopCommonModes
        )
        self.refresh_log()

    def _ensure_battle_region(self) -> bool:
        self.save_region()
        probe = probe_battle_region(self.battle_region)
        if probe.get("captura_ok") and probe.get("criaturas_encontradas", 0) > 0:
            self._update_region_label()
            return True

        debug_log.log("Detectando panel Battle...")
        detected = detect_battle_region(
            self.read_row_height(),
            owner_name=self.tracked_app_owner_name(),
            owner_pid=self.tracked_app_pid(),
            target_window=self.target_window if self.target_window.is_valid() else None,
        )
        if detected is None:
            debug_log.log("No se detecto lista Battle")
            return False

        self.battle_region = detected
        self.save_region()
        self._update_region_label()
        debug_log.log(
            f"Battle detectado x={detected.x} y={detected.y} "
            f"w={detected.width} h={detected.height}"
        )
        return True

    def detect_(self, _sender) -> None:
        if self.current_mode() == MODE_RECORDER:
            if not accessibility_granted():
                self.last_error = "Falta Accesibilidad"
                open_accessibility_settings()
                self.showAlertWithTitle_andText_(
                    "Falta Accesibilidad",
                    "Activa Ramonia en Privacidad > Accesibilidad para grabar el mouse.",
                )
                return
            self._begin_recorder_sequence()
            return
        self.last_event = "Detectar Battle manual"
        if not screen_capture_granted():
            self.last_error = "Falta permiso de pantalla"
            open_screen_capture_settings()
            self.showAlertWithTitle_andText_(
                "Falta Pantalla",
                "Activa Ramonia en Privacidad > Grabacion de pantalla.",
            )
            return
        if self._ensure_battle_region():
            probe = probe_battle_region(self.battle_region)
            self.showAlertWithTitle_andText_(
                "Battle detectado",
                f"Criaturas: {probe.get('criaturas_encontradas', 0)}\n"
                f"Region: {self.battle_region.width}x{self.battle_region.height}",
            )
        else:
            self.last_error = "No se detecto Battle"
            self.showAlertWithTitle_andText_(
                "No detectado",
                "Abre el panel Battle en el juego con monstruos visibles e intentalo de nuevo.",
            )
        self.refresh_log()

    def autoDetectMana_(self, _sender) -> None:
        if self.current_mode() != MODE_MANA:
            return
        self.last_event = "Refrescar .cam"
        self._refresh_cam_stats(force=True)
        self.refresh_log()
        stats = self.cam_hp_watcher.stats
        self.showAlertWithTitle_andText_(
            "Stats .cam",
            f"{stats.summary_line()}\n\n{self.last_hp_status}",
        )

    def probe_(self, _sender) -> None:
        if self.current_mode() == MODE_RECORDER:
            self._clear_mouse_recording()
            return
        if self.current_mode() == MODE_MANA:
            self.last_event = "Probar .cam"
            self._refresh_cam_stats(force=True)
            stats = self.cam_hp_watcher.stats
            mana = stats.mana
            self.last_error = "—" if mana is not None else "Sin mana en .cam"
            self.last_tick_reason = self.last_hp_status
            debug_log.log(f"mana probe .cam mana={mana} stats={stats.summary_line()}")
            log = self.cam_hp_watcher.event_log
            tail = log.format_tail(12) if log is not None else ""
            self.showAlertWithTitle_andText_(
                "Prueba .cam",
                f"{stats.summary_line()}\n\n{self.last_hp_status}\n\n--- log ---\n{tail}",
            )
            return

        self.last_event = "Probar Battle manual"
        if not self._ensure_battle_region():
            self.last_error = "No se pudo probar Battle"
            self.showAlertWithTitle_andText_(
                "No detectado",
                "Abre el panel Battle en el juego con monstruos visibles.",
            )
            return
        debug_log.log("PROBAR Battle...")
        probe = probe_battle_region(self.battle_region)
        debug_log.log(
            f"criaturas={probe.get('criaturas_encontradas', 0)} "
            f"fila={probe.get('fila_mas_cercana')} — {probe.get('mensaje', '')}"
        )
        alert = NSAlert.alloc().init()
        alert.setMessageText_("Prueba Battle")
        alert.setInformativeText_(
            f"Criaturas: {probe.get('criaturas_encontradas', 0)}\n"
            f"Atacara fila: {probe.get('fila_mas_cercana', '—')}\n\n"
            f"{probe.get('mensaje', '')}"
        )
        ok = probe.get("captura_ok") and probe.get("criaturas_encontradas", 0) > 0
        alert.setAlertStyle_(NSAlertStyleInformational if ok else NSAlertStyleWarning)
        alert.runModal()

    def start_(self, _sender) -> None:
        mode_now = self.current_mode()
        if mode_now == MODE_RECORDER:
            if self.mouse_replaying or self.mouse_recording or self.recorder_start_timer is not None:
                return
        elif self.active or self.battle_preparing:
            return

        self.mode = mode_now
        self.last_event = f"Click Iniciar ({self.current_mode_label()})"
        self.last_tick_reason = "Validando requisitos"
        debug_log.log(
            f"START click modo={self.current_mode_label()} intervalo={self.read_interval()} "
            f"conjuro={self.current_mana_text()!r}"
        )

        if not accessibility_granted():
            self.last_error = "Falta Accesibilidad"
            debug_log.log("START bloqueado: falta Accesibilidad")
            open_accessibility_settings()
            self.showAlertWithTitle_andText_("Falta Accesibilidad", "Activa Ramonia en Privacidad > Accesibilidad.")
            return

        if self.current_mode() == MODE_RECORDER:
            if not self.recorded_mouse_events:
                self.last_error = "Sin grabacion"
                self.showAlertWithTitle_andText_(
                    "Sin grabacion",
                    "Primero pulsa Grabar, usa mouse y teclas en el juego, Detener y luego Play.",
                )
                return
            token = self._next_run_token()
            self.active = True
            self.mouse_replaying = True
            self.action_count = 0
            self.last_error = "—"
            self.last_event = "Replay mouse iniciado"
            self.last_tick_reason = f"{len(self.recorded_mouse_events)} eventos — loop hasta Escape"
            debug_log.log(f"mouse replay start eventos={len(self.recorded_mouse_events)} token={token}")
            self.refresh_log()
            self.requestReturnFocus()
            threading.Thread(target=self._run_mouse_replay, args=(token,), daemon=True).start()
            return

        if self.current_mode() == MODE_MANA:
            if not self._ensure_cam_mana():
                self.last_error = "Sin mana en .cam"
                debug_log.log("START mana bloqueado: sin .cam / 0xA0")
                self.showAlertWithTitle_andText_(
                    "Sin datos .cam",
                    "Activa grabacion CAM en el cliente, entra al personaje y vuelve a intentar.",
                )
                return
            self._next_run_token()
            self.interval_ms = self.read_mana_interval()
            self.interval_field.setStringValue_(str(self.interval_ms))
            self.mana_text = self.current_mana_text()
            self.spell_field.setStringValue_(self.mana_text)
            self.min_mana = self.read_min_mana()
            if self.min_mana_field is not None:
                self.min_mana_field.setStringValue_(str(self.min_mana))
            self.last_error = "—"
            self._start_timer(
                f"INICIAR mana conjuro={self.mana_text} minimo={self.min_mana} cada {self.interval_ms}ms"
            )
            self.requestReturnFocus()
            return

        if not screen_capture_granted():
            self.last_error = "Falta permiso de pantalla"
            debug_log.log("START Battle bloqueado: falta Pantalla")
            open_screen_capture_settings()
            self.showAlertWithTitle_andText_("Falta Pantalla", "Activa Ramonia en Privacidad > Grabacion de pantalla.")
            return

        self.selected_index = self.key_popup.indexOfSelectedItem()
        self.interval_ms = self.read_interval()
        self.interval_field.setStringValue_(str(self.interval_ms))
        key_name = KEY_OPTIONS[self.selected_index][0]
        token = self._next_run_token()
        self.last_error = "—"
        self.last_tick_reason = "Preparando Battle en segundo plano"
        self.last_event = "Preparando region Battle"
        self.battle_preparing = True
        self.pending_battle_start_token = token
        self.pending_battle_start_message = f"INICIAR ataque Battle tecla={key_name} cada {self.interval_ms}ms"
        debug_log.log(
            f"START Battle preparando tecla={key_name} intervalo={self.interval_ms} token={token}"
        )
        self.refresh_log()
        self.requestReturnFocus()
        threading.Thread(target=self._prepare_battle_start, args=(token,), daemon=True).start()

    def _halt_macro_activity(self, reason: str = "Macro detenida") -> None:
        if self.active:
            debug_log.log(f"DETENER acciones={self.action_count}")
        elif self.battle_preparing:
            debug_log.log("DETENER preparacion Battle")
        self._next_run_token()
        self.active = False
        self.battle_preparing = False
        self.last_targeted_row = None
        self.last_targeted_at = 0.0
        self.last_event = reason
        self.last_tick_reason = reason
        if self.timer:
            self.timer.invalidate()
            self.timer = None
        if self.recorder_start_timer is not None:
            self.recorder_start_timer.invalidate()
            self.recorder_start_timer = None
        self._close_recording_flash()
        self._stop_mouse_capture_tap()
        self.mouse_recording = False

    def stop_(self, _sender) -> None:
        if self.recorder_start_timer is not None:
            self._cancel_recorder_pending_start("Preparacion cancelada")
            return
        if self.mouse_recording:
            self._finish_mouse_recording("Grabacion lista — pulsa Play")
            return
        if self.mouse_replaying:
            debug_log.log("stop_ ignorado durante replay (usa Escape)")
            return
        self._halt_macro_activity(f"Detenido con {self.action_count} acciones")
        self.refresh_log()

    def logoutGame_(self, _sender) -> None:
        if not accessibility_granted():
            self.last_error = "Falta Accesibilidad"
            open_accessibility_settings()
            self.showAlertWithTitle_andText_(
                "Falta Accesibilidad",
                "Activa Ramonia en Privacidad > Accesibilidad para enviar logout al juego.",
            )
            return

        alert = NSAlert.alloc().init()
        alert.setMessageText_("Logout del juego")
        alert.setInformativeText_(
            "Detiene el macro y envia Ctrl+L al cliente (logout habitual en Tibia/OT).\n"
            "Confirma solo si el juego esta al frente."
        )
        alert.addButtonWithTitle_("Logout")
        alert.addButtonWithTitle_("Cancelar")
        alert.setAlertStyle_(NSAlertStyleWarning)
        if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
            return

        if self.mouse_replaying:
            self._finish_mouse_replay("Replay detenido para logout")
        elif self.active or self.battle_preparing or self.mouse_recording:
            self._halt_macro_activity("Detenido antes de logout")

        self.last_event = "Enviando logout (Ctrl+L)"
        self.last_tick_reason = "Logout al juego"
        debug_log.log("logout Ctrl+L al cliente")
        self.refresh_log()

        def _send_logout() -> None:
            try:
                self.performSelectorOnMainThread_withObject_waitUntilDone_(
                    "returnFocusToTrackedApp:", None, True
                )
                time.sleep(0.2)
                logout_from_game()
                self.last_error = "—"
                self.last_event = "Logout enviado (Ctrl+L)"
                debug_log.log("logout Ctrl+L enviado")
            except Exception as exc:
                self.last_error = f"{exc.__class__.__name__}: {exc}"
                self.last_event = "Error en logout"
                debug_log.log_exception("ERROR logout", exc)
            self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshLog:", None, False)

        threading.Thread(target=_send_logout, daemon=True).start()

    def tick_(self, _timer) -> None:
        if not self.active:
            return

        self.tick_counter += 1
        token = self.run_token

        if self.mode == MODE_MANA:
            if not self.mana_cast_lock.acquire(blocking=False):
                age = time.monotonic() - self.last_action_started_at if self.last_action_started_at else 0.0
                self.busy_skip_count += 1
                self.last_tick_reason = f"Tick saltado: worker ocupado {age:.2f}s"
                if self.busy_skip_count == 1 or self.busy_skip_count % 8 == 0:
                    debug_log.log(
                        f"mana busy age={age:.2f}s skips={self.busy_skip_count} tick={self.tick_counter}"
                    )
                warn_after = max(1.5, (self.interval_ms / 1000.0) * 2.5)
                if age >= warn_after and not self.slow_worker_warned:
                    self.slow_worker_warned = True
                    self.last_error = f"Worker lento ({age:.2f}s)"
                    debug_log.log(f"ADVERTENCIA mana worker lento age={age:.2f}s conjuro={self.mana_text}")
                    self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)
                return
            self.busy_skip_count = 0
            self.slow_worker_warned = False
            self.last_tick_reason = f"Worker lanzado tick={self.tick_counter}"
            threading.Thread(target=self._cast_mana_spell, args=(token,), daemon=True).start()
            return

        if not self.battle_tick_lock.acquire(blocking=False):
            age = time.monotonic() - self.last_action_started_at if self.last_action_started_at else 0.0
            self.busy_skip_count += 1
            self.last_tick_reason = f"Tick Battle saltado: worker ocupado {age:.2f}s"
            if self.busy_skip_count == 1 or self.busy_skip_count % 8 == 0:
                debug_log.log(
                    f"battle busy age={age:.2f}s skips={self.busy_skip_count} tick={self.tick_counter}"
                )
            return

        self.busy_skip_count = 0
        self.last_tick_reason = f"Battle worker lanzado tick={self.tick_counter}"
        threading.Thread(target=self._run_battle_tick, args=(token,), daemon=True).start()

    def _cast_mana_spell(self, token: int) -> None:
        try:
            if not self._is_token_current(token):
                return
            spell = self.mana_text
            min_mana = self.min_mana
            self.last_action_started_at = time.monotonic()
            self.last_event = "Leyendo mana"
            debug_log.log(f"mana start conjuro={spell} min={min_mana} tick={self.tick_counter}")
            self._refresh_cam_stats(force=True)
            mana, mana_source = self._read_mana_for_cast()
            self.last_visible_mana = mana
            self.last_visible_mana_at = time.monotonic()
            if mana is None:
                self.last_action_finished_at = time.monotonic()
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
                self.last_tick_reason = "Sin mana en .cam"
                self.last_event = "No se pudo leer mana"
                self.last_error = "Activa grabacion CAM en el cliente"
                debug_log.log(f"mana skip no-read duracion={self.last_action_ms}ms")
                return
            if mana < min_mana:
                self.last_action_finished_at = time.monotonic()
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
                self.last_tick_reason = f"Mana insuficiente: {mana} < {min_mana}"
                self.last_event = f"Esperando mana {min_mana}"
                self.last_error = f"Mana actual {mana}"
                debug_log.log(f"mana skip actual={mana} minimo={min_mana} duracion={self.last_action_ms}ms")
                return

            self.last_event = f"Enviando conjuro {spell} con mana {mana} ({mana_source})"
            cast_spell(spell)
            if not self._is_token_current(token):
                return
            self.last_action_finished_at = time.monotonic()
            self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
            self.action_count += 1
            self.last_tick_reason = f"Conjuro enviado mana {mana} via {mana_source} ({self.last_action_ms} ms)"
            self.last_event = f"Mana {spell} OK ({mana}, {mana_source})"
            self.last_error = "—"
            debug_log.log(
                f"mana ok conjuro={spell} mana={mana} duracion={self.last_action_ms}ms total={self.action_count}"
            )
        except Exception as exc:
            self.last_action_finished_at = time.monotonic()
            if self.last_action_started_at:
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
            self.last_tick_reason = "Error en worker mana"
            self.last_event = "Fallo enviando conjuro"
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            debug_log.log_exception("ERROR mana", exc)
        finally:
            self.mana_cast_lock.release()
            self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)

    def _prepare_battle_start(self, token: int) -> None:
        try:
            if not self._is_token_current(token):
                return
            self.last_action_started_at = time.monotonic()
            self.last_event = "Detectando region Battle"
            debug_log.log(f"battle prepare start token={token}")
            if not self._ensure_battle_region():
                if not self._is_token_current(token):
                    return
                self.last_action_finished_at = time.monotonic()
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
                self.last_error = "No se encontro Battle"
                self.last_tick_reason = "Preparacion Battle fallida"
                self.last_event = "No se encontro lista Battle"
                debug_log.log(f"battle prepare fail no-region duracion={self.last_action_ms}ms")
                return

            if not self._is_token_current(token):
                return
            probe = probe_battle_region(self.battle_region)
            self.last_action_finished_at = time.monotonic()
            self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
            msg = str(probe.get("mensaje", ""))
            if "NO parece la lista Battle" in msg:
                self.last_error = "Region Battle incorrecta"
                self.last_tick_reason = "Preparacion Battle invalida"
                self.last_event = "Battle capturado pero no valido"
                debug_log.log(f"battle prepare fail invalid duracion={self.last_action_ms}ms")
                return

            self.last_error = "—"
            self.last_tick_reason = f"Battle listo ({self.last_action_ms} ms)"
            self.last_event = "Battle preparado"
            debug_log.log(
                f"battle prepare ok duracion={self.last_action_ms}ms criaturas={probe.get('criaturas_encontradas', 0)}"
            )
            self.performSelectorOnMainThread_withObject_waitUntilDone_("finishBattleStart:", None, False)
            return
        except Exception as exc:
            self.last_action_finished_at = time.monotonic()
            if self.last_action_started_at:
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            self.last_tick_reason = "Error preparando Battle"
            self.last_event = "Fallo preparando Battle"
            debug_log.log_exception("ERROR battle prepare", exc)
        finally:
            if self._is_token_current(token):
                self.battle_preparing = False
                self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)

    def _run_battle_tick(self, token: int) -> None:
        try:
            if not self._is_token_current(token):
                return
            self.last_action_started_at = time.monotonic()
            self.last_event = "Analizando Battle"
            snap = analyze_battle(self.battle_region)
            if not self._is_token_current(token):
                return
            if snap is None:
                self.last_action_finished_at = time.monotonic()
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
                self.last_tick_reason = "Sin captura Battle"
                self.last_error = "No se pudo capturar Battle"
                debug_log.log(f"battle tick sin-captura duracion={self.last_action_ms}ms")
                return

            row = snap.closest_row
            if row is None and snap.creature_rows:
                row = snap.creature_rows[0]
            if row is None:
                self.last_action_finished_at = time.monotonic()
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
                self.last_tick_reason = "Sin criaturas en Battle"
                self.last_error = "Sin criaturas detectadas"
                debug_log.log(f"battle tick sin-criaturas duracion={self.last_action_ms}ms")
                return

            key_name = KEY_OPTIONS[self.selected_index][0]
            key_code = KEY_OPTIONS[self.selected_index][1]

            already_targeted = snap.targeted_row == row
            recently_clicked = (
                self.last_targeted_row == row and (time.monotonic() - self.last_targeted_at) < 1.2
            )
            if not already_targeted and not recently_clicked:
                point_x, point_y = row_screen_point(self.battle_region, row, snap)
                click_at(point_x, point_y)
                self.last_targeted_row = row
                self.last_targeted_at = time.monotonic()
                self.last_event = f"Seleccion fila {row}"
                debug_log.log(f"seleccion fila {row} en ({int(point_x)},{int(point_y)})")
                time.sleep(0.08)
            elif already_targeted:
                self.last_targeted_row = row
                self.last_targeted_at = time.monotonic()

            if not self._is_token_current(token):
                return
            press_key(key_code)
            self.last_action_finished_at = time.monotonic()
            self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
            self.action_count += 1
            self.last_tick_reason = f"Ataque fila {row} ({self.last_action_ms} ms)"
            self.last_event = f"Tecla {key_name} en fila {row}"
            self.last_error = "—"
            debug_log.log(
                f"ataque fila {row} tecla {key_name} duracion={self.last_action_ms}ms total={self.action_count}"
            )
        except Exception as exc:
            self.last_action_finished_at = time.monotonic()
            if self.last_action_started_at:
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
            self.last_tick_reason = "Error en worker Battle"
            self.last_event = "Fallo worker Battle"
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            debug_log.log_exception("ERROR battle tick", exc)
        finally:
            self.battle_tick_lock.release()
            self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)

    def _view_is_visible(self, view) -> bool:
        if view is None:
            return False
        try:
            return not bool(view.isHidden())
        except Exception:
            return False

    def _resize_scroll_document_(self, scroll, width: float, height: float) -> None:
        if scroll is None:
            return
        try:
            doc = scroll.documentView()
            if doc is None:
                return
            doc.setFrame_(NSMakeRect(0, 0, width, height))
            clip = scroll.contentView()
            if clip is not None:
                scroll.reflectScrolledClipView_(clip)
        except Exception:
            pass

    def relayout_main_panel_(self, view_width: float, view_height: float) -> None:
        if self.ui_panel is None or self._relayout_in_progress:
            return

        w = max(float(WIN_MIN_W), float(view_width))
        panel_h = max(float(LAYOUT_BASE_H), float(view_height))
        size_key = (round(w, 1), round(panel_h, 1))
        if size_key == self._last_layout_size:
            return

        self._relayout_in_progress = True
        try:
            self._relayout_main_panel_impl(w, panel_h)
            self._last_layout_size = size_key
        finally:
            self._relayout_in_progress = False

    def _relayout_main_panel_impl(self, w: float, panel_h: float) -> None:
        extra = panel_h - LAYOUT_BASE_H
        cam_h = CAM_LOG_H + extra * 0.55
        log_h = 100.0 + extra * 0.45
        inner = w - 2 * MARGIN
        self._panel_inner = inner

        self.ui_panel.setFrame_(NSMakeRect(0, 0, w, panel_h))

        y = panel_h - MARGIN

        y -= 36
        if self.title_label:
            self.title_label.setFrame_(NSMakeRect(MARGIN, y, min(220.0, inner - 90.0), 36))
        if self.status_label:
            self.status_label.setFrame_(NSMakeRect(MARGIN + inner - 80, y + 2, 80, 20))

        y -= GAP + 44
        btn_w = (inner - 2 * GAP) / 3
        for index, btn in enumerate((self.start_button, self.stop_button, self.logout_button)):
            if btn is not None:
                btn.setFrame_(NSMakeRect(MARGIN + index * (btn_w + GAP), y, btn_w, 44))

        y -= GAP + 20
        if self.count_label:
            self.count_label.setFrame_(NSMakeRect(MARGIN, y, inner, 20))

        y -= GAP + STATS_CAM_H
        if self.hp_card:
            self.hp_card.setFrame_(NSMakeRect(MARGIN, y, inner, STATS_CAM_H))
        if self.hp_value_label:
            self.hp_value_label.setFrame_(NSMakeRect(14, STATS_CAM_H - 44, inner - 28, 20))
        if self.hp_region_label:
            self.hp_region_label.setFrame_(NSMakeRect(14, STATS_CAM_H - 62, inner - 28, 20))
        if self.hp_status_field:
            self.hp_status_field.setFrame_(NSMakeRect(14, 10, inner - 28, 36))

        y -= GAP + cam_h
        if self.cam_log_card:
            self.cam_log_card.setFrame_(NSMakeRect(MARGIN, y, inner, cam_h))
        if self.clear_cam_log_button:
            self.clear_cam_log_button.setFrame_(NSMakeRect(inner - 88, cam_h - 30, 70, 22))
        if self.cam_protocol_scroll is not None:
            cam_scroll = self.cam_protocol_scroll
            cam_scroll_h = max(48.0, cam_h - 40)
            cam_scroll_w = max(80.0, inner - 28)
            cam_scroll.setFrame_(NSMakeRect(14, 10, cam_scroll_w, cam_scroll_h))
            self._resize_scroll_document_(cam_scroll, cam_scroll_w, max(44.0, cam_h - 44))

        mode_h = 112.0
        y -= GAP + mode_h
        if self.mode_card:
            self.mode_card.setFrame_(NSMakeRect(MARGIN, y, inner, mode_h))
        if self.mode_popup:
            self.mode_popup.setFrame_(NSMakeRect(14, mode_h - 56, min(180.0, inner - 28), 28))
        if self.target_window_popup:
            self.target_window_popup.setFrame_(NSMakeRect(14, 8, inner - 28 - 64, 28))
        if self.refresh_windows_button:
            self.refresh_windows_button.setFrame_(NSMakeRect(inner - 56, 8, 42, 28))

        cfg_h = 88.0
        y -= GAP + cfg_h
        if self.cfg_card:
            self.cfg_card.setFrame_(NSMakeRect(MARGIN, y, inner, cfg_h))
        if self.key_popup:
            self.key_popup.setFrame_(NSMakeRect(14, cfg_h - 58, 120, 28))
        if self.spell_field:
            self.spell_field.setFrame_(NSMakeRect(14, cfg_h - 58, 120, 28))
        if self.interval_field:
            self.interval_field.setFrame_(NSMakeRect(150, cfg_h - 58, 70, 28))
        if self.min_mana_field:
            self.min_mana_field.setFrame_(NSMakeRect(230, cfg_h - 58, 50, 28))
        if self.row_height_field:
            self.row_height_field.setFrame_(NSMakeRect(250, cfg_h - 58, 50, 28))

        bat_h = 154.0
        y -= GAP + bat_h
        if self.battle_card:
            self.battle_card.setFrame_(NSMakeRect(MARGIN, y, inner, bat_h))
        if self.calibration_label:
            self.calibration_label.setFrame_(NSMakeRect(14, bat_h - 42, inner - 28, 20))
        bat_btn_w = max(40.0, (inner - 28 - GAP) / 2)
        if self._view_is_visible(self.detect_button):
            self.detect_button.setFrame_(NSMakeRect(14, 14, bat_btn_w, 32))
        if self._view_is_visible(self.auto_detect_button):
            ay = 50 if self.mode == MODE_MANA else 14
            aw = inner - 28 if self.mode == MODE_MANA else bat_btn_w
            ax = 14 if self.mode == MODE_MANA else 14 + bat_btn_w + GAP
            self.auto_detect_button.setFrame_(NSMakeRect(ax, ay, aw, 32))
        if self._view_is_visible(self.probe_button):
            if self.mode == MODE_MANA:
                self.probe_button.setFrame_(NSMakeRect(14, 14, inner - 28, 32))
            else:
                self.probe_button.setFrame_(NSMakeRect(14 + bat_btn_w + GAP, 14, bat_btn_w, 32))

        y -= GAP + log_h
        if self.log_card:
            self.log_card.setFrame_(NSMakeRect(MARGIN, y, inner, log_h))
        if self.debug_scroll:
            dbg_scroll_h = max(40.0, log_h - 44)
            dbg_scroll_w = max(80.0, inner - 28)
            self.debug_scroll.setFrame_(NSMakeRect(14, 10, dbg_scroll_w, dbg_scroll_h))
            self._resize_scroll_document_(self.debug_scroll, dbg_scroll_w, max(44.0, log_h - 48))

        y -= GAP + 22
        if self.warning_label:
            self.warning_label.setFrame_(NSMakeRect(MARGIN, y, inner, 22))

    def showAlertWithTitle_andText_(self, title: str, text: str) -> None:
        self.last_event = f"Alerta: {title}"
        self.last_tick_reason = text
        debug_log.log(f"BLOQUEADO: {text}")
        if self.window is not None:
            self.window.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)
        alert = NSAlert.alloc().init()
        alert.setMessageText_(title)
        alert.setInformativeText_(text)
        alert.setAlertStyle_(NSAlertStyleWarning)
        alert.runModal()
        self.refresh_log()


class AppDelegate(NSObject):
    def init(self):
        self = objc.super(AppDelegate, self).init()
        if self is None:
            return None
        self.controller = AppController.alloc().init()
        self.window = None
        self.root_scroll = None
        self._resize_debounce_timer = None
        self._pending_layout_w = 0.0
        self._pending_layout_h = 0.0
        self.workspace_center = None
        self.global_key_monitor = None
        self.local_key_monitor = None
        return self

    def applicationDidFinishLaunching_(self, _notification) -> None:
        self._install_workspace_tracking()
        front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        self.controller.rememberExternalApplication_(front)
        self._build_menu()
        self._build_window()
        self.controller.refreshWindowTargets_(None)
        self._install_hotkeys()
        self.controller.ui_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.9, self.controller, "refreshUi:", None, True
        )
        debug_log.clear()
        debug_log.set_ui_callback(self.controller.receiveLogLine_)
        self.controller.refresh_log()
        if not accessibility_granted():
            open_accessibility_settings()
        debug_log.log(f"App iniciada — modo {self.controller.current_mode_label()}")
        AppKit.NSApp.activateIgnoringOtherApps_(True)

    def applicationShouldTerminateAfterLastWindowClosed_(self, _sender) -> bool:
        return False

    def applicationShouldHandleReopen_hasVisibleWindows_(self, _sender, _flag) -> bool:
        self.controller.showWindow_(None)
        return True

    def applicationWillTerminate_(self, _notification) -> None:
        if self._resize_debounce_timer is not None:
            self._resize_debounce_timer.invalidate()
            self._resize_debounce_timer = None
        if self.window is not None:
            self.window.setDelegate_(None)
        if self.controller.ui_timer is not None:
            self.controller.ui_timer.invalidate()
            self.controller.ui_timer = None
        if self.workspace_center is not None:
            self.workspace_center.removeObserver_(self)
        if self.global_key_monitor is not None:
            AppKit.NSEvent.removeMonitor_(self.global_key_monitor)
            self.global_key_monitor = None
        if self.local_key_monitor is not None:
            AppKit.NSEvent.removeMonitor_(self.local_key_monitor)
            self.local_key_monitor = None
        self.controller.stop_(None)

    def workspaceDidActivateApplication_(self, notification) -> None:
        info = notification.userInfo()
        if info is None:
            return
        app = info.objectForKey_(AppKit.NSWorkspaceApplicationKey)
        self.controller.rememberExternalApplication_(app)

    def _handle_key_event(self, event) -> bool:
        if bool(event.isARepeat()):
            return False
        key_code = int(event.keyCode())
        if self.controller.mouse_replaying:
            if key_code == RECORDER_SHOW_WINDOW_KEY:
                self.controller.performSelectorOnMainThread_withObject_waitUntilDone_(
                    "showWindow:", None, False
                )
                return True
            if key_code == RECORDER_STOP_LOOP_KEY:
                self.controller.performSelectorOnMainThread_withObject_waitUntilDone_(
                    "stopMouseReplayFromKey:", event, False
                )
                return True
            return False
        if key_code == 100:
            self.controller.performSelectorOnMainThread_withObject_waitUntilDone_(
                "toggleFromHotkey:", None, False
            )
            return True
        if key_code == 101:
            self.controller.performSelectorOnMainThread_withObject_waitUntilDone_(
                "showWindow:", None, False
            )
            return True
        return False

    def _install_workspace_tracking(self) -> None:
        workspace = AppKit.NSWorkspace.sharedWorkspace()
        self.workspace_center = workspace.notificationCenter()
        self.workspace_center.addObserver_selector_name_object_(
            self,
            "workspaceDidActivateApplication:",
            AppKit.NSWorkspaceDidActivateApplicationNotification,
            None,
        )

    def _install_hotkeys(self) -> None:
        self.global_key_monitor = AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
            AppKit.NSEventMaskKeyDown,
            lambda event: self._handle_key_event(event),
        )
        self.local_key_monitor = AppKit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            AppKit.NSEventMaskKeyDown,
            lambda event: None if self._handle_key_event(event) else event,
        )

    def _build_menu(self) -> None:
        bar = NSMenu.alloc().init()
        item = NSMenuItem.alloc().init()
        bar.addItem_(item)
        menu = NSMenu.alloc().init()
        show_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Mostrar", "showWindow:", "r")
        show_item.setTarget_(self.controller)
        menu.addItem_(show_item)
        menu.addItem_(NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Salir", "terminate:", "q"))
        item.setSubmenu_(menu)
        AppKit.NSApp.setMainMenu_(bar)

    def windowDidResize_(self, notification) -> None:
        win = notification.object()
        if win is None or self.controller is None:
            return
        cv = win.contentView()
        if cv is None:
            return
        frame = cv.frame()
        w = frame.size.width
        h = frame.size.height
        if self.root_scroll is not None:
            self.root_scroll.setFrame_(NSMakeRect(0, 0, w, h))
        self._pending_layout_w = float(w)
        self._pending_layout_h = float(h)
        if self._resize_debounce_timer is not None:
            self._resize_debounce_timer.invalidate()
            self._resize_debounce_timer = None
        self._resize_debounce_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.12,
            self,
            "applyDebouncedLayout:",
            None,
            False,
        )

    def applyDebouncedLayout_(self, _sender) -> None:
        self._resize_debounce_timer = None
        if self.controller is None:
            return
        self.controller.relayout_main_panel_(self._pending_layout_w, self._pending_layout_h)

    def _build_window(self) -> None:
        screen = NSScreen.mainScreen().frame()
        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect((screen.size.width - WIN_W) / 2, (screen.size.height - WIN_H) / 2, WIN_W, WIN_H),
            NSWindowStyleMaskTitled
            | NSWindowStyleMaskClosable
            | NSWindowStyleMaskMiniaturizable
            | NSWindowStyleMaskResizable,
            NSBackingStoreBuffered,
            False,
        )
        self.window.setTitle_("Ramonia — Battle")
        self.window.setMinSize_((WIN_MIN_W, WIN_MIN_H))
        self.window.setDelegate_(self)

        cv = self.window.contentView()
        scroll = NSScrollView.alloc().initWithFrame_(cv.bounds())
        scroll.setHasVerticalScroller_(True)
        scroll.setHasHorizontalScroller_(False)
        scroll.setAutohidesScrollers_(True)
        scroll.setBorderType_(NSBezelBorder)
        scroll.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        cv.addSubview_(scroll)
        self.root_scroll = scroll

        panel = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, WIN_W, WIN_H))
        scroll.setDocumentView_(panel)

        content = panel
        ctrl = self.controller
        ctrl.window = self.window
        ctrl.ui_panel = panel
        ctrl.ui_scroll = scroll
        y = WIN_H - MARGIN

        y -= 36
        title = label("Entrenador de mana", MARGIN, y, 220, size=20, bold=True)
        ctrl.title_label = title
        content.addSubview_(title)
        st = label("PAUSADO", MARGIN + INNER - 80, y + 2, 80, size=13, bold=True)
        st.setAlignment_(NSTextAlignmentCenter)
        ctrl.status_label = st
        content.addSubview_(st)

        y -= GAP + 44
        btn_w = (INNER - 2 * GAP) / 3
        start = NSButton.alloc().initWithFrame_(NSMakeRect(MARGIN, y, btn_w, 44))
        start.setTitle_("Iniciar")
        start.setBezelStyle_(NSBezelStyleRounded)
        start.setFont_(NSFont.boldSystemFontOfSize_(15))
        start.setBezelColor_(NSColor.systemGreenColor())
        start.setTarget_(ctrl)
        start.setAction_("start:")
        ctrl.start_button = start
        content.addSubview_(start)

        stop = NSButton.alloc().initWithFrame_(NSMakeRect(MARGIN + btn_w + GAP, y, btn_w, 44))
        stop.setTitle_("Detener")
        stop.setBezelStyle_(NSBezelStyleRounded)
        stop.setFont_(NSFont.boldSystemFontOfSize_(15))
        stop.setBezelColor_(NSColor.systemRedColor())
        stop.setTarget_(ctrl)
        stop.setAction_("stop:")
        ctrl.stop_button = stop
        content.addSubview_(stop)

        logout_btn = NSButton.alloc().initWithFrame_(NSMakeRect(MARGIN + 2 * (btn_w + GAP), y, btn_w, 44))
        logout_btn.setTitle_("Logout")
        logout_btn.setBezelStyle_(NSBezelStyleRounded)
        logout_btn.setFont_(NSFont.boldSystemFontOfSize_(14))
        logout_btn.setBezelColor_(NSColor.systemOrangeColor())
        logout_btn.setTarget_(ctrl)
        logout_btn.setAction_("logoutGame:")
        ctrl.logout_button = logout_btn
        content.addSubview_(logout_btn)

        y -= GAP + 20
        cnt = label("Lanzamientos: 0", MARGIN, y, INNER, size=14)
        ctrl.count_label = cnt
        content.addSubview_(cnt)

        y -= GAP + STATS_CAM_H
        hp_card = card(content, MARGIN, y, INNER, STATS_CAM_H)
        ctrl.hp_card = hp_card
        hp_card.addSubview_(label("Stats en vivo (.cam)", 14, STATS_CAM_H - 24, 160, size=12, secondary=True))
        hp_val = label("HP — · Mana —", 14, STATS_CAM_H - 44, INNER - 28, size=12, bold=True)
        ctrl.hp_value_label = hp_val
        hp_card.addSubview_(hp_val)
        hp_zone = label("Nv — · Exp — · Soul —", 14, STATS_CAM_H - 62, INNER - 28, size=10, secondary=True)
        ctrl.hp_region_label = hp_zone
        hp_card.addSubview_(hp_zone)
        hp_status = NSTextField.alloc().initWithFrame_(NSMakeRect(14, 10, INNER - 28, 36))
        hp_status.setEditable_(False)
        hp_status.setSelectable_(True)
        hp_status.setBezeled_(True)
        hp_status.setDrawsBackground_(True)
        hp_status.setFont_(NSFont.monospacedSystemFontOfSize_weight_(10, 0.0))
        hp_status.setStringValue_("Activa grabacion CAM en el cliente Ramonia.")
        ctrl.hp_status_field = hp_status
        hp_card.addSubview_(hp_status)

        y -= GAP + CAM_LOG_H
        cam_log_card = card(content, MARGIN, y, INNER, CAM_LOG_H)
        ctrl.cam_log_card = cam_log_card
        cam_log_card.addSubview_(
            label("Log protocolo (.cam)", 14, CAM_LOG_H - 24, 160, size=12, secondary=True)
        )
        clear_log_btn = NSButton.alloc().initWithFrame_(NSMakeRect(INNER - 88, CAM_LOG_H - 30, 70, 22))
        clear_log_btn.setTitle_("Limpiar")
        clear_log_btn.setBezelStyle_(NSBezelStyleRounded)
        clear_log_btn.setFont_(NSFont.systemFontOfSize_(11))
        clear_log_btn.setTarget_(ctrl)
        clear_log_btn.setAction_("clearCamLog:")
        cam_log_card.addSubview_(clear_log_btn)
        ctrl.clear_cam_log_button = clear_log_btn
        cam_scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(14, 10, INNER - 28, CAM_LOG_H - 40))
        cam_scroll.setHasVerticalScroller_(True)
        cam_scroll.setBorderType_(NSBezelBorder)
        cam_log_view = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, INNER - 28, CAM_LOG_H - 44))
        cam_log_view.setEditable_(False)
        cam_log_view.setSelectable_(True)
        cam_log_view.setFont_(NSFont.monospacedSystemFontOfSize_weight_(10, 0.0))
        cam_scroll.setDocumentView_(cam_log_view)
        cam_log_card.addSubview_(cam_scroll)
        ctrl.cam_protocol_scroll = cam_scroll
        ctrl.cam_log_view = cam_log_view

        mode_h = 112
        y -= GAP + mode_h
        mode_card = card(content, MARGIN, y, INNER, mode_h)
        ctrl.mode_card = mode_card
        mode_card.addSubview_(label("Modo", 14, mode_h - 28, 80, size=12, secondary=True))
        mp = NSPopUpButton.alloc().initWithFrame_(NSMakeRect(14, mode_h - 56, 180, 28))
        for mode_label, _mode_value in MODE_OPTIONS:
            mp.addItemWithTitle_(mode_label)
        mp.selectItemAtIndex_(0)
        mp.setTarget_(ctrl)
        mp.setAction_("modeChanged:")
        ctrl.mode_popup = mp
        mode_card.addSubview_(mp)

        mode_card.addSubview_(label("Ventana juego", 14, 34, 120, size=12, secondary=True))
        tw = NSPopUpButton.alloc().initWithFrame_(NSMakeRect(14, 8, INNER - 28 - 64, 28))
        tw.addItemWithTitle_("Foco actual")
        tw.setTarget_(ctrl)
        tw.setAction_("targetWindowChanged:")
        ctrl.target_window_popup = tw
        mode_card.addSubview_(tw)

        refresh_targets = NSButton.alloc().initWithFrame_(NSMakeRect(INNER - 56, 8, 42, 28))
        refresh_targets.setTitle_("Act")
        refresh_targets.setBezelStyle_(NSBezelStyleRounded)
        refresh_targets.setTarget_(ctrl)
        refresh_targets.setAction_("refreshWindowTargets:")
        ctrl.refresh_windows_button = refresh_targets
        mode_card.addSubview_(refresh_targets)

        cfg_h = 88
        y -= GAP + cfg_h
        cfg = card(content, MARGIN, y, INNER, cfg_h)
        ctrl.cfg_card = cfg
        key_label = label("Tecla ataque", 14, cfg_h - 30, 100, secondary=True)
        ctrl.key_label = key_label
        cfg.addSubview_(key_label)
        kp = NSPopUpButton.alloc().initWithFrame_(NSMakeRect(14, cfg_h - 58, 120, 28))
        for name, _ in KEY_OPTIONS:
            kp.addItemWithTitle_(name)
        ctrl.key_popup = kp
        cfg.addSubview_(kp)

        spell_label = label("Conjuro", 14, cfg_h - 30, 100, secondary=True)
        ctrl.spell_label = spell_label
        cfg.addSubview_(spell_label)
        spell = field(14, cfg_h - 58, 120, DEFAULT_MANA_TEXT)
        ctrl.spell_field = spell
        cfg.addSubview_(spell)

        interval_label = label("Intervalo (ms)", 150, cfg_h - 30, 100, secondary=True)
        ctrl.interval_label = interval_label
        cfg.addSubview_(interval_label)
        iv = field(150, cfg_h - 58, 70, str(DEFAULT_MANA_INTERVAL_MS))
        ctrl.interval_field = iv
        cfg.addSubview_(iv)

        min_mana_label = label("Mana min", 230, cfg_h - 30, 70, secondary=True)
        ctrl.min_mana_label = min_mana_label
        cfg.addSubview_(min_mana_label)
        min_mana_field = field(230, cfg_h - 58, 50, str(DEFAULT_MANA_THRESHOLD))
        ctrl.min_mana_field = min_mana_field
        cfg.addSubview_(min_mana_field)

        row_label = label("Fila (px)", 250, cfg_h - 30, 70, secondary=True)
        ctrl.row_height_label = row_label
        cfg.addSubview_(row_label)
        rh = field(250, cfg_h - 58, 50, str(ctrl.battle_region.row_height))
        ctrl.row_height_field = rh
        cfg.addSubview_(rh)

        bat_h = 154
        y -= GAP + bat_h
        bat = card(content, MARGIN, y, INNER, bat_h)
        ctrl.battle_card = bat
        battle_label = label("Entrenamiento", 14, bat_h - 22, 140, size=12, secondary=True)
        ctrl.battle_section_label = battle_label
        bat.addSubview_(battle_label)
        r = ctrl.battle_region
        cal = label(f"{r.width}x{r.height} @ {r.x},{r.y}", 14, bat_h - 42, INNER - 28, size=11, secondary=True)
        ctrl.calibration_label = cal
        bat.addSubview_(cal)

        btn_w = (INNER - 28 - GAP) / 2
        top_y = 50
        bottom_y = 14

        detect_button = NSButton.alloc().initWithFrame_(NSMakeRect(14, top_y, btn_w, 32))
        detect_button.setTitle_("Detectar")
        detect_button.setBezelStyle_(NSBezelStyleRounded)
        detect_button.setTarget_(ctrl)
        detect_button.setAction_("detect:")
        bat.addSubview_(detect_button)
        ctrl.detect_button = detect_button

        auto_button = NSButton.alloc().initWithFrame_(NSMakeRect(14 + btn_w + GAP, top_y, btn_w, 32))
        auto_button.setTitle_("Auto detectar")
        auto_button.setBezelStyle_(NSBezelStyleRounded)
        auto_button.setTarget_(ctrl)
        auto_button.setAction_("autoDetectMana:")
        bat.addSubview_(auto_button)
        ctrl.auto_detect_button = auto_button

        probe_button = NSButton.alloc().initWithFrame_(NSMakeRect(14, bottom_y, INNER - 28, 32))
        probe_button.setTitle_("Probar")
        probe_button.setBezelStyle_(NSBezelStyleRounded)
        probe_button.setTarget_(ctrl)
        probe_button.setAction_("probe:")
        bat.addSubview_(probe_button)
        ctrl.probe_button = probe_button

        log_h = 100
        y -= GAP + log_h
        log_card = card(content, MARGIN, y, INNER, log_h)
        ctrl.log_card = log_card
        button_specs = [
            ("Accesibilidad", "requestAccessibility:", 14, 100),
            ("Pantalla", "requestScreenCapture:", 122, 82),
            ("Copiar logs", "copyLogs:", 212, 110),
        ]
        for title, act, bx, bw in button_specs:
            b = NSButton.alloc().initWithFrame_(NSMakeRect(bx, log_h - 32, bw, 24))
            b.setTitle_(title)
            b.setBezelStyle_(NSBezelStyleRounded)
            b.setFont_(NSFont.systemFontOfSize_(11))
            b.setTarget_(ctrl)
            b.setAction_(act)
            log_card.addSubview_(b)
            if title == "Pantalla":
                ctrl.screen_button = b
            elif title == "Copiar logs":
                ctrl.copy_logs_button = b

        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(14, 10, INNER - 28, log_h - 44))
        scroll.setHasVerticalScroller_(True)
        scroll.setBorderType_(NSBezelBorder)
        log_view = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, INNER - 28, log_h - 48))
        log_view.setEditable_(False)
        log_view.setSelectable_(True)
        log_view.setFont_(NSFont.monospacedSystemFontOfSize_weight_(11, 0.0))
        scroll.setDocumentView_(log_view)
        log_card.addSubview_(scroll)
        ctrl.debug_scroll = scroll
        ctrl.log_view = log_view

        y -= GAP + 22
        warn = label("Faltan permisos", MARGIN, y, INNER, size=11)
        warn.setTextColor_(NSColor.systemOrangeColor())
        ctrl.warning_label = warn
        content.addSubview_(warn)

        cv_frame = cv.frame()
        ctrl.relayout_main_panel_(cv_frame.size.width, cv_frame.size.height)

        self.window.makeKeyAndOrderFront_(None)
        ctrl.update_ui()
        ctrl._refresh_cam_stats(force=True)
        ctrl._update_cam_protocol_log()


objc.registerMetaDataForSelector(b"NSObject", b"init", {"retval": {"type": b"^{NSObject=}"}})


def main() -> int:
    app = AppKit.NSApplication.sharedApplication()
    AppKit.NSApp.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    AppKit.NSApp.setDelegate_(AppDelegate.alloc().init())
    AppKit.NSApp.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
