"""Tests de config del macro (sin captura de pantalla)."""

from __future__ import annotations

import json
from dataclasses import asdict

import macro_config
from macro_config import HpReading, TargetWindow, load_target_window, save_target_window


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
        )
        save_target_window(window)
        loaded = load_target_window()
        assert loaded.pid == 999
        assert loaded.title == "Game"

    def test_load_defaults_on_missing_file(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setattr(macro_config, "CONFIG_PATH", tmp_path / "missing.json")
        assert load_target_window() == TargetWindow()

    def test_save_preserves_other_sections(self, tmp_path, monkeypatch) -> None:
        path = tmp_path / "macro_config.json"
        path.write_text(json.dumps({"prefs": {"theme": "dark"}}), encoding="utf-8")
        monkeypatch.setattr(macro_config, "CONFIG_PATH", path)
        save_target_window(TargetWindow(pid=1, width=800, height=600))
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["prefs"]["theme"] == "dark"
        assert data["target_window"]["pid"] == 1
