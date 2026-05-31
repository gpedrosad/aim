"""Auto-ataque guiado por datos del .cam (criaturas, battle list, posición)."""

from __future__ import annotations

import time
from dataclasses import dataclass

import AppKit

from battle_vision import BattleRegion, BattleSnapshot, analyze_battle, detect_battle_region, row_screen_point, screen_capture_granted
from client_cam_creatures import (
    VIEWPORT_PRUNE_TILES,
    MapCreature,
    VisibleCreatureTracker,
    should_track_named,
)
from input_sim import click_at, post_mouse_event, press_key
from inject_targets import resolve_attack_creature
from macro_config import (
    ATTACK_MODE_AUTO,
    ATTACK_MODE_BATTLE,
    ATTACK_MODE_HOTKEY,
    ATTACK_MODE_INJECT,
    ATTACK_MODE_MAP_TILE,
    AutoAttackSettings,
    TargetWindow,
)

try:
    from macro_config import ATTACK_MODE_RUNE
except ImportError:
    ATTACK_MODE_RUNE = "rune_target"
from inject_queue import inject_pending_path, inject_queue_path, read_last_command
from inject_combat import shared_combat_controller

DEFAULT_AUTO_ATTACK_COOLDOWN_MS = 800
DEFAULT_BATTLE_OFFSET_X = 730
DEFAULT_BATTLE_OFFSET_Y = 95
DEFAULT_MAP_CENTER_X = 450
DEFAULT_MAP_CENTER_Y = 380
DEFAULT_TILE_PX = 32
DEFAULT_ATTACK_KEY_CODE = 49  # Space
AUTO_BATTLE_ROW_HEIGHT = 22
_BATTLE_REGION_CACHE: dict[tuple[int, int, int, int, int], BattleRegion] = {}


@dataclass(frozen=True)
class AutoAttackResult:
    skipped: bool
    reason: str


@dataclass(frozen=True)
class BattleVisionDecision:
    point: tuple[float, float] | None
    reason: str
    snapshot: BattleSnapshot | None = None


def mouse_screen_point_top_left() -> tuple[float, float]:
    """Posición del mouse en coords de pantalla (origen arriba-izquierda, como CGEvent)."""
    loc = AppKit.NSEvent.mouseLocation()
    screen = AppKit.NSScreen.mainScreen()
    if screen is None:
        return float(loc.x), float(loc.y)
    height = float(screen.frame().size.height)
    return float(loc.x), height - float(loc.y)


def calibrate_offset_from_mouse(target: TargetWindow) -> tuple[int, int] | None:
    if not target.is_valid():
        return None
    sx, sy = mouse_screen_point_top_left()
    ox = int(round(sx - target.x))
    oy = int(round(sy - target.y))
    if ox < 0 or oy < 0 or ox > target.width or oy > target.height:
        return None
    return ox, oy


def calibrate_battle_offset_from_mouse(target: TargetWindow) -> tuple[int, int] | None:
    return calibrate_offset_from_mouse(target)


def calibrate_map_center_from_mouse(target: TargetWindow) -> tuple[int, int] | None:
    return calibrate_offset_from_mouse(target)


def battle_click_point(target: TargetWindow, settings: AutoAttackSettings) -> tuple[float, float] | None:
    if not target.is_valid():
        return None
    return (
        float(target.x + settings.battle_offset_x),
        float(target.y + settings.battle_offset_y),
    )


def map_click_point(
    target: TargetWindow,
    self_pos: tuple[int, int, int],
    creature: MapCreature,
    settings: AutoAttackSettings,
) -> tuple[float, float] | None:
    """Convierte posición del monstruo (0x6A) + tu posición (0x6D) → píxel en pantalla."""
    if not target.is_valid():
        return None
    sx, sy, sz = self_pos
    if abs(creature.z - sz) > 1:
        return None
    dx = creature.x - sx
    dy = creature.y - sy
    tile = max(8, settings.tile_px)
    return (
        float(target.x + settings.map_center_x + dx * tile),
        float(target.y + settings.map_center_y + dy * tile),
    )


def nearby_creatures(tracker: VisibleCreatureTracker) -> list[MapCreature]:
    if tracker.self_pos is None:
        return []
    sx, sy, sz = tracker.self_pos
    rows: list[MapCreature] = []
    for creature in tracker.by_name.values():
        if creature.is_player or not should_track_named(creature):
            continue
        if abs(creature.z - sz) > 1:
            continue
        if abs(creature.x - sx) + abs(creature.y - sy) > VIEWPORT_PRUNE_TILES:
            continue
        rows.append(creature)
    return rows


def nearby_creature_names(tracker: VisibleCreatureTracker) -> list[str]:
    return sorted(creature.name for creature in nearby_creatures(tracker))


def pick_nearest_creature(tracker: VisibleCreatureTracker) -> MapCreature | None:
    if tracker.self_pos is None:
        return None
    sx, sy, sz = tracker.self_pos
    best: MapCreature | None = None
    best_dist = 10**9
    for creature in nearby_creatures(tracker):
        dist = abs(creature.x - sx) + abs(creature.y - sy)
        if dist < best_dist:
            best_dist = dist
            best = creature
    return best


def pick_nearest_creature_with_id(tracker: VisibleCreatureTracker) -> MapCreature | None:
    if tracker.self_pos is None:
        return None
    sx, sy, _ = tracker.self_pos
    best: MapCreature | None = None
    best_dist = 10**9
    for creature in nearby_creatures(tracker):
        if creature.creature_id is None:
            continue
        dist = abs(creature.x - sx) + abs(creature.y - sy)
        if dist < best_dist:
            best_dist = dist
            best = creature
    return best


def resolve_battle_id(tracker: VisibleCreatureTracker) -> int | None:
    if tracker.battle_target_id is not None:
        return tracker.battle_target_id
    if tracker.battle_ids:
        return min(tracker.battle_ids)
    return None


def has_attackable_targets(tracker: VisibleCreatureTracker) -> bool:
    if tracker.battle_ids:
        return True
    return bool(nearby_creatures(tracker))


def _rune_setting(settings: AutoAttackSettings, name: str, default):
    return getattr(settings, name, default)


def format_auto_attack_report(
    *,
    target: TargetWindow,
    tracker: VisibleCreatureTracker | None,
    settings: AutoAttackSettings,
    cam_live: bool,
    cam_path: str | None = None,
) -> str:
    mode_labels = {
        ATTACK_MODE_AUTO: "Auto (.cam → código)",
        ATTACK_MODE_INJECT: "Inyectar (.cam → protocolo)",
        ATTACK_MODE_HOTKEY: "Hotkey (.cam, sin clic)",
        ATTACK_MODE_MAP_TILE: "Mapa (.cam → tile)",
        ATTACK_MODE_BATTLE: "Battle list (clic)",
        ATTACK_MODE_RUNE: "Runa en objetivo (.cam)",
    }
    lines = [
        "Diagnóstico auto ataque",
        f"Modo: {mode_labels.get(settings.mode, settings.mode)}",
        f"Ventana: {target.label() if target.is_valid() else '— (elegí ventana arriba)'}",
    ]
    if settings.mode == ATTACK_MODE_AUTO:
        lines.append("Estrategia: Battle por visión; fallback a tile detectado en .cam")
    elif settings.mode == ATTACK_MODE_BATTLE:
        point = battle_click_point(target, settings)
        if point is not None:
            lines.append(f"Clic battle: ({point[0]:.0f}, {point[1]:.0f})")
    elif settings.mode == ATTACK_MODE_MAP_TILE:
        lines.append(
            f"Centro mapa: ({settings.map_center_x}, {settings.map_center_y}) · "
            f"tile={settings.tile_px}px"
        )
    elif settings.mode == ATTACK_MODE_RUNE:
        lines.append(
            f"Centro mapa: ({settings.map_center_x}, {settings.map_center_y}) · "
            f"tile={settings.tile_px}px"
        )
        lines.append(
            f"Tecla runa: código {_rune_setting(settings, 'rune_key_code', 120)} · "
            f"delay={_rune_setting(settings, 'rune_activate_delay_ms', 60)}ms"
        )
        lines.append(
            f"Requiere target battle: {'sí' if _rune_setting(settings, 'rune_require_battle_target', True) else 'no'} · "
            f"solo jugadores: {'sí' if _rune_setting(settings, 'rune_players_only', False) else 'no'}"
        )
    elif settings.mode == ATTACK_MODE_INJECT:
        queue = inject_queue_path(cam_path)
        pending = inject_pending_path(cam_path)
        lines.append("Estrategia: cola inject_queue.jsonl + inject_pending.hex (hook Frida)")
        lines.append(f"Cola: {queue if queue else '— (sin records/)'}")
        lines.append(f"Pendiente: {pending if pending else '—'}")
        last = read_last_command(cam_path)
        if last is not None:
            bid = f"0x{last.battle_id:08x}" if last.battle_id is not None else "—"
            lines.append(
                f"Último comando: cid=0x{last.creature_id:08x} bid={bid} → {last.name or '?'}"
            )
    else:
        lines.append(f"Tecla: código {settings.attack_key_code} (Space=49)")
    lines.append(f"Requiere objetivo .cam: {'sí' if settings.require_cam_target else 'no'}")
    lines.append(f"CAM en vivo: {'sí' if cam_live else 'no (inicia grabación CAM)'}")
    if target.is_valid():
        lines.append(
            f"Juego al frente: {'sí' if target.is_frontmost() else 'no (no enviará teclas/clics)'}"
        )
    if tracker is None:
        lines.append("Tracker .cam: sin datos (activa grabación CAM)")
        lines.append("")
        if settings.mode == ATTACK_MODE_INJECT:
            lines.append("Nota: activa CAM y el hook Frida (tools/run_inject_hook.sh).")
        else:
            lines.append("Nota: el macro NO envía paquetes 0x82/0xC0 al juego; solo lee .cam.")
        return "\n".join(lines)
    lines.append(f"Battle ids: {len(tracker.battle_ids)}")
    if tracker.battle_target_id is not None:
        lines.append(f"Target battle: 0x{tracker.battle_target_id:08x}")
    if tracker.self_pos is not None:
        sx, sy, sz = tracker.self_pos
        lines.append(f"Tu posición: ({sx},{sy},z{sz})")
    creatures = nearby_creatures(tracker)
    if creatures:
        lines.append("Criaturas (.cam):")
        for creature in creatures[:6]:
            cid = f" id=0x{creature.creature_id:08x}" if creature.creature_id is not None else ""
            lines.append(f"  · {creature.name} @ {creature.pos_label()}{cid}")
        nearest = pick_nearest_creature(tracker)
        if (
            nearest
            and settings.mode in (ATTACK_MODE_AUTO, ATTACK_MODE_MAP_TILE)
            and tracker.self_pos is not None
        ):
            point = map_click_point(target, tracker.self_pos, nearest, settings)
            if point is not None:
                lines.append(
                    f"Clic mapa → {nearest.name}: ({point[0]:.0f}, {point[1]:.0f})"
                )
    else:
        lines.append("Criaturas cerca: ninguna parseada en 0x6A")
    if settings.mode == ATTACK_MODE_RUNE:
        rune_creature = resolve_attack_creature(tracker)
        if rune_creature is not None and tracker.self_pos is not None:
            point = map_click_point(target, tracker.self_pos, rune_creature, settings)
            if point is not None:
                lines.append(
                    f"Clic runa → {rune_creature.name}: ({point[0]:.0f}, {point[1]:.0f})"
                )
        require_bt = _rune_setting(settings, "rune_require_battle_target", True)
        if require_bt:
            would_attack = tracker.battle_target_id is not None
        else:
            would_attack = rune_creature is not None
    else:
        would_attack = has_attackable_targets(tracker) or not settings.require_cam_target
    lines.append("¿Atacaría ahora?: " + ("sí" if would_attack else "no"))
    if settings.mode == ATTACK_MODE_INJECT:
        with_id = pick_nearest_creature_with_id(tracker)
        if with_id is not None and with_id.creature_id is not None:
            bid = resolve_battle_id(tracker)
            bid_label = f"0x{bid:08x}" if bid is not None else "—"
            lines.append(
                f"Próximo inject: cid=0x{with_id.creature_id:08x} bid={bid_label} → {with_id.name}"
            )
        else:
            lines.append("Próximo inject: sin creature_id (esperá paquete 0x6B/0x6C)")
    lines.append("")
    if settings.mode == ATTACK_MODE_INJECT:
        lines.append("Modo inject: no usa teclado/ratón; el hook Wine debe enviar los bytes.")
    else:
        lines.append("El macro lee .cam; no inyecta protocolo. Auto usa detección visual del Battle.")
    if settings.mode == ATTACK_MODE_MAP_TILE:
        lines.append("Calibrar mapa: mouse sobre tu personaje → «Calibrar mapa».")
    elif settings.mode == ATTACK_MODE_BATTLE:
        lines.append("Calibrar battle: mouse sobre 1er monstruo en Battle → «Calibrar battle».")
    elif settings.mode == ATTACK_MODE_AUTO:
        lines.append("Auto requiere Screen Capture para detectar filas del panel Battle.")
    elif settings.mode == ATTACK_MODE_RUNE:
        lines.append("Runa: clic objetivo → tecla runa → clic tile (sin tecla de ataque).")
        lines.append("Calibrar mapa: mouse sobre tu personaje → «Calibrar mapa».")
    return "\n".join(lines)


def _skip_unless_game_ready(
    target: TargetWindow,
    *,
    x: float | None = None,
    y: float | None = None,
) -> AutoAttackResult | None:
    if not target.is_valid():
        return AutoAttackResult(skipped=True, reason="sin ventana objetivo")
    if not target.is_frontmost():
        return AutoAttackResult(skipped=True, reason="juego no al frente (omitido)")
    if x is not None and y is not None and not target.contains_screen_point(x, y):
        return AutoAttackResult(
            skipped=True,
            reason=f"fuera de ventana juego ({x:.0f},{y:.0f})",
        )
    return None


def _perform_hotkey_attack(
    *,
    target: TargetWindow,
    tracker: VisibleCreatureTracker,
    settings: AutoAttackSettings,
) -> AutoAttackResult:
    blocked = _skip_unless_game_ready(target)
    if blocked is not None:
        return blocked
    nearest = pick_nearest_creature(tracker)
    label = nearest.name if nearest is not None else "battle/objetivo"
    press_key(settings.attack_key_code)
    return AutoAttackResult(
        skipped=False,
        reason=f"hotkey → {label} · battle={len(tracker.battle_ids)}",
    )


def _perform_map_tile_attack(
    *,
    target: TargetWindow,
    tracker: VisibleCreatureTracker,
    settings: AutoAttackSettings,
    follow_up_key: bool | None = None,
    double_click: bool = True,
) -> AutoAttackResult:
    if tracker.self_pos is None:
        return AutoAttackResult(skipped=True, reason="sin posición 0x6D")
    creature = pick_nearest_creature(tracker)
    if creature is None:
        return AutoAttackResult(skipped=True, reason="sin criatura 0x6A cerca")
    point = map_click_point(target, tracker.self_pos, creature, settings)
    if point is None:
        return AutoAttackResult(skipped=True, reason="sin punto mapa")
    x, y = point
    blocked = _skip_unless_game_ready(target, x=x, y=y)
    if blocked is not None:
        return blocked
    click_at(x, y, double=double_click)
    should_press_key = settings.use_attack_key if follow_up_key is None else follow_up_key
    if should_press_key:
        time.sleep(0.06)
        press_key(settings.attack_key_code)
    return AutoAttackResult(
        skipped=False,
        reason=f"mapa {creature.name} ({x:.0f},{y:.0f}) Δ({creature.x - tracker.self_pos[0]},{creature.y - tracker.self_pos[1]})",
    )


def _perform_rune_attack(
    *,
    target: TargetWindow,
    tracker: VisibleCreatureTracker,
    settings: AutoAttackSettings,
) -> AutoAttackResult:
    if tracker.self_pos is None:
        return AutoAttackResult(skipped=True, reason="sin posición 0x6D")
    if _rune_setting(settings, "rune_require_battle_target", True) and tracker.battle_target_id is None:
        return AutoAttackResult(skipped=True, reason="sin battle target")
    creature = resolve_attack_creature(tracker)
    if creature is None:
        return AutoAttackResult(skipped=True, reason="sin criatura para runa")
    if _rune_setting(settings, "rune_players_only", False) and not creature.is_player:
        return AutoAttackResult(skipped=True, reason="runa solo jugadores")
    point = map_click_point(target, tracker.self_pos, creature, settings)
    if point is None:
        return AutoAttackResult(skipped=True, reason="sin punto mapa")
    x, y = point
    blocked = _skip_unless_game_ready(target, x=x, y=y)
    if blocked is not None:
        return blocked
    press_key(int(_rune_setting(settings, "rune_key_code", 120)))
    delay_ms = max(int(_rune_setting(settings, "rune_activate_delay_ms", 60) or 60), 0)
    if delay_ms > 0:
        time.sleep(delay_ms / 1000.0)
    click_at(x, y, double=False)
    if _rune_setting(settings, "rune_return_mouse", True):
        post_mouse_event(
            "move",
            float(target.x + settings.map_center_x),
            float(target.y + settings.map_center_y),
            click_state=0,
        )
    return AutoAttackResult(
        skipped=False,
        reason=f"runa → {creature.name} ({x:.0f},{y:.0f})",
    )


def _perform_battle_click_attack(
    *,
    target: TargetWindow,
    tracker: VisibleCreatureTracker,
    settings: AutoAttackSettings,
    allow_manual_fallback: bool = True,
    follow_up_key: bool | None = None,
    force_single_click: bool = False,
    skip_when_targeted: bool = False,
) -> AutoAttackResult:
    vision = _battle_vision_target(target)
    if vision.snapshot is not None and vision.snapshot.targeted_row is not None and skip_when_targeted:
        return AutoAttackResult(skipped=True, reason="battle ya tiene target visual")
    if vision.point is not None:
        x, y = vision.point
        blocked = _skip_unless_game_ready(target, x=x, y=y)
        if blocked is not None:
            return blocked
        click_at(x, y, double=False if force_single_click else settings.double_click_battle)
        should_press_key = settings.use_attack_key if follow_up_key is None else follow_up_key
        if should_press_key:
            time.sleep(0.06)
            press_key(settings.attack_key_code)
        return AutoAttackResult(skipped=False, reason=vision.reason)

    if not allow_manual_fallback:
        return AutoAttackResult(skipped=True, reason=vision.reason)

    point = battle_click_point(target, settings)
    if point is None:
        return AutoAttackResult(skipped=True, reason="sin ventana objetivo")
    x, y = point
    blocked = _skip_unless_game_ready(target, x=x, y=y)
    if blocked is not None:
        return blocked
    click_at(x, y, double=False if force_single_click else settings.double_click_battle)
    should_press_key = settings.use_attack_key if follow_up_key is None else follow_up_key
    if should_press_key:
        time.sleep(0.06)
        press_key(settings.attack_key_code)
    return AutoAttackResult(
        skipped=False,
        reason=f"battle manual ({x:.0f},{y:.0f}) · ids={len(tracker.battle_ids)}",
    )


def _perform_auto_attack(
    *,
    target: TargetWindow,
    tracker: VisibleCreatureTracker,
    settings: AutoAttackSettings,
) -> AutoAttackResult:
    """Auto conservador: visión del Battle primero; tile .cam si no encuentra panel."""
    battle_result = _perform_battle_click_attack(
        target=target,
        tracker=tracker,
        settings=settings,
        allow_manual_fallback=False,
        follow_up_key=False,
        force_single_click=True,
        skip_when_targeted=True,
    )
    if not battle_result.skipped:
        return AutoAttackResult(skipped=False, reason=f"auto/{battle_result.reason}")
    if battle_result.reason == "battle ya tiene target visual":
        return battle_result

    map_result = _perform_map_tile_attack(
        target=target,
        tracker=tracker,
        settings=settings,
        follow_up_key=False,
        double_click=True,
    )
    if not map_result.skipped:
        return AutoAttackResult(skipped=False, reason=f"auto/{map_result.reason}")
    return battle_result


def _visual_attacking(target: TargetWindow) -> bool | None:
    if not target.is_valid() or not screen_capture_granted():
        return None
    decision = _battle_vision_target(target)
    snapshot = decision.snapshot
    if snapshot is None:
        return None
    return snapshot.targeted_row is not None


def _perform_inject_attack(
    *,
    tracker: VisibleCreatureTracker,
    cam_path: str | None,
    target: TargetWindow | None = None,
) -> AutoAttackResult:
    combat = shared_combat_controller()
    visual = _visual_attacking(target) if target is not None and target.is_valid() else None
    result = combat.tick(
        tracker,
        cam_path,
        include_players=False,
        visual_attacking=visual,
    )
    if result.injected and result.creature is not None:
        creature = result.creature
        cid = creature.creature_id
        bid = resolve_battle_id(tracker)
        bid_label = f"0x{bid:08x}" if bid is not None else "—"
        return AutoAttackResult(
            skipped=False,
            reason=f"inject cid=0x{cid:08x} bid={bid_label} → {creature.name} · {result.reason}",
        )
    if result.phase.value == "maintain":
        return AutoAttackResult(skipped=True, reason=result.reason)
    creature = pick_nearest_creature_with_id(tracker)
    if creature is None:
        return AutoAttackResult(
            skipped=True,
            reason=result.reason or "sin creature_id (esperá 0x6B/0x6C en .cam)",
        )
    return AutoAttackResult(skipped=True, reason=result.reason)


def perform_auto_attack(
    *,
    target: TargetWindow,
    tracker: VisibleCreatureTracker,
    settings: AutoAttackSettings,
    cam_path: str | None = None,
) -> AutoAttackResult:
    mode = settings.mode
    if mode == ATTACK_MODE_INJECT:
        if settings.require_cam_target and not pick_nearest_creature_with_id(tracker):
            return AutoAttackResult(
                skipped=True,
                reason=(
                    f"sin objetivo con id (battle={len(tracker.battle_ids)}, "
                    f"criaturas={len(nearby_creatures(tracker))})"
                ),
            )
        return _perform_inject_attack(tracker=tracker, cam_path=cam_path, target=target)

    if mode == ATTACK_MODE_RUNE:
        return _perform_rune_attack(target=target, tracker=tracker, settings=settings)

    if (
        mode not in (ATTACK_MODE_AUTO, ATTACK_MODE_RUNE)
        and settings.require_cam_target
        and not has_attackable_targets(tracker)
    ):
        return AutoAttackResult(
            skipped=True,
            reason=(
                f"sin objetivos (battle={len(tracker.battle_ids)}, "
                f"criaturas={len(nearby_creatures(tracker))})"
            ),
        )
    if mode == ATTACK_MODE_AUTO:
        return _perform_auto_attack(target=target, tracker=tracker, settings=settings)
    if mode == ATTACK_MODE_HOTKEY:
        return _perform_hotkey_attack(target=target, tracker=tracker, settings=settings)
    if mode == ATTACK_MODE_MAP_TILE:
        return _perform_map_tile_attack(target=target, tracker=tracker, settings=settings)
    return _perform_battle_click_attack(target=target, tracker=tracker, settings=settings)


def _battle_region_cache_key(target: TargetWindow) -> tuple[int, int, int, int, int]:
    return (target.pid, target.x, target.y, target.width, target.height)


def _battle_region_inside_target(region: BattleRegion, target: TargetWindow) -> bool:
    return (
        target.x <= region.x <= target.x + target.width
        and target.y <= region.y <= target.y + target.height
        and region.x + region.width <= target.x + target.width
        and region.y + region.height <= target.y + target.height
    )


def _battle_vision_target(target: TargetWindow) -> BattleVisionDecision:
    if not target.is_valid():
        return BattleVisionDecision(point=None, reason="sin ventana objetivo")
    if not screen_capture_granted():
        return BattleVisionDecision(point=None, reason="falta Screen Capture")

    cache_key = _battle_region_cache_key(target)
    region = _BATTLE_REGION_CACHE.get(cache_key)
    if region is not None and not _battle_region_inside_target(region, target):
        region = None
        _BATTLE_REGION_CACHE.pop(cache_key, None)

    snapshot: BattleSnapshot | None = analyze_battle(region) if region is not None else None
    if region is None or snapshot is None or not snapshot.creature_rows:
        region = detect_battle_region(target_window=target, row_height=AUTO_BATTLE_ROW_HEIGHT)
        if region is None:
            _BATTLE_REGION_CACHE.pop(cache_key, None)
            return BattleVisionDecision(point=None, reason="panel Battle no detectado")
        _BATTLE_REGION_CACHE[cache_key] = region
        snapshot = analyze_battle(region)

    if snapshot is None or not snapshot.creature_rows or snapshot.closest_row is None:
        return BattleVisionDecision(point=None, reason="Battle sin filas detectadas", snapshot=snapshot)

    point = row_screen_point(region, snapshot.closest_row, snapshot)
    distance = snapshot.distances.get(snapshot.closest_row)
    distance_text = f" dist={distance}" if distance is not None else ""
    return BattleVisionDecision(
        point=point,
        reason=f"battle visión fila {snapshot.closest_row}{distance_text}",
        snapshot=snapshot,
    )
