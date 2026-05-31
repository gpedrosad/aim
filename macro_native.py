#!/usr/bin/env python3
"""Macro nativo Ramonia: mana (.cam), hotkeys y grabador de mouse."""

from __future__ import annotations

import platform
import subprocess
import sys
import threading
import time
import os
from datetime import datetime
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
    NSButtonTypeSwitch,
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
    NSSegmentedControl,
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
from battle_auto_attack import (
    calibrate_battle_offset_from_mouse,
    calibrate_map_center_from_mouse,
    format_auto_attack_report,
    has_attackable_targets,
    perform_auto_attack,
    pick_nearest_creature_with_id,
)
from battle_vision import screen_capture_granted
from cam_study import CamStudyRecorder
from cam_walk import (
    HOLD_CONFIRM_TIMEOUT_S,
    HOLD_MIN_STEP_S,
    HOLD_POLL_S,
    STUDY_WALK_3R3L,
    run_walk_sequence,
)
from cam_player_guard import (
    evaluate_cam_creature_lines,
    evaluate_guard_packet,
    evaluate_player_appearance,
    evaluate_player_guard,
)
from cam_auto_heal import (
    DEFAULT_HEAL_DELAY_MS,
    DEFAULT_MIN_HP_PERCENT,
    HEAL_SPELL_OPTIONS,
    SPELL_EXURA,
    evaluate_auto_heal,
    normalize_heal_spell,
)
from client_cam_hp import CamHpWatcher
from macro_config import (
    ATTACK_MODE_AUTO,
    ATTACK_MODE_BATTLE,
    ATTACK_MODE_HOTKEY,
    ATTACK_MODE_INJECT,
    ATTACK_MODE_MAP_TILE,
    ATTACK_MODE_RUNE,
    ATTACK_MODE_OPTIONS,
    ATTACK_MODES,
    AutoAttackSettings,
    HpReading,
    TargetWindow,
    load_auto_attack_settings,
    load_auto_heal_settings,
    load_player_guard_settings,
    load_target_window,
    list_target_windows,
    refresh_target_window_geometry,
    save_auto_attack_settings,
    save_auto_heal_settings,
    save_player_guard_settings,
    save_target_window,
)
from input_sim import (
    FUNCTION_KEY_OPTIONS,
    KEY_OPTIONS,
    MouseCaptureTap,
    accessibility_granted,
    cast_spell,
    logout_from_game,
    logout_from_game_global,
    mouse_kind_to_button,
    open_accessibility_settings,
    open_screen_capture_settings,
    post_key_event,
    post_mouse_event,
    press_arrow,
    press_key,
)

RECORDER_SHOW_WINDOW_KEY = 101  # F9
RECORDER_STOP_LOOP_KEY = 53  # Escape (kVK_Escape)
RECORDER_SKIP_KEY_CODES = {RECORDER_STOP_LOOP_KEY, RECORDER_SHOW_WINDOW_KEY}

WIN_W, WIN_H = 620, 900
WIN_MIN_W, WIN_MIN_H = 540, 680
LAYOUT_BASE_H = 998
STATS_CAM_H = 126
CAM_LOG_H = 190
MODE_TABS_H = 36
MODE_HINT_H = 32
TARGET_CARD_H = 68
CFG_CARD_H = 96
MODE_SECTION_H = 148
FOOTER_H = 36
CAM_EVENTS_WIN_W = 920
CAM_EVENTS_WIN_H = 760
PLAYERS_WIN_W = 520
PLAYERS_WIN_H = 480
DEBUG_WIN_W = 540
DEBUG_WIN_H = 520
GENERAL_LOG_WIN_W = 760
GENERAL_LOG_WIN_H = 620
AIM_APP_NAME = "Ramonia AIM"
AIM_APP_BUNDLE = f"{AIM_APP_NAME}.app"
AIM_SCRIPT_NAME = "aim_standalone.py"
# Ventana "Jugadores y posición": poll del .cam cada PLAYERS_LIVE_INTERVAL s (force=True).
# El resto de la app usa CAM_STATS_POLL_INTERVAL (1 s) salvo que Jugadores esté abierta.
# Ver macro/docs/CAM_PROTOCOLO_JUGADORES.md § "Actualización en vivo".
PLAYERS_LIVE_INTERVAL = 0.25
CAM_STATS_POLL_INTERVAL = 1.0
# Con logout-jugador activo, poll igual de rápido que ventana Jugadores.
PLAYER_GUARD_POLL_INTERVAL = PLAYERS_LIVE_INTERVAL
MARGIN = 20
INNER = WIN_W - 2 * MARGIN
GAP = 10
MODE_TAB_LABELS = ["Mana", "Curación", "Runa", "Teclas", "Grabar"]
MODE_MANA = "mana"
MODE_HEALING = "healing"
MODE_RUNE = "rune"
MODE_RECORDER = "recorder"
MODE_HOTKEYS = "hotkeys"
MODE_OPTIONS = [
    ("Mana con utevo lux", MODE_MANA),
    ("Curación (.cam)", MODE_HEALING),
    ("Runa (.cam)", MODE_RUNE),
    ("Teclas rápidas", MODE_HOTKEYS),
    ("Grabador de mouse", MODE_RECORDER),
]
MODE_HINTS = {
    MODE_MANA: "Lanza el conjuro cuando el mana del .cam supera el mínimo configurado. Requiere una Ventana del juego fijada y no usa foco actual.",
    MODE_HEALING: "Se cura sola cuando el HP del .cam baja del umbral. Requiere una Ventana del juego fijada para no escribir fuera del juego.",
    MODE_RUNE: "Hace adori blank al llegar a 60 de mana y luego lanza tu spell cuando alcanza la mana requerida. Requiere una Ventana del juego fijada y no usa foco actual.",
    MODE_HOTKEYS: "Usa los botones F1-F12 para enviar teclas al juego sin iniciar el macro. Requiere una Ventana del juego fijada.",
    MODE_RECORDER: "Graba clics y teclas y luego repítelos en bucle. Escape detiene el replay.",
}
DEFAULT_MANA_TEXT = "utevo lux"
DEFAULT_MANA_THRESHOLD = 20
DEFAULT_MANA_INTERVAL_MS = 3000
RUNE_BLANK_SPELL = "adori blank"
RUNE_BLANK_MANA = 60
DEFAULT_RUNE_TEXT = ""
DEFAULT_RUNE_MANA = 120
MIN_AUTO_ATTACK_COOLDOWN_MS = 400


def ns_object_alive(obj) -> bool:
    """True si el wrapper PyObjC sigue apuntando a un objeto Objective-C valido."""
    if obj is None:
        return False
    try:
        return bool(obj.respondsToSelector_("description"))
    except Exception:
        return False


def window_is_visible(win) -> bool:
    if not ns_object_alive(win):
        return False
    try:
        return bool(win.isVisible())
    except Exception:
        return False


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


class HoldWalkButton(NSButton):
    """Botón hold: inicia al presionar; el fin lo detecta un monitor global de mouse up."""

    def mouseDown_(self, event) -> None:
        if not self.isEnabled():
            return
        target = self.target()
        if target is not None:
            target.camWalkPressed_(self)

    def mouseUp_(self, event) -> None:
        # Ignorar: al activar el juego macOS suele enviar mouseUp espurio al botón.
        objc.super(HoldWalkButton, self).mouseUp_(event)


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
        self.rune_text = DEFAULT_RUNE_TEXT
        self.rune_mana = DEFAULT_RUNE_MANA
        self.rune_waiting_spell = False
        self.rune_blank_count = 0
        self.rune_spell_count = 0
        self.timer = None
        self.last_hp_reading = HpReading()
        self.last_hp_cam_at = 0.0
        self.last_hp_status = ""
        self.last_hp_cam_path = ""
        self.cam_is_live = False
        self.cam_stale_seconds = 0.0
        self.cam_hp_watcher = CamHpWatcher()
        self.cam_hp_watcher.set_on_guard_signal(self._on_cam_guard_signal)
        self.cam_study = CamStudyRecorder()
        self.cam_stats_lock = threading.Lock()
        self.target_window = load_target_window()
        self.target_windows: list[TargetWindow] = []
        self.auto_attack_settings = load_auto_attack_settings()
        self.auto_attack_settings.enabled = False
        self.auto_attack_enabled = False
        self.auto_attack_timer = None
        self.auto_attack_lock = threading.Lock()
        self.auto_attack_count = 0
        self.last_auto_attack_at = 0.0
        self.auto_attack_button = None
        self.player_guard_settings = load_player_guard_settings()
        self.player_guard_button = None
        self.player_guard_lock = threading.Lock()
        self.last_player_guard_logout_at = 0.0
        self.player_guard_baseline_keys: set[str] = set()
        self.auto_heal_settings = load_auto_heal_settings()
        self.auto_heal_button = None
        self.heal_spell_popup = None
        self.heal_min_hp_label = None
        self.heal_min_hp_field = None
        self.heal_delay_label = None
        self.heal_cast_lock = threading.Lock()
        self.last_auto_heal_at = 0.0
        self.auto_heal_count = 0
        self.calibrate_battle_button = None
        self.calibrate_map_button = None
        self.attack_mode_popup = None
        self.probe_auto_attack_button = None
        self.mana_cast_lock = threading.Lock()
        self.run_token = 0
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
        self.cam_stats_timer = None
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
        self.copy_cam_log_button = None
        self.cam_study_play_button = None
        self.cam_study_stop_button = None
        self.cam_walk_button = None
        self.cam_step_left_button = None
        self.cam_step_right_button = None
        self.cam_walk_holding = False
        self.cam_walk_in_progress = False
        self.cam_step_in_progress = False
        self.cam_walk_thread: threading.Thread | None = None
        self.cam_walk_token = 0
        self.cam_walk_loops = 0
        self._return_focus_minimize = True
        self._cam_walk_global_monitor = None
        self._cam_walk_local_monitor = None
        self._cam_walk_pressed_at = 0.0
        self.open_cam_events_button = None
        self.open_players_button = None
        self.players_window = None
        self.players_scroll = None
        self.players_view = None
        self.players_live_timer = None
        self.mode_card = None
        self.cfg_card = None
        self.battle_card = None
        self.hotkeys_card = None
        self.hotkey_buttons: list = []
        self.hotkey_logout_button = None
        self.log_card = None
        self.debug_scroll = None
        self.debug_window = None
        self.general_log_window = None
        self.general_log_scroll = None
        self.general_log_view = None
        self.footer_card = None
        self.mode_segment = None
        self.mode_hint_label = None
        self.perm_acc_badge = None
        self.open_debug_button = None
        self.open_aim_button = None
        self.open_general_log_button = None
        self.footer_acc_button = None
        self.target_card = None
        self.cam_protocol_scroll = None
        self.cam_events_window = None
        self.cam_events_scroll = None
        self.cam_events_view = None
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
        self.hp_pos_label = None
        self.hp_region_label = None
        self.cam_log_view = None

        return self

    def current_mode(self) -> str:
        if self.mode_segment is not None and ns_object_alive(self.mode_segment):
            idx = int(self.mode_segment.selectedSegment())
            if 0 <= idx < len(MODE_OPTIONS):
                return MODE_OPTIONS[idx][1]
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
        if mode == MODE_HEALING:
            return "Curación automática"
        if mode == MODE_RUNE:
            return "Runa automática"
        if mode == MODE_HOTKEYS:
            return "Teclas rápidas"
        return "Grabador de mouse"

    def current_rune_text(self) -> str:
        if self.spell_field is None:
            return self.rune_text
        text = self.spell_field.stringValue().strip()
        return text

    def read_rune_mana(self) -> int:
        if self.min_mana_field is None:
            return self.rune_mana
        raw = self.min_mana_field.stringValue().strip()
        return max(int(raw), 1) if raw.isdigit() else self.rune_mana

    @objc.python_method
    def _sync_mana_settings_from_ui(self) -> None:
        self.mana_text = self.current_mana_text()
        self.min_mana = self.read_min_mana()

    @objc.python_method
    def _apply_mana_settings_to_ui(self) -> None:
        if self.spell_field is not None:
            self.spell_field.setStringValue_(self.mana_text)
        if self.min_mana_field is not None:
            self.min_mana_field.setStringValue_(str(self.min_mana))
        if self.interval_field is not None:
            self.interval_field.setStringValue_(str(max(self.interval_ms, DEFAULT_MANA_INTERVAL_MS)))

    @objc.python_method
    def _sync_rune_settings_from_ui(self) -> None:
        self.rune_text = self.current_rune_text()
        self.rune_mana = self.read_rune_mana()

    @objc.python_method
    def _apply_rune_settings_to_ui(self) -> None:
        if self.spell_field is not None:
            self.spell_field.setStringValue_(self.rune_text)
        if self.min_mana_field is not None:
            self.min_mana_field.setStringValue_(str(self.rune_mana))

    @objc.python_method
    def _rune_summary(self) -> str:
        target = self.current_rune_text() or "—"
        state = "esperando spell" if self.rune_waiting_spell else "esperando adori blank"
        return (
            f"Runa · {RUNE_BLANK_SPELL} @ {RUNE_BLANK_MANA} mana → "
            f"{target} @ {self.read_rune_mana()} mana · {state}"
        )

    @objc.python_method
    def _healing_summary(self) -> str:
        stats = self.cam_hp_watcher.stats
        spell = self.read_heal_spell()
        min_hp = self.read_heal_min_hp_percent()
        delay = self.read_heal_delay_ms()
        state = "ON" if self.auto_heal_settings.enabled else "OFF"
        return (
            f"Auto curación {state} · {spell} · HP < {min_hp}% · delay {delay} ms · "
            f"{stats.hp_label()}"
        )

    def read_heal_spell(self) -> str:
        if self.heal_spell_popup is None:
            return normalize_heal_spell(self.auto_heal_settings.spell)
        idx = self.heal_spell_popup.indexOfSelectedItem()
        if 0 <= idx < len(HEAL_SPELL_OPTIONS):
            return HEAL_SPELL_OPTIONS[idx][1]
        return SPELL_EXURA

    def read_heal_min_hp_percent(self) -> int:
        if self.heal_min_hp_field is None:
            return self.auto_heal_settings.min_hp_percent
        raw = self.heal_min_hp_field.stringValue().strip()
        if raw.isdigit():
            return max(1, min(int(raw), 100))
        return self.auto_heal_settings.min_hp_percent

    def read_heal_delay_ms(self) -> int:
        raw = self.interval_field.stringValue().strip() if self.interval_field is not None else ""
        if raw.isdigit():
            return max(int(raw), 200)
        return max(self.auto_heal_settings.delay_ms, 200)

    @objc.python_method
    def _sync_auto_heal_settings_from_ui(self) -> None:
        self.auto_heal_settings = type(self.auto_heal_settings)(
            enabled=self.auto_heal_settings.enabled,
            spell=self.read_heal_spell(),
            min_hp_percent=self.read_heal_min_hp_percent(),
            delay_ms=self.read_heal_delay_ms(),
        )
        save_auto_heal_settings(self.auto_heal_settings)

    @objc.python_method
    def _apply_auto_heal_settings_to_ui(self) -> None:
        settings = self.auto_heal_settings
        if self.auto_heal_button is not None:
            self.auto_heal_button.setState_(1 if settings.enabled else 0)
        if self.heal_spell_popup is not None:
            spell = normalize_heal_spell(settings.spell)
            idx = next(
                (i for i, (_, value) in enumerate(HEAL_SPELL_OPTIONS) if value == spell),
                0,
            )
            self.heal_spell_popup.selectItemAtIndex_(idx)
        if self.heal_min_hp_field is not None:
            self.heal_min_hp_field.setStringValue_(str(settings.min_hp_percent))
        if self.interval_field is not None and self.current_mode() == MODE_HEALING:
            self.interval_field.setStringValue_(str(settings.delay_ms))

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
        self.last_hp_cam_path = ""
        if Foundation.NSThread.isMainThread():
            self._apply_cam_state_to_ui()
        else:
            self.performSelectorOnMainThread_withObject_waitUntilDone_("applyCamStateToUi:", None, False)

    @objc.python_method
    def _cam_poll_interval(self) -> float:
        """Intervalo de poll del .cam: corto con ventana Jugadores o logout-jugador."""
        if self._players_window_visible():
            return PLAYERS_LIVE_INTERVAL
        if self.player_guard_settings.enabled or self.auto_heal_settings.enabled:
            return PLAYER_GUARD_POLL_INTERVAL
        return CAM_STATS_POLL_INTERVAL

    @objc.python_method
    def _cam_stats_timer_interval(self) -> float:
        if (
            self._players_window_visible()
            or self.player_guard_settings.enabled
            or self.auto_heal_settings.enabled
        ):
            return PLAYER_GUARD_POLL_INTERVAL
        return CAM_STATS_POLL_INTERVAL

    def _refresh_cam_stats(self, force: bool = False) -> None:
        now = time.monotonic()
        poll_interval = self._cam_poll_interval()
        should_poll = force or (now - self.last_hp_cam_at) >= poll_interval

        if should_poll:
            with self.cam_stats_lock:
                check_now = time.monotonic()
                if force or (check_now - self.last_hp_cam_at) >= poll_interval:
                    status = self.cam_hp_watcher.poll()
                    self.last_hp_reading = status.reading
                    self.last_hp_status = status.message
                    self.last_hp_cam_path = status.cam_path
                    self.last_hp_cam_at = check_now
                    self.cam_is_live = status.is_live
                    self.cam_stale_seconds = status.stale_seconds
                    if status.stats.has_mana():
                        self.last_visible_mana = status.stats.mana
                        self.last_visible_mana_at = check_now

        if Foundation.NSThread.isMainThread():
            self._apply_cam_state_to_ui()
        else:
            # AppKit views must only be touched from the main thread.
            self.performSelectorOnMainThread_withObject_waitUntilDone_("applyCamStateToUi:", None, False)

    def applyCamStateToUi_(self, _sender) -> None:
        self._apply_cam_state_to_ui()

    def _apply_cam_state_to_ui(self) -> None:
        with self.cam_stats_lock:
            stats = self.cam_hp_watcher.stats
            message = self.last_hp_status
            cam_path = self.last_hp_cam_path
            if stats.has_hp() or stats.has_mana():
                stale_note = ""
                if not self.cam_is_live and self.cam_stale_seconds >= 8:
                    stale_note = " · CAM desactualizado"
                hp_text = f"HP {stats.hp_label()} · Mana {stats.mana_label()}{stale_note}"
            else:
                hp_text = "HP — · Mana —"
            if cam_path:
                name = Path(cam_path).name
                region_text = (
                    f"{name} · Nv {stats.level_label()} · Exp {stats.experience or '—'} · "
                    f"ML {stats.magic_level or '—'}"
                )
            else:
                region_text = "—"
            log = self.cam_hp_watcher.event_log
            if log is None:
                log_body = "Sin eventos. Activa grabacion CAM en el cliente."
                pos_text = "Posición: —"
            else:
                log_body = log.format_tail(limit=140)
                log_body += f"\n\n— {log.event_count()} eventos en buffer —"
                pos_text = log.visible.format_self_pos_line()
            if self.cam_study.is_recording:
                active = self.cam_study.active
                hint = "● GRABANDO estudio CAM — haz acciones en el juego y pulsa Parar"
                if active is not None:
                    hint += f"\n  desde {Path(active.cam_path).name} @ byte {active.byte_start}"
                log_body = f"{hint}\n\n{log_body}"

        self._apply_cam_stats_labels(hp_text, message, region_text, pos_text)
        self._update_cam_protocol_log(log_body)
        self._update_players_window()

    def _apply_cam_stats_labels(
        self,
        hp_text: str,
        message: str,
        region_text: str,
        pos_text: str = "Posición: —",
    ) -> None:
        if self.hp_value_label is not None and ns_object_alive(self.hp_value_label):
            self.hp_value_label.setStringValue_(hp_text)
        if self.hp_pos_label is not None and ns_object_alive(self.hp_pos_label):
            self.hp_pos_label.setStringValue_(pos_text)
        if self.hp_region_label is not None and ns_object_alive(self.hp_region_label):
            self.hp_region_label.setStringValue_(region_text)
        if self.hp_status_field is not None and ns_object_alive(self.hp_status_field):
            self.hp_status_field.setStringValue_(message)

    @objc.python_method
    def _build_cam_status_lines(self, *, include_internal: bool = True) -> list[str]:
        with self.cam_stats_lock:
            stats = self.cam_hp_watcher.stats
            cam_path = self.cam_hp_watcher.current_cam_path() or self.last_hp_cam_path or "—"
            cam_offset = self.cam_hp_watcher.current_byte_offset()
            packets_seen = self.cam_hp_watcher.current_packets_seen()
            has_stats_tail = self.cam_hp_watcher.current_file_has_stats()
            log = self.cam_hp_watcher.event_log
            event_count = log.event_count() if log is not None else 0

        lines = [
            "Resumen técnico .cam:",
            f"Archivo: {cam_path}",
            f"Offset actual: {cam_offset}",
            f"Live: {'si' if self.cam_is_live else 'no'} · stale_seconds={self.cam_stale_seconds:.1f}",
            f"Tail con 0xA0: {'si' if has_stats_tail else 'no'} · stats vistos={packets_seen}",
            f"Stats: {stats.summary_line()}",
            f"Stats raw: {stats.as_dict()}",
            f"Estado .cam: {self.last_hp_status or '—'}",
            f"Eventos en buffer: {event_count}",
        ]
        if include_internal:
            lines.extend(
                [
                    f"Estado interno: {self._worker_state_label()}",
                    f"Ultimo evento: {self.last_event}",
                    f"Ultimo tick: {self.last_tick_reason}",
                    f"Ultima duracion: {self.last_action_ms} ms",
                    f"Ultimo error: {self.last_error}",
                ]
            )
        return lines

    def _update_cam_protocol_log(self, body: str | None = None) -> None:
        if self.cam_log_view is None or not ns_object_alive(self.cam_log_view):
            return
        if body is None:
            with self.cam_stats_lock:
                log = self.cam_hp_watcher.event_log
                if log is None:
                    body = "Sin eventos. Activa grabacion CAM en el cliente."
                else:
                    body = log.format_tail(limit=140)
                    body += f"\n\n— {log.event_count()} eventos en buffer —"
        self.cam_log_view.setEditable_(True)
        self.cam_log_view.setString_(body)
        end = len(self.cam_log_view.string())
        self.cam_log_view.scrollRangeToVisible_((end, 0))
        self.cam_log_view.setEditable_(False)
        self._update_cam_events_window()

    @objc.python_method
    def _build_cam_events_report(self) -> str:
        with self.cam_stats_lock:
            log = self.cam_hp_watcher.event_log
            cam_report = (
                "Sin eventos aun. Activa CAM y juega para ver trafico del protocolo."
                if log is None
                else log.format_annotated(raw_limit=300, opcode_limit=96)
            )
        lines = self._build_cam_status_lines(include_internal=True)
        lines.extend(["", cam_report])
        return "\n".join(lines)

    @objc.python_method
    def _build_cam_technical_report(self) -> str:
        cam_report = self._build_cam_events_report()
        debug_full = debug_log.read_all().strip()
        lines = self._build_cam_status_lines(include_internal=True)
        lines.extend(["", "debug.log completo:", ""])
        if debug_full:
            lines.append(debug_full)
        else:
            lines.append("[sin eventos todavia]")
        lines.extend(["", "Trafico .cam anotado completo:", "", cam_report])
        return "\n".join(lines)

    @objc.python_method
    def _update_cam_events_window(self) -> None:
        if self.cam_events_view is None or not ns_object_alive(self.cam_events_view):
            return
        body = self._build_cam_events_report()
        self.cam_events_view.setEditable_(True)
        self.cam_events_view.setString_(body)
        end = len(self.cam_events_view.string())
        self.cam_events_view.scrollRangeToVisible_((max(0, end - 1), 0))
        self.cam_events_view.setEditable_(False)

    @objc.python_method
    def _copy_cam_events_to_pasteboard(self) -> None:
        text = self._build_cam_events_report()
        pasteboard = NSPasteboard.generalPasteboard()
        pasteboard.clearContents()
        pasteboard.setString_forType_(text, NSPasteboardTypeString)
        lines = len(text.splitlines()) if text else 0
        self.last_event = "Log protocolo copiado"
        self.last_tick_reason = f"{lines} lineas al portapapeles"
        self.last_error = "—"
        debug_log.log(f"log protocolo copiado lineas={lines}")
        self.refresh_log()

    @objc.python_method
    def _ensure_cam_events_window(self) -> None:
        if self.cam_events_window is not None:
            if ns_object_alive(self.cam_events_window):
                return
            self.cam_events_window = None
            self.cam_events_scroll = None
            self.cam_events_view = None
        screen = NSScreen.mainScreen().frame()
        win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(
                (screen.size.width - CAM_EVENTS_WIN_W) / 2,
                (screen.size.height - CAM_EVENTS_WIN_H) / 2,
                CAM_EVENTS_WIN_W,
                CAM_EVENTS_WIN_H,
            ),
            NSWindowStyleMaskTitled
            | NSWindowStyleMaskClosable
            | NSWindowStyleMaskMiniaturizable
            | NSWindowStyleMaskResizable,
            NSBackingStoreBuffered,
            False,
        )
        win.setTitle_("Ramonia — Eventos .cam")
        win.setMinSize_((680, 460))
        win.setReleasedWhenClosed_(False)

        cv = win.contentView()
        top_bar = NSView.alloc().initWithFrame_(NSMakeRect(0, CAM_EVENTS_WIN_H - 44, CAM_EVENTS_WIN_W, 44))
        top_bar.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewMinYMargin)
        cv.addSubview_(top_bar)

        copy_btn = NSButton.alloc().initWithFrame_(NSMakeRect(CAM_EVENTS_WIN_W - 250, 8, 72, 28))
        copy_btn.setTitle_("Copiar")
        copy_btn.setBezelStyle_(NSBezelStyleRounded)
        copy_btn.setTarget_(self)
        copy_btn.setAction_("copyCamEventsWindow:")
        copy_btn.setAutoresizingMask_(AppKit.NSViewMinXMargin)
        top_bar.addSubview_(copy_btn)

        clear_btn = NSButton.alloc().initWithFrame_(NSMakeRect(CAM_EVENTS_WIN_W - 170, 8, 72, 28))
        clear_btn.setTitle_("Limpiar")
        clear_btn.setBezelStyle_(NSBezelStyleRounded)
        clear_btn.setTarget_(self)
        clear_btn.setAction_("clearCamLog:")
        clear_btn.setAutoresizingMask_(AppKit.NSViewMinXMargin)
        top_bar.addSubview_(clear_btn)

        refresh_btn = NSButton.alloc().initWithFrame_(NSMakeRect(CAM_EVENTS_WIN_W - 90, 8, 72, 28))
        refresh_btn.setTitle_("Refrescar")
        refresh_btn.setBezelStyle_(NSBezelStyleRounded)
        refresh_btn.setTarget_(self)
        refresh_btn.setAction_("refreshCamEventsWindow:")
        refresh_btn.setAutoresizingMask_(AppKit.NSViewMinXMargin)
        top_bar.addSubview_(refresh_btn)

        info = label("Raw completo + comentarios cuando el parser reconoce algo", 16, 12, 430, size=12, secondary=True)
        top_bar.addSubview_(info)

        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(0, 0, CAM_EVENTS_WIN_W, CAM_EVENTS_WIN_H - 44))
        scroll.setHasVerticalScroller_(True)
        scroll.setHasHorizontalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        scroll.setBorderType_(NSBezelBorder)
        scroll.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        cv.addSubview_(scroll)

        text = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, CAM_EVENTS_WIN_W - 32, CAM_EVENTS_WIN_H - 76))
        text.setEditable_(False)
        text.setSelectable_(True)
        text.setRichText_(False)
        text.setImportsGraphics_(False)
        text.setHorizontallyResizable_(True)
        text.setVerticallyResizable_(True)
        text.setFont_(NSFont.monospacedSystemFontOfSize_weight_(11, 0.0))
        scroll.setDocumentView_(text)

        self.cam_events_window = win
        self.cam_events_scroll = scroll
        self.cam_events_view = text
        self._resize_scroll_document(scroll, CAM_EVENTS_WIN_W, CAM_EVENTS_WIN_H - 76)
        self._update_cam_events_window()

    def clearCamLog_(self, _sender) -> None:
        with self.cam_stats_lock:
            log = self.cam_hp_watcher.event_log
            if log is not None:
                log.clear()
            self.cam_hp_watcher.rebootstrap_events()
        self._refresh_cam_stats(force=True)

    def copyCamLog_(self, _sender) -> None:
        self._copy_cam_events_to_pasteboard()

    def copyCamEventsWindow_(self, _sender) -> None:
        self._copy_cam_events_to_pasteboard()

    @objc.python_method
    def _show_cam_events_window(self) -> None:
        self._ensure_cam_events_window()
        self._update_cam_events_window()
        if self.cam_events_window is not None:
            self.cam_events_window.deminiaturize_(None)
            self.cam_events_window.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)

    def showCamEventsWindow_(self, _sender) -> None:
        self._show_cam_events_window()

    def refreshCamEventsWindow_(self, _sender) -> None:
        self._refresh_cam_stats(force=True)
        self._update_cam_events_window()

    @objc.python_method
    def _cam_study_stats_dict(self) -> dict[str, int | None] | None:
        stats = self.cam_hp_watcher.stats
        if not stats.has_hp() and not stats.has_mana():
            return None
        return stats.as_dict()

    @objc.python_method
    def _prompt_cam_study_description(self) -> str | None:
        alert = NSAlert.alloc().init()
        alert.setMessageText_("¿Qué pasó en esta grabación?")
        alert.setInformativeText_(
            "Describe la acción para analizar patrones después.\n"
            "Ej: camine 3 pasos a la derecha y volver"
        )
        input_field = NSTextField.alloc().initWithFrame_(NSMakeRect(0, 0, 420, 24))
        input_field.setPlaceholderString_("Ej: IHR en hotkey F1 sobre personaje")
        alert.setAccessoryView_(input_field)
        alert.addButtonWithTitle_("Guardar")
        alert.addButtonWithTitle_("Seguir grabando")
        alert.setAlertStyle_(NSAlertStyleInformational)
        if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
            return None
        text = input_field.stringValue().strip()
        if not text:
            self._show_alert("Descripción vacía", "Escribí qué hiciste para poder identificar el registro.")
            return None
        return text

    @objc.python_method
    def _show_info_alert(self, title: str, text: str) -> None:
        alert = NSAlert.alloc().init()
        alert.setMessageText_(title)
        alert.setInformativeText_(text)
        alert.setAlertStyle_(NSAlertStyleInformational)
        alert.runModal()

    def startCamStudy_(self, _sender) -> None:
        if self.cam_study.is_recording:
            return
        self._refresh_cam_stats(force=True)
        with self.cam_stats_lock:
            cam_path = self.cam_hp_watcher.current_cam_path()
            byte_offset = self.cam_hp_watcher.current_byte_offset()
            stats = self._cam_study_stats_dict()
        if not cam_path:
            self._show_alert(
                "Sin archivo .cam",
                "Activa la grabación CAM en el cliente y entra al personaje antes de Grabar.",
            )
            return
        try:
            study_id = self.cam_study.start(
                cam_path=cam_path,
                byte_offset=byte_offset,
                stats=stats,
            )
        except Exception as exc:
            self._show_alert("No se pudo iniciar", str(exc))
            return
        self.last_event = "Estudio CAM iniciado"
        self.last_tick_reason = f"{Path(cam_path).name} @ byte {byte_offset}"
        self.last_error = "—"
        debug_log.log(f"cam study start id={study_id} path={cam_path} offset={byte_offset}")
        self._apply_cam_state_to_ui()
        self.update_ui()

    def stopCamStudy_(self, _sender) -> None:
        if not self.cam_study.is_recording:
            return
        description = self._prompt_cam_study_description()
        if description is None:
            return
        self._refresh_cam_stats(force=True)
        with self.cam_stats_lock:
            cam_path = self.cam_hp_watcher.current_cam_path()
            byte_offset = self.cam_hp_watcher.current_byte_offset()
            stats_end = self._cam_study_stats_dict()
        try:
            record = self.cam_study.finish(
                description,
                cam_path=cam_path,
                byte_offset=byte_offset,
                stats_end=stats_end,
            )
        except Exception as exc:
            self._show_alert("No se pudo guardar", str(exc))
            debug_log.log_exception("cam study finish", exc)
            return
        analysis = record.analysis
        use_count = analysis.get("use_item_count", 0)
        line_count = analysis.get("line_count", 0)
        self.last_event = "Estudio CAM guardado"
        self.last_tick_reason = f"{record.description} · {line_count} líneas"
        self.last_error = "—"
        debug_log.log(
            f"cam study saved id={record.study_id} lines={line_count} use_item={use_count} "
            f"path={record.meta_path}"
        )
        self._show_info_alert(
            "Registro guardado",
            f"{record.description}\n\n"
            f"Líneas: {line_count} · use_item: {use_count}\n"
            + (
                "⚠️ No se capturó tráfico nuevo (byte_size=0).\n"
                "El .cam no creció durante la grabación.\n\n"
                if record.byte_size == 0
                else ""
            )
            + f"JSON: {record.meta_path}\n"
            f"Slice: {record.slice_path}",
        )
        self._apply_cam_state_to_ui()
        self.update_ui()

    @objc.python_method
    def _cam_walk_precheck(self) -> bool:
        if not accessibility_granted():
            self.last_error = "Falta Accesibilidad"
            open_accessibility_settings()
            self._show_alert(
                "Falta Accesibilidad",
                "Activa Ramonia en Privacidad > Accesibilidad para enviar flechas al juego.",
            )
            return False
        if self.cam_study.is_recording:
            self._show_alert("Estudio en curso", "Pará el estudio CAM antes de caminar.")
            return False
        if self.active or self.mouse_recording or self.mouse_replaying:
            self._show_alert("Macro ocupado", "Detén el macro o el recorder antes de caminar.")
            return False
        with self.cam_stats_lock:
            if not self.cam_hp_watcher.current_cam_path():
                self._show_alert(
                    "Sin .cam",
                    "Activa grabación CAM en el cliente y entra al personaje.",
                )
                return False
        return True

    def camWalkPressed_(self, _sender) -> None:
        if self.cam_walk_holding:
            return
        if not self._cam_walk_precheck():
            return
        self.cam_walk_holding = True
        self.cam_walk_loops = 0
        self._cam_walk_pressed_at = time.monotonic()
        self.last_event = "Caminata 3→3← (mantener botón)"
        self.last_tick_reason = "Enviando flechas al juego…"
        self.last_error = "—"
        debug_log.log("cam walk hold start pattern=3R3L")
        self._setup_cam_walk_monitors()
        thread = self.cam_walk_thread
        if thread is None or not thread.is_alive():
            self.cam_walk_token += 1
            token = self.cam_walk_token
            self.cam_walk_in_progress = True
            self.cam_walk_thread = threading.Thread(
                target=self._run_cam_walk_hold,
                args=(token,),
                daemon=True,
            )
            self.cam_walk_thread.start()
        self.update_ui()

    def camWalkReleased_(self, _sender) -> None:
        if not self.cam_walk_holding:
            return
        self.cam_walk_holding = False
        self._teardown_cam_walk_monitors()
        self.last_event = "Soltaste 3→3← — deteniendo"
        self.last_tick_reason = f"Vueltas: {self.cam_walk_loops}"
        debug_log.log(f"cam walk hold release loops={self.cam_walk_loops}")
        self.update_ui()

    def stepWalkLeft_(self, _sender) -> None:
        self._begin_single_walk_step("left")

    def stepWalkRight_(self, _sender) -> None:
        self._begin_single_walk_step("right")

    @objc.python_method
    def _begin_single_walk_step(self, direction: str) -> None:
        if self.cam_step_in_progress or self.cam_walk_holding or self.cam_walk_in_progress:
            return
        if not self._cam_walk_precheck():
            return
        if not self.target_window.is_valid():
            self._show_alert("Sin ventana", "Selecciona la ventana del juego.")
            return
        label = "←" if direction == "left" else "→"
        self.cam_step_in_progress = True
        self.last_event = f"Paso {label}"
        self.last_tick_reason = f"Flecha {direction}…"
        debug_log.log(f"cam walk single start {direction}")
        self.refresh_log()
        threading.Thread(
            target=self._run_single_walk_step,
            args=(direction,),
            daemon=True,
        ).start()

    @objc.python_method
    def _run_single_walk_step(self, direction: str) -> None:
        label = "←" if direction == "left" else "→"
        try:
            self._focus_game_for_walk()
            time.sleep(0.12)

            def get_position() -> tuple[int, int, int] | None:
                with self.cam_stats_lock:
                    log = self.cam_hp_watcher.event_log
                    if log is None:
                        return None
                    return log.visible.self_pos

            def refresh_cam() -> None:
                with self.cam_stats_lock:
                    self.cam_hp_watcher.poll()

            result = run_walk_sequence(
                (direction,),
                press_step=self._press_walk_arrow,
                get_position=get_position,
                refresh_cam=refresh_cam,
                step_timeout_s=2.0,
                fallback_step_s=0.35,
                gap_after_step_s=0.02,
                poll_s=HOLD_POLL_S,
                min_step_s=HOLD_MIN_STEP_S,
            )
            if result.ok:
                self.last_event = f"Paso {label} OK"
                self.last_tick_reason = result.message
            else:
                self.last_event = f"Paso {label}: {result.message}"
                self.last_tick_reason = result.message
            debug_log.log(f"cam walk single {direction}: {result.message}")
        except Exception as exc:
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            self.last_event = f"Error paso {label}"
            debug_log.log_exception("ERROR cam walk single", exc)
        finally:
            self.cam_step_in_progress = False
            self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)

    @objc.python_method
    def _setup_cam_walk_monitors(self) -> None:
        self._teardown_cam_walk_monitors()
        mask = AppKit.NSEventMaskLeftMouseUp
        ignore_until = self._cam_walk_pressed_at + 0.2

        def global_handler(_event) -> None:
            if not self.cam_walk_holding:
                return
            if time.monotonic() < ignore_until:
                return
            self.performSelectorOnMainThread_withObject_waitUntilDone_(
                "camWalkReleased:", None, False
            )

        global_monitor = AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
            mask, global_handler
        )
        if global_monitor is not None:
            self._cam_walk_global_monitor = global_monitor
        else:
            debug_log.log("cam walk: sin monitor global (¿Accesibilidad?)")

    @objc.python_method
    def _teardown_cam_walk_monitors(self) -> None:
        if self._cam_walk_global_monitor is not None:
            AppKit.NSEvent.removeMonitor_(self._cam_walk_global_monitor)
            self._cam_walk_global_monitor = None
        if self._cam_walk_local_monitor is not None:
            AppKit.NSEvent.removeMonitor_(self._cam_walk_local_monitor)
            self._cam_walk_local_monitor = None

    @objc.python_method
    def _frontmost_app_pid(self) -> int | None:
        front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if front is None:
            return None
        return int(front.processIdentifier())

    @objc.python_method
    def _prepare_game_for_auto_attack(self) -> bool:
        """True si el juego quedó al frente y es seguro enviar input."""
        if not self.target_window.is_valid():
            return False
        if self.target_window.is_frontmost():
            return True
        front_pid = self._frontmost_app_pid()
        macro_pid = os.getpid()
        if front_pid is not None and front_pid not in (macro_pid, self.target_window.pid):
            return False
        self._focus_game_without_minimize()
        time.sleep(0.15)
        return self.target_window.is_frontmost()

    @objc.python_method
    def _focus_game_without_minimize(self) -> bool:
        """Activa el juego sin minimizar el macro. Devuelve True si quedó al frente."""
        self._return_focus_minimize = False
        try:
            self.performSelectorOnMainThread_withObject_waitUntilDone_(
                "returnFocusToTrackedApp:", None, True
            )
        finally:
            self._return_focus_minimize = True
        return self.target_window.is_valid() and self.target_window.is_frontmost()

    @objc.python_method
    def _focus_game_for_walk(self) -> None:
        """Activa el juego sin minimizar el macro (preserva botón apretado)."""
        self._focus_game_without_minimize()

    @objc.python_method
    def _press_walk_arrow(self, direction: str) -> None:
        debug_log.log(f"cam walk key {direction}")
        press_arrow(direction)

    @objc.python_method
    def _run_cam_walk_hold(self, token: int) -> None:
        focused = False
        try:
            def get_position() -> tuple[int, int, int] | None:
                with self.cam_stats_lock:
                    log = self.cam_hp_watcher.event_log
                    if log is None:
                        return None
                    return log.visible.self_pos

            def refresh_cam() -> None:
                with self.cam_stats_lock:
                    self.cam_hp_watcher.poll()

            def still_active() -> bool:
                return self.cam_walk_holding and token == self.cam_walk_token

            while still_active():
                if not focused:
                    self._focus_game_for_walk()
                    time.sleep(0.12)
                    focused = True
                if not still_active():
                    break
                result = run_walk_sequence(
                    STUDY_WALK_3R3L,
                    press_step=self._press_walk_arrow,
                    get_position=get_position,
                    refresh_cam=refresh_cam,
                    is_active=still_active,
                    step_timeout_s=HOLD_CONFIRM_TIMEOUT_S,
                    min_step_s=HOLD_MIN_STEP_S,
                    poll_s=HOLD_POLL_S,
                    gap_after_step_s=0.0,
                )
                if result.ok:
                    self.cam_walk_loops += 1
                if not still_active():
                    break
                if result.message == "Detenido":
                    break
                self.last_event = f"Caminata 3→3← · vuelta {self.cam_walk_loops}"
                self.last_tick_reason = "Mantené el botón apretado"
                if self.cam_walk_loops == 1 or self.cam_walk_loops % 3 == 0:
                    debug_log.log(
                        f"cam walk loop={self.cam_walk_loops} steps={result.steps_done}/{result.total_steps}"
                    )
                self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)
        except Exception as exc:
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            self.last_event = "Error en caminata 3→3←"
            self.last_tick_reason = "Revisá Accesibilidad y ventana del juego"
            debug_log.log_exception("ERROR cam walk hold", exc)
        finally:
            self.cam_walk_in_progress = False
            self._teardown_cam_walk_monitors()
            if token == self.cam_walk_token:
                self.last_event = f"Caminata detenida · {self.cam_walk_loops} vueltas"
                self.last_tick_reason = "Soltar botón para parar"
            debug_log.log(f"cam walk hold stop token={token} loops={self.cam_walk_loops}")
            self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)

    @objc.python_method
    def _build_players_report(self) -> str:
        with self.cam_stats_lock:
            log = self.cam_hp_watcher.event_log
            if log is None:
                return (
                    "Sin .cam activo.\n\n"
                    "Activa la grabacion CAM en el cliente y entra al personaje.\n"
                    "Los nombres llegan con paquetes 0x6A cuando hay players en pantalla."
                )
            watcher = self.cam_hp_watcher
            return log.format_players_live(
                cam_live=watcher.is_live,
                cam_stale_seconds=watcher.stale_seconds(),
                poll_interval=PLAYERS_LIVE_INTERVAL,
            )

    @objc.python_method
    def _players_window_visible(self) -> bool:
        return window_is_visible(self.players_window)

    @objc.python_method
    def _update_players_window(self) -> None:
        if self.players_view is None or not ns_object_alive(self.players_view):
            return
        body = self._build_players_report()
        self.players_view.setEditable_(True)
        self.players_view.setString_(body)
        end = len(self.players_view.string())
        self.players_view.scrollRangeToVisible_((max(0, end - 1), 0))
        self.players_view.setEditable_(False)

    @objc.python_method
    def _stop_players_live_timer(self) -> None:
        if self.players_live_timer is not None:
            self.players_live_timer.invalidate()
            self.players_live_timer = None

    @objc.python_method
    def _start_cam_stats_timer(self) -> None:
        self._stop_cam_stats_timer()
        self._refresh_cam_stats(force=True)
        self.cam_stats_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            self._cam_stats_timer_interval(),
            self,
            "camStatsTick:",
            None,
            True,
        )
        Foundation.NSRunLoop.currentRunLoop().addTimer_forMode_(
            self.cam_stats_timer, Foundation.NSRunLoopCommonModes
        )

    @objc.python_method
    def _stop_cam_stats_timer(self) -> None:
        if self.cam_stats_timer is not None:
            self.cam_stats_timer.invalidate()
            self.cam_stats_timer = None

    @objc.python_method
    def _start_players_live_timer(self) -> None:
        """Arranca NSTimer a PLAYERS_LIVE_INTERVAL; ver docs/CAM_PROTOCOLO_JUGADORES.md."""
        self._stop_players_live_timer()
        if self.players_window is None or not ns_object_alive(self.players_window):
            return
        self.players_live_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            PLAYERS_LIVE_INTERVAL,
            self,
            "playersLiveTick:",
            None,
            True,
        )

    def playersLiveTick_(self, _timer) -> None:
        """Timer NSTimer (~PLAYERS_LIVE_INTERVAL): fuerza poll + redibuja ventana Jugadores."""
        if not self._players_window_visible():
            self._stop_players_live_timer()
            return
        self._refresh_cam_stats(force=True)
        self._update_players_window()

    def windowWillClose_(self, notification) -> None:
        win = notification.object()
        if win is self.players_window:
            self._stop_players_live_timer()

    @objc.python_method
    def _ensure_players_window(self) -> None:
        if self.players_window is not None:
            if ns_object_alive(self.players_window):
                return
            self._stop_players_live_timer()
            self.players_window = None
            self.players_scroll = None
            self.players_view = None
        screen = NSScreen.mainScreen().frame()
        win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(
                (screen.size.width - PLAYERS_WIN_W) / 2,
                (screen.size.height - PLAYERS_WIN_H) / 2,
                PLAYERS_WIN_W,
                PLAYERS_WIN_H,
            ),
            NSWindowStyleMaskTitled
            | NSWindowStyleMaskClosable
            | NSWindowStyleMaskMiniaturizable
            | NSWindowStyleMaskResizable,
            NSBackingStoreBuffered,
            False,
        )
        win.setTitle_("Ramonia — Jugadores y posición")
        win.setMinSize_((360, 320))
        win.setReleasedWhenClosed_(False)
        win.setDelegate_(self)

        cv = win.contentView()
        top_bar = NSView.alloc().initWithFrame_(NSMakeRect(0, PLAYERS_WIN_H - 44, PLAYERS_WIN_W, 44))
        top_bar.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewMinYMargin)
        cv.addSubview_(top_bar)

        info = label(
            f"Tu posición (0x6D) + jugadores cerca · refresco ~{PLAYERS_LIVE_INTERVAL:.2f}s",
            16,
            12,
            400,
            size=12,
            secondary=True,
        )
        top_bar.addSubview_(info)

        refresh_btn = NSButton.alloc().initWithFrame_(NSMakeRect(PLAYERS_WIN_W - 90, 8, 72, 28))
        refresh_btn.setTitle_("Refrescar")
        refresh_btn.setBezelStyle_(NSBezelStyleRounded)
        refresh_btn.setTarget_(self)
        refresh_btn.setAction_("refreshPlayersWindow:")
        refresh_btn.setAutoresizingMask_(AppKit.NSViewMinXMargin)
        top_bar.addSubview_(refresh_btn)

        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(0, 0, PLAYERS_WIN_W, PLAYERS_WIN_H - 44))
        scroll.setHasVerticalScroller_(True)
        scroll.setHasHorizontalScroller_(False)
        scroll.setAutohidesScrollers_(True)
        scroll.setBorderType_(NSBezelBorder)
        scroll.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        cv.addSubview_(scroll)

        text = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, PLAYERS_WIN_W - 32, PLAYERS_WIN_H - 76))
        text.setEditable_(False)
        text.setSelectable_(True)
        text.setRichText_(False)
        text.setImportsGraphics_(False)
        text.setFont_(NSFont.monospacedSystemFontOfSize_weight_(12, 0.0))
        scroll.setDocumentView_(text)

        self.players_window = win
        self.players_scroll = scroll
        self.players_view = text
        self._resize_scroll_document(scroll, PLAYERS_WIN_W, PLAYERS_WIN_H - 76)

    @objc.python_method
    def _show_players_window(self) -> None:
        self._ensure_players_window()
        if self.players_window is not None:
            self.players_window.deminiaturize_(None)
            self.players_window.makeKeyAndOrderFront_(None)
        self._refresh_cam_stats(force=True)
        self._update_players_window()
        self._start_players_live_timer()
        AppKit.NSApp.activateIgnoringOtherApps_(True)

    def showPlayersWindow_(self, _sender) -> None:
        self._show_players_window()

    def refreshPlayersWindow_(self, _sender) -> None:
        self._refresh_cam_stats(force=True)
        self._update_players_window()

    @objc.python_method
    def _ensure_debug_window(self) -> None:
        if self.debug_window is not None:
            if ns_object_alive(self.debug_window):
                return
            self.debug_window = None
            self.debug_scroll = None
            self.log_view = None
        screen = NSScreen.mainScreen().frame()
        win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(
                (screen.size.width - DEBUG_WIN_W) / 2,
                (screen.size.height - DEBUG_WIN_H) / 2,
                DEBUG_WIN_W,
                DEBUG_WIN_H,
            ),
            NSWindowStyleMaskTitled
            | NSWindowStyleMaskClosable
            | NSWindowStyleMaskMiniaturizable
            | NSWindowStyleMaskResizable,
            NSBackingStoreBuffered,
            False,
        )
        win.setTitle_("Ramonia — Diagnóstico")
        win.setMinSize_((400, 320))
        win.setReleasedWhenClosed_(False)

        cv = win.contentView()
        top_bar = NSView.alloc().initWithFrame_(NSMakeRect(0, DEBUG_WIN_H - 44, DEBUG_WIN_W, 44))
        top_bar.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewMinYMargin)
        cv.addSubview_(top_bar)

        info = label("Estado, permisos e instrucciones del modo activo", 16, 12, 320, size=12, secondary=True)
        top_bar.addSubview_(info)

        copy_btn = NSButton.alloc().initWithFrame_(NSMakeRect(DEBUG_WIN_W - 170, 8, 72, 28))
        copy_btn.setTitle_("Copiar")
        copy_btn.setBezelStyle_(NSBezelStyleRounded)
        copy_btn.setTarget_(self)
        copy_btn.setAction_("copyLogs:")
        copy_btn.setAutoresizingMask_(AppKit.NSViewMinXMargin)
        top_bar.addSubview_(copy_btn)
        self.copy_logs_button = copy_btn

        acc_btn = NSButton.alloc().initWithFrame_(NSMakeRect(DEBUG_WIN_W - 250, 8, 72, 28))
        acc_btn.setTitle_("Accesib.")
        acc_btn.setBezelStyle_(NSBezelStyleRounded)
        acc_btn.setTarget_(self)
        acc_btn.setAction_("requestAccessibility:")
        acc_btn.setAutoresizingMask_(AppKit.NSViewMinXMargin)
        top_bar.addSubview_(acc_btn)

        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(0, 0, DEBUG_WIN_W, DEBUG_WIN_H - 44))
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        scroll.setBorderType_(NSBezelBorder)
        scroll.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        cv.addSubview_(scroll)

        log_view = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, DEBUG_WIN_W - 32, DEBUG_WIN_H - 76))
        log_view.setEditable_(False)
        log_view.setSelectable_(True)
        log_view.setFont_(NSFont.monospacedSystemFontOfSize_weight_(11, 0.0))
        scroll.setDocumentView_(log_view)

        self.debug_window = win
        self.debug_scroll = scroll
        self.log_view = log_view
        self._resize_scroll_document(scroll, DEBUG_WIN_W, DEBUG_WIN_H - 76)

    @objc.python_method
    def _show_debug_window(self) -> None:
        self._ensure_debug_window()
        self.refresh_log()
        if self.debug_window is not None:
            self.debug_window.deminiaturize_(None)
            self.debug_window.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)

    def showDebugWindow_(self, _sender) -> None:
        self._show_debug_window()

    @objc.python_method
    def _show_aim_window(self) -> None:
        repo_dir = Path(__file__).resolve().parent
        aim_bundle = repo_dir / AIM_APP_BUNDLE
        aim_script = repo_dir / AIM_SCRIPT_NAME

        try:
            if aim_bundle.is_dir():
                subprocess.Popen(
                    ["open", str(aim_bundle)],
                    cwd=str(repo_dir),
                    start_new_session=True,
                )
                launched = aim_bundle.name
            elif aim_script.is_file():
                subprocess.Popen(
                    [sys.executable, str(aim_script)],
                    cwd=str(repo_dir),
                    start_new_session=True,
                )
                launched = aim_script.name
            else:
                raise FileNotFoundError(
                    f"No encontré {AIM_APP_BUNDLE} ni {AIM_SCRIPT_NAME} en {repo_dir}"
                )
            self.last_event = "AIM externo lanzado"
            self.last_tick_reason = launched
            self.last_error = "—"
            debug_log.log(f"aim externo lanzado via {launched}")
        except Exception as exc:
            self.last_event = "Error lanzando AIM externo"
            self.last_tick_reason = "Usá run_aim.command o build_aim_app.sh"
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            debug_log.log_exception("ERROR launch aim externo", exc)
            self._show_alert(
                "AIM no abrió",
                "No pude lanzar AIM por separado.\n\n"
                "Probá `./run_aim.command` o `./build_aim_app.sh` desde el repo.",
            )
        self.refresh_log()

    def showAimWindow_(self, _sender) -> None:
        self._show_aim_window()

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

    @objc.python_method
    def _refresh_window_targets(self) -> None:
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
                and not self.mouse_recording
                and not self.mouse_replaying
            )
        self.refresh_log()

    def refreshWindowTargets_(self, _sender) -> None:
        self._refresh_window_targets()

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

    @objc.python_method
    def _background_event_pid(self) -> int | None:
        if not self.target_window.is_valid():
            return None
        pid = int(self.target_window.pid)
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if app is None:
            return None
        self.tracked_app = app
        self.tracked_app_name = self.target_window.label()
        return pid

    @objc.python_method
    def _require_background_target(self, action: str, *, show_alert: bool = False) -> int | None:
        pid = self._background_event_pid()
        if pid is not None:
            return pid
        self.last_error = "Falta Ventana del juego"
        self.last_event = f"{action} cancelado"
        self.last_tick_reason = "Segundo plano seguro requerido"
        debug_log.log(f"{action} cancelado: sin ventana objetivo")
        if show_alert:
            self._show_alert(
                "Falta Ventana del juego",
                "Selecciona una ventana real del cliente en 'Ventana del juego'.\n\n"
                "Para no escribir en otra app ni cambiar el foco, estos modos ya no usan 'Foco actual'.",
            )
        return None

    def tracked_app_owner_name(self) -> str | None:
        if self.target_window.is_valid():
            return self.target_window.owner_name or None
        app = self.tracked_app
        if app is None:
            return None
        name = app.localizedName() or app.bundleIdentifier()
        return str(name) if name else None

    @objc.python_method
    def _remember_external_application(self, app) -> None:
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

    def rememberExternalApplication_(self, app) -> None:
        self._remember_external_application(app)

    def read_min_mana(self) -> int:
        if self.min_mana_field is None:
            return self.min_mana
        raw = self.min_mana_field.stringValue().strip()
        return max(int(raw), 1) if raw.isdigit() else self.min_mana

    def modeChanged_(self, _sender) -> None:
        previous_mode = self.mode
        if previous_mode == MODE_MANA:
            self._sync_mana_settings_from_ui()
        elif previous_mode == MODE_RUNE:
            self._sync_rune_settings_from_ui()
        self.mode = self.current_mode()
        idx = next((i for i, (_, m) in enumerate(MODE_OPTIONS) if m == self.mode), 0)
        if self.mode_segment is not None and ns_object_alive(self.mode_segment):
            self.mode_segment.setSelectedSegment_(idx)
        if self.mode_popup is not None and ns_object_alive(self.mode_popup):
            self.mode_popup.selectItemAtIndex_(idx)
        self.last_event = f"Modo seleccionado: {self.current_mode_label()}"
        self.last_tick_reason = "Esperando inicio manual"
        debug_log.log(f"Modo cambiado: {self.current_mode_label()}")
        if self.mode == MODE_MANA:
            self._apply_mana_settings_to_ui()
        elif self.mode == MODE_HEALING:
            self._apply_auto_heal_settings_to_ui()
        elif self.mode == MODE_RUNE:
            self._apply_rune_settings_to_ui()
        self.refresh_log()

    def modeSegmentChanged_(self, _sender) -> None:
        self.modeChanged_(None)

    @objc.python_method
    def _receive_log_line(self, line: str) -> None:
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

    def receiveLogLine_(self, line: str) -> None:
        self._receive_log_line(line)

    def _build_log_lines(self, recent_limit: int = 12) -> list[str]:
        acc = accessibility_granted()
        mode = self.current_mode()
        is_mana = mode == MODE_MANA
        is_healing = mode == MODE_HEALING
        is_rune = mode == MODE_RUNE
        is_hotkeys = mode == MODE_HOTKEYS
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
        elif is_healing:
            lines = [
                f"Modo actual: {self.current_mode_label()}",
                f"Accesibilidad: {'OK' if acc else 'FALTA'}",
                f"Hechizo: {self.read_heal_spell()}",
                f"HP actual: {self.cam_hp_watcher.stats.hp_label()}",
                f"HP minimo: {self.read_heal_min_hp_percent()}%",
                f"Delay entre curas: {self.read_heal_delay_ms()} ms",
                f"Auto curación: {'ON' if self.auto_heal_settings.enabled else 'OFF'}",
                f"Curas enviadas: {self.auto_heal_count}",
                f"App objetivo: {self.target_window_display()}",
                "",
                "1. Activa grabacion CAM en el cliente Ramonia",
                "2. Elige exura o exura gran, HP minimo y delay",
                "3. Marca Auto curación — no hace falta pulsar Iniciar",
                "4. Refrescar .cam para verificar HP en vivo",
            ]
        elif is_rune:
            lines = [
                f"Modo actual: {self.current_mode_label()}",
                f"Accesibilidad: {'OK' if acc else 'FALTA'}",
                f"Spell runa: {self.current_rune_text() or '—'}",
                f"Mana actual: {self.current_visible_mana_text()} ({self.mana_source_label()})",
                f"Mana para blank: {RUNE_BLANK_MANA}",
                f"Mana para spell: {self.read_rune_mana()}",
                f"Estado ciclo: {'esperando spell' if self.rune_waiting_spell else 'esperando adori blank'}",
                f"Blanks lanzados: {self.rune_blank_count} · Runas hechas: {self.rune_spell_count}",
                f"App objetivo: {self.target_window_display()}",
                "",
                "1. Activa grabacion CAM en el cliente Ramonia",
                "2. Escribe el spell de la runa y su mana requerida",
                "3. Iniciar: a 60 mana lanza adori blank",
                "4. Luego espera la mana requerida y lanza el spell de runa",
            ]
        elif is_hotkeys:
            lines = [
                f"Modo actual: {self.current_mode_label()}",
                f"Accesibilidad: {'OK' if acc else 'FALTA'}",
                f"App objetivo: {self.target_window_display()}",
                "",
                "1. Asigna una accion a F1 en el cliente Ramonia",
                "2. Elige Ventana juego en la lista",
                "3. Pulsa F1 (o F2–F12) para enviar la tecla al juego",
                "4. Botón Logout = Ctrl+L (activa el juego un instante)",
                "5. Escape cierra la app",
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
                "3. Reproducir repite mouse+teclas en bucle; solo Escape lo detiene (F9 ventana)",
                "4. Atajos: F8 iniciar/detener, F9 mostrar ventana",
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
        lines.extend(["", ".cam técnico:", ""])
        lines.extend(self._build_cam_status_lines(include_internal=True))
        full_log = debug_log.read_all().strip()
        lines.extend(["", "debug.log completo:", ""])
        if full_log:
            lines.append(full_log)
        else:
            lines.append("[sin eventos todavia]")
        return "\n".join(lines)

    @objc.python_method
    def _window_open_label(self, win) -> str:
        if not ns_object_alive(win):
            return "cerrada"
        try:
            visible = bool(win.isVisible())
            mini = bool(win.isMiniaturized())
        except Exception:
            return "?"
        if mini:
            return "minimizada"
        return "visible" if visible else "oculta"

    @objc.python_method
    def _timer_active_label(self, timer) -> str:
        return "activo" if timer is not None else "—"

    @objc.python_method
    def _build_general_log_report(self) -> str:
        self._refresh_cam_stats(force=True)
        now = datetime.now().astimezone()
        mode = self.current_mode()
        acc = accessibility_granted()
        macro_dir = Path(__file__).resolve().parent

        lines = [
            "=== RAMONIA MACRO — LOG GENERAL ===",
            f"Generado: {now.isoformat(timespec='seconds')}",
            f"Python: {sys.version.split()[0]} · {platform.system()} {platform.release()}",
            f"App: {macro_dir}",
            "",
            "=== EJECUCION ===",
            f"Modo UI: {self.current_mode_label()} ({mode})",
            f"Macro activa: {'si' if self.active else 'no'}",
            f"Acciones ejecutadas: {self.action_count}",
            f"Tick counter: {self.tick_counter} · run_token: {self.run_token}",
            f"Intervalo timer: {self.read_interval()} ms (mana min {DEFAULT_MANA_INTERVAL_MS} ms)",
            f"Estado worker: {self._worker_state_label()}",
            f"Ultimo evento: {self.last_event}",
            f"Ultimo tick: {self.last_tick_reason}",
            f"Ultima duracion accion: {self.last_action_ms} ms",
            f"Saltos por ocupado: {self.busy_skip_count}",
            f"Ultimo error: {self.last_error}",
            "",
            "=== PERMISOS ===",
            f"Accesibilidad: {'OK' if acc else 'FALTA'}",
            "",
            "=== VENTANA OBJETIVO ===",
            f"Display: {self.target_window_display()}",
            f"Tracked app: {self.tracked_app_name}",
        ]
        tw = self.target_window
        if tw.is_valid():
            lines.extend(
                [
                    f"PID: {tw.pid} · owner: {tw.owner_name or '—'}",
                    f"Titulo: {tw.title or '—'}",
                    f"Rect: ({tw.x},{tw.y}) {tw.width}x{tw.height}",
                ]
            )
        else:
            lines.append("Sin ventana fijada (usa foco actual o lista Ventana juego)")
        lines.extend(
            [
                f"Ventanas candidatas en lista: {len(self.target_windows)}",
                "",
                "=== CONFIGURACION MODO ===",
            ]
        )
        if mode == MODE_MANA:
            lines.extend(
                [
                    f"Conjuro: {self.current_mana_text()}",
                    f"Mana minimo: {self.read_min_mana()}",
                    f"Mana visible: {self.current_visible_mana_text()} ({self.mana_source_label()})",
                    f"Delay mana: {self.read_mana_interval()} ms",
                    f"Resumen .cam UI: {self._cam_mana_summary()}",
                ]
            )
        elif mode == MODE_RUNE:
            lines.extend(
                [
                    f"Spell runa: {self.current_rune_text() or '—'}",
                    f"Mana blank: {RUNE_BLANK_MANA}",
                    f"Mana spell: {self.read_rune_mana()}",
                    f"Estado ciclo: {'esperando spell' if self.rune_waiting_spell else 'esperando adori blank'}",
                    f"Blanks: {self.rune_blank_count} · Runas: {self.rune_spell_count}",
                    f"Resumen .cam UI: {self._rune_summary()}",
                ]
            )
        elif mode == MODE_HOTKEYS:
            lines.append("Hotkeys F1–F12 al juego (ver cliente Ramonia)")
        elif mode == MODE_RECORDER:
            lines.extend(
                [
                    f"Grabacion mouse: {self.recorded_mouse_summary()}",
                    f"Mouse recording: {'si' if self.mouse_recording else 'no'}",
                    f"Mouse replay: {'si' if self.mouse_replaying else 'no'}",
                    f"Recorder pending: {'si' if self.recorder_start_timer is not None else 'no'}",
                ]
            )

        lines.extend(["", "=== STATS .CAM ==="])
        lines.extend(self._build_cam_status_lines(include_internal=False))

        with self.cam_stats_lock:
            log = self.cam_hp_watcher.event_log
            cam_tail = ""
            players_brief = ""
            if log is not None:
                cam_tail = log.format_tail(limit=24)
                watcher = self.cam_hp_watcher
                players_brief = log.format_players_live(
                    cam_live=watcher.is_live,
                    cam_stale_seconds=watcher.stale_seconds(),
                    poll_interval=PLAYERS_LIVE_INTERVAL,
                )

        lines.extend(["", "=== TIMERS ==="])
        lines.extend(
            [
                f"UI timer: {self._timer_active_label(self.ui_timer)}",
                f"CAM stats timer: {self._timer_active_label(self.cam_stats_timer)}",
                f"Macro timer: {self._timer_active_label(self.timer)}",
                f"Players live timer: {self._timer_active_label(self.players_live_timer)}",
                f"Mana cast lock: {'ocupado' if self.mana_cast_lock.locked() else 'libre'}",
                f"Ultimo poll CAM: hace {max(0.0, time.monotonic() - self.last_hp_cam_at):.1f}s",
            ]
        )

        study = self.cam_study
        lines.extend(["", "=== ESTUDIO CAM ==="])
        if study.is_recording and study.active is not None:
            active = study.active
            lines.extend(
                [
                    f"GRABANDO: {active.study_id}",
                    f"Archivo: {active.cam_path} @ byte {active.byte_start}",
                ]
            )
        else:
            lines.append("Inactivo")

        lines.extend(
            [
                "",
                "=== VENTANAS AUXILIARES ===",
                f"Principal: {self._window_open_label(self.window)}",
                f"Diagnostico: {self._window_open_label(self.debug_window)}",
                f"Log general: {self._window_open_label(self.general_log_window)}",
                f"Eventos .cam: {self._window_open_label(self.cam_events_window)}",
                f"Jugadores: {self._window_open_label(self.players_window)}",
                "",
                "=== JUGADORES EN PANTALLA ===",
            ]
        )
        if players_brief.strip():
            lines.append(players_brief.strip())
        else:
            lines.append("[sin datos — abre ventana Jugadores o activa CAM]")

        lines.extend(["", "=== ULTIMOS EVENTOS CAM (buffer) ==="])
        if cam_tail.strip():
            lines.append(cam_tail.strip())
        else:
            lines.append("[sin eventos en buffer]")

        state_msgs = debug_log.read_state_messages()
        lines.extend(["", "=== ESTADOS INTERNOS (debug_log) ==="])
        if state_msgs:
            for key in sorted(state_msgs):
                lines.append(f"{key}: {state_msgs[key]}")
        else:
            lines.append("[ninguno registrado]")

        lines.extend(["", "=== DEBUG.LOG (ultimas 30 lineas) ==="])
        tail = debug_log.read_tail(30)
        if tail:
            lines.extend(tail)
        else:
            lines.append("[vacio]")

        lines.extend(
            [
                "",
                "=== RUTAS ===",
                f"debug.log: {debug_log.LOG_PATH}",
                f"cam_history: {macro_dir / 'cam_history'}",
                f"macro_config: {macro_dir / 'macro_config.json'}",
                "",
                "=== FIN LOG GENERAL ===",
            ]
        )
        return "\n".join(lines)

    @objc.python_method
    def _update_general_log_window(self) -> None:
        if self.general_log_view is None or not ns_object_alive(self.general_log_view):
            return
        body = self._build_general_log_report()
        self.general_log_view.setEditable_(True)
        self.general_log_view.setString_(body)
        self.general_log_view.scrollRangeToVisible_((0, 0))
        self.general_log_view.setEditable_(False)

    @objc.python_method
    def _ensure_general_log_window(self) -> None:
        if self.general_log_window is not None:
            if ns_object_alive(self.general_log_window):
                return
            self.general_log_window = None
            self.general_log_scroll = None
            self.general_log_view = None

        screen = NSScreen.mainScreen().frame()
        win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(
                (screen.size.width - GENERAL_LOG_WIN_W) / 2,
                (screen.size.height - GENERAL_LOG_WIN_H) / 2,
                GENERAL_LOG_WIN_W,
                GENERAL_LOG_WIN_H,
            ),
            NSWindowStyleMaskTitled
            | NSWindowStyleMaskClosable
            | NSWindowStyleMaskMiniaturizable
            | NSWindowStyleMaskResizable,
            NSBackingStoreBuffered,
            False,
        )
        win.setTitle_("Ramonia — Log general")
        win.setMinSize_((520, 400))
        win.setReleasedWhenClosed_(False)

        cv = win.contentView()
        top_bar = NSView.alloc().initWithFrame_(NSMakeRect(0, GENERAL_LOG_WIN_H - 44, GENERAL_LOG_WIN_W, 44))
        top_bar.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewMinYMargin)
        cv.addSubview_(top_bar)

        info = label(
            "Snapshot del estado actual — selecciona todo y copia, o usa el boton Copiar",
            16,
            12,
            420,
            size=12,
            secondary=True,
        )
        top_bar.addSubview_(info)

        copy_btn = NSButton.alloc().initWithFrame_(NSMakeRect(GENERAL_LOG_WIN_W - 170, 8, 72, 28))
        copy_btn.setTitle_("Copiar")
        copy_btn.setBezelStyle_(NSBezelStyleRounded)
        copy_btn.setTarget_(self)
        copy_btn.setAction_("copyGeneralLogWindow:")
        copy_btn.setAutoresizingMask_(AppKit.NSViewMinXMargin)
        top_bar.addSubview_(copy_btn)

        refresh_btn = NSButton.alloc().initWithFrame_(NSMakeRect(GENERAL_LOG_WIN_W - 250, 8, 72, 28))
        refresh_btn.setTitle_("Refrescar")
        refresh_btn.setBezelStyle_(NSBezelStyleRounded)
        refresh_btn.setTarget_(self)
        refresh_btn.setAction_("refreshGeneralLogWindow:")
        refresh_btn.setAutoresizingMask_(AppKit.NSViewMinXMargin)
        top_bar.addSubview_(refresh_btn)

        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(0, 0, GENERAL_LOG_WIN_W, GENERAL_LOG_WIN_H - 44))
        scroll.setHasVerticalScroller_(True)
        scroll.setHasHorizontalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        scroll.setBorderType_(NSBezelBorder)
        scroll.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        cv.addSubview_(scroll)

        text = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, GENERAL_LOG_WIN_W - 32, GENERAL_LOG_WIN_H - 76))
        text.setEditable_(False)
        text.setSelectable_(True)
        text.setRichText_(False)
        text.setImportsGraphics_(False)
        text.setHorizontallyResizable_(True)
        text.setVerticallyResizable_(True)
        text.setFont_(NSFont.monospacedSystemFontOfSize_weight_(11, 0.0))
        scroll.setDocumentView_(text)

        self.general_log_window = win
        self.general_log_scroll = scroll
        self.general_log_view = text
        self._resize_scroll_document(scroll, GENERAL_LOG_WIN_W, GENERAL_LOG_WIN_H - 76)
        self._update_general_log_window()

    @objc.python_method
    def _show_general_log_window(self) -> None:
        self._ensure_general_log_window()
        self._update_general_log_window()
        if self.general_log_window is not None:
            self.general_log_window.deminiaturize_(None)
            self.general_log_window.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)

    def showGeneralLogWindow_(self, _sender) -> None:
        self._show_general_log_window()

    def refreshGeneralLogWindow_(self, _sender) -> None:
        self._update_general_log_window()
        self.last_event = "Log general refrescado"
        debug_log.log("log general refrescado")

    def copyGeneralLogWindow_(self, _sender) -> None:
        text = self._build_general_log_report()
        self._copy_text_to_pasteboard(text)
        line_count = len(text.splitlines()) if text else 0
        self.last_event = "Log general copiado"
        self.last_tick_reason = f"{line_count} lineas al portapapeles"
        self.last_error = "—"
        debug_log.log(f"log general copiado lineas={line_count}")
        if self.general_log_view is not None and ns_object_alive(self.general_log_view):
            self.general_log_view.setEditable_(True)
            self.general_log_view.setString_(text)
            self.general_log_view.setEditable_(False)
        self.refresh_log()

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
        if self.log_view is not None and ns_object_alive(self.log_view):
            lines = self._build_log_lines(recent_limit=12)
            self.log_view.setEditable_(True)
            self.log_view.setString_("\n".join(lines))
            self.log_view.setEditable_(False)
        self.update_ui()

    def refreshUi_(self, _sender) -> None:
        self.refresh_log()

    def camStatsTick_(self, _sender) -> None:
        self._refresh_cam_stats(force=False)
        self._flush_player_guard_signals()
        self._maybe_player_guard_logout()
        self._maybe_auto_heal()

    @objc.python_method
    def _maybe_auto_heal(self) -> None:
        if not self.auto_heal_settings.enabled:
            return
        if not self.heal_cast_lock.acquire(blocking=False):
            return
        started = False
        try:
            if not accessibility_granted():
                return
            settings = type(self.auto_heal_settings)(
                enabled=True,
                spell=self.read_heal_spell(),
                min_hp_percent=self.read_heal_min_hp_percent(),
                delay_ms=self.read_heal_delay_ms(),
            )
            with self.cam_stats_lock:
                stats = self.cam_hp_watcher.stats
            decision = evaluate_auto_heal(
                stats,
                settings=settings,
                last_heal_at=self.last_auto_heal_at,
            )
            if not decision.trigger:
                return
            debug_log.log(
                f"auto heal trigger spell={decision.spell} reason={decision.reason} "
                f"hp={decision.hp}/{decision.hp_max}"
            )
            started = True
            threading.Thread(
                target=self._run_auto_heal,
                args=(decision.spell, decision.reason),
                daemon=True,
            ).start()
        finally:
            if not started:
                self.heal_cast_lock.release()

    @objc.python_method
    def _run_auto_heal(self, spell: str, reason: str) -> None:
        try:
            self.last_event = f"Curando: {spell}"
            self.last_tick_reason = reason
            pid = self._require_background_target("Auto curación")
            if pid is None:
                return
            cast_spell(spell, pid=pid)
            self.last_auto_heal_at = time.monotonic()
            self.auto_heal_count += 1
            self.last_event = f"Heal OK: {spell}"
            self.last_tick_reason = f"{reason} · total {self.auto_heal_count}"
            self.last_error = "—"
            debug_log.log(
                f"auto heal ok spell={spell} total={self.auto_heal_count} "
                f"background={'si' if pid is not None else 'no'}"
            )
        except Exception as exc:
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            self.last_event = f"Error heal {spell}"
            debug_log.log_exception("ERROR auto heal", exc)
        finally:
            self.heal_cast_lock.release()
            self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)

    def toggleAutoHeal_(self, sender) -> None:
        enabled = bool(sender.state())
        if enabled and not accessibility_granted():
            sender.setState_(0)
            open_accessibility_settings()
            self._show_alert(
                "Falta Accesibilidad",
                "Activa Accesibilidad para enviar exura / exura gran al juego.",
            )
            return
        if enabled and self._require_background_target("Auto curación", show_alert=True) is None:
            sender.setState_(0)
            self.refresh_log()
            return
        self._sync_auto_heal_settings_from_ui()
        self.auto_heal_settings = type(self.auto_heal_settings)(
            enabled=enabled,
            spell=self.auto_heal_settings.spell,
            min_hp_percent=self.auto_heal_settings.min_hp_percent,
            delay_ms=self.auto_heal_settings.delay_ms,
        )
        save_auto_heal_settings(self.auto_heal_settings)
        self.last_event = f"Auto curación {'ON' if enabled else 'OFF'}"
        self.last_tick_reason = self._healing_summary()
        debug_log.log(f"auto heal toggle enabled={enabled}")
        self._start_cam_stats_timer()
        self.refresh_log()

    def healSettingsChanged_(self, _sender) -> None:
        if self.current_mode() != MODE_HEALING:
            return
        enabled = self.auto_heal_settings.enabled
        self._sync_auto_heal_settings_from_ui()
        self.auto_heal_settings = type(self.auto_heal_settings)(
            enabled=enabled,
            spell=self.auto_heal_settings.spell,
            min_hp_percent=self.auto_heal_settings.min_hp_percent,
            delay_ms=self.auto_heal_settings.delay_ms,
        )
        save_auto_heal_settings(self.auto_heal_settings)
        if self.auto_heal_settings.enabled:
            self._start_cam_stats_timer()
        self.refresh_log()

    @objc.python_method
    def _player_guard_baseline_keys(self) -> frozenset[str]:
        return frozenset(self.player_guard_baseline_keys)

    @objc.python_method
    def _snapshot_player_guard_baseline(self) -> None:
        tracker = self._visible_creature_tracker()
        if tracker is None:
            self.player_guard_baseline_keys = set()
            return
        self.player_guard_baseline_keys = set(tracker.by_name.keys())
        debug_log.log(
            f"player guard baseline: {len(self.player_guard_baseline_keys)} entidades en .cam"
        )

    @objc.python_method
    def _flush_player_guard_signals(self) -> None:
        if not self.player_guard_settings.enabled:
            return
        log = self.cam_hp_watcher.event_log
        if log is not None:
            for creature, opcode, payload in log.drain_guard_signals():
                self._on_cam_guard_signal(creature, opcode, payload)
        live_lines = self.cam_hp_watcher.last_live_lines()
        if not live_lines:
            return
        if not self.player_guard_lock.acquire(blocking=False):
            return
        try:
            if not accessibility_granted():
                debug_log.log("player guard lineas: sin accesibilidad")
                return
            decision = evaluate_cam_creature_lines(
                live_lines,
                settings=self.player_guard_settings,
                last_logout_at=self.last_player_guard_logout_at,
            )
            if not decision.trigger:
                return
            debug_log.log(f"player guard lineas: {decision.reason}")
            self._execute_auto_logout(decision.reason)
        finally:
            self.player_guard_lock.release()

    @objc.python_method
    def _maybe_player_guard_logout(self) -> None:
        if not self.player_guard_settings.enabled:
            return
        if not self.player_guard_lock.acquire(blocking=False):
            return
        try:
            if not accessibility_granted():
                debug_log.log("player guard poll: sin accesibilidad")
                return
            tracker = self._visible_creature_tracker()
            decision = evaluate_player_guard(
                tracker,
                settings=self.player_guard_settings,
                cam_live=self.cam_is_live,
                last_logout_at=self.last_player_guard_logout_at,
                baseline_keys=self._player_guard_baseline_keys(),
            )
            if not decision.trigger:
                if decision.reason not in ("sin señales", "guard apagado"):
                    debug_log.log(f"player guard poll: {decision.reason}")
                return
            debug_log.log(f"player guard poll: {decision.reason}")
            self._execute_auto_logout(decision.reason)
        finally:
            self.player_guard_lock.release()

    @objc.python_method
    def _on_cam_guard_signal(self, creature=None, opcode=None, payload=None) -> None:
        if not self.player_guard_settings.enabled:
            return
        if not self.player_guard_lock.acquire(blocking=False):
            return
        try:
            if not accessibility_granted():
                debug_log.log("player guard señal: sin accesibilidad")
                return
            if opcode is not None and payload is not None:
                decision = evaluate_guard_packet(
                    opcode,
                    payload,
                    settings=self.player_guard_settings,
                    last_logout_at=self.last_player_guard_logout_at,
                )
            elif creature is not None:
                decision = evaluate_player_appearance(
                    creature,
                    settings=self.player_guard_settings,
                    last_logout_at=self.last_player_guard_logout_at,
                )
            else:
                return
            if not decision.trigger:
                if decision.reason not in ("guard apagado", "paquete ignorado", "señal vacía"):
                    debug_log.log(f"player guard señal: {decision.reason}")
                return
            debug_log.log(f"player guard señal: {decision.reason}")
            self._execute_auto_logout(decision.reason)
        finally:
            self.player_guard_lock.release()

    @objc.python_method
    def _on_cam_player_appeared(self, creature) -> None:
        self._on_cam_guard_signal(creature)

    @objc.python_method
    def _execute_auto_logout(self, reason: str) -> None:
        if self.mouse_replaying:
            self._finish_mouse_replay("Replay detenido — logout jugador")
        elif self.active or self.mouse_recording:
            self._halt_macro_activity("Detenido — logout jugador")
        self._set_auto_attack_enabled(False)
        self.last_player_guard_logout_at = time.monotonic()
        self.last_event = f"Logout auto: {reason}"
        self.last_tick_reason = "Ctrl+L por jugador en .cam"
        debug_log.log(f"player guard logout: {reason}")
        threading.Thread(target=self._run_auto_logout, args=(reason,), daemon=True).start()

    @objc.python_method
    def _send_game_input_with_focus(self, send_fn, *, action: str) -> bool:
        """Activa el juego un instante, envía tecla global y devuelve foco al macro."""
        if not accessibility_granted():
            self.last_error = "Falta Accesibilidad"
            debug_log.log(f"{action}: sin accesibilidad")
            return False
        if not self.target_window.is_valid():
            self.last_error = "Falta Ventana del juego"
            self.last_event = f"{action} cancelado"
            debug_log.log(f"{action} cancelado: sin ventana objetivo")
            return False
        already_front = self.target_window.is_frontmost()
        if not already_front:
            if not self._focus_game_without_minimize():
                self.last_error = f"No se pudo activar {self.target_window.label()}"
                debug_log.log(f"{action}: foco fallido")
                return False
            time.sleep(0.18)
            if not self.target_window.is_frontmost():
                self.last_error = f"Juego sin foco ({self.target_window.label()})"
                debug_log.log(f"{action}: juego no quedó al frente")
                return False
        send_fn()
        time.sleep(0.05)
        if not already_front:
            self.requestReturnFocus()
        return True

    @objc.python_method
    def _run_auto_logout(self, reason: str) -> None:
        try:
            ok = self._send_game_input_with_focus(
                logout_from_game_global,
                action="Auto logout",
            )
            if ok:
                self.last_event = "Logout enviado (jugador cerca)"
                self.last_tick_reason = reason
                debug_log.log("player guard Ctrl+L enviado con pulso de foco")
            else:
                self.last_event = "No se pudo enviar logout auto"
        except Exception as exc:
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            self.last_event = "Error logout jugador"
            debug_log.log_exception("ERROR player guard logout", exc)
        self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshLog:", None, False)

    def togglePlayerGuard_(self, sender) -> None:
        enabled = bool(sender.state())
        if enabled and not accessibility_granted():
            sender.setState_(0)
            open_accessibility_settings()
            self._show_alert(
                "Falta Accesibilidad",
                "Activa Accesibilidad para enviar Ctrl+L al detectar un jugador.",
            )
            return
        if enabled and self._require_background_target("Auto logout", show_alert=True) is None:
            sender.setState_(0)
            self.refresh_log()
            return
        self.player_guard_settings = type(self.player_guard_settings)(
            enabled=enabled,
            cooldown_s=self.player_guard_settings.cooldown_s,
            require_cam_live=False,
        )
        save_player_guard_settings(self.player_guard_settings)
        self.cam_hp_watcher.set_on_guard_signal(self._on_cam_guard_signal)
        if enabled:
            self._refresh_cam_stats(force=True)
            self._snapshot_player_guard_baseline()
        else:
            self.player_guard_baseline_keys = set()
        self._start_cam_stats_timer()
        self.last_event = (
            "Auto logout jugador cerca: ON"
            if enabled
            else "Auto logout jugador cerca: OFF"
        )
        debug_log.log(self.last_event)
        self.refresh_log()

    @objc.python_method
    def _read_attack_key_code(self) -> int:
        if self.key_popup is None:
            return self.auto_attack_settings.attack_key_code
        idx = self.key_popup.indexOfSelectedItem()
        if 0 <= idx < len(KEY_OPTIONS):
            return KEY_OPTIONS[idx][1]
        return self.auto_attack_settings.attack_key_code

    @objc.python_method
    def _sync_auto_attack_key_popup(self) -> None:
        if self.key_popup is None:
            return
        code = self.auto_attack_settings.attack_key_code
        for index, (_, key_code) in enumerate(KEY_OPTIONS):
            if key_code == code:
                self.key_popup.selectItemAtIndex_(index)
                return

    @objc.python_method
    def _visible_creature_tracker(self):
        log = self.cam_hp_watcher.event_log
        if log is None:
            return None
        return log.visible

    @objc.python_method
    def _start_auto_attack_timer(self) -> None:
        self._stop_auto_attack_timer()
        cooldown_s = max(self.auto_attack_settings.cooldown_ms, MIN_AUTO_ATTACK_COOLDOWN_MS) / 1000.0
        self.auto_attack_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            cooldown_s,
            self,
            "autoAttackTick:",
            None,
            True,
        )
        Foundation.NSRunLoop.currentRunLoop().addTimer_forMode_(
            self.auto_attack_timer, Foundation.NSRunLoopCommonModes
        )
        debug_log.log(f"auto-ataque ON cada {int(cooldown_s * 1000)}ms")

    @objc.python_method
    def _stop_auto_attack_timer(self) -> None:
        if self.auto_attack_timer is not None:
            self.auto_attack_timer.invalidate()
            self.auto_attack_timer = None

    @objc.python_method
    def _read_attack_mode(self) -> str:
        if self.attack_mode_popup is None:
            return self.auto_attack_settings.mode
        idx = self.attack_mode_popup.indexOfSelectedItem()
        if 0 <= idx < len(ATTACK_MODES):
            return ATTACK_MODES[idx]
        return self.auto_attack_settings.mode

    @objc.python_method
    def _attack_mode_label(self, mode: str | None = None) -> str:
        mode = mode if mode is not None else self._read_attack_mode()
        labels = {
            ATTACK_MODE_AUTO: "Auto (.cam)",
            ATTACK_MODE_INJECT: "Inyectar (.cam)",
            ATTACK_MODE_HOTKEY: "Hotkey (.cam)",
            ATTACK_MODE_MAP_TILE: "Mapa (.cam)",
            ATTACK_MODE_BATTLE: "Battle (clic)",
            ATTACK_MODE_RUNE: "Runa target (.cam)",
        }
        return labels.get(mode, mode)

    @objc.python_method
    def _sync_attack_mode_popup(self) -> None:
        if self.attack_mode_popup is None:
            return
        try:
            idx = ATTACK_MODES.index(self.auto_attack_settings.mode)
        except ValueError:
            idx = 0
        self.attack_mode_popup.selectItemAtIndex_(idx)

    @objc.python_method
    def _update_attack_mode_ui(self) -> None:
        mode = self._read_attack_mode()
        is_battle = mode == ATTACK_MODE_BATTLE
        is_map = mode in (ATTACK_MODE_MAP_TILE, ATTACK_MODE_RUNE)
        if self.calibrate_battle_button is not None:
            self.calibrate_battle_button.setHidden_(not is_battle)
        if self.calibrate_map_button is not None:
            self.calibrate_map_button.setHidden_(not is_map)
        if self.probe_auto_attack_button is not None:
            if mode == ATTACK_MODE_AUTO:
                self.probe_auto_attack_button.setTitle_("Probar auto")
            elif mode == ATTACK_MODE_INJECT:
                self.probe_auto_attack_button.setTitle_("Probar inject")
            elif mode == ATTACK_MODE_HOTKEY:
                self.probe_auto_attack_button.setTitle_("Probar tecla")
            elif mode == ATTACK_MODE_MAP_TILE:
                self.probe_auto_attack_button.setTitle_("Probar mapa")
            elif mode == ATTACK_MODE_RUNE:
                self.probe_auto_attack_button.setTitle_("Probar runa")
            else:
                self.probe_auto_attack_button.setTitle_("Probar clic")

    def attackModeChanged_(self, _sender) -> None:
        self._persist_auto_attack_settings()
        self._update_attack_mode_ui()
        self.last_event = f"Modo ataque: {self._attack_mode_label()}"
        self.refresh_log()

    @objc.python_method
    def _persist_auto_attack_settings(self) -> None:
        self.auto_attack_settings.enabled = self.auto_attack_enabled
        self.auto_attack_settings.mode = self._read_attack_mode()
        self.auto_attack_settings.attack_key_code = self._read_attack_key_code()
        save_auto_attack_settings(self.auto_attack_settings)

    @objc.python_method
    def _auto_attack_settings_for_action(self) -> AutoAttackSettings:
        return AutoAttackSettings(
            enabled=self.auto_attack_enabled,
            mode=self._read_attack_mode(),
            cooldown_ms=self.auto_attack_settings.cooldown_ms,
            battle_offset_x=self.auto_attack_settings.battle_offset_x,
            battle_offset_y=self.auto_attack_settings.battle_offset_y,
            map_center_x=self.auto_attack_settings.map_center_x,
            map_center_y=self.auto_attack_settings.map_center_y,
            tile_px=self.auto_attack_settings.tile_px,
            double_click_battle=self.auto_attack_settings.double_click_battle,
            attack_key_code=self._read_attack_key_code(),
            use_attack_key=self.auto_attack_settings.use_attack_key,
            require_cam_target=self.auto_attack_settings.require_cam_target,
            rune_key_code=self._read_attack_key_code(),
            rune_activate_delay_ms=self.auto_attack_settings.rune_activate_delay_ms,
            rune_require_battle_target=self.auto_attack_settings.rune_require_battle_target,
            rune_players_only=self.auto_attack_settings.rune_players_only,
            rune_return_mouse=self.auto_attack_settings.rune_return_mouse,
        )

    @objc.python_method
    def _set_auto_attack_enabled(self, enabled: bool) -> None:
        self.auto_attack_enabled = enabled
        if self.auto_attack_button is not None:
            self.auto_attack_button.setState_(1 if enabled else 0)
        self._persist_auto_attack_settings()
        if enabled:
            mode = self._read_attack_mode()
            if mode != ATTACK_MODE_INJECT and not accessibility_granted():
                self.auto_attack_enabled = False
                if self.auto_attack_button is not None:
                    self.auto_attack_button.setState_(0)
                self._persist_auto_attack_settings()
                self.last_error = "Falta Accesibilidad"
                open_accessibility_settings()
                self._show_alert(
                    "Falta Accesibilidad",
                    "Activa Ramonia en Privacidad > Accesibilidad para auto ataque.",
                )
                return
            if mode == ATTACK_MODE_AUTO and not screen_capture_granted():
                self.auto_attack_enabled = False
                if self.auto_attack_button is not None:
                    self.auto_attack_button.setState_(0)
                self._persist_auto_attack_settings()
                self.last_error = "Falta Screen Capture"
                open_screen_capture_settings()
                self._show_alert(
                    "Falta Grabación de pantalla",
                    "El modo Auto necesita permiso de Grabación de pantalla para detectar el panel Battle.",
                )
                return
            if not self.target_window.is_valid():
                self.auto_attack_enabled = False
                if self.auto_attack_button is not None:
                    self.auto_attack_button.setState_(0)
                self._persist_auto_attack_settings()
                self.last_error = "Sin ventana objetivo"
                self._show_alert(
                    "Sin ventana",
                    "Selecciona la ventana del juego arriba antes de activar auto ataque.",
                )
                return
            self.auto_attack_count = 0
            self._start_auto_attack_timer()
            self.last_event = f"Auto ataque activado ({self._attack_mode_label(mode)})"
            if mode in (ATTACK_MODE_MAP_TILE, ATTACK_MODE_RUNE):
                self.last_tick_reason = (
                    "Calibrá mapa: mouse sobre tu personaje → «Calibrar mapa»"
                )
            else:
                self.last_tick_reason = "Auto ataque ON"
        else:
            self._stop_auto_attack_timer()
            self.last_event = "Auto ataque desactivado"
            self.last_tick_reason = "Auto ataque OFF"
        self.refresh_log()
        self.update_ui()

    def toggleAutoAttack_(self, sender) -> None:
        enabled = bool(sender.state())
        self._set_auto_attack_enabled(enabled)

    @objc.python_method
    def _refresh_target_window_geometry(self) -> None:
        refreshed = refresh_target_window_geometry(self.target_window)
        if refreshed.is_valid() and (
            refreshed.x != self.target_window.x
            or refreshed.y != self.target_window.y
            or refreshed.width != self.target_window.width
            or refreshed.height != self.target_window.height
        ):
            self.target_window = refreshed
            save_target_window(refreshed)

    def calibrateBattle_(self, _sender) -> None:
        if not accessibility_granted():
            open_accessibility_settings()
            self._show_alert("Falta Accesibilidad", "Actívala para calibrar el clic de battle.")
            return
        self._refresh_target_window_geometry()
        if not self.target_window.is_valid():
            self._show_alert("Sin ventana", "Selecciona la ventana del juego arriba.")
            return
        self._show_text_alert(
            "Calibrar battle",
            "1. Poné el mouse sobre el primer monstruo en la lista Battle.\n"
            "2. Pulsá Aceptar (no muevas el mouse).\n\n"
            f"Ventana: {self.target_window.label()}",
        )
        offset = calibrate_battle_offset_from_mouse(self.target_window)
        if offset is None:
            self._show_alert(
                "Fuera de ventana",
                "El mouse no está dentro de la ventana del juego. Repetí el paso.",
            )
            return
        ox, oy = offset
        self.auto_attack_settings.battle_offset_x = ox
        self.auto_attack_settings.battle_offset_y = oy
        self._persist_auto_attack_settings()
        screen_x = ox + self.target_window.x
        screen_y = oy + self.target_window.y
        self.last_event = f"Battle calibrado ({ox}, {oy})"
        self.last_tick_reason = f"Clic en ({screen_x}, {screen_y})"
        debug_log.log(f"battle calibrado offset=({ox},{oy}) screen=({screen_x},{screen_y})")
        self._show_text_alert(
            "Battle calibrado",
            f"Offset guardado: ({ox}, {oy})\n"
            f"Clic en pantalla: ({screen_x}, {screen_y})\n\n"
            "Pulsa «Probar clic» para verificar, luego activa Auto ataque.",
        )
        self.refresh_log()

    def calibrateMapCenter_(self, _sender) -> None:
        if not accessibility_granted():
            open_accessibility_settings()
            self._show_alert("Falta Accesibilidad", "Actívala para calibrar el mapa.")
            return
        self._refresh_target_window_geometry()
        if not self.target_window.is_valid():
            self._show_alert("Sin ventana", "Selecciona la ventana del juego arriba.")
            return
        self._show_text_alert(
            "Calibrar centro del mapa",
            "1. Poné el mouse sobre tu personaje (centro del viewport).\n"
            "2. Pulsá Aceptar (no muevas el mouse).\n\n"
            f"Ventana: {self.target_window.label()}",
        )
        offset = calibrate_map_center_from_mouse(self.target_window)
        if offset is None:
            self._show_alert(
                "Fuera de ventana",
                "El mouse no está dentro de la ventana del juego.",
            )
            return
        ox, oy = offset
        self.auto_attack_settings.map_center_x = ox
        self.auto_attack_settings.map_center_y = oy
        self._persist_auto_attack_settings()
        self.last_event = f"Mapa calibrado ({ox}, {oy})"
        debug_log.log(f"mapa calibrado center=({ox},{oy})")
        self._show_text_alert(
            "Mapa calibrado",
            f"Centro guardado: ({ox}, {oy})\n"
            "Modo «Mapa (.cam)» usará posiciones 0x6A/0x6D para calcular el clic.",
        )
        self.refresh_log()

    def probeAutoAttack_(self, _sender) -> None:
        self._refresh_cam_stats(force=True)
        self._refresh_target_window_geometry()
        report = format_auto_attack_report(
            target=self.target_window,
            tracker=self._visible_creature_tracker(),
            settings=self._auto_attack_settings_for_action(),
            cam_live=self.cam_is_live,
            cam_path=self.cam_hp_watcher.current_cam_path() or self.last_hp_cam_path,
        )
        self.last_event = "Diagnóstico auto ataque"
        debug_log.log("auto-ataque diagnostico:\n" + report.replace("\n", " | "))
        self._show_text_alert("Auto ataque — diagnóstico", report)
        self.refresh_log()

    def testAutoAttackClick_(self, _sender) -> None:
        settings = self._auto_attack_settings_for_action()
        if settings.mode != ATTACK_MODE_INJECT and not accessibility_granted():
            open_accessibility_settings()
            return
        self._refresh_cam_stats(force=True)
        self._refresh_target_window_geometry()
        settings = self._auto_attack_settings_for_action()
        if not self.target_window.is_valid():
            self._show_alert("Sin ventana", "Selecciona la ventana del juego.")
            return
        tracker = self._visible_creature_tracker()
        if tracker is None:
            from client_cam_creatures import VisibleCreatureTracker

            tracker = VisibleCreatureTracker()
        test_settings = AutoAttackSettings(
            enabled=True,
            mode=settings.mode,
            cooldown_ms=settings.cooldown_ms,
            battle_offset_x=settings.battle_offset_x,
            battle_offset_y=settings.battle_offset_y,
            map_center_x=settings.map_center_x,
            map_center_y=settings.map_center_y,
            tile_px=settings.tile_px,
            double_click_battle=settings.double_click_battle,
            attack_key_code=settings.attack_key_code,
            use_attack_key=settings.use_attack_key,
            require_cam_target=False,
            rune_key_code=settings.rune_key_code,
            rune_activate_delay_ms=settings.rune_activate_delay_ms,
            rune_require_battle_target=settings.rune_require_battle_target,
            rune_players_only=settings.rune_players_only,
            rune_return_mouse=settings.rune_return_mouse,
        )
        cam_path = self.cam_hp_watcher.current_cam_path() or self.last_hp_cam_path
        if settings.mode != ATTACK_MODE_INJECT:
            self._focus_game_without_minimize()
            time.sleep(0.15)
        result = perform_auto_attack(
            target=self.target_window,
            tracker=tracker,
            settings=test_settings,
            cam_path=cam_path or None,
        )
        self.last_event = f"Prueba ataque: {result.reason}"
        self.refresh_log()

    def autoAttackTick_(self, _timer) -> None:
        if not self.auto_attack_enabled:
            return
        if self.mouse_recording or self.mouse_replaying or self.recorder_start_timer is not None:
            return
        if not self.auto_attack_lock.acquire(blocking=False):
            return
        threading.Thread(target=self._auto_attack_worker, daemon=True).start()

    @objc.python_method
    def _auto_attack_worker(self) -> None:
        try:
            if not self.auto_attack_enabled:
                return
            self._refresh_cam_stats(force=True)
            self._refresh_target_window_geometry()
            tracker = self._visible_creature_tracker()
            if tracker is None:
                self.last_tick_reason = "Auto ataque: sin tracker .cam"
                debug_log.log("auto-ataque skip: sin tracker .cam")
                return

            settings = self._auto_attack_settings_for_action()

            if settings.mode == ATTACK_MODE_INJECT:
                if settings.require_cam_target and pick_nearest_creature_with_id(tracker) is None:
                    self.last_tick_reason = "Auto ataque: sin creature_id (.cam)"
                    if self.auto_attack_count == 0 or self.auto_attack_count % 10 == 0:
                        debug_log.log("auto-ataque skip: sin creature_id (0x6B/0x6C)")
                    return
            elif settings.mode == ATTACK_MODE_RUNE:
                if (
                    settings.require_cam_target
                    and settings.rune_require_battle_target
                    and tracker.battle_target_id is None
                ):
                    self.last_tick_reason = "Auto ataque: sin battle target id"
                    if self.auto_attack_count == 0 or self.auto_attack_count % 10 == 0:
                        debug_log.log("auto-ataque skip: sin battle target id (modo runa)")
                    return
            elif settings.require_cam_target and not has_attackable_targets(tracker):
                self.last_tick_reason = "Auto ataque: sin objetivos (.cam)"
                if self.auto_attack_count == 0 or self.auto_attack_count % 10 == 0:
                    debug_log.log(
                        f"auto-ataque skip: sin objetivos battle={len(tracker.battle_ids)} "
                        f"criaturas={len(tracker.by_name)} cam_live={int(self.cam_is_live)}"
                    )
                return

            if settings.mode != ATTACK_MODE_INJECT and not self._prepare_game_for_auto_attack():
                self.last_tick_reason = "Auto ataque: otra app al frente"
                if self.auto_attack_count == 0 or self.auto_attack_count % 10 == 0:
                    debug_log.log("auto-ataque skip: otra app al frente (no se envía Space/clic)")
                return
            cam_path = self.cam_hp_watcher.current_cam_path() or self.last_hp_cam_path
            result = perform_auto_attack(
                target=self.target_window,
                tracker=tracker,
                settings=settings,
                cam_path=cam_path or None,
            )
            if result.skipped:
                self.last_tick_reason = f"Auto ataque: {result.reason}"
                debug_log.log(f"auto-ataque skip: {result.reason}")
                return

            self.auto_attack_count += 1
            self.last_auto_attack_at = time.monotonic()
            self.last_event = f"Auto ataque #{self.auto_attack_count}"
            self.last_tick_reason = result.reason
            self.last_error = "—"
            debug_log.log(result.reason)
        except Exception as exc:
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            self.last_event = "Error auto ataque"
            debug_log.log_exception("ERROR auto ataque", exc)
        finally:
            self.auto_attack_lock.release()
            self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)

    def _worker_state_label(self) -> str:
        if self.recorder_start_timer is not None:
            return "Flash naranja (grabando en breve)"
        if self.mouse_recording:
            age = time.monotonic() - self.recording_started_at if self.recording_started_at else 0.0
            return f"Grabando mouse ({age:.2f}s)"
        if self.mouse_replaying:
            age = time.monotonic() - self.last_action_started_at if self.last_action_started_at else 0.0
            return f"Replay mouse ({age:.2f}s)"
        if not self.mana_cast_lock.locked():
            return "Casteo libre"
        age = time.monotonic() - self.last_action_started_at if self.last_action_started_at else 0.0
        return f"Casteo ocupado ({age:.2f}s)"

    def _next_run_token(self) -> int:
        self.run_token += 1
        return self.run_token

    def _is_token_current(self, token: int) -> bool:
        return token == self.run_token


    def update_ui(self) -> None:
        if self.status_label is None or not ns_object_alive(self.status_label):
            self._refresh_cam_stats()
            return

        mode = self.current_mode()
        is_mana = mode == MODE_MANA
        is_healing = mode == MODE_HEALING
        is_rune = mode == MODE_RUNE
        is_hotkeys = mode == MODE_HOTKEYS
        is_recorder = mode == MODE_RECORDER

        if self.title_label is not None:
            mode_titles = {
                MODE_MANA: "Mana — utevo lux",
                MODE_HEALING: "Curación — exura",
                MODE_RUNE: "Runa — blank + spell",
                MODE_HOTKEYS: "Teclas F1–F12",
                MODE_RECORDER: "Grabador de mouse",
            }
            self.title_label.setStringValue_(mode_titles.get(mode, "Ramonia Macro"))
        if self.window is not None:
            self.window.setTitle_(f"Ramonia — {self.current_mode_label()}")

        if self.recorder_start_timer is not None:
            self.status_label.setStringValue_("SALTO")
            self.status_label.setTextColor_(NSColor.systemOrangeColor())
        elif self.mouse_recording:
            self.status_label.setStringValue_("REC")
            self.status_label.setTextColor_(NSColor.systemOrangeColor())
        elif self.mouse_replaying:
            self.status_label.setStringValue_("LOOP")
            self.status_label.setTextColor_(NSColor.systemGreenColor())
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
        elif is_healing:
            stats = self.cam_hp_watcher.stats
            heal_state = "ON" if self.auto_heal_settings.enabled else "OFF"
            self.count_label.setStringValue_(
                f"HP: {stats.hp_label()} · Auto curación {heal_state} · Curas: {self.auto_heal_count}"
            )
        elif is_rune:
            self.count_label.setStringValue_(
                f"Mana: {self.current_visible_mana_text()} ({self.mana_source_label()}) · "
                f"Blanks: {self.rune_blank_count} · Runas: {self.rune_spell_count}"
            )
        elif is_hotkeys:
            self.count_label.setStringValue_(
                "F1–F12 o botón Logout — no hace falta pulsar Iniciar"
            )
        else:
            self.count_label.setStringValue_(
                f"Eventos grabados: {len(self.recorded_mouse_events)} · Vueltas: {self.action_count}"
            )

        if self.mode_hint_label is not None:
            hint = MODE_HINTS.get(mode, "")
            if self.mouse_replaying:
                hint = "Reproduciendo en bucle — pulsa Escape para detener (Detener no funciona en loop)."
            elif self.mouse_recording:
                hint = "Grabando mouse y teclas — pulsa Detener cuando termines."
            elif self.recorder_start_timer is not None:
                hint = "Preparando grabación — flash naranja y salto al juego en breve."
            self.mode_hint_label.setStringValue_(hint)

        if self.perm_acc_badge is not None:
            acc_ok = accessibility_granted()
            self.perm_acc_badge.setStringValue_("Acc ✓" if acc_ok else "Acc ✗")
            self.perm_acc_badge.setTextColor_(
                NSColor.systemGreenColor() if acc_ok else NSColor.systemOrangeColor()
            )

        if self.start_button is not None:
            if is_recorder:
                self.start_button.setTitle_("Reproducir")
                self.start_button.setEnabled_(
                    bool(self.recorded_mouse_events)
                    and not self.mouse_recording
                    and self.recorder_start_timer is None
                    and not self.mouse_replaying
                )
            elif is_hotkeys:
                self.start_button.setTitle_("Iniciar")
                self.start_button.setEnabled_(False)
                self.start_button.setToolTip_("En modo Teclas no hace falta iniciar — usa F1–F12 directamente")
            elif is_healing:
                self.start_button.setTitle_("Iniciar")
                self.start_button.setEnabled_(False)
                self.start_button.setToolTip_(
                    "En modo Curación activa la casilla Auto curación — no hace falta Iniciar"
                )
            elif is_rune:
                self.start_button.setTitle_("Iniciar")
                self.start_button.setEnabled_(
                    not self.active
                    and not self.mouse_recording
                    and self.recorder_start_timer is None
                    and not self.mouse_replaying
                )
                self.start_button.setToolTip_(
                    f"Primero lanza {RUNE_BLANK_SPELL} a {RUNE_BLANK_MANA} mana y luego tu spell al llegar a la mana requerida"
                )
            else:
                self.start_button.setTitle_("Iniciar")
                self.start_button.setEnabled_(
                    not self.active
                    and not self.mouse_recording
                    and self.recorder_start_timer is None
                    and not self.mouse_replaying
                )
        self.stop_button.setEnabled_(
            self.active
            or self.mouse_recording
            or self.recorder_start_timer is not None
            or self.mouse_replaying
        )

        locked = (
            self.active
            or self.mouse_recording
            or self.recorder_start_timer is not None
            or self.mouse_replaying
        )
        if self.mode_popup:
            self.mode_popup.setEnabled_(not locked)
        if self.mode_segment is not None:
            self.mode_segment.setEnabled_(not locked)
        if self.target_window_popup:
            self.target_window_popup.setEnabled_(not locked)
        if self.refresh_windows_button:
            self.refresh_windows_button.setEnabled_(not locked)
        self.key_popup.setEnabled_(False)
        self.key_popup.setHidden_(True)
        if self.key_label:
            self.key_label.setHidden_(True)
        if self.auto_attack_button is not None:
            self.auto_attack_button.setEnabled_(not locked and not is_recorder)
        if self.attack_mode_popup is not None:
            self.attack_mode_popup.setEnabled_(not locked and not is_recorder)
        if self.calibrate_battle_button is not None:
            self.calibrate_battle_button.setEnabled_(not locked and not is_recorder)
        if self.calibrate_map_button is not None:
            self.calibrate_map_button.setEnabled_(not locked and not is_recorder)
        if self.probe_auto_attack_button is not None:
            self.probe_auto_attack_button.setEnabled_(not locked and not is_recorder)
        self._update_attack_mode_ui()
        if self.cfg_card is not None:
            self.cfg_card.setHidden_(is_hotkeys)
        if self.target_card is not None:
            self.target_card.setHidden_(False)
        if self.battle_card is not None:
            self.battle_card.setHidden_(is_hotkeys)
        if self.hotkeys_card is not None:
            self.hotkeys_card.setHidden_(not is_hotkeys)
        for btn in self.hotkey_buttons:
            btn.setEnabled_(not locked and not self.mouse_recording and not self.mouse_replaying)
        if self.hotkey_logout_button is not None:
            self.hotkey_logout_button.setEnabled_(
                not locked and not self.mouse_recording and not self.mouse_replaying
            )
        if self.spell_label:
            if is_healing:
                self.spell_label.setStringValue_("Hechizo")
                self.spell_label.setHidden_(False)
            elif is_rune:
                self.spell_label.setStringValue_("Spell runa")
                self.spell_label.setHidden_(False)
            else:
                self.spell_label.setStringValue_("Conjuro")
                self.spell_label.setHidden_(not is_mana)
        if self.spell_field:
            self.spell_field.setEnabled_(not locked)
            self.spell_field.setHidden_(not (is_mana or is_rune))
        if self.heal_spell_popup is not None:
            self.heal_spell_popup.setEnabled_(not locked)
            self.heal_spell_popup.setHidden_(not is_healing)
        if self.heal_min_hp_label is not None:
            self.heal_min_hp_label.setHidden_(not is_healing)
        if self.heal_min_hp_field is not None:
            self.heal_min_hp_field.setEnabled_(not locked)
            self.heal_min_hp_field.setHidden_(not is_healing)
        if self.heal_delay_label is not None:
            self.heal_delay_label.setHidden_(not is_healing)
        if self.auto_heal_button is not None:
            self.auto_heal_button.setEnabled_(not locked)
            self.auto_heal_button.setHidden_(not is_healing)
        if self.interval_label:
            self.interval_label.setHidden_(is_recorder or is_healing or is_rune)
        if self.heal_delay_label is not None:
            self.heal_delay_label.setHidden_(not is_healing)
        self.interval_field.setEnabled_(not locked)
        self.interval_field.setHidden_(is_recorder or is_rune or (not is_mana and not is_healing))
        if self.min_mana_label:
            self.min_mana_label.setHidden_(not (is_mana or is_rune))
            self.min_mana_label.setStringValue_("Mana spell" if is_rune else "Mana mín.")
        if self.min_mana_field:
            self.min_mana_field.setEnabled_(not locked)
            self.min_mana_field.setHidden_(not (is_mana or is_rune))

        cam_path_ok = bool(self.cam_hp_watcher.current_cam_path())
        if self.cam_study_play_button is not None:
            self.cam_study_play_button.setEnabled_(
                cam_path_ok and not self.cam_study.is_recording
            )
        if self.cam_study_stop_button is not None:
            self.cam_study_stop_button.setEnabled_(self.cam_study.is_recording)
        if self.cam_walk_button is not None:
            other_locked = (
                self.active
                or self.mouse_recording
                or self.mouse_replaying
                or self.cam_study.is_recording
            )
            self.cam_walk_button.setEnabled_(
                cam_path_ok and (self.cam_walk_holding or not other_locked)
            )
            if self.cam_walk_holding:
                title = "Caminando…"
            elif self.cam_walk_in_progress:
                title = "Deteniendo…"
            else:
                title = "3→3←"
            self.cam_walk_button.setTitle_(title)
        step_locked = (
            self.active
            or self.mouse_recording
            or self.mouse_replaying
            or self.cam_study.is_recording
            or self.cam_walk_holding
            or self.cam_walk_in_progress
            or self.cam_step_in_progress
        )
        for step_btn in (self.cam_step_left_button, self.cam_step_right_button):
            if step_btn is not None:
                step_btn.setEnabled_(cam_path_ok and not step_locked)

        if self.battle_section_label is not None:
            if is_mana:
                self.battle_section_label.setStringValue_("Mana (.cam)")
            elif is_healing:
                self.battle_section_label.setStringValue_("Curación (.cam)")
            elif is_rune:
                self.battle_section_label.setStringValue_("Runa (.cam)")
            elif is_hotkeys:
                self.battle_section_label.setStringValue_("Teclas rápidas")
            else:
                self.battle_section_label.setStringValue_("Grabador de mouse")
        if self.calibration_label is not None:
            if is_mana:
                self.calibration_label.setStringValue_(self._cam_mana_summary())
            elif is_healing:
                self.calibration_label.setStringValue_(self._healing_summary())
            elif is_rune:
                self.calibration_label.setStringValue_(self._rune_summary())
            elif is_hotkeys:
                self.calibration_label.setStringValue_("Teclas F1–F12 al juego")
            else:
                self.calibration_label.setStringValue_(self.recorded_mouse_summary())
        if self.detect_button is not None:
            inner = self._panel_inner
            if is_mana or is_healing or is_rune:
                self.detect_button.setHidden_(True)
            else:
                self.detect_button.setHidden_(False)
                self.detect_button.setTitle_("Grabar")
                self.detect_button.setFrame_(NSMakeRect(14, 14, (inner - 28 - GAP) / 2, 32))
        if self.auto_detect_button is not None:
            inner = self._panel_inner
            if is_mana or is_healing or is_rune:
                self.auto_detect_button.setHidden_(False)
                self.auto_detect_button.setEnabled_(not locked)
                self.auto_detect_button.setTitle_("Refrescar .cam")
                self.auto_detect_button.setFrame_(NSMakeRect(14, 50, inner - 28, 32))
            else:
                self.auto_detect_button.setHidden_(True)
        if self.probe_button is not None:
            inner = self._panel_inner
            self.probe_button.setHidden_(False)
            if is_mana or is_healing or is_rune:
                self.probe_button.setTitle_("Probar .cam")
                self.probe_button.setFrame_(NSMakeRect(14, 14, inner - 28, 32))
            elif is_recorder:
                self.probe_button.setTitle_("Borrar")
                self.probe_button.setFrame_(NSMakeRect(14 + (inner - 28 - GAP) / 2 + GAP, 14, (inner - 28 - GAP) / 2, 32))
            else:
                self.probe_button.setHidden_(True)

        if self.warning_label is not None:
            ok = accessibility_granted()
            self.warning_label.setHidden_(ok)
            if not ok:
                self.warning_label.setStringValue_("Falta: Accesibilidad")

        self._refresh_cam_stats()

    def read_interval(self) -> int:
        raw = self.interval_field.stringValue().strip()
        return max(int(raw), 100) if raw.isdigit() else self.interval_ms

    def read_mana_interval(self) -> int:
        return max(self.read_interval(), DEFAULT_MANA_INTERVAL_MS)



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
        if not force and (now - self.last_visible_mana_at) < CAM_STATS_POLL_INTERVAL:
            return self.last_visible_mana

        if not force and (now - self.last_hp_cam_at) < CAM_STATS_POLL_INTERVAL:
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
            "Pulsa Reproducir para repetir"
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
            self.last_tick_reason = "Pulsa Reproducir; Escape detiene el bucle"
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
        self.last_tick_reason = "Detener para parar; luego pulsa Reproducir"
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
            self._show_alert(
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
        if self.window is not None and self._return_focus_minimize:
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

    @objc.python_method
    def _show_window(self) -> None:
        if not ns_object_alive(self.window):
            self.window = None
            app_delegate = AppKit.NSApp.delegate()
            if app_delegate is not None:
                app_delegate._rebuild_main_window_if_needed()
        if self.window is None:
            return
        try:
            self._refresh_window_targets()
            self.window.deminiaturize_(None)
            self.window.makeKeyAndOrderFront_(None)
            AppKit.NSApp.activateIgnoringOtherApps_(True)
            self.last_event = "Ventana mostrada"
            self.last_tick_reason = "Macro al frente"
            debug_log.log("ventana mostrada")
            self.refresh_log()
        except Exception as exc:
            debug_log.log_exception("ERROR mostrar ventana", exc)

    def showWindow_(self, _sender) -> None:
        self._show_window()

    def toggleFromHotkey_(self, _sender) -> None:
        if self.mouse_replaying:
            debug_log.log("hotkey F8 ignorado durante replay (usa Escape)")
            return
        if (
            self.active
            or self.mouse_recording
            or self.recorder_start_timer is not None
        ):
            debug_log.log("hotkey F8 detener")
            self._stop_requested()
            return
        debug_log.log("hotkey F8 iniciar")
        self._start_requested()

    def _start_timer(self, log_message: str) -> None:
        self.active = True
        self.action_count = 0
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


    def detect_(self, _sender) -> None:
        if self.current_mode() == MODE_RECORDER:
            if not accessibility_granted():
                self.last_error = "Falta Accesibilidad"
                open_accessibility_settings()
                self._show_alert(
                    "Falta Accesibilidad",
                    "Activa Ramonia en Privacidad > Accesibilidad para grabar el mouse.",
                )
                return
            self._begin_recorder_sequence()
            return

    def autoDetectMana_(self, _sender) -> None:
        if self.current_mode() not in (MODE_MANA, MODE_HEALING, MODE_RUNE):
            return
        self.last_event = "Refrescar .cam"
        self._refresh_cam_stats(force=True)
        self.refresh_log()
        self._show_text_alert(
            "Stats .cam",
            "\n".join(self._build_cam_status_lines(include_internal=False)),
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
            self._show_text_alert(
                "Prueba .cam — técnico",
                self._build_cam_technical_report(),
            )
            return
        if self.current_mode() == MODE_HEALING:
            self.last_event = "Probar .cam (healing)"
            self._refresh_cam_stats(force=True)
            stats = self.cam_hp_watcher.stats
            self.last_error = "—" if stats.has_hp() else "Sin HP en .cam"
            self.last_tick_reason = self._healing_summary()
            debug_log.log(f"heal probe .cam stats={stats.summary_line()}")
            self._show_text_alert(
                "Prueba .cam — healing",
                "\n".join(
                    [
                        self._healing_summary(),
                        f"Stats: {stats.summary_line()}",
                        f"Auto curación: {'ON' if self.auto_heal_settings.enabled else 'OFF'}",
                        f"Curas enviadas: {self.auto_heal_count}",
                    ]
                ),
            )
            return
        if self.current_mode() == MODE_RUNE:
            self.last_event = "Probar .cam (runa)"
            self._refresh_cam_stats(force=True)
            stats = self.cam_hp_watcher.stats
            mana = stats.mana
            self.last_error = "—" if mana is not None else "Sin mana en .cam"
            self.last_tick_reason = self._rune_summary()
            debug_log.log(f"rune probe .cam mana={mana} stats={stats.summary_line()}")
            self._show_text_alert(
                "Prueba .cam — runa",
                "\n".join(
                    [
                        self._rune_summary(),
                        f"Stats: {stats.summary_line()}",
                        f"Blanks: {self.rune_blank_count}",
                        f"Runas hechas: {self.rune_spell_count}",
                    ]
                ),
            )
            return


    @objc.python_method
    def _start_requested(self) -> None:
        mode_now = self.current_mode()
        if mode_now == MODE_RECORDER:
            if self.mouse_replaying or self.mouse_recording or self.recorder_start_timer is not None:
                return
        elif self.active:
            return

        self.mode = mode_now
        self.last_event = f"Click Iniciar ({self.current_mode_label()})"
        self.last_tick_reason = "Validando requisitos"
        spell_label = self.current_rune_text() if mode_now == MODE_RUNE else self.current_mana_text()
        debug_log.log(
            f"START click modo={self.current_mode_label()} intervalo={self.read_interval()} "
            f"conjuro={spell_label!r}"
        )

        if not accessibility_granted():
            self.last_error = "Falta Accesibilidad"
            debug_log.log("START bloqueado: falta Accesibilidad")
            open_accessibility_settings()
            self._show_alert("Falta Accesibilidad", "Activa Ramonia en Privacidad > Accesibilidad.")
            return

        if self.current_mode() == MODE_RECORDER:
            if not self.recorded_mouse_events:
                self.last_error = "Sin grabacion"
                self._show_alert(
                    "Sin grabacion",
                    "Primero pulsa Grabar, usa mouse y teclas en el juego, Detener y luego Reproducir.",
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
            if self._require_background_target("Modo mana", show_alert=True) is None:
                self.refresh_log()
                return
            if not self._ensure_cam_mana():
                self.last_error = "Sin mana en .cam"
                debug_log.log("START mana bloqueado: sin .cam / 0xA0")
                self._show_alert(
                    "Sin datos .cam",
                    "Activa grabacion CAM en el cliente, entra al personaje y vuelve a intentar.",
                )
                return
            self._refresh_cam_stats(force=True)
            if not self.cam_is_live:
                self.last_error = "CAM sin trafico nuevo"
                debug_log.log("START mana bloqueado: CAM congelado")
                self._show_alert(
                    "CAM no está en vivo",
                    "El archivo .cam no recibe tráfico nuevo.\n\n"
                    "Los stats del macro no coinciden con el juego (ej. mana 145 vs 79).\n\n"
                    "Inicia una grabación CAM nueva en el cliente (no replay) y verifica "
                    "que el byte offset sube mientras juegas.",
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
            return

        if self.current_mode() == MODE_RUNE:
            if self._require_background_target("Modo runa", show_alert=True) is None:
                self.refresh_log()
                return
            rune_spell = self.current_rune_text()
            rune_mana = self.read_rune_mana()
            if not rune_spell:
                self.last_error = "Falta spell"
                self._show_alert(
                    "Falta spell de runa",
                    "Escribe el spell de la runa antes de iniciar.",
                )
                return
            if not self._ensure_cam_mana():
                self.last_error = "Sin mana en .cam"
                debug_log.log("START runa bloqueado: sin .cam / 0xA0")
                self._show_alert(
                    "Sin datos .cam",
                    "Activa grabacion CAM en el cliente, entra al personaje y vuelve a intentar.",
                )
                return
            self._refresh_cam_stats(force=True)
            if not self.cam_is_live:
                self.last_error = "CAM sin trafico nuevo"
                debug_log.log("START runa bloqueado: CAM congelado")
                self._show_alert(
                    "CAM no está en vivo",
                    "El archivo .cam no recibe tráfico nuevo.\n\n"
                    "Inicia una grabación CAM nueva en el cliente y verifica "
                    "que el byte offset sube mientras juegas.",
                )
                return
            self._next_run_token()
            self.interval_ms = DEFAULT_MANA_INTERVAL_MS
            self.rune_text = rune_spell
            self.rune_mana = rune_mana
            self.rune_waiting_spell = False
            self.rune_blank_count = 0
            self.rune_spell_count = 0
            self.last_error = "—"
            self._start_timer(
                f"INICIAR runa spell={self.rune_text} blank={RUNE_BLANK_SPELL} mana_spell={self.rune_mana}"
            )
            return


    def start_(self, _sender) -> None:
        self._start_requested()

    def _halt_macro_activity(self, reason: str = "Macro detenida") -> None:
        if self.active:
            debug_log.log(f"DETENER acciones={self.action_count}")
        self._next_run_token()
        self.active = False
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

    @objc.python_method
    def _stop_requested(self) -> None:
        if self.recorder_start_timer is not None:
            self._cancel_recorder_pending_start("Preparacion cancelada")
            return
        if self.mouse_recording:
            self._finish_mouse_recording("Grabación lista — pulsa Reproducir")
            return
        if self.mouse_replaying:
            debug_log.log("stop_ ignorado durante replay (usa Escape)")
            return
        self._halt_macro_activity(f"Detenido con {self.action_count} acciones")
        self.refresh_log()

    def stop_(self, _sender) -> None:
        self._stop_requested()

    def logoutGame_(self, _sender) -> None:
        if not accessibility_granted():
            self.last_error = "Falta Accesibilidad"
            open_accessibility_settings()
            self._show_alert(
                "Falta Accesibilidad",
                "Activa Ramonia en Privacidad > Accesibilidad para enviar logout al juego.",
            )
            return
        if self._require_background_target("Logout manual", show_alert=True) is None:
            self.refresh_log()
            return

        alert = NSAlert.alloc().init()
        alert.setMessageText_("Logout del juego")
        alert.setInformativeText_(
            "Detiene el macro y envia Ctrl+L al juego.\n"
            "Activa la ventana del juego un instante, envia la tecla y devuelve el foco al macro."
        )
        alert.addButtonWithTitle_("Logout")
        alert.addButtonWithTitle_("Cancelar")
        alert.setAlertStyle_(NSAlertStyleWarning)
        if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
            return

        if self.mouse_replaying:
            self._finish_mouse_replay("Replay detenido para logout")
        elif self.active or self.mouse_recording:
            self._halt_macro_activity("Detenido antes de logout")

        self.last_event = "Enviando logout (Ctrl+L)"
        self.last_tick_reason = "Logout al juego"
        debug_log.log("logout Ctrl+L al cliente")
        self.refresh_log()

        def _send_logout() -> None:
            try:
                ok = self._send_game_input_with_focus(
                    logout_from_game_global,
                    action="Logout manual",
                )
                if ok:
                    self.last_error = "—"
                    self.last_event = "Logout enviado (Ctrl+L)"
                    debug_log.log("logout Ctrl+L enviado con pulso de foco")
                else:
                    self.last_event = "No se pudo enviar logout"
            except Exception as exc:
                self.last_error = f"{exc.__class__.__name__}: {exc}"
                self.last_event = "Error en logout"
                debug_log.log_exception("ERROR logout", exc)
            self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshLog:", None, False)

        threading.Thread(target=_send_logout, daemon=True).start()

    def pressGameHotkey_(self, sender) -> None:
        key_code = int(sender.tag())
        name = str(sender.title())
        self.last_event = f"Hotkey {name}..."
        self.last_tick_reason = f"Enviando {name} al juego"
        debug_log.log(f"hotkey trigger {name}")
        threading.Thread(target=self._send_game_hotkey, args=(key_code, name), daemon=True).start()
        self.refresh_log()

    def pressGameLogout_(self, _sender) -> None:
        self.last_event = "Logout..."
        self.last_tick_reason = "Enviando Ctrl+L al juego"
        debug_log.log("hotkey logout trigger")
        threading.Thread(target=self._send_game_logout, daemon=True).start()
        self.refresh_log()

    @objc.python_method
    def _send_game_logout(self) -> None:
        try:
            ok = self._send_game_input_with_focus(
                logout_from_game_global,
                action="Logout teclas",
            )
            if ok:
                self.last_error = "—"
                self.last_event = "Logout enviado (Ctrl+L)"
                debug_log.log("hotkey logout Ctrl+L enviado con pulso de foco")
            else:
                self.last_event = "No se pudo enviar logout"
        except Exception as exc:
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            self.last_event = "Error logout"
            debug_log.log_exception("ERROR hotkey logout", exc)
        self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshLog:", None, False)

    @objc.python_method
    def _send_game_hotkey(self, key_code: int, name: str) -> None:
        if not accessibility_granted():
            self.last_error = "Falta Accesibilidad"
            self.last_event = f"No se pudo enviar {name}"
            self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshLog:", None, False)
            return
        try:
            pid = self._require_background_target(f"Hotkey {name}")
            if pid is None:
                return
            press_key(key_code, pid=pid)
            self.last_event = f"Hotkey {name} enviada al juego"
            self.last_error = "—"
            debug_log.log(
                f"hotkey {name} code={key_code} background={'si' if pid is not None else 'no'}"
            )
        except Exception as exc:
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            self.last_event = f"Error hotkey {name}"
            debug_log.log_exception(f"ERROR hotkey {name}", exc)
        self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshLog:", None, False)

    def quitFromEscape_(self, _sender) -> None:
        debug_log.log("Escape — cerrando app")
        self._stop_requested()
        AppKit.NSApp.terminate_(None)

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
        if self.mode == MODE_RUNE:
            if not self.mana_cast_lock.acquire(blocking=False):
                age = time.monotonic() - self.last_action_started_at if self.last_action_started_at else 0.0
                self.busy_skip_count += 1
                self.last_tick_reason = f"Tick runa saltado: worker ocupado {age:.2f}s"
                return
            self.busy_skip_count = 0
            self.slow_worker_warned = False
            self.last_tick_reason = f"Worker runa lanzado tick={self.tick_counter}"
            threading.Thread(target=self._cast_rune_spell_cycle, args=(token,), daemon=True).start()
            return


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
            if not self.cam_is_live:
                self.last_action_finished_at = time.monotonic()
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
                self.last_tick_reason = "CAM congelado — stats desactualizados"
                self.last_event = "No se lanza conjuro (CAM sin trafico nuevo)"
                self.last_error = "Inicia grabacion CAM en vivo"
                debug_log.log(f"mana skip cam-stale duracion={self.last_action_ms}ms")
                return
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
            pid = self._require_background_target(f"Mana {spell}")
            if pid is None:
                return
            cast_spell(spell, pid=pid)
            if not self._is_token_current(token):
                return
            self.last_action_finished_at = time.monotonic()
            self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
            self.action_count += 1
            self.last_tick_reason = f"Conjuro enviado mana {mana} via {mana_source} ({self.last_action_ms} ms)"
            self.last_event = f"Mana {spell} OK ({mana}, {mana_source})"
            self.last_error = "—"
            debug_log.log(
                f"mana ok conjuro={spell} mana={mana} duracion={self.last_action_ms}ms "
                f"total={self.action_count} background={'si' if pid is not None else 'no'}"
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

    def _cast_rune_spell_cycle(self, token: int) -> None:
        try:
            if not self._is_token_current(token):
                return
            rune_spell = self.rune_text
            rune_mana = self.rune_mana
            self.last_action_started_at = time.monotonic()
            self.last_event = "Leyendo mana para runa"
            debug_log.log(
                f"runa start spell={rune_spell!r} mana_spell={rune_mana} "
                f"esperando_spell={self.rune_waiting_spell} tick={self.tick_counter}"
            )
            self._refresh_cam_stats(force=True)
            mana, mana_source = self._read_mana_for_cast()
            self.last_visible_mana = mana
            self.last_visible_mana_at = time.monotonic()
            if not self.cam_is_live:
                self.last_action_finished_at = time.monotonic()
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
                self.last_tick_reason = "CAM congelado — stats desactualizados"
                self.last_event = "No se hace runa (CAM sin trafico nuevo)"
                self.last_error = "Inicia grabacion CAM en vivo"
                debug_log.log(f"runa skip cam-stale duracion={self.last_action_ms}ms")
                return
            if mana is None:
                self.last_action_finished_at = time.monotonic()
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
                self.last_tick_reason = "Sin mana en .cam"
                self.last_event = "No se pudo leer mana"
                self.last_error = "Activa grabacion CAM en el cliente"
                debug_log.log(f"runa skip no-read duracion={self.last_action_ms}ms")
                return

            if self.rune_waiting_spell:
                if mana < rune_mana:
                    self.last_action_finished_at = time.monotonic()
                    self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
                    self.last_tick_reason = f"Esperando mana spell: {mana} < {rune_mana}"
                    self.last_event = f"Blank listo; esperando {rune_mana} mana"
                    self.last_error = f"Mana actual {mana}"
                    debug_log.log(
                        f"runa wait spell actual={mana} minimo={rune_mana} duracion={self.last_action_ms}ms"
                    )
                    return
                self.last_event = f"Lanzando spell de runa {rune_spell} con mana {mana} ({mana_source})"
                pid = self._require_background_target(f"Runa {rune_spell}")
                if pid is None:
                    return
                cast_spell(rune_spell, pid=pid)
                if not self._is_token_current(token):
                    return
                self.last_action_finished_at = time.monotonic()
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
                self.action_count += 1
                self.rune_spell_count += 1
                self.rune_waiting_spell = False
                self.last_tick_reason = f"Spell runa enviado con mana {mana} ({self.last_action_ms} ms)"
                self.last_event = f"Runa {rune_spell} OK ({mana}, {mana_source})"
                self.last_error = "—"
                debug_log.log(
                    f"runa spell ok spell={rune_spell!r} mana={mana} duracion={self.last_action_ms}ms "
                    f"runas={self.rune_spell_count} background={'si' if pid is not None else 'no'}"
                )
                return

            if mana < RUNE_BLANK_MANA:
                self.last_action_finished_at = time.monotonic()
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
                self.last_tick_reason = f"Esperando {RUNE_BLANK_MANA} mana para {RUNE_BLANK_SPELL}: {mana}"
                self.last_event = f"Esperando mana para {RUNE_BLANK_SPELL}"
                self.last_error = f"Mana actual {mana}"
                debug_log.log(
                    f"runa wait blank actual={mana} minimo={RUNE_BLANK_MANA} duracion={self.last_action_ms}ms"
                )
                return

            self.last_event = f"Lanzando {RUNE_BLANK_SPELL} con mana {mana} ({mana_source})"
            pid = self._require_background_target(RUNE_BLANK_SPELL)
            if pid is None:
                return
            cast_spell(RUNE_BLANK_SPELL, pid=pid)
            if not self._is_token_current(token):
                return
            self.last_action_finished_at = time.monotonic()
            self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
            self.action_count += 1
            self.rune_blank_count += 1
            self.rune_waiting_spell = True
            self.last_tick_reason = f"{RUNE_BLANK_SPELL} enviado; ahora espera {rune_mana} mana"
            self.last_event = f"Blank OK ({mana}, {mana_source})"
            self.last_error = "—"
            debug_log.log(
                f"runa blank ok mana={mana} duracion={self.last_action_ms}ms blanks={self.rune_blank_count} "
                f"background={'si' if pid is not None else 'no'}"
            )
        except Exception as exc:
            self.last_action_finished_at = time.monotonic()
            if self.last_action_started_at:
                self.last_action_ms = int((self.last_action_finished_at - self.last_action_started_at) * 1000)
            self.last_tick_reason = "Error en worker runa"
            self.last_event = "Fallo creando runa"
            self.last_error = f"{exc.__class__.__name__}: {exc}"
            debug_log.log_exception("ERROR runa", exc)
        finally:
            self.mana_cast_lock.release()
            self.performSelectorOnMainThread_withObject_waitUntilDone_("refreshUi:", None, False)


    def _view_is_visible(self, view) -> bool:
        if view is None:
            return False
        try:
            return not bool(view.isHidden())
        except Exception:
            return False

    @objc.python_method
    def _resize_scroll_document(self, scroll, width: float, height: float) -> None:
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

    def relayoutPanelWidth_height_(self, view_width: float, view_height: float) -> None:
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
        extra = max(0.0, panel_h - LAYOUT_BASE_H)
        cam_h = CAM_LOG_H + extra
        inner = w - 2 * MARGIN
        self._panel_inner = inner

        self.ui_panel.setFrame_(NSMakeRect(0, 0, w, panel_h))

        y = panel_h - MARGIN

        y -= 40
        if self.title_label:
            self.title_label.setFrame_(NSMakeRect(MARGIN, y, min(260.0, inner - 180.0), 36))
        if self.status_label:
            self.status_label.setFrame_(NSMakeRect(MARGIN + inner - 88, y + 2, 88, 20))
        if self.perm_acc_badge:
            self.perm_acc_badge.setFrame_(NSMakeRect(MARGIN + inner - 180, y + 4, 44, 16))

        y -= GAP + MODE_TABS_H
        if self.mode_card:
            self.mode_card.setFrame_(NSMakeRect(MARGIN, y, inner, MODE_TABS_H))
        if self.mode_segment:
            self.mode_segment.setFrame_(NSMakeRect(14, 6, inner - 28, MODE_TABS_H - 12))

        y -= GAP + MODE_HINT_H
        if self.mode_hint_label:
            self.mode_hint_label.setFrame_(NSMakeRect(MARGIN, y, inner, MODE_HINT_H))

        y -= GAP + 44
        btn_w = (inner - GAP) / 2
        if self.start_button:
            self.start_button.setFrame_(NSMakeRect(MARGIN, y, btn_w, 44))
        if self.stop_button:
            self.stop_button.setFrame_(NSMakeRect(MARGIN + btn_w + GAP, y, btn_w, 44))

        y -= GAP + 20
        if self.count_label:
            self.count_label.setFrame_(NSMakeRect(MARGIN, y, inner, 20))

        y -= GAP + STATS_CAM_H
        if self.hp_card:
            self.hp_card.setFrame_(NSMakeRect(MARGIN, y, inner, STATS_CAM_H))
        if self.hp_value_label:
            self.hp_value_label.setFrame_(NSMakeRect(14, STATS_CAM_H - 54, inner - 28, 20))
        if self.hp_pos_label:
            self.hp_pos_label.setFrame_(NSMakeRect(14, STATS_CAM_H - 74, inner - 28, 18))
        if self.hp_region_label:
            self.hp_region_label.setFrame_(NSMakeRect(14, STATS_CAM_H - 92, inner - 28, 18))
        if self.hp_status_field:
            self.hp_status_field.setFrame_(NSMakeRect(14, 8, max(80.0, inner - 28), 24))
        if self.player_guard_button:
            self.player_guard_button.setFrame_(NSMakeRect(inner - 238, STATS_CAM_H - 28, 224, 22))

        y -= GAP + cam_h
        if self.cam_log_card:
            self.cam_log_card.setFrame_(NSMakeRect(MARGIN, y, inner, cam_h))
        btn_y = cam_h - 30
        for btn, bx, bw in (
            (self.cam_walk_button, 14, 80),
            (self.cam_step_left_button, 100, 28),
            (self.cam_step_right_button, 132, 28),
            (self.cam_study_play_button, inner - 422, 56),
            (self.cam_study_stop_button, inner - 358, 56),
            (self.open_players_button, inner - 294, 72),
            (self.open_cam_events_button, inner - 214, 72),
            (self.copy_cam_log_button, inner - 134, 56),
            (self.clear_cam_log_button, inner - 70, 56),
        ):
            if btn is not None:
                btn.setFrame_(NSMakeRect(bx, btn_y, bw, 22))
        if self.cam_protocol_scroll is not None:
            cam_scroll_h = max(36.0, cam_h - 40)
            cam_scroll_w = max(80.0, inner - 28)
            self.cam_protocol_scroll.setFrame_(NSMakeRect(14, 10, cam_scroll_w, cam_scroll_h))
            self._resize_scroll_document(self.cam_protocol_scroll, cam_scroll_w, max(36.0, cam_h - 44))

        y -= GAP + TARGET_CARD_H
        if self.target_card:
            self.target_card.setFrame_(NSMakeRect(MARGIN, y, inner, TARGET_CARD_H))
        if self.target_window_popup:
            self.target_window_popup.setFrame_(NSMakeRect(14, 8, inner - 28 - 110, 28))
        if self.refresh_windows_button:
            self.refresh_windows_button.setFrame_(NSMakeRect(inner - 96, 8, 82, 28))

        y -= GAP + CFG_CARD_H
        if self.cfg_card:
            self.cfg_card.setFrame_(NSMakeRect(MARGIN, y, inner, CFG_CARD_H))
        field_w = max(110.0, (inner - 28 - 2 * GAP) / 3)
        label_y = CFG_CARD_H - 30
        col1_x = 14.0
        col2_x = col1_x + field_w + GAP
        col3_x = col1_x + 2 * (field_w + GAP)
        interval_x = col3_x if self.current_mode() == MODE_HEALING else col2_x
        min_mana_x = col2_x if self.current_mode() == MODE_RUNE else col3_x
        if self.key_popup:
            self.key_popup.setFrame_(NSMakeRect(-200, -200, 1, 1))
        if self.key_label:
            self.key_label.setFrame_(NSMakeRect(-200, -200, 1, 1))
        if self.spell_field:
            self.spell_field.setFrame_(NSMakeRect(col1_x, CFG_CARD_H - 58, field_w, 28))
        if self.spell_label:
            self.spell_label.setFrame_(NSMakeRect(col1_x, label_y, field_w, 20))
        if self.interval_field:
            self.interval_field.setFrame_(NSMakeRect(interval_x, CFG_CARD_H - 58, field_w, 28))
        if self.interval_label:
            self.interval_label.setFrame_(NSMakeRect(interval_x, label_y, field_w, 20))
        if self.heal_spell_popup:
            self.heal_spell_popup.setFrame_(NSMakeRect(col1_x, CFG_CARD_H - 58, field_w, 28))
        if self.heal_min_hp_field:
            self.heal_min_hp_field.setFrame_(NSMakeRect(col2_x, CFG_CARD_H - 58, field_w, 28))
        if self.heal_min_hp_label:
            self.heal_min_hp_label.setFrame_(NSMakeRect(col2_x, label_y, field_w, 20))
        if self.heal_delay_label:
            self.heal_delay_label.setFrame_(NSMakeRect(col3_x, label_y, field_w, 20))
        if self.auto_heal_button:
            self.auto_heal_button.setFrame_(NSMakeRect(14, MODE_SECTION_H - 78, 220, 22))
        if self.min_mana_field:
            self.min_mana_field.setFrame_(NSMakeRect(min_mana_x, CFG_CARD_H - 58, field_w, 28))
        if self.min_mana_label:
            self.min_mana_label.setFrame_(NSMakeRect(min_mana_x, label_y, field_w, 20))

        y -= GAP + MODE_SECTION_H
        if self.battle_card:
            self.battle_card.setFrame_(NSMakeRect(MARGIN, y, inner, MODE_SECTION_H))
        if self.hotkeys_card:
            self.hotkeys_card.setFrame_(NSMakeRect(MARGIN, y, inner, MODE_SECTION_H))
            cols = 4
            gap = 8.0
            hk_btn_w = max(48.0, (inner - 28 - gap * (cols - 1)) / cols)
            btn_h = 32.0
            for index, btn in enumerate(self.hotkey_buttons):
                row = index // cols
                col = index % cols
                bx = 14 + col * (hk_btn_w + gap)
                by = MODE_SECTION_H - 58 - row * (btn_h + 6)
                btn.setFrame_(NSMakeRect(bx, by, hk_btn_w, btn_h))
            if self.hotkey_logout_button:
                self.hotkey_logout_button.setFrame_(NSMakeRect(inner - 114, MODE_SECTION_H - 30, 100, 26))
        if self.calibration_label:
            self.calibration_label.setFrame_(NSMakeRect(14, MODE_SECTION_H - 42, inner - 28, 20))
        bat_btn_w = max(48.0, (inner - 28 - GAP) / 2)
        if self._view_is_visible(self.detect_button):
            self.detect_button.setFrame_(NSMakeRect(14, 14, bat_btn_w, 32))
        if self._view_is_visible(self.auto_detect_button):
            ay = 50 if self.mode in (MODE_MANA, MODE_HEALING, MODE_RUNE) else 14
            aw = inner - 28 if self.mode in (MODE_MANA, MODE_HEALING, MODE_RUNE) else bat_btn_w
            ax = 14 if self.mode in (MODE_MANA, MODE_HEALING, MODE_RUNE) else 14 + bat_btn_w + GAP
            self.auto_detect_button.setFrame_(NSMakeRect(ax, ay, aw, 32))
        if self._view_is_visible(self.probe_button):
            if self.mode in (MODE_MANA, MODE_HEALING, MODE_RUNE):
                self.probe_button.setFrame_(NSMakeRect(14, 14, inner - 28, 32))
            else:
                self.probe_button.setFrame_(NSMakeRect(14 + bat_btn_w + GAP, 14, bat_btn_w, 32))

        y -= GAP + FOOTER_H
        if self.footer_card:
            self.footer_card.setFrame_(NSMakeRect(MARGIN, y, inner, FOOTER_H))
        footer_btn_w = max(100.0, (inner - 28 - 3 * GAP) / 4)
        if self.open_debug_button:
            self.open_debug_button.setFrame_(NSMakeRect(14, 6, footer_btn_w, 24))
        if self.open_aim_button:
            self.open_aim_button.setFrame_(
                NSMakeRect(14 + footer_btn_w + GAP, 6, footer_btn_w, 24)
            )
        if self.open_general_log_button:
            self.open_general_log_button.setFrame_(
                NSMakeRect(14 + 2 * (footer_btn_w + GAP), 6, footer_btn_w, 24)
            )
        if self.footer_acc_button:
            self.footer_acc_button.setFrame_(
                NSMakeRect(14 + 3 * (footer_btn_w + GAP), 6, footer_btn_w, 24)
            )

        y -= GAP + 22
        if self.warning_label:
            self.warning_label.setFrame_(NSMakeRect(MARGIN, y, inner, 22))

    @objc.python_method
    def _show_alert(self, title: str, text: str) -> None:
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

    @objc.python_method
    def _copy_text_to_pasteboard(self, text: str) -> None:
        pasteboard = NSPasteboard.generalPasteboard()
        pasteboard.clearContents()
        pasteboard.setString_forType_(text, NSPasteboardTypeString)

    @objc.python_method
    def _show_text_alert(self, title: str, text: str) -> None:
        self.last_event = f"Reporte: {title}"
        self.last_tick_reason = f"{len(text.splitlines())} lineas tecnicas"
        self.last_error = "—"
        debug_log.log(f"reporte tecnico abierto titulo={title} lineas={len(text.splitlines())}")
        if self.window is not None:
            self.window.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)

        alert = NSAlert.alloc().init()
        alert.setMessageText_(title)
        alert.setInformativeText_(
            "Salida tecnica completa. Puedes hacer scroll y copiar el contenido."
        )
        alert.setAlertStyle_(NSAlertStyleInformational)

        scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(0, 0, 860, 520))
        scroll.setHasVerticalScroller_(True)
        scroll.setHasHorizontalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        scroll.setBorderType_(NSBezelBorder)

        text_view = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, 840, 500))
        text_view.setEditable_(False)
        text_view.setSelectable_(True)
        text_view.setRichText_(False)
        text_view.setImportsGraphics_(False)
        text_view.setHorizontallyResizable_(True)
        text_view.setVerticallyResizable_(True)
        text_view.setFont_(NSFont.monospacedSystemFontOfSize_weight_(11, 0.0))
        text_view.setString_(text)
        scroll.setDocumentView_(text_view)
        alert.setAccessoryView_(scroll)

        alert.addButtonWithTitle_("Copiar")
        alert.addButtonWithTitle_("OK")
        response = alert.runModal()
        if response == AppKit.NSAlertFirstButtonReturn:
            self._copy_text_to_pasteboard(text)
            debug_log.log(f"reporte tecnico copiado titulo={title} lineas={len(text.splitlines())}")
        self.refresh_log()

    def showAlertWithTitle_andText_(self, title: str, text: str) -> None:
        self._show_alert(title, text)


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
        self.controller._remember_external_application(front)
        self._build_menu()
        self._build_window()
        self.controller._refresh_window_targets()
        self._install_hotkeys()
        self.controller._start_cam_stats_timer()
        self.controller.ui_timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            CAM_STATS_POLL_INTERVAL, self.controller, "refreshUi:", None, True
        )
        Foundation.NSRunLoop.currentRunLoop().addTimer_forMode_(
            self.controller.ui_timer, Foundation.NSRunLoopCommonModes
        )
        debug_log.clear()
        debug_log.set_ui_callback(self.controller._receive_log_line)
        self.controller.refresh_log()
        if not accessibility_granted():
            open_accessibility_settings()
        debug_log.log(f"App iniciada — modo {self.controller.current_mode_label()}")
        guard_on = self.controller.player_guard_settings.enabled
        debug_log.log(
            f"player guard al arrancar: {'ON' if guard_on else 'OFF'} · "
            f"accesibilidad={'OK' if accessibility_granted() else 'FALTA'}"
        )
        if guard_on:
            self.controller._snapshot_player_guard_baseline()
        self.controller._sync_auto_attack_key_popup()
        self.controller._sync_attack_mode_popup()
        self.controller._update_attack_mode_ui()
        self.controller._apply_auto_heal_settings_to_ui()
        if self.controller.auto_heal_settings.enabled:
            self.controller._start_cam_stats_timer()
        if self.controller.auto_attack_enabled and self.controller.target_window.is_valid():
            self.controller._start_auto_attack_timer()
        AppKit.NSApp.activateIgnoringOtherApps_(True)

    def applicationShouldTerminateAfterLastWindowClosed_(self, _sender) -> bool:
        return False

    def applicationShouldHandleReopen_hasVisibleWindows_(self, _sender, _flag) -> bool:
        try:
            self._rebuild_main_window_if_needed()
            self.controller._show_window()
        except Exception as exc:
            debug_log.log_exception("ERROR reopen dock", exc)
        return True

    def _rebuild_main_window_if_needed(self) -> None:
        if ns_object_alive(self.window) and ns_object_alive(self.controller.window):
            return
        debug_log.log("reconstruyendo ventana principal (referencia invalida)")
        if self._resize_debounce_timer is not None:
            self._resize_debounce_timer.invalidate()
            self._resize_debounce_timer = None
        if ns_object_alive(self.window):
            self.window.setDelegate_(None)
        self.window = None
        self.root_scroll = None
        if self.controller is not None:
            self.controller.window = None
        self._build_window()
        self.controller._refresh_window_targets()

    def applicationWillTerminate_(self, _notification) -> None:
        if self._resize_debounce_timer is not None:
            self._resize_debounce_timer.invalidate()
            self._resize_debounce_timer = None
        if self.window is not None:
            self.window.setDelegate_(None)
        if self.controller.ui_timer is not None:
            self.controller.ui_timer.invalidate()
            self.controller.ui_timer = None
        self.controller._stop_cam_stats_timer()
        self.controller._stop_players_live_timer()
        self.controller._stop_auto_attack_timer()
        if self.workspace_center is not None:
            self.workspace_center.removeObserver_(self)
        if self.global_key_monitor is not None:
            AppKit.NSEvent.removeMonitor_(self.global_key_monitor)
            self.global_key_monitor = None
        if self.local_key_monitor is not None:
            AppKit.NSEvent.removeMonitor_(self.local_key_monitor)
            self.local_key_monitor = None
        self.controller._stop_requested()

    def workspaceDidActivateApplication_(self, notification) -> None:
        info = notification.userInfo()
        if info is None:
            return
        app = info.objectForKey_(AppKit.NSWorkspaceApplicationKey)
        self.controller._remember_external_application(app)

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
        if key_code == RECORDER_STOP_LOOP_KEY:
            self.controller.performSelectorOnMainThread_withObject_waitUntilDone_(
                "quitFromEscape:", None, False
            )
            return True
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
        diag_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Diagnóstico…", "showDebugWindow:", "")
        diag_item.setTarget_(self.controller)
        menu.addItem_(diag_item)
        aim_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("AIM externo…", "showAimWindow:", "")
        aim_item.setTarget_(self.controller)
        menu.addItem_(aim_item)
        general_log_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            "Log general…", "showGeneralLogWindow:", ""
        )
        general_log_item.setTarget_(self.controller)
        menu.addItem_(general_log_item)
        menu.addItem_(NSMenuItem.separatorItem())
        logout_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Logout del juego", "logoutGame:", "")
        logout_item.setTarget_(self.controller)
        menu.addItem_(logout_item)
        menu.addItem_(NSMenuItem.separatorItem())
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
        self.controller.relayoutPanelWidth_height_(self._pending_layout_w, self._pending_layout_h)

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
        self.window.setTitle_("Ramonia Macro")
        self.window.setMinSize_((WIN_MIN_W, WIN_MIN_H))
        self.window.setReleasedWhenClosed_(False)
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

        panel = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, WIN_W, LAYOUT_BASE_H))
        scroll.setDocumentView_(panel)

        content = panel
        ctrl = self.controller
        ctrl.window = self.window
        ctrl.ui_panel = panel
        ctrl.ui_scroll = scroll
        y = LAYOUT_BASE_H - MARGIN

        y -= 40
        title = label("Ramonia Macro", MARGIN, y, 260, size=20, bold=True)
        ctrl.title_label = title
        content.addSubview_(title)
        st = label("PAUSADO", MARGIN + INNER - 88, y + 2, 88, size=13, bold=True)
        st.setAlignment_(NSTextAlignmentCenter)
        ctrl.status_label = st
        content.addSubview_(st)
        acc_badge = label("Acc ✗", MARGIN + INNER - 180, y + 4, 44, size=10, bold=True)
        acc_badge.setAlignment_(NSTextAlignmentCenter)
        ctrl.perm_acc_badge = acc_badge
        content.addSubview_(acc_badge)

        y -= GAP + MODE_TABS_H
        mode_card = card(content, MARGIN, y, INNER, MODE_TABS_H)
        ctrl.mode_card = mode_card
        seg = NSSegmentedControl.alloc().initWithFrame_(NSMakeRect(14, 6, INNER - 28, MODE_TABS_H - 12))
        seg.setSegmentCount_(len(MODE_OPTIONS))
        for index, tab_label in enumerate(MODE_TAB_LABELS):
            seg.setLabel_forSegment_(tab_label, index)
        seg.setSelectedSegment_(0)
        seg.setTarget_(ctrl)
        seg.setAction_("modeSegmentChanged:")
        ctrl.mode_segment = seg
        mode_card.addSubview_(seg)
        mp = NSPopUpButton.alloc().initWithFrame_(NSMakeRect(-200, -200, 1, 1))
        for mode_label, _mode_value in MODE_OPTIONS:
            mp.addItemWithTitle_(mode_label)
        mp.selectItemAtIndex_(0)
        mp.setHidden_(True)
        ctrl.mode_popup = mp
        content.addSubview_(mp)

        y -= GAP + MODE_HINT_H
        hint = label(MODE_HINTS[MODE_MANA], MARGIN, y, INNER, size=11, secondary=True)
        ctrl.mode_hint_label = hint
        content.addSubview_(hint)

        y -= GAP + 44
        btn_w = (INNER - GAP) / 2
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

        logout_btn = NSButton.alloc().initWithFrame_(NSMakeRect(-200, -200, 1, 1))
        logout_btn.setHidden_(True)
        logout_btn.setTarget_(ctrl)
        logout_btn.setAction_("logoutGame:")
        ctrl.logout_button = logout_btn
        content.addSubview_(logout_btn)

        y -= GAP + 20
        cnt = label("Lanzamientos: 0", MARGIN, y, INNER, size=13)
        ctrl.count_label = cnt
        content.addSubview_(cnt)

        y -= GAP + STATS_CAM_H
        hp_card = card(content, MARGIN, y, INNER, STATS_CAM_H)
        ctrl.hp_card = hp_card
        hp_card.addSubview_(
            label("Estado del personaje (.cam)", 14, STATS_CAM_H - 24, 240, size=12, secondary=True)
        )
        player_guard = NSButton.alloc().initWithFrame_(NSMakeRect(INNER - 238, STATS_CAM_H - 28, 224, 22))
        player_guard.setButtonType_(NSButtonTypeSwitch)
        player_guard.setTitle_("Auto logout al ver jugador")
        player_guard.setFont_(NSFont.systemFontOfSize_(11))
        player_guard.setTarget_(ctrl)
        player_guard.setAction_("togglePlayerGuard_:")
        if ctrl.player_guard_settings.enabled:
            player_guard.setState_(1)
        hp_card.addSubview_(player_guard)
        ctrl.player_guard_button = player_guard

        hp_val = label("HP — · Mana —", 14, STATS_CAM_H - 54, INNER - 28, size=12, bold=True)
        ctrl.hp_value_label = hp_val
        hp_card.addSubview_(hp_val)
        hp_pos = label("Posición: —", 14, STATS_CAM_H - 74, INNER - 28, size=11, bold=True)
        ctrl.hp_pos_label = hp_pos
        hp_card.addSubview_(hp_pos)
        hp_zone = label("Nv — · Exp — · ML —", 14, STATS_CAM_H - 92, INNER - 28, size=10, secondary=True)
        ctrl.hp_region_label = hp_zone
        hp_card.addSubview_(hp_zone)
        hp_status = NSTextField.alloc().initWithFrame_(NSMakeRect(14, 8, INNER - 28, 24))
        hp_status.setEditable_(False)
        hp_status.setSelectable_(True)
        hp_status.setBezeled_(True)
        hp_status.setDrawsBackground_(True)
        hp_status.setFont_(NSFont.systemFontOfSize_(11))
        hp_status.setStringValue_(
            "Activa grabación CAM en el cliente para ver HP, mana y jugadores cercanos."
        )
        ctrl.hp_status_field = hp_status
        hp_card.addSubview_(hp_status)

        y -= GAP + CAM_LOG_H
        cam_log_card = card(content, MARGIN, y, INNER, CAM_LOG_H)
        ctrl.cam_log_card = cam_log_card
        cam_log_card.addSubview_(
            label("Actividad y protocolo (.cam)", 14, CAM_LOG_H - 24, 180, size=12, secondary=True)
        )
        walk_btn = HoldWalkButton.alloc().initWithFrame_(NSMakeRect(14, CAM_LOG_H - 30, 80, 22))
        walk_btn.setTitle_("3→3←")
        walk_btn.setBezelStyle_(NSBezelStyleRounded)
        walk_btn.setFont_(NSFont.systemFontOfSize_(11))
        walk_btn.setTarget_(ctrl)
        walk_btn.setToolTip_(
            "Mantené el mouse apretado: 3→ + 3← en bucle. "
            "Soltá el botón del mouse en cualquier lugar para parar."
        )
        cam_log_card.addSubview_(walk_btn)
        ctrl.cam_walk_button = walk_btn

        step_left_btn = NSButton.alloc().initWithFrame_(NSMakeRect(100, CAM_LOG_H - 30, 28, 22))
        step_left_btn.setTitle_("←")
        step_left_btn.setBezelStyle_(NSBezelStyleRounded)
        step_left_btn.setFont_(NSFont.systemFontOfSize_(11))
        step_left_btn.setTarget_(ctrl)
        step_left_btn.setAction_("stepWalkLeft:")
        step_left_btn.setToolTip_("Un paso a la izquierda (confirmado por .cam)")
        cam_log_card.addSubview_(step_left_btn)
        ctrl.cam_step_left_button = step_left_btn

        step_right_btn = NSButton.alloc().initWithFrame_(NSMakeRect(132, CAM_LOG_H - 30, 28, 22))
        step_right_btn.setTitle_("→")
        step_right_btn.setBezelStyle_(NSBezelStyleRounded)
        step_right_btn.setFont_(NSFont.systemFontOfSize_(11))
        step_right_btn.setTarget_(ctrl)
        step_right_btn.setAction_("stepWalkRight:")
        step_right_btn.setToolTip_("Un paso a la derecha (confirmado por .cam)")
        cam_log_card.addSubview_(step_right_btn)
        ctrl.cam_step_right_button = step_right_btn

        study_play_btn = NSButton.alloc().initWithFrame_(NSMakeRect(INNER - 422, CAM_LOG_H - 30, 56, 22))
        study_play_btn.setTitle_("Grabar")
        study_play_btn.setBezelStyle_(NSBezelStyleRounded)
        study_play_btn.setFont_(NSFont.systemFontOfSize_(11))
        study_play_btn.setTarget_(ctrl)
        study_play_btn.setAction_("startCamStudy:")
        cam_log_card.addSubview_(study_play_btn)
        ctrl.cam_study_play_button = study_play_btn

        study_stop_btn = NSButton.alloc().initWithFrame_(NSMakeRect(INNER - 358, CAM_LOG_H - 30, 56, 22))
        study_stop_btn.setTitle_("Parar")
        study_stop_btn.setBezelStyle_(NSBezelStyleRounded)
        study_stop_btn.setFont_(NSFont.systemFontOfSize_(11))
        study_stop_btn.setTarget_(ctrl)
        study_stop_btn.setAction_("stopCamStudy:")
        cam_log_card.addSubview_(study_stop_btn)
        ctrl.cam_study_stop_button = study_stop_btn

        players_btn = NSButton.alloc().initWithFrame_(NSMakeRect(INNER - 294, CAM_LOG_H - 30, 72, 22))
        players_btn.setTitle_("Jugadores")
        players_btn.setBezelStyle_(NSBezelStyleRounded)
        players_btn.setFont_(NSFont.systemFontOfSize_(11))
        players_btn.setTarget_(ctrl)
        players_btn.setAction_("showPlayersWindow:")
        cam_log_card.addSubview_(players_btn)
        ctrl.open_players_button = players_btn

        open_cam_btn = NSButton.alloc().initWithFrame_(NSMakeRect(INNER - 214, CAM_LOG_H - 30, 72, 22))
        open_cam_btn.setTitle_("Eventos CAM")
        open_cam_btn.setBezelStyle_(NSBezelStyleRounded)
        open_cam_btn.setFont_(NSFont.systemFontOfSize_(11))
        open_cam_btn.setTarget_(ctrl)
        open_cam_btn.setAction_("showCamEventsWindow:")
        cam_log_card.addSubview_(open_cam_btn)
        ctrl.open_cam_events_button = open_cam_btn

        copy_cam_btn = NSButton.alloc().initWithFrame_(NSMakeRect(INNER - 134, CAM_LOG_H - 30, 56, 22))
        copy_cam_btn.setTitle_("Copiar")
        copy_cam_btn.setBezelStyle_(NSBezelStyleRounded)
        copy_cam_btn.setFont_(NSFont.systemFontOfSize_(11))
        copy_cam_btn.setTarget_(ctrl)
        copy_cam_btn.setAction_("copyCamLog:")
        cam_log_card.addSubview_(copy_cam_btn)
        ctrl.copy_cam_log_button = copy_cam_btn

        clear_log_btn = NSButton.alloc().initWithFrame_(NSMakeRect(INNER - 70, CAM_LOG_H - 30, 56, 22))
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
        cam_log_view.setRichText_(False)
        cam_log_view.setImportsGraphics_(False)
        cam_log_view.setVerticallyResizable_(True)
        cam_log_view.setHorizontallyResizable_(False)
        cam_log_view.setFont_(NSFont.monospacedSystemFontOfSize_weight_(10, 0.0))
        cam_scroll.setHasVerticalScroller_(True)
        cam_scroll.setAutohidesScrollers_(True)
        cam_scroll.setDocumentView_(cam_log_view)
        cam_log_card.addSubview_(cam_scroll)
        ctrl.cam_protocol_scroll = cam_scroll
        ctrl.cam_log_view = cam_log_view

        y -= GAP + TARGET_CARD_H
        target_card = card(content, MARGIN, y, INNER, TARGET_CARD_H)
        ctrl.target_card = target_card
        target_card.addSubview_(label("Ventana del juego", 14, TARGET_CARD_H - 28, 180, size=12, secondary=True))
        tw = NSPopUpButton.alloc().initWithFrame_(NSMakeRect(14, 8, INNER - 28 - 110, 28))
        tw.addItemWithTitle_("Foco actual")
        tw.setTarget_(ctrl)
        tw.setAction_("targetWindowChanged:")
        ctrl.target_window_popup = tw
        target_card.addSubview_(tw)

        refresh_targets = NSButton.alloc().initWithFrame_(NSMakeRect(INNER - 96, 8, 82, 28))
        refresh_targets.setTitle_("Actualizar")
        refresh_targets.setBezelStyle_(NSBezelStyleRounded)
        refresh_targets.setTarget_(ctrl)
        refresh_targets.setAction_("refreshWindowTargets:")
        ctrl.refresh_windows_button = refresh_targets
        target_card.addSubview_(refresh_targets)

        y -= GAP + CFG_CARD_H
        cfg = card(content, MARGIN, y, INNER, CFG_CARD_H)
        ctrl.cfg_card = cfg
        cfg.addSubview_(label("Configuración del modo", 14, CFG_CARD_H - 24, 180, size=12, secondary=True))
        cfg_field_w = (INNER - 28 - 2 * GAP) / 3
        cfg_col2_x = 14 + cfg_field_w + GAP
        cfg_col3_x = 14 + 2 * (cfg_field_w + GAP)
        key_label = label("Tecla ataque", 14, CFG_CARD_H - 30, 100, secondary=True)
        key_label.setHidden_(True)
        ctrl.key_label = key_label
        cfg.addSubview_(key_label)
        kp = NSPopUpButton.alloc().initWithFrame_(NSMakeRect(14, CFG_CARD_H - 58, 120, 28))
        for name, _ in KEY_OPTIONS:
            kp.addItemWithTitle_(name)
        kp.setHidden_(True)
        ctrl.key_popup = kp
        cfg.addSubview_(kp)

        spell_label = label("Conjuro", 14, CFG_CARD_H - 30, 100, secondary=True)
        ctrl.spell_label = spell_label
        cfg.addSubview_(spell_label)
        spell = field(14, CFG_CARD_H - 58, cfg_field_w, DEFAULT_MANA_TEXT)
        ctrl.spell_field = spell
        cfg.addSubview_(spell)

        interval_label = label("Intervalo (ms)", cfg_col2_x, CFG_CARD_H - 30, 110, secondary=True)
        ctrl.interval_label = interval_label
        cfg.addSubview_(interval_label)
        iv = field(cfg_col2_x, CFG_CARD_H - 58, cfg_field_w, str(DEFAULT_MANA_INTERVAL_MS))
        iv.setTarget_(ctrl)
        iv.setAction_("healSettingsChanged:")
        ctrl.interval_field = iv
        cfg.addSubview_(iv)

        min_mana_label = label("Mana mín.", cfg_col2_x, CFG_CARD_H - 30, 110, secondary=True)
        ctrl.min_mana_label = min_mana_label
        cfg.addSubview_(min_mana_label)
        min_mana_field = field(cfg_col2_x, CFG_CARD_H - 58, cfg_field_w, str(DEFAULT_MANA_THRESHOLD))
        ctrl.min_mana_field = min_mana_field
        cfg.addSubview_(min_mana_field)

        heal_spell_popup = NSPopUpButton.alloc().initWithFrame_(NSMakeRect(14, CFG_CARD_H - 58, cfg_field_w, 28))
        for title, _value in HEAL_SPELL_OPTIONS:
            heal_spell_popup.addItemWithTitle_(title)
        heal_spell_popup.setTarget_(ctrl)
        heal_spell_popup.setAction_("healSettingsChanged:")
        heal_spell_popup.setHidden_(True)
        cfg.addSubview_(heal_spell_popup)
        ctrl.heal_spell_popup = heal_spell_popup

        heal_min_hp_label = label("HP mín. (%)", cfg_col2_x, CFG_CARD_H - 30, 110, secondary=True)
        heal_min_hp_label.setHidden_(True)
        ctrl.heal_min_hp_label = heal_min_hp_label
        cfg.addSubview_(heal_min_hp_label)
        heal_min_hp_field = field(cfg_col2_x, CFG_CARD_H - 58, cfg_field_w, str(DEFAULT_MIN_HP_PERCENT))
        heal_min_hp_field.setTarget_(ctrl)
        heal_min_hp_field.setAction_("healSettingsChanged:")
        heal_min_hp_field.setHidden_(True)
        ctrl.heal_min_hp_field = heal_min_hp_field
        cfg.addSubview_(heal_min_hp_field)

        heal_delay_label = label("Delay (ms)", cfg_col3_x, CFG_CARD_H - 30, 110, secondary=True)
        heal_delay_label.setHidden_(True)
        ctrl.heal_delay_label = heal_delay_label
        cfg.addSubview_(heal_delay_label)

        y -= GAP + MODE_SECTION_H
        bat = card(content, MARGIN, y, INNER, MODE_SECTION_H)
        ctrl.battle_card = bat
        battle_label = label("Acciones del modo", 14, MODE_SECTION_H - 22, 160, size=12, secondary=True)
        ctrl.battle_section_label = battle_label
        bat.addSubview_(battle_label)
        auto_heal_btn = NSButton.alloc().initWithFrame_(NSMakeRect(14, MODE_SECTION_H - 78, 220, 22))
        auto_heal_btn.setButtonType_(NSButtonTypeSwitch)
        auto_heal_btn.setTitle_("Auto curación")
        auto_heal_btn.setFont_(NSFont.systemFontOfSize_(11))
        auto_heal_btn.setTarget_(ctrl)
        auto_heal_btn.setAction_("toggleAutoHeal_:")
        auto_heal_btn.setHidden_(True)
        if ctrl.auto_heal_settings.enabled:
            auto_heal_btn.setState_(1)
        bat.addSubview_(auto_heal_btn)
        ctrl.auto_heal_button = auto_heal_btn
        cal = label("—", 14, MODE_SECTION_H - 42, INNER - 28, size=11, secondary=True)
        ctrl.calibration_label = cal
        bat.addSubview_(cal)

        hotkeys_card = card(content, MARGIN, y, INNER, MODE_SECTION_H)
        hotkeys_card.setHidden_(True)
        ctrl.hotkeys_card = hotkeys_card
        hotkeys_card.addSubview_(label("Teclas de función", 14, MODE_SECTION_H - 22, 140, size=12, secondary=True))
        hotkeys_card.addSubview_(
            label(
                "Asigna acciones en el cliente (ej. cura en F1) y pulsa para enviar.",
                14,
                MODE_SECTION_H - 42,
                INNER - 28,
                size=10,
                secondary=True,
            )
        )
        hk_cols = 4
        hk_gap = 8
        hk_btn_w = (INNER - 28 - hk_gap * (hk_cols - 1)) / hk_cols
        hk_btn_h = 32
        for index, (name, code) in enumerate(FUNCTION_KEY_OPTIONS):
            row = index // hk_cols
            col = index % hk_cols
            hx = 14 + col * (hk_btn_w + hk_gap)
            hy = MODE_SECTION_H - 58 - row * (hk_btn_h + 6)
            hk_btn = NSButton.alloc().initWithFrame_(NSMakeRect(hx, hy, hk_btn_w, hk_btn_h))
            hk_btn.setTitle_(name)
            hk_btn.setTag_(code)
            hk_btn.setBezelStyle_(NSBezelStyleRounded)
            hk_btn.setFont_(NSFont.boldSystemFontOfSize_(12))
            hk_btn.setTarget_(ctrl)
            hk_btn.setAction_("pressGameHotkey:")
            hotkeys_card.addSubview_(hk_btn)
            ctrl.hotkey_buttons.append(hk_btn)

        logout_hotkey_btn = NSButton.alloc().initWithFrame_(NSMakeRect(INNER - 114, MODE_SECTION_H - 30, 100, 26))
        logout_hotkey_btn.setTitle_("Logout")
        logout_hotkey_btn.setBezelStyle_(NSBezelStyleRounded)
        logout_hotkey_btn.setFont_(NSFont.boldSystemFontOfSize_(12))
        logout_hotkey_btn.setTarget_(ctrl)
        logout_hotkey_btn.setAction_("pressGameLogout:")
        hotkeys_card.addSubview_(logout_hotkey_btn)
        ctrl.hotkey_logout_button = logout_hotkey_btn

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

        y -= GAP + FOOTER_H
        footer_card = card(content, MARGIN, y, INNER, FOOTER_H)
        ctrl.footer_card = footer_card
        debug_btn = NSButton.alloc().initWithFrame_(NSMakeRect(14, 6, 100, 24))
        debug_btn.setTitle_("Diagnóstico…")
        debug_btn.setBezelStyle_(NSBezelStyleRounded)
        debug_btn.setFont_(NSFont.systemFontOfSize_(11))
        debug_btn.setTarget_(ctrl)
        debug_btn.setAction_("showDebugWindow:")
        footer_card.addSubview_(debug_btn)
        ctrl.open_debug_button = debug_btn

        aim_btn = NSButton.alloc().initWithFrame_(NSMakeRect(124, 6, 108, 24))
        aim_btn.setTitle_("AIM externo")
        aim_btn.setBezelStyle_(NSBezelStyleRounded)
        aim_btn.setFont_(NSFont.boldSystemFontOfSize_(11))
        aim_btn.setTarget_(ctrl)
        aim_btn.setAction_("showAimWindow:")
        footer_card.addSubview_(aim_btn)
        ctrl.open_aim_button = aim_btn

        general_log_btn = NSButton.alloc().initWithFrame_(NSMakeRect(242, 6, 120, 24))
        general_log_btn.setTitle_("Log general…")
        general_log_btn.setBezelStyle_(NSBezelStyleRounded)
        general_log_btn.setFont_(NSFont.systemFontOfSize_(11))
        general_log_btn.setTarget_(ctrl)
        general_log_btn.setAction_("showGeneralLogWindow:")
        footer_card.addSubview_(general_log_btn)
        ctrl.open_general_log_button = general_log_btn

        acc_footer = NSButton.alloc().initWithFrame_(NSMakeRect(372, 6, 110, 24))
        acc_footer.setTitle_("Accesibilidad")
        acc_footer.setBezelStyle_(NSBezelStyleRounded)
        acc_footer.setFont_(NSFont.systemFontOfSize_(11))
        acc_footer.setTarget_(ctrl)
        acc_footer.setAction_("requestAccessibility:")
        footer_card.addSubview_(acc_footer)
        ctrl.footer_acc_button = acc_footer

        y -= GAP + 22
        warn = label("Falta permiso de Accesibilidad", MARGIN, y, INNER, size=11)
        warn.setTextColor_(NSColor.systemOrangeColor())
        ctrl.warning_label = warn
        content.addSubview_(warn)

        cv_frame = cv.frame()
        ctrl.relayoutPanelWidth_height_(cv_frame.size.width, cv_frame.size.height)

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
