"""Pure Seedance prompt compilation for store-video workflows."""

from __future__ import annotations

import json
import re

from services.local_life_storyboard_service import (
    is_anonymous_customer_partial,
    script_allows_anonymous_customer_partial,
    validate_local_life_storyboard,
    visible_person_roles,
)
from services.presenter import normalize_presenter_mode


LOCAL_LIFE_PROMPT_ADAPTER = "seedance20-store-ad-prompt"


def _text(value):
    return str(value or "").strip()


def apply_presenter_mode_to_script(script_json, presenter_mode, include_scene=True, include_product=False):
    """Keep one script chain, but make its execution fields safe for no-person ads."""
    mode = normalize_presenter_mode(presenter_mode)
    script_json["presenter_mode"] = mode
    if int(script_json.get("schema_version") or 0) >= 3:
        if mode == "none" and any(
            str(segment.get("visibility") or "") == "on_screen"
            for segment in (script_json.get("dialogue_segments") or [])
            if isinstance(segment, dict)
        ):
            raise ValueError("选中脚本需要人物出镜，不能在生成前改成无人模式")
        # Current scripts already carry their final dialogue, visual beats and
        # asset requirements.  Presenter binding may attach a concrete asset,
        # but it must not rewrite the script the merchant selected.
        return script_json
    if mode != "none":
        return script_json

    required_assets = (["scene"] if include_scene else []) + (["product"] if include_product else [])
    execution = script_json.setdefault("execution_plan", {})
    is_creative = execution.get("creation_mode") == "creative" or script_json.get("creation_mode") == "creative"
    asset_analysis = script_json.setdefault("asset_analysis", {})
    asset_analysis["person_role"] = "不使用人物素材"
    asset_analysis["production_constraints"] = ["全程无人出镜", "不得出现真人手部或身体", "不生成价格和二维码"]
    strategy = script_json.setdefault("strategy", {})
    creative = script_json.setdefault("creative", {})
    if is_creative:
        # The generator already moved performer actions onto products, props
        # and the camera. Keep the selected world/hook/product role intact.
        execution["video_goal"] = "project_ad"
        execution["creation_mode"] = "creative"
    else:
        visual_subject = "产品或仪器" if include_product else "空间、象征物与光影"
        strategy.update({
            "inferred_audience_tension": (
                "用户难以从静态图片快速看清产品、仪器和真实使用空间"
                if include_product else
                "用户难以从普通画面感受到空间、流程或观点之间的关系"
            ),
            "single_minded_proposition": (
                "通过外观、材质和环境细节清楚展示产品或仪器"
                if include_product else
                "通过空间、象征物与光影变化清楚表达服务观点"
            ),
            "desired_action": "了解内容后再咨询门店",
        })
        creative.update({
            "device": f"{visual_subject}视觉叙事",
            "concept": f"通过{visual_subject}的连续变化完成广告表达",
            "conflict": (
                "静态图片难以同时呈现产品细节与真实使用环境"
                if include_product else
                "普通空镜缺少能被记住的变化和观点"
            ),
            "turn": (
                "镜头从整体外观推进到关键细节，再回到使用空间"
                if include_product else
                "镜头让空间、物件或光影完成一次清楚转折"
            ),
            "world_setting": (
                "安静整洁的产品展示台与无人门店空间"
                if include_product else
                "安静整洁的无人空间与可被镜头捕捉的象征物、动线和光影"
            ),
            "product_role": (
                "产品或仪器是画面唯一主体和记忆点" if include_product else ""
            ),
            "visual_hook": (
                "第一秒快速推近产品包装、材质或仪器细节"
                if include_product else
                "第一秒让空间中的象征物、门、灯光或动线发生明确变化"
            ),
            "tagline": "先看清细节，再决定是否适合。",
        })
        execution.update({
            "video_goal": "project_ad",
            "ad_event": (
                "产品或仪器以外观、材质和空间关系完成第一秒视觉钩子"
                if include_product else
                "空间中的象征物、动线或光影完成第一秒视觉钩子"
            ),
            "main_action": (
                "镜头围绕产品或仪器完成一次稳定运动"
                if include_product else
                "镜头沿空间或象征物完成一次稳定运动"
            ),
            "visual_memory_point": (
                "产品或仪器的包装、材质与关键细节特写"
                if include_product else
                "空间、象征物或光影关系的清晰变化"
            ),
            "ending_action": (
                "镜头停留在产品或仪器清晰特写上完成收口"
                if include_product else
                "镜头停留在完成变化后的空间或象征物上收口"
            ),
            "camera_profile": {
                "visual_style": "产品细节与真实空间展示",
                "camera": "稳定推近或轻微横移，每镜只做一次运动",
                "action_pool": (
                    ["产品外观推近", "材质细节横移", "仪器结构特写"]
                    if include_product else
                    ["空间动线推进", "象征物横移", "光影变化特写"]
                ),
                "ending": "清晰产品特写收口",
                "tone": "克制、干净、真实",
            },
        })
    for index, shot in enumerate(script_json.get("shots") or [], 1):
        shot["required_assets"] = list(required_assets)
        shot["voice_role"] = "画外音"
        if is_creative:
            shot.setdefault("opening_frame", shot.get("visual") or "产品在题材世界中触发第一秒异常变化")
            shot.setdefault("character_action", shot.get("task_action") or "产品、道具或镜头完成一次明确变化")
            shot.setdefault("task_action", shot.get("character_action") or "产品、道具或镜头完成一次明确变化")
            shot.setdefault("scene_role", "题材空间承担本镜冲突与视觉符号递进")
            shot.setdefault("performance_note", "以物件变化、光影和空间节奏递进信息")
            continue
        if include_scene:
            opening = (
                "产品或仪器置于真实门店服务区，环境整洁，镜头从空间自然落到产品主体"
                if include_product else
                "无人门店服务区保持整洁，镜头从空间动线自然落到象征物或光影变化"
            )
            scene_role = "门店空间用于证明真实服务环境，画面始终保持无人状态"
        else:
            opening = (
                "产品或仪器独立置于干净台面，镜头从外观自然推进到关键细节"
                if include_product else
                "简洁空间中的门、灯光或象征物发生一次明确变化"
            )
            scene_role = (
                "使用简洁商业背景突出产品主体，画面始终保持无人状态"
                if include_product else
                "使用简洁空间承载象征物或光影变化，画面始终保持无人状态"
            )
        shot["opening_frame"] = opening
        shot["character_action"] = (
            "镜头围绕产品或仪器外观、包装与细节完成一次连贯展示"
            if include_product else
            "镜头围绕空间、象征物或光影完成一次连贯变化"
        )
        shot["task_action"] = (
            "产品保持静置，通过单次推近、横移或景别变化展示关键细节"
            if include_product else
            "空间保持无人，通过单次推近、横移或光影变化表达观点"
        )
        shot["scene_role"] = scene_role
        shot["performance_note"] = "以产品特写和空间节奏完成信息递进，口播仅使用画外音"
        shot["visual"] = (
            f"无人出镜的产品与门店展示，第 {index} 镜突出产品主体和真实空间"
            if include_product else
            f"无人出镜的空间与象征物叙事，第 {index} 镜突出动线、物件或光影变化"
        )
    production = script_json.setdefault("production", {})
    if not is_creative:
        production["fallback_plan"] = (
            "仅展示产品、仪器和门店环境，全程无人出镜"
            if include_product else
            "仅展示空间、象征物和光影变化，全程无人出镜"
        )
    production["no_person_rule"] = "不得出现人物、真人手部或身体"
    postprocess = script_json.setdefault("postprocess", {})
    if not is_creative:
        postprocess.update({
            "caption_text": "先看清细节，再决定是否适合。",
            "cta": "了解产品与项目后再咨询门店",
        })
    return script_json


def compile_seedance20_ad(
    script_json,
    include_scene=True,
    include_product=False,
    include_person=True,
    generated_character=False,
):
    requests = []
    warnings = []
    execution_plan = script_json.get("execution_plan") or {}
    video_goal = (execution_plan.get("video_goal") or script_json.get("video_goal") or "project_ad")
    is_creative = execution_plan.get("creation_mode") == "creative" or script_json.get("creation_mode") == "creative"
    world_setting = str(execution_plan.get("world_setting") or (script_json.get("creative") or {}).get("world_setting") or "原创题材世界").strip()
    mode = "D 创意宇宙题材短片" if is_creative else {
        "ip_building": "B 工作现场人物 IP",
        "store_traffic": "C 低门槛到店引流",
    }.get(video_goal, "A 打断型项目广告")
    for index, shot in enumerate(script_json.get("shots") or [], 1):
        duration = max(4, min(15, int(shot.get("duration") or 10)))
        dialogue = str(shot.get("dialogue", "")).strip()
        opening = str(shot.get("opening_frame") or shot.get("visual") or "").strip()
        task = str(shot.get("task_action") or shot.get("character_action") or "").strip()
        scene_role = str(shot.get("scene_role") or "门店空间承担广告证据和到店决策场景").strip()
        camera = str(shot.get("camera_plan") or shot.get("shot_type") or "中景自然推近").strip()
        performance = str(shot.get("performance_note") or "开场提醒，中段认真解释，结尾稳定收口").strip()
        person_reference_policy = str(
            shot.get("person_reference_policy") or ""
        ).strip()
        voice_over_only = (
            str(shot.get("audio_delivery") or "").strip() == "voice_over"
            or "画外音" in str(shot.get("voice_role") or "")
        )
        raw_timeline_beats = (
            shot.get("timeline_beats")
            if isinstance(shot.get("timeline_beats"), list)
            else []
        )
        timeline_lines = []
        for beat_index, beat in enumerate(raw_timeline_beats, 1):
            if not isinstance(beat, dict):
                continue
            try:
                beat_start = float(beat.get("start_seconds"))
                beat_end = float(beat.get("end_seconds"))
            except (TypeError, ValueError):
                continue
            if beat_start < 0 or beat_end <= beat_start or beat_end > duration + 0.01:
                continue
            beat_visual = str(beat.get("visual") or "").strip()
            beat_action = str(
                beat.get("primary_action") or beat_visual
            ).strip()
            beat_camera = str(beat.get("camera") or "稳定构图").strip()
            timeline_lines.append(
                f"{beat_start:.0f}-{beat_end:.0f}秒：{beat_visual}；"
                f"只完成一个主要动作：{beat_action}；机位：{beat_camera}。"
            )
        has_internal_timeline = len(timeline_lines) >= 2
        if duration == 15 and raw_timeline_beats and len(timeline_lines) != 3:
            warnings.append(
                f"镜头 {index} 的15秒内部时间轴应包含3个有效画面"
            )
        timeline_block = (
            "15秒内部三画面时间轴（必须在5秒和10秒附近明确硬切，"
            "三个画面使用不同景别或不同主体，不得回到同一正面机位补时）：\n"
            + "\n".join(timeline_lines)
            + "\n"
            if has_internal_timeline else ""
        )
        final_visual = (
            str(raw_timeline_beats[-1].get("visual") or "").strip()
            if raw_timeline_beats
            and isinstance(raw_timeline_beats[-1], dict)
            else ""
        )
        if not opening:
            warnings.append(f"镜头 {index} 缺少第一帧广告事件")
        if not task:
            warnings.append(f"镜头 {index} 缺少任务动作")
        reference_lines = []
        media = []
        next_index = 1
        if include_person:
            reference_lines.append(
                (
                    "参考图1是本店店员或店长，只能扮演提供服务的工作人员，绝不能扮演顾客；"
                    if person_reference_policy == "brand_staff" else
                    "参考图1是唯一清晰出镜人物；"
                )
                + "保持脸型、发型、服装和气质一致；同一画面中只能出现这一个人物的一次，"
                "不得复制、分身或镜像重复。"
            )
            media.append({
                "index": 1,
                "role": (
                    "门店工作人员（只扮演店员）"
                    if person_reference_policy == "brand_staff" else
                    "唯一出镜人物"
                ),
            })
            next_index = 2
        if include_scene:
            reference_lines.append(
                f"参考图{next_index}是品牌真实空间依据，保留可识别的材质、色彩或关键陈设，并将其自然融入{world_setting}。"
                if is_creative else f"参考图{next_index}是门店环境，保持空间布局、光线和主要陈设一致。"
            )
            media.append({"index": next_index, "role": "门店环境"})
            next_index += 1
        if include_product:
            reference_lines.append(f"参考图{next_index}是本次广告产品或仪器，保持外观、包装和颜色一致，不改变品牌主体。")
            media.append({"index": next_index, "role": "产品或仪器"})
        background_rule = (
            (f"所有镜头留在{world_setting}，参考空间只作为品牌真实感锚点；" if include_scene else f"所有镜头留在{world_setting}，保持世界规则连续；")
            if is_creative else ("背景为门店环境参考图；" if include_scene else "根据行业生成干净、真实、克制的门店服务空间；")
        )
        if include_person or generated_character:
            product_rule = (
                ("让参考产品作为剧情关键道具自然进入冲突与转折；" if is_creative else "产品广告中让参考产品自然出现在人物手中或服务台上；")
                if include_product else ""
            )
            if include_person:
                subject_rule = (
                    f"参考图1是唯一需要保持身份一致的主要人物；{background_rule}{product_rule}"
                    "同一画面只保留一个人物实例，不复制、不分身、不制造双胞胎或镜像重复；"
                    "不新增抢镜人物，不跳回普通门店口播。\n"
                    if is_creative else
                    (
                        "参考图1只扮演本店店员或店长，不得演绎身体不适、久坐疲惫、"
                        "接受服务或躺在护理床上的顾客；"
                        if person_reference_policy == "brand_staff" else
                        "参考图1是唯一需要保持身份一致的主要人物；"
                    )
                    + f"{background_rule}{product_rule}"
                    "纯环境、用品和操作细节画面不强迫参考人物正面出镜；参考人物出镜时，"
                    "同一画面只出现一次，不得复制人、克隆人、分身、双胞胎、镜面反射重复"
                    "或屏幕中的重复人物。只有脚本明确要求服务操作时，才允许一位不露正脸、"
                    "与参考人物明显不同的成年顾客局部入画；无其他店员、路人或镜中多余人影。\n"
                )
            else:
                subject_rule = (
                    f"只生成脚本明确需要的最少数量虚构成年角色，不绑定任何真人身份；同一角色跨镜头保持连续，"
                    f"不同角色的脸型、年龄感、发型、服装和体态明显不同，禁止复制脸或克隆人物；"
                    f"{background_rule}{product_rule}不新增脚本外人物，不跳回普通门店口播。\n"
                    if is_creative else
                    (
                        "只生成一位匿名成年顾客承接生活痛点，只拍背影、肩颈、手臂或身体局部，"
                        "不得出现清晰正脸，不得穿店员工服，不得扮演店员、技师或服务人员；"
                        "顾客全程闭口、不对嘴，画面中不得出现第二个人、复制人、镜像人或多余人影；"
                        f"{background_rule}{product_rule}\n"
                    )
                    if person_reference_policy == "anonymous_customer" else
                    f"只生成脚本明确需要的最少数量虚构成年人物，不绑定任何真人身份；同一角色跨镜头保持连续，"
                    f"不同角色的脸型、年龄感、发型、服装和体态明显不同，禁止复制脸、克隆人或双胞胎感；"
                    f"{background_rule}{product_rule}无脚本外人物、无路人、无镜中多余人影。\n"
                )
            prompt = "".join([
                f"9:16 竖屏高质感原创题材广告短片，Seedance 2.0，世界观为{world_setting}。\n" if is_creative else "9:16 竖屏真实门店短视频，Seedance 2.0，高质感本地生活广告。\n",
                f"模式：{mode}。\n",
                "\n".join(reference_lines) + "\n",
                subject_rule,
                f"第一帧：{opening or (f'{world_setting}的世界规则在第一秒以异常事件显现。' if is_creative else '人物位于门店接待区中近景，身体略侧向镜头，已经准备做出广告动作。')}\n",
                timeline_block,
                f"主动作：{task or ('沿既定题材规则完成一次推动冲突的动作。' if is_creative else '人物抬手暂停后看向镜头，完成一次清楚的广告提醒动作。')}\n",
                f"场景作用：{scene_role}。\n",
                f"镜头：{camera}；每个内部画面只做一次镜头运动，切镜后立即进入新主体，画面稳定连贯。\n",
                f"表演节奏：{performance}。\n",
                (
                    f"锁定画外音旁白（只允许逐字说一遍）：{dialogue}\n"
                    "画面人物声音规则：所有画面人物全程闭口，不对嘴、不说话；声音来自画外旁白，"
                    "切换画面时旁白连续，不得把旁白改成顾客或店员现场口播。\n"
                    if voice_over_only else
                    f"锁定镜内口播（只允许逐字说一遍）：{dialogue}\n"
                ),
                "音频硬约束：不得改写、重复或补充任何词句；锁定台词说完后立即停止说话，"
                "剩余时间只能保留自然环境声，人物闭口，不得再说咨询、预约、到店或其他结尾话术。\n",
                (
                    f"结尾纯画面：{final_visual or execution_plan.get('ending_action') or '停在完成动作后的干净画面'}；"
                    if is_creative else
                    f"结尾纯画面：{final_visual or '停在人物自然放松状态或干净门店环境'}；"
                ),
                "结尾不得指向文字、定位图标、按钮或招牌，不得生成咨询、预约、到店等可读文字。\n",
                "禁止生成字幕、标题、价格、二维码、水印、清晰招牌文字、定位图标、预约按钮、"
                "额外人物、畸形手指、脸部漂移、无动机跳场或镜头闪烁。",
            ])
            negative_prompt = (
                "低清晰度，脸部变形，身份变化，多余人物，复制人，克隆人，分身，"
                "双胞胎，同脸多人，镜像重复，反射重复，屏幕中的重复人物，多余手指，"
                "文字，字幕，标题，价格，水印，二维码，定位图标，预约按钮，咨询文字，"
                "重复说话，额外台词，闪烁，镜头突变"
            )
        else:
            no_person_subject_rule = (
                "产品或仪器是唯一视觉主体，保持包装、颜色、材质和品牌主体一致。"
                if include_product else
                "空间、象征物、流程痕迹或光影变化是视觉主体，不得凭空添加产品或仪器。"
            )
            no_person_opening = (
                "产品或仪器独立置于干净台面，镜头准备展示外观与关键细节。"
                if include_product else
                "无人空间中的象征物、动线或光影已经准备发生一次明确变化。"
            )
            no_person_action = (
                "产品保持静置，通过一次稳定推近或横移展示外观和细节。"
                if include_product else
                "镜头沿空间、象征物或光影完成一次稳定推近或横移。"
            )
            no_person_ending = (
                "停留在产品、仪器或门店服务空间的清晰特写完成收口。"
                if include_product else
                "停留在完成变化后的空间、象征物或光影关系上完成收口。"
            )
            prompt = (
                "9:16 竖屏真实商业短视频，Seedance 2.0，高质感无人视觉叙事。\n"
                f"模式：{mode}，无人物出镜。\n"
                + "\n".join(reference_lines) + "\n"
                + f"{background_rule}{no_person_subject_rule}\n"
                "硬性限制：画面中不得出现人物、真人手部或身体，也不得出现人影、镜中倒影或人体局部。\n"
                f"第一帧：{opening or no_person_opening}\n"
                + timeline_block
                + f"主动作：{task or no_person_action}\n"
                f"场景作用：{scene_role}。\n"
                f"镜头：{camera}；每镜只做一次镜头运动，画面稳定连贯。\n"
                f"画面节奏：{performance}。\n"
                f"锁定画外音（只允许逐字说一遍）：{dialogue}\n"
                "音频硬约束：不得改写、重复或补充任何词句；锁定画外音说完后立即停止说话，剩余时间只保留自然环境声。\n"
                f"结尾纯画面：{final_visual or no_person_ending}\n"
                "禁止生成字幕、标题、价格、二维码、水印、清晰招牌文字、定位图标、预约按钮、"
                "人物、真人手部、身体、畸形肢体、额外台词、无动机跳场或镜头闪烁。"
            )
            negative_prompt = (
                "人物，真人，人脸，手部，手指，手臂，身体，人影，镜中倒影，"
                "低清晰度，文字，字幕，标题，价格，水印，二维码，定位图标，预约按钮，"
                "咨询文字，重复说话，额外台词，闪烁，镜头突变"
            )
        requests.append({
            "shot_order": index,
            "duration": duration,
            "mode": mode,
            "input": {
                "prompt": prompt,
                "negative_prompt": negative_prompt,
                "parameters": {"model": "seedance-2.0", "ratio": "9:16", "resolution": "720p", "duration": duration, "generate_audio": True},
                "media": media,
            },
        })
    return {
        "adapter": "seedance20-store-ad-prompt",
        "model_profile": "seedance-2.0",
        "validation": {"status": "warning" if warnings else "ok", "errors": [], "warnings": warnings},
        "estimated_billable_seconds": sum(x["duration"] for x in requests),
        "requests": requests,
        "postprocess_plan": [
            "不添加字幕、门店名、CTA、价格、二维码或其他屏幕文字；只合成镜头与音频。"
        ],
    }


def compile_seedance20_ad_by_shot(
    script_json,
    asset_plan,
    *,
    person_strategy=None,
    product_available=True,
):
    """Compile each shot with only the references that shot will receive."""
    asset_plan = asset_plan if isinstance(asset_plan, dict) else {}
    rows = asset_plan.get("per_shot_requirements") or []
    requests = []
    warnings = []
    for index, shot in enumerate(script_json.get("shots") or [], 1):
        order = int(shot.get("order") or index)
        row = next(
            (item for item in rows if int(item.get("shot_order") or 0) == order),
            {},
        )
        roles = row.get("required_roles") if isinstance(row.get("required_roles"), list) else []
        effective_person = row.get("person_strategy") or person_strategy or (
            (asset_plan.get("person") or {}).get("strategy")
        )
        one_shot_script = {
            **json.loads(json.dumps(script_json, ensure_ascii=False)),
            "shots": [json.loads(json.dumps(shot, ensure_ascii=False))],
        }
        compiled = compile_seedance20_ad(
            one_shot_script,
            include_scene="scene" in roles,
            include_product=bool(product_available and "product" in roles),
            include_person=effective_person == "brand_person" and "person" in roles,
            generated_character=(
                effective_person == "generated_character"
                and row.get("person_strategy") != "no_people"
            ),
        )
        request = compiled["requests"][0]
        request["shot_order"] = order
        requests.append(request)
        warnings.extend(compiled["validation"].get("warnings") or [])
    return {
        "adapter": "seedance20-store-ad-prompt",
        "model_profile": "seedance-2.0",
        "validation": {
            "status": "warning" if warnings else "ok",
            "errors": [],
            "warnings": warnings,
        },
        "estimated_billable_seconds": sum(item["duration"] for item in requests),
        "requests": requests,
        "postprocess_plan": [
            "不添加字幕、门店名、CTA、价格、二维码或其他屏幕文字；只合成镜头与音频。"
        ],
    }


def _reference_preserve_rule(binding):
    kind = _text(binding.get("kind"))
    requirement_id = _text(binding.get("requirement_id"))
    if kind == "scene" and requirement_id == "generated_story_frame":
        return (
            "逐一保持画面中每个虚构人物的脸型、发型、服装、体态、角色关系"
            "与服务动作风格一致；不同角色必须保持明显区别，禁止把同一张脸复制给多人；"
            "不要把该画面误当成真实门店证据"
        )
    if kind == "person":
        return "保持脸型、发型、服装、体态和气质一致；只扮演该素材位指定角色"
    if kind == "scene":
        return "保持真实空间布局、材质、色彩和主要陈设，不改造门店结构"
    if kind == "product":
        return "保持产品或仪器的外形、包装、颜色和品牌主体一致"
    return "只按该素材位用途使用，不改变主体身份"


def _synthetic_bound_assets(reference_map):
    """Recreate the concrete rows needed for compiler-side revalidation."""
    return [
        {
            "id": item["asset_id"],
            "kind": item["kind"],
            "name": item["label"],
            "description": item["purpose"],
        }
        for item in reference_map
    ]


def _storyboard_timeline_rows(storyboard):
    phrase_by_id = {
        item["phrase_id"]: item
        for item in storyboard["dialogue_phrases"]
    }
    result = []
    for shot in storyboard["shots"]:
        spoken_phrases = [
            phrase_by_id[phrase_id]
            for phrase_id in shot["dialogue_phrase_ids"]
        ]
        result.append({
            "beat_id": shot["shot_id"],
            "start_seconds": shot["start_seconds"],
            "end_seconds": shot["end_seconds"],
            "purpose": shot["purpose"],
            "visual": shot["visual"],
            "primary_action": shot["primary_action"],
            "scene_mode": shot.get("scene_mode", "store_reference"),
            "camera": shot["camera"],
            "dialogue_segment_ids": [],
            "dialogue_phrase_ids": list(shot["dialogue_phrase_ids"]),
            "spoken_phrases": spoken_phrases,
            "asset_requirement_ids": list(
                shot["reference_requirement_ids"]
            ),
            "visible_person_requirement_ids": list(
                shot["visible_person_requirement_ids"]
            ),
            "sound_continuity": shot["sound_continuity"],
            "transition": shot["transition"],
        })
    return result


def _camera_instruction(value):
    if not isinstance(value, dict):
        return _text(value)
    return "；".join(
        _text(value.get(field))
        for field in (
            "shot_size",
            "angle",
            "movement",
        )
        if _text(value.get(field))
    )


def _transition_instruction(value):
    return {
        "hard_cut": "硬切",
        "match_cut": "动作匹配切",
        "action_cut": "动作切",
        "action_end": "动作完成后收尾",
    }.get(_text(value), _text(value) or "硬切")


def _spoken_instruction(
    phrase,
    *,
    speaker_visible,
    force_voice_over=False,
):
    visibility = _text(phrase.get("visibility"))
    role = _text(phrase.get("speaker_role")) or "旁白"
    delivery = _text(phrase.get("delivery"))
    exact_text = _text(phrase.get("exact_text"))
    if force_voice_over:
        mode = "画外音"
    elif visibility == "on_screen" and speaker_visible:
        mode = "镜内原声"
    elif visibility == "on_screen":
        mode = "同一人物原声跨镜连续，当前画面不对口型"
    else:
        mode = "画外音"
    delivery_text = f"，语气{delivery}" if delivery else ""
    return f"{mode}（{role}{delivery_text}）逐字说：“{exact_text}”"


def _reference_alias(binding):
    """Return one stable, human-readable Seedance R2V subject handle."""
    index = int(binding.get("index") or 0)
    label = _text(binding.get("label")) or "参考素材"
    kind = _text(binding.get("kind"))
    if kind == "person":
        subject = label or "人物"
    elif kind == "product":
        subject = label or "产品"
    else:
        subject = label or "场景"
    return f"{subject}@图片{index}"


def _compact_reference_lines(reference_map):
    lines = []
    for item in reference_map:
        alias = _reference_alias(item)
        lines.append(
            f"- {alias}：参考图片{item['index']}中的{item['label']}；"
            f"用途是{item['purpose']}；{item['preserve_rule']}。"
        )
    return lines


def _scene_continuity_instruction(
    timeline,
    *,
    person_strategy,
    has_real_store_reference,
):
    modes = {
        _text(beat.get("scene_mode")) or "store_reference"
        for beat in timeline
        if isinstance(beat, dict)
    }
    has_store_scene = "store_reference" in modes
    has_life_scene = "generated_life_context" in modes
    person_anchor = (
        "同一人物的身份、脸型、发型、服装和体态保持一致；"
        if person_strategy != "no_people" else
        "全片保持无人状态；"
    )
    if has_store_scene and has_life_scene:
        return (
            "连续性：生活场景与门店镜头用明确硬切，两个空间不融合。"
            f"{person_anchor}生活场景组内部保持衣着、位置、曝光和主光方向连续；"
            "门店镜头组内部保持同一房间、同一服务位、道具位置、曝光和主光方向连续，"
            "相邻门店机位保持服务位同侧、不跨轴。"
        )
    if has_store_scene:
        return (
            "连续性：所有门店镜头发生在同一次到店过程中；"
            f"{person_anchor}同一房间、同一服务位、床品与主要道具位置保持连续，"
            "相邻机位保持服务位同侧、不跨轴。"
        )
    return (
        "连续性：同一生活场景组内保持主体、衣着、位置、曝光和主光方向连续；"
        f"{person_anchor}不同生活场景之间用明确硬切，不融合空间。"
        + (
            "已绑定素材只作为主体参考，不把生成空间宣称为真实门店。"
            if not has_real_store_reference else ""
        )
    )


_AI_GENERATED_PERSON_LABEL = re.compile(
    r"AI\s*生成(?:的)?\s*(?:虚构)?",
    re.IGNORECASE,
)

_MANUAL_SERVICE_ACTION_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"(?:毛巾|床单|盖巾).{0,18}(?:展开|铺|整理|覆盖|拿起|放下|折叠)",
        r"(?:展开|铺|整理|覆盖|拿起|放下|折叠).{0,18}(?:毛巾|床单|盖巾)",
        r"(?:按摩(?!床|房|室|区域|空间)|推拿|开穴|经络护理).{0,18}(?:接触|按压|按揉|移动|操作)",
        r"(?:接触|按压|按揉).{0,18}(?:肩|颈|背|腰|腿|手臂|皮肤)",
        r"(?:精油|油瓶|护理油).{0,18}(?:拿起|放下|取用|倾倒|涂抹)",
        r"(?:艾灸|艾条|艾灸盒|悬灸).{0,18}(?:拿起|放下|移动|操作|靠近)",
    )
)

_CAMERA_DRIVEN_ACTION_PATTERN = re.compile(
    r"(?:镜头|画面|机位).{0,16}"
    r"(?:推进|推近|拉回|拉远|横移|下压|上移|扫过|环绕|移动|切换|切到|聚焦|跟随|停稳|收住)"
    r"|(?:推进|推近|拉回|拉远|横移|下压|上移|扫过|环绕|移动|切换|切到|聚焦|跟随)"
    r".{0,12}(?:镜头|画面|机位)"
)


def _requires_manual_service_operator(beat):
    action = _text(beat.get("primary_action"))
    if any(pattern.search(action) for pattern in _MANUAL_SERVICE_ACTION_PATTERNS):
        return True
    # “毛巾细节向全景展开”描述的可能只是构图变化。明确由镜头或机位
    # 完成的动作不应被误判成需要一双并不存在的手来操作服务物品。
    if _CAMERA_DRIVEN_ACTION_PATTERN.search(action):
        return False
    visual = _text(beat.get("visual"))
    return any(
        pattern.search(visual)
        for pattern in _MANUAL_SERVICE_ACTION_PATTERNS
    )


def _generated_character_execution_text(value, person_strategy):
    text = _text(value)
    if person_strategy != "generated_character":
        return text
    return _AI_GENERATED_PERSON_LABEL.sub(
        "真人实拍画面中的虚构",
        text,
    )


def _service_action_constraints(
    timeline,
    has_anonymous_customer_partial,
    person_strategy,
):
    """Return deterministic, industry-specific stability rules."""
    timeline_text = "；".join(
        f"{_text(beat.get('visual'))}；{_text(beat.get('primary_action'))}"
        for beat in timeline
        if isinstance(beat, dict)
    )
    if person_strategy == "no_people":
        return [
            "动作可执行性：每镜只执行一种镜头运动；空间和物品保持原位，"
            "不自行展开、拿起、按压或移动，全程不出现人物、手部或人影。"
        ]
    constraints = [
        "动作可执行性：每个切镜只完成一个简单主动作，"
        "动作速度均匀，人物、器具和环境在动作前后保持同一身份和位置关系。"
    ]
    if has_anonymous_customer_partial:
        constraints.append(
            "手部归属：店员服务镜头中恰好只有店员的两只手执行动作；"
            "匿名顾客的手臂收起、保持不动或在构图外，不得出现第三只店员手或归属不明的手。"
        )
    if re.search(r"按摩|推拿|按压|按揉|开穴|经络|理疗|护理", timeline_text):
        constraints.append(
            "按摩和护理动作：全片按接触、按压、同向移动、释放形成连续动作链；"
            "每个切镜只完成其中一个阶段，前后状态必须可见不同。"
            "两只手全程完整、不交叉、不快速揉动、不增生手指。"
        )
    if re.search(r"精油|油瓶|护理油", timeline_text):
        constraints.append(
            "精油瓶动作：单镜只允许拿起、放下或展示中的一个动作，"
            "不同时拧盖、倾倒液体或交换容器。"
        )
    if re.search(r"艾灸|艾条|艾灸盒|悬灸", timeline_text):
        constraints.append(
            "艾灸动作：器具与皮肤保持固定安全距离，全程不接触皮肤；"
            "火点小且稳定，不出现夸张明火、火焰突变或灼烧皮肤的画面。"
        )
    if re.search(r"铺巾|床单|毛巾|盖巾|整理床", timeline_text):
        actor = (
            "店员"
            if person_strategy == "brand_person" else
            "分镜中的服务人员"
        )
        constraints.append(
            f"铺巾和床单动作：{actor}的两只手从同一侧完成一次平整动作，"
            "不从画面两边同时出现多双手，床单颜色和方向不变。"
        )
    return constraints


def _timeline_rows(script_json):
    rows = (
        script_json.get("visual_beats")
        if isinstance(script_json.get("visual_beats"), list)
        else []
    )
    if not rows:
        raise ValueError("选中脚本缺少 visual_beats")
    result = []
    previous_end = 0.0
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError("visual_beats 格式无效")
        try:
            start = float(row.get("start_seconds"))
            end = float(row.get("end_seconds"))
        except (TypeError, ValueError) as exc:
            raise ValueError("visual_beats 时间码无效") from exc
        if start < 0 or end <= start or start < previous_end - 0.01:
            raise ValueError("visual_beats 时间码必须连续递增")
        if end > 15.01:
            raise ValueError("visual_beats 不能超过15秒")
        previous_end = end
        result.append({
            "beat_id": _text(row.get("beat_id")) or f"beat_{index}",
            "start_seconds": round(start, 2),
            "end_seconds": round(end, 2),
            "purpose": _text(row.get("purpose")),
            "visual": _text(row.get("visual")),
            "primary_action": _text(
                row.get("primary_action") or row.get("visual")
            ),
            "scene_mode": (
                _text(row.get("scene_mode")) or "store_reference"
            ),
            "camera": _text(row.get("camera")),
            "dialogue_segment_ids": [
                _text(item)
                for item in (
                    row.get("dialogue_segment_ids")
                    if isinstance(row.get("dialogue_segment_ids"), list)
                    else []
                )
                if _text(item)
            ],
            "asset_requirement_ids": [
                _text(item)
                for item in (
                    row.get("asset_requirement_ids")
                    if isinstance(row.get("asset_requirement_ids"), list)
                    else []
                )
                if _text(item)
            ],
            "sound_continuity": _text(row.get("sound_continuity")),
        })
    if previous_end < 14.5:
        raise ValueError("visual_beats 必须覆盖到15秒结尾")
    return result


def _dialogue_rows(script_json):
    rows = (
        script_json.get("dialogue_segments")
        if isinstance(script_json.get("dialogue_segments"), list)
        else []
    )
    if not rows:
        raise ValueError("选中脚本缺少 dialogue_segments")
    result = []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not _text(row.get("exact_text")):
            raise ValueError("dialogue_segments 格式无效")
        result.append({
            "segment_id": (
                _text(row.get("segment_id")) or f"dialogue_{index}"
            ),
            "speaker_role": _text(row.get("speaker_role")),
            "visibility": _text(row.get("visibility")),
            "exact_text": _text(row.get("exact_text")),
            "delivery": _text(row.get("delivery")),
            "start_at_hint": row.get("start_at_hint"),
        })
    return result


def _binding_rows(asset_plan, asset_bindings, model_profile):
    plan_requirements = {
        _text(item.get("requirement_id")): item
        for item in (
            asset_plan.get("requirements")
            if isinstance(asset_plan.get("requirements"), list)
            else []
        )
        if isinstance(item, dict) and _text(item.get("requirement_id"))
    }
    rows = (
        asset_bindings.get("bindings")
        if isinstance(asset_bindings, dict)
        and isinstance(asset_bindings.get("bindings"), list)
        else []
    )
    maximum = max(
        1,
        int((model_profile or {}).get("max_reference_images") or 1),
    )
    if len(rows) > maximum:
        raise ValueError(
            f"这条脚本需要 {len(rows)} 张参考图，当前模型最多支持 {maximum} 张"
        )
    reference_map = []
    seen_indexes = set()
    seen_assets = set()
    for expected_index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError("asset_bindings 格式无效")
        reference_index = int(
            row.get("reference_index") or expected_index
        )
        if reference_index != expected_index or reference_index in seen_indexes:
            raise ValueError("参考图编号必须从1开始连续且与提交顺序一致")
        asset_id = int(row.get("asset_id") or 0)
        if asset_id <= 0 or asset_id in seen_assets:
            raise ValueError("参考素材标识无效或重复")
        requirement_id = _text(row.get("requirement_id"))
        requirement = plan_requirements.get(requirement_id)
        if not requirement:
            raise ValueError("参考素材没有对应脚本素材位")
        seen_indexes.add(reference_index)
        seen_assets.add(asset_id)
        reference_map.append({
            "index": reference_index,
            "requirement_id": requirement_id,
            "asset_id": asset_id,
            "kind": _text(row.get("kind")),
            "label": (
                _text(row.get("label"))
                or _text(requirement.get("label"))
            ),
            "purpose": (
                _text(row.get("purpose"))
                or _text(requirement.get("purpose"))
            ),
            "preserve_rule": _reference_preserve_rule(row),
            "used_by_visual_beats": list(
                row.get("used_by_visual_beats")
                or requirement.get("used_by_visual_beats")
                or []
            ),
        })
    required_count = sum(
        max(1, int(item.get("count") or 1))
        for item in plan_requirements.values()
        if item.get("required") is not False
    )
    if len(reference_map) != required_count:
        raise ValueError("参考素材数量与脚本素材位不一致")
    return reference_map


def compile_local_life_seedance_video(
    script_json,
    asset_plan,
    asset_bindings,
    model_profile,
    storyboard=None,
    bound_assets=None,
):
    """Compile one selected script into one 15-second Seedance request.

    Existing four-argument callers keep using the script's rough visual beats.
    New callers may pass the independently generated, material-aware storyboard.
    This function never calls a language model and never rewrites dialogue.
    """
    script_json = script_json if isinstance(script_json, dict) else {}
    asset_plan = asset_plan if isinstance(asset_plan, dict) else {}
    model_profile = model_profile if isinstance(model_profile, dict) else {}
    if script_json.get("generation_mode") != "single_task":
        raise ValueError("当前脚本不是15秒单任务结构")
    duration = int(script_json.get("duration_seconds") or 0)
    if duration != 15:
        raise ValueError("常规引流单任务必须为15秒")
    dialogue = _dialogue_rows(script_json)
    reference_map = _binding_rows(
        asset_plan,
        asset_bindings,
        model_profile,
    )
    person_strategy = _text(
        (asset_plan.get("person") or {}).get("strategy")
        if isinstance(asset_plan.get("person"), dict) else ""
    )
    if person_strategy not in (
        "brand_person", "generated_character", "no_people",
    ):
        person_strategy = "brand_person" if any(
            item.get("kind") == "person" for item in reference_map
        ) else "no_people"
    has_real_store_reference = any(
        item.get("kind") == "scene"
        and item.get("requirement_id") != "generated_story_frame"
        for item in reference_map
    )
    has_generated_story_frame = any(
        item.get("requirement_id") == "generated_story_frame"
        for item in reference_map
    )
    normalized_storyboard = None
    if storyboard is not None:
        concrete_assets = (
            bound_assets
            if isinstance(bound_assets, list)
            else _synthetic_bound_assets(reference_map)
        )
        normalized_storyboard = validate_local_life_storyboard(
            storyboard,
            script_json,
            asset_plan,
            asset_bindings,
            concrete_assets,
            model_profile,
        )
        timeline = _storyboard_timeline_rows(normalized_storyboard)
    else:
        timeline = _timeline_rows(script_json)
    has_anonymous_customer_partial = (
        person_strategy == "brand_person"
        and script_allows_anonymous_customer_partial(script_json)
        and any(
            is_anonymous_customer_partial(
                f"{beat['visual']}；{beat['primary_action']}"
            )
            for beat in timeline
        )
    )
    known_segment_ids = {item["segment_id"] for item in dialogue}
    known_requirement_ids = {
        item["requirement_id"] for item in reference_map
    }
    for beat in timeline:
        if (
            normalized_storyboard is None
            and any(
                segment_id not in known_segment_ids
                for segment_id in beat["dialogue_segment_ids"]
            )
        ):
            raise ValueError("画面节奏引用了不存在的台词段")
        if any(
            requirement_id not in known_requirement_ids
            for requirement_id in beat["asset_requirement_ids"]
        ):
            raise ValueError("画面节奏引用了没有绑定的素材位")

    reference_lines = _compact_reference_lines(reference_map)
    spoken_text = "".join(item["exact_text"] for item in dialogue)
    brand_person_reference = next(
        (
            item for item in reference_map
            if item.get("kind") == "person"
        ),
        None,
    )
    timeline_lines = []
    for beat in timeline:
        visual_text = _generated_character_execution_text(
            beat["visual"],
            person_strategy,
        )
        primary_action_text = _generated_character_execution_text(
            beat["primary_action"],
            person_strategy,
        )
        references = [
            item["index"]
            for item in reference_map
            if item["requirement_id"] in beat["asset_requirement_ids"]
        ]
        needs_manual_operator = _requires_manual_service_operator(beat)
        if person_strategy == "no_people" and needs_manual_operator:
            raise ValueError(
                "no_people 分镜包含需要人物操作的服务动作，请改成镜头运动或空间展示"
            )
        manual_operator_reference = (
            brand_person_reference
            if person_strategy == "brand_person"
            and needs_manual_operator
            and brand_person_reference is not None
            else None
        )
        if (
            manual_operator_reference is not None
            and manual_operator_reference["index"] not in references
        ):
            references.append(manual_operator_reference["index"])
            references.sort()
        reference_text = (
            " + ".join(
                _reference_alias(item)
                for item in reference_map
                if item["index"] in references
            )
            or "文字生成场景"
        )
        if normalized_storyboard is not None:
            visible_reference_items = "、".join(
                (
                    f"参考图{item['index']}（{item['label']}）"
                    for item in reference_map
                    if item["requirement_id"]
                    in beat["visible_person_requirement_ids"]
                )
            )
            generated_roles = visible_person_roles(
                f"{visual_text}；{primary_action_text}"
            )
            has_visible_generated_person = bool(
                person_strategy == "generated_character"
                and any(generated_roles.values())
            )
            has_anonymous_partial_in_beat = bool(
                person_strategy == "brand_person"
                and has_anonymous_customer_partial
                and is_anonymous_customer_partial(
                    f"{visual_text}；{primary_action_text}"
                )
            )
            if visible_reference_items and has_anonymous_partial_in_beat:
                visible_reference_text = (
                    f"{visible_reference_items}；另有一位匿名成年顾客局部入画"
                    "（无身份参考图、全程不露脸）"
                )
            elif visible_reference_items:
                visible_reference_text = visible_reference_items
            elif has_visible_generated_person:
                visible_reference_text = (
                    "文字生成的虚构真人清晰出镜（无人物参考图）"
                )
            elif has_anonymous_partial_in_beat:
                visible_reference_text = (
                    "一位匿名成年顾客局部入画（无身份参考图、全程不露脸）"
                )
            elif manual_operator_reference is not None:
                visible_reference_text = (
                    f"{_reference_alias(manual_operator_reference)}的双手局部入画，"
                    "脸部不入画"
                )
            else:
                visible_reference_text = "没有人物主体"
            spoken_instructions = []
            for phrase in beat["spoken_phrases"]:
                spoken_instructions.append(
                    _spoken_instruction(
                        phrase,
                        speaker_visible=bool(
                            beat["visible_person_requirement_ids"]
                            or has_visible_generated_person
                        ),
                        force_voice_over=(
                            person_strategy == "no_people"
                        ),
                    )
                )
            sound_text = (
                "；".join(spoken_instructions)
                or "不新增台词，只保留连续环境声"
            )
            action_text = (
                visual_text
                if visual_text == primary_action_text
                else (
                    f"{visual_text}；主体动作："
                    f"{primary_action_text}"
                )
            )
            if manual_operator_reference is not None:
                action_text = (
                    f"{_reference_alias(manual_operator_reference)}的双手作为动作主体；"
                    f"{action_text}"
                )
            timeline_lines.append(
                f"镜头{len(timeline_lines) + 1}｜"
                f"{beat['start_seconds']:.1f}-{beat['end_seconds']:.1f}秒｜"
                f"镜头：{_camera_instruction(beat['camera'])}｜"
                f"主体：{reference_text}；{action_text}｜"
                f"出镜：{visible_reference_text}｜"
                f"声音：{sound_text}；{beat['sound_continuity']}｜"
                f"转场：{_transition_instruction(beat['transition'])}"
            )
            continue
        beat_dialogue = [
            item for item in dialogue
            if item["segment_id"] in beat["dialogue_segment_ids"]
        ]
        sound_text = "；".join(
            _spoken_instruction(
                item,
                speaker_visible=True,
                force_voice_over=(person_strategy == "no_people"),
            )
            for item in beat_dialogue
        ) or "不新增台词，只保留连续环境声"
        timeline_lines.append(
            f"镜头{len(timeline_lines) + 1}｜"
            f"{beat['start_seconds']:.1f}-{beat['end_seconds']:.1f}秒｜"
            f"镜头：{beat['camera']}｜主体：{reference_text}；"
            f"{visual_text}；主动作：{primary_action_text}｜"
            f"声音：{sound_text}；{beat['sound_continuity']}"
        )

    if person_strategy == "generated_character":
        generated_person_fidelity = (
            "人物视觉风格必须是真人实拍纪实摄影：现实中国城市生活中的成年人物，"
            "具有真实皮肤纹理、自然五官比例、毛发、衣料、光影和人体动作；"
            "年龄、职业与身体状态严格服从镜头文字，产后女性不得出现孕肚；"
            "虚构只代表不绑定真实个人身份，不代表动画或虚拟造型。"
        )
        generated_person_identity = (
            "人物规则：只保留 AI 参考画面中已经确认的虚构人物组合，逐一保持"
            "脸型、发型、服装、年龄感、体态和角色关系连续；不同角色必须明显不同，"
            "不得共用同一张脸或复制成克隆人；不绑定任何真实个人身份。"
            if has_generated_story_frame else
            "人物规则：只生成锁定脚本和分镜明确需要的最少数量虚构成年人；"
            "同一角色跨镜头保持脸型、发型、服装、年龄感和体态连续，不同角色"
            "必须明显不同，不得共用同一张脸；不绑定任何真实个人身份。"
        )
        person_direction = generated_person_fidelity + generated_person_identity
        extra_person_constraint = "不得新增参考画面或锁定分镜之外的人物、路人、镜中人影或多余人体局部"
        identity_constraint = "不得换脸、换发型、换装、交换角色，不得复制脸、克隆人或制造双胞胎感"
        visual_style_constraint = (
            "不得使用动漫、二次元、卡通、插画、手绘、3D 动画、CG 渲染、"
            "游戏建模、黏土或塑料玩偶质感；人物必须保持真人实拍摄影效果"
        )
    elif person_strategy == "brand_person":
        if has_anonymous_customer_partial:
            person_direction = (
                "人物规则：已绑定参考人物只扮演本店店员、店长或技师，绝不扮演顾客；"
                "全片只允许一位与店员明显不同的匿名成年顾客，只在分镜明确要求时以背影、"
                "肩颈、手臂或身体局部入画。顾客跨镜保持相同肤色、发型或遮挡方式、"
                "衣着或盖巾、服务位置和身体朝向，已进入服务姿态后不换床位或座位；"
                "顾客全程不露脸、不对口型、不穿店员服装。"
                "台词标为voice_over时清晰出镜人物不对口型。"
            )
            extra_person_constraint = (
                "全片总人数最多两人：一位已绑定店员和一位匿名顾客；"
                "不得出现第二位顾客、其他店员、路人、镜中人影或归属不明的人体局部"
            )
            identity_constraint = (
                "不得改变参考人物身份，不得让店员参考人物扮演顾客，不得复制人物、"
                "克隆同一张脸、交换角色或改变匿名顾客的身体朝向"
            )
        else:
            person_direction = (
                "人物规则：只使用已绑定统一人物作为清晰主要人物；台词标为"
                "voice_over 时人物不对口型，只承担脚本要求的状态与服务动作。"
            )
            extra_person_constraint = "不得新增任何未绑定人物、路人、镜中人影或人体局部"
            identity_constraint = "不得改变参考人物身份，不得复制人物或交换角色"
        visual_style_constraint = "不得把参考人物改成动漫、卡通、插画、3D 或 CG 造型"
    else:
        person_direction = "人物规则：全程无人出镜，不出现人脸、手部、身体、人影或镜中倒影。"
        extra_person_constraint = "不得出现人物、真人手部、身体、路人、人影或镜中倒影"
        identity_constraint = "不得把场景物品误生成人体或人脸"
        visual_style_constraint = ""

    scene_continuity = _scene_continuity_instruction(
        timeline,
        person_strategy=person_strategy,
        has_real_store_reference=has_real_store_reference,
    )
    rhythm_direction = (
        "动作与镜头：每镜只使用该镜指定的一种运镜，空间和物品不自行移动；"
        "每次切换都带来新的空间信息。"
        if person_strategy == "no_people" else
        "动作与镜头：每镜只完成一个可见主动作，只使用该镜指定的一种运镜；"
        "下一镜承接前一镜动作后的状态，每次切换都带来新的动作阶段或服务信息。"
    )
    if has_anonymous_customer_partial:
        rhythm_direction += (
            "最后一镜必须保留店员或同一位顾客，并以手离开、肩背下沉、"
            "盖巾被轻轻整理等可见结果动作收尾；不得切到无人房间、空护理床、"
            "单独用品或保持静止的热敷包。"
        )
    service_action_constraints = _service_action_constraints(
        timeline,
        has_anonymous_customer_partial,
        person_strategy,
    )
    photography_direction = (
        "摄影：真实手机摄影，自然室内光与原本白平衡，材质与暗部细节清楚；"
        "保持参考场景的主要色彩，不添加舞台光、霓虹光或模板化商业调色。"
        if person_strategy == "no_people" else
        "摄影：真实手机摄影，自然室内光与原本白平衡，肤色自然、暗部有细节；"
        "保持参考场景的主要色彩，不添加舞台光、霓虹光或模板化商业调色。"
    )
    sound_direction = (
        "声音执行：所有台词只用画外音，画面内无人发声或对口型。"
        "跨镜声音按镜头行连续播放；台词说完后只保留自然环境声，"
        "不添加背景音乐。"
        if person_strategy == "no_people" else
        "声音执行：画外音不驱动画面人物口型；镜内原声只由对应人物说。"
        "跨镜声音按镜头行连续播放；台词说完后只保留自然环境声和克制动作声，"
        "不添加背景音乐。"
    )

    negative_constraints = [
        "不得生成任何字幕、标题、价格贴纸、团购卡、二维码、Logo、水印、界面或结尾卡",
        "不得添加背景音乐，保留人物原声和自然环境声",
        extra_person_constraint,
        identity_constraint,
        *([
            "人物服务过程不得用无人房间、空护理床、单独用品或静止器具作为结尾"
        ] if has_anonymous_customer_partial else []),
        *([visual_style_constraint] if visual_style_constraint else []),
        (
            "不得改造真实门店布局或凭空扩建空间"
            if has_real_store_reference else
            "不得把 AI 生成空间宣称为真实门店"
        ),
        "不得生成畸形手指、脸部漂移、身份跳变、闪烁或无动机跳切",
        "不得改写、增删或重复台词，不得补充价格、疗效、福利、资质或案例",
    ]
    prompt = "\n".join((
        "任务：生成一条15秒、9:16竖屏、真实手机纪实摄影的门店团购短片，"
        f"按顺序完成{len(timeline)}个连续镜头并生成原生中文音频。"
        "第0帧直接进入首个动作或声音，不插入定场空镜。",
        "",
        "素材绑定（素材编号与输入图片顺序一致）：",
        *reference_lines,
        "",
        person_direction,
        scene_continuity,
        rhythm_direction,
        *service_action_constraints,
        photography_direction,
        "",
        "镜头顺序（台词已分配到对应镜头，逐字说且全片只说一次）：",
        *timeline_lines,
        "",
        sound_direction,
        "最终限制：不要生成字幕、标题、价格贴纸、团购卡、二维码、Logo、水印、"
        "界面或结尾卡；不要新增人物、复制人物、改造真实门店或补充未确认的价格、"
        "疗效、福利、资质与案例；避免畸形手指、脸部漂移、身份跳变、闪烁和无动机跳切。",
    ))
    spoken_character_count = len(re.sub(
        r"[\s，。！？；、,.!?;：:“”‘’\"'（）()《》—-]+",
        "",
        spoken_text,
    ))
    # A material-aware storyboard has already validated every phrase against
    # its concrete shot duration.  Do not reject that verified allocation a
    # second time with the legacy whole-script 56-character estimate.
    if normalized_storyboard is None and spoken_character_count > 65:
        raise ValueError(
            f"15秒锁定台词共 {spoken_character_count} 个字，超过65字兜底上限"
        )
    warnings = []
    if normalized_storyboard is None and spoken_character_count > 56:
        warnings.append(
            f"锁定台词共 {spoken_character_count} 个字，旧流程口播节奏较快"
        )
    model_name = (
        _text(model_profile.get("model"))
        or "doubao-seedance-2-0-260128"
    )
    media = [
        {
            "index": item["index"],
            "asset_id": item["asset_id"],
            "requirement_id": item["requirement_id"],
            "kind": item["kind"],
            "role": item["label"],
        }
        for item in reference_map
    ]
    result = {
        "adapter": LOCAL_LIFE_PROMPT_ADAPTER,
        "model_profile": (
            _text(model_profile.get("id")) or "seedance-2.0"
        ),
        "validation": {
            "status": "warning" if warnings else "ok",
            "errors": [],
            "warnings": warnings,
        },
        "reference_map": reference_map,
        "timeline": timeline,
        "video_prompt": prompt,
        "negative_constraints": negative_constraints,
        "provider_parameters": {
            "profile_id": (
                _text(model_profile.get("id")) or "seedance-2.0"
            ),
            "model": model_name,
            "ratio": "9:16",
            "resolution": "720p",
            "duration": 15,
            "generate_audio": True,
        },
        "estimated_billable_seconds": 15,
        "requests": [{
            "shot_order": 1,
            "duration": 15,
            "mode": (
                "C 素材后导演分镜"
                if normalized_storyboard is not None else
                "C 常规本地生活引流"
            ),
            "input": {
                "prompt": prompt,
                "negative_prompt": "，".join(negative_constraints),
                "parameters": {
                    "model": model_name,
                    "ratio": "9:16",
                    "resolution": "720p",
                    "duration": 15,
                    "generate_audio": True,
                },
                "media": media,
            },
        }],
        "postprocess_plan": [],
    }
    if normalized_storyboard is not None:
        result["storyboard"] = json.loads(json.dumps(
            normalized_storyboard,
            ensure_ascii=False,
        ))
        result["storyboard_version"] = normalized_storyboard[
            "storyboard_version"
        ]
    return result
