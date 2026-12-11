"""Build the one-request video plan for regular local-life scripts."""

from __future__ import annotations

import copy


def _text(value):
    return str(value or "").strip()


def _seconds_label(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if number.is_integer():
        return str(int(number))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _timeline_prefix(row):
    start = _seconds_label(row.get("start_seconds"))
    end = _seconds_label(row.get("end_seconds"))
    if start and end:
        return f"{start}-{end}秒"
    return ""


def _derive_voice_role(dialogue_segments):
    visibility_labels = {
        "off_screen": "画外",
        "on_screen": "画内",
        "voice_over": "旁白",
    }
    descriptions = []
    for segment in dialogue_segments:
        if not isinstance(segment, dict):
            continue
        speaker = _text(segment.get("speaker_role"))
        visibility = _text(segment.get("visibility"))
        delivery = _text(segment.get("delivery"))
        details = [
            value
            for value in (
                visibility_labels.get(visibility, visibility),
                delivery,
            )
            if value
        ]
        description = speaker
        if description and details:
            description = f"{description}（{'，'.join(details)}）"
        elif details:
            description = "，".join(details)
        if description and description not in descriptions:
            descriptions.append(description)
    return "；".join(descriptions)


def _derive_beat_summary(visual_beats, field, fallback_field=None):
    rows = []
    for beat in visual_beats:
        if not isinstance(beat, dict):
            continue
        value = _text(beat.get(field))
        if not value and fallback_field:
            value = _text(beat.get(fallback_field))
        if not value:
            continue
        prefix = _timeline_prefix(beat)
        row = f"{prefix}：{value}" if prefix else value
        if row not in rows:
            rows.append(row)
    return "；".join(rows)


def _storyboard_contract(storyboard):
    """Return model-authored fields, excluding compiler-derived enrichment."""
    phrase_fields = ("phrase_id", "segment_id", "exact_text")
    shot_fields = (
        "shot_id",
        "start_seconds",
        "end_seconds",
        "purpose",
        "visual",
        "primary_action",
        "camera",
        "reference_requirement_ids",
        "visible_person_requirement_ids",
        "dialogue_phrase_ids",
        "sound_continuity",
        "transition",
    )
    return {
        "duration_seconds": storyboard.get("duration_seconds"),
        "dialogue_phrases": [
            {
                field: copy.deepcopy(row.get(field))
                for field in phrase_fields
            }
            for row in storyboard.get("dialogue_phrases") or []
            if isinstance(row, dict)
        ],
        "shots": [
            {
                field: copy.deepcopy(row.get(field))
                for field in shot_fields
            }
            for row in storyboard.get("shots") or []
            if isinstance(row, dict)
        ],
    }


def build_local_life_single_task_plan(
    *,
    plan_id,
    user_id,
    store,
    template,
    script_json,
    asset_plan,
    asset_bindings,
    assets,
    model_profile,
    compilation,
    timestamp,
    creation_run_id=None,
    preview_id=None,
    planner_source="campaign_batch",
    planner_warning=None,
    storyboard=None,
):
    """Return one 15-second plan while preserving ordered reference images."""
    if script_json.get("generation_mode") != "single_task":
        raise ValueError("当前脚本不是15秒单任务结构")
    if int(script_json.get("duration_seconds") or 0) != 15:
        raise ValueError("常规引流视频必须为15秒")
    requests = (
        compilation.get("requests")
        if isinstance(compilation.get("requests"), list)
        else []
    )
    if len(requests) != 1:
        raise ValueError("15秒常规引流必须只生成一个视频任务")
    bindings = (
        asset_bindings.get("bindings")
        if isinstance(asset_bindings.get("bindings"), list)
        else []
    )
    assets_by_id = {
        int(asset.get("id") or 0): asset
        for asset in assets
        if isinstance(asset, dict)
    }
    ordered_assets = []
    for binding in bindings:
        asset = assets_by_id.get(int(binding.get("asset_id") or 0))
        if not asset:
            raise ValueError("已确认的参考素材失效，请重新选择")
        ordered_assets.append(asset)
    person = next(
        (asset for asset in ordered_assets if asset.get("kind") == "person"),
        None,
    )
    scenes = [
        asset for asset in ordered_assets if asset.get("kind") == "scene"
    ]
    product = next(
        (asset for asset in ordered_assets if asset.get("kind") == "product"),
        None,
    )
    planned_person_strategy = _text(
        (asset_plan.get("person") or {}).get("strategy")
        if isinstance(asset_plan.get("person"), dict) else ""
    )
    if planned_person_strategy not in (
        "brand_person", "generated_character", "no_people",
    ):
        planned_person_strategy = "brand_person" if person else "no_people"
    presenter_mode = (
        "platform" if person and person.get("is_platform_asset")
        else "own" if person
        else "generated" if planned_person_strategy == "generated_character"
        else "none"
    )
    dialogue_segments = (
        script_json.get("dialogue_segments")
        if isinstance(script_json.get("dialogue_segments"), list)
        else []
    )
    explicit_storyboard = (
        storyboard if isinstance(storyboard, dict) else None
    )
    compiled_storyboard = (
        compilation.get("storyboard")
        if isinstance(compilation.get("storyboard"), dict)
        else None
    )
    if explicit_storyboard is not None and compiled_storyboard is None:
        raise ValueError("提示词编译结果缺少已确认分镜，请重新编译")
    if (
        explicit_storyboard is not None
        and compiled_storyboard is not None
        and _storyboard_contract(explicit_storyboard)
        != _storyboard_contract(compiled_storyboard)
    ):
        raise ValueError("已确认分镜与提示词编译使用的分镜不一致")
    # The compiled storyboard and request were produced as one atomic result.
    # Prefer that copy so the persisted board cannot describe a different
    # video from the prompt that is actually submitted.
    resolved_storyboard = compiled_storyboard
    visual_beats = (
        resolved_storyboard.get("visual_beats")
        if resolved_storyboard
        and isinstance(resolved_storyboard.get("visual_beats"), list)
        else script_json.get("visual_beats")
        if isinstance(script_json.get("visual_beats"), list)
        else []
    )
    if resolved_storyboard is not None:
        locked_dialogue = resolved_storyboard.get("locked_dialogue")
        if not isinstance(locked_dialogue, str) or not locked_dialogue:
            raise ValueError("最终分镜缺少锁定台词")
        dialogue = locked_dialogue
    else:
        # Compatibility plans have no independent storyboard. Even there,
        # dialogue segments—not display-only full_dialogue separators—remain
        # the most precise available source.
        dialogue = "".join(
            str(item.get("exact_text") or "")
            for item in dialogue_segments
            if isinstance(item, dict)
        )
        if not dialogue:
            raise ValueError("选中脚本缺少锁定台词")
    request = requests[0]
    request_input = (
        request.get("input")
        if isinstance(request.get("input"), dict)
        else {}
    )
    reference_ids = [
        int(binding.get("asset_id") or 0) for binding in bindings
    ]
    reference_roles = []
    for binding in bindings:
        kind = _text(binding.get("kind"))
        if kind and kind not in reference_roles:
            reference_roles.append(kind)
    shot = {
        "id": 1,
        "order": 1,
        "duration": 15,
        "dialogue": dialogue,
        "shot_type": "15秒单任务内部连续切镜",
        "character_action": _derive_beat_summary(
            visual_beats,
            "primary_action",
            "visual",
        ),
        "prompt": _text(request_input.get("prompt")),
        "negative_prompt": _text(request_input.get("negative_prompt")),
        "prompt_compiler": compilation.get("adapter"),
        "voice_role": _derive_voice_role(dialogue_segments),
        "visual": _derive_beat_summary(visual_beats, "visual"),
        "reference_roles": reference_roles,
        "reference_assets": reference_ids,
        "reference_map": list(compilation.get("reference_map") or []),
        "reference_binding_mode": "ordered",
        "person_strategy": planned_person_strategy,
        "scene_strategy": "store_reference" if scenes else "none",
        "product_requirement": "required" if product else "unused",
        "source_policy": "generated_with_references",
    }
    unit_price = model_profile.get("unit_price_720p")
    try:
        estimated_cost = round(15 * float(unit_price), 2)
    except (TypeError, ValueError):
        estimated_cost = 0.0
    return {
        "id": int(plan_id),
        "user_id": int(user_id),
        "store_id": store["id"],
        "template_id": template["id"],
        "template_version": template.get("version", 1),
        "creation_run_id": creation_run_id,
        "ad_preview_id": preview_id,
        "presenter_mode": presenter_mode,
        "person_asset_id": person.get("id") if person else None,
        "scene_asset_id": scenes[0].get("id") if scenes else None,
        "scene_asset_ids": [asset.get("id") for asset in scenes],
        "product_asset_id": product.get("id") if product else None,
        "title": (
            _text((script_json.get("creative") or {}).get("title"))
            or _text(script_json.get("title"))
            or "门店团购引流视频"
        ),
        "script_text": dialogue,
        "aspect_ratio": "9:16",
        "target_duration": 15,
        "generation_mode": "single_task",
        "postprocess_mode": "provider_passthrough",
        "shots": [shot],
        "model_profile_json": model_profile,
        "planner_source": planner_source,
        "planner_warning": planner_warning,
        "estimated_cost": estimated_cost,
        "status": "draft",
        "creative_json": script_json,
        "asset_plan": asset_plan,
        "asset_bindings": asset_bindings,
        "material_selection": None,
        "prompt_compilation": compilation,
        "storyboard": copy.deepcopy(resolved_storyboard),
        "storyboard_version": (
            resolved_storyboard.get("storyboard_version")
            if resolved_storyboard else None
        ),
        "prompt_version": (
            f"{compilation.get('adapter')}/v6"
            if resolved_storyboard else
            f"{compilation.get('adapter')}/v3"
        ),
        "scene_fidelity_mode": "generative_reference",
        "edit_plan": None,
        "edit_plan_version": None,
        "created_at": timestamp,
    }
