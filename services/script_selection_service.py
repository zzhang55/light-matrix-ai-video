"""Rank saved scripts without re-imposing retired creative templates.

The script generator owns creative shape (duration, paragraph count and clip
count).  Selection only rejects data that the video provider cannot execute or
that contradicts a locked offer fact.  This keeps an old template contract
from turning otherwise usable merchant copy into a failed creation run.
"""

from __future__ import annotations


ROUTE_PRIORITY = {
    "massage_pain_seed": 5,
    "massage_project_compare": 4,
    "massage_trust_commitment": 3,
    "massage_after_work": 2,
    "massage_local_benefit": 1,
    "pain_point": 5,
    "group_buy_benefit": 4,
    "professional_trust": 3,
    "real_store_scene": 2,
    "light_story": 1,
}


class ScriptSelectionError(ValueError):
    pass


def _text(value):
    return str(value or "").strip()


def _contains_fact(script, value):
    value = _text(value)
    if not value:
        return True
    haystack = " ".join([
        _text(script.get("script_text")),
        _text((script.get("offer_snapshot") or {}).get("name")),
        *[
            " ".join([
                _text(shot.get("dialogue")),
                _text(shot.get("visual")),
            ])
            for shot in script.get("shots") or []
        ],
    ])
    return value in haystack


def _has_current_offer(offer):
    """Treat a placeholder name as identity, not as a current campaign offer."""
    offer = offer if isinstance(offer, dict) else {}
    return bool(
        offer.get("id")
        or _text(offer.get("source_text"))
        or _text(offer.get("deal_price"))
        or _text(offer.get("original_price"))
        or _text(offer.get("service_duration"))
        or [
            value
            for value in offer.get("service_items") or []
            if _text(value)
        ]
        or [
            value
            for value in offer.get("benefits") or []
            if _text(value)
        ]
    )


def score_script_candidate(
    candidate,
    *,
    offer,
    content_mode,
    scene_count,
    presenter_available=False,
):
    idea = candidate.get("result") if isinstance(candidate, dict) else None
    idea = idea if isinstance(idea, dict) else {}
    script = idea.get("script_json") if isinstance(idea.get("script_json"), dict) else {}
    shots = script.get("shots") if isinstance(script.get("shots"), list) else []
    has_current_offer = _has_current_offer(offer)
    reasons = []
    rejected = []

    try:
        duration = int(
            script.get("duration")
            or script.get("duration_seconds")
            or 0
        )
    except (TypeError, ValueError):
        duration = 0
    single_task = script.get("generation_mode") == "single_task"
    if duration <= 0 or not shots:
        rejected.append("缺少可执行的视频片段")
    shot_durations = []
    for shot in shots:
        try:
            shot_durations.append(int((shot or {}).get("duration") or 0))
        except (TypeError, ValueError, AttributeError):
            shot_durations.append(0)
    if shots and sum(shot_durations) != duration:
        rejected.append("镜头时长与总时长不一致")
    if any(
        shot_duration < 4 or shot_duration > 15
        for shot_duration in shot_durations
    ):
        rejected.append("存在超出 4～15 秒生成限制的镜头")
    dialogue_segments = (
        script.get("dialogue_segments")
        if isinstance(script.get("dialogue_segments"), list)
        else []
    )
    has_dialogue = bool(
        _text(script.get("script_text") or script.get("full_dialogue"))
        or any(
            _text((segment or {}).get("exact_text"))
            for segment in dialogue_segments
            if isinstance(segment, dict)
        )
        or any(
            _text((shot or {}).get("dialogue"))
            for shot in shots
            if isinstance(shot, dict)
        )
    )
    if not has_dialogue:
        rejected.append("缺少完整口播")
    offer_snapshot = script.get("offer_snapshot")
    if isinstance(offer_snapshot, dict):
        for key in ("name", "deal_price", "service_duration"):
            locked = _text(offer.get(key))
            generated = _text(offer_snapshot.get(key))
            if locked and generated and locked != generated:
                rejected.append(f"团购字段 {key} 与锁定事实不一致")

    score = 0
    if not rejected:
        score += 25
        reasons.append(
            "当次团购事实与执行结构完整"
            if has_current_offer
            else "执行结构完整，未强行补写团购事实"
        )
        executable = min(duration, max(0, scene_count) * 7)
        score += executable
        if content_mode == "boss_talk":
            reasons.append(f"现有 {scene_count} 张门店场景可覆盖镜头")
        else:
            reasons.append("AI 题材世界不依赖门店场景图")
        if content_mode == "boss_talk":
            persona_score = 15 if presenter_available else 0
            score += persona_score
            reasons.append(
                "有授权老板人物可用"
                if presenter_available else
                "需要补充已授权老板人物后生成"
            )
        else:
            score += 12
            reasons.append("短冲突方向适合 AI 微剧情")
        first_dialogue = _text(
            (dialogue_segments[0] if dialogue_segments else {}).get(
                "exact_text"
            )
            or (shots[0] if shots else {}).get("dialogue")
        )
        hook_score = 15 if any(
            token in first_dialogue for token in ("？", "?", "是不是", "别", "刷到", "每天", "同城")
        ) else 9
        score += hook_score
        score += (
            10
            if has_current_offer
            and _text(offer.get("deal_price"))
            and _contains_fact(script, offer.get("deal_price"))
            else 6
        )
        dialogue_length = (
            sum(
                len(_text(segment.get("exact_text")))
                for segment in dialogue_segments
            )
            if dialogue_segments else
            sum(len(_text(shot.get("dialogue"))) for shot in shots)
        )
        score += 10 if 35 <= dialogue_length <= 120 else 6
        score += 5
        route_id = _text(idea.get("route_id") or candidate.get("route_id"))
        if not single_task:
            score += ROUTE_PRIORITY.get(route_id, 0) / 10

    return {
        "candidate_id": candidate.get("candidate_id"),
        "route_id": idea.get("route_id") or candidate.get("route_id"),
        "score": round(score, 2),
        "eligible": not rejected,
        "rejected_reasons": rejected,
        "reasons": reasons,
    }


def select_best_script(
    candidates,
    *,
    offer,
    content_mode,
    scene_count,
    presenter_available=False,
):
    ranked = [
        {
            **score_script_candidate(
                candidate,
                offer=offer,
                content_mode=content_mode,
                scene_count=scene_count,
                presenter_available=presenter_available,
            ),
            "index": index,
        }
        for index, candidate in enumerate(candidates or [])
    ]
    eligible = [item for item in ranked if item["eligible"]]
    if not eligible:
        summaries = [
            "、".join(item["rejected_reasons"]) for item in ranked
            if item["rejected_reasons"]
        ]
        raise ScriptSelectionError(
            "候选脚本均未通过成片校验"
            + (f"：{'；'.join(summaries[:3])}" if summaries else "")
        )
    winner = max(
        eligible,
        key=lambda item: (
            item["score"],
            ROUTE_PRIORITY.get(str(item.get("route_id") or ""), 0)
            if content_mode != "boss_talk" else 0,
            -int(item["index"]),
        ),
    )
    return {
        "selected_index": int(winner["index"]),
        "score": winner["score"],
        "reason": "；".join(winner["reasons"][:4]),
        "ranking": sorted(ranked, key=lambda item: (-item["score"], item["index"])),
    }
