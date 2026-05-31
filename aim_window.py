"""Ventana exclusiva AIM centrada en setear y probar runa target."""

from __future__ import annotations

import threading
import time
import tkinter as tk
from dataclasses import dataclass, field
from tkinter import scrolledtext, ttk
from typing import Callable

from aim_playbook import AIM_STEPS, evaluate_aim_status, format_aim_step_line

try:
    from aim_progress import (
        compute_wizard,
        decide_wizard_navigation,
        load_progress,
        run_step_self_test,
        save_progress,
        step_passed,
        try_auto_fix,
    )
except ImportError:
    _CORE_STEP_IDS = ("V0", "M0", "M1", "M2", "M3", "M4", "M5", "M6")

    @dataclass
    class AimProgressState:  # type: ignore[no-redef]
        current_step_id: str = "V0"
        last_passed_step_id: str | None = None
        m5_probe_ok: bool = False
        updated_at: str = ""

    @dataclass
    class AimWizardView:  # type: ignore[no-redef]
        current_step_id: str
        current_passed: bool
        next_step_id: str | None
        blocking_reason: str
        next_action: str
        all_core_passed: bool
        progress_pct: float
        step_statuses: dict[str, bool] = field(default_factory=dict)

    def load_progress() -> AimProgressState:
        return AimProgressState()

    def save_progress(state: AimProgressState) -> None:
        del state

    def _step_title(step_id: str) -> str:
        for step in AIM_STEPS:
            if step.id == step_id:
                return step.title
        return step_id

    def step_passed(snapshot, step_id: str) -> bool:
        sr = next((s for s in snapshot.steps if s.step.id == step_id), None)
        return bool(sr and sr.passed)

    def first_blocking_step(snapshot, *, include_optional: bool = False) -> str | None:
        for step in AIM_STEPS:
            if step.id == "M7" and not include_optional:
                continue
            if not step_passed(snapshot, step.id):
                return step.id
        return None

    def next_step_id(step_id: str) -> str | None:
        ids = [s.id for s in AIM_STEPS]
        try:
            idx = ids.index(step_id)
        except ValueError:
            return None
        if idx + 1 < len(ids):
            return ids[idx + 1]
        return None

    def compute_wizard(snapshot, state: AimProgressState) -> AimWizardView:
        del state
        blocking_id = first_blocking_step(snapshot)
        current_id = blocking_id or _CORE_STEP_IDS[-1]
        statuses = {s.step.id: s.passed for s in snapshot.steps}
        core_passed = sum(1 for sid in _CORE_STEP_IDS if statuses.get(sid))
        progress_pct = (core_passed / len(_CORE_STEP_IDS)) * 100.0
        step = next((s for s in AIM_STEPS if s.id == current_id), None)
        if blocking_id:
            blocking_reason = f"Bloqueo en {blocking_id}: pendiente de completar checklist."
            next_action = step.test_how if step else "Completá el paso actual."
        else:
            blocking_reason = "Núcleo V0–M6 completo."
            next_action = "Activá loop automático o revisá M7 (opcional)."
        return AimWizardView(
            current_step_id=current_id,
            current_passed=step_passed(snapshot, current_id),
            next_step_id=next_step_id(current_id),
            blocking_reason=blocking_reason,
            next_action=next_action,
            all_core_passed=core_passed == len(_CORE_STEP_IDS),
            progress_pct=progress_pct,
            step_statuses=statuses,
        )

    def try_auto_fix(step_id: str) -> tuple[bool, str]:
        return False, f"aim_progress no instalado — auto-fix no disponible para {step_id}."

    def run_step_self_test(step_id: str, snapshot) -> tuple[bool, str]:
        ok = step_passed(snapshot, step_id)
        title = _step_title(step_id)
        if ok:
            return True, f"{step_id} · {title}: checklist en verde."
        return False, f"{step_id} · {title}: aún hay checks sin pasar."

    def format_wizard_report(view: AimWizardView) -> str:
        lines = [
            "=== Progreso wizard ===",
            f"Paso actual: {view.current_step_id} · {_step_title(view.current_step_id)}",
            f"Progreso núcleo: {view.progress_pct:.0f}%",
            f"Bloqueo: {view.blocking_reason}",
            f"Siguiente acción: {view.next_action}",
        ]
        if view.next_step_id:
            lines.append(f"Siguiente paso: {view.next_step_id}")
        return "\n".join(lines)


_AIM_DIFFICULTY_LABELS = {
    "facil": "Fácil",
    "medio": "Medio",
    "dificil": "Difícil",
}

_MANUAL_SELECT_GRACE_S = 10.0


def _step_label(step_id: str) -> str:
    for step in AIM_STEPS:
        if step.id == step_id:
            return f"{step.id} · {step.title}"
    return step_id


class AimWindow:
    """Toplevel AIM: setup guiado, prueba del paso actual y checks en vivo."""

    def __init__(
        self,
        root: tk.Tk,
        *,
        on_close: Callable[[], None] | None = None,
        on_probe_rune: Callable[[], tuple[bool, str]] | None = None,
    ) -> None:
        self.root = root
        self._on_close_cb = on_close
        self._on_probe_rune = on_probe_rune
        self.win = tk.Toplevel(root)
        self.win.title("AIM — Setup y prueba")
        self.win.geometry("1040x760")
        self.win.minsize(720, 520)
        self._auto_refresh = tk.BooleanVar(value=True)
        self._auto_follow_step = tk.BooleanVar(value=True)
        self._refresh_job: str | None = None
        self._selected_step_id = tk.StringVar(value=AIM_STEPS[0].id)
        self._step_buttons: dict[str, ttk.Button] = {}
        self._manual_select_at: float = 0.0
        self._last_snapshot = None
        self._last_wizard: object | None = None
        self._prev_step_passed: dict[str, bool] = {}
        self._build()
        self.refresh()
        self.win.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build(self) -> None:
        toolbar = ttk.Frame(self.win, padding=8)
        toolbar.pack(fill=tk.X)

        ttk.Label(
            toolbar,
            text="AIM · Setup y prueba",
            font=("Segoe UI", 14, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 12))

        self.ready_var = tk.StringVar(value="Evaluando AIM…")
        ttk.Label(
            toolbar,
            textvariable=self.ready_var,
            font=("Segoe UI", 10),
            wraplength=480,
        ).pack(side=tk.LEFT, padx=(0, 12), fill=tk.X, expand=True)

        ttk.Button(toolbar, text="Actualizar", command=self.refresh).pack(
            side=tk.LEFT,
            padx=4,
        )
        ttk.Checkbutton(
            toolbar,
            text="Auto (2 s)",
            variable=self._auto_refresh,
            command=self._schedule_refresh,
        ).pack(side=tk.LEFT, padx=8)
        ttk.Checkbutton(
            toolbar,
            text="Seguir paso auto",
            variable=self._auto_follow_step,
        ).pack(side=tk.LEFT, padx=8)
        ttk.Button(toolbar, text="Cerrar", command=self.on_close).pack(side=tk.RIGHT)

        paned = ttk.PanedWindow(self.win, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))

        left = ttk.Frame(paned, padding=4)
        paned.add(left, weight=1)

        ttk.Label(left, text="Pasos (mínimo → completo)", font=("Segoe UI", 10, "bold")).pack(
            anchor=tk.W, pady=(0, 4)
        )
        self._easy_summary_var = tk.StringVar(value="Fáciles: —")
        ttk.Label(
            left,
            textvariable=self._easy_summary_var,
            font=("Segoe UI", 9),
            foreground="#444",
        ).pack(anchor=tk.W, pady=(0, 6))

        steps_frame = ttk.Frame(left)
        steps_frame.pack(fill=tk.BOTH, expand=True)
        for step in AIM_STEPS:
            btn = ttk.Button(
                steps_frame,
                text=f"{step.id} · {step.title}",
                command=lambda sid=step.id: self._select_step(sid, manual=True),
                width=28,
            )
            btn.pack(fill=tk.X, pady=2)
            self._step_buttons[step.id] = btn

        right = ttk.Frame(paned, padding=4)
        paned.add(right, weight=3)

        overview_card = ttk.LabelFrame(right, text="Estado actual", padding=12)
        overview_card.pack(fill=tk.X)

        self._wizard_step_var = tk.StringVar(value="Paso actual: —")
        ttk.Label(
            overview_card,
            textvariable=self._wizard_step_var,
            font=("Segoe UI", 16, "bold"),
            wraplength=660,
        ).pack(anchor=tk.W, pady=(0, 12))

        self._progress_bar = ttk.Progressbar(
            overview_card,
            orient=tk.HORIZONTAL,
            mode="determinate",
            maximum=100,
        )
        self._progress_bar.pack(fill=tk.X, pady=(0, 12))

        self._blocking_var = tk.StringVar(value="")
        ttk.Label(
            overview_card,
            textvariable=self._blocking_var,
            font=("Segoe UI", 10),
            wraplength=660,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(0, 16))

        self._overview_var = tk.StringVar(value="Sin evaluación AIM.")
        ttk.Label(
            overview_card,
            textvariable=self._overview_var,
            font=("Segoe UI", 10),
            wraplength=660,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, fill=tk.X)

        self._config_var = tk.StringVar(value="")
        ttk.Label(
            overview_card,
            textvariable=self._config_var,
            font=("Segoe UI", 10),
            wraplength=660,
            justify=tk.LEFT,
            foreground="#444",
        ).pack(anchor=tk.W, fill=tk.X, pady=(10, 0))

        setup_card = ttk.LabelFrame(right, text="Setear este paso", padding=12)
        setup_card.pack(fill=tk.X, pady=(8, 0))

        self.step_title = ttk.Label(
            setup_card,
            text="",
            font=("Segoe UI", 12, "bold"),
            wraplength=660,
        )
        self.step_title.pack(anchor=tk.W)

        self.step_expr = ttk.Label(
            setup_card,
            text="",
            font=("Segoe UI", 10),
            foreground="#444",
            wraplength=660,
        )
        self.step_expr.pack(anchor=tk.W, pady=(0, 6))

        self.step_status = ttk.Label(setup_card, text="", wraplength=660, justify=tk.LEFT)
        self.step_status.pack(anchor=tk.W)

        self.step_difficulty = ttk.Label(setup_card, text="", wraplength=660, justify=tk.LEFT)
        self.step_difficulty.pack(anchor=tk.W, pady=(2, 0))

        self.step_resolved = ttk.Label(setup_card, text="", wraplength=660, justify=tk.LEFT)
        self.step_resolved.pack(anchor=tk.W, pady=(2, 0))

        self.fail_label = ttk.Label(
            setup_card,
            text="",
            wraplength=660,
            justify=tk.LEFT,
            foreground="#842029",
        )
        self.fail_label.pack(anchor=tk.W, pady=(4, 8))

        ttk.Label(
            setup_card,
            text="Qué falta hoy",
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor=tk.W, pady=(0, 4))

        self.pending_text = scrolledtext.ScrolledText(
            setup_card,
            height=8,
            font=("Consolas", 10),
            wrap=tk.WORD,
            state=tk.DISABLED,
        )
        self.pending_text.pack(fill=tk.X)

        test_card = ttk.LabelFrame(right, text="Probar este paso", padding=12)
        test_card.pack(fill=tk.BOTH, expand=True, pady=(8, 0))

        self.step_test = ttk.Label(test_card, text="", wraplength=660, justify=tk.LEFT)
        self.step_test.pack(anchor=tk.W)

        self.verify_label = ttk.Label(test_card, text="", wraplength=660, justify=tk.LEFT)
        self.verify_label.pack(anchor=tk.W, pady=(4, 0))

        btn_row = ttk.Frame(test_card)
        btn_row.pack(anchor=tk.W, pady=(12, 8))
        ttk.Button(btn_row, text="Auto-fix paso", command=self._run_auto_fix).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        ttk.Button(btn_row, text="Test paso", command=self._run_step_test).pack(
            side=tk.LEFT, padx=(0, 8)
        )
        ttk.Button(btn_row, text="Ir al paso bloqueado", command=self._go_to_current_step).pack(
            side=tk.LEFT
        )

        self._feedback_var = tk.StringVar(
            value="Elegí un paso, dejalo en verde y usá la prueba desde esta ventana."
        )
        self._feedback_label = ttk.Label(
            test_card,
            textvariable=self._feedback_var,
            wraplength=660,
            justify=tk.LEFT,
            foreground="#444",
        )
        self._feedback_label.pack(anchor=tk.W, fill=tk.X, pady=(0, 8))

        self._probe_rune_btn = ttk.Button(
            test_card,
            text="Probar runa",
            command=self._probe_rune,
        )

        checks_frame = ttk.LabelFrame(test_card, text="Checks en vivo", padding=8)
        checks_frame.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        self._checks_frame = checks_frame
        self.checklist_text = scrolledtext.ScrolledText(
            checks_frame,
            height=12,
            font=("Consolas", 10),
            wrap=tk.WORD,
            state=tk.DISABLED,
        )
        self.checklist_text.pack(fill=tk.BOTH, expand=True)

        self._select_step(AIM_STEPS[0].id, manual=False)

    def _select_step(self, step_id: str, *, manual: bool = False) -> None:
        if manual:
            self._manual_select_at = time.time()
        self._selected_step_id.set(step_id)
        for sid, btn in self._step_buttons.items():
            btn.state(["!pressed"] if sid != step_id else ["pressed"])
        if self._last_snapshot is not None:
            self._render_step_detail(self._last_snapshot)
        else:
            self._render_step_placeholder(step_id)
        self._update_probe_button()

    def _update_probe_button(self) -> None:
        show = self._on_probe_rune is not None and self._selected_step_id.get() == "M5"
        if show:
            if not self._probe_rune_btn.winfo_ismapped():
                self._probe_rune_btn.pack(anchor=tk.W, pady=(0, 8), before=self._checks_frame)
        else:
            self._probe_rune_btn.pack_forget()

    def _go_to_current_step(self) -> None:
        wizard = self._last_wizard
        if wizard is None:
            self._set_feedback("Aún no hay evaluación AIM. Pulsá Actualizar.", ok=False)
            return
        self._select_step(wizard.current_step_id, manual=False)
        self._set_feedback(
            f"Te llevé al paso bloqueante: {_step_label(wizard.current_step_id)}.",
            ok=None,
        )

    def _run_auto_fix(self) -> None:
        step_id = self._selected_step_id.get()
        try:
            ok, msg = try_auto_fix(step_id)
        except Exception as exc:
            ok, msg = False, str(exc)
        self._set_feedback(msg, ok=ok)
        self.refresh()

    def _run_step_test(self) -> None:
        step_id = self._selected_step_id.get()
        snapshot = self._last_snapshot
        if snapshot is None:
            self._set_feedback("Sin snapshot AIM. Pulsá Actualizar primero.", ok=False)
            return

        def _work() -> None:
            try:
                state = load_progress()
                ok, msg = run_step_self_test(step_id, snapshot, state=state)
            except Exception as exc:
                ok, msg = False, str(exc)
            self.win.after(0, lambda: self._set_feedback(msg, ok=ok))

        threading.Thread(target=_work, daemon=True).start()

    def _probe_rune(self) -> None:
        if self._on_probe_rune is None:
            return

        def _work() -> None:
            try:
                ok, msg = self._on_probe_rune()
            except Exception as exc:
                ok, msg = False, str(exc)

            def _done() -> None:
                self._set_feedback(msg, ok=ok)
                if ok:
                    self.refresh()

            self.win.after(0, _done)

        threading.Thread(target=_work, daemon=True).start()

    def refresh(self) -> None:
        def _work() -> None:
            try:
                snapshot = evaluate_aim_status()
                error = None
            except Exception as exc:
                snapshot = None
                error = str(exc)
            self.win.after(0, lambda: self._apply(snapshot, error))

        threading.Thread(target=_work, daemon=True).start()

    def _apply_wizard(self, snapshot) -> None:
        if snapshot is None:
            self._wizard_step_var.set("Paso actual: —")
            self._progress_bar["value"] = 0
            self._blocking_var.set("Sin evaluación AIM.")
            self._last_wizard = None
            return

        state = load_progress()
        wizard = compute_wizard(snapshot, state)
        self._last_wizard = wizard

        self._wizard_step_var.set(f"Paso actual: {_step_label(wizard.current_step_id)}")
        self._progress_bar["value"] = max(0.0, min(100.0, wizard.progress_pct))
        next_action = getattr(wizard, "next_action", "") or wizard.blocking_reason
        self._blocking_var.set(
            f"{wizard.blocking_reason}\n\nSiguiente acción: {next_action}"
        )

        selected = self._selected_step_id.get()
        nav = decide_wizard_navigation(
            selected_step_id=selected,
            prev_step_passed=self._prev_step_passed,
            auto_follow=bool(self._auto_follow_step.get()),
            snapshot=snapshot,
            state=state,
            wizard=wizard,
            manual_select_at=self._manual_select_at,
            now=time.time(),
            manual_select_grace_s=_MANUAL_SELECT_GRACE_S,
        )
        if nav.mark_last_passed:
            state.last_passed_step_id = nav.mark_last_passed
            save_progress(state)
        if nav.advance_to_step_id:
            self._select_step(nav.advance_to_step_id, manual=False)

        for step in AIM_STEPS:
            self._prev_step_passed[step.id] = step_passed(snapshot, step.id, state=state)

        if nav.focus_step_id:
            self._select_step(nav.focus_step_id, manual=False)

        self._update_probe_button()

    def _apply(self, snapshot, error: str | None) -> None:
        if not self.win.winfo_exists():
            return
        self._last_snapshot = snapshot

        self._apply_wizard(snapshot)

        if snapshot is not None:
            wizard = self._last_wizard
            if snapshot.ready_for_rune:
                self.ready_var.set("AIM listo para probar la runa.")
            elif wizard is not None:
                self.ready_var.set(
                    f"AIM en setup. Falta destrabar {_step_label(wizard.current_step_id)}."
                )
            else:
                self.ready_var.set("AIM en setup. Revisá el paso actual.")
            for sr in snapshot.steps:
                btn = self._step_buttons.get(sr.step.id)
                if btn is None:
                    continue
                icon = "✓" if sr.passed else "○"
                btn.configure(text=f"{icon} {sr.step.id} · {sr.step.title}")
            self._update_easy_summary(snapshot)
            self._render_snapshot_summary(snapshot)
            self._render_step_detail(snapshot)
        else:
            self.ready_var.set("No se pudo evaluar AIM.")
            self._overview_var.set(error or "Revisá CAM, ventana y configuración.")
            self._config_var.set("La ventana se actualizará sola cuando vuelva a responder.")
            self._render_step_placeholder(self._selected_step_id.get())
            self._replace_text(
                self.pending_text,
                "Sin snapshot AIM. Cuando vuelva la evaluación vas a ver acá qué falta setear.",
            )
            self._replace_text(
                self.checklist_text,
                "Sin checks en vivo por ahora. Pulsá Actualizar para reintentar.",
            )
        self._schedule_refresh()

    @staticmethod
    def _format_step_difficulty(step) -> str:
        raw = getattr(step, "difficulty", "")
        if not raw:
            return "—"
        return _AIM_DIFFICULTY_LABELS.get(raw, raw)

    @staticmethod
    def _count_easy_steps(snapshot) -> tuple[int, int]:
        passed = 0
        total = 0
        for sr in snapshot.steps:
            if getattr(sr.step, "difficulty", "") != "facil":
                continue
            total += 1
            if sr.passed:
                passed += 1
        return passed, total

    def _update_easy_summary(self, snapshot) -> None:
        passed, total = self._count_easy_steps(snapshot)
        if total:
            self._easy_summary_var.set(f"Fáciles: {passed}/{total} pasados")
        else:
            self._easy_summary_var.set("Fáciles: —")

    @staticmethod
    def _replace_text(widget: scrolledtext.ScrolledText, content: str) -> None:
        widget.configure(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        widget.insert(tk.END, content)
        widget.configure(state=tk.DISABLED)

    def _set_feedback(self, message: str, *, ok: bool | None) -> None:
        self._feedback_var.set(message)
        color = "#444"
        if ok is True:
            color = "#1a7f37"
        elif ok is False:
            color = "#842029"
        self._feedback_label.configure(foreground=color)

    def _render_snapshot_summary(self, snapshot) -> None:
        settings = snapshot.settings
        target_label = snapshot.target.label() if snapshot.target.is_valid() else "Sin ventana fijada"
        visual = snapshot.visual_targeting
        self._overview_var.set(
            "\n".join(
                [
                    f"CAM: {'vivo' if snapshot.cam_live else 'sin actividad'} · {snapshot.cam_path or 'sin .cam'}",
                    f"Battle visual: {visual.reason}",
                    f"Plantilla Battle: {visual.template_label}",
                    f"Target visual: {visual.target_detail if visual.target_visible else visual.reason}",
                    f"Ventana: {target_label}",
                    f"Clic objetivo: {snapshot.map_click_label}",
                    f"Juego al frente: {'sí' if snapshot.game_front else 'no'} · Accesibilidad: {'OK' if snapshot.accessibility_ok else 'pendiente'}",
                ]
            )
        )
        self._config_var.set(
            "\n".join(
                [
                    f"Modo: {settings.mode} · Auto: {'ON' if settings.enabled else 'OFF'} · cooldown: {settings.cooldown_ms}ms",
                    f"Mapa: centro ({settings.map_center_x}, {settings.map_center_y}) · tile {settings.tile_px}px",
                    f"Runa: código {settings.rune_key_code} · delay {settings.rune_activate_delay_ms}ms · volver mouse: {'sí' if settings.rune_return_mouse else 'no'}",
                    f"PvP: solo jugadores {'sí' if settings.rune_players_only else 'no'}",
                ]
            )
        )

    def _render_step_placeholder(self, step_id: str) -> None:
        step = next((item for item in AIM_STEPS if item.id == step_id), None)
        if step is None:
            return
        difficulty = self._format_step_difficulty(step)
        resolved_when = getattr(step, "resolved_when", "") or "—"
        test_how = getattr(step, "test_how", "") or "—"
        self.step_title.configure(text=f"{step.id} — {step.title}")
        self.step_expr.configure(text=step.expression)
        self.step_status.configure(
            text="Estado actual: esperando evaluación en vivo.",
            foreground="#666",
        )
        self.step_difficulty.configure(text=f"Dificultad: {difficulty}")
        self.step_resolved.configure(text=f"Dejalo así: {resolved_when}")
        self.step_test.configure(text=f"Proba así: {test_how}")
        self.verify_label.configure(text=f"Éxito esperado: {step.verify}")
        self.fail_label.configure(text=f"Si ahora falla: {step.if_fail}")

    def _render_step_detail(self, snapshot) -> None:
        step_id = self._selected_step_id.get()
        sr = next((s for s in snapshot.steps if s.step.id == step_id), None)
        if sr is None:
            return
        step = sr.step
        failed = [check for check in sr.checks if not check.passed]
        self.step_title.configure(text=f"{step.id} — {step.title}")
        self.step_expr.configure(text=step.expression)
        difficulty = self._format_step_difficulty(step)
        resolved_when = getattr(step, "resolved_when", "") or "—"
        test_how = getattr(step, "test_how", "") or "—"
        self.step_status.configure(
            text="Estado actual: listo para probar." if sr.passed else f"Estado actual: faltan {len(failed)} checks.",
            foreground="#1a7f37" if sr.passed else "#b8860b",
        )
        self.step_difficulty.configure(text=f"Dificultad: {difficulty}")
        self.step_resolved.configure(text=f"Dejalo así: {resolved_when}")
        self.step_test.configure(text=f"Proba así: {test_how}")
        self.verify_label.configure(text=f"Éxito esperado: {step.verify}")
        self.fail_label.configure(text=f"Si ahora falla: {step.if_fail}")

        if failed:
            pending_lines = []
            for check in failed:
                pending_lines.append(f"[ ] {check.label}")
                pending_lines.append(f"    {check.detail}")
                pending_lines.append("")
            pending_body = "\n".join(pending_lines).rstrip()
        else:
            pending_body = "Nada pendiente en este paso. Ya podés correr la prueba y seguir al siguiente."
        self._replace_text(self.pending_text, pending_body)

        lines = [format_aim_step_line(sr), ""]
        for check in sr.checks:
            mark = "✓" if check.passed else "✗"
            lines.append(f"  [{mark}] {check.label}")
            lines.append(f"       {check.detail}")
            lines.append("")
        self._replace_text(self.checklist_text, "\n".join(lines))

    def _schedule_refresh(self) -> None:
        if self._refresh_job is not None:
            self.win.after_cancel(self._refresh_job)
            self._refresh_job = None
        if self._auto_refresh.get() and self.win.winfo_exists():
            self._refresh_job = self.win.after(2000, self.refresh)

    def on_close(self) -> None:
        if self._refresh_job is not None:
            self.win.after_cancel(self._refresh_job)
        if self._on_close_cb is not None:
            self._on_close_cb()
        self.win.destroy()


def open_aim_window(
    root: tk.Tk,
    *,
    on_close: Callable[[], None] | None = None,
    on_probe_rune: Callable[[], tuple[bool, str]] | None = None,
) -> AimWindow:
    return AimWindow(root, on_close=on_close, on_probe_rune=on_probe_rune)
