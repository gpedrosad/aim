from __future__ import annotations

import unittest
from unittest.mock import patch

from client_cam_creatures import MapCreature, VisibleCreatureTracker
from macro_config import AutoAttackSettings, TargetWindow
from screen_target_action import (
    infer_screen_target_viewport_region,
    inspect_screen_target_visual,
    perform_screen_target_item_use,
    rune_item_click_point,
)


def _captured_with_red_box(*, width: int = 180, height: int = 140, box=(66, 42, 34, 36)):
    bytes_per_row = width * 4
    data = bytearray(bytes_per_row * height)
    for y in range(height):
        for x in range(width):
            offset = y * bytes_per_row + x * 4
            data[offset] = 40
            data[offset + 1] = 60
            data[offset + 2] = 80
            data[offset + 3] = 255
    left, top, box_w, box_h = box
    right = left + box_w - 1
    bottom = top + box_h - 1
    for x in range(left, right + 1):
        for y in (top, bottom):
            offset = y * bytes_per_row + x * 4
            data[offset] = 20
            data[offset + 1] = 20
            data[offset + 2] = 230
            data[offset + 3] = 255
    for y in range(top, bottom + 1):
        for x in (left, right):
            offset = y * bytes_per_row + x * 4
            data[offset] = 20
            data[offset + 1] = 20
            data[offset + 2] = 230
            data[offset + 3] = 255
    return bytes(data), width, height, bytes_per_row, object()


def _captured_with_large_viewport(
    *,
    width: int = 900,
    height: int = 700,
    viewport=(180, 40, 540, 470),
):
    bytes_per_row = width * 4
    data = bytearray(bytes_per_row * height)
    for y in range(height):
        for x in range(width):
            offset = y * bytes_per_row + x * 4
            data[offset] = 68
            data[offset + 1] = 68
            data[offset + 2] = 68
            data[offset + 3] = 255
    left, top, view_w, view_h = viewport
    for y in range(top, top + view_h):
        for x in range(left, left + view_w):
            offset = y * bytes_per_row + x * 4
            blue = 180 + ((x + y) % 40)
            green = 55 + ((x * 3 + y) % 35)
            red = 20 + ((x + y * 2) % 18)
            data[offset] = blue
            data[offset + 1] = green
            data[offset + 2] = red
            data[offset + 3] = 255
    return bytes(data), width, height, bytes_per_row, object()


class ScreenTargetActionTests(unittest.TestCase):
    def test_rune_item_click_point_uses_area_center(self) -> None:
        target = TargetWindow(pid=1, x=100, y=200, width=900, height=700, window_id=77)
        settings = AutoAttackSettings(
            rune_item_area_enabled=True,
            rune_item_area_x=12,
            rune_item_area_y=18,
            rune_item_area_width=40,
            rune_item_area_height=36,
        )
        point = rune_item_click_point(target, settings)
        self.assertEqual(point, (132.0, 236.0))

    def test_rune_item_click_point_supports_fixed_36_slot(self) -> None:
        target = TargetWindow(pid=1, x=100, y=200, width=900, height=700, window_id=77)
        settings = AutoAttackSettings(
            rune_item_area_enabled=True,
            rune_item_area_x=83,
            rune_item_area_y=143,
            rune_item_area_width=36,
            rune_item_area_height=36,
        )
        point = rune_item_click_point(target, settings)
        self.assertEqual(point, (201.0, 361.0))

    @patch("screen_target_action._write_debug_capture", return_value="/tmp/target.png")
    @patch("screen_target_action.capture_region")
    @patch("screen_target_action.screen_capture_granted", return_value=True)
    def test_inspect_screen_target_visual_detects_red_box(self, _capture_ok, mock_capture, _debug) -> None:
        mock_capture.return_value = _captured_with_red_box()
        target = TargetWindow(pid=1, x=50, y=100, width=900, height=700, window_id=77)
        settings = AutoAttackSettings(
            screen_target_area_enabled=True,
            screen_target_area_x=300,
            screen_target_area_y=200,
            screen_target_area_width=180,
            screen_target_area_height=140,
        )

        visual = inspect_screen_target_visual(target, settings)

        self.assertTrue(visual.target_visible)
        self.assertEqual(visual.detection_source, "color")
        self.assertEqual(visual.target_bounds, (416, 342, 34, 36))
        self.assertEqual(visual.target_point, (433.0, 360.0))

    @patch("screen_target_action.capture_region")
    @patch("screen_target_action.screen_capture_granted", return_value=True)
    def test_infer_screen_target_viewport_region_finds_large_colored_playfield(self, _capture_ok, mock_capture) -> None:
        mock_capture.return_value = _captured_with_large_viewport()
        target = TargetWindow(pid=1, x=50, y=100, width=900, height=700, window_id=77)

        region = infer_screen_target_viewport_region(target)

        self.assertIsNotNone(region)
        assert region is not None
        self.assertTrue(160 <= region.x - target.x <= 210)
        self.assertTrue(20 <= region.y - target.y <= 70)
        self.assertTrue(520 <= region.width <= 590)
        self.assertTrue(450 <= region.height <= 520)

    def test_perform_screen_target_item_use_falls_back_to_position(self) -> None:
        target = TargetWindow(pid=1, x=50, y=100, width=900, height=700, window_id=77)
        settings = AutoAttackSettings(
            rune_item_area_enabled=True,
            rune_item_area_x=40,
            rune_item_area_y=60,
            rune_item_area_width=36,
            rune_item_area_height=36,
            screen_target_area_enabled=True,
            screen_target_area_x=250,
            screen_target_area_y=180,
            screen_target_area_width=220,
            screen_target_area_height=180,
            map_center_x=450,
            map_center_y=380,
            tile_px=32,
            screen_target_apply_delay_ms=0,
        )
        tracker = VisibleCreatureTracker()
        tracker.set_self_pos(1200, 1280, 8)
        creature = MapCreature(
            name="Dwarf",
            x=1202,
            y=1281,
            z=8,
            stack=1,
            is_player=False,
            creature_id=0x4001E0B4,
        )
        tracker.by_id[0x4001E0B4] = creature
        tracker.battle_target_id = 0x4001E0B4

        with (
            patch("screen_target_action._ensure_target_frontmost", return_value=True) as ensure_frontmost,
            patch("screen_target_action.inspect_screen_target_visual") as inspect_visual,
            patch("screen_target_action.right_click_at") as right_click,
            patch("screen_target_action.click_at") as left_click,
        ):
            inspect_visual.return_value = type(
                "FakeVisual",
                (),
                {
                    "target_point": None,
                    "reason": "No se detectó marco rojo del target",
                    "target_visible": False,
                },
            )()
            result = perform_screen_target_item_use(target=target, tracker=tracker, settings=settings)

        self.assertTrue(result.ok)
        self.assertEqual(result.source, "position")
        ensure_frontmost.assert_called_once_with(target)
        right_click.assert_called_once_with(108.0, 178.0)
        left_click.assert_called_once_with(564.0, 512.0, double=False)

    def test_perform_screen_target_item_use_reports_focus_failure(self) -> None:
        target = TargetWindow(pid=1, x=50, y=100, width=900, height=700, window_id=77)
        settings = AutoAttackSettings(
            rune_item_area_enabled=True,
            rune_item_area_x=40,
            rune_item_area_y=60,
            rune_item_area_width=36,
            rune_item_area_height=36,
            screen_target_area_enabled=True,
            screen_target_area_x=250,
            screen_target_area_y=180,
            screen_target_area_width=220,
            screen_target_area_height=180,
        )

        with (
            patch("screen_target_action._ensure_target_frontmost", return_value=False),
            patch("screen_target_action.inspect_screen_target_visual") as inspect_visual,
            patch("screen_target_action.right_click_at") as right_click,
            patch("screen_target_action.click_at") as left_click,
        ):
            inspect_visual.return_value = type(
                "FakeVisual",
                (),
                {
                    "target_point": (430.0, 360.0),
                    "reason": "Target rojo detectado en pantalla (430,360)",
                    "target_visible": True,
                },
            )()
            result = perform_screen_target_item_use(target=target, tracker=None, settings=settings)

        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "No se pudo traer el juego al frente")
        self.assertEqual(result.source, "focus")
        right_click.assert_not_called()
        left_click.assert_not_called()


if __name__ == "__main__":
    unittest.main()
