"""Inspección visual de AIM usando plantillas de Data/Files/Images/Targeting."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import time

from macro_config import TargetWindow

try:
    import AppKit
    import Foundation
    import Quartz
except Exception:  # pragma: no cover - entornos sin PyObjC
    AppKit = None
    Foundation = None
    Quartz = None

try:
    from battle_vision import BattleRegion, capture_region, screen_capture_granted
except Exception:  # pragma: no cover - entornos sin soporte visual macOS
    @dataclass(frozen=True)
    class BattleRegion:  # type: ignore[no-redef]
        x: int
        y: int
        width: int
        height: int
        row_height: int = 22

    capture_region = None
    screen_capture_granted = None


TARGETING_ROOT = Path(__file__).resolve().parent / "Data" / "Files" / "Images" / "Targeting"
DEBUG_CAPTURE_PATH = Path(__file__).resolve().parent / "aim_history" / "latest-battle-candidate.png"
TITLE_TEMPLATE_DIR = TARGETING_ROOT / "Battle List" / "title"
COMPACT_TEMPLATE_PATHS = (
    TARGETING_ROOT / "battlelist_small.png",
    TARGETING_ROOT / "Others" / "battlelist_small1.png",
)
EMPTY_TEMPLATE_PATHS = (
    TARGETING_ROOT / "Battle List" / "empty" / "battle_list_empty_otclient.png",
    TARGETING_ROOT / "Battle List" / "empty" / "otclient.png",
)
PREFERRED_TITLE_TEMPLATE_NAMES = (
    "battle_list.png",
    "battle_list_alt.png",
    "battle_list_otclient.png",
    "otclient.png",
    "battle_list_pxg_en.png",
    "battle_list_pxg_pt.png",
)
ROW_HEIGHT_PX = 22
VISUAL_TIMEOUT_S = 0.9


@dataclass(frozen=True)
class AimTemplateMatch:
    template_name: str
    score: float
    x: int
    y: int
    width: int
    height: int

    @property
    def label(self) -> str:
        return f"{self.template_name} ({self.score:.2f})"


@dataclass(frozen=True)
class AimTargetingVisual:
    screen_capture_ok: bool
    battle_bounds: tuple[int, int, int, int] | None = None
    candidate_bounds: tuple[tuple[int, int, int, int], ...] = ()
    battle_rows: int = 0
    targeted_row: int | None = None
    target_point: tuple[float, float] | None = None
    title_match: AimTemplateMatch | None = None
    compact_match: AimTemplateMatch | None = None
    debug_capture_path: str | None = None
    reason: str = "Sin evaluación visual"

    @classmethod
    def unavailable(cls, reason: str = "Sin evaluación visual") -> AimTargetingVisual:
        return cls(screen_capture_ok=False, reason=reason)

    @property
    def panel_detected(self) -> bool:
        return self.battle_bounds is not None

    @property
    def target_visible(self) -> bool:
        return self.targeted_row is not None

    @property
    def matched_template(self) -> AimTemplateMatch | None:
        return self.title_match or self.compact_match

    @property
    def template_label(self) -> str:
        match = self.matched_template
        return match.label if match is not None else "sin plantilla exacta"

    @property
    def bounds_label(self) -> str:
        if self.battle_bounds is None:
            return "—"
        x, y, width, height = self.battle_bounds
        return f"{width}x{height} @ ({x},{y})"

    @property
    def panel_detail(self) -> str:
        if not self.panel_detected:
            return self.reason
        return f"{self.template_label} · {self.battle_rows} filas · {self.bounds_label}"

    @property
    def target_detail(self) -> str:
        if not self.target_visible:
            return self.reason
        label = f"fila {self.targeted_row}"
        if self.target_point is not None:
            label += f" @ ({self.target_point[0]:.0f},{self.target_point[1]:.0f})"
        return f"{label} · {self.template_label}"


@dataclass(frozen=True)
class _TemplateSignature:
    name: str
    width: int
    height: int
    points: tuple[tuple[int, int, int], ...]


def _bytes_per_pixel(bytes_per_row: int, width: int) -> int:
    if width <= 0:
        return 4
    return max(4, bytes_per_row // width)


def _pixel_intensity(data: bytes, bytes_per_row: int, width: int, x: int, y: int) -> int:
    bpp = _bytes_per_pixel(bytes_per_row, width)
    offset = y * bytes_per_row + x * bpp
    if offset + 2 >= len(data):
        return 0
    return int((int(data[offset]) + int(data[offset + 1]) + int(data[offset + 2])) / 3)


def _pixel_rgb(data: bytes, bytes_per_row: int, width: int, x: int, y: int) -> tuple[int, int, int]:
    bpp = _bytes_per_pixel(bytes_per_row, width)
    offset = y * bytes_per_row + x * bpp
    if offset + 2 >= len(data):
        return 0, 0, 0
    b = int(data[offset])
    g = int(data[offset + 1])
    r = int(data[offset + 2])
    return r, g, b


def _pixel_alpha(data: bytes, bytes_per_row: int, width: int, x: int, y: int) -> int:
    bpp = _bytes_per_pixel(bytes_per_row, width)
    offset = y * bytes_per_row + x * bpp
    if bpp < 4 or offset + 3 >= len(data):
        return 255
    return int(data[offset + 3])


def _load_cgimage_bytes(path: Path) -> tuple[bytes, int, int, int] | None:
    if Quartz is None or Foundation is None or not path.is_file():
        return None
    url = Foundation.NSURL.fileURLWithPath_(str(path))
    source = Quartz.CGImageSourceCreateWithURL(url, None)
    if source is None:
        return None
    image = Quartz.CGImageSourceCreateImageAtIndex(source, 0, None)
    if image is None:
        return None
    width = int(Quartz.CGImageGetWidth(image))
    height = int(Quartz.CGImageGetHeight(image))
    bytes_per_row = int(Quartz.CGImageGetBytesPerRow(image))
    provider = Quartz.CGImageGetDataProvider(image)
    if provider is None:
        return None
    data = Quartz.CGDataProviderCopyData(provider)
    if data is None:
        return None
    return bytes(data), width, height, bytes_per_row


def _build_signature(path: Path) -> _TemplateSignature | None:
    loaded = _load_cgimage_bytes(path)
    if loaded is None:
        return None
    data, width, height, bytes_per_row = loaded
    step_x = 2 if width >= 24 else 1
    step_y = 2 if height >= 16 else 1
    points: list[tuple[int, int, int]] = []
    for y in range(0, height, step_y):
        for x in range(0, width, step_x):
            if _pixel_alpha(data, bytes_per_row, width, x, y) < 20:
                continue
            points.append((x, y, _pixel_intensity(data, bytes_per_row, width, x, y)))
    if not points:
        return None
    return _TemplateSignature(name=path.name, width=width, height=height, points=tuple(points))


@lru_cache(maxsize=1)
def _title_signatures() -> tuple[_TemplateSignature, ...]:
    if not TITLE_TEMPLATE_DIR.is_dir():
        return ()
    result: list[_TemplateSignature] = []
    for path in sorted(TITLE_TEMPLATE_DIR.glob("*.png")):
        signature = _build_signature(path)
        if signature is not None:
            result.append(signature)
    return tuple(result)


@lru_cache(maxsize=1)
def _compact_signatures() -> tuple[_TemplateSignature, ...]:
    result: list[_TemplateSignature] = []
    for path in COMPACT_TEMPLATE_PATHS:
        signature = _build_signature(path)
        if signature is not None:
            result.append(signature)
    return tuple(result)


@lru_cache(maxsize=1)
def _empty_signatures() -> tuple[_TemplateSignature, ...]:
    result: list[_TemplateSignature] = []
    for path in EMPTY_TEMPLATE_PATHS:
        signature = _build_signature(path)
        if signature is not None:
            result.append(signature)
    return tuple(result)


@lru_cache(maxsize=1)
def _preferred_title_signatures() -> tuple[_TemplateSignature, ...]:
    preferred = set(PREFERRED_TITLE_TEMPLATE_NAMES)
    return tuple(sig for sig in _title_signatures() if sig.name in preferred)


def _match_signature_at(
    captured: tuple[bytes, int, int, int, object],
    signature: _TemplateSignature,
    x: int,
    y: int,
) -> float:
    data, width, height, bytes_per_row, _image = captured
    if x < 0 or y < 0 or x + signature.width > width or y + signature.height > height:
        return 0.0
    total_diff = 0
    for sx, sy, expected in signature.points:
        actual = _pixel_intensity(data, bytes_per_row, width, x + sx, y + sy)
        total_diff += abs(actual - expected)
    max_diff = len(signature.points) * 255
    if max_diff <= 0:
        return 0.0
    return 1.0 - (total_diff / max_diff)


def _best_template_match(
    captured: tuple[bytes, int, int, int, object],
    signatures: tuple[_TemplateSignature, ...],
    *,
    max_x_search: int,
    max_y_search: int,
    x_step: int = 2,
    y_step: int = 1,
    min_score: float = 0.82,
    deadline: float | None = None,
) -> AimTemplateMatch | None:
    data, width, height, bytes_per_row, _image = captured
    del data, bytes_per_row
    best: tuple[float, _TemplateSignature, int, int] | None = None
    for signature in signatures:
        if deadline is not None and time.monotonic() >= deadline:
            break
        if signature.width > width or signature.height > height:
            continue
        max_x = min(width - signature.width, max_x_search)
        max_y = min(height - signature.height, max_y_search)
        for y in range(0, max_y + 1, max(1, y_step)):
            if deadline is not None and time.monotonic() >= deadline:
                break
            for x in range(0, max_x + 1, max(1, x_step)):
                score = _match_signature_at(captured, signature, x, y)
                if best is None or score > best[0]:
                    best = (score, signature, x, y)
    if best is None or best[0] < min_score:
        return None
    score, signature, x, y = best
    return AimTemplateMatch(
        template_name=signature.name,
        score=score,
        x=x,
        y=y,
        width=signature.width,
        height=signature.height,
    )


def _is_name_pixel(r: int, g: int, b: int) -> bool:
    if r > 168 and g > 168 and b > 168:
        return True
    if min(r, g, b) > 105 and max(r, g, b) - min(r, g, b) < 70:
        return True
    if r > 135 and (r - g) > 35 and (r - b) > 35 and g < 150 and b < 150:
        return True
    return False


def _row_name_center_in_region(
    captured: tuple[bytes, int, int, int, object],
    *,
    row_y: int,
    row_h: int,
) -> tuple[int, int] | None:
    data, width, height, bytes_per_row, _image = captured
    xs: list[int] = []
    ys: list[int] = []
    x_start = max(20, width // 10)
    x_end = max(x_start + 12, width - 28)
    y_start = row_y + 2
    y_end = min(row_y + row_h - 2, height)
    for y in range(y_start, y_end):
        for x in range(x_start, x_end):
            r, g, b = _pixel_rgb(data, bytes_per_row, width, x, y)
            if _is_name_pixel(r, g, b):
                xs.append(x)
                ys.append(y)
    if len(xs) < 6:
        return None
    return int(sum(xs) / len(xs)), int(sum(ys) / len(ys))


def _row_has_red_target_in_region(
    captured: tuple[bytes, int, int, int, object],
    *,
    row_y: int,
    row_h: int,
) -> bool:
    red, checks = _row_target_red_stats_in_region(captured, row_y=row_y, row_h=row_h)
    if checks == 0:
        return False
    if red >= 6 and (red / checks) >= 0.18:
        return True
    if _row_has_red_name_in_region(captured, row_y=row_y, row_h=row_h):
        return True
    return _row_has_vertical_redline_in_region(captured, row_y=row_y, row_h=row_h)


def _row_has_vertical_redline_in_region(
    captured: tuple[bytes, int, int, int, object],
    *,
    row_y: int,
    row_h: int,
) -> bool:
    data, width, height, bytes_per_row, _image = captured
    strip_right = min(10, max(5, width // 12))
    top = row_y + 1
    bottom = min(row_y + row_h - 2, height - 1)
    line_height = max(0, bottom - top + 1)
    if line_height < 8:
        return False
    for x in range(1, strip_right):
        line_red = 0
        best_run = 0
        run = 0
        for y in range(top, bottom + 1):
            r, g, b = _pixel_rgb(data, bytes_per_row, width, x, y)
            if r > 150 and g < 80 and b < 80:
                line_red += 1
                run += 1
                if run > best_run:
                    best_run = run
            else:
                run = 0
        if line_red >= max(10, int(line_height * 0.60)) and best_run >= max(6, int(line_height * 0.35)):
            return True
    return False


def _row_has_red_name_in_region(
    captured: tuple[bytes, int, int, int, object],
    *,
    row_y: int,
    row_h: int,
) -> bool:
    data, width, height, bytes_per_row, _image = captured
    x_start = max(22, width // 8)
    x_end = max(x_start + 12, width - 24)
    y_start = row_y + max(5, row_h // 4)
    y_end = min(row_y + row_h - 2, height)
    red_name = 0
    for y in range(y_start, y_end):
        for x in range(x_start, x_end):
            r, g, b = _pixel_rgb(data, bytes_per_row, width, x, y)
            if r > 125 and (r - g) > 18 and (r - b) > 18 and g < 170 and b < 170:
                red_name += 1
    return red_name >= max(4, width // 40)


def _row_target_red_stats_in_region(
    captured: tuple[bytes, int, int, int, object],
    *,
    row_y: int,
    row_h: int,
) -> tuple[int, int]:
    data, width, height, bytes_per_row, _image = captured
    red = 0
    checks = 0
    icon_right = min(22, max(14, width // 8))
    top = row_y + 2
    bottom = min(row_y + row_h - 3, height - 1)
    for x in range(1, icon_right):
        for y in (top, bottom):
            checks += 1
            r, g, b = _pixel_rgb(data, bytes_per_row, width, x, y)
            if r > 145 and g < 75 and b < 75:
                red += 1
    for y in range(top, bottom + 1):
        for x in (1, icon_right - 1):
            checks += 1
            r, g, b = _pixel_rgb(data, bytes_per_row, width, x, y)
            if r > 145 and g < 75 and b < 75:
                red += 1
    return red, checks


def _capture_looks_like_battle_region(captured: tuple[bytes, int, int, int, object]) -> bool:
    data, width, height, bytes_per_row, _image = captured
    battle_bg = 0
    samples = 0
    for y in range(0, height, 3):
        for x in range(0, width, 3):
            r, g, b = _pixel_rgb(data, bytes_per_row, width, x, y)
            samples += 1
            if 30 <= r <= 72 and 30 <= g <= 72 and 30 <= b <= 72:
                battle_bg += 1
    if samples == 0:
        return False
    return (battle_bg / samples) >= 0.24


def _clamp_region(target: TargetWindow, *, local_x: int, local_y: int, width: int, height: int) -> BattleRegion | None:
    x = max(0, local_x)
    y = max(0, local_y)
    max_width = max(target.width - x - 4, 0)
    max_height = max(target.height - y - 4, 0)
    final_w = min(width, max_width)
    final_h = min(height, max_height)
    if final_w < 80 or final_h < 80:
        return None
    return BattleRegion(
        x=target.x + x,
        y=target.y + y,
        width=final_w,
        height=final_h,
        row_height=ROW_HEIGHT_PX,
        window_id=int(target.window_id or 0),
    )


def _manual_region(
    target: TargetWindow,
    battle_area: tuple[int, int, int, int] | None,
) -> BattleRegion | None:
    if battle_area is None:
        return None
    area_x, area_y, area_width, area_height = battle_area
    if area_width < 40 or area_height < 40:
        return None
    return _clamp_region(
        target,
        local_x=area_x,
        local_y=area_y,
        width=area_width,
        height=area_height,
    )


def _candidate_regions(
    target: TargetWindow,
    battle_hint: tuple[int, int] | None,
    battle_area: tuple[int, int, int, int] | None = None,
) -> tuple[BattleRegion, ...]:
    candidates: list[BattleRegion] = []
    seen: set[tuple[int, int, int, int]] = set()

    def add(local_x: int, local_y: int, width: int, height: int) -> None:
        region = _clamp_region(target, local_x=local_x, local_y=local_y, width=width, height=height)
        if region is None:
            return
        key = (region.x, region.y, region.width, region.height)
        if key in seen:
            return
        seen.add(key)
        candidates.append(region)

    manual_region = _manual_region(target, battle_area)
    if manual_region is not None:
        key = (manual_region.x, manual_region.y, manual_region.width, manual_region.height)
        seen.add(key)
        candidates.append(manual_region)

    if battle_hint is not None:
        hint_x, hint_y = battle_hint
        add(hint_x - 140, hint_y - 150, 240, 360)
        add(hint_x - 120, hint_y - 220, 260, 460)

    add(int(target.width * 0.72), 24, min(280, int(target.width * 0.26)), target.height - 40)
    add(int(target.width * 0.66), 24, min(340, int(target.width * 0.30)), target.height - 40)
    add(int(target.width * 0.74), int(target.height * 0.18), min(260, int(target.width * 0.24)), int(target.height * 0.56))

    return tuple(candidates)


def _evaluate_candidate_region(
    region: BattleRegion,
    captured: tuple[bytes, int, int, int, object],
    *,
    deadline: float,
) -> AimTargetingVisual | None:
    if time.monotonic() >= deadline:
        return None
    if not _capture_looks_like_battle_region(captured):
        return None

    _, width, height, _, _ = captured
    title_match = _best_template_match(
        captured,
        _preferred_title_signatures() or _title_signatures(),
        max_x_search=max(12, width - 60),
        max_y_search=min(64, max(0, height - 12)),
        x_step=4,
        y_step=2,
        min_score=0.76,
        deadline=deadline,
    )
    compact_match = _best_template_match(
        captured,
        _compact_signatures(),
        max_x_search=max(8, width - 15),
        max_y_search=min(64, max(0, height - 40)),
        x_step=3,
        y_step=2,
        min_score=0.82,
        deadline=deadline,
    )
    empty_match = _best_template_match(
        captured,
        _empty_signatures(),
        max_x_search=min(24, max(0, width - 29)),
        max_y_search=min(24, max(0, height - 35)),
        x_step=2,
        y_step=2,
        min_score=0.84,
        deadline=deadline,
    )

    row_anchor_candidates: list[int] = []
    if title_match is not None and title_match.y <= 48:
        row_anchor_candidates.append(title_match.y + title_match.height + 2)
    if compact_match is not None and compact_match.y <= 48:
        row_anchor_candidates.append(compact_match.y + 8)
    if empty_match is not None and empty_match.y <= 24:
        row_anchor_candidates.append(empty_match.y + max(10, empty_match.height - 6))
    row_start_y = 0
    if row_anchor_candidates:
        row_start_y = min(height - ROW_HEIGHT_PX, max(0, min(row_anchor_candidates)))
    elif title_match is not None:
        row_start_y = min(height - ROW_HEIGHT_PX, max(0, title_match.y + title_match.height + 2))
    elif compact_match is not None:
        row_start_y = min(height - ROW_HEIGHT_PX, max(0, compact_match.y + 8))

    battle_rows = 0
    targeted_row = None
    target_point = None
    accepted_rows: list[int] = []
    best_red_row: tuple[int, int, float] | None = None
    row_step = 2
    row_end = min(height - ROW_HEIGHT_PX + 1, row_start_y + 110)
    row_end = max(row_start_y + 1, row_end)
    for row_y in range(row_start_y, row_end, row_step):
        if time.monotonic() >= deadline:
            break
        red, checks = _row_target_red_stats_in_region(captured, row_y=row_y, row_h=ROW_HEIGHT_PX)
        red_ratio = (red / checks) if checks else 0.0
        has_target_marker = _row_has_red_target_in_region(captured, row_y=row_y, row_h=ROW_HEIGHT_PX)
        marker_score = red if red > 0 else (12 if has_target_marker else 0)
        marker_ratio = red_ratio if red_ratio > 0.0 else (0.25 if has_target_marker else 0.0)
        if has_target_marker:
            if best_red_row is None or marker_score > best_red_row[1] or (marker_score == best_red_row[1] and marker_ratio > best_red_row[2]):
                row_index_estimate = max(0, int(round((row_y - row_start_y) / max(ROW_HEIGHT_PX, 1))))
                best_red_row = (row_index_estimate, marker_score, marker_ratio)
        name_center = _row_name_center_in_region(captured, row_y=row_y, row_h=ROW_HEIGHT_PX)
        if name_center is None:
            continue
        if any(abs(existing - row_y) <= (ROW_HEIGHT_PX // 2) for existing in accepted_rows):
            continue
        accepted_rows.append(row_y)
        row_index = len(accepted_rows) - 1
        battle_rows += 1
        if targeted_row is None and has_target_marker:
            targeted_row = row_index
            target_point = (float(region.x + name_center[0]), float(region.y + name_center[1]))

    if targeted_row is None and best_red_row is not None:
        targeted_row = best_red_row[0]
        battle_rows = max(battle_rows, targeted_row + 1)
        target_point = (
            float(region.x + min(max(width * 0.30, 28.0), max(width - 18.0, 28.0))),
            float(region.y + row_start_y + targeted_row * ROW_HEIGHT_PX + (ROW_HEIGHT_PX * 0.5)),
        )

    if title_match is None and compact_match is None and empty_match is None and battle_rows == 0 and targeted_row is None:
        return None
    if empty_match is None and battle_rows == 0 and targeted_row is None:
        return None

    if targeted_row is not None:
        if battle_rows > 0 and accepted_rows:
            reason = f"Target visual detectado en fila {targeted_row}"
        else:
            reason = f"Target visual detectado en fila {targeted_row} (sin nombre legible)"
    elif battle_rows:
        reason = f"Battle visible ({battle_rows} filas) pero sin target rojo"
    elif title_match is not None or compact_match is not None:
        reason = "Battle detectado por plantilla pero sin filas visibles"
    else:
        reason = "Panel Battle no detectado"

    return AimTargetingVisual(
        screen_capture_ok=True,
        battle_bounds=(region.x, region.y, region.width, region.height),
        battle_rows=battle_rows,
        targeted_row=targeted_row,
        target_point=target_point,
        title_match=title_match,
        compact_match=compact_match,
        reason=reason,
    )


def _candidate_score(result: AimTargetingVisual) -> float:
    score = 0.0
    if result.target_visible:
        score += 100.0
    score += min(result.battle_rows, 6) * 8.0
    if result.title_match is not None:
        score += 18.0 + result.title_match.score * 10.0
    if result.compact_match is not None:
        score += 10.0 + result.compact_match.score * 8.0
    if result.panel_detected:
        score += 4.0
    return score


def _write_debug_capture(captured: tuple[bytes, int, int, int, object], path: Path = DEBUG_CAPTURE_PATH) -> str | None:
    if AppKit is None:
        return None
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


def inspect_targeting_visual(
    target: TargetWindow,
    *,
    battle_hint: tuple[int, int] | None = None,
    battle_area: tuple[int, int, int, int] | None = None,
) -> AimTargetingVisual:
    if not target.is_valid():
        return AimTargetingVisual.unavailable("Sin ventana objetivo")
    if (
        screen_capture_granted is None
        or capture_region is None
    ):
        return AimTargetingVisual.unavailable("Inspección visual disponible solo en macOS")
    try:
        capture_ok = bool(screen_capture_granted())
    except Exception as exc:
        return AimTargetingVisual.unavailable(f"Screen Capture no disponible: {exc}")
    if not capture_ok:
        return AimTargetingVisual.unavailable("Falta Screen Capture")

    candidate_regions = _candidate_regions(target, battle_hint, battle_area)
    candidate_bounds = tuple((region.x, region.y, region.width, region.height) for region in candidate_regions)
    deadline = time.monotonic() + VISUAL_TIMEOUT_S
    best: AimTargetingVisual | None = None
    best_captured: tuple[bytes, int, int, int, object] | None = None
    last_reason = "Panel Battle no detectado"
    for region in candidate_regions:
        if time.monotonic() >= deadline:
            break
        try:
            captured = capture_region(region)
        except Exception as exc:
            last_reason = f"Captura Battle falló: {exc}"
            continue
        if captured is None:
            continue
        result = _evaluate_candidate_region(region, captured, deadline=deadline)
        if result is None:
            continue
        last_reason = result.reason
        if best is None or _candidate_score(result) > _candidate_score(best):
            best = result
            best_captured = captured
            if result.target_visible:
                break
    if best is not None:
        debug_path = _write_debug_capture(best_captured) if best_captured is not None else None
        return AimTargetingVisual(
            screen_capture_ok=best.screen_capture_ok,
            battle_bounds=best.battle_bounds,
            candidate_bounds=candidate_bounds,
            battle_rows=best.battle_rows,
            targeted_row=best.targeted_row,
            target_point=best.target_point,
            title_match=best.title_match,
            compact_match=best.compact_match,
            debug_capture_path=debug_path,
            reason=best.reason,
        )
    if time.monotonic() >= deadline:
        return AimTargetingVisual(
            screen_capture_ok=True,
            candidate_bounds=candidate_bounds,
            reason="Timeout detectando Battle",
        )
    return AimTargetingVisual(
        screen_capture_ok=True,
        candidate_bounds=candidate_bounds,
        reason=last_reason,
    )


def candidate_region_bounds(
    target: TargetWindow,
    *,
    battle_hint: tuple[int, int] | None = None,
    battle_area: tuple[int, int, int, int] | None = None,
) -> tuple[tuple[int, int, int, int], ...]:
    return tuple(
        (region.x, region.y, region.width, region.height)
        for region in _candidate_regions(target, battle_hint, battle_area)
    )


__all__ = [
    "AimTargetingVisual",
    "AimTemplateMatch",
    "candidate_region_bounds",
    "inspect_targeting_visual",
]
