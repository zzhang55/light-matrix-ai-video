"""Script-aware material planning for the single official video pipeline.

The creative stage intentionally works with semantic roles instead of concrete
asset ids.  After a script exists, this module recommends how people, scenes,
and products should be produced and validates the user's explicit binding
before a video plan is created.
"""

from __future__ import annotations

import json


PERSON_STRATEGIES = {"brand_person", "generated_character", "no_people"}
SCENE_STRATEGIES = {"store_reference", "generated_world", "studio", "none"}
PRODUCT_REQUIREMENTS = {"required", "recommended", "unused"}
SOURCE_POLICIES = {
    "generated_with_references",
    "exact_store_photo",
    "generated_world",
}


def _text(value):
    return str(value or "").strip()


def _asset_names(value):
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        name = _text(item).lower()
        if name in ("person", "scene", "product") and name not in result:
            result.append(name)
    return result


def _contains_any(text, terms):
    return any(term in text for term in terms)


def _native_campaign_asset_plan(script_json, shots):
    content_mode = _text(script_json.get("content_mode")).lower()
    if content_mode not in ("boss_talk", "ai_micro_story"):
        return None
    if (
        _text(script_json.get("generation_mode")).lower() == "single_task"
        and isinstance(script_json.get("asset_requirements"), dict)
    ):
        raw_requirements = (
            script_json["asset_requirements"].get("requirements")
            if isinstance(
                script_json["asset_requirements"].get("requirements"),
                list,
            )
            else []
        )
        requirements = []
        required_roles = []
        for index, raw in enumerate(raw_requirements, 1):
            if not isinstance(raw, dict):
                continue
            allowed = _asset_names(raw.get("allowed_asset_kinds"))
            if not allowed:
                continue
            requirement_id = (
                _text(raw.get("requirement_id"))
                or f"reference_{index}"
            )
            requirement = {
                "requirement_id": requirement_id,
                "label": _text(raw.get("label")) or f"参考素材 {index}",
                "purpose": _text(raw.get("purpose")),
                "allowed_asset_kinds": allowed,
                "count": max(1, int(raw.get("count") or 1)),
                "required": raw.get("required") is not False,
                "used_by_visual_beats": [
                    _text(item)
                    for item in (
                        raw.get("used_by_visual_beats")
                        if isinstance(
                            raw.get("used_by_visual_beats"),
                            list,
                        )
                        else []
                    )
                    if _text(item)
                ],
                "evidence_asset_ids": [
                    int(item)
                    for item in (
                        raw.get("evidence_asset_ids")
                        if isinstance(
                            raw.get("evidence_asset_ids"),
                            list,
                        )
                        else []
                    )
                    if str(item or "").isdigit() and int(item) > 0
                ],
            }
            requirements.append(requirement)
            if requirement["required"]:
                for kind in allowed:
                    if kind not in required_roles:
                        required_roles.append(kind)

        person_required = any(
            item["required"]
            and "person" in item["allowed_asset_kinds"]
            for item in requirements
        )
        scene_required = any(
            item["required"]
            and "scene" in item["allowed_asset_kinds"]
            for item in requirements
        )
        product_required = any(
            item["required"]
            and "product" in item["allowed_asset_kinds"]
            for item in requirements
        )
        generated_character = (
            not person_required
            and _text(script_json.get("presenter_mode")).lower() == "generated"
        )
        person_strategy = (
            "brand_person" if person_required
            else "generated_character" if generated_character
            else "no_people"
        )
        row = {
            "shot_order": 1,
            "required_roles": required_roles,
            "reference_roles": list(required_roles),
            "person_strategy": person_strategy,
            "scene_strategy": (
                "store_reference" if scene_required else "none"
            ),
            "product_requirement": (
                "required" if product_required else "unused"
            ),
            "source_policy": "generated_with_references",
            "reason": "一个15秒任务按有序素材位使用全部已确认参考图。",
        }
        result = {
            "version": 4,
            "generation_mode": "single_task",
            "requirements": requirements,
            "selection_guidance": _text(
                script_json["asset_requirements"].get(
                    "selection_guidance"
                )
            ),
            "person": {
                "level": (
                    "required" if person_required
                    else "generated" if generated_character
                    else "unused"
                ),
                "requirement": (
                    "required" if person_required else "unused"
                ),
                "strategy": person_strategy,
                "reason": (
                    "脚本含有画内店员互动。"
                    if person_required else
                    "脚本需要人物状态画面，使用 AI 生成的虚构人物并保持连续。"
                    if generated_character else
                    "脚本不要求人物参考图。"
                ),
                "strategy_locked": False,
            },
            "scene": {
                "level": "required" if scene_required else "unused",
                "requirement": (
                    "required" if scene_required else "unused"
                ),
                "strategy": (
                    "store_reference" if scene_required else "none"
                ),
                "reason": (
                    "脚本需要真实门店环境或服务细节。"
                    if scene_required else
                    "脚本不要求门店场景图。"
                ),
            },
            "product": {
                "level": "required" if product_required else "unused",
                "requirement": (
                    "required" if product_required else "unused"
                ),
                "reason": (
                    "脚本需要真实产品或仪器参考。"
                    if product_required else
                    "脚本不要求产品参考图。"
                ),
            },
            "warnings": [],
            "per_shot_requirements": [row],
            "shot_asset_roles": [{
                "shot_order": 1,
                "use_person_reference": person_required,
                "use_scene_reference": scene_required,
                "use_product_reference": product_required,
                "source_policy": "generated_with_references",
                "reason": "按素材位的稳定顺序提交全部参考图。",
            }],
        }
        result["shots"] = json.loads(
            json.dumps(result["per_shot_requirements"], ensure_ascii=False)
        )
        return result

    if content_mode == "boss_talk":
        fixed_presenter = _text(
            script_json.get("presenter_mode")
        ).lower() in ("platform", "own")
        explicit_brand_staff = any(
            _text(shot.get("person_reference_policy")) == "brand_staff"
            for shot in shots
            if isinstance(shot, dict)
        )
        needs_brand_person = fixed_presenter or explicit_brand_staff
        person = {
            "level": "required" if needs_brand_person else "unused",
            "requirement": "required" if needs_brand_person else "unused",
            "strategy": "brand_person" if needs_brand_person else "no_people",
            "reason": (
                "店员只在服务段使用已授权人物；顾客痛点段不使用店员参考图。"
                if explicit_brand_staff else
                "口播已绑定授权人物，出镜段保持同一人物。"
                if fixed_presenter else
                "本条使用连续画外音，由门店空间和服务细节承接，不强制人物出镜。"
            ),
            "strategy_locked": needs_brand_person,
        }
        scene = {
            "level": "required",
            "requirement": "required",
            "strategy": "store_reference",
            "reason": "老板镜头和环境证据镜头都需要当前门店的真实空间。",
        }
        rows = []
        for index, shot in enumerate(shots, 1):
            order = int(shot.get("order") or index)
            person_policy = _text(shot.get("person_reference_policy"))
            if person_policy == "anonymous_customer":
                shot_person_strategy = "generated_character"
                roles = ["scene"]
                policy = "generated_with_references"
                reason = (
                    "本镜只使用不露脸的匿名顾客承接痛点，不发送店员参考图。"
                )
            elif person_policy == "brand_staff":
                shot_person_strategy = "brand_person"
                roles = ["person", "scene"]
                policy = "generated_with_references"
                reason = (
                    "本镜才使用已授权店员人物和真实门店参考，店员只扮演服务人员。"
                )
            elif person_policy == "no_people":
                shot_person_strategy = "no_people"
                roles = ["scene"]
                policy = "generated_with_references"
                reason = "本镜使用门店空间与物品承接画外音，不出现人物。"
            else:
                is_evidence = (index == 2) or not fixed_presenter
                roles = (
                    ["person", "scene"]
                    if fixed_presenter and not is_evidence else ["scene"]
                )
                policy = (
                    "exact_store_photo"
                    if is_evidence else "generated_with_references"
                )
                shot_person_strategy = (
                    "brand_person"
                    if fixed_presenter and not is_evidence else "no_people"
                )
                reason = (
                    "本镜使用商家原始门店图承接口播并保持空间真实。"
                    if is_evidence else
                    "本镜使用已授权老板人物和真实门店参考生成动态画面。"
                )
            rows.append({
                "shot_order": order,
                "required_roles": roles,
                "reference_roles": list(roles),
                "person_strategy": shot_person_strategy,
                "scene_strategy": "store_reference",
                "product_requirement": "unused",
                "source_policy": policy,
                "reason": reason,
            })
    else:
        person = {
            "level": "unused",
            "requirement": "unused",
            "strategy": "generated_character",
            "reason": "微剧情使用原创 AI 角色，不绑定老板或任何真人身份。",
            "warning": "AI 生成人物跨镜头一致性弱于固定人物参考图。",
            "strategy_locked": True,
        }
        scene = {
            "level": "unused",
            "requirement": "unused",
            "strategy": "generated_world",
            "reason": "微剧情使用原创题材世界，不发送门店照片。",
        }
        rows = [
            {
                "shot_order": int(shot.get("order") or index),
                "required_roles": [],
                "reference_roles": [],
                "person_strategy": "generated_character",
                "scene_strategy": "generated_world",
                "product_requirement": "unused",
                "source_policy": "generated_world",
                "reason": "本镜由同一原创 AI 角色和题材世界推进，不发送真人或门店参考图。",
            }
            for index, shot in enumerate(shots, 1)
        ]

    product = {
        "level": "unused",
        "requirement": "unused",
        "reason": "团购项目、价格和福利由锁定事实后期叠加，不发送产品参考图。",
    }
    warnings = [person["warning"]] if person.get("warning") else []
    result = {
        "version": 3,
        "content_mode": content_mode,
        "person": person,
        "scene": scene,
        "product": product,
        "warnings": warnings,
        "per_shot_requirements": rows,
        "shot_asset_roles": [
            {
                "shot_order": row["shot_order"],
                "use_person_reference": "person" in row["required_roles"],
                "use_scene_reference": "scene" in row["required_roles"],
                "use_product_reference": False,
                "source_policy": row["source_policy"],
                "reason": "仅发送本镜执行策略明确需要的参考素材。",
            }
            for row in rows
        ],
    }
    result["shots"] = json.loads(json.dumps(rows, ensure_ascii=False))
    return result


def build_asset_plan(
    script_json,
    *,
    selected_idea=None,
    video_goal="project_ad",
    ad_kind="project",
    creation_mode="standard",
    presenter_preference="auto",
):
    """Create a deterministic, reviewable material recommendation.

    The text model may shape the script and its ``required_assets`` fields, but
    the final contract is normalized locally so the video pipeline never has to
    guess what a missing asset id means.
    """
    script_json = script_json if isinstance(script_json, dict) else {}
    selected_idea = selected_idea if isinstance(selected_idea, dict) else {}
    shots = script_json.get("shots") if isinstance(script_json.get("shots"), list) else []
    preference = _text(presenter_preference).lower() or "auto"
    if preference not in ("auto", "platform", "own", "none"):
        preference = "auto"

    idea_assets = _asset_names(selected_idea.get("required_assets"))
    shot_assets = [_asset_names(shot.get("required_assets")) for shot in shots]
    native_plan = _native_campaign_asset_plan(script_json, shots)
    if native_plan is not None:
        return native_plan
    flattened = {name for values in shot_assets for name in values}
    required_assets = set(idea_assets) | flattened
    is_creative = (
        _text(creation_mode).lower() == "creative"
        or _text((script_json.get("execution_plan") or {}).get("creation_mode")).lower() == "creative"
        or bool(selected_idea.get("creative_module_ids"))
    )
    corpus = json.dumps(
        {
            "idea": selected_idea,
            "creative": script_json.get("creative"),
            "execution_plan": script_json.get("execution_plan"),
            "shots": shots,
        },
        ensure_ascii=False,
    ).lower()
    generated_world_terms = (
        "历史", "战争", "古装", "校园", "法庭", "神话", "名画", "蒙娜丽莎",
        "雕像", "手稿", "象征", "宫廷", "战场", "画中", "博物馆",
    )
    store_reference_terms = (
        "门店", "到店", "实拍", "纪实", "幕后", "流程", "装修", "环境",
        "接待区", "服务区", "护理床", "探店",
    )
    studio_terms = ("产品微距", "静物", "棚拍", "台面", "包装特写", "材质特写")

    if video_goal == "ip_building":
        person_strategy = "brand_person"
    elif preference == "none":
        person_strategy = "no_people"
    elif preference in ("platform", "own"):
        person_strategy = "brand_person"
    elif is_creative and "person" in required_assets:
        person_strategy = "generated_character"
    elif "person" in required_assets:
        person_strategy = "brand_person"
    else:
        person_strategy = "no_people"

    if person_strategy == "brand_person":
        person_level = "required"
        person = {
            "level": person_level,
            "requirement": person_level,
            "strategy": person_strategy,
            "reason": "脚本依赖稳定的人物身份与持续口播，需由你确认品牌人物。",
            "strategy_locked": video_goal == "ip_building",
        }
    elif person_strategy == "generated_character":
        person_level = "unused"
        person = {
            "level": person_level,
            "requirement": person_level,
            "strategy": person_strategy,
            "reason": "题材角色服务于创意世界，可由模型生成，不绑定门店真人。",
            "warning": "AI 生成人物跨镜头的一致性弱于固定人物参考图。",
            "strategy_locked": False,
        }
    else:
        person_level = "unused"
        person = {
            "level": person_level,
            "requirement": person_level,
            "strategy": person_strategy,
            "reason": "脚本以产品、空间或物件推进，不需要人物参考。",
            "strategy_locked": True,
        }

    shot_scene_strategies = []
    for index, shot in enumerate(shots):
        shot_text = json.dumps(shot, ensure_ascii=False).lower()
        assets = shot_assets[index] if index < len(shot_assets) else []
        if _contains_any(shot_text, generated_world_terms):
            shot_scene_strategies.append("generated_world")
        elif _contains_any(shot_text, store_reference_terms):
            shot_scene_strategies.append("store_reference")
        elif _contains_any(shot_text, studio_terms):
            shot_scene_strategies.append("studio")
        elif "scene" in assets:
            shot_scene_strategies.append("generated_world" if is_creative else "store_reference")
        elif "product" in assets:
            shot_scene_strategies.append("studio")
        else:
            shot_scene_strategies.append("none")

    if "store_reference" in shot_scene_strategies:
        scene_strategy = "store_reference"
        scene = {
            "level": "required",
            "requirement": "required",
            "strategy": scene_strategy,
            "reason": "至少一个镜头明确依赖到店、纪实或门店流程，需要确认真实空间。",
        }
    elif "generated_world" in shot_scene_strategies or _contains_any(corpus, generated_world_terms):
        scene_strategy = "generated_world"
        scene = {
            "level": "unused",
            "requirement": "unused",
            "strategy": scene_strategy,
            "reason": "脚本建立了历史、艺术或象征题材世界，背景应由模型生成。",
        }
    elif "studio" in shot_scene_strategies or _contains_any(corpus, studio_terms):
        scene_strategy = "studio"
        scene = {
            "level": "unused",
            "requirement": "unused",
            "strategy": scene_strategy,
            "reason": "脚本以产品微距或静物为主，使用简洁棚拍背景更合适。",
        }
    elif is_creative:
        scene_strategy = "generated_world"
        scene = {
            "level": "unused",
            "requirement": "unused",
            "strategy": scene_strategy,
            "reason": "脚本拥有独立题材世界，门店照片不应强行替代创意场景。",
        }
    elif "scene" in required_assets:
        scene_strategy = "store_reference"
        scene = {
            "level": "required",
            "requirement": "required",
            "strategy": scene_strategy,
            "reason": "脚本把真实空间作为信任依据，需要确认门店场景。",
        }
    elif "scene" not in required_assets and "product" not in required_assets:
        scene_strategy = "none"
        scene = {
            "level": "unused",
            "requirement": "unused",
            "strategy": scene_strategy,
            "reason": "脚本不依赖可识别环境，本次不发送背景参考。",
        }
    else:
        scene_strategy = "studio"
        scene = {
            "level": "unused",
            "requirement": "unused",
            "strategy": scene_strategy,
            "reason": "脚本只需要简洁商业空间，可由模型生成摄影棚式背景。",
        }

    if ad_kind == "product" or "product" in required_assets:
        product_requirement = "required"
        product_reason = "产品或仪器承担关键画面动作，生成前必须确认实物参考。"
    elif _text(selected_idea.get("product_role")):
        product_requirement = "recommended"
        product_reason = "脚本可不绑定实物，但提供产品参考有助于稳定品牌外观。"
    else:
        product_requirement = "unused"
        product_reason = "当前脚本不依赖产品外观，不会把产品图发送给视频模型。"
    product = {
        "level": product_requirement,
        "requirement": product_requirement,
        "reason": product_reason,
    }

    # Some scripts produced by the older deterministic fallback stamp
    # ``["person", "scene"]`` on every shot even when the selected idea
    # explicitly requires a product.  Recover the actual product hero shot
    # from its text; if the script contains no usable marker, reserve one
    # middle shot rather than asking for a product that is never sent.
    if (
        product_requirement != "unused"
        and shots
        and not any("product" in assets for assets in shot_assets)
    ):
        product_terms = (
            "产品", "仪器", "商品", "包装", "瓶身", "膏体", "材质",
            "精华", "面膜", "药盒", "设备", "道具",
        )
        inferred_indexes = [
            index
            for index, shot in enumerate(shots)
            if _contains_any(
                json.dumps(shot, ensure_ascii=False).lower(),
                product_terms,
            )
        ]
        if not inferred_indexes:
            inferred_indexes = [min(len(shots) - 1, len(shots) // 2)]
        for index in inferred_indexes:
            shot_assets[index] = [*shot_assets[index], "product"]

    per_shot = []
    for index, shot in enumerate(shots, 1):
        assets = shot_assets[index - 1] if index - 1 < len(shot_assets) else []
        # Legacy scripts occasionally omit required_assets.  In that case,
        # inherit the overall role once rather than silently attaching all
        # available references to every shot.
        if not assets:
            assets = list(idea_assets)
        if not assets and product_requirement == "required" and person_strategy == "no_people":
            assets = ["product"]
        shot_scene_strategy = (
            shot_scene_strategies[index - 1]
            if index - 1 < len(shot_scene_strategies)
            else "none"
        )
        roles = []
        if "person" in assets and person_strategy == "brand_person":
            roles.append("person")
        if shot_scene_strategy == "store_reference":
            roles.append("scene")
        if "product" in assets and product_requirement != "unused":
            roles.append("product")
        per_shot.append(
            {
                "shot_order": int(shot.get("order") or index),
                "required_roles": roles,
                "reference_roles": list(roles),
                "person_strategy": person_strategy if "person" in assets else "no_people",
                "scene_strategy": shot_scene_strategy,
                "product_requirement": (
                    product_requirement if "product" in assets else "unused"
                ),
                "reason": (
                    "本镜使用真实门店空间作为证据。"
                    if shot_scene_strategy == "store_reference"
                    else "本镜使用 AI 题材世界，不发送门店图。"
                    if shot_scene_strategy == "generated_world"
                    else "本镜使用简洁棚拍背景。"
                    if shot_scene_strategy == "studio"
                    else "本镜不依赖明确背景。"
                ),
            }
        )

    warnings = [person["warning"]] if person.get("warning") else []
    result = {
        "version": 2,
        "person": person,
        "scene": scene,
        "product": product,
        "warnings": warnings,
        "per_shot_requirements": per_shot,
        "shot_asset_roles": [
            {
                "shot_order": item["shot_order"],
                "use_person_reference": "person" in item["required_roles"],
                "use_scene_reference": "scene" in item["required_roles"],
                "use_product_reference": "product" in item["required_roles"],
                "reason": "仅发送本镜脚本明确需要的参考素材。",
            }
            for item in per_shot
        ],
    }
    # Temporary response alias for clients developed against the first draft.
    # It can be removed after all clients use per_shot_requirements.
    result["shots"] = json.loads(json.dumps(per_shot, ensure_ascii=False))
    return result


def normalize_material_selection(asset_plan, value):
    """Validate the explicit user decision against a preview's asset plan."""
    if not isinstance(value, dict) or value.get("confirmed") is not True:
        raise ValueError("请先确认脚本所需的人物、场景和产品素材")
    asset_plan = asset_plan if isinstance(asset_plan, dict) else {}
    recommended_person = (asset_plan.get("person") or {}).get("strategy")
    recommended_scene = (asset_plan.get("scene") or {}).get("strategy")
    product_requirement = (asset_plan.get("product") or {}).get("requirement", "unused")

    person_strategy = _text(value.get("person_strategy") or recommended_person).lower()
    scene_strategy = _text(value.get("scene_strategy") or recommended_scene).lower()
    if person_strategy not in PERSON_STRATEGIES:
        raise ValueError("请选择有效的人物素材方案")
    if scene_strategy not in SCENE_STRATEGIES:
        raise ValueError("请选择有效的场景素材方案")
    if recommended_person == "no_people" and person_strategy != "no_people":
        raise ValueError("当前脚本为无人叙事，如需人物请先重新生成脚本")
    if recommended_person != "no_people" and person_strategy == "no_people":
        raise ValueError("当前脚本包含人物表演，如需无人版本请先重新生成脚本")
    if (asset_plan.get("person") or {}).get("strategy_locked") and person_strategy != recommended_person:
        raise ValueError("人物 IP 必须使用固定品牌人物，不能改为 AI 生成人物")

    def optional_id(key):
        raw = value.get(key)
        if raw in (None, "", 0, "0"):
            return None
        try:
            parsed = int(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("素材标识无效") from exc
        if parsed <= 0:
            raise ValueError("素材标识无效")
        return parsed

    person_asset_id = optional_id("person_asset_id")
    scene_asset_id = optional_id("scene_asset_id")
    product_asset_id = optional_id("product_asset_id")
    raw_assignments = value.get("shot_scene_assignments")
    if raw_assignments is None:
        raw_assignments = []
    if not isinstance(raw_assignments, list):
        raise ValueError("逐镜头场景分配格式无效")
    include_scene_reference_decision = any(
        isinstance(raw_assignment, dict)
        and (
            "use_scene_reference" in raw_assignment
            or (
                "scene_asset_id" in raw_assignment
                and raw_assignment.get("scene_asset_id") is None
            )
        )
        for raw_assignment in raw_assignments
    )
    assignment_by_order = {}
    for raw_assignment in raw_assignments:
        if not isinstance(raw_assignment, dict):
            raise ValueError("逐镜头场景分配格式无效")
        try:
            shot_order = int(raw_assignment.get("shot_order") or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError("逐镜头场景分配格式无效") from exc
        has_scene_asset_id = "scene_asset_id" in raw_assignment
        raw_asset_id = raw_assignment.get("scene_asset_id")
        if raw_asset_id is None and has_scene_asset_id:
            assigned_asset_id = None
        else:
            try:
                assigned_asset_id = int(raw_asset_id or 0) or None
            except (TypeError, ValueError) as exc:
                raise ValueError("逐镜头场景分配格式无效") from exc
        if "use_scene_reference" in raw_assignment:
            use_scene_reference = raw_assignment.get("use_scene_reference")
            if not isinstance(use_scene_reference, bool):
                raise ValueError("逐镜头场景分配格式无效")
        elif has_scene_asset_id:
            # Compatibility: the former contract only carried a positive id.
            # A present JSON null is the explicit new "do not use a scene
            # reference" decision; an omitted assignment is still missing.
            use_scene_reference = assigned_asset_id is not None
        else:
            raise ValueError("逐镜头场景分配格式无效")
        if (
            shot_order <= 0
            or (use_scene_reference and not assigned_asset_id)
            or (not use_scene_reference and assigned_asset_id is not None)
        ):
            raise ValueError("逐镜头场景分配格式无效")
        if shot_order in assignment_by_order:
            raise ValueError("同一镜头不能重复分配场景")
        assignment_by_order[shot_order] = {
            "use_scene_reference": use_scene_reference,
            "scene_asset_id": assigned_asset_id,
        }
    scene_rows = (
        asset_plan.get("per_shot_requirements")
        if isinstance(asset_plan.get("per_shot_requirements"), list)
        else asset_plan.get("shots")
        if isinstance(asset_plan.get("shots"), list)
        else []
    )
    required_scene_orders = {
        int(row.get("shot_order") or row.get("order") or 0)
        for row in scene_rows
        if isinstance(row, dict)
        and (
            row.get("scene_strategy") == "store_reference"
            or "scene" in (row.get("required_roles") or row.get("reference_roles") or [])
        )
        and int(row.get("shot_order") or row.get("order") or 0) > 0
    }
    unknown_orders = set(assignment_by_order) - required_scene_orders
    if unknown_orders:
        raise ValueError("只能给需要真实门店场景的镜头分配素材")
    if scene_strategy == "store_reference":
        if scene_asset_id:
            for shot_order in required_scene_orders:
                assignment_by_order.setdefault(shot_order, {
                    "use_scene_reference": True,
                    "scene_asset_id": scene_asset_id,
                })
        missing_orders = required_scene_orders - set(assignment_by_order)
        if missing_orders:
            raise ValueError("请为每个真实门店镜头确认场景素材")
        if not scene_asset_id and assignment_by_order:
            scene_asset_id = next(
                (
                    assignment["scene_asset_id"]
                    for _shot_order, assignment in sorted(
                        assignment_by_order.items()
                    )
                    if assignment["use_scene_reference"]
                ),
                None,
            )
    elif assignment_by_order:
        raise ValueError("当前场景方案不应绑定逐镜头门店参考图")
    if person_strategy == "brand_person" and not person_asset_id:
        raise ValueError("请确认一位品牌人物")
    if person_strategy != "brand_person" and person_asset_id:
        raise ValueError("当前人物方案不应绑定真人参考图")
    if (
        scene_strategy == "store_reference"
        and not scene_asset_id
        and not (
            required_scene_orders
            and required_scene_orders == set(assignment_by_order)
            and all(
                not assignment["use_scene_reference"]
                for assignment in assignment_by_order.values()
            )
        )
    ):
        raise ValueError("请确认一个门店场景")
    if scene_strategy != "store_reference" and scene_asset_id:
        raise ValueError("当前场景方案不应绑定门店参考图")
    if product_requirement == "required" and not product_asset_id:
        raise ValueError("这份脚本必须确认产品或仪器素材")
    if product_requirement == "unused" and product_asset_id:
        raise ValueError("当前脚本不使用产品参考图")

    return {
        "confirmed": True,
        "person_strategy": person_strategy,
        "person_asset_id": person_asset_id,
        "scene_strategy": scene_strategy,
        "scene_asset_id": scene_asset_id,
        "shot_scene_assignments": [
            {
                "shot_order": shot_order,
                **({
                    "use_scene_reference": assignment_by_order[shot_order][
                        "use_scene_reference"
                    ],
                } if include_scene_reference_decision else {}),
                "scene_asset_id": assignment_by_order[shot_order][
                    "scene_asset_id"
                ],
            }
            for shot_order in sorted(assignment_by_order)
        ],
        "product_asset_id": product_asset_id,
    }


def shot_reference_roles(asset_plan, shot_order):
    """Return only the concrete reference roles needed by one shot."""
    try:
        order = int(shot_order)
    except (TypeError, ValueError):
        order = 0
    rows = asset_plan.get("per_shot_requirements") if isinstance(asset_plan, dict) else []
    row = next(
        (item for item in (rows or []) if int(item.get("shot_order") or 0) == order),
        None,
    )
    return list((row or {}).get("required_roles") or [])


def normalize_asset_bindings(
    asset_plan,
    value,
    *,
    assets,
    store_id,
    max_reference_images,
):
    """Validate ordered v2 bindings against script requirements and assets."""
    asset_plan = asset_plan if isinstance(asset_plan, dict) else {}
    requirements = (
        asset_plan.get("requirements")
        if isinstance(asset_plan.get("requirements"), list)
        else []
    )
    if not requirements:
        raise ValueError("当前脚本没有可绑定的素材需求")
    source = (
        {"confirmed": True, "bindings": value}
        if isinstance(value, list)
        else value if isinstance(value, dict)
        else {}
    )
    raw_bindings = source.get("bindings")
    if source.get("confirmed") is not True or not isinstance(
        raw_bindings, list
    ):
        raise ValueError("请先逐项选择并确认脚本所需素材")

    requirement_by_id = {
        _text(item.get("requirement_id")): item
        for item in requirements
        if isinstance(item, dict) and _text(item.get("requirement_id"))
    }
    provided = {}
    for raw in raw_bindings:
        if not isinstance(raw, dict):
            raise ValueError("素材绑定格式无效")
        requirement_id = _text(raw.get("requirement_id"))
        if requirement_id not in requirement_by_id:
            raise ValueError("素材绑定包含未知素材位")
        raw_ids = raw.get("asset_ids")
        if raw_ids is None:
            raw_ids = [raw.get("asset_id")]
        if not isinstance(raw_ids, list):
            raise ValueError("素材绑定格式无效")
        asset_ids = []
        for raw_id in raw_ids:
            try:
                asset_id = int(raw_id or 0)
            except (TypeError, ValueError) as exc:
                raise ValueError("素材标识无效") from exc
            if asset_id <= 0:
                continue
            if asset_id not in asset_ids:
                asset_ids.append(asset_id)
        selected = provided.setdefault(requirement_id, [])
        for asset_id in asset_ids:
            if asset_id not in selected:
                selected.append(asset_id)

    assets_by_id = {
        int(asset.get("id") or 0): asset
        for asset in assets
        if isinstance(asset, dict)
        and int(asset.get("store_id") or 0) == int(store_id)
        and asset.get("status", "normal") == "normal"
    }
    ordered = []
    used_asset_ids = set()
    for requirement in requirements:
        requirement_id = _text(requirement.get("requirement_id"))
        expected_count = max(1, int(requirement.get("count") or 1))
        selected_ids = provided.get(requirement_id, [])
        if requirement.get("required") is not False and (
            len(selected_ids) != expected_count
        ):
            raise ValueError(
                f"“{_text(requirement.get('label'))}”需要选择"
                f" {expected_count} 张素材"
            )
        if len(selected_ids) > expected_count:
            raise ValueError(
                f"“{_text(requirement.get('label'))}”最多选择"
                f" {expected_count} 张素材"
            )
        allowed = set(_asset_names(
            requirement.get("allowed_asset_kinds")
        ))
        evidence_asset_ids = {
            int(item)
            for item in (
                requirement.get("evidence_asset_ids")
                if isinstance(
                    requirement.get("evidence_asset_ids"),
                    list,
                )
                else []
            )
            if str(item or "").isdigit() and int(item) > 0
        }
        for asset_id in selected_ids:
            asset = assets_by_id.get(asset_id)
            if not asset:
                raise ValueError("所选素材已失效，请重新选择")
            if evidence_asset_ids and asset_id not in evidence_asset_ids:
                raise ValueError(
                    f"“{_text(requirement.get('label'))}”使用了脚本中的"
                    "具体门店事实，请选择脚本对应的原始素材"
                )
            if asset.get("kind") not in allowed:
                raise ValueError(
                    f"“{_text(requirement.get('label'))}”不能使用"
                    f"{_text(asset.get('kind'))}素材"
                )
            if asset_id in used_asset_ids:
                raise ValueError("同一张图片不能重复占用多个素材位")
            used_asset_ids.add(asset_id)
            ordered.append({
                "reference_index": len(ordered) + 1,
                "requirement_id": requirement_id,
                "asset_id": asset_id,
                "kind": asset.get("kind"),
                "label": _text(requirement.get("label")),
                "purpose": _text(requirement.get("purpose")),
                "asset_name": _text(asset.get("name")),
                "used_by_visual_beats": list(
                    requirement.get("used_by_visual_beats") or []
                ),
            })
    try:
        maximum = max(1, int(max_reference_images))
    except (TypeError, ValueError) as exc:
        raise ValueError("视频模型参考图上限配置无效") from exc
    if len(ordered) > maximum:
        raise ValueError(
            f"这条脚本需要 {len(ordered)} 张参考图，"
            f"当前模型最多支持 {maximum} 张"
        )
    return {
        "confirmed": True,
        "version": 1,
        "max_reference_images": maximum,
        "bindings": ordered,
        "reference_asset_ids": [
            item["asset_id"] for item in ordered
        ],
    }
