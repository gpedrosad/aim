from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import AppKit
import Quartz
import Vision

CONFIG_PATH = Path(__file__).resolve().parent / "macro_config.json"
DEBUG_CAPTURE_PATH = Path(__file__).resolve().parent / "debug_battle_capture.png"
DEBUG_MANA_CAPTURE_PATH = Path(__file__).resolve().parent / "debug_mana_capture.png"
DEBUG_HP_CAPTURE_PATH = Path(__file__).resolve().parent / "debug_hp_capture.png"


@dataclass
class BattleRegion:
    x: int = 0
    y: int = 80
    width: int = 180
    height: int = 440
    row_height: int = 22

    def is_valid(self) -> bool:
        return self.width > 20 and self.height > 20 and self.row_height > 8


@dataclass
class ManaRegion:
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0
    source: str = ""

    def is_valid(self) -> bool:
        return self.width >= 24 and self.height >= 14


HpRegion = ManaRegion


@dataclass
class HpReading:
    current: int | None = None
    maximum: int | None = None
    raw_text: str = ""

    def label(self) -> str:
        if self.current is None and self.maximum is None:
            return "—"
        if self.maximum is not None and self.maximum > 0:
            cur = self.current if self.current is not None else 0
            pct = int(round(100.0 * cur / self.maximum))
            return f"{cur}/{self.maximum} ({pct}%)"
        if self.current is not None:
            return str(self.current)
        return "—"



@dataclass
class TargetWindow:
    owner_name: str = ""
    title: str = ""
    pid: int = 0
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0

    def is_valid(self) -> bool:
        return self.pid > 0 and self.width >= 120 and self.height >= 120

    def label(self) -> str:
        owner = self.owner_name or "App"
        title = (self.title or "").strip() or "sin titulo"
        if len(title) > 34:
            title = title[:31] + "..."
        return f"{owner} - {title} ({self.width}x{self.height})"



@dataclass
class BattleSnapshot:
    creature_rows: list[int]
    distances: dict[int, int | None]
    closest_row: int | None
    targeted_row: int | None
    attacker_row: int | None
    targeted_attacker_row: int | None
    click_points: dict[int, tuple[float, float]]


def load_battle_region() -> BattleRegion:
    if not CONFIG_PATH.exists():
        return BattleRegion()
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        region = data.get("battle_region", {})
        return BattleRegion(
            x=int(region.get("x", 0)),
            y=int(region.get("y", 80)),
            width=int(region.get("width", 180)),
            height=int(region.get("height", 440)),
            row_height=int(region.get("row_height", 22)),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return BattleRegion()


def load_hp_region() -> HpRegion:
    if not CONFIG_PATH.exists():
        return HpRegion()
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        region = data.get("hp_region", {})
        return HpRegion(
            x=int(region.get("x", 0)),
            y=int(region.get("y", 0)),
            width=int(region.get("width", 0)),
            height=int(region.get("height", 0)),
            source=str(region.get("source", "") or ""),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return HpRegion()


def load_mana_region() -> ManaRegion:
    if not CONFIG_PATH.exists():
        return ManaRegion()
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        region = data.get("mana_region", {})
        return ManaRegion(
            x=int(region.get("x", 0)),
            y=int(region.get("y", 0)),
            width=int(region.get("width", 0)),
            height=int(region.get("height", 0)),
            source=str(region.get("source", "") or ""),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return ManaRegion()


def load_target_window() -> TargetWindow:
    if not CONFIG_PATH.exists():
        return TargetWindow()
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        target = data.get("target_window", {})
        return TargetWindow(
            owner_name=str(target.get("owner_name", "") or ""),
            title=str(target.get("title", "") or ""),
            pid=int(target.get("pid", 0) or 0),
            x=int(target.get("x", 0) or 0),
            y=int(target.get("y", 0) or 0),
            width=int(target.get("width", 0) or 0),
            height=int(target.get("height", 0) or 0),
        )
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return TargetWindow()


def save_battle_region(region: BattleRegion) -> None:
    data: dict = {}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    data["battle_region"] = asdict(region)
    CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def save_hp_region(region: HpRegion) -> None:
    data: dict = {}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    data["hp_region"] = asdict(region)
    CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def save_mana_region(region: ManaRegion) -> None:
    data: dict = {}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    data["mana_region"] = asdict(region)
    CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def save_target_window(window: TargetWindow | None) -> None:
    data: dict = {}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    if window is None or not window.is_valid():
        data.pop("target_window", None)
    else:
        data["target_window"] = asdict(window)
    CONFIG_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _cocoa_to_quartz_y(cocoa_y: float) -> float:
    return _desktop_top_cocoa() - cocoa_y


def _quartz_to_cocoa_y(quartz_y: float) -> float:
    return _desktop_top_cocoa() - quartz_y


def _desktop_top_cocoa() -> float:
    screens = AppKit.NSScreen.screens()
    if not screens:
        return 0.0
    return max(float(screen.frame().origin.y + screen.frame().size.height) for screen in screens)


def _screen_to_quartz_region(screen) -> BattleRegion:
    frame = screen.frame()
    x = int(frame.origin.x)
    y = int(_cocoa_to_quartz_y(frame.origin.y + frame.size.height))
    width = int(frame.size.width)
    height = int(frame.size.height)
    return BattleRegion(x=x, y=y, width=width, height=height)


def _capture_cgimage(region: BattleRegion):
    rect = Quartz.CGRectMake(region.x, region.y, region.width, region.height)
    return Quartz.CGWindowListCreateImage(
        rect,
        Quartz.kCGWindowListOptionOnScreenOnly,
        Quartz.kCGNullWindowID,
        Quartz.kCGWindowImageDefault,
    )


def screen_capture_granted() -> bool:
    probe = BattleRegion(x=0, y=0, width=8, height=8)
    return _capture_cgimage(probe) is not None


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


def save_debug_capture(region: BattleRegion | ManaRegion, image=None, path: Path | None = None) -> bool:
    image = image if image is not None else _capture_cgimage(region)
    if image is None:
        return False
    url = AppKit.NSURL.fileURLWithPath_(str(path or DEBUG_CAPTURE_PATH))
    rep = AppKit.NSBitmapImageRep.alloc().initWithCGImage_(image)
    png = rep.representationUsingType_properties_(AppKit.NSPNGFileType, None)
    return bool(png.writeToURL_atomically_(url, True))


def _pixel(data: bytes, width: int, bytes_per_row: int, x: int, y: int) -> tuple[int, int, int]:
    offset = y * bytes_per_row + x * 4
    b = data[offset]
    g = data[offset + 1]
    r = data[offset + 2]
    return r, g, b


def _is_battle_background(r: int, g: int, b: int) -> bool:
    return 30 <= r <= 72 and 30 <= g <= 72 and 30 <= b <= 72


def _is_saturated(r: int, g: int, b: int) -> bool:
    return max(r, g, b) - min(r, g, b) >= 35


def _capture_looks_like_battle_list(
    data: bytes,
    width: int,
    height: int,
    bytes_per_row: int,
) -> bool:
    """Fondo gris de lista Battle vs. terreno/mapa del juego."""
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


def _row_has_black_square(
    data: bytes,
    width: int,
    height: int,
    bytes_per_row: int,
    row_y: int,
    row_h: int,
) -> bool:
    dark = 0
    total = 0
    x_start = 2
    x_end = min(20, width // 4)
    y_start = row_y + 2
    y_end = min(row_y + row_h - 2, height)

    for y in range(y_start, y_end):
        for x in range(x_start, x_end):
            r, g, b = _pixel(data, width, bytes_per_row, x, y)
            total += 1
            if r < 45 and g < 45 and b < 45:
                dark += 1
    if total == 0:
        return False
    return (dark / total) >= 0.22


def _row_has_red_target(
    data: bytes,
    width: int,
    height: int,
    bytes_per_row: int,
    row_y: int,
    row_h: int,
) -> bool:
    """Marco rojo de seleccion (borde fino alrededor del icono)."""
    red = 0
    checks = 0
    icon_right = min(22, max(14, width // 8))
    top = row_y + 2
    bottom = min(row_y + row_h - 3, height - 1)

    border: list[tuple[int, int]] = []
    for x in range(1, icon_right):
        border.append((x, top))
        border.append((x, bottom))
    for y in range(top, bottom + 1):
        border.append((1, y))
        border.append((icon_right - 1, y))

    for x, y in border:
        if y >= height or x >= width:
            continue
        checks += 1
        r, g, b = _pixel(data, width, bytes_per_row, x, y)
        if r > 145 and g < 75 and b < 75:
            red += 1

    if checks == 0:
        return False
    return red >= 6 and (red / checks) >= 0.18


def _row_has_health_bar(
    data: bytes,
    width: int,
    bytes_per_row: int,
    row_y: int,
    row_h: int,
) -> bool:
    hits = 0
    x_start = max(width // 5, 24)
    x_end = min(width - 8, max(width * 3 // 4, x_start + 20))
    y_start = row_y + max(1, row_h // 3)
    y_end = row_y + min(row_h - 1, (row_h * 2) // 3 + 1)

    for y in range(y_start, y_end):
        for x in range(x_start, x_end):
            r, g, b = _pixel(data, width, bytes_per_row, x, y)
            if g > 95 and r < 140:
                hits += 1
            elif r > 130 and g > 90 and b < 90:
                hits += 1
            elif r > 150 and g < 90 and b < 90:
                hits += 1
    return hits >= max(3, (x_end - x_start) // 6)


def _row_has_creature_icon(
    data: bytes,
    width: int,
    bytes_per_row: int,
    row_y: int,
    row_h: int,
) -> bool:
    colorful = 0
    total = 0
    icon_w = min(24, width // 4)
    y_end = row_y + row_h

    for y in range(row_y + 1, y_end - 1):
        for x in range(1, icon_w):
            r, g, b = _pixel(data, width, bytes_per_row, x, y)
            total += 1
            if _is_saturated(r, g, b) and not _is_battle_background(r, g, b):
                colorful += 1
    if total == 0:
        return False
    return colorful >= 6 and (colorful / total) >= 0.18


def _is_name_pixel(r: int, g: int, b: int) -> bool:
    """Texto claro del nombre en lista Battle (blanco / gris claro)."""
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
    """Centro de masa de pixeles del nombre en la fila (coords locales de captura)."""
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
        if digits:
            value = int(digits)
            if 0 < value <= max_value:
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


def read_mana_value(region: ManaRegion) -> int | None:
    if not region.is_valid():
        return None
    captured = capture_region(region)
    if captured is None:
        return None
    _data, _width, _height, _bytes_per_row, cg_image = captured
    return _ocr_number_from_image(cg_image, max_value=9999)


def detect_mana_region(
    owner_name: str | None = None,
    owner_pid: int | None = None,
    target_window: TargetWindow | None = None,
) -> ManaRegion | None:
    if not screen_capture_granted():
        return None

    parent_windows = _window_search_regions(
        owner_name=owner_name,
        owner_pid=owner_pid,
        target_window=target_window,
    )
    if not parent_windows and (owner_name is not None or owner_pid is not None):
        parent_windows = _window_search_regions()

    best_region: ManaRegion | None = None
    best_score = 0

    for parent in parent_windows[:6]:
        region, score = _search_mana_in_parent(parent)
        if region is not None and score > best_score:
            best_region = region
            best_score = score

    if best_region is None:
        for screen in _screen_search_regions():
            region, score = _search_mana_in_parent(screen)
            if region is not None and score > best_score:
                best_region = region
                best_score = score

    return best_region


def probe_mana_region(region: ManaRegion) -> dict:
    result: dict = {
        "captura_ok": False,
        "region_valida": region.is_valid(),
        "mana": None,
        "debug_imagen": str(DEBUG_MANA_CAPTURE_PATH),
        "mensaje": "",
    }
    if not region.is_valid():
        result["mensaje"] = "Region de mana invalida. Usa Marcar zona o Auto detectar para ubicar el numero."
        return result

    captured = capture_region(region)
    if captured is None:
        result["mensaje"] = "No se pudo capturar la pantalla para leer mana."
        return result

    _data, _width, _height, _bytes_per_row, cg_image = captured
    save_debug_capture(region, cg_image, path=DEBUG_MANA_CAPTURE_PATH)
    result["captura_ok"] = True
    mana = _ocr_number_from_image(cg_image, max_value=9999)
    result["mana"] = mana
    if mana is None:
        result["mensaje"] = (
            f"Captura OK, pero no se pudo leer el mana. Revisa {DEBUG_MANA_CAPTURE_PATH.name}."
        )
    else:
        result["mensaje"] = f"Mana detectado: {mana}"
    return result


def infer_hp_region_from_mana(mana: ManaRegion, gap: int = 6) -> HpRegion:
    if not mana.is_valid():
        return HpRegion()
    height = max(mana.height, 18)
    y = max(0, mana.y - height - gap)
    return HpRegion(
        x=mana.x,
        y=y,
        width=mana.width,
        height=height,
        source="mana_offset",
    )


def resolve_hp_region(mana: ManaRegion, hp: HpRegion | None = None) -> HpRegion:
    if hp is not None and hp.is_valid():
        return hp
    return infer_hp_region_from_mana(mana)


def _parse_hp_text(text: str) -> tuple[int | None, int | None]:
    cleaned = text.strip().replace(" ", "")
    if not cleaned:
        return None, None
    if "/" in cleaned:
        left, _, right = cleaned.partition("/")
        cur_digits = "".join(ch for ch in left if ch.isdigit())
        max_digits = "".join(ch for ch in right if ch.isdigit())
        current = int(cur_digits) if cur_digits else None
        maximum = int(max_digits) if max_digits else None
        if current is not None and maximum is not None and 0 < current <= 99999 and 0 < maximum <= 99999:
            return current, maximum
        if current is not None and 0 < current <= 99999:
            return current, None
        return None, None
    digits = "".join(ch for ch in cleaned if ch.isdigit())
    if digits:
        value = int(digits)
        if 0 < value <= 99999:
            return value, None
    return None, None


def _ocr_hp_from_image(cg_image) -> HpReading:
    if cg_image is None:
        return HpReading()

    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setUsesLanguageCorrection_(False)

    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg_image, None)
    ok, _error = handler.performRequests_error_([request], None)
    if not ok:
        return HpReading()

    results = request.results()
    if results is None:
        return HpReading()

    best: HpReading | None = None
    best_score = -1
    for observation in results:
        candidates = observation.topCandidates_(1)
        if not candidates:
            continue
        text = str(candidates[0].string()).strip()
        current, maximum = _parse_hp_text(text)
        if current is None and maximum is None:
            continue
        score = 0
        if "/" in text:
            score += 40
        if current is not None and maximum is not None:
            score += 30
        if current is not None:
            score += 10
        if best is None or score > best_score:
            best_score = score
            best = HpReading(current=current, maximum=maximum, raw_text=text)
    return best or HpReading()


def read_hp_value(region: HpRegion) -> HpReading:
    if not region.is_valid():
        return HpReading()
    captured = capture_region(region)
    if captured is None:
        return HpReading()
    _data, _width, _height, _bytes_per_row, cg_image = captured
    return _ocr_hp_from_image(cg_image)


def capture_hp_preview(region: HpRegion) -> tuple[object | None, HpReading]:
    if not region.is_valid():
        return None, HpReading()
    captured = capture_region(region)
    if captured is None:
        return None, HpReading()
    _data, _width, _height, _bytes_per_row, cg_image = captured
    return cg_image, _ocr_hp_from_image(cg_image)


def cg_image_to_nsimage(cg_image, display_width: float, display_height: float):
    if cg_image is None:
        return None
    rep = AppKit.NSBitmapImageRep.alloc().initWithCGImage_(cg_image)
    image = AppKit.NSImage.alloc().initWithSize_((display_width, display_height))
    image.addRepresentation_(rep)
    return image


def probe_hp_region(region: HpRegion) -> dict:
    result: dict = {
        "captura_ok": False,
        "region_valida": region.is_valid(),
        "hp": None,
        "hp_max": None,
        "debug_imagen": str(DEBUG_HP_CAPTURE_PATH),
        "mensaje": "",
    }
    if not region.is_valid():
        result["mensaje"] = "Region de HP invalida. Configura mana primero o ajusta hp_region."
        return result

    captured = capture_region(region)
    if captured is None:
        result["mensaje"] = "No se pudo capturar la pantalla para leer HP."
        return result

    _data, _width, _height, _bytes_per_row, cg_image = captured
    save_debug_capture(region, cg_image, path=DEBUG_HP_CAPTURE_PATH)
    reading = _ocr_hp_from_image(cg_image)
    result["captura_ok"] = True
    result["hp"] = reading.current
    result["hp_max"] = reading.maximum
    if reading.current is None and reading.maximum is None:
        result["mensaje"] = (
            f"Captura OK, pero no se pudo leer HP. Revisa {DEBUG_HP_CAPTURE_PATH.name}."
        )
    else:
        result["mensaje"] = f"HP detectado: {reading.label()}"
    return result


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


def analyze_battle(region: BattleRegion, captured=None) -> BattleSnapshot | None:
    if captured is None:
        captured = capture_region(region)
    if captured is None:
        return None

    data, width, height, bytes_per_row, cg_image = captured
    creature_rows: list[int] = []
    distances: dict[int, int | None] = {}
    best_row: int | None = None
    best_distance = 9999
    saw_distance = False
    targeted_row: int | None = None
    attacker_row: int | None = None
    targeted_attacker_row: int | None = None

    if not _capture_looks_like_battle_list(data, width, height, bytes_per_row):
        return BattleSnapshot(
            creature_rows=[],
            distances={},
            closest_row=None,
            targeted_row=None,
            attacker_row=None,
            targeted_attacker_row=None,
            click_points={},
        )

    row_h = _pixel_row_height(region, height)
    total_rows = max(1, height // row_h)
    click_points: dict[int, tuple[float, float]] = {}

    for row, row_data, w, h, bpr, row_y, row_h in _iter_rows(region, captured):
        name_center = _find_row_name_center(row_data, w, bpr, row_y, row_h)
        has_creature = name_center is not None
        has_black = _row_has_black_square(row_data, w, h, bpr, row_y, row_h)
        has_red = _row_has_red_target(row_data, w, h, bpr, row_y, row_h)

        if has_black and attacker_row is None:
            attacker_row = row
        if has_black and has_red and targeted_attacker_row is None:
            targeted_attacker_row = row
        if has_red and has_creature and targeted_row is None:
            targeted_row = row

        if not has_creature:
            continue

        creature_rows.append(row)
        click_points[row] = _name_center_to_screen(region, width, height, name_center[0], name_center[1])
        distance = _read_row_distance(cg_image, width, row_y, row_h)
        distances[row] = distance
        if distance is None:
            continue

        saw_distance = True
        if distance < best_distance or (distance == best_distance and (best_row is None or row < best_row)):
            best_distance = distance
            best_row = row

    if len(creature_rows) > max(2, int(total_rows * 0.55)):
        creature_rows = []
        distances = {}
        best_row = None
        saw_distance = False
        attacker_row = None
        targeted_row = None
        targeted_attacker_row = None
        click_points = {}

    closest_row = best_row if saw_distance and best_row is not None else (creature_rows[0] if creature_rows else None)

    return BattleSnapshot(
        creature_rows=creature_rows,
        distances=distances,
        closest_row=closest_row,
        targeted_row=targeted_row,
        attacker_row=attacker_row,
        targeted_attacker_row=targeted_attacker_row,
        click_points=click_points,
    )


def find_attacker_row(region: BattleRegion) -> int | None:
    snap = analyze_battle(region)
    return snap.attacker_row if snap else None


def find_targeted_attacker_row(region: BattleRegion) -> int | None:
    snap = analyze_battle(region)
    return snap.targeted_attacker_row if snap else None


def find_targeted_creature_row(region: BattleRegion) -> int | None:
    snap = analyze_battle(region)
    return snap.targeted_row if snap else None


def find_first_creature_row(region: BattleRegion) -> int | None:
    snap = analyze_battle(region)
    if snap and snap.creature_rows:
        return snap.creature_rows[0]
    return None


def find_closest_creature_row(region: BattleRegion) -> int | None:
    snap = analyze_battle(region)
    if snap is None:
        return None
    return snap.closest_row


def target_window_region(window: TargetWindow) -> BattleRegion | None:
    if not window.is_valid():
        return None
    return BattleRegion(x=window.x, y=window.y, width=window.width, height=window.height)


def list_target_windows(
    owner_name: str | None = None,
    owner_pid: int | None = None,
) -> list[TargetWindow]:
    windows = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly,
        Quartz.kCGNullWindowID,
    ) or []

    ignored_owners = {
        "Dock",
        "Window Server",
        "Control Center",
        "Notification Center",
    }
    current_app = AppKit.NSRunningApplication.currentApplication()
    current_pid = int(current_app.processIdentifier()) if current_app is not None else -1
    targets: list[TargetWindow] = []
    seen: set[tuple[int, int, int, int, int, str]] = set()

    for info in windows:
        owner = str(info.get("kCGWindowOwnerName") or "").strip()
        if owner in ignored_owners:
            continue

        pid = int(info.get("kCGWindowOwnerPID", 0) or 0)
        if pid <= 0 or pid == current_pid:
            continue
        if owner_name and owner != owner_name:
            continue
        if owner_pid is not None and pid != owner_pid:
            continue

        layer = int(info.get("kCGWindowLayer", 0) or 0)
        if layer != 0:
            continue

        alpha = float(info.get("kCGWindowAlpha", 1.0) or 0.0)
        if alpha <= 0.0:
            continue

        bounds = info.get("kCGWindowBounds") or {}
        width = int(bounds.get("Width", 0) or 0)
        height = int(bounds.get("Height", 0) or 0)
        if width < 220 or height < 160:
            continue

        x = int(bounds.get("X", 0) or 0)
        y = int(bounds.get("Y", 0) or 0)
        title = str(info.get("kCGWindowName") or "").strip()
        key = (pid, x, y, width, height, title)
        if key in seen:
            continue
        seen.add(key)
        targets.append(
            TargetWindow(
                owner_name=owner,
                title=title,
                pid=pid,
                x=x,
                y=y,
                width=width,
                height=height,
            )
        )

    return targets


def _window_search_regions(
    owner_name: str | None = None,
    owner_pid: int | None = None,
    target_window: TargetWindow | None = None,
) -> list[BattleRegion]:
    regions: list[BattleRegion] = []
    seen: set[tuple[int, int, int, int]] = set()
    if target_window is not None:
        target_region = target_window_region(target_window)
        if target_region is not None:
            regions.append(target_region)
            seen.add((target_region.x, target_region.y, target_region.width, target_region.height))

    for window in list_target_windows(owner_name=owner_name, owner_pid=owner_pid):
        region = target_window_region(window)
        if region is None:
            continue
        key = (region.x, region.y, region.width, region.height)
        if key in seen:
            continue
        seen.add(key)
        regions.append(region)

    if target_window is None or not target_window.is_valid():
        regions.sort(key=lambda region: region.width * region.height, reverse=True)
    elif len(regions) > 1:
        first, rest = regions[0], regions[1:]
        rest.sort(key=lambda region: region.width * region.height, reverse=True)
        regions = [first] + rest
    return regions


def _screen_search_regions() -> list[BattleRegion]:
    return [_screen_to_quartz_region(screen) for screen in AppKit.NSScreen.screens()]


def _clamp_subregion(
    parent: BattleRegion,
    x: int,
    y: int,
    width: int,
    height: int,
) -> ManaRegion | None:
    x0 = max(parent.x + x, parent.x)
    y0 = max(parent.y + y, parent.y)
    x1 = min(parent.x + x + width, parent.x + parent.width)
    y1 = min(parent.y + y + height, parent.y + parent.height)
    if x1 - x0 < 24 or y1 - y0 < 14:
        return None
    return ManaRegion(x=x0, y=y0, width=x1 - x0, height=y1 - y0, source="auto")


def _count_mana_blue_pixels(
    data: bytes,
    width: int,
    height: int,
    bytes_per_row: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
) -> int:
    blue = 0
    x0 = max(0, min(x0, width))
    y0 = max(0, min(y0, height))
    x1 = max(x0, min(x1, width))
    y1 = max(y0, min(y1, height))
    for y in range(y0, y1):
        for x in range(x0, x1):
            r, g, b = _pixel(data, width, bytes_per_row, x, y)
            if b >= 70 and b >= g + 16 and b >= r + 20:
                blue += 1
    return blue


def _mana_search_zones(parent_width: int, parent_height: int) -> list[tuple[int, int, int, int, int]]:
    defs = [
        (0.00, 0.00, 0.45, 0.38, 20),
        (0.00, 0.58, 0.45, 0.42, 20),
        (0.55, 0.00, 0.45, 0.38, 18),
        (0.55, 0.58, 0.45, 0.42, 18),
        (0.00, 0.00, 0.30, 1.00, 14),
        (0.70, 0.00, 0.30, 1.00, 12),
        (0.20, 0.00, 0.60, 0.20, 10),
        (0.20, 0.74, 0.60, 0.22, 10),
        (0.00, 0.00, 1.00, 1.00, 6),
    ]
    zones: list[tuple[int, int, int, int, int]] = []
    seen: set[tuple[int, int, int, int]] = set()
    for x_frac, y_frac, w_frac, h_frac, bonus in defs:
        x = max(0, int(parent_width * x_frac))
        y = max(0, int(parent_height * y_frac))
        w = max(int(parent_width * w_frac), 120)
        h = max(int(parent_height * h_frac), 56)
        if x + w > parent_width:
            w = parent_width - x
        if y + h > parent_height:
            h = parent_height - y
        key = (x, y, w, h)
        if w < 60 or h < 20 or key in seen:
            continue
        seen.add(key)
        zones.append((x, y, w, h, bonus))
    return zones


def _score_mana_candidate(
    data: bytes,
    width: int,
    height: int,
    bytes_per_row: int,
    bbox: tuple[int, int, int, int],
    value: int,
    zone_bonus: int,
) -> int:
    x, y, w, h = bbox
    pad_x = max(10, w // 2)
    pad_y = max(6, h // 2)
    x0 = max(0, x - pad_x)
    y0 = max(0, y - pad_y)
    x1 = min(width, x + w + pad_x)
    y1 = min(height, y + h + pad_y)
    area = max(1, (x1 - x0) * (y1 - y0))
    blue = _count_mana_blue_pixels(data, width, height, bytes_per_row, x0, y0, x1, y1)
    blue_below = _count_mana_blue_pixels(
        data,
        width,
        height,
        bytes_per_row,
        max(0, x - 8),
        min(height, y + h),
        min(width, x + w + 8),
        min(height, y + h + max(8, h)),
    )
    digits = len(str(value))
    score = zone_bonus
    score += int((blue / area) * 2500)
    score += int(blue_below * 0.45)
    score += 12 if 2 <= digits <= 4 else 0
    score += 6 if value >= 20 else 0
    score -= 12 if digits >= 5 else 0
    return score


def _search_mana_in_parent(parent_region: BattleRegion) -> tuple[ManaRegion | None, int]:
    parent = capture_region(parent_region)
    if parent is None:
        return None, 0

    _, parent_width, parent_height, _, cg_parent = parent
    best_region: ManaRegion | None = None
    best_score = 0

    for zone_x, zone_y, zone_w, zone_h, zone_bonus in _mana_search_zones(parent_width, parent_height):
        crop = Quartz.CGImageCreateWithImageInRect(
            cg_parent,
            Quartz.CGRectMake(float(zone_x), float(zone_y), float(zone_w), float(zone_h)),
        )
        captured = _captured_from_cgimage(crop)
        if captured is None:
            continue
        data, width, height, bytes_per_row, zone_image = captured
        observations = _ocr_numeric_observations(zone_image, max_value=9999)
        for value, bbox, _text in observations:
            score = _score_mana_candidate(data, width, height, bytes_per_row, bbox, value, zone_bonus)
            if score <= best_score:
                continue
            x, y, w, h = bbox
            region = _clamp_subregion(
                parent_region,
                zone_x + x - max(10, w // 2),
                zone_y + y - max(6, h // 2),
                max(54, w + max(20, w)),
                max(22, h + max(12, h)),
            )
            if region is None:
                continue
            best_score = score
            best_region = region

    return best_region, best_score


def _scan_positions(length: int, min_width: int, step: int, margin: int = 0) -> list[int]:
    max_start = max(length - min_width - margin, 0)
    if max_start <= 0:
        return [0]

    positions = list(range(0, max_start + 1, step))
    if positions[-1] != max_start:
        positions.append(max_start)
    return positions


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


def _region_creature_score(region: BattleRegion, captured: tuple) -> int:
    data, width, height, bytes_per_row, _image = captured
    if not _capture_looks_like_battle_list(data, width, height, bytes_per_row):
        return 0
    snap = analyze_battle(region, captured=captured)
    if snap is None or not snap.creature_rows:
        return 0
    return len(snap.creature_rows)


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


def detect_battle_region(
    row_height: int = 22,
    owner_name: str | None = None,
    owner_pid: int | None = None,
    target_window: TargetWindow | None = None,
) -> BattleRegion | None:
    """Busca el panel Battle en ventanas visibles y pantallas completas."""
    if not screen_capture_granted():
        return None

    best_region, best_captured, best_snap = _best_detected_region(
        _window_search_regions(
            owner_name=owner_name,
            owner_pid=owner_pid,
            target_window=target_window,
        ),
        row_height,
    )
    if best_region is None or best_captured is None or best_snap is None:
        best_region, best_captured, best_snap = _best_detected_region(_screen_search_regions(), row_height)

    if best_region is None or best_snap is None or best_captured is None:
        return None

    refined = _refine_battle_region(best_region, best_captured, best_snap)
    if refined.y != best_region.y or refined.height != best_region.height:
        cap = capture_region(refined)
        if cap is not None:
            snap2 = analyze_battle(refined, captured=cap)
            if snap2 and snap2.creature_rows:
                return refined
    return refined


def probe_battle_region(region: BattleRegion) -> dict:
    result: dict = {
        "captura_ok": False,
        "region_valida": region.is_valid(),
        "filas_totales": 0,
        "criaturas_encontradas": 0,
        "filas_criatura": [],
        "distancias_ocr": {},
        "fila_mas_cercana": None,
        "distancia_mas_cercana": None,
        "atacante_fila": None,
        "objetivo_rojo_fila": None,
        "debug_imagen": str(DEBUG_CAPTURE_PATH),
        "mensaje": "",
    }

    if not region.is_valid():
        result["mensaje"] = "Region invalida: revisa ancho, alto y alto de fila."
        return result

    captured = capture_region(region)
    if captured is None:
        result["mensaje"] = (
            "No se pudo capturar la pantalla. Activa Grabacion de pantalla para Ramonia Macro."
        )
        return result

    _, width, height, bytes_per_row, cg_image = captured
    save_debug_capture(region, cg_image)
    result["captura_ok"] = True
    result["filas_totales"] = max(1, height // _pixel_row_height(region, height))
    data = captured[0]
    looks_like_battle = _capture_looks_like_battle_list(data, width, height, bytes_per_row)

    if not looks_like_battle:
        result["mensaje"] = (
            "La captura NO parece la lista Battle (se ve mapa/otra UI). "
            "Abre el panel Battle en el juego y pulsa Detectar o Probar."
        )
        return result

    snap = analyze_battle(region, captured=captured)
    if snap is None:
        result["mensaje"] = "Error analizando la captura."
        return result

    result["criaturas_encontradas"] = len(snap.creature_rows)
    result["filas_criatura"] = snap.creature_rows
    result["distancias_ocr"] = {str(row): value for row, value in snap.distances.items()}
    result["atacante_fila"] = snap.attacker_row
    result["objetivo_rojo_fila"] = snap.targeted_row
    result["fila_mas_cercana"] = snap.closest_row
    if snap.closest_row is not None:
        result["distancia_mas_cercana"] = snap.distances.get(snap.closest_row)

    if not snap.creature_rows:
        result["mensaje"] = (
            "Captura OK (lista Battle), pero no se detectaron nombres. "
            f"Revisa {DEBUG_CAPTURE_PATH.name} o ajusta Fila (px)."
        )
    elif snap.closest_row is not None and snap.distances.get(snap.closest_row) is not None:
        result["mensaje"] = (
            f"Detectados {len(snap.creature_rows)} nombres. "
            f"Objetivo fila {snap.closest_row} "
            f"(distancia {snap.distances[snap.closest_row]})."
        )
    else:
        result["mensaje"] = (
            f"Detectados {len(snap.creature_rows)} nombres. "
            f"Objetivo fila {snap.closest_row}."
        )

    return result


def row_screen_point(region: BattleRegion, row: int, snap: BattleSnapshot | None = None) -> tuple[float, float]:
    if snap is not None and row in snap.click_points:
        return snap.click_points[row]
    row_h_pts = region.row_height
    x = region.x + region.width * 0.45
    y = region.y + row * row_h_pts + row_h_pts * 0.5
    return x, y
