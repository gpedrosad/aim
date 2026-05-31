"""Playbook AIM — pasos mínimos para runa target (cliente Tibia viejo).

Cada paso = expresión corta + checklist verificable contra .cam / config.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from aim_targeting_visual import AimTargetingVisual, inspect_targeting_visual
from client_cam_creatures import VisibleCreatureTracker
from client_cam_hp import CamStatsWatcher, cam_watch_directories
from inject_targets import resolve_attack_creature
from macro_config import (
    ATTACK_MODE_RUNE,
    AutoAttackSettings,
    TargetWindow,
    load_auto_attack_settings,
    load_target_window,
    refresh_target_window_geometry,
    save_target_window,
)

AIM_DOC_PATH = Path(__file__).resolve().parent.parent / "AIM_PLAYBOOK.md"


@dataclass(frozen=True)
class AimCheck:
    id: str
    label: str


@dataclass(frozen=True)
class AimStep:
    id: str
    title: str
    expression: str
    checklist: tuple[AimCheck, ...]
    verify: str
    if_fail: str
    difficulty: str
    resolved_when: str
    test_how: str


AIM_STEPS: tuple[AimStep, ...] = (
    AimStep(
        id="V0",
        title="Target visual",
        expression="Battle muestra el target que estás apuntando",
        checklist=(
            AimCheck("screen_capture", "Screen Capture activo"),
            AimCheck("battle_panel_visual", "Battle detectado con imágenes"),
            AimCheck("target_marker_visual", "Fila target visible en Battle"),
        ),
        verify="AIM muestra Battle + fila roja del target actual",
        if_fail="Dejá Battle visible, habilitá Screen Capture y targeteá manualmente una criatura.",
        difficulty="facil",
        resolved_when="AIM detecta el panel Battle y una fila target marcada visualmente.",
        test_how="Con un target activo, pulsá Actualizar y confirmá la fila roja en AIM.",
    ),
    AimStep(
        id="M0",
        title="CAM vivo",
        expression="El juego escribe .cam",
        checklist=(
            AimCheck("cam_records", "Existe carpeta records/"),
            AimCheck("cam_file", "Hay archivo .cam"),
            AimCheck("cam_live", "CAM en vivo (archivo crece)"),
        ),
        verify="diagnose: live=True",
        if_fail="Abrí Ramonia → activá grabación CAM.",
        difficulty="facil",
        resolved_when="CAM live=True (el archivo .cam crece al moverte).",
        test_how="Mové 1 tile y comprobá que crece el .cam, o windows_inject_worker --diagnose.",
    ),
    AimStep(
        id="M1",
        title="Ventana fijada",
        expression="Macro conoce la ventana del juego",
        checklist=(
            AimCheck("target_window", "target_window válido en macro_config.json"),
            AimCheck("target_geometry", "x/y/ancho/alto > 0"),
        ),
        verify="Ventana objetivo con pid > 0",
        if_fail="Elegí ventana del juego en el macro (macOS) o calibrá Wine.",
        difficulty="facil",
        resolved_when="target_window válido en macro_config.json (pid y geometría OK).",
        test_how="Abrí macro_config.json o elegí la ventana en la GUI del macro.",
    ),
    AimStep(
        id="M2",
        title="Target activo",
        expression="Estás atacando algo (battle target)",
        checklist=(
            AimCheck("self_pos", "Tu posición parseada (0x6D)"),
            AimCheck("battle_target", "battle_target_id en .cam"),
            AimCheck("attack_creature", "Criatura target con posición en mapa"),
        ),
        verify="battle_target=0x... y resolve_attack_creature OK",
        if_fail="Targeteá manualmente (Space / battle) cerca del mob/player.",
        difficulty="medio",
        resolved_when="battle_target_id presente y resolve_attack_creature devuelve criatura con posición.",
        test_how="--diagnose muestra battle_target=0x... o ventana AIM con M2 en verde.",
    ),
    AimStep(
        id="M3",
        title="Mapa calibrado",
        expression="Click en tile = posición real del target",
        checklist=(
            AimCheck("map_center", "map_center_x/y configurados"),
            AimCheck("tile_px", "tile_px ≥ 8 (típ. 32)"),
            AimCheck("map_click", "Punto de clic runa calculable"),
        ),
        verify="Diagnóstico: «Clic runa → Nombre (x,y)»",
        if_fail="Mouse sobre tu personaje → Calibrar mapa.",
        difficulty="dificil",
        resolved_when="El clic en mapa cae visualmente sobre el tile del target.",
        test_how="Calibrar mapa + comparar clic manual, o Probar runa y verificar que impacta al mob.",
    ),
    AimStep(
        id="M4",
        title="Modo runa",
        expression="Auto ataque en rune_target",
        checklist=(
            AimCheck("mode_rune", 'mode = "rune_target"'),
            AimCheck("rune_key", "Hotkey de runa (action bar)"),
            AimCheck("rune_delay", "Delay activación ≥ 0 ms"),
        ),
        verify="Modo «Runa target (.cam)» + tecla F1–F12 o número",
        if_fail="macro_config.json → auto_attack.mode = rune_target",
        difficulty="facil",
        resolved_when='mode="rune_target" en macro_config.json.',
        test_how="Editá macro_config.json o elegí modo runa en el popup de ataque.",
    ),
    AimStep(
        id="M5",
        title="Prueba manual",
        expression="Un ciclo hotkey → click funciona",
        checklist=(
            AimCheck("game_front", "Juego al frente (focus)"),
            AimCheck("accessibility", "Permiso accesibilidad (macOS)"),
            AimCheck("probe_ready", "Todos los checks V0–M4 verdes"),
        ),
        verify="Botón «Probar runa» o un tick sin skip",
        if_fail="Revisá calibración mapa; subí rune_activate_delay_ms a 80–120.",
        difficulty="medio",
        resolved_when="Un ciclo completo hotkey → clic funciona en el juego.",
        test_how="Botón Probar runa y verificá la runa en el cliente.",
    ),
    AimStep(
        id="M6",
        title="Loop automático",
        expression="Auto ataque lanza runas con cooldown",
        checklist=(
            AimCheck("auto_enabled", "Auto ataque activado"),
            AimCheck("cooldown", "cooldown_ms ≥ 400"),
            AimCheck("return_mouse", "rune_return_mouse (opcional recomendado)"),
        ),
        verify="Log: «runa → Nombre (x,y)» cada cooldown",
        if_fail="Activá auto ataque; ajustá cooldown_ms si spam falla.",
        difficulty="facil",
        resolved_when="Auto ataque registra runa en el log en cada cooldown.",
        test_how="Activá auto ataque 30 s y observá el log.",
    ),
    AimStep(
        id="M7",
        title="PvP (opcional)",
        expression="Solo jugadores o sin KS",
        checklist=(
            AimCheck("pvp_flag", "rune_players_only si PvP"),
            AimCheck("mobs_only", "Solo monstruos OFF si querés players"),
            AimCheck("player_is_target", "Target es is_player=true"),
        ),
        verify="Target player + rune_players_only según escenario",
        if_fail="macro_config: rune_players_only=true; desactivá mobs_only.",
        difficulty="facil",
        resolved_when="Filtros PvP (rune_players_only, mobs_only) coinciden con tu intención.",
        test_how="rune_players_only con un target jugador y verificá que solo ataca players.",
    ),
)


@dataclass
class AimCheckResult:
    check_id: str
    label: str
    passed: bool
    detail: str


@dataclass
class AimStepResult:
    step: AimStep
    checks: list[AimCheckResult] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c.passed for c in self.checks)


@dataclass
class AimSnapshot:
    steps: list[AimStepResult]
    tracker: VisibleCreatureTracker | None
    cam_live: bool
    cam_path: str | None
    settings: AutoAttackSettings
    target: TargetWindow
    map_click_label: str
    accessibility_ok: bool
    game_front: bool
    visual_targeting: AimTargetingVisual = field(default_factory=AimTargetingVisual.unavailable)

    @property
    def ready_for_rune(self) -> bool:
        core_ids = {"V0", "M0", "M1", "M2", "M3", "M4"}
        return all(
            s.passed for s in self.steps if s.step.id in core_ids
        )


def _default_records() -> Path | None:
    for candidate in cam_watch_directories():
        if candidate.is_dir():
            return candidate
    repo = Path(__file__).resolve().parent.parent / "records"
    return repo if repo.is_dir() else None


def _read_cam_snapshot() -> tuple[VisibleCreatureTracker | None, bool, str | None]:
    watcher = CamStatsWatcher()
    watcher.poll()
    cam_path = watcher.current_cam_path() or None
    log = watcher.event_log
    tracker = log.visible if log is not None else None
    return tracker, watcher.is_live, cam_path


def _map_click_label(
    target: TargetWindow,
    tracker: VisibleCreatureTracker | None,
    settings: AutoAttackSettings,
) -> str:
    if tracker is None or tracker.self_pos is None:
        return "—"
    creature = resolve_attack_creature(tracker)
    if creature is None:
        return "—"
    try:
        from battle_auto_attack import map_click_point

        point = map_click_point(target, tracker.self_pos, creature, settings)
    except Exception:
        return "—"
    if point is None:
        return "—"
    return f"{creature.name} @ ({point[0]:.0f},{point[1]:.0f})"


def _accessibility_ok() -> bool:
    try:
        from input_sim import accessibility_granted

        return accessibility_granted()
    except Exception:
        return True


def _game_front(target: TargetWindow) -> bool:
    if not target.is_valid():
        return False
    try:
        return target.is_frontmost()
    except Exception:
        return False


def _trace_step(
    callback: Callable[[str, dict[str, object]], None] | None,
    event: str,
    **details: object,
) -> None:
    if callback is None:
        return
    try:
        callback(event, details)
    except Exception:
        return


def _eval_check(
    check_id: str,
    *,
    tracker: VisibleCreatureTracker | None,
    cam_live: bool,
    cam_path: str | None,
    settings: AutoAttackSettings,
    target: TargetWindow,
    map_click_label: str,
    accessibility_ok: bool,
    game_front: bool,
    visual_targeting: AimTargetingVisual,
    records: Path | None,
    prior_core_ok: bool,
) -> AimCheckResult:
    label = next(
        (c.label for step in AIM_STEPS for c in step.checklist if c.id == check_id),
        check_id,
    )

    def ok(detail: str) -> AimCheckResult:
        return AimCheckResult(check_id, label, True, detail)

    def fail(detail: str) -> AimCheckResult:
        return AimCheckResult(check_id, label, False, detail)

    if check_id == "screen_capture":
        if visual_targeting.screen_capture_ok:
            return ok("OK")
        return fail(visual_targeting.reason)

    if check_id == "battle_panel_visual":
        if visual_targeting.panel_detected:
            return ok(visual_targeting.panel_detail)
        return fail(visual_targeting.reason)

    if check_id == "target_marker_visual":
        if visual_targeting.target_visible:
            creature = resolve_attack_creature(tracker) if tracker is not None else None
            prefix = f"{creature.name} · " if creature is not None else ""
            return ok(prefix + visual_targeting.target_detail)
        creature = resolve_attack_creature(tracker) if tracker is not None else None
        if creature is not None:
            return fail(f"{creature.name} sin marca visual en Battle")
        return fail(visual_targeting.reason)

    if check_id == "cam_records":
        if records and records.is_dir():
            return ok(str(records))
        return fail("Sin records/ — activá CAM")

    if check_id == "cam_file":
        if cam_path:
            return ok(cam_path)
        return fail("Sin .cam — activá CAM")

    if check_id == "cam_live":
        return ok("live") if cam_live else fail("CAM no en vivo")

    if check_id == "target_window":
        return ok(target.label()) if target.is_valid() else fail("Sin ventana objetivo")

    if check_id == "target_geometry":
        if target.is_valid() and target.width > 0 and target.height > 0:
            return ok(f"{target.width}x{target.height}")
        return fail("Geometría vacía")

    if check_id == "self_pos":
        if tracker and tracker.self_pos:
            sx, sy, sz = tracker.self_pos
            return ok(f"({sx},{sy},z{sz})")
        return fail("Sin 0x6D")

    if check_id == "battle_target":
        if tracker and tracker.battle_target_id is not None:
            return ok(f"0x{tracker.battle_target_id:08x}")
        return fail("battle_target=—")

    if check_id == "attack_creature":
        if tracker:
            creature = resolve_attack_creature(tracker)
            if creature:
                return ok(creature.summary())
        return fail("Sin posición target")

    if check_id == "map_center":
        if settings.map_center_x > 0 and settings.map_center_y > 0:
            return ok(f"({settings.map_center_x},{settings.map_center_y})")
        return fail("map_center sin calibrar")

    if check_id == "tile_px":
        if settings.tile_px >= 8:
            return ok(f"{settings.tile_px}px")
        return fail("tile_px muy bajo")

    if check_id == "map_click":
        if map_click_label != "—":
            return ok(map_click_label)
        return fail("No se calcula clic runa")

    if check_id == "mode_rune":
        if settings.mode == ATTACK_MODE_RUNE:
            return ok(ATTACK_MODE_RUNE)
        return fail(f"mode={settings.mode}")

    if check_id == "rune_key":
        return ok(f"código {settings.rune_key_code}")

    if check_id == "rune_delay":
        return ok(f"{settings.rune_activate_delay_ms}ms")

    if check_id == "game_front":
        return ok("al frente") if game_front else fail("Otra app al frente")

    if check_id == "accessibility":
        return ok("OK") if accessibility_ok else fail("Falta Accesibilidad")

    if check_id == "probe_ready":
        return ok("V0–M4 OK") if prior_core_ok else fail("Completá pasos anteriores")

    if check_id == "auto_enabled":
        return ok("ON") if settings.enabled else fail("Auto ataque OFF")

    if check_id == "cooldown":
        if settings.cooldown_ms >= 400:
            return ok(f"{settings.cooldown_ms}ms")
        return fail(f"{settings.cooldown_ms}ms — subí a ≥400")

    if check_id == "return_mouse":
        state = "ON" if settings.rune_return_mouse else "OFF"
        return ok(state)

    if check_id == "pvp_flag":
        if settings.rune_players_only:
            return ok("solo jugadores")
        return ok("cualquier target (PvE)")

    if check_id == "mobs_only":
        return ok("configurar en GUI Windows")

    if check_id == "player_is_target":
        if tracker:
            creature = resolve_attack_creature(tracker)
            if creature and creature.is_player:
                return ok(creature.name)
            if creature:
                return fail(f"Target criatura: {creature.name}")
        return fail("Sin target")

    return fail("check desconocido")


def evaluate_aim_status(
    on_trace: Callable[[str, dict[str, object]], None] | None = None,
) -> AimSnapshot:
    _trace_step(on_trace, "read_cam_snapshot_start")
    tracker, cam_live, cam_path = _read_cam_snapshot()
    _trace_step(
        on_trace,
        "read_cam_snapshot_done",
        cam_live=cam_live,
        cam_path=cam_path or "",
        tracker=tracker is not None,
    )
    settings = load_auto_attack_settings()
    _trace_step(on_trace, "settings_loaded", mode=settings.mode, enabled=settings.enabled)
    target = load_target_window()
    refreshed_target = refresh_target_window_geometry(target)
    if refreshed_target != target:
        target = refreshed_target
        try:
            save_target_window(target)
        except OSError:
            pass
    _trace_step(
        on_trace,
        "target_loaded",
        target_valid=target.is_valid(),
        target_label=target.label() if target.is_valid() else "Sin ventana fijada",
        window_id=int(getattr(target, "window_id", 0) or 0),
    )
    records = _default_records()
    _trace_step(on_trace, "records_loaded", records=str(records) if records is not None else "")
    _trace_step(on_trace, "map_click_start")
    map_click_label = _map_click_label(target, tracker, settings)
    _trace_step(on_trace, "map_click_done", map_click_label=map_click_label)
    accessibility_ok = _accessibility_ok()
    _trace_step(on_trace, "accessibility_checked", accessibility_ok=accessibility_ok)
    game_front = _game_front(target)
    _trace_step(on_trace, "game_front_checked", game_front=game_front)
    _trace_step(on_trace, "visual_targeting_start")
    battle_area = None
    if getattr(settings, "battle_area_enabled", False):
        battle_area = (
            int(getattr(settings, "battle_area_x", 0) or 0),
            int(getattr(settings, "battle_area_y", 0) or 0),
            int(getattr(settings, "battle_area_width", 0) or 0),
            int(getattr(settings, "battle_area_height", 0) or 0),
        )
    visual_targeting = inspect_targeting_visual(
        target,
        battle_hint=(settings.battle_offset_x, settings.battle_offset_y),
        battle_area=battle_area,
    )
    _trace_step(
        on_trace,
        "visual_targeting_done",
        reason=visual_targeting.reason,
        panel_detected=visual_targeting.panel_detected,
        target_visible=visual_targeting.target_visible,
        template_label=visual_targeting.template_label,
    )

    step_results: list[AimStepResult] = []
    core_ok = True
    for step in AIM_STEPS:
        _trace_step(on_trace, "step_eval_start", step_id=step.id)
        checks: list[AimCheckResult] = []
        for item in step.checklist:
            result = _eval_check(
                item.id,
                tracker=tracker,
                cam_live=cam_live,
                cam_path=cam_path,
                settings=settings,
                target=target,
                map_click_label=map_click_label,
                accessibility_ok=accessibility_ok,
                game_front=game_front,
                visual_targeting=visual_targeting,
                records=records,
                prior_core_ok=core_ok,
            )
            checks.append(result)
        sr = AimStepResult(step=step, checks=checks)
        step_results.append(sr)
        _trace_step(on_trace, "step_eval_done", step_id=step.id, passed=sr.passed)
        if step.id in {"V0", "M0", "M1", "M2", "M3", "M4"} and not sr.passed:
            core_ok = False

    snapshot = AimSnapshot(
        steps=step_results,
        tracker=tracker,
        cam_live=cam_live,
        cam_path=cam_path,
        settings=settings,
        target=target,
        map_click_label=map_click_label,
        accessibility_ok=accessibility_ok,
        game_front=game_front,
        visual_targeting=visual_targeting,
    )
    _trace_step(on_trace, "snapshot_ready", ready_for_rune=snapshot.ready_for_rune)
    return snapshot


def format_aim_difficulty_summary() -> str:
    """Tabla de referencia rápida: dificultad, criterio de resolución y prueba por paso."""
    col_id = 4
    col_diff = 8
    col_resolved = 42
    col_test = 48
    header = (
        f"{'ID':<{col_id}} {'Dif.':<{col_diff}} "
        f"{'Resuelto cuando':<{col_resolved}} {'Cómo probar':<{col_test}}"
    )
    sep = "─" * (col_id + col_diff + col_resolved + col_test + 3)
    lines = ["AIM — dificultad y verificación por paso", sep, header, sep]
    for step in AIM_STEPS:
        optional = " (opt.)" if step.id == "M7" else ""
        lines.append(
            f"{step.id:<{col_id}} {step.difficulty:<{col_diff}} "
            f"{step.resolved_when:<{col_resolved}} {step.test_how:<{col_test}}{optional}"
        )
    lines.append(sep)
    return "\n".join(lines)


def format_aim_step_line(step_result: AimStepResult) -> str:
    icon = "✓" if step_result.passed else "○"
    return f"{icon} {step_result.step.id} · {step_result.step.title}"


def format_aim_report(snapshot: AimSnapshot) -> str:
    lines = [
        "AIM — Runa target (cliente Tibia viejo)",
        "═" * 48,
        f"CAM: {'vivo' if snapshot.cam_live else '—'} · {snapshot.cam_path or 'sin .cam'}",
        f"Visual: {snapshot.visual_targeting.reason}",
        f"Battle visual: {snapshot.visual_targeting.panel_detail}",
        f"Clic runa: {snapshot.map_click_label}",
        f"Modo: {snapshot.settings.mode} · Auto: {'ON' if snapshot.settings.enabled else 'OFF'}",
        f"Listo (V0–M4): {'SÍ' if snapshot.ready_for_rune else 'NO'}",
        "",
        "PASOS",
        "─" * 48,
    ]
    for sr in snapshot.steps:
        lines.append(format_aim_step_line(sr))
        lines.append(f"   → {sr.step.expression}")
        for check in sr.checks:
            mark = "✓" if check.passed else "✗"
            lines.append(f"      {mark} {check.label}: {check.detail}")
        if not sr.passed:
            lines.append(f"      ↳ Si falla: {sr.step.if_fail}")
        lines.append("")
    lines.append("Doc completo: AIM_PLAYBOOK.md")
    return "\n".join(lines)


def load_aim_doc_markdown() -> str:
    if AIM_DOC_PATH.is_file():
        return AIM_DOC_PATH.read_text(encoding="utf-8")
    return "# AIM_PLAYBOOK\n\n(Documento no encontrado)\n"
