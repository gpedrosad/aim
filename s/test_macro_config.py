"""Tests de config del macro (sin captura de pantalla)."""

from __future__ import annotations

import json

import macro_config
from cam_player_guard import PlayerGuardSettings
from macro_config import (
    DEFAULT_RUNE_ITEM_AREA_HEIGHT,
    DEFAULT_RUNE_ITEM_AREA_WIDTH,
    DEFAULT_RUNE_ITEM_AREA_X,
    DEFAULT_RUNE_ITEM_AREA_Y,
    HpReading,
    MIN_BATTLE_AREA_HEIGHT,
    MIN_BATTLE_AREA_WIDTH,
    MIN_RUNE_ITEM_AREA_HEIGHT,
    MIN_RUNE_ITEM_AREA_WIDTH,
    MIN_SCREEN_TARGET_AREA_HEIGHT,
    MIN_SCREEN_TARGET_AREA_WIDTH,
    TargetWindow,
    load_auto_attack_settings,
    load_player_guard_settings,
    load_target_window,
    refresh_target_window_geometry,
    save_player_guard_settings,
    save_target_window,
)


class TestTargetWindow:
    def test_is_valid(self) -> None:
        assert TargetWindow(pid=123, width=800, height=600).is_valid()
        assert not TargetWindow(pid=0, width=800, height=600).is_valid()
        assert not TargetWindow(pid=123, width=100, height=600).is_valid()

    def test_label_truncates_long_title(self) -> None:
        win = TargetWindow(owner_name="Ramonia", title="A" * 50, width=800, height=600)
        assert "..." in win.label()


class TestHpReading:
    def test_label_formats_percent(self) -> None:
        assert HpReading(current=50, maximum=100).label() == "50/100 (50%)"
        assert HpReading().label() == "—"


class TestConfigPersistence:
    def test_save_and_load_target_window(self, tmp_path, monkeypatch) -> None:
        path = tmp_path / "macro_config.json"
        monkeypatch.setattr(macro_config, "CONFIG_PATH", path)
        window = TargetWindow(
            owner_name="Ramonia",
            title="Game",
            pid=999,
            x=50,
            y=60,
            width=1024,
            height=768,
            window_id=777,
        )
        save_target_window(window)
        loaded = load_target_window()
        assert loaded.pid == 999
        assert loaded.title == "Game"
        assert loaded.window_id == 777

    def test_load_defaults_on_missing_file(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setattr(macro_config, "CONFIG_PATH", tmp_path / "missing.json")
        assert load_target_window() == TargetWindow()

    def test_load_auto_attack_defaults_to_fixed_rune_slot(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setattr(macro_config, "CONFIG_PATH", tmp_path / "missing.json")
        settings = load_auto_attack_settings()
        assert settings.rune_item_area_enabled is True
        assert settings.rune_item_area_x == DEFAULT_RUNE_ITEM_AREA_X
        assert settings.rune_item_area_y == DEFAULT_RUNE_ITEM_AREA_Y
        assert settings.rune_item_area_width == DEFAULT_RUNE_ITEM_AREA_WIDTH
        assert settings.rune_item_area_height == DEFAULT_RUNE_ITEM_AREA_HEIGHT

    def test_save_preserves_other_sections(self, tmp_path, monkeypatch) -> None:
        path = tmp_path / "macro_config.json"
        path.write_text(json.dumps({"prefs": {"theme": "dark"}}), encoding="utf-8")
        monkeypatch.setattr(macro_config, "CONFIG_PATH", path)
        save_target_window(TargetWindow(pid=1, width=800, height=600))
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["prefs"]["theme"] == "dark"
        assert data["target_window"]["pid"] == 1

    def test_save_and_load_player_guard_settings(self, tmp_path, monkeypatch) -> None:
        path = tmp_path / "macro_config.json"
        monkeypatch.setattr(macro_config, "CONFIG_PATH", path)
        settings = PlayerGuardSettings(enabled=True, cooldown_s=1.5, require_cam_live=True)
        save_player_guard_settings(settings)
        assert load_player_guard_settings() == settings

    def test_load_auto_attack_settings_clamps_manual_battle_area_minimums(self, tmp_path, monkeypatch) -> None:
        path = tmp_path / "macro_config.json"
        path.write_text(
            json.dumps(
                {
                    "auto_attack": {
                        "enabled": False,
                        "mode": "inject",
                        "battle_area_enabled": True,
                        "battle_area_x": 100,
                        "battle_area_y": 200,
                        "battle_area_width": 119,
                        "battle_area_height": 90,
                    }
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(macro_config, "CONFIG_PATH", path)
        settings = load_auto_attack_settings()
        assert settings.battle_area_enabled is True
        assert settings.battle_area_width == MIN_BATTLE_AREA_WIDTH
        assert settings.battle_area_height == MIN_BATTLE_AREA_HEIGHT

    def test_refresh_target_window_geometry_recovers_window_id_by_owner_name(self, monkeypatch) -> None:
        window = TargetWindow(
            owner_name="wine64",
            title="Ramonia - Zalo Reyes",
            pid=10322,
            x=353,
            y=85,
            width=1303,
            height=863,
            window_id=0,
        )
        candidate = TargetWindow(
            owner_name="wine64",
            title="Ramonia - Zalo Reyes",
            pid=12000,
            x=360,
            y=90,
            width=1303,
            height=863,
            window_id=777,
        )

        def fake_list_target_windows(owner_name=None, owner_pid=None):
            if owner_pid == 10322:
                return []
            if owner_name == "wine64":
                return [candidate]
            return []

        monkeypatch.setattr(macro_config, "list_target_windows", fake_list_target_windows)
        refreshed = refresh_target_window_geometry(window)
        assert refreshed.window_id == 777
        assert refreshed.title == candidate.title

    def test_load_auto_attack_settings_clamps_screen_target_and_item_area_minimums(self, tmp_path, monkeypatch) -> None:
        path = tmp_path / "macro_config.json"
        path.write_text(
            json.dumps(
                {
                    "auto_attack": {
                        "screen_target_area_enabled": True,
                        "screen_target_area_x": 300,
                        "screen_target_area_y": 400,
                        "screen_target_area_width": 100,
                        "screen_target_area_height": 90,
                        "rune_item_area_enabled": True,
                        "rune_item_area_x": 12,
                        "rune_item_area_y": 34,
                        "rune_item_area_width": 18,
                        "rune_item_area_height": 20,
                    }
                }
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(macro_config, "CONFIG_PATH", path)
        settings = load_auto_attack_settings()
        assert settings.screen_target_area_enabled is True
        assert settings.screen_target_area_width == MIN_SCREEN_TARGET_AREA_WIDTH
        assert settings.screen_target_area_height == MIN_SCREEN_TARGET_AREA_HEIGHT
        assert settings.rune_item_area_enabled is True
        assert settings.rune_item_area_width == MIN_RUNE_ITEM_AREA_WIDTH
        assert settings.rune_item_area_height == MIN_RUNE_ITEM_AREA_HEIGHT
