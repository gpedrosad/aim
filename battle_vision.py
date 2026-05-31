"""Detección visual del panel Battle para auto-ataque menos manual."""

from __future__ import annotations

from dataclasses import dataclass

import AppKit
import Quartz
import Vision

from macro_config import TargetWindow


@dataclass(frozen=True)
class BattleRegion:
    x: int
    y: int
    width: int
    height: int
    row_height: int = 22
    window_id: int = 0

    def is_valid(self) -> bool:
        return self.width > 20 and self.height > 20 and self.row_height > 8


@dataclass(frozen=True)
class BattleSnapshot:
    creature_rows: list[int]
    distances: dict[int, int | None]
    closest_row: int | None
    targeted_row: int | None
    click_points: dict[int, tuple[float, float]]


def screen_capture_granted() -> bool:
    probe = BattleRegion(x=0, y=0, width=8, height=8)
    return _capture_cgimage(probe) is not None


def target_window_region(window: TargetWindow) -> BattleRegion | None:
    if not window.is_valid():
        return None
    return BattleRegion(
        x=window.x,
        y=window.y,
        width=window.width,
        height=window.height,
        window_id=int(window.window_id or 0),
    )


def capture_region(region: BattleRegion) -> tuple[bytes, int, int, int, object] | None:
    image = _capture_cgimage(region)
    if image is None:
        return None

    width = Quartz.CGImageGetWidth(image)
    height = Quartz.CGImageGetHeight(image)
    bytes_per_row = Quartz.CGImageGetBytesPerRow(image)
    provider = Quartz.CGImageGetDataProvider(image)
    if provider is None:
        return None
    data = Quartz.CGDataProviderCopyData(provider)
    if data is None:
        return None
    return bytes(data), width, height, bytes_per_row, image


def analyze_battle(region: BattleRegion, captured=None) -> BattleSnapshot | None:
    if captured is None:
        captured = capture_region(region)
    if captured is None:
        return None

    data, width, height, bytes_per_row, cg_image = captured
    if not _capture_looks_like_battle_list(data, width, height, bytes_per_row):
        return BattleSnapshot(
            creature_rows=[],
            distances={},
            closest_row=None,
            targeted_row=None,
            click_points={},
        )

    row_h = _pixel_row_height(region, height)
    total_rows = max(1, height // row_h)
    creature_rows: list[int] = []
    distances: dict[int, int | None] = {}
    click_points: dict[int, tuple[float, float]] = {}
    best_row: int | None = None
    best_distance = 9999
    saw_distance = False
    targeted_row: int | None = None

    for row, row_data, w, h, bpr, row_y, iter_row_h in _iter_rows(region, captured):
        name_center = _find_row_name_center(row_data, w, bpr, row_y, iter_row_h)
        has_creature = name_center is not None
        has_red = _row_has_red_target(row_data, w, h, bpr, row_y, iter_row_h)

        if has_red and has_creature and targeted_row is None:
            targeted_row = row

        if not has_creature:
            continue

        creature_rows.append(row)
        click_points[row] = _name_center_to_screen(region, width, height, name_center[0], name_center[1])
        distance = _read_row_distance(cg_image, width, row_y, iter_row_h)
        distances[row] = distance
        if distance is None:
            continue

        saw_distance = True
        if distance < best_distance or (distance == best_distance and (best_row is None or row < best_row)):
            best_distance = distance
            best_row = row

    if len(creature_rows) > max(2, int(total_rows * 0.55)):
        return BattleSnapshot(
            creature_rows=[],
            distances={},
            closest_row=None,
            targeted_row=None,
            click_points={},
        )

    closest_row = best_row if saw_distance and best_row is not None else (creature_rows[0] if creature_rows else None)
    return BattleSnapshot(
        creature_rows=creature_rows,
        distances=distances,
        closest_row=closest_row,
        targeted_row=targeted_row,
        click_points=click_points,
    )


def detect_battle_region(
    *,
    target_window: TargetWindow,
    row_height: int = 22,
) -> BattleRegion | None:
    if not screen_capture_granted():
        return None

    regions: list[BattleRegion] = []
    target_region = target_window_region(target_window)
    if target_region is not None:
        regions.append(target_region)
    regions.extend(_screen_search_regions())

    best_region, best_captured, best_snap = _best_detected_region(regions, row_height)
    if best_region is None or best_captured is None or best_snap is None:
        return None

    refined = _refine_battle_region(best_region, best_captured, best_snap)
    if refined.y != best_region.y or refined.height != best_region.height:
        refined_capture = capture_region(refined)
        if refined_capture is not None:
            refined_snap = analyze_battle(refined, captured=refined_capture)
            if refined_snap is not None and refined_snap.creature_rows:
                return refined
    return best_region


def row_screen_point(region: BattleRegion, row: int, snap: BattleSnapshot | None = None) -> tuple[float, float]:
    if snap is not None and row in snap.click_points:
        return snap.click_points[row]
    row_h_pts = region.row_height
    x = region.x + region.width * 0.45
    y = region.y + row * row_h_pts + row_h_pts * 0.5
    return x, y


def _capture_cgimage(region: BattleRegion):
    rect = Quartz.CGRectMake(region.x, region.y, region.width, region.height)
    if int(region.window_id or 0) > 0:
        return Quartz.CGWindowListCreateImage(
            rect,
            Quartz.kCGWindowListOptionIncludingWindow,
            int(region.window_id),
            Quartz.kCGWindowImageBoundsIgnoreFraming,
        )
    return Quartz.CGWindowListCreateImage(
        rect,
        Quartz.kCGWindowListOptionOnScreenOnly,
        Quartz.kCGNullWindowID,
        Quartz.kCGWindowImageDefault,
    )


def _desktop_top_cocoa() -> float:
    screens = AppKit.NSScreen.screens()
    if not screens:
        return 0.0
    return max(float(screen.frame().origin.y + screen.frame().size.height) for screen in screens)


def _cocoa_to_quartz_y(cocoa_y: float) -> float:
    return _desktop_top_cocoa() - cocoa_y


def _screen_to_quartz_region(screen) -> BattleRegion:
    frame = screen.frame()
    x = int(frame.origin.x)
    y = int(_cocoa_to_quartz_y(frame.origin.y + frame.size.height))
    width = int(frame.size.width)
    height = int(frame.size.height)
    return BattleRegion(x=x, y=y, width=width, height=height)


def _screen_search_regions() -> list[BattleRegion]:
    return [_screen_to_quartz_region(screen) for screen in AppKit.NSScreen.screens()]


def _pixel(data: bytes, width: int, bytes_per_row: int, x: int, y: int) -> tuple[int, int, int]:
    offset = y * bytes_per_row + x * 4
    b = data[offset]
    g = data[offset + 1]
    r = data[offset + 2]
    return r, g, b


def _is_battle_background(r: int, g: int, b: int) -> bool:
    return 30 <= r <= 72 and 30 <= g <= 72 and 30 <= b <= 72


def _capture_looks_like_battle_list(
    data: bytes,
    width: int,
    height: int,
    bytes_per_row: int,
) -> bool:
    battle_bg = 0
    terrain = 0
    samples = 0
    for y in range(0, height, 2):
        for x in range(0, width, 2):
            r, g, b = _pixel(data, width, bytes_per_row, x, y)
            samples += 1
            if _is_battle_background(r, g, b):
                battle_bg += 1
            elif r > 70 and g < r * 0.75 and b < r * 0.55:
                terrain += 1
    if samples == 0:
        return False
    return (battle_bg / samples) >= 0.28 and (terrain / samples) < 0.35


def _row_has_red_target(
    data: bytes,
    width: int,
    height: int,
    bytes_per_row: int,
    row_y: int,
    row_h: int,
) -> bool:
    red = 0
    checks = 0
    icon_right = min(22, max(14, width // 8))
    top = row_y + 2
    bottom = min(row_y + row_h - 3, height - 1)

    for x in range(1, icon_right):
        for y in (top, bottom):
            checks += 1
            r, g, b = _pixel(data, width, bytes_per_row, x, y)
            if r > 145 and g < 75 and b < 75:
                red += 1
    for y in range(top, bottom + 1):
        for x in (1, icon_right - 1):
            checks += 1
            r, g, b = _pixel(data, width, bytes_per_row, x, y)
            if r > 145 and g < 75 and b < 75:
                red += 1

    if checks == 0:
        return False
    return red >= 6 and (red / checks) >= 0.18


def _is_name_pixel(r: int, g: int, b: int) -> bool:
    if r > 168 and g > 168 and b > 168:
        return True
    if min(r, g, b) > 125 and max(r, g, b) - min(r, g, b) < 35:
        return True
    return False


def _find_row_name_center(
    data: bytes,
    width: int,
    bytes_per_row: int,
    row_y: int,
    row_h: int,
) -> tuple[int, int] | None:
    xs: list[int] = []
    ys: list[int] = []
    x_start = max(20, width // 10)
    x_end = max(x_start + 12, width - 28)
    y_start = row_y + 2
    y_end = row_y + row_h - 2

    for y in range(y_start, y_end):
        for x in range(x_start, x_end):
            r, g, b = _pixel(data, width, bytes_per_row, x, y)
            if _is_name_pixel(r, g, b):
                xs.append(x)
                ys.append(y)

    if len(xs) < 6:
        return None
    return int(sum(xs) / len(xs)), int(sum(ys) / len(ys))


def _name_center_to_screen(
    region: BattleRegion,
    img_width: int,
    img_height: int,
    px_x: int,
    px_y: int,
) -> tuple[float, float]:
    scale_x = img_width / region.width if region.width else 1.0
    scale_y = img_height / region.height if region.height else 1.0
    return region.x + px_x / scale_x, region.y + px_y / scale_y


def _ocr_number_from_image(cg_image, max_value: int = 9999) -> int | None:
    observations = _ocr_numeric_observations(cg_image, max_value=max_value)
    return observations[0][0] if observations else None


def _ocr_numeric_observations(cg_image, max_value: int = 9999) -> list[tuple[int, tuple[int, int, int, int], str]]:
    if cg_image is None:
        return []

    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setUsesLanguageCorrection_(False)

    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg_image, None)
    ok, _error = handler.performRequests_error_([request], None)
    if not ok:
        return []

    results = request.results()
    if results is None:
        return []

    width = int(Quartz.CGImageGetWidth(cg_image))
    height = int(Quartz.CGImageGetHeight(cg_image))
    found: list[tuple[int, tuple[int, int, int, int], str]] = []
    for observation in results:
        candidates = observation.topCandidates_(1)
        if not candidates:
            continue
        text = str(candidates[0].string()).strip()
        digits = "".join(ch for ch in text if ch.isdigit())
        if not digits:
            continue
        value = int(digits)
        if not (0 < value <= max_value):
            continue
        bbox = observation.boundingBox()
        px = max(0, int(bbox.origin.x * width))
        py = max(0, int((1.0 - bbox.origin.y - bbox.size.height) * height))
        pw = max(1, int(bbox.size.width * width))
        ph = max(1, int(bbox.size.height * height))
        found.append((value, (px, py, pw, ph), text))
    return found


def _read_row_distance(cg_image, width: int, row_y: int, row_h: int) -> int | None:
    crop_x = max(int(width * 0.68), 0)
    crop_w = max(int(width * 0.30), 12)
    crop_h = max(row_h - 2, 8)
    crop_y = row_y + 1
    if crop_x + crop_w > width:
        crop_w = width - crop_x
    if crop_w <= 0:
        return None

    crop_rect = Quartz.CGRectMake(crop_x, crop_y, crop_w, crop_h)
    row_image = Quartz.CGImageCreateWithImageInRect(cg_image, crop_rect)
    return _ocr_number_from_image(row_image, max_value=99)


def _pixel_row_height(region: BattleRegion, image_height: int) -> int:
    scale = (image_height / region.height) if region.height else 1.0
    row_px = max(int(round(region.row_height * scale)), 8)
    if image_height >= row_px * 2:
        return row_px
    rows_guess = max(1, image_height // max(region.row_height, 8))
    return max(image_height // rows_guess, 8)


def _iter_rows(region: BattleRegion, captured: tuple[bytes, int, int, int, object]):
    data, width, height, bytes_per_row, _image = captured
    row_h = _pixel_row_height(region, height)
    rows = max(1, height // row_h)
    for row in range(rows):
        row_y = row * row_h
        if row_y + row_h > height:
            break
        yield row, data, width, height, bytes_per_row, row_y, row_h


def _scan_positions(length: int, min_width: int, step: int, margin: int = 0) -> list[int]:
    max_start = max(length - min_width - margin, 0)
    if max_start <= 0:
        return [0]
    positions = list(range(0, max_start + 1, step))
    if positions[-1] != max_start:
        positions.append(max_start)
    return positions


def _captured_from_cgimage(image) -> tuple[bytes, int, int, int, object] | None:
    if image is None:
        return None
    width = Quartz.CGImageGetWidth(image)
    height = Quartz.CGImageGetHeight(image)
    bytes_per_row = Quartz.CGImageGetBytesPerRow(image)
    provider = Quartz.CGImageGetDataProvider(image)
    if provider is None:
        return None
    data = Quartz.CGDataProviderCopyData(provider)
    if data is None:
        return None
    return bytes(data), width, height, bytes_per_row, image


def _region_creature_score(region: BattleRegion, captured: tuple) -> int:
    data, width, height, bytes_per_row, _image = captured
    if not _capture_looks_like_battle_list(data, width, height, bytes_per_row):
        return 0
    snap = analyze_battle(region, captured=captured)
    if snap is None or not snap.creature_rows:
        return 0
    return len(snap.creature_rows)


def _search_battle_in_parent(
    parent_region: BattleRegion,
    row_height: int,
) -> tuple[BattleRegion | None, int, tuple | None, BattleSnapshot | None]:
    parent = capture_region(parent_region)
    if parent is None:
        return None, 0, None, None

    _, parent_width, parent_height, _, cg_parent = parent
    min_width = 140
    width_options = (140, 160, 180, 200, 220, 240, 260, 280)
    x_step = 20 if parent_width <= 600 else 32
    y_step = 22 if parent_height <= 700 else 28
    top_margin = min(36, max(parent_height // 20, 0))
    bottom_margin = min(48, max(parent_height // 18, 12))

    best_region: BattleRegion | None = None
    best_score = 0
    best_captured: tuple | None = None
    best_snap: BattleSnapshot | None = None

    for x in _scan_positions(parent_width, min_width, x_step, margin=6):
        for w in width_options:
            if x + w > parent_width - 4:
                continue

            y_limit = max(parent_height - 180, top_margin)
            for y in range(top_margin, y_limit + 1, y_step):
                h = parent_height - y - bottom_margin
                if h < 160:
                    continue

                crop = Quartz.CGImageCreateWithImageInRect(
                    cg_parent,
                    Quartz.CGRectMake(float(x), float(y), float(w), float(h)),
                )
                sub = _captured_from_cgimage(crop)
                if sub is None:
                    continue

                region = BattleRegion(
                    x=parent_region.x + x,
                    y=parent_region.y + y,
                    width=w,
                    height=h,
                    row_height=row_height,
                )
                score = _region_creature_score(region, sub)
                if score <= best_score:
                    continue

                best_score = score
                best_region = region
                best_captured = sub
                best_snap = analyze_battle(region, captured=sub)

    return best_region, best_score, best_captured, best_snap


def _best_detected_region(
    parents: list[BattleRegion],
    row_height: int,
) -> tuple[BattleRegion | None, tuple | None, BattleSnapshot | None]:
    best_region: BattleRegion | None = None
    best_score = 0
    best_captured: tuple | None = None
    best_snap: BattleSnapshot | None = None
    seen: set[tuple[int, int, int, int]] = set()

    for parent_region in parents:
        key = (parent_region.x, parent_region.y, parent_region.width, parent_region.height)
        if key in seen:
            continue
        seen.add(key)

        region, score, captured, snap = _search_battle_in_parent(parent_region, row_height)
        if score <= best_score or region is None or captured is None or snap is None:
            continue

        best_score = score
        best_region = region
        best_captured = captured
        best_snap = snap

    return best_region, best_captured, best_snap


def _refine_battle_region(
    region: BattleRegion,
    captured: tuple,
    snap: BattleSnapshot,
) -> BattleRegion:
    _, _, height, _, _ = captured
    row_h = _pixel_row_height(region, height)
    if not snap.creature_rows or row_h < 8:
        return region
    first = max(0, min(snap.creature_rows) - 1)
    last = max(snap.creature_rows) + 1
    y0 = region.y + first * row_h
    new_h = (last - first + 2) * row_h + 6
    max_h = region.y + region.height - y0
    new_h = min(new_h, max_h)
    return BattleRegion(region.x, int(y0), region.width, int(new_h), region.row_height)
