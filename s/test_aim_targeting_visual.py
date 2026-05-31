"""Tests del detector visual AIM desacoplado del texto de la fila."""

from __future__ import annotations

import time
import unittest
from unittest.mock import patch

from aim_targeting_visual import AimTemplateMatch, _evaluate_candidate_region, candidate_region_bounds
from battle_vision import BattleRegion
from macro_config import TargetWindow


def _captured_with_red_target(*, width: int = 90, height: int = 120, target_y: int = 16):
    bytes_per_row = width * 4
    data = bytearray(bytes_per_row * height)
    for y in range(height):
        for x in range(width):
            offset = y * bytes_per_row + x * 4
            data[offset] = 52
            data[offset + 1] = 52
            data[offset + 2] = 52
            data[offset + 3] = 255
    for y in range(target_y, min(target_y + 20, height)):
        for x in (1, 2):
            offset = y * bytes_per_row + x * 4
            data[offset] = 0
            data[offset + 1] = 0
            data[offset + 2] = 190
            data[offset + 3] = 255
    return bytes(data), width, height, bytes_per_row, object()


def _captured_with_inner_redline(*, width: int = 90, height: int = 120, target_y: int = 20):
    bytes_per_row = width * 4
    data = bytearray(bytes_per_row * height)
    for y in range(height):
        for x in range(width):
            offset = y * bytes_per_row + x * 4
            data[offset] = 52
            data[offset + 1] = 52
            data[offset + 2] = 52
            data[offset + 3] = 255
    for y in range(target_y, min(target_y + 18, height)):
        offset = y * bytes_per_row + 4 * 4
        data[offset] = 0
        data[offset + 1] = 0
        data[offset + 2] = 190
        data[offset + 3] = 255
    return bytes(data), width, height, bytes_per_row, object()


class AimTargetingVisualTests(unittest.TestCase):
    def test_candidate_region_bounds_prioritizes_manual_area(self) -> None:
        target = TargetWindow(pid=99, x=100, y=200, width=1100, height=860, window_id=55)

        bounds = candidate_region_bounds(
            target,
            battle_hint=(760, 120),
            battle_area=(820, 160, 220, 119),
        )

        self.assertTrue(bounds)
        self.assertEqual(bounds[0], (920, 360, 220, 119))

    @patch("aim_targeting_visual._capture_looks_like_battle_region", return_value=True)
    @patch(
        "aim_targeting_visual._best_template_match",
        side_effect=[
            AimTemplateMatch(
                template_name="battle_list_otclient.png",
                score=0.93,
                x=3,
                y=2,
                width=53,
                height=12,
            ),
            None,
            None,
        ],
    )
    def test_detects_target_from_red_marker_even_without_name_pixels(self, _match, _battle_bg) -> None:
        captured = _captured_with_red_target()
        region = BattleRegion(x=100, y=200, width=90, height=120, row_height=22, window_id=55)

        result = _evaluate_candidate_region(
            region,
            captured,
            deadline=time.monotonic() + 1.0,
        )

        self.assertIsNotNone(result)
        assert result is not None
        self.assertTrue(result.target_visible)
        self.assertEqual(result.targeted_row, 0)
        self.assertGreaterEqual(result.battle_rows, 1)
        self.assertIn("sin nombre legible", result.reason)

    @patch("aim_targeting_visual._capture_looks_like_battle_region", return_value=True)
    @patch(
        "aim_targeting_visual._best_template_match",
        side_effect=[
            AimTemplateMatch(
                template_name="battle_list_otclient.png",
                score=0.93,
                x=3,
                y=2,
                width=53,
                height=12,
            ),
            None,
            None,
        ],
    )
    def test_detects_target_from_inner_vertical_redline(self, _match, _battle_bg) -> None:
        captured = _captured_with_inner_redline()
        region = BattleRegion(x=100, y=200, width=90, height=120, row_height=22, window_id=55)

        result = _evaluate_candidate_region(
            region,
            captured,
            deadline=time.monotonic() + 1.0,
        )

        self.assertIsNotNone(result)
        assert result is not None
        self.assertTrue(result.target_visible)
        self.assertEqual(result.targeted_row, 0)


if __name__ == "__main__":
    unittest.main()
