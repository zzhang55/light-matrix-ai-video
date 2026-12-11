"""Presenter-mode rules used by planning, generation, and compatibility reads."""
PRESENTER_MODES = {"platform", "own", "generated", "none"}


def normalize_presenter_mode(value=None, person_asset_id=None):
    mode = str(value or "").strip().lower()
    if not mode:
        # Records created before the explicit field always used a person.
        return "platform"
    if mode not in PRESENTER_MODES:
        raise ValueError("请选择平台人物、商家真人、AI 生成人物或无人物出镜")
    return mode


def presenter_mode_for(record):
    record = record or {}
    return normalize_presenter_mode(record.get("presenter_mode"), record.get("person_asset_id"))
