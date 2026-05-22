from __future__ import annotations

import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable

KEY_CODES: dict[str, int] = {
    "f1": 122,
    "f2": 120,
    "f3": 99,
    "f4": 118,
    "f5": 96,
    "f6": 97,
    "f7": 98,
    "f8": 100,
    "f9": 101,
    "f10": 109,
    "f11": 103,
    "f12": 111,
    "space": 49,
    "enter": 36,
    "tab": 48,
}

KEY_OPTIONS = list(KEY_CODES.keys()) + [str(d) for d in range(1, 10)]


@dataclass
class MacroConfig:
    action_key: str = "f1"
    interval_ms: int = 1000


def press_key(key_name: str) -> bool:
    key = key_name.strip().lower()
    if len(key) == 1:
        script = f'tell application "System Events" to keystroke "{key}"'
        subprocess.run(["osascript", "-e", script], check=False)
        return True

    code = KEY_CODES.get(key)
    if code is None:
        return False

    script = f'tell application "System Events" to key code {code}'
    subprocess.run(["osascript", "-e", script], check=False)
    return True


class MacroEngine:
    def __init__(
        self,
        config: MacroConfig | None = None,
        on_press: Callable[[], None] | None = None,
        on_state_change: Callable[[bool], None] | None = None,
    ) -> None:
        self.config = config or MacroConfig()
        self.on_press = on_press
        self.on_state_change = on_state_change
        self.active = False
        self.running = False
        self.press_count = 0
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            self.running = True
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            was_active = self.active
            self.running = False
            self.active = False
        if was_active and self.on_state_change:
            self.on_state_change(False)

    def set_active(self, active: bool) -> None:
        with self._lock:
            if self.active == active:
                return
            self.active = active
        if self.on_state_change:
            self.on_state_change(active)

    def toggle(self) -> None:
        self.set_active(not self.active)

    def _loop(self) -> None:
        while self.running:
            if self.active:
                if press_key(self.config.action_key):
                    self.press_count += 1
                    if self.on_press:
                        self.on_press()
                time.sleep(max(self.config.interval_ms, 50) / 1000.0)
            else:
                time.sleep(0.05)
