"""Deterministic material arrangement for confirmed group-buy timelines.

The service deliberately reasons from the confirmed text timeline and asset
metadata only.  It never claims to have inspected image pixels.  Provider
execution remains owned by the existing CreationRun/video-plan pipeline.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


SCHEMA_VERSION = 1
PLANNER_SOURCE = "deterministic"
DISCLOSURE = (
    "系统根据已确认画面、时间重叠及素材名称和场景标签安排，"
    "尚未分析图片内容；你可以逐段更换。"
)

_PERSON_ROLES = {
    "person", "brand_person", "presenter", "staff", "store_staff",
    "店长", "店员", "技师", "人物", "出镜人物",
}

_ROLE_KEYWORDS = (
    (
        ("门头", "外立面", "街景", "店外", "招牌", "入口"),
        ("storefront",),
    ),
    (
        ("前台", "接待台", "大厅", "接待"),
        ("front_desk", "lounge", "other"),
    ),
    (
        ("休息区", "等候区", "休闲区", "等候"),
        ("lounge", "front_desk", "other"),
    ),
    (
        (
            "护理", "项目房", "服务过程", "操作", "理疗床", "按摩床",
            "仪器", "床位", "服务细节",
        ),
        (
            "service_room", "service_process", "equipment", "product",
            "other",
        ),
    ),
)

_GENERIC_INTERIOR_ROLES = (
    "front_desk", "lounge", "service_room", "service_process",
    "equipment", "product", "other",
)


def _digest(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _overlaps(row: dict, start: int, end: int) -> bool:
    try:
        row_start = int(row.get("start", row.get("start_seconds", 0)))
        row_end = int(row.get("end", row.get("end_seconds", 0)))
    except (TypeError, ValueError):
        return False
    return row_start < end and row_end > start


def _segment_beats(visual_beats: list[dict], start: int, end: int) -> list[dict]:
    return [
        row for row in visual_beats
        if isinstance(row, dict) and _overlaps(row, start, end)
    ]


def _visual_summary(beats: list[dict]) -> str:
    parts = []
    for beat in beats:
        title = str(beat.get("title") or "").strip()
        visual = str(beat.get("visual") or "").strip()
        action = str(beat.get("action") or "").strip()
        text = "：".join(item for item in (title, visual) if item)
        if action:
            text = f"{text}；{action}" if text else action
        if text:
            parts.append(text)
    return "；".join(parts)[:600]


def _scene_role_analysis(summary: str) -> tuple[list[str], list[str]]:
    text = str(summary or "")
    all_roles = []
    matched_groups = []
    for keywords, group_roles in _ROLE_KEYWORDS:
        matched = [keyword for keyword in keywords if keyword in text]
        if not matched:
            continue
        group_key = str(group_roles[0])
        if group_key not in matched_groups:
            matched_groups.append(group_key)
        for role in group_roles:
            if role not in all_roles:
                all_roles.append(role)
    if not all_roles:
        all_roles = list(_GENERIC_INTERIOR_ROLES)
    return all_roles, matched_groups


def scene_roles_for_summary(summary: str) -> list[str]:
    roles, _matched_groups = _scene_role_analysis(summary)
    return roles


def _person_used(beats: list[dict], *, person_required: bool) -> bool:
    if not person_required:
        return False
    for beat in beats:
        roles = {
            str(value or "").strip().lower()
            for value in beat.get("reference_roles") or []
            if str(value or "").strip()
        }
        if roles.intersection(_PERSON_ROLES):
            return True
        visual = "；".join(
            str(beat.get(field) or "")
            for field in ("visual", "action")
        )
        if any(term in visual for term in (
            "店长", "店员", "技师", "人物", "出镜", "面对镜头",
        )) and not any(term in visual for term in (
            "不出镜", "不要人物", "无人物", "无人",
        )):
            return True
    return False


def _enabled_options(options: list[dict]) -> list[dict]:
    return sorted(
        (
            option for option in options
            if isinstance(option, dict)
            and isinstance(option.get("asset"), dict)
            and not option.get("disabled")
        ),
        key=lambda option: int((option.get("asset") or {}).get("id") or 0),
    )


def _recommended_asset_id(options: list[dict]) -> int | None:
    enabled = _enabled_options(options)
    if not enabled:
        return None
    return int((enabled[0].get("asset") or {}).get("id") or 0) or None


def _scene_score(asset: dict, allowed_roles: list[str], summary: str) -> tuple:
    role = str(asset.get("scene_role") or "other").strip()
    name = str(asset.get("name") or "").strip()
    role_score = 2 if role in allowed_roles else 0
    name_score = sum(
        1
        for keywords, _roles in _ROLE_KEYWORDS
        if any(keyword in summary and keyword in name for keyword in keywords)
    )
    # Smaller IDs win ties so recommendations are stable across refreshes.
    return role_score, name_score, -int(asset.get("id") or 0)


def build_material_arrangement(
    *,
    plan_hash: str,
    execution_segments: list[dict],
    visual_beats: list[dict],
    dialogue_segments: list[dict],
    person_required: bool,
    voice_required: bool,
    scene_required: bool,
    person_options: list[dict],
    voice_options: list[dict],
    scene_options: list[dict],
    selected_person_asset_id: int | None = None,
    selected_voice_asset_id: int | None = None,
    selected_scene_assignments: list[dict] | None = None,
) -> dict:
    """Return a public, deterministic recommendation aligned to tech clips."""

    selected_scene_by_index = {}
    for row in selected_scene_assignments or []:
        if not isinstance(row, dict):
            continue
        raw_index = row.get("segment_index") or row.get("shot_order") or ""
        if not str(raw_index).isdigit() or int(raw_index) <= 0:
            continue
        raw_asset_id = row.get("scene_asset_id")
        try:
            scene_asset_id = int(raw_asset_id or 0) or None
        except (TypeError, ValueError):
            continue
        use_scene_reference = row.get("use_scene_reference")
        if not isinstance(use_scene_reference, bool):
            use_scene_reference = scene_asset_id is not None
        selected_scene_by_index[int(raw_index)] = {
            "use_scene_reference": use_scene_reference,
            "scene_asset_id": (
                scene_asset_id if use_scene_reference else None
            ),
        }
    enabled_scenes = [option.get("asset") for option in _enabled_options(scene_options)]
    arrangement_segments = []
    for fallback_index, raw_segment in enumerate(execution_segments or [], 1):
        if not isinstance(raw_segment, dict):
            continue
        index = int(raw_segment.get("index") or fallback_index)
        start = int(raw_segment.get("start_seconds") or 0)
        end = int(raw_segment.get("end_seconds") or 0)
        beats = _segment_beats(visual_beats, start, end)
        summary = _visual_summary(beats) or str(
            raw_segment.get("visual_intent") or ""
        ).strip()[:600]
        allowed_roles, matched_scene_groups = _scene_role_analysis(summary)
        mixed_scene_conflict = len(matched_scene_groups) > 1
        ranked = sorted(
            enabled_scenes,
            key=lambda asset: _scene_score(asset, allowed_roles, summary),
            reverse=True,
        )
        if not scene_required:
            ranked = []
        recommended = int((ranked[0] if ranked else {}).get("id") or 0) or None
        selected_choice = selected_scene_by_index.get(index)
        selected = (
            selected_choice.get("scene_asset_id")
            if selected_choice else None
        )
        selected_asset = next(
            (
                asset for asset in enabled_scenes
                if int(asset.get("id") or 0) == int(selected or 0)
            ),
            None,
        )
        compatibility = (
            "mixed_scene_conflict"
            if mixed_scene_conflict
            else "recommended"
            if selected_asset
            and str(selected_asset.get("scene_role") or "other") in allowed_roles
            else "manual_override"
            if selected_asset else None
        )
        scene_warning = (
            "本段同时覆盖多个空间画面，但一个生成片段只能使用一张主场景图；"
            "系统先推荐主要场景，生成前请确认取舍。"
            if mixed_scene_conflict else ""
        )
        dialogue_ids = [
            str(row.get("segment_id") or "")
            for row in dialogue_segments
            if isinstance(row, dict)
            and _overlaps(row, start, end)
            and str(row.get("segment_id") or "")
        ]
        arrangement_segments.append({
            "segment_index": index,
            "start_seconds": start,
            "end_seconds": end,
            "duration_seconds": int(raw_segment.get("duration_seconds") or end - start),
            "dialogue_segment_ids": dialogue_ids,
            "visual_beat_ids": [
                str(beat.get("id") or beat.get("beat_id") or "")
                for beat in beats
                if str(beat.get("id") or beat.get("beat_id") or "")
            ],
            "visual_summary": summary,
            "person_usage": (
                "on_screen"
                if _person_used(beats, person_required=person_required)
                else "not_used"
            ),
            "conflicts": (
                [{
                    "code": "mixed_scene_in_one_generation_segment",
                    "message": scene_warning,
                    "scene_groups": matched_scene_groups,
                }]
                if mixed_scene_conflict else []
            ),
            "scene_assignment": {
                "required": bool(scene_required),
                "recommended_asset_id": recommended,
                "selected_asset_id": selected,
                "use_scene_reference": (
                    selected_choice.get("use_scene_reference")
                    if selected_choice else None
                ),
                "allowed_scene_roles": allowed_roles,
                "reason": (
                    "本段包含多种空间，系统按主要内容推荐一张主场景。"
                    if mixed_scene_conflict else
                    "优先匹配本段画面涉及的空间类型；没有合适标签时按可用素材稳定推荐。"
                ),
                "source": PLANNER_SOURCE,
                "compatibility": compatibility,
                "warning": scene_warning,
                "candidate_asset_ids": [
                    int(asset.get("id") or 0) for asset in ranked
                    if int(asset.get("id") or 0) > 0
                ],
            },
        })

    person_used_in = [
        row["segment_index"] for row in arrangement_segments
        if row.get("person_usage") == "on_screen"
    ]
    arrangement_core = {
        "schema_version": SCHEMA_VERSION,
        "planner_source": PLANNER_SOURCE,
        "plan_hash": str(plan_hash or ""),
        "person_recommendation": _recommended_asset_id(person_options),
        "voice_recommendation": _recommended_asset_id(voice_options),
        "segments": [
            {
                "segment_index": row["segment_index"],
                "recommended_scene_asset_id": (
                    row["scene_assignment"]["recommended_asset_id"]
                ),
                "allowed_scene_roles": row["scene_assignment"][
                    "allowed_scene_roles"
                ],
                "candidate_asset_ids": row["scene_assignment"][
                    "candidate_asset_ids"
                ],
            }
            for row in arrangement_segments
        ],
        "asset_fingerprints": [
            {
                "id": int((option.get("asset") or {}).get("id") or 0),
                "kind": str((option.get("asset") or {}).get("kind") or ""),
                "name": str((option.get("asset") or {}).get("name") or ""),
                "scene_role": str(
                    (option.get("asset") or {}).get("scene_role") or ""
                ),
                "disabled": bool(option.get("disabled")),
            }
            for option in [*person_options, *voice_options, *scene_options]
            if isinstance(option, dict) and isinstance(option.get("asset"), dict)
        ],
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "planner_source": PLANNER_SOURCE,
        "disclosure": DISCLOSURE,
        "arrangement_hash": _digest(arrangement_core),
        "person": {
            "required": bool(person_required),
            "selection_scope": "full_video_identity",
            "recommended_asset_id": _recommended_asset_id(person_options),
            "selected_asset_id": selected_person_asset_id,
            "used_in_segments": person_used_in,
            "reason": "人物按已确认画面是否需要出镜使用，不根据人物素材名称判断表现力。",
            "source": PLANNER_SOURCE,
        },
        "voice": {
            "required": bool(voice_required),
            "selection_scope": "full_video_voice_reference",
            "recommended_asset_id": _recommended_asset_id(voice_options),
            "selected_asset_id": selected_voice_asset_id,
            "used_in_segments": [
                row["segment_index"] for row in arrangement_segments
                if row.get("dialogue_segment_ids")
            ],
            "reason": "一份参考声音用于整条视频，逐段只朗读该段已确认口播。",
            "source": PLANNER_SOURCE,
        },
        "segments": arrangement_segments,
    }


def material_arrangement_ai_payload(
    base_arrangement: dict,
    *,
    scene_assets: list[dict],
) -> dict:
    assets_by_id = {
        int(asset.get("id") or 0): asset
        for asset in scene_assets
        if isinstance(asset, dict) and int(asset.get("id") or 0) > 0
    }
    return {
        "disclosure": DISCLOSURE,
        "segments": [
            {
                "segment_index": int(segment.get("segment_index") or 0),
                "visual_summary": str(
                    segment.get("visual_summary") or ""
                )[:600],
                "mixed_scene_conflict": bool(segment.get("conflicts")),
                "candidate_scenes": [
                    {
                        "id": asset_id,
                        "name": str((assets_by_id.get(asset_id) or {}).get(
                            "name"
                        ) or "")[:120],
                        "scene_role": str(
                            (assets_by_id.get(asset_id) or {}).get(
                                "scene_role"
                            ) or "other"
                        )[:64],
                    }
                    for asset_id in (
                        (segment.get("scene_assignment") or {}).get(
                            "candidate_asset_ids"
                        ) or []
                    )
                    if int(asset_id or 0) in assets_by_id
                ],
            }
            for segment in base_arrangement.get("segments") or []
            if isinstance(segment, dict)
            and (segment.get("scene_assignment") or {}).get("required")
        ],
    }


def apply_ai_material_arrangement(
    base_arrangement: dict,
    proposal: dict,
) -> dict:
    """Whitelist an untrusted model response onto system-owned timing."""

    base = json.loads(json.dumps(base_arrangement or {}, ensure_ascii=False))
    raw_rows = proposal.get("segments") if isinstance(proposal, dict) else None
    if not isinstance(raw_rows, list):
        raise ValueError("AI 素材安排缺少逐片段推荐")
    proposal_by_index = {}
    for raw in raw_rows:
        if not isinstance(raw, dict):
            raise ValueError("AI 素材安排格式无效")
        try:
            segment_index = int(raw.get("segment_index") or 0)
            asset_id = int(raw.get("recommended_scene_asset_id") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError("AI 素材安排格式无效") from exc
        if segment_index <= 0 or asset_id <= 0 or segment_index in proposal_by_index:
            raise ValueError("AI 素材安排包含重复或无效片段")
        reason = str(raw.get("reason") or "").strip()[:180]
        if not reason:
            raise ValueError("AI 素材安排缺少推荐理由")
        if any(term in reason for term in (
            "图片", "照片", "像素", "构图", "装修", "清晰度", "色彩",
            "光线", "上镜", "我看了", "我观察到",
        )):
            raise ValueError("AI 素材安排声称使用了未提供的图片理解")
        proposal_by_index[segment_index] = {
            "asset_id": asset_id,
            "reason": reason,
        }

    base_indices = {
        int(segment.get("segment_index") or 0)
        for segment in base.get("segments") or []
        if isinstance(segment, dict)
        and (segment.get("scene_assignment") or {}).get("required")
    }
    if set(proposal_by_index) != base_indices:
        raise ValueError("AI 素材安排没有完整覆盖技术片段")
    normalized_proposal = []
    for segment in base.get("segments") or []:
        segment_index = int(segment.get("segment_index") or 0)
        if not (segment.get("scene_assignment") or {}).get("required"):
            continue
        recommendation = proposal_by_index[segment_index]
        scene_assignment = segment.get("scene_assignment") or {}
        candidate_ids = {
            int(item or 0)
            for item in scene_assignment.get("candidate_asset_ids") or []
            if int(item or 0) > 0
        }
        if recommendation["asset_id"] not in candidate_ids:
            raise ValueError("AI 推荐了候选范围之外的场景")
        scene_assignment["recommended_asset_id"] = recommendation["asset_id"]
        scene_assignment["reason"] = recommendation["reason"]
        scene_assignment["source"] = "ai"
        segment["scene_assignment"] = scene_assignment
        normalized_proposal.append({
            "segment_index": segment_index,
            "recommended_scene_asset_id": recommendation["asset_id"],
            "reason": recommendation["reason"],
        })

    base_hash = str(base_arrangement.get("arrangement_hash") or "")
    base["planner_source"] = "ai"
    base["base_arrangement_hash"] = base_hash
    base["arrangement_hash"] = _digest({
        "schema_version": SCHEMA_VERSION,
        "base_arrangement_hash": base_hash,
        "proposal": normalized_proposal,
    })
    base["planner_warning"] = None
    return base
