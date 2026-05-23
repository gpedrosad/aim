"""Tests de detección de proceso (Porting Kit) sin ps real."""

from wine_game import _parse_ps_line, find_best_attach_pid, GameProcess


def test_parse_game_exe_porting_kit():
    line = "71237 /var/folders/xx/Untitled.app/Contents/SharedSupport/wine/bin/wine64-preloader ramonia_gl.exe"
    proc = _parse_ps_line(line)
    assert proc is not None
    assert proc.pid == 71237
    assert proc.is_game_exe
    assert proc.exe_name == "ramonia_gl.exe"


def test_excludes_cursor_extension_host():
    line = (
        "73587 Cursor Helper (Plugin): extension-host "
        "/Users/gonzalo/Downloads/RamoniaSpring26 --type=extensionHost"
    )
    assert _parse_ps_line(line) is None


def test_excludes_macro_python():
    line = "74000 /Users/gonzalo/Downloads/RamoniaSpring26/macro/.venv/bin/python macro_native.py"
    assert _parse_ps_line(line) is None


def test_wineskinlauncher_is_wine_process():
    line = "71043 /path/wineskinlauncher /Users/gonzalo/Downloads/RamoniaSpring26 2/ramonia_gl.exe"
    proc = _parse_ps_line(line)
    assert proc is not None
    assert proc.exe_name == "wineskinlauncher"
    assert proc.is_porting_kit
