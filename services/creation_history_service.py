"""Pure presentation builder for the seven merchant-facing creation steps.

The orchestration record contains internal state that must never be copied into
the public history panel.  This module accepts already-resolved records from
``server.py`` and returns a small, explicitly whitelisted view.  It does not
read the database, mutate a run, or expose provider prompts and identifiers.
"""

from __future__ import annotations


_MASSAGE_SCRIPT_PACKS = {
    "massage_c_end_v1",
    "massage_c_end_v2",
}


def _as_dict(value):
    return value if isinstance(value, dict) else {}


def _as_list(value):
    return value if isinstance(value, list) else []


def _text(value, fallback="—", limit=280):
    text = " ".join(str(value or "").split()).strip()
    if not text:
        return fallback
    if len(text) <= limit:
        return text
    return f"{text[:max(1, limit - 1)].rstrip()}…"


def _item(label, value, *, fallback="—", limit=280):
    return {
        "label": str(label),
        "value": _text(value, fallback=fallback, limit=limit),
    }


def _integer(value, fallback=-1):
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _script_summary(script):
    script = _as_dict(script)
    script_json = _as_dict(script.get("script_json"))
    delivery = _as_dict(script_json.get("delivery_v2"))
    creative = _as_dict(script_json.get("creative"))
    direction = _as_dict(script_json.get("direction"))
    strategy = _as_dict(script_json.get("strategy"))
    return {
        "direction": (
            delivery.get("direction_label")
            or script.get("direction_type")
            or direction.get("name")
            or "脚本方向"
        ),
        "title": (
            delivery.get("title")
            or script.get("title")
            or creative.get("title")
            or "未命名脚本"
        ),
        "hook": (
            delivery.get("opening_hook")
            or script.get("first_hook")
            or creative.get("visual_hook")
            or ""
        ),
        "selling_point": (
            delivery.get("core_selling_point")
            or script.get("core_selling_point")
            or strategy.get("single_minded_proposition")
            or ""
        ),
    }


def _stage_index_zero_based(run, *, scripts, job):
    """Return the furthest visible stage without changing orchestration state."""
    status = str(run.get("status") or "").strip().lower()
    retryable = str(run.get("retryable_stage") or "").strip().lower()
    stage_by_status = {
        "created": 0,
        "validating": 0,
        "parsing_brief": 0,
        "generating_scripts": 1,
        "selecting_script": 2,
        "scripts_ready": 2,
        "resolving_assets": 3,
        "awaiting_materials": 3,
        "planning_video": 3,
        "awaiting_confirmation": 4,
        "submitting": 4,
        "submitted": 4,
        "generating_media": 4,
        "editing": 5,
        "validating_output": 6,
        "success": 6,
    }
    if status in stage_by_status:
        return stage_by_status[status]

    if status == "failed":
        retryable_text = f"{retryable} {run.get('error_code') or ''}".lower()
        if any(token in retryable_text for token in ("output", "quality", "validate")):
            return 6
        if any(token in retryable_text for token in ("edit", "compos", "render")):
            return 5
        if any(token in retryable_text for token in ("video", "job", "shot", "media")):
            return 4
        if any(token in retryable_text for token in ("asset", "material", "scene", "plan")):
            return 3
        if any(token in retryable_text for token in ("select", "preview")):
            return 2
        if any(token in retryable_text for token in ("script", "idea", "brief")):
            return 1

    job = _as_dict(job)
    if job:
        job_status = str(job.get("status") or "").lower()
        if job.get("result_video_url") or job_status == "success":
            return 6
        if job_status == "composing":
            return 5
        return 4
    if run.get("video_plan_id") or _as_dict(
        run.get("material_selection_snapshot")
    ):
        return 3
    if run.get("selection_confirmed") or run.get("selected_script_index") is not None:
        return 2
    if scripts or run.get("idea_record_id") or run.get("script_batch_id"):
        return 1
    return 0


def _referenced_scene_names(run, assets):
    material = _as_dict(run.get("material_selection_snapshot"))
    asset_ids = []
    for key in ("person_asset_id", "scene_asset_id", "product_asset_id"):
        asset_id = _integer(material.get(key), 0)
        if asset_id:
            asset_ids.append(asset_id)
    for assignment in _as_list(material.get("shot_scene_assignments")):
        asset_id = _integer(_as_dict(assignment).get("scene_asset_id"), 0)
        if asset_id:
            asset_ids.append(asset_id)
    bindings = _as_dict(run.get("asset_bindings_snapshot"))
    for binding in _as_list(bindings.get("bindings")):
        asset_id = _integer(_as_dict(binding).get("asset_id"), 0)
        if asset_id:
            asset_ids.append(asset_id)

    asset_by_id = {
        _integer(asset.get("id"), 0): asset
        for asset in assets
        if isinstance(asset, dict) and _integer(asset.get("id"), 0)
    }
    names = []
    for asset_id in dict.fromkeys(asset_ids):
        asset = _as_dict(asset_by_id.get(asset_id))
        if asset.get("kind") != "scene":
            continue
        names.append(str(asset.get("name") or f"素材 {asset_id}"))
    return names


def build_creation_history(
    run,
    *,
    store=None,
    scripts=None,
    plan=None,
    assets=None,
    job=None,
):
    """Return a 1-based stage index and seven safe, read-only step details."""
    run = _as_dict(run)
    store = _as_dict(store)
    scripts = _as_list(scripts)
    plan = _as_dict(plan)
    assets = _as_list(assets)
    job = _as_dict(job)
    status = str(run.get("status") or "")
    template_gallery = run.get("source_type") == "template_gallery"
    single_task = (
        str(plan.get("generation_mode") or "") == "single_task"
        or run.get("script_pack_type") == "massage_c_end_v2"
        or template_gallery
    )

    locked_store = _as_dict(_as_dict(run.get("locked_facts_snapshot")).get("store"))
    store_name = locked_store.get("name") or store.get("name") or "当前门店"
    city = locked_store.get("city") or store.get("city")
    content_mode_label = {
        "boss_talk": "真实门店纪实 / 老板视角",
        "ai_micro_story": "AI 轻剧情",
    }.get(str(run.get("content_mode") or ""), "按门店资料自动判断")
    brief_items = [
        _item("门店", store_name),
        _item("城市", city, fallback="未单独填写"),
        _item(
            "门店介绍",
            run.get("store_brief"),
            fallback="沿用已保存门店资料",
        ),
        _item(
            "团购信息",
            run.get("offer_brief"),
            fallback="未填写具体团购，本批脚本不会编价格或福利",
        ),
        _item("视频表达", content_mode_label),
    ]

    script_rows = [_script_summary(script) for script in scripts]
    strategy_meta = _as_dict(
        run.get("generation_strategy") or run.get("script_skill")
    )
    strategy_label = strategy_meta.get("name") or (
        "套餐驱动本地生活引流脚本"
        if run.get("script_pack_type") in _MASSAGE_SCRIPT_PACKS
        else "实体门店广告脚本"
    )
    if strategy_meta.get("version"):
        strategy_label = (
            f"{strategy_label} · {strategy_meta['version']}"
        )
    generated_items = [
        _item("生成规则", strategy_label),
        _item(
            "生成数量",
            f"{len(script_rows)} 条" if script_rows else "正在生成 3 条",
        ),
    ]
    generated_items.extend(
        _item(f"脚本 {index}", f"{row['direction']}｜{row['title']}")
        for index, row in enumerate(script_rows, 1)
    )

    selected_index = _integer(run.get("selected_script_index"))
    selection_confirmed = bool(run.get("selection_confirmed"))
    selected = (
        script_rows[selected_index]
        if selection_confirmed and 0 <= selected_index < len(script_rows)
        else None
    )
    recommended = (
        script_rows[selected_index]
        if not selection_confirmed and 0 <= selected_index < len(script_rows)
        else None
    )
    if selected:
        selection_value = f"第 {selected_index + 1} 条 · {selected['direction']}"
    elif recommended:
        selection_value = (
            f"AI 建议第 {selected_index + 1} 条 · "
            f"{recommended['direction']}，等待你确认"
        )
    else:
        selection_value = "尚未选择，当前停在候选选择"
    selection_items = [_item("选择结果", selection_value)]
    if selected:
        selection_items.extend([
            _item("脚本标题", selected["title"]),
            _item("开头钩子", selected["hook"], fallback="按完整台词开场"),
            _item(
                "核心卖点",
                selected["selling_point"],
                fallback="按已锁定门店事实表达",
            ),
        ])

    material = (
        _as_dict(run.get("asset_bindings_snapshot"))
        or _as_dict(run.get("material_selection_snapshot"))
    )
    scene_names = _referenced_scene_names(run, assets)
    person_mode = {
        "none": "不要求真人出镜，使用门店实景与画外音",
        "own": "已授权商家本人",
        "platform": "平台已授权人物",
        "generated": "原创 AI 剧情人物",
    }.get(str(run.get("presenter_mode") or ""), "按脚本素材要求处理")
    required_action = _as_dict(run.get("required_action"))
    material_items = [
        _item("出镜方式", person_mode),
        _item(
            "门店场景",
            "、".join(scene_names),
            fallback=required_action.get("message") or "尚未完成门店素材匹配",
        ),
    ]
    policy_labels = {
        "exact_store_photo": "严格使用真实门店照片",
        "generated_with_references": "参考门店/人物素材生成",
        "generated_world": "AI 生成题材场景",
    }
    source_policies = []
    for row in _as_list(run.get("source_policy_by_shot")):
        row = _as_dict(row)
        order = row.get("shot_order")
        policy = str(row.get("source_policy") or "")
        source_policies.append(
            f"镜头{order}：{policy_labels.get(policy, policy or '待确定')}"
        )
    if source_policies:
        material_items.append(_item("逐镜使用", "；".join(source_policies)))

    shot_jobs = _as_list(job.get("shot_jobs"))
    plan_shots = _as_list(plan.get("shots"))
    video_items = [
        _item(
            "视频任务",
            (
                f"任务 #{job.get('id')} · {job.get('status')}"
                if job else "尚未提交视频生成"
            ),
        ),
        _item(
            "镜头数量",
            (
                f"{len(shot_jobs)} 个"
                if shot_jobs else
                f"{len(plan_shots)} 个"
                if plan else "尚未生成视频计划"
            ),
        ),
    ]
    for row in shot_jobs:
        row = _as_dict(row)
        video_items.append(
            _item(
                f"镜头 {row.get('order') or '?'}",
                row.get("status") or "等待生成",
            )
        )

    edit_plan = _as_dict(plan.get("edit_plan"))
    transition = _as_dict(edit_plan.get("transition"))
    audio = _as_dict(edit_plan.get("audio"))
    cta = _as_dict(edit_plan.get("cta"))
    caption_count = sum(
        len(_as_list(_as_dict(row).get("caption_cues")))
        for row in _as_list(edit_plan.get("shots"))
    )
    if single_task:
        visual_beats = _as_list(
            _as_dict(plan.get("creative_json")).get("visual_beats")
        )
        edit_items = [
            _item("生成方式", "Seedance 15 秒单任务"),
            _item(
                "内部画面节拍",
                f"{len(visual_beats)} 个" if visual_beats else "按已选脚本执行",
            ),
            _item("字幕", "关闭"),
            _item("背景音乐", "关闭"),
            _item("后期拼接", "不拆镜、不拼接"),
        ]
    else:
        edit_items = [
            _item(
                "剪辑计划",
                run.get("edit_plan_version"),
                fallback="视频计划完成后自动建立",
            ),
            _item(
                "字幕",
                (
                    f"{caption_count} 段卡点字幕"
                    if caption_count else "尚未生成字幕计划"
                ),
            ),
            _item(
                "转场",
                transition.get("type"),
                fallback="尚未生成转场计划",
            ),
            _item(
                "背景音乐",
                audio.get("music_mood") or audio.get("bgm_track_id"),
                fallback="按脚本 BGM 建议自动匹配",
            ),
            _item(
                "结尾引导",
                cta.get("text"),
                fallback="按脚本通用团购引导处理",
            ),
        ]

    job_status = str(job.get("status") or "")
    completed = bool(
        job.get("result_video_url")
        or status == "success"
        or job_status == "success"
    )
    delivery_items = [
        _item(
            "当前结果",
            (
                "成片已完成"
                if completed else
                "本次生成未完成，可按页面提示重试"
                if status == "failed" else
                "等待视频生成与最终检查"
            ),
        ),
        _item(
            "质量检查",
            "已通过并可交付" if completed else "尚未完成最终检查",
        ),
    ]

    if template_gallery and selected:
        selection_summary = f"唯一单稿已确认：{selected['title']}。"
    elif template_gallery:
        selection_summary = "唯一单稿已保留，等待核对后继续成片。"
    elif selected:
        selection_summary = (
            f"本次选择了第 {selected_index + 1} 条：{selected['title']}。"
        )
    elif recommended:
        selection_summary = (
            f"AI 建议第 {selected_index + 1} 条，仍等待你自己确认。"
        )
    else:
        selection_summary = "候选脚本已保留，等待选择一条继续成片。"

    definitions = [
        (
            "brief",
            "理解门店需求",
            f"已锁定 {city or '同城'} · {store_name} 的本次创作资料。",
            brief_items,
        ),
        (
            "scripts",
            "生成模板单稿" if template_gallery else "生成 3 条脚本",
            (
                "已按锁定事实和固定结构生成唯一单稿。"
                if template_gallery and script_rows else
                "正在编译模板唯一单稿。"
                if template_gallery else
                f"已生成 {len(script_rows)} 条不同方向脚本。"
                if script_rows else "正在根据本次套餐生成三个不同方向。"
            ),
            generated_items,
        ),
        (
            "selection",
            "确认唯一单稿" if template_gallery else "选择一条脚本",
            selection_summary,
            selection_items,
        ),
        (
            "materials",
            "选择真实门店素材" if single_task else "匹配真实门店素材",
            (
                "已保存本次脚本需要的人物与场景素材。"
                if single_task and material else
                "已保存本次逐镜素材匹配结果。"
                if material else
                required_action.get("message")
                or "尚未开始匹配本次门店素材。"
            ),
            material_items,
        ),
        (
            "video",
            "生成视频画面",
            (
                "一个 15 秒视频任务正在生成完整成片。"
                if single_task and job else
                f"视频任务正在处理 {len(shot_jobs)} 个镜头。"
                if job else "尚未提交视频画面生成。"
            ),
            video_items,
        ),
        (
            "editing",
            "生成 15 秒成片" if single_task else "自动剪辑成片",
            (
                "人物互动、环境和服务细节在同一个生成任务内完成，不再后期拼接。"
                if single_task else
                "已建立字幕、转场、BGM 与结尾引导的自动剪辑计划。"
                if edit_plan else "视频画面完成后自动进入剪辑。"
            ),
            edit_items,
        ),
        (
            "delivery",
            "检查并交付",
            (
                "成片已通过检查，可以查看或下载。"
                if completed else
                "生成完成后进行最终检查并交付。"
                if single_task else
                "剪辑完成后进行最终检查并交付。"
            ),
            delivery_items,
        ),
    ]

    current_step = _stage_index_zero_based(
        run,
        scripts=scripts,
        job=job,
    ) + 1
    step_details = [
        {
            "index": index,
            "key": key,
            "title": title,
            "summary": summary,
            "items": items,
            "available": index <= current_step,
            "is_current": index == current_step,
        }
        for index, (key, title, summary, items) in enumerate(definitions, 1)
    ]
    return {
        "stage_index": current_step,
        "step_details": step_details,
    }
