from aim_screen_target_flow import (
    build_screen_target_flow_checks,
    first_missing_required,
    required_progress,
    required_ready,
)


def test_required_ready_ignores_optional_checks() -> None:
    checks = build_screen_target_flow_checks(
        target_valid=True,
        target_detail="ok",
        screen_capture_ok=True,
        screen_capture_detail="ok",
        accessibility_ok=True,
        accessibility_detail="ok",
        game_front=True,
        game_front_detail="ok",
        screen_target_area_ready=True,
        screen_target_area_detail="ok",
        rune_item_area_ready=True,
        rune_item_area_detail="ok",
        visual_target_ready=False,
        visual_target_detail="sin rojo",
        cam_fallback_ready=False,
        cam_fallback_detail="sin cam",
    )

    assert required_ready(checks) is True
    assert first_missing_required(checks) is None
    assert required_progress(checks) == (6, 6)


def test_first_missing_required_returns_first_blocker() -> None:
    checks = build_screen_target_flow_checks(
        target_valid=True,
        target_detail="ok",
        screen_capture_ok=False,
        screen_capture_detail="falta permiso",
        accessibility_ok=False,
        accessibility_detail="pendiente",
        game_front=True,
        game_front_detail="ok",
        screen_target_area_ready=False,
        screen_target_area_detail="off",
        rune_item_area_ready=True,
        rune_item_area_detail="ok",
        visual_target_ready=False,
        visual_target_detail="sin rojo",
        cam_fallback_ready=True,
        cam_fallback_detail="cid listo",
    )

    blocker = first_missing_required(checks)
    assert blocker is not None
    assert blocker.key == "screen_capture"
    assert blocker.detail == "falta permiso"
    assert required_ready(checks) is False
    assert required_progress(checks) == (3, 6)
