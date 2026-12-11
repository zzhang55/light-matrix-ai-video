"""Pure helpers for building and validating the automatic-edit plan.

The edit plan is an immutable snapshot stored with a video plan.  It contains
only timing and presentation instructions; local file paths are deliberately
kept out of it.
"""

from __future__ import annotations

import re


EDIT_PLAN_VERSION = "edit-plan/v1"
ALLOWED_BGM_TRACK_IDS = frozenset({
    "healing_soft_01",
    "local_bright_01",
    "steady_trust_01",
})
_PUNCTUATION = "，。！？；：、,.!?;:"


def _text(value):
    return str(value or "").strip()


def _positive_duration(value, fallback=5.0):
    try:
        duration = float(value)
    except (TypeError, ValueError):
        duration = float(fallback)
    if duration <= 0:
        raise ValueError("镜头时长必须大于 0")
    return duration


def _split_long_piece(piece, max_chars):
    """Split a piece without dropping or reordering any character."""
    if len(piece) <= max_chars:
        return [piece]
    return [
        piece[index:index + max_chars]
        for index in range(0, len(piece), max_chars)
    ]


def split_caption_cues(dialogue, duration, max_chars=14):
    """Return short, non-overlapping caption cues relative to one shot.

    The concatenated cue text is guaranteed to equal ``dialogue.strip()``.
    Timing is deterministic and proportional to visible character count.
    """
    text = _text(dialogue)
    if not text:
        return []
    try:
        max_chars = int(max_chars)
    except (TypeError, ValueError):
        max_chars = 14
    if max_chars < 4:
        raise ValueError("字幕短句字符上限不能小于 4")
    shot_duration = _positive_duration(duration)

    pieces = []
    cursor = 0
    for match in re.finditer(rf".+?[{re.escape(_PUNCTUATION)}]|.+$", text, re.S):
        if match.start() != cursor:
            pieces.extend(_split_long_piece(text[cursor:match.start()], max_chars))
        pieces.extend(_split_long_piece(match.group(0), max_chars))
        cursor = match.end()
    if cursor < len(text):
        pieces.extend(_split_long_piece(text[cursor:], max_chars))
    pieces = [piece for piece in pieces if piece]
    if not pieces:
        pieces = [text]

    lead = min(0.12, shot_duration * 0.04)
    tail = min(0.12, shot_duration * 0.04)
    gap = min(0.08, shot_duration * 0.02)
    if len(pieces) > 1:
        max_total_gap = max(0.0, shot_duration - lead - tail) * 0.16
        gap = min(gap, max_total_gap / (len(pieces) - 1))
    available = shot_duration - lead - tail - gap * (len(pieces) - 1)
    if available <= 0:
        lead = tail = gap = 0.0
        available = shot_duration

    weights = [max(1, len(re.sub(r"\s+", "", piece))) for piece in pieces]
    total_weight = sum(weights)
    cues = []
    cue_cursor = lead
    for index, (piece, weight) in enumerate(zip(pieces, weights)):
        cue_duration = available * weight / total_weight
        cue_end = shot_duration - tail if index == len(pieces) - 1 else cue_cursor + cue_duration
        cues.append({
            "text": piece,
            "start": round(cue_cursor, 3),
            "end": round(max(cue_cursor, cue_end), 3),
            "style": "caption",
        })
        cue_cursor = cue_end + gap

    # Rounding must never make the final cue overrun its source shot.
    cues[-1]["end"] = round(min(shot_duration, cues[-1]["end"]), 3)
    return cues


def _transition_payload(transition):
    value = _text(transition).lower()
    if value in ("crossfade", "fade", "short_crossfade", "短叠化"):
        return {"type": "crossfade", "duration": 0.12}
    if value in ("hard_cut", "cut", "硬切", ""):
        return {"type": "cut", "duration": 0.0}
    raise ValueError("自动剪辑只支持硬切或短叠化")


def _cta_payload(postprocess, offer_snapshot, final_shot):
    raw = (postprocess or {}).get("cta")
    if isinstance(raw, dict):
        text = _text(raw.get("text"))
        title = _text(raw.get("title"))
    else:
        text = _text(raw)
        title = ""
    if not text:
        return None
    if not title:
        title = _text((offer_snapshot or {}).get("name"))
    duration = _positive_duration(final_shot.get("duration"), 5)
    end = max(0.0, duration - 0.06)
    start = max(0.0, end - min(1.8, duration * 0.45))
    return {
        "shot_order": int(final_shot.get("order") or final_shot.get("id") or 1),
        "start": round(start, 3),
        "end": round(end, 3),
        "mode": "overlay",
        "title": title,
        "text": text,
    }


def _price_overlay(offer_snapshot, shot):
    snapshot = offer_snapshot if isinstance(offer_snapshot, dict) else {}
    deal_price = _text(snapshot.get("deal_price"))
    if not deal_price:
        return None
    duration = _positive_duration(shot.get("duration"), 5)
    start = min(0.3, duration * 0.08)
    end = min(max(start + 0.5, 2.8), max(start + 0.1, duration - 0.2))
    return {
        "type": "price",
        "start": round(start, 3),
        "end": round(end, 3),
        "title": _text(snapshot.get("name")),
        "original_price": _text(snapshot.get("original_price")),
        "deal_price": deal_price,
        "disclaimer": _text(snapshot.get("validity_text")),
        "fact_source": "offer_snapshot",
    }


def build_edit_plan(
    shots,
    postprocess=None,
    offer_snapshot=None,
    *,
    bgm_track_id=None,
    transition="hard_cut",
):
    """Build a deterministic ``edit-plan/v1`` snapshot from locked facts."""
    if not isinstance(shots, list) or not shots:
        raise ValueError("自动剪辑至少需要一个镜头")
    postprocess = postprocess if isinstance(postprocess, dict) else {}
    snapshot = offer_snapshot if isinstance(offer_snapshot, dict) else {}
    requested_track = _text(
        bgm_track_id
        if bgm_track_id is not None
        else postprocess.get("bgm_track_id")
    ) or None
    subtitles_enabled = postprocess.get("subtitles") is not False
    text_overlays_enabled = postprocess.get("text_overlays") is not False

    plan_shots = []
    for index, shot in enumerate(shots, 1):
        if not isinstance(shot, dict):
            raise ValueError("镜头计划格式不正确")
        order = int(shot.get("order") or shot.get("id") or index)
        duration = _positive_duration(shot.get("duration"), 5)
        plan_shots.append({
            "shot_order": order,
            "caption_cues": (
                split_caption_cues(shot.get("dialogue", ""), duration)
                if subtitles_enabled else []
            ),
            "overlays": [],
        })

    price_index = 1 if len(plan_shots) > 1 else 0
    price_overlay = _price_overlay(snapshot, shots[price_index])
    if price_overlay and text_overlays_enabled:
        plan_shots[price_index]["overlays"].append(price_overlay)

    edit_plan = {
        "version": EDIT_PLAN_VERSION,
        "features": {
            "subtitles_enabled": subtitles_enabled,
            "text_overlays_enabled": text_overlays_enabled,
        },
        "canvas": {"width": 720, "height": 1280, "fps": 30},
        "transition": _transition_payload(transition),
        "shots": plan_shots,
        "cta": (
            _cta_payload(postprocess, snapshot, shots[-1])
            if text_overlays_enabled else None
        ),
        "audio": {
            "bgm_track_id": requested_track,
            "bgm_status": "configured" if requested_track else "not_configured",
            "music_mood": _text(postprocess.get("music_mood")),
            "bgm_gain_db": -18.0,
            "ducking": {
                "enabled": bool(requested_track),
                "threshold": 0.03,
                "ratio": 8.0,
                "attack_ms": 20,
                "release_ms": 250,
            },
            "target_lufs": -14.0,
            "true_peak_db": -1.5,
        },
    }
    validate_edit_plan(
        edit_plan,
        shots,
        postprocess=postprocess,
        offer_snapshot=snapshot,
    )
    return edit_plan


def validate_edit_plan(
    edit_plan,
    shots,
    *,
    postprocess=None,
    offer_snapshot=None,
    allowed_bgm_track_ids=ALLOWED_BGM_TRACK_IDS,
):
    """Validate an edit plan without accessing the filesystem or network."""
    if not isinstance(edit_plan, dict):
        raise ValueError("自动剪辑计划格式不正确")
    if edit_plan.get("version") != EDIT_PLAN_VERSION:
        raise ValueError("不支持的自动剪辑计划版本")
    if not isinstance(shots, list) or not shots:
        raise ValueError("自动剪辑至少需要一个镜头")

    source_by_order = {}
    for index, shot in enumerate(shots, 1):
        order = int(shot.get("order") or shot.get("id") or index)
        if order in source_by_order:
            raise ValueError("镜头序号不能重复")
        source_by_order[order] = shot

    plan_rows = edit_plan.get("shots")
    if not isinstance(plan_rows, list):
        raise ValueError("自动剪辑缺少逐镜头配置")
    plan_orders = [int(row.get("shot_order") or 0) for row in plan_rows if isinstance(row, dict)]
    if len(plan_orders) != len(plan_rows) or set(plan_orders) != set(source_by_order):
        raise ValueError("自动剪辑镜头与视频计划不一致")

    snapshot = offer_snapshot if isinstance(offer_snapshot, dict) else None
    for row in plan_rows:
        order = int(row["shot_order"])
        source = source_by_order[order]
        duration = _positive_duration(source.get("duration"), 5)
        cue_text = []
        previous_end = -1.0
        cues = row.get("caption_cues")
        if not isinstance(cues, list):
            raise ValueError(f"镜头 {order} 的字幕配置不正确")
        for cue in cues:
            text = _text((cue or {}).get("text"))
            if not text:
                raise ValueError(f"镜头 {order} 存在空字幕")
            start = float(cue.get("start"))
            end = float(cue.get("end"))
            if start < 0 or end <= start or end > duration + 0.001:
                raise ValueError(f"镜头 {order} 的字幕时间越界")
            if start < previous_end - 0.001:
                raise ValueError(f"镜头 {order} 的字幕时间重叠")
            previous_end = end
            cue_text.append(text)
        dialogue = _text(source.get("dialogue"))
        features = (
            edit_plan.get("features")
            if isinstance(edit_plan.get("features"), dict)
            else {}
        )
        subtitles_enabled = (
            postprocess.get("subtitles") is not False
            if isinstance(postprocess, dict)
            else features.get("subtitles_enabled", True) is not False
        )
        if subtitles_enabled and dialogue and "".join(cue_text) != dialogue:
            raise ValueError(f"镜头 {order} 的字幕没有完整覆盖台词")

        overlays = row.get("overlays")
        if not isinstance(overlays, list):
            raise ValueError(f"镜头 {order} 的叠加卡片配置不正确")
        for overlay in overlays:
            if (overlay or {}).get("type") != "price":
                raise ValueError("自动剪辑包含不支持的卡片类型")
            start = float(overlay.get("start"))
            end = float(overlay.get("end"))
            if start < 0 or end <= start or end > duration + 0.001:
                raise ValueError("价格卡时间越界")
            if not _text(overlay.get("deal_price")):
                raise ValueError("价格卡缺少锁定团购价")
            if snapshot is not None:
                for key in ("name", "original_price", "deal_price", "validity_text"):
                    overlay_key = {
                        "name": "title",
                        "validity_text": "disclaimer",
                    }.get(key, key)
                    if _text(overlay.get(overlay_key)) != _text(snapshot.get(key)):
                        raise ValueError("价格卡与锁定团购事实不一致")

    transition = edit_plan.get("transition") or {}
    transition_type = transition.get("type")
    transition_duration = float(transition.get("duration") or 0)
    if transition_type not in ("cut", "crossfade"):
        raise ValueError("自动剪辑转场类型不受支持")
    if transition_type == "cut" and transition_duration != 0:
        raise ValueError("硬切不能设置转场时长")
    if transition_type == "crossfade" and not (0 < transition_duration <= 0.2):
        raise ValueError("短叠化时长必须在 0 到 0.2 秒之间")

    cta = edit_plan.get("cta")
    supplied_cta = (postprocess or {}).get("cta") if isinstance(postprocess, dict) else None
    supplied_cta_text = _text(
        supplied_cta.get("text")
        if isinstance(supplied_cta, dict)
        else supplied_cta
    )
    if cta is not None:
        if not isinstance(cta, dict) or not _text(cta.get("text")):
            raise ValueError("CTA 配置不正确")
        cta_order = int(cta.get("shot_order") or 0)
        if cta_order != max(source_by_order):
            raise ValueError("CTA 必须出现在最后一个镜头")
        duration = _positive_duration(source_by_order[cta_order].get("duration"), 5)
        start = float(cta.get("start"))
        end = float(cta.get("end"))
        if start < 0 or end <= start or end > duration + 0.001:
            raise ValueError("CTA 时间越界")
        if postprocess is not None and _text(cta.get("text")) != supplied_cta_text:
            raise ValueError("CTA 与脚本后期文案不一致")
    elif supplied_cta_text and (
        not isinstance(postprocess, dict)
        or postprocess.get("text_overlays") is not False
    ):
        raise ValueError("脚本提供了 CTA，但自动剪辑计划没有使用")

    audio = edit_plan.get("audio")
    if not isinstance(audio, dict):
        raise ValueError("自动剪辑缺少音频配置")
    track_id = _text(audio.get("bgm_track_id"))
    if track_id and track_id not in set(allowed_bgm_track_ids):
        raise ValueError("BGM 曲目不在授权白名单中")
    expected_status = "configured" if track_id else "not_configured"
    if audio.get("bgm_status") != expected_status:
        raise ValueError("BGM 配置状态不一致")
    return edit_plan


__all__ = [
    "ALLOWED_BGM_TRACK_IDS",
    "EDIT_PLAN_VERSION",
    "build_edit_plan",
    "split_caption_cues",
    "validate_edit_plan",
]
