"""Role-scoped face and voice reference contracts for CreationRun."""

from __future__ import annotations

import re

from services.script_reference_audio_service import normalize_reference_audio


MAX_SPEAKING_ROLES = 2

_STAFF_TERMS = ("店员", "店长", "老板", "技师", "服务师", "产康师", "美容师")
_CUSTOMER_TERMS = ("顾客", "客人", "用户", "宝妈", "妈妈", "体验者")
_VOICE_OVER_TERMS = ("画外音", "旁白", "旁白音", "voice_over", "voiceover")


def _text(value):
    return str(value or "").strip()


def _slug(value, fallback):
    value = re.sub(r"[^a-z0-9_-]+", "-", _text(value).lower()).strip("-")
    return value or fallback


def _role_bucket(label, fallback_index):
    lowered = label.lower()
    if any(term in lowered for term in _CUSTOMER_TERMS):
        return "customer", label or "顾客"
    if any(term in lowered for term in _STAFF_TERMS):
        return "staff", label or "店员 / 店长"
    if any(term in lowered for term in _VOICE_OVER_TERMS):
        return "staff", "店员 / 店长"
    return _slug(label, f"role-{fallback_index}"), label or f"角色 {fallback_index}"


def role_specs_for_dialogue(dialogue_segments):
    """Return at most two stable role specs from locked dialogue segments."""
    specs = []
    by_id = {}
    rows = dialogue_segments if isinstance(dialogue_segments, list) else []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            continue
        speaker_role = _text(row.get("speaker_role")) or "画外音"
        role_id, role_label = _role_bucket(speaker_role, index)
        spec = by_id.get(role_id)
        if spec is None:
            spec = {
                "role_id": role_id,
                "role_label": role_label,
                "speaker_roles": [],
                "dialogue_segment_ids": [],
                "visible_on_screen": False,
            }
            specs.append(spec)
            by_id[role_id] = spec
        if speaker_role not in spec["speaker_roles"]:
            spec["speaker_roles"].append(speaker_role)
        segment_id = _text(row.get("segment_id")) or f"dialogue_{index}"
        if segment_id not in spec["dialogue_segment_ids"]:
            spec["dialogue_segment_ids"].append(segment_id)
        if _text(row.get("visibility")) == "on_screen":
            spec["visible_on_screen"] = True
    if not specs:
        specs.append({
            "role_id": "staff",
            "role_label": "店员 / 店长",
            "speaker_roles": ["画外音"],
            "dialogue_segment_ids": [],
            "visible_on_screen": False,
        })
    specs.sort(key=lambda item: (
        0 if item["role_id"] == "staff"
        else 1 if item["role_id"] == "customer"
        else 2
    ))
    return specs[:MAX_SPEAKING_ROLES]


def normalize_role_reference_drafts(value, *, role_specs, allowed_person_asset_ids):
    """Validate request data without persisting files or exposing raw audio."""
    source = value if isinstance(value, dict) else {}
    rows = source.get("roles") if isinstance(source.get("roles"), list) else []
    if len(rows) > MAX_SPEAKING_ROLES:
        raise ValueError("当前最多支持两个说话角色")
    expected = {
        _text(spec.get("role_id")): spec
        for spec in role_specs
        if isinstance(spec, dict) and _text(spec.get("role_id"))
    }
    provided = {}
    for raw in rows:
        if not isinstance(raw, dict):
            raise ValueError("角色参考格式无效")
        role_id = _text(raw.get("role_id"))
        if role_id not in expected:
            raise ValueError("角色参考与当前脚本不一致")
        if role_id in provided:
            raise ValueError("同一角色不能重复绑定")
        provided[role_id] = raw

    allowed_people = {
        int(item) for item in allowed_person_asset_ids
        if str(item or "").isdigit() and int(item) > 0
    }
    result = []
    used_people = set()
    for spec in role_specs[:MAX_SPEAKING_ROLES]:
        role_id = _text(spec.get("role_id"))
        raw = provided.get(role_id, {})
        try:
            person_asset_id = int(raw.get("person_asset_id") or 0) or None
        except (TypeError, ValueError) as exc:
            raise ValueError("角色人物素材无效") from exc
        if person_asset_id is not None:
            if person_asset_id not in allowed_people:
                raise ValueError("角色人物没有在本次素材中确认")
            if person_asset_id in used_people:
                raise ValueError("同一张人物照不能同时代表两个角色")
            used_people.add(person_asset_id)
        raw_voice = raw.get("voice_reference")
        normalized_voice = None
        if isinstance(raw_voice, dict) and (
            raw_voice.get("data_url") or raw_voice.get("audio_data")
        ):
            if raw_voice.get("consent_confirmed") is not True:
                raise ValueError("请先确认已获得声音本人的使用授权")
            normalized_voice = normalize_reference_audio(raw_voice)
            if normalized_voice:
                normalized_voice.update({
                    "consent_confirmed": True,
                    "consent_version": "voice-reference-consent-v1",
                })
        elif isinstance(raw_voice, dict) and (
            raw_voice.get("voice_asset_id")
            or (
                raw_voice.get("id")
                and raw_voice.get("asset_type") == "voice_asset"
            )
        ):
            try:
                voice_asset_id = int(
                    raw_voice.get("voice_asset_id")
                    or raw_voice.get("id")
                    or 0
                )
            except (TypeError, ValueError) as exc:
                raise ValueError("声音素材标识无效") from exc
            if voice_asset_id <= 0:
                raise ValueError("声音素材标识无效")
            normalized_voice = {"voice_asset_id": voice_asset_id}
        elif isinstance(raw_voice, dict) and raw_voice.get("id"):
            try:
                existing_id = int(raw_voice.get("id") or 0)
            except (TypeError, ValueError) as exc:
                raise ValueError("参考音频标识无效") from exc
            if existing_id <= 0:
                raise ValueError("参考音频标识无效")
            normalized_voice = {"existing_id": existing_id}
        result.append({
            "role_id": role_id,
            "role_label": _text(spec.get("role_label")) or role_id,
            "speaker_roles": list(spec.get("speaker_roles") or []),
            "dialogue_segment_ids": list(
                spec.get("dialogue_segment_ids") or []
            ),
            "visible_on_screen": bool(spec.get("visible_on_screen")),
            "person_asset_id": person_asset_id,
            "person_mode": "reference" if person_asset_id else "generated",
            "voice_mode": "reference" if normalized_voice else "generated",
            "voice_reference": normalized_voice,
        })
    return {
        "version": 1,
        "roles": result,
    }
