#!/usr/bin/python3
"""Interfaz gráfica para el macro básico de Ramonia (macOS)."""

from __future__ import annotations

import sys

try:
    import tkinter as tk
    from tkinter import messagebox, ttk
except Exception as exc:  # pragma: no cover - fallback de arranque
    print("No se pudo cargar la interfaz gráfica (tkinter).")
    print(f"Error: {exc}")
    print()
    print("Prueba con el Python del sistema:")
    print("  /usr/bin/python3 macro_gui.py")
    sys.exit(1)

from macro_core import KEY_OPTIONS, MacroConfig, MacroEngine


class MacroApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Ramonia Macro")
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.config = MacroConfig()
        self.engine = MacroEngine(
            self.config,
            on_press=self.on_macro_press,
            on_state_change=self.on_state_change,
        )
        self.engine.start()

        self._build_ui()
        self._refresh_status()

    def _build_ui(self) -> None:
        pad = {"padx": 12, "pady": 6}

        frame = ttk.Frame(self.root, padding=16)
        frame.grid(row=0, column=0, sticky="nsew")

        ttk.Label(frame, text="Ramonia Macro", font=("", 16, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8)
        )

        self.status_label = ttk.Label(frame, text="Estado: PAUSADO", font=("", 12))
        self.status_label.grid(row=1, column=0, columnspan=2, sticky="w", **pad)

        ttk.Label(frame, text="Tecla del juego").grid(row=2, column=0, sticky="w", **pad)
        self.key_var = tk.StringVar(value=self.config.action_key)
        self.key_combo = ttk.Combobox(
            frame,
            textvariable=self.key_var,
            values=KEY_OPTIONS,
            state="readonly",
            width=12,
        )
        self.key_combo.grid(row=2, column=1, sticky="ew", **pad)
        self.key_combo.bind("<<ComboboxSelected>>", self.on_config_change)

        ttk.Label(frame, text="Intervalo (ms)").grid(row=3, column=0, sticky="w", **pad)
        self.interval_var = tk.StringVar(value=str(self.config.interval_ms))
        self.interval_entry = ttk.Entry(frame, textvariable=self.interval_var, width=14)
        self.interval_entry.grid(row=3, column=1, sticky="ew", **pad)
        self.interval_entry.bind("<FocusOut>", self.on_config_change)
        self.interval_entry.bind("<Return>", self.on_config_change)

        btn_frame = ttk.Frame(frame)
        btn_frame.grid(row=4, column=0, columnspan=2, pady=(10, 4))

        self.start_btn = ttk.Button(btn_frame, text="Iniciar", command=self.start_macro, width=12)
        self.start_btn.grid(row=0, column=0, padx=4)

        self.stop_btn = ttk.Button(btn_frame, text="Detener", command=self.stop_macro, width=12)
        self.stop_btn.grid(row=0, column=1, padx=4)

        self.count_label = ttk.Label(frame, text="Pulsaciones: 0")
        self.count_label.grid(row=5, column=0, columnspan=2, sticky="w", **pad)

        hint = (
            "1. Abre Ramonia y entra al juego.\n"
            "2. Enfoca la ventana del juego.\n"
            "3. Pulsa Iniciar aquí.\n\n"
            "Si no funciona: Ajustes > Privacidad > Accesibilidad\n"
            "y permite Terminal o Cursor."
        )
        ttk.Label(frame, text=hint, foreground="#555555", justify="left").grid(
            row=6, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )

        frame.columnconfigure(1, weight=1)

    def on_config_change(self, _event: object | None = None) -> None:
        if self.engine.active:
            return

        key = self.key_var.get().strip().lower()
        if key:
            self.config.action_key = key

        raw_interval = self.interval_var.get().strip()
        if raw_interval.isdigit():
            interval = int(raw_interval)
            if interval >= 50:
                self.config.interval_ms = interval
            else:
                self.interval_var.set("50")
                self.config.interval_ms = 50

    def start_macro(self) -> None:
        self.on_config_change()
        if self.config.action_key not in KEY_OPTIONS:
            messagebox.showerror("Error", f"Tecla no válida: {self.config.action_key}")
            return
        self.engine.set_active(True)
        self._set_config_enabled(False)

    def stop_macro(self) -> None:
        self.engine.set_active(False)
        self._set_config_enabled(True)

    def _set_config_enabled(self, enabled: bool) -> None:
        state = "readonly" if enabled else "disabled"
        self.key_combo.configure(state=state)
        self.interval_entry.configure(state="normal" if enabled else "disabled")

    def on_macro_press(self) -> None:
        self.root.after(0, self._update_count)

    def on_state_change(self, active: bool) -> None:
        self.root.after(0, lambda: self._refresh_status(active))

    def _update_count(self) -> None:
        self.count_label.configure(text=f"Pulsaciones: {self.engine.press_count}")

    def _refresh_status(self, active: bool | None = None) -> None:
        if active is None:
            active = self.engine.active

        if active:
            self.status_label.configure(text="Estado: ACTIVO", foreground="#1a7f37")
            self.start_btn.configure(state="disabled")
            self.stop_btn.configure(state="normal")
        else:
            self.status_label.configure(text="Estado: PAUSADO", foreground="#666666")
            self.start_btn.configure(state="normal")
            self.stop_btn.configure(state="disabled")

        self._set_config_enabled(not active)
        self._update_count()

    def on_close(self) -> None:
        self.engine.stop()
        self.root.destroy()


def main() -> None:
    try:
        root = tk.Tk()
    except Exception as exc:
        print("Tkinter no arrancó en este Python.")
        print(f"Error: {exc}")
        print()
        print("Usa el lanzador incluido:")
        print("  ./run.sh")
        print("o:")
        print("  /usr/bin/python3 macro_gui.py")
        sys.exit(1)

    MacroApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
