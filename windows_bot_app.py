#!/usr/bin/env python3
"""App Windows — Calibrar y atacar + ventana Logs (debug multi-agente)."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

from aim_window import open_aim_window
from aim_progress import probe_rune_attack
from windows_debug_agents import build_debug_report
from windows_inject_service import BotState, WindowsInjectService
from windows_parallel_agents import CalibrationOutcome

AGENT_IDS = ("A0", "A1", "A2", "A3", "A4a", "A4b", "A4c", "A4d")


class DebugLogsWindow:
    """Ventana de debug completo — agentes A0–A7 + A4* calibración."""

    def __init__(self, root: tk.Tk, app: RamoniaBotApp) -> None:
        self.app = app
        self.win = tk.Toplevel(root)
        self.win.title("Ramonia Bot — Logs / Debug")
        self.win.geometry("920x640")
        self.win.minsize(640, 400)
        self._auto_refresh = tk.BooleanVar(value=True)
        self._refresh_job: str | None = None
        self._build()
        self.refresh()
        self.win.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build(self) -> None:
        toolbar = ttk.Frame(self.win, padding=8)
        toolbar.pack(fill=tk.X)

        ttk.Button(toolbar, text="Actualizar", command=self.refresh).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(toolbar, text="Copiar todo", command=self.copy_all).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Checkbutton(
            toolbar,
            text="Auto-actualizar (2 s)",
            variable=self._auto_refresh,
            command=self._schedule_refresh,
        ).pack(side=tk.LEFT, padx=(12, 0))
        ttk.Button(toolbar, text="Cerrar", command=self.on_close).pack(side=tk.RIGHT)

        ttk.Label(
            self.win,
            text="Informe multi-agente: calibración A4*, CAM, Frida, worker. "
            "Compará con la ESPECIFICACIÓN CALIBRACIÓN en el texto.",
            wraplength=880,
            padding=(8, 0),
        ).pack(anchor=tk.W)

        self.text = scrolledtext.ScrolledText(
            self.win,
            font=("Consolas", 9),
            wrap=tk.NONE,
            state=tk.DISABLED,
        )
        self.text.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

    def refresh(self) -> None:
        def _work() -> None:
            try:
                report = build_debug_report(
                    service=self.app.service,
                    frida_log=self.app.service.log_history,
                    quick_audit=True,
                )
            except Exception as exc:
                report = f"ERROR generando informe:\n{exc}"
            self.win.after(0, lambda: self._show(report))

        threading.Thread(target=_work, daemon=True).start()

    def _show(self, report: str) -> None:
        if not self.win.winfo_exists():
            return
        self.text.configure(state=tk.NORMAL)
        self.text.delete("1.0", tk.END)
        self.text.insert(tk.END, report)
        self.text.see("1.0")
        self.text.configure(state=tk.DISABLED)
        self._schedule_refresh()

    def _schedule_refresh(self) -> None:
        if self._refresh_job is not None:
            self.win.after_cancel(self._refresh_job)
            self._refresh_job = None
        if self._auto_refresh.get() and self.win.winfo_exists():
            self._refresh_job = self.win.after(2000, self.refresh)

    def copy_all(self) -> None:
        content = self.text.get("1.0", tk.END)
        self.win.clipboard_clear()
        self.win.clipboard_append(content)
        messagebox.showinfo("Copiado", "Informe copiado al portapapeles.", parent=self.win)

    def on_close(self) -> None:
        if self._refresh_job is not None:
            self.win.after_cancel(self._refresh_job)
        self.app._debug_window = None
        self.win.destroy()


class RamoniaBotApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self._debug_window: DebugLogsWindow | None = None
        self._aim_window = None
        self.root.title("Ramonia Bot")
        self.root.minsize(480, 520)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._agent_labels: dict[str, ttk.Label] = {}
        self.service = WindowsInjectService(
            on_status=self._on_status_threadsafe,
            on_log=self._on_log_threadsafe,
            on_calibration=self._on_calibration_threadsafe,
        )
        self._build_ui()
        self._refresh_buttons()

    def _build_ui(self) -> None:
        pad = {"padx": 16, "pady": 6}
        frame = ttk.Frame(self.root, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frame, text="Ramonia Bot", font=("Segoe UI", 16, "bold")).pack(
            anchor=tk.W, **pad
        )

        # Banner calibración éxito / fallo
        self.cal_banner = tk.Label(
            frame,
            text="Sin calibrar — abrí Ramonia con CAM activo.",
            font=("Segoe UI", 10, "bold"),
            fg="#555",
            bg="#f0f0f0",
            padx=10,
            pady=8,
            anchor=tk.W,
            justify=tk.LEFT,
            wraplength=420,
        )
        self.cal_banner.pack(fill=tk.X, padx=16, pady=(0, 4))

        self.status_var = tk.StringVar(value="Listo — abrí Ramonia con CAM activo.")
        self.status_label = ttk.Label(
            frame,
            textvariable=self.status_var,
            font=("Segoe UI", 11),
            wraplength=420,
        )
        self.status_label.pack(anchor=tk.W, **pad)

        self.state_label = ttk.Label(frame, text="Estado: inactivo", foreground="#666")
        self.state_label.pack(anchor=tk.W, padx=16)

        # Panel agentes paralelos
        agents_frame = ttk.LabelFrame(frame, text="Agentes (paralelo A0–A3, luego A4*)", padding=8)
        agents_frame.pack(fill=tk.X, padx=16, pady=(4, 8))
        grid = ttk.Frame(agents_frame)
        grid.pack(fill=tk.X)
        for i, aid in enumerate(AGENT_IDS):
            row, col = divmod(i, 4)
            lbl = ttk.Label(grid, text=f"{aid}: —", font=("Consolas", 8))
            lbl.grid(row=row, column=col, sticky=tk.W, padx=4, pady=1)
            self._agent_labels[aid] = lbl

        btn_row = ttk.Frame(frame)
        btn_row.pack(fill=tk.X, padx=16, pady=(4, 8))

        self.calibrate_btn = ttk.Button(
            btn_row,
            text="Calibrar / Iniciar",
            command=self.on_calibrate_and_attack,
            width=18,
        )
        self.calibrate_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.stop_btn = ttk.Button(
            btn_row,
            text="Detener",
            command=self.on_stop,
            width=10,
            state=tk.DISABLED,
        )
        self.stop_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.logs_btn = ttk.Button(
            btn_row,
            text="Logs",
            command=self.on_open_logs,
            width=10,
        )
        self.logs_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.aim_btn = ttk.Button(
            btn_row,
            text="AIM",
            command=self.on_open_aim,
            width=8,
        )
        self.aim_btn.pack(side=tk.LEFT)

        opts = ttk.Frame(frame)
        opts.pack(anchor=tk.W, padx=16, pady=4)
        self.mobs_only_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            opts,
            text="Solo monstruos (no jugadores)",
            variable=self.mobs_only_var,
        ).pack(anchor=tk.W)

        self.auto_attack_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            opts,
            text="Atacar automáticamente (al calibrar OK, inicia el worker)",
            variable=self.auto_attack_var,
            command=self.on_auto_attack_toggle,
        ).pack(anchor=tk.W, pady=(2, 0))

        ttk.Label(frame, text="Actividad reciente", font=("Segoe UI", 10, "bold")).pack(
            anchor=tk.W, padx=16, pady=(8, 0)
        )
        self.log_box = scrolledtext.ScrolledText(
            frame,
            height=10,
            font=("Consolas", 9),
            state=tk.DISABLED,
            wrap=tk.WORD,
        )
        self.log_box.pack(fill=tk.BOTH, expand=True, padx=16, pady=8)

        hint = (
            "1. Abrí Ramonia, logueate y activá CAM.\n"
            "2. «Calibrar / Iniciar» — agentes A0–A3 en paralelo, luego A4.\n"
            "3. «AIM» — ventana exclusiva para setear y probar runa target.\n"
            "4. Al terminar verás éxito o fallo arriba; con «Atacar automáticamente» sigue solo."
        )
        ttk.Label(frame, text=hint, foreground="#555", justify=tk.LEFT).pack(
            anchor=tk.W, padx=16, pady=(0, 8)
        )

    def _on_status_threadsafe(self, message: str) -> None:
        self.root.after(0, lambda: self._apply_status(message))

    def _on_log_threadsafe(self, line: str) -> None:
        self.root.after(0, lambda: self._append_log(line))

    def _on_calibration_threadsafe(self, outcome: CalibrationOutcome) -> None:
        self.root.after(0, lambda: self._show_calibration_result(outcome))

    def _update_agent_from_log(self, line: str) -> None:
        for aid in AGENT_IDS:
            if not line.startswith(f"[{aid}]"):
                continue
            if " OK — " in line:
                color = "#1a7f37"
                short = line.split(" OK — ", 1)[-1][:40]
                text = f"{aid}: ✓ {short}"
            elif " FAIL — " in line:
                color = "#c0392b"
                short = line.split(" FAIL — ", 1)[-1][:40]
                text = f"{aid}: ✗ {short}"
            else:
                color = "#b8860b"
                short = line.split(" — ", 1)[-1][:40]
                text = f"{aid}: … {short}"
            lbl = self._agent_labels.get(aid)
            if lbl:
                lbl.configure(text=text, foreground=color)
            break

    def _show_calibration_result(self, outcome: CalibrationOutcome) -> None:
        if outcome.ok:
            self.cal_banner.configure(
                text=f"✓ ÉXITO — {outcome.summary}",
                fg="#0d5c2e",
                bg="#d4edda",
            )
            if outcome.auto_attack_started:
                detail = "Calibración OK — auto-ataque iniciado."
            else:
                detail = (
                    "Calibración OK.\n\n"
                    "Activá «Atacar automáticamente» o volvé a pulsar Iniciar para atacar."
                )
        else:
            self.cal_banner.configure(
                text=f"✗ FALLO — {outcome.summary}",
                fg="#842029",
                bg="#f8d7da",
            )
            detail = outcome.summary

        body_lines = list(outcome.lines[:12])
        if len(outcome.lines) > 12:
            body_lines.append(f"... (+{len(outcome.lines) - 12} líneas en Logs)")
        body = "\n".join(body_lines)
        fn = messagebox.showinfo if outcome.ok else messagebox.showerror
        fn(
            outcome.title,
            f"{detail}\n\n── Detalle agentes ──\n{body}",
            parent=self.root,
        )

        for line in outcome.lines:
            if line.startswith("["):
                self._update_agent_from_log(line)

        if self._debug_window is not None and self._debug_window.win.winfo_exists():
            self._debug_window.refresh()

    def _apply_status(self, message: str) -> None:
        self.status_var.set(message)
        st = self.service.status
        colors = {
            BotState.IDLE: "#666",
            BotState.CALIBRATING: "#b8860b",
            BotState.CALIBRATED: "#1a7f37",
            BotState.RUNNING: "#1a7f37",
            BotState.ERROR: "#c0392b",
        }
        labels = {
            BotState.IDLE: "inactivo",
            BotState.CALIBRATING: "calibrando (agentes paralelos)",
            BotState.CALIBRATED: "calibrado — listo",
            BotState.RUNNING: "atacando",
            BotState.ERROR: "error",
        }
        self.state_label.configure(
            text=f"Estado: {labels.get(st.state, st.state.value)}",
            foreground=colors.get(st.state, "#666"),
        )
        self._refresh_buttons()

    def _append_log(self, line: str) -> None:
        self._update_agent_from_log(line)
        self.log_box.configure(state=tk.NORMAL)
        self.log_box.insert(tk.END, line + "\n")
        self.log_box.see(tk.END)
        self.log_box.configure(state=tk.DISABLED)

    def _refresh_buttons(self) -> None:
        active = self.service.active
        st = self.service.status.state
        self.calibrate_btn.configure(
            state=tk.DISABLED
            if active and st not in (BotState.CALIBRATED,)
            else tk.NORMAL
        )
        self.stop_btn.configure(
            state=tk.NORMAL if active else tk.DISABLED
        )

    def on_auto_attack_toggle(self) -> None:
        if not self.auto_attack_var.get():
            return
        st = self.service.status
        if st.state == BotState.CALIBRATED:
            self._append_log("--- Auto-ataque activado — iniciando worker ---")
            self.service.atacar(mobs_only=self.mobs_only_var.get())

    def on_open_logs(self) -> None:
        if self._debug_window is not None and self._debug_window.win.winfo_exists():
            self._debug_window.win.lift()
            self._debug_window.refresh()
            return
        self._debug_window = DebugLogsWindow(self.root, self)

    def on_open_aim(self) -> None:
        if self._aim_window is not None and self._aim_window.win.winfo_exists():
            self._aim_window.win.lift()
            self._aim_window.refresh()
            return

        def _on_close() -> None:
            self._aim_window = None

        self._aim_window = open_aim_window(
            self.root,
            on_close=_on_close,
            on_probe_rune=probe_rune_attack,
        )

    def on_calibrate_and_attack(self) -> None:
        auto = self.auto_attack_var.get()
        self._append_log(
            f"--- Iniciando calibración (paralelo A0–A3) · auto_ataque={auto} ---"
        )
        for aid in AGENT_IDS:
            self._agent_labels[aid].configure(text=f"{aid}: …", foreground="#888")
        self.cal_banner.configure(
            text="Calibrando — agentes en paralelo...",
            fg="#856404",
            bg="#fff3cd",
        )
        self.service.calibrar_y_atacar(
            mobs_only=self.mobs_only_var.get(),
            auto_attack=auto,
        )
        if self._debug_window is not None and self._debug_window.win.winfo_exists():
            self.root.after(500, self._debug_window.refresh)

    def on_stop(self) -> None:
        self.service.detener()
        self._append_log("--- Detenido ---")
        self._apply_status("Detenido.")

    def on_close(self) -> None:
        if self.service.active:
            if not messagebox.askyesno(
                "Salir",
                "El bot está activo. ¿Detener y cerrar?",
            ):
                return
            self.service.detener()
        if self._debug_window is not None and self._debug_window.win.winfo_exists():
            self._debug_window.on_close()
        if self._aim_window is not None and self._aim_window.win.winfo_exists():
            self._aim_window.on_close()
        self.root.destroy()


def main() -> None:
    import sys

    if sys.platform != "win32":
        print("Esta app es para Windows nativo.", file=sys.stderr)
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    RamoniaBotApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
