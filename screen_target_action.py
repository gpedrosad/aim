"""Uso rápido de item/runa sobre target visible en el viewport."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import AppKit

from battle_auto_attack import map_click_point
from battle_vision import BattleRegion, capture_region, screen_capture_granted
from client_cam_hp import CamStatsWatcher
from inject_targets import resolve_attack_creature
from input_sim import click_at, right_click_at
from macro_config import (
    MIN_RUNE_ITEM_AREA_HEIGHT,
    MIN_RUNE_ITEM_AREA_WIDTH,
    MIN_SCREEN_TARGET_AREA_HEIGHT,
    MIN_SCREEN_TARGET_AREA_WIDTH,
    AutoAttackSettings,
    TargetWindow,
    load_auto_attack_settings,
    load_target_window,
    refresh_target_window_geometry,
)

DEBUG_CAPTURE_PATH = Path(__file__).resolve().parent / "aim_history" / "latest-screen-target-candidate.png"
DEFAULT_SCREEN_TARGET_W = 340
DEFAULT_SCREEN_TARGET_H = 280
VIEWPORT_SAMPLE_STEP = 4
VIEWPORT_COL_RATIO_THRESHOLD = 0.18
VIEWPORT_ROW_RATIO_THRESHOLD = 0.28


@dataclass(frozen=True)
class ScreenTargetVisual:
    screen_capture_ok: bool
    area_bounds: tuple[int, int, int, int] | None = None
    target_bounds: tuple[int, int, int, int] | None = None
    target_point: tuple[float, float] | None = None
    detection_source: str = ""
    reason: str = "Sin evaluación visual"
    debug_capture_path: str | None = None

    @property
    def target_visible(self) -> bool:
        return self.target_point is not None


@dataclass(frozen=True)
class ScreenTargetActionResult:
    ok: bool
    reason: str
    source: str = ""
    target_point: tuple[float, float] | None = None
    item_point: tuple[float, float] | None = None
    visual: ScreenTargetVisual | None = None


def _bytes_per_pixel(bytes_per_row: int, width: int) -> int:
    if width <= 0:
        return 4
    return max(4, bytes_per_row // width)


def _pixel_rgb(data: bytes, bytes_per_row: int, width: int, x: int, y: int) -> tuple[int, int, int]:
    bpp = _bytes_per_pixel(bytes_per_row, width)
    offset = y * bytes_per_row + x * bpp
    if offset + 2 >= len(data):
        return 0, 0, 0
    b = int(data[offset])
    g = int(data[offset + 1])
    r = int(data[offset + 2])
    return r, g, b


def _is_target_red(r: int, g: int, b: int) -> bool:
    return r >= 150 and (r - g) >= 45 and (r - b) >= 45 and g <= 135 and b <= 135


def _is_viewport_active_pixel(r: int, g: int, b: int) -> bool:
    max_c = max(r, g, b)
    min_c = min(r, g, b)
    spread = max_c - min_c
    if max_c < 28:
        return False
    if spread >= 28:
        return True
    if b >= 92 and (b - r) >= 18 and (b - g) >= 10:
        return True
    if g >= 82 and (g - r) >= 16 and (g - b) >= 8:
        return True
    return False


def _best_ratio_run(
    ratios: list[float],
    *,
    threshold: float,
    min_len: int,
) -> tuple[int, int] | None:
    best: tuple[int, int] | None = None
    best_len = 0
    best_avg = 0.0
    run_start: int | None = None
    total = 0.0
    count = 0
    for idx, ratio in enumerate(ratios):
        if ratio >= threshold:
            if run_start is None:
                run_start = idx
                total = 0.0
                count = 0
            total += ratio
            count += 1
            continue
        if run_start is not None and count >= min_len:
            avg = total / float(max(count, 1))
            if count > best_len or (count == best_len and avg > best_avg):
                best = (run_start, idx - 1)
                best_len = count
                best_avg = avg
        run_start = None
        total = 0.0
        count = 0
    if run_start is not None and count >= min_len:
        avg = total / float(max(count, 1))
        if count > best_len or (count == best_len and avg > best_avg):
            best = (run_start, len(ratios) - 1)
    return best


def _infer_viewport_bounds_from_capture(
    captured: tuple[bytes, int, int, int, object],
) -> tuple[int, int, int, int] | None:
    data, width, height, bytes_per_row, _image = captured
    if width < MIN_SCREEN_TARGET_AREA_WIDTH or height < MIN_SCREEN_TARGET_AREA_HEIGHT:
        return None

    step = VIEWPORT_SAMPLE_STEP
    sample_w = max(width // step, 1)
    sample_h = max(height // step, 1)
    grid = bytearray(sample_w * sample_h)
    col_hits = [0] * sample_w

    for sy in range(sample_h):
        y = min((sy * step) + (step // 2), height - 1)
        row_offset = sy * sample_w
        for sx in range(sample_w):
            x = min((sx * step) + (step // 2), width - 1)
            r, g, b = _pixel_rgb(data, bytes_per_row, width, x, y)
            if not _is_viewport_active_pixel(r, g, b):
                continue
            grid[row_offset + sx] = 1
            col_hits[sx] += 1

    rows_per_col = max(sample_h, 1)
    col_ratios = [hits / float(rows_per_col) for hits in col_hits]
    col_run = _best_ratio_run(
        col_ratios,
        threshold=VIEWPORT_COL_RATIO_THRESHOLD,
        min_len=max(sample_w // 6, MIN_SCREEN_TARGET_AREA_WIDTH // step),
    )
    if col_run is None:
        return None
    left_i, right_i = col_run

    row_hits = [0] * sample_h
    cols_in_run = max((right_i - left_i) + 1, 1)
    for sy in range(sample_h):
        row_offset = sy * sample_w
        hits = 0
        for sx in range(left_i, right_i + 1):
            hits += int(grid[row_offset + sx])
        row_hits[sy] = hits
    row_ratios = [hits / float(cols_in_run) for hits in row_hits]
    row_run = _best_ratio_run(
        row_ratios,
        threshold=VIEWPORT_ROW_RATIO_THRESHOLD,
        min_len=max(sample_h // 5, MIN_SCREEN_TARGET_AREA_HEIGHT // step),
    )
    if row_run is None:
        return None
    top_i, bottom_i = row_run

    expand_x = max(12, width // 100)
    expand_y = max(10, height // 100)
    left = max((left_i * step) - expand_x, 0)
    top = max((top_i * step) - expand_y, 0)
    right = min(((right_i + 1) * step) + expand_x, width)
    bottom = min(((bottom_i + 1) * step) + expand_y, height)

    bounds_w = max(right - left, 0)
    bounds_h = max(bottom - top, 0)
    if bounds_w < MIN_SCREEN_TARGET_AREA_WIDTH or bounds_h < MIN_SCREEN_TARGET_AREA_HEIGHT:
        return None
    return (left, top, bounds_w, bounds_h)


def infer_screen_target_viewport_region(target: TargetWindow) -> BattleRegion | None:
    if not target.is_valid() or not bool(screen_capture_granted()):
        return None
    captured = capture_region(
        BattleRegion(
            x=int(target.x),
            y=int(target.y),
            width=int(target.width),
            height=int(target.height),
            window_id=int(target.window_id or 0),
        )
    )
    if captured is None:
        return None
    bounds = _infer_viewport_bounds_from_capture(captured)
    if bounds is None:
        return None
    return _clamp_region(
        target,
        local_x=int(bounds[0]),
        local_y=int(bounds[1]),
        width=int(bounds[2]),
        height=int(bounds[3]),
        min_width=MIN_SCREEN_TARGET_AREA_WIDTH,
        min_height=MIN_SCREEN_TARGET_AREA_HEIGHT,
    )


def _write_debug_capture(captured: tuple[bytes, int, int, int, object], path: Path = DEBUG_CAPTURE_PATH) -> str | None:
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


def _activate_target_app(target: TargetWindow) -> bool:
    pid = int(getattr(target, "pid", 0) or 0)
    if pid <= 0:
        return False
    try:
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if app is None:
            return False
        options = 0
        options |= int(getattr(AppKit, "NSApplicationActivateAllWindows", 1))
        options |= int(getattr(AppKit, "NSApplicationActivateIgnoringOtherApps", 2))
        return bool(app.activateWithOptions_(options))
    except Exception:
        return False


def _ensure_target_frontmost(target: TargetWindow) -> bool:
    if not target.is_valid():
        return False
    try:
        if target.is_frontmost():
            return True
    except Exception:
        return False
    _activate_target_app(target)
    for _ in range(4):
        time.sleep(0.04)
        try:
            if target.is_frontmost():
                return True
        except Exception:
            return False
    return False


def _clamp_region(
    target: TargetWindow,
    *,
    local_x: int,
    local_y: int,
    width: int,
    height: int,
    min_width: int,
    min_height: int,
) -> BattleRegion | None:
    x = max(0, int(local_x))
    y = max(0, int(local_y))
    max_width = max(target.width - x - 4, 0)
    max_height = max(target.height - y - 4, 0)
    final_w = min(int(width), max_width)
    final_h = min(int(height), max_height)
    if final_w < min_width or final_h < min_height:
        return None
    return BattleRegion(
        x=target.x + x,
        y=target.y + y,
        width=final_w,
        height=final_h,
        row_height=22,
        window_id=int(target.window_id or 0),
    )


def screen_target_region(target: TargetWindow, settings: AutoAttackSettings) -> BattleRegion | None:
    if not target.is_valid():
        return None
    if bool(getattr(settings, "screen_target_area_enabled", False)):
        region = _clamp_region(
            target,
            local_x=int(getattr(settings, "screen_target_area_x", 0) or 0),
            local_y=int(getattr(settings, "screen_target_area_y", 0) or 0),
            width=int(getattr(settings, "screen_target_area_width", 0) or 0),
            height=int(getattr(settings, "screen_target_area_height", 0) or 0),
            min_width=MIN_SCREEN_TARGET_AREA_WIDTH,
            min_height=MIN_SCREEN_TARGET_AREA_HEIGHT,
        )
        if region is not None:
            return region
    center_x = max(0, min(int(getattr(settings, "map_center_x", target.width // 2) or 0), target.width - 1))
    center_y = max(0, min(int(getattr(settings, "map_center_y", target.height // 2) or 0), target.height - 1))
    return _clamp_region(
        target,
        local_x=center_x - (DEFAULT_SCREEN_TARGET_W // 2),
        local_y=center_y - (DEFAULT_SCREEN_TARGET_H // 2),
        width=DEFAULT_SCREEN_TARGET_W,
        height=DEFAULT_SCREEN_TARGET_H,
        min_width=MIN_SCREEN_TARGET_AREA_WIDTH,
        min_height=MIN_SCREEN_TARGET_AREA_HEIGHT,
    )


def rune_item_region(target: TargetWindow, settings: AutoAttackSettings) -> BattleRegion | None:
    if not target.is_valid() or not bool(getattr(settings, "rune_item_area_enabled", False)):
        return None
    return _clamp_region(
        target,
        local_x=int(getattr(settings, "rune_item_area_x", 0) or 0),
        local_y=int(getattr(settings, "rune_item_area_y", 0) or 0),
        width=int(getattr(settings, "rune_item_area_width", 0) or 0),
        height=int(getattr(settings, "rune_item_area_height", 0) or 0),
        min_width=MIN_RUNE_ITEM_AREA_WIDTH,
        min_height=MIN_RUNE_ITEM_AREA_HEIGHT,
    )


def rune_item_click_point(target: TargetWindow, settings: AutoAttackSettings) -> tuple[float, float] | None:
    region = rune_item_region(target, settings)
    if region is None:
        return None
    return (
        float(region.x + (region.width / 2.0)),
        float(region.y + (region.height / 2.0)),
    )


def _best_red_component_bbox(captured: tuple[bytes, int, int, int, object]) -> tuple[int, int, int, int] | None:
    data, width, height, bytes_per_row, _image = captured
    if width <= 0 or height <= 0:
        return None

    mask = bytearray(width * height)
    for y in range(height):
        for x in range(width):
            r, g, b = _pixel_rgb(data, bytes_per_row, width, x, y)
            if _is_target_red(r, g, b):
                mask[y * width + x] = 1

    visited = bytearray(width * height)
    best_score = -1.0
    best_bbox: tuple[int, int, int, int] | None = None
    neighbors = (-1, 1, -width, width, -width - 1, -width + 1, width - 1, width + 1)

    for idx, is_red in enumerate(mask):
        if not is_red or visited[idx]:
            continue
        queue = [idx]
        visited[idx] = 1
        head = 0
        count = 0
        min_x = max_x = idx % width
        min_y = max_y = idx // width

        while head < len(queue):
            cur = queue[head]
            head += 1
            x = cur % width
            y = cur // width
            count += 1
            if x < min_x:
                min_x = x
            if x > max_x:
                max_x = x
            if y < min_y:
                min_y = y
            if y > max_y:
                max_y = y
            for delta in neighbors:
                nxt = cur + delta
                if nxt < 0 or nxt >= len(mask) or visited[nxt] or not mask[nxt]:
                    continue
                nx = nxt % width
                ny = nxt // width
                if abs(nx - x) > 1 or abs(ny - y) > 1:
                    continue
                visited[nxt] = 1
                queue.append(nxt)

        bbox_w = max_x - min_x + 1
        bbox_h = max_y - min_y + 1
        if bbox_w < 10 or bbox_h < 10 or count < 20:
            continue
        area = bbox_w * bbox_h
        density = count / float(max(area, 1))
        if density > 0.80:
            continue
        aspect = bbox_w / float(max(bbox_h, 1))
        score = float(count)
        if 0.45 <= aspect <= 1.90:
            score += 18.0
        if 0.05 <= density <= 0.55:
            score += 20.0
        if 12 <= bbox_w <= 160:
            score += 12.0
        if 12 <= bbox_h <= 160:
            score += 12.0
        if score > best_score:
            best_score = score
            best_bbox = (min_x, min_y, bbox_w, bbox_h)
    return best_bbox


def inspect_screen_target_visual(
    target: TargetWindow,
    settings: AutoAttackSettings,
) -> ScreenTargetVisual:
    if not target.is_valid():
        return ScreenTargetVisual(screen_capture_ok=False, reason="Sin ventana objetivo")
    if not bool(screen_capture_granted()):
        return ScreenTargetVisual(screen_capture_ok=False, reason="Falta Screen Capture")
    region = screen_target_region(target, settings)
    if region is None:
        return ScreenTargetVisual(screen_capture_ok=True, reason="Zona target pantalla no configurada")
    captured = capture_region(region)
    if captured is None:
        return ScreenTargetVisual(
            screen_capture_ok=True,
            area_bounds=(region.x, region.y, region.width, region.height),
            reason="No se pudo capturar la zona target",
        )
    debug_capture_path = _write_debug_capture(captured)
    bbox = _best_red_component_bbox(captured)
    if bbox is None:
        return ScreenTargetVisual(
            screen_capture_ok=True,
            area_bounds=(region.x, region.y, region.width, region.height),
            reason="No se detectó marco rojo del target",
            debug_capture_path=debug_capture_path,
        )
    bx, by, bw, bh = bbox
    point = (
        float(region.x + bx + (bw / 2.0)),
        float(region.y + by + (bh / 2.0)),
    )
    return ScreenTargetVisual(
        screen_capture_ok=True,
        area_bounds=(region.x, region.y, region.width, region.height),
        target_bounds=(region.x + bx, region.y + by, bw, bh),
        target_point=point,
        detection_source="color",
        reason=f"Target rojo detectado en pantalla ({int(point[0])},{int(point[1])})",
        debug_capture_path=debug_capture_path,
    )


def choose_screen_target_point(
    *,
    target: TargetWindow,
    tracker,
    settings: AutoAttackSettings,
) -> tuple[tuple[float, float] | None, str, str, ScreenTargetVisual]:
    visual = inspect_screen_target_visual(target, settings)
    if visual.target_point is not None:
        return visual.target_point, visual.reason, "color", visual
    if tracker is not None and getattr(tracker, "self_pos", None) is not None:
        creature = resolve_attack_creature(tracker)
        if creature is not None:
            point = map_click_point(target, tracker.self_pos, creature, settings)
            if point is not None:
                return point, f"Target por posición .cam → {creature.name}", "position", visual
    return None, visual.reason, "none", visual


def perform_screen_target_item_use(
    *,
    target: TargetWindow,
    tracker,
    settings: AutoAttackSettings,
) -> ScreenTargetActionResult:
    if not target.is_valid():
        return ScreenTargetActionResult(ok=False, reason="Sin ventana objetivo")
    item_point = rune_item_click_point(target, settings)
    if item_point is None:
        return ScreenTargetActionResult(ok=False, reason="Zona item/runa no configurada")
    target_point, reason, source, visual = choose_screen_target_point(target=target, tracker=tracker, settings=settings)
    if target_point is None:
        return ScreenTargetActionResult(
            ok=False,
            reason=reason,
            source=source,
            item_point=item_point,
            visual=visual,
        )
    if not _ensure_target_frontmost(target):
        return ScreenTargetActionResult(
            ok=False,
            reason="No se pudo traer el juego al frente",
            source="focus",
            target_point=target_point,
            item_point=item_point,
            visual=visual,
        )
    right_click_at(item_point[0], item_point[1])
    delay_ms = max(int(getattr(settings, "screen_target_apply_delay_ms", 35) or 35), 0)
    if delay_ms > 0:
        time.sleep(delay_ms / 1000.0)
    click_at(target_point[0], target_point[1], double=False)
    return ScreenTargetActionResult(
        ok=True,
        reason=f"Item/runa → target ({int(target_point[0])},{int(target_point[1])})",
        source=source,
        target_point=target_point,
        item_point=item_point,
        visual=visual,
    )


def perform_screen_target_item_use_live() -> ScreenTargetActionResult:
    settings = load_auto_attack_settings()
    target = refresh_target_window_geometry(load_target_window())
    watcher = CamStatsWatcher()
    watcher.poll()
    tracker = watcher.event_log.visible if watcher.event_log is not None else None
    return perform_screen_target_item_use(target=target, tracker=tracker, settings=settings)


__all__ = [
    "DEBUG_CAPTURE_PATH",
    "DEFAULT_SCREEN_TARGET_H",
    "DEFAULT_SCREEN_TARGET_W",
    "ScreenTargetActionResult",
    "ScreenTargetVisual",
    "choose_screen_target_point",
    "infer_screen_target_viewport_region",
    "inspect_screen_target_visual",
    "perform_screen_target_item_use",
    "perform_screen_target_item_use_live",
    "rune_item_click_point",
    "rune_item_region",
    "screen_target_region",
]
