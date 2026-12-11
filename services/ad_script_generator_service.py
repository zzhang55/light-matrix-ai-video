"""Generate store-ad scripts from service-owned contracts and prompts."""

import json
import re
from decimal import Decimal, InvalidOperation

from services.creative_universe_service import (
    default_creative_card,
    modules_by_ids,
    normalize_creation_mode,
    normalize_target_duration,
)
from services.text_model_client import chat_json, config as llm_config
from services.massage_script_service import (
    MASSAGE_C_END_SCRIPT_PACK,
    MASSAGE_C_END_SCRIPT_ROUTES,
    MASSAGE_CTA_FORBIDDEN_PHRASES,
    load_massage_script_contract,
    massage_cta_route,
    massage_visual_route,
    massage_script_strategy_metadata,
    select_massage_script_routes,
    upgrade_massage_candidate,
    validate_massage_candidate_quality,
)

MASSAGE_COPY_REQUEST_TIMEOUT_SECONDS = 40
MASSAGE_COPY_TOTAL_TIMEOUT_SECONDS = 50
MASSAGE_COPY_QUEUE_TIMEOUT_SECONDS = 8


class _CampaignCTAValidationError(ValueError):
    """A vague ending must fail locally without spending a repair call."""

_CAMPAIGN_SERVICE_ROOTS = (
    "推拿", "按摩", "spa", "开背", "开穴", "热敷", "艾灸",
    "刮痧", "拔罐", "足疗", "足浴", "采耳", "耳疗", "头疗",
    "理疗", "护理", "调理", "排毒", "疏通", "清洁", "补水",
    "芳疗", "水疗", "光疗", "修脚", "正骨", "拉伸", "汗蒸",
    "熏蒸", "洗浴", "搓澡", "美容", "美甲", "美睫",
)

VIDEO_GOALS = {
    "ip_building": "人物 IP / 同行共情：重点是人物观点、专业态度、真实工作状态、行业真话，不急着卖项目。",
    "project_ad": "生成项目广告：重点是强钩子、项目卖点、记忆点和广告创意。",
    "store_traffic": "做到店引流：重点是新客、上新、附近用户、预约到店。",
}

# V5: 三类视频方向的镜头 Profile
CAMERA_PROFILES = {
    "ip_building": {
        "visual_style": "真实工作记录 + 观点表达，不像硬广",
        "camera": "侧前方中景，轻微手持推进，结尾停在表情",
        "action_pool": ["整理工具后停下抬眼", "检查预约本后说原则", "准备护理床后看镜头", "擦拭仪器后停顿"],
        "ending": "观点记忆点，不硬卖",
        "tone": "可信、真实、有态度",
    },
    "project_ad": {
        "visual_style": "强钩子本地生活广告，有打断感",
        "camera": "开场快速推近，中段轻微侧移，结尾近景收口",
        "action_pool": ["抬手暂停", "轻轻推回项目卡", "指向服务区", "拿起简单道具后看镜头", "停顿半秒后邀请预约"],
        "ending": "预约转化，看向镜头停顿半秒",
        "tone": "有广告事件感，第一秒必须发生可见动作",
    },
    "store_traffic": {
        "visual_style": "低门槛到店邀请，像本地生活口播",
        "camera": "接待区中景，轻微横移带出空间，结尾温和近景",
        "action_pool": ["从接待区转身", "侧身让出咨询位", "指向门店入口", "做出先来看看手势"],
        "ending": "低压力行动邀请，给具体下一步",
        "tone": "温和、低门槛、不像硬广",
    },
}

DURATION_TIERS = [
    {
        "duration_tier": 20,
        "duration_label": "20s 标准转化广告",
        "structure": "异常事件 → 一次升级 → 产品转折 → 记忆收口",
        "shot_count": 3,
    },
    {
        "duration_tier": 30,
        "duration_label": "30s 完整种草/引流广告",
        "structure": "钩子 → 场景 → 解释 → 信任理由 → CTA",
        "shot_count": 4,
    },
    {
        "duration_tier": 40,
        "duration_label": "40s 完整微剧情广告",
        "structure": "世界建立 → 连续升级 → 产品介入 → 二次转折 → 品牌余韵",
        "shot_count": 5,
    },
]


def _idea_duration_tier(duration):
    duration = normalize_target_duration(duration)
    return next(item for item in DURATION_TIERS if item["duration_tier"] == duration)

AD_TEMPLATES = {
    "service_boundary": {
        "goal": "ip_building",
        "name": "敢说不的专业",
        "hook": "你一进门就想做最贵的？我先拦一下。",
        "structure": "顾客想马上消费 → 人物先拒绝 → 解释专业边界 → 人设记忆句",
        "sample": "你一进门就想做最贵的？我先拦一下。能先判断，再成交，这才是专业。",
        "visual": "店长站在服务区，先抬手示意暂停，再指向观察区域，最后认真看向镜头表达态度。",
    },
    "customer_misread": {
        "goal": "ip_building",
        "name": "顾客误会我了",
        "hook": "顾客以为我在劝她消费。",
        "structure": "顾客误会 → 人物解释真实用意 → 价值观落点 → 评论触发",
        "sample": "顾客以为我在劝她消费，其实我是在帮她少选错一次。",
        "visual": "店长在护理床旁先轻轻摇头，再整理服务用品，最后看向镜头像解释一个真实误会。",
    },
    "backstage_rule": {
        "goal": "ip_building",
        "name": "开工前的规矩",
        "hook": "我每天开工前只看一件事。",
        "structure": "开工动作 → 门店规矩 → 专业判断 → 人设收尾",
        "sample": "我每天开工前只看一件事：今天这个项目，该不该马上开始。",
        "visual": "店长在门店服务区整理工具或护理用品，随后停下动作，认真看向镜头说出自己的规矩。",
    },
    "peer_signal": {
        "goal": "ip_building",
        "name": "同行一听就懂",
        "hook": "同行都懂。",
        "structure": "同行暗号 → 行业真实难点 → 人物态度 → 共鸣结尾",
        "sample": "同行都懂，最难的不是把项目卖出去，是把不适合的先拦住。",
        "visual": "店长停下手中工作，像对同行说一句真心话，结尾轻轻点头。",
    },
    "refuse_to_sell": {
        "goal": "project_ad",
        "name": "拒绝成交广告",
        "hook": "你要马上做？我先不同意。",
        "structure": "顾客要成交 → 店长拒绝 → 说出适配理由 → 预约判断",
        "sample": "你要马上做？我先不同意。这个项目不是不能做，是要先看你适不适合。",
        "visual": "店长站在护理床旁突然抬手暂停，随后指向服务区域，最后看向镜头邀请到店判断。",
    },
    "wrong_order": {
        "goal": "project_ad",
        "name": "顺序错了",
        "hook": "别急着换项目，可能只是顺序错了。",
        "structure": "痛点或犹豫 → 顺序纠正 → 主推项目位置 → 到店安排",
        "sample": "别急着换项目，可能只是顺序错了。先把基础状态看明白，再安排。",
        "visual": "店长面对镜头认真提醒，先做停止手势，再指向护理床或服务用品。",
    },
    "talking_product": {
        "goal": "project_ad",
        "name": "产品替你开口",
        "hook": "这个产品要是会说话。",
        "structure": "产品拟人钩子 → 不急着买 → 适配理由 → 预约咨询",
        "sample": "这个产品要是会说话，第一句一定是：先别买，先看你需不需要。",
        "visual": "店长站在产品或护理区域旁，先指向产品素材，再看向镜头提醒，最后邀请到店咨询。",
    },
    "one_sentence_offer": {
        "goal": "project_ad",
        "name": "一句话卖点",
        "hook": "这次主推不讲复杂。",
        "structure": "一句话钩子 → 核心利益 → 主推项目 → 预约行动",
        "sample": "这次主推不讲复杂，就一句话：先判断，再安排，少花冤枉钱。",
        "visual": "店长面对镜头先做一个简短停顿手势，再指向服务区域，最后点头邀请预约。",
    },
    "first_visit_guard": {
        "goal": "store_traffic",
        "name": "新客别急着买",
        "hook": "第一次来，别急着办卡买大项目。",
        "structure": "新客拦截 → 降低决策压力 → 到店判断 → 预约",
        "sample": "第一次来，别急着办卡买大项目。先到店看清楚，再决定怎么做。",
        "visual": "店长面向镜头摆手提醒，随后指向护理床和接待区域，最后做预约邀请动作。",
    },
    "today_slot": {
        "goal": "store_traffic",
        "name": "今天刚好有空位",
        "hook": "今天还有一个空位。",
        "structure": "即时空位 → 到店理由 → 先判断 → 预约",
        "sample": "今天还有一个空位，适合先来做基础判断。别乱选，到店我先帮你看。",
        "visual": "店长站在接待区或服务区，先看向镜头像提醒今天可约，再指向服务区域邀请到店。",
    },
    "seasonal_need": {
        "goal": "store_traffic",
        "name": "最近正需要",
        "hook": "最近状态容易反复。",
        "structure": "时段痛点 → 不拖延提醒 → 到店判断 → 预约",
        "sample": "最近状态容易反复，别等难受了才处理。先到店看一次，再安排。",
        "visual": "店长面对镜头提出近期提醒，随后指向护理床或服务区域，最后微笑点头邀请预约。",
    },
    "new_project_trial": {
        "goal": "store_traffic",
        "name": "上新先试一次",
        "hook": "新项目别急着冲套餐。",
        "structure": "上新提醒 → 先试一次 → 适配判断 → 预约",
        "sample": "新项目别急着冲套餐。先试一次，看看适不适合你，再决定。",
        "visual": "店长站在产品或护理区域旁，先指向产品素材或服务区域，再看向镜头邀请试一次。",
    },
}


def template_hint(template_id):
    return AD_TEMPLATES.get(str(template_id or "").strip()) or AD_TEMPLATES["refuse_to_sell"]


def _extract_json(raw):
    parsed = _extract_json_object(raw)
    if isinstance(parsed, dict) and isinstance(parsed.get("shots"), list):
        return parsed
    raise ValueError("模型没有返回可解析的广告脚本 JSON")


def _extract_json_object(raw):
    value = str(raw or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", value, re.S)
    candidates = [fenced.group(1)] if fenced else []
    candidates.append(value)
    decoder = json.JSONDecoder()
    for candidate in candidates:
        for match in re.finditer(r"\{", candidate):
            try:
                parsed, _ = decoder.raw_decode(candidate[match.start():])
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue
    raise ValueError("模型没有返回可解析的 JSON")


def _chat_json(
    prompt,
    system,
    max_tokens=1800,
    temperature=0.85,
    *,
    thinking_type=None,
    timeout_seconds=None,
    max_attempts=None,
    retry_categories=None,
    total_timeout_seconds=None,
    queue_timeout_seconds=None,
):
    content, _ = chat_json(
        [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        max_tokens=max_tokens,
        temperature=temperature,
        thinking_type=thinking_type,
        timeout_seconds=timeout_seconds,
        max_attempts=max_attempts,
        retry_categories=retry_categories,
        total_timeout_seconds=total_timeout_seconds,
        queue_timeout_seconds=queue_timeout_seconds,
    )
    return content


def _default_template_for_goal(video_goal, ad_kind="project"):
    if video_goal == "ip_building":
        return "service_boundary"
    if video_goal == "store_traffic":
        return "first_visit_guard"
    return "talking_product" if ad_kind == "product" else "refuse_to_sell"


def _allowed_templates_for_goal(video_goal, ad_kind="project"):
    allowed = {key for key, value in AD_TEMPLATES.items() if value.get("goal") == video_goal}
    if video_goal == "project_ad" and ad_kind == "product":
        allowed.add("talking_product")
    return allowed or {_default_template_for_goal(video_goal, ad_kind)}


NO_PERSON_VISUAL_TERMS = (
    "人物", "店长", "店员", "顾问", "老板", "顾客", "模特", "真人", "人脸", "出镜",
    "身体", "人体", "肢体", "手", "双手", "手部", "手掌", "手腕", "手臂", "手指",
    "抬手", "手势", "手拿", "手持", "拿起", "倒影", "人影", "剪影", "背影",
)


NO_PERSON_VISIBLE_IDEA_FIELDS = (
    "duration_label",
    "suggested_structure",
    "target_audience",
    "title",
    "customer_tension",
    "core_selling_point",
    "safe_expression",
    "creative_mechanism",
    "world_setting",
    "visual_hook",
    "product_role",
    "first_hook",
    "why_this_works",
)


def _assert_no_person_idea(idea):
    """Reject ideas whose visible concept still depends on a human performer."""
    # risk_notes is deliberately excluded: notes such as "禁止人物出镜" are
    # safety instructions rather than content that will appear in the video.
    visible_text = " ".join(str(idea.get(key, "")) for key in NO_PERSON_VISIBLE_IDEA_FIELDS)
    term = next((value for value in NO_PERSON_VISUAL_TERMS if value in visible_text), None)
    if term:
        raise ValueError(f"无人物创意仍包含人物画面词：{term}")


def _no_person_safe_text(value, fallback=""):
    """Remove performer-dependent wording while keeping the selected world DNA."""
    text = str(value or "").strip()
    for term in sorted(NO_PERSON_VISUAL_TERMS, key=len, reverse=True):
        text = text.replace(term, "")
    text = re.sub(r"[、，；：]{2,}", "，", text)
    text = re.sub(r"\s+", " ", text).strip(" 、，；：")
    return text or str(fallback or "").strip()


def _normalize_idea(
    raw,
    ad_kind,
    object_name,
    *,
    video_goal="project_ad",
    presenter_mode="platform",
    target_duration=30,
    creation_mode="standard",
    creative_module_ids=None,
    creative_card=None,
):
    """Normalize one idea for both batch candidates and the legacy 3-idea call."""
    if not isinstance(raw, dict):
        raise ValueError("广告想法格式不正确")
    tier = _idea_duration_tier(target_duration)
    creation_mode = normalize_creation_mode(creation_mode)
    creative_module_ids = [str(value) for value in (creative_module_ids or []) if str(value).strip()]
    allowed = _allowed_templates_for_goal(video_goal, ad_kind)
    default_template = _default_template_for_goal(video_goal, ad_kind)
    raw_module_ids = raw.get("creative_module_ids") if isinstance(raw.get("creative_module_ids"), list) else creative_module_ids
    item = {
        "duration_tier": tier["duration_tier"],
        "duration_label": tier["duration_label"],
        "suggested_structure": str(raw.get("suggested_structure") or tier["structure"]).strip(),
        "target_audience": str(raw.get("target_audience", "")).strip(),
        "generation_difficulty": str(
            raw.get("generation_difficulty") or ("medium" if tier["duration_tier"] < 40 else "high")
        ).strip(),
        "ad_kind": ad_kind,
        "creation_mode": creation_mode,
        "creative_module_ids": [str(value) for value in raw_module_ids if str(value).strip()],
        "title": str(raw.get("title", "")).strip(),
        "customer_tension": str(raw.get("customer_tension", "")).strip(),
        "core_selling_point": str(raw.get("core_selling_point", "")).strip(),
        "safe_expression": str(raw.get("safe_expression", "")).strip(),
        "creative_mechanism": str(raw.get("creative_mechanism", "")).strip(),
        "world_setting": str(raw.get("world_setting", "")).strip(),
        "visual_hook": str(raw.get("visual_hook", "")).strip(),
        "product_role": str(raw.get("product_role", "")).strip(),
        "first_hook": str(raw.get("first_hook", "")).strip(),
        "why_this_works": str(raw.get("why_this_works", "")).strip(),
        "recommended_template": str(raw.get("recommended_template", "")).strip(),
        "required_assets": raw.get("required_assets") if isinstance(raw.get("required_assets"), list) else ["person", "scene"],
        "risk_notes": raw.get("risk_notes") if isinstance(raw.get("risk_notes"), list) else [],
    }
    if creation_mode == "creative" and isinstance(creative_card, dict):
        item["creative_card"] = json.loads(json.dumps(creative_card, ensure_ascii=False))
    if item["recommended_template"] not in allowed:
        item["recommended_template"] = default_template
    if not item["visual_hook"]:
        item["visual_hook"] = item["first_hook"]
    if not item["world_setting"]:
        item["world_setting"] = item["creative_mechanism"]
    if not item["product_role"]:
        item["product_role"] = {
            "ip_building": "人物是故事里的主角和观点来源",
            "store_traffic": "门店是低压力到店理由的发生地",
        }.get(video_goal, "故事里的解决方案或选择依据")
    if presenter_mode == "none":
        item["required_assets"] = ["product"]
        item["recommended_template"] = "talking_product"
        item["product_role"] = item["product_role"] or "产品或仪器是唯一视觉主体"
        _assert_no_person_idea(item)
    elif video_goal == "project_ad" and ad_kind == "product":
        item["required_assets"] = list(dict.fromkeys([*item["required_assets"], "product"]))
    if not (item["title"] and item["core_selling_point"] and item["first_hook"] and item["creative_mechanism"]):
        raise ValueError("广告想法缺少标题、宣传点或钩子")
    return item


def _validate_ideas(
    content,
    ad_kind,
    object_name,
    video_goal="project_ad",
    presenter_mode="platform",
    target_duration=30,
    creation_mode="standard",
    creative_module_ids=None,
    creative_card=None,
):
    ideas = content.get("ideas") if isinstance(content, dict) else None
    if not isinstance(ideas, list) or len(ideas) < 3:
        raise ValueError("广告想法必须包含至少 3 个候选")
    tier = _idea_duration_tier(target_duration)
    creation_mode = normalize_creation_mode(creation_mode)
    creative_module_ids = [str(value) for value in (creative_module_ids or []) if str(value).strip()]
    normalized = []
    for raw in ideas[:3]:
        try:
            normalized.append(_normalize_idea(
                raw,
                ad_kind,
                object_name,
                video_goal=video_goal,
                presenter_mode=presenter_mode,
                target_duration=target_duration,
                creation_mode=creation_mode,
                creative_module_ids=creative_module_ids,
                creative_card=creative_card,
            ))
        except ValueError:
            continue
    if len(normalized) < 3:
        raise ValueError("广告想法缺少标题、宣传点或钩子")
    for item in normalized:
        item["duration_tier"] = tier["duration_tier"]
        item["duration_label"] = tier["duration_label"]
        if not item.get("suggested_structure"):
            item["suggested_structure"] = tier["structure"]
    mechanisms = [x["creative_mechanism"] for x in normalized]
    if len(set(mechanisms)) < 3:
        raise ValueError("广告想法创意机制过于相似，请重新生成")
    first_hooks = [re.sub(r"\s+", "", x["first_hook"]) for x in normalized]
    visual_hooks = [re.sub(r"\s+", "", x["visual_hook"]) for x in normalized]
    if len(set(first_hooks)) < 3 or len(set(visual_hooks)) < 3:
        raise ValueError("广告想法第一画面过于相似，请重新生成")
    return {
        "mode": "idea_generation",
        "creation_mode": creation_mode,
        "target_duration": tier["duration_tier"],
        "creative_module_ids": creative_module_ids,
        "creative_card": json.loads(json.dumps(creative_card, ensure_ascii=False)) if isinstance(creative_card, dict) else None,
        "video_goal": video_goal,
        "ad_kind": ad_kind,
        "object_name": object_name,
        "ideas": normalized,
    }


def _fallback_ideas(
    store,
    video_goal,
    ad_kind,
    object_name,
    object_description="",
    product=None,
    presenter_mode="platform",
    target_duration=30,
    creation_mode="standard",
    creative_module_ids=None,
    creative_card=None,
):
    offer = object_name or store.get("main_project") or "到店体验"
    product_name = (product or {}).get("name") or offer
    if presenter_mode == "none":
        ideas = [
            {
                "duration_tier": 10,
                "duration_label": "10s 短平快钩子广告",
                "suggested_structure": "微距开场 → 质地细节 → 产品记忆句",
                "target_audience": "想快速看清产品外观和质地的用户",
                "generation_difficulty": "low",
                "title": "一滴质地的近距离证据",
                "customer_tension": "包装好看，但真实质地和使用场景不直观",
                "core_selling_point": f"用微距细节让{product_name}成为唯一视觉主体",
                "safe_expression": "只展示外观与质地，不承诺功效",
                "creative_mechanism": "微距质地揭示",
                "world_setting": "干净的产品展示台",
                "visual_hook": f"{product_name}瓶身与质地细节在第一秒被快速推近",
                "product_role": f"{product_name}是唯一视觉主体和记忆点",
                "first_hook": "先看这一滴，质地会说话。",
                "why_this_works": "微距细节能快速建立真实感和产品记忆",
                "recommended_template": "talking_product",
                "required_assets": ["product"],
                "risk_notes": [],
            },
            {
                "duration_tier": 20,
                "duration_label": "20s 标准转化广告",
                "suggested_structure": "包装全景 → 三处细节 → 使用场景 → 咨询收口",
                "target_audience": "正在比较产品或仪器细节的用户",
                "generation_difficulty": "medium",
                "title": "产品的三层细节巡礼",
                "customer_tension": "只看名称，很难判断产品的质感和适用场景",
                "core_selling_point": f"从包装、材质和场景三层展示{product_name}",
                "safe_expression": "不编造检测数据、效果或认证",
                "creative_mechanism": "三段细节巡礼",
                "world_setting": "门店产品陈列与服务区",
                "visual_hook": f"{product_name}从全景切到包装边缘与材质纹理",
                "product_role": f"{product_name}推动三段画面递进",
                "first_hook": "别只看名字，细节才是重点。",
                "why_this_works": "多景别递进让产品信息更完整",
                "recommended_template": "talking_product",
                "required_assets": ["product"],
                "risk_notes": [],
            },
            {
                "duration_tier": 30,
                "duration_label": "30s 完整种草/引流广告",
                "suggested_structure": "门店空间 → 产品登场 → 细节拆解 → 到店了解",
                "target_audience": "希望了解产品与真实门店服务关系的用户",
                "generation_difficulty": "medium",
                "title": "从前台到护理室的产品旅程",
                "customer_tension": "产品与真实门店服务空间缺少直观联系",
                "core_selling_point": f"让{product_name}沿门店空间完成一条完整展示路线",
                "safe_expression": "只呈现真实空间和产品信息，不承诺结果",
                "creative_mechanism": "空间路线叙事",
                "world_setting": "前台、陈列区与护理室的连贯路线",
                "visual_hook": f"镜头从门店前台平稳移动到独立陈列的{product_name}",
                "product_role": f"{product_name}串联门店空间和服务信息",
                "first_hook": "一件产品，也有自己的门店路线。",
                "why_this_works": "空间路线同时展示环境真实性与产品重点",
                "recommended_template": "talking_product",
                "required_assets": ["product"],
                "risk_notes": [],
            },
        ]
    elif video_goal == "project_ad" and ad_kind == "product":
        ideas = [
            {
                "duration_tier": 10,
                "duration_label": "10s 短平快钩子广告",
                "suggested_structure": "产品先开口 → 一句话适配判断 → 咨询收口",
                "target_audience": "看到产品但不知道是否适合自己的顾客",
                "generation_difficulty": "low",
                "title": "产品先劝你别急着买",
                "customer_tension": "用户容易只看产品名和包装就跟风购买",
                "core_selling_point": f"{product_name}需要结合实际需求判断，不靠夸张功效成交",
                "safe_expression": "不承诺功效，只表达适配和使用建议",
                "creative_mechanism": "产品拟人反销售",
                "world_setting": "产品在服务台上替顾客踩刹车",
                "visual_hook": f"人物拿起{product_name}又立刻放回，说先别急着买",
                "product_role": f"{product_name}是镜头里的核心证据和记忆物",
                "first_hook": "先别买，它不一定适合你。",
                "why_this_works": "反销售动作能迅速建立专业感并让产品被看见",
                "recommended_template": "talking_product",
                "required_assets": ["person", "scene", "product"],
                "risk_notes": [],
            },
            {
                "duration_tier": 20,
                "duration_label": "20s 标准转化广告",
                "suggested_structure": "常见误用 → 产品登场 → 使用边界 → 到店咨询",
                "target_audience": "正在比较同类产品和仪器的顾客",
                "generation_difficulty": "medium",
                "title": "它不是谁都能照搬",
                "customer_tension": "用户照搬别人的产品选择，忽略自己的需求",
                "core_selling_point": f"{product_name}的价值在正确使用场景和专业判断",
                "safe_expression": "不对比贬低同类，不编造检测结果或效果",
                "creative_mechanism": "误用纠正",
                "world_setting": "门店产品使用说明现场",
                "visual_hook": f"人物把{product_name}放到镜头前，再用手势示意不能照搬",
                "product_role": f"{product_name}推动误区、解释和转化三个环节",
                "first_hook": "别人这样用，不代表你也该照搬。",
                "why_this_works": "先指出误区，再给产品合理出场理由",
                "recommended_template": "talking_product",
                "required_assets": ["person", "scene", "product"],
                "risk_notes": [],
            },
            {
                "duration_tier": 30,
                "duration_label": "30s 完整种草/引流广告",
                "suggested_structure": "选择难题 → 三步判断 → 产品角色 → 预约体验",
                "target_audience": "需要充分理解产品价值后再行动的顾客",
                "generation_difficulty": "medium",
                "title": "一件产品的上岗面试",
                "customer_tension": "用户只看到产品卖点，看不到门店如何判断和使用",
                "core_selling_point": f"让{product_name}通过需求、场景和使用方式三步判断后再上岗",
                "safe_expression": "只讲选择流程，不虚构认证、数据或案例",
                "creative_mechanism": "产品上岗面试",
                "world_setting": "门店里的产品面试桌",
                "visual_hook": f"人物把{product_name}摆在服务台上，像面试官一样提出第一个问题",
                "product_role": f"{product_name}是被判断的主角，也是最终预约理由",
                "first_hook": "它想上岗，先过我这三关。",
                "why_this_works": "完整小故事同时展示产品、专业流程和人物态度",
                "recommended_template": "talking_product",
                "required_assets": ["person", "scene", "product"],
                "risk_notes": [],
            },
        ]
    elif video_goal == "ip_building":
        ideas = [
            {
                "duration_tier": 10,
                "duration_label": "10s 短平快钩子广告",
                "suggested_structure": "第一秒反销售声明 → 人物原则 → 记忆句",
                "target_audience": "怕被推销的新顾客",
                "generation_difficulty": "low",
                "title": "我先不劝你买",
                "customer_tension": "顾客担心一进店就被推高价项目",
                "core_selling_point": "这个人物的专业感来自先判断、再建议",
                "safe_expression": "不承诺效果，只表达服务原则和沟通方式",
                "creative_mechanism": "反常识人设",
                "world_setting": "反销售店长的开场声明",
                "visual_hook": "店长把套餐单轻轻合上，说第一次来先别急着买",
                "product_role": "人物是故事里的主角，项目只是专业判断后的选择",
                "first_hook": "第一次来，先别急着买。",
                "why_this_works": "先解除顾客防备，再建立人物信任",
                "recommended_template": "service_boundary",
                "required_assets": ["person", "scene"],
                "risk_notes": [],
            },
            {
                "duration_tier": 20,
                "duration_label": "20s 标准转化广告",
                "suggested_structure": "开工动作 → 门店规矩 → 为什么这么做 → 人设收口",
                "target_audience": "想找可信店长的顾客",
                "generation_difficulty": "medium",
                "title": "店里的一条规矩",
                "customer_tension": "用户不知道门店是否只想成交",
                "core_selling_point": "用一条门店规矩立住长期可信的人设",
                "safe_expression": "只讲工作流程，不编造资质和效果",
                "creative_mechanism": "门店规矩人设",
                "world_setting": "开工前的门店规矩现场",
                "visual_hook": "人物整理工具时突然停下，说开工前我只看一件事",
                "product_role": "门店规矩是记忆点，项目跟随判断出现",
                "first_hook": "我每天开工前，只看一件事。",
                "why_this_works": "真实动作比普通口播更容易形成 IP 记忆",
                "recommended_template": "backstage_rule",
                "required_assets": ["person", "scene"],
                "risk_notes": [],
            },
            {
                "duration_tier": 30,
                "duration_label": "30s 完整种草/引流广告",
                "suggested_structure": "同行暗号 → 行业难点 → 人物选择 → 评论触发",
                "target_audience": "同行与高意向顾客",
                "generation_difficulty": "medium",
                "title": "同行都懂的难处",
                "customer_tension": "外行以为门店只要卖项目，同行知道真正难的是拦错单",
                "core_selling_point": "人物敢讲行业真话，吸引同行和高意向顾客",
                "safe_expression": "不攻击同行，只说自己的经营选择",
                "creative_mechanism": "同行暗号",
                "world_setting": "收工后对同行说一句真话",
                "visual_hook": "人物停下手里的工作，看向镜头说同行都懂",
                "product_role": "人物观点是主角，项目不是硬广",
                "first_hook": "同行都懂，最难的不是成交。",
                "why_this_works": "同行会评论，顾客也会感到这个人不乱卖",
                "recommended_template": "peer_signal",
                "required_assets": ["person", "scene"],
                "risk_notes": [],
            },
        ]
    elif video_goal == "store_traffic":
        ideas = [
            {
                "duration_tier": 10,
                "duration_label": "10s 短平快钩子广告",
                "suggested_structure": "同城召唤 → 低压力理由 → 预约动作",
                "target_audience": "附近新客",
                "generation_difficulty": "low",
                "title": "住附近的先别刷走",
                "customer_tension": "附近用户有需求但怕进店就被推销",
                "core_selling_point": f"把{offer}变成一次低压力到店了解",
                "safe_expression": "不编造距离、价格或名额，只表达可预约咨询",
                "creative_mechanism": "同城召唤",
                "world_setting": "附近门店广播",
                "visual_hook": "人物站在门店接待区，对镜头说住附近的先别刷走",
                "product_role": "门店是附近用户可以先来了解的地点",
                "first_hook": "住这附近的，先别刷走。",
                "why_this_works": "直接点名本地用户，比普通广告更像同城内容",
                "recommended_template": "seasonal_need",
                "required_assets": ["person", "scene"],
                "risk_notes": [],
            },
            {
                "duration_tier": 20,
                "duration_label": "20s 标准转化广告",
                "suggested_structure": "新客防备 → 不谈套餐 → 到店判断 → 预约",
                "target_audience": "第一次到店的新客",
                "generation_difficulty": "medium",
                "title": "第一次来不谈套餐",
                "customer_tension": "新客害怕第一次到店就被要求办卡或买大项目",
                "core_selling_point": f"先来看看是否适合{offer}，降低行动门槛",
                "safe_expression": "不承诺体验结果，不编造优惠",
                "creative_mechanism": "低门槛试探",
                "world_setting": "新客防推销现场",
                "visual_hook": "人物把卡项单推开，说第一次来不先谈套餐",
                "product_role": f"{offer}是到店判断后的可选安排",
                "first_hook": "第一次来，不先谈套餐。",
                "why_this_works": "先解除抗拒，再给预约理由",
                "recommended_template": "first_visit_guard",
                "required_assets": ["person", "scene"],
                "risk_notes": [],
            },
            {
                "duration_tier": 30,
                "duration_label": "30s 完整种草/引流广告",
                "suggested_structure": "顺路场景 → 小行动 → 门店理由 → 到店引导",
                "target_audience": "附近下班和顺路用户",
                "generation_difficulty": "medium",
                "title": "下班顺路看一次",
                "customer_tension": "用户觉得到店麻烦，缺少立刻行动的场景",
                "core_selling_point": f"把{offer}包装成顺路、轻量、可先了解的本地生活动作",
                "safe_expression": "不编造具体路线或门店距离",
                "creative_mechanism": "路线或顺路打卡",
                "world_setting": "下班 30 分钟小路线",
                "visual_hook": "人物指向门店接待区，说下班路过可以先来问一次",
                "product_role": "门店是路线上的低压力停靠点",
                "first_hook": "下班路过，先来问一次就行。",
                "why_this_works": "把预约从大决策变成小动作",
                "recommended_template": "today_slot",
                "required_assets": ["person", "scene"],
                "risk_notes": [],
            },
        ]
    else:
        ideas = [
            {
                "duration_tier": 10,
                "duration_label": "10s 短平快钩子广告",
                "suggested_structure": "问题拟人化 → 项目出现 → 快速记忆句",
                "target_audience": "有明确需求但容易乱选的顾客",
                "generation_difficulty": "low",
                "title": "皮肤问题来投诉",
                "customer_tension": "用户知道自己状态不好，但不知道为什么总选错",
                "core_selling_point": f"{offer}不是盲目下单，而是先看状态再安排",
                "safe_expression": "用类比表达，不承诺修复或治疗",
                "creative_mechanism": "产品或项目拟人化",
                "world_setting": "顾客问题投诉办公室",
                "visual_hook": "人物像接到投诉一样停下，说你的脸先来投诉了",
                "product_role": f"{offer}是被专业安排的解决路径",
                "first_hook": "你的脸，先来投诉了。",
                "why_this_works": "把普通项目变成有冲突的小故事",
                "recommended_template": "talking_product" if ad_kind == "product" else "refuse_to_sell",
                "required_assets": ["person", "scene"] + (["product"] if ad_kind == "product" else []),
                "risk_notes": [],
            },
            {
                "duration_tier": 20,
                "duration_label": "20s 标准转化广告",
                "suggested_structure": "误区审判 → 翻案 → 项目顺序 → 预约判断",
                "target_audience": "经常抄作业选项目的顾客",
                "generation_difficulty": "medium",
                "title": "护肤误区审判席",
                "customer_tension": "用户抄别人作业，容易忽略自己的状态",
                "core_selling_point": f"{offer}要放在正确判断之后",
                "safe_expression": "不做功效承诺，只讲选择顺序",
                "creative_mechanism": "审判席或辩论场",
                "world_setting": "门店里的小型审判席",
                "visual_hook": "画外音质问为什么又乱选，人物抬手替顾客翻案",
                "product_role": f"{offer}是翻案后的合理安排",
                "first_hook": "先别判她乱买。",
                "why_this_works": "法庭结构天然有冲突和转折",
                "recommended_template": "wrong_order",
                "required_assets": ["person", "scene"],
                "risk_notes": [],
            },
            {
                "duration_tier": 30,
                "duration_label": "30s 完整种草/引流广告",
                "suggested_structure": "状态抢修 → 为什么不能乱上项目 → 服务判断 → CTA",
                "target_audience": "想系统了解服务价值的顾客",
                "generation_difficulty": "medium",
                "title": "状态抢修现场",
                "customer_tension": "用户把小问题拖成明显困扰后才想处理",
                "core_selling_point": f"{offer}是一次先判断再安排的状态管理",
                "safe_expression": "灾难片只是类比，不表达治疗或保证结果",
                "creative_mechanism": "灾难片类比",
                "world_setting": "门店状态抢修现场",
                "visual_hook": "人物像接到抢修通知一样转身，说先别乱上项目",
                "product_role": f"{offer}是抢修方案里的第一步判断",
                "first_hook": "先别乱上项目，状态要抢修了。",
                "why_this_works": "小问题大场面，容易形成记忆点",
                "recommended_template": "refuse_to_sell",
                "required_assets": ["person", "scene"],
                "risk_notes": [],
            },
        ]
    return _validate_ideas(
        {"ideas": ideas}, ad_kind, offer, video_goal, presenter_mode,
        target_duration, creation_mode, creative_module_ids, creative_card,
    )


def _fallback_creative_ideas(
    store,
    video_goal,
    ad_kind,
    object_name,
    object_description="",
    product=None,
    presenter_mode="platform",
    target_duration=30,
    creative_module_ids=None,
    creative_card=None,
):
    """Build three distinct executions from the selected creative modules."""
    offer = object_name or store.get("main_project") or "到店体验"
    modules = modules_by_ids(creative_module_ids or [])
    card = default_creative_card(store, creative_module_ids or [], target_duration, offer, creative_card)
    no_person = presenter_mode == "none"
    if no_person:
        safe_card = dict(card)
        for key in (
            "title", "one_line_story", "world_setting", "opening_hook", "conflict",
            "escalation", "product_role", "ending", "visual_motif", "tone",
        ):
            safe_card[key] = _no_person_safe_text(
                safe_card.get(key),
                f"{offer}在原创题材空间中成为推动转折的唯一视觉主体",
            )
        safe_card["characters"] = []
        card = safe_card
    if not modules:
        modules = [{
            "id": "open-creative",
            "title": "开放式创意混搭",
            "mechanism": "陌生世界中的产品反转",
            "world_setting": card.get("world_setting"),
            "hook": card.get("opening_hook"),
            "product_role": card.get("product_role"),
            "ending": card.get("ending"),
            "difficulty": card.get("production_difficulty", "medium"),
            "risk_notes": card.get("copyright_notes", []),
        }]
    lenses = [
        ("剧情冲突版", "先建立世界规则，再让冲突连续升级", "把产品作为改变局势的关键证物"),
        ("视觉象征版", "用可重复的象征物推进故事", "把产品变成贯穿首尾的视觉钥匙"),
        ("荒诞反转版", "把日常需求放进极端题材并在结尾翻案", "让产品晚一步出现并回收前面伏笔"),
    ]
    ideas = []
    for index, (lens_title, lens_mechanism, lens_product_role) in enumerate(lenses):
        module = modules[index % len(modules)]
        module_title = module.get("title") or "创意世界"
        raw_mechanism = f"{module.get('mechanism') or module_title}·{lens_mechanism}"
        raw_world = module.get("world_setting") or card.get("world_setting")
        raw_hook = module.get("hook") or card.get("opening_hook")
        raw_role = module.get("product_role") or card.get("product_role") or lens_product_role
        if no_person:
            module_title = _no_person_safe_text(module_title, "原创物件世界")
            mechanism = _no_person_safe_text(raw_mechanism, f"{module_title}的物件规则·{lens_mechanism}")
            world = _no_person_safe_text(raw_world, f"{module_title}构成的无人题材空间")
            role = _no_person_safe_text(raw_role, f"{offer}是改变局势的视觉钥匙")
            # If a source hook depends on a performer, retain its structural
            # rule (awakening, crossing, reversal) but transfer the action to
            # the product/static object instead of merely deleting a noun.
            hook_has_performer = any(term in str(raw_hook or "") for term in NO_PERSON_VISUAL_TERMS)
            hook = (
                f"第一秒，{offer}触发{module_title}的物件规则，出现第{index + 1}种异常变化"
                if hook_has_performer else _no_person_safe_text(
                    raw_hook,
                    f"第一秒，{offer}在{world}中触发第{index + 1}种异常变化",
                )
            )
            title = f"{module_title}｜{lens_title}"
            target_audience = "对普通展示审美疲劳、需要强记忆点的潜在受众"
            customer_tension = _no_person_safe_text(
                card.get("conflict"), f"{offer}的真实价值被普通静态展示掩盖",
            )
            core_selling_point = f"让{offer}在完整题材故事里成为推动转折的唯一视觉主体"
            required_assets = ["product"]
        else:
            mechanism = raw_mechanism
            world = raw_world
            hook = raw_hook
            role = raw_role
            title = f"{module_title}｜{lens_title}"
            target_audience = "对普通口播审美疲劳、需要强记忆点的潜在顾客"
            customer_tension = card.get("conflict") or f"用户对{offer}有熟悉却未被解决的误解"
            core_selling_point = f"让{offer}在完整故事里成为真正推动转折的核心"
            required_assets = ["person", "scene", *(["product"] if ad_kind == "product" else [])]
        ideas.append({
            "title": title,
            "target_audience": target_audience,
            "generation_difficulty": module.get("difficulty") or card.get("production_difficulty") or "medium",
            "suggested_structure": _idea_duration_tier(target_duration)["structure"],
            "customer_tension": customer_tension,
            "core_selling_point": core_selling_point,
            "safe_expression": "只使用已知产品事实，不复刻影视 IP、演员脸、受保护造型、台词或配乐",
            "creative_mechanism": mechanism,
            "world_setting": world,
            "visual_hook": (
                f"{hook or f'第一秒，{world}里出现一个不合规则的{offer}'}；"
                f"画面采用{lens_title}的第{index + 1}种构图"
            ),
            "product_role": f"{role}；{lens_product_role}",
            "first_hook": f"{hook or f'这里本来不该出现{offer}'}，随后按{lens_mechanism}推进。",
            "why_this_works": f"{module_title}提供熟悉世界，{lens_title}负责制造新鲜反差",
            "recommended_template": _default_template_for_goal(video_goal, ad_kind),
            "required_assets": required_assets,
            "risk_notes": list(module.get("risk_notes") or card.get("copyright_notes") or []),
            "creative_module_ids": [item.get("id") for item in modules if item.get("id")],
        })
    return _validate_ideas(
        {"ideas": ideas}, ad_kind, offer, video_goal, presenter_mode,
        target_duration, "creative", creative_module_ids, card,
    )


IDEA_CANDIDATE_ROUTES = (
    {
        "route_id": "story_conflict",
        "direction_type": "剧情 / 观点冲突",
        "instruction": "用反常动作、观点冲突或任务压力推动；产品事实必须成为解决冲突的依据。",
    },
    {
        "route_id": "visual_symbol",
        "direction_type": "视觉符号 / 物件机制",
        "instruction": "设计一个可重复、第一秒可见的物件或视觉符号，让产品角色推动画面变化。",
    },
    {
        "route_id": "counterintuitive_reframe",
        "direction_type": "反常识重构 / 结尾回收",
        "instruction": "用克制的认知落差重构常见误解，并在结尾回收第一秒的视觉或观点。",
    },
)

# 本地生活团购引流固定输出五条完整脚本。这里的 route_id 会被批次服务持久化，
# 因此只新增、不随意改名，保证进行中的批次和历史记录都能重放。
CAMPAIGN_SCRIPT_ROUTES = (
    {
        "route_id": "pain_point",
        "direction_type": "痛点切入",
        "instruction": "从目标顾客熟悉的日常困扰切入，快速说明为什么值得到店了解；不得把普通困扰写成医疗诊断。",
    },
    {
        "route_id": "group_buy_benefit",
        "direction_type": "团购福利",
        "instruction": "优先讲清用户已填写的团购价、服务内容和福利；没有填写的价格或赠送内容一律不补写。",
    },
    {
        "route_id": "real_store_scene",
        "direction_type": "真实环境",
        "instruction": "让门头、前台、项目房或设备区参与叙事，突出真实到店感；画面必须仍能识别为这家门店。",
    },
    {
        "route_id": "professional_trust",
        "direction_type": "专业信任",
        "instruction": "使用门店已填写的专业优势、服务流程或项目内容建立信任；不得编造资质、案例和效果。",
    },
    {
        "route_id": "light_story",
        "direction_type": "轻剧情",
        "instruction": "用一个简单误会、选择或到店前后的小转折串起三镜，剧情服务于真实团购信息，不做纯站立口播。",
    },
)

def campaign_script_routes(
    script_pack_type=None,
    *,
    store=None,
    offer=None,
    asset_evidence=None,
    selection_seed="",
):
    """Return evidence-adaptive directions for the current script pack."""
    if str(script_pack_type or "").strip() == MASSAGE_C_END_SCRIPT_PACK:
        return select_massage_script_routes(
            store,
            offer,
            asset_evidence,
            selection_seed=selection_seed,
        )
    return CAMPAIGN_SCRIPT_ROUTES


def idea_candidate_route(route_id):
    route_id = str(route_id or "").strip()
    return next((item for item in IDEA_CANDIDATE_ROUTES if item["route_id"] == route_id), IDEA_CANDIDATE_ROUTES[0])


def fallback_ad_idea_candidate(
    store,
    ad_kind,
    object_name,
    route_id,
    object_description="",
    product=None,
    video_goal="project_ad",
    presenter_mode="platform",
    creation_mode="standard",
    target_duration=30,
    creative_module_ids=None,
    creative_card=None,
):
    """Return the route-matched local candidate without starting another model call."""
    route = idea_candidate_route(route_id)
    route_index = next(
        (index for index, item in enumerate(IDEA_CANDIDATE_ROUTES) if item["route_id"] == route["route_id"]),
        0,
    )
    if normalize_creation_mode(creation_mode) == "creative":
        ideas_json = _fallback_creative_ideas(
            store,
            video_goal,
            ad_kind,
            object_name,
            object_description,
            product,
            presenter_mode,
            target_duration,
            creative_module_ids,
            creative_card,
        )
    else:
        ideas_json = _fallback_ideas(
            store,
            video_goal,
            ad_kind,
            object_name,
            object_description,
            product,
            presenter_mode,
            target_duration,
            creation_mode,
            creative_module_ids,
            creative_card,
        )
    return json.loads(json.dumps(ideas_json["ideas"][route_index], ensure_ascii=False))


def generate_ad_idea_candidate(
    store,
    ad_kind,
    object_name,
    route_id,
    object_description="",
    person=None,
    scene=None,
    product=None,
    video_goal="project_ad",
    presenter_mode="platform",
    creation_mode="standard",
    target_duration=30,
    creative_module_ids=None,
    creative_card=None,
):
    """Generate one lightweight route-locked idea for progressive batch reveal."""
    video_goal = str(video_goal or "project_ad").strip()
    if video_goal not in VIDEO_GOALS:
        video_goal = "project_ad"
    presenter_mode = "none" if str(presenter_mode or "").strip() == "none" else "platform"
    creation_mode = normalize_creation_mode(creation_mode)
    target_duration = normalize_target_duration(target_duration)
    creative_module_ids = [str(value) for value in (creative_module_ids or []) if str(value).strip()]
    if presenter_mode == "none":
        video_goal = "project_ad"
        ad_kind = "product"
    object_name = (object_name or store.get("main_project") or "到店体验").strip()
    route = idea_candidate_route(route_id)
    modules = modules_by_ids(creative_module_ids) if creation_mode == "creative" else []
    modules_brief = [
        {
            key: module.get(key)
            for key in ("id", "title", "mechanism", "world_setting", "hook", "product_role", "risk_notes")
            if module.get(key)
        }
        for module in modules
    ]
    card = (
        default_creative_card(store, creative_module_ids, target_duration, object_name, creative_card)
        if creation_mode == "creative" else None
    )
    card_brief = (
        {
            key: card.get(key)
            for key in ("world_setting", "opening_hook", "conflict", "product_role", "ending", "tone", "copyright_notes")
            if card.get(key)
        }
        if isinstance(card, dict) else None
    )
    prompt = f"""
为实体门店生成 1 个 {target_duration} 秒短视频广告方向卡。只返回严格 JSON，不要解释或 Markdown。

本条固定职责：{route['direction_type']}
职责规则：{route['instruction']}
视频目标：{VIDEO_GOALS.get(video_goal, VIDEO_GOALS['project_ad'])}
广告类型：{ad_kind}
对象：{object_name}
行业：{store.get('industry', '')}
补充要求：{object_description or '无'}
出镜方式：{'无人物，只展示产品、仪器和无人空间' if presenter_mode == 'none' else '单人物出镜'}
创作模式：{'创意版，必须使用所选题材世界和叙事机关' if creation_mode == 'creative' else '普通版，真实、清楚、容易执行'}
创意板块精简信息：{json.dumps(modules_brief, ensure_ascii=False) if modules_brief else '无'}
Chat 方向锁定卡：{json.dumps(card_brief, ensure_ascii=False) if card_brief else '无'}

返回格式：
{{"idea":{{"title":"","first_hook":"","core_selling_point":"","creative_mechanism":"","visual_hook":""
{',"world_setting":"","product_role":""' if creation_mode == 'creative' else ''}}}}}

每个字段不超过 50 个中文字符。第一秒必须有可见动作、变化或冲突。
title、first_hook、creative_mechanism、visual_hook 必须明显符合“{route['direction_type']}”职责。
{'标题、钩子和画面不得出现人物、店长、顾客、真人手部或身体；产品或仪器是唯一视觉主体。' if presenter_mode == 'none' else ''}
{'必须沿用创意板块与 Chat 卡里的世界规则、冲突、产品角色和结尾，不能只换服装。' if creation_mode == 'creative' else ''}
不编造价格、优惠、疗效、资质、案例、名额或检测结论。
""".strip()
    try:
        raw = _chat_json(
            prompt,
            "你是实体门店短视频广告创意总监，只返回一条严格 JSON 方向卡。",
            max_tokens=500,
            temperature=0.78 if creation_mode == "creative" else 0.68,
            timeout_seconds=18,
            max_attempts=2,
            retry_categories={"network_error", "rate_limited", "provider_unavailable"},
            total_timeout_seconds=18,
            queue_timeout_seconds=18,
        )
        parsed = _extract_json_object(raw)
        raw_idea = parsed.get("idea") if isinstance(parsed.get("idea"), dict) else None
        if raw_idea is None and isinstance(parsed.get("ideas"), list) and parsed["ideas"]:
            raw_idea = parsed["ideas"][0]
        if raw_idea is None:
            raw_idea = parsed
        idea = _normalize_idea(
            raw_idea,
            ad_kind,
            object_name,
            video_goal=video_goal,
            presenter_mode=presenter_mode,
            target_duration=target_duration,
            creation_mode=creation_mode,
            creative_module_ids=creative_module_ids,
            creative_card=card,
        )
        return idea, "volcengine", None
    except Exception as exc:
        return fallback_ad_idea_candidate(
            store,
            ad_kind,
            object_name,
            route["route_id"],
            object_description,
            product,
            video_goal,
            presenter_mode,
            creation_mode,
            target_duration,
            creative_module_ids,
            card,
        ), "fallback", str(exc)[:300]


def assemble_ad_idea_candidates(
    ideas,
    ad_kind,
    object_name,
    *,
    video_goal="project_ad",
    presenter_mode="platform",
    target_duration=30,
    creation_mode="standard",
    creative_module_ids=None,
    creative_card=None,
):
    """Build the existing official ``ideas_json`` shape in revealed order."""
    return _validate_ideas(
        {"ideas": list(ideas or [])},
        ad_kind,
        object_name,
        video_goal,
        presenter_mode,
        target_duration,
        creation_mode,
        creative_module_ids,
        creative_card,
    )


def generate_ad_ideas(
    store,
    ad_kind,
    object_name,
    object_description="",
    person=None,
    scene=None,
    product=None,
    video_goal="project_ad",
    presenter_mode="platform",
    creation_mode="standard",
    target_duration=30,
    creative_module_ids=None,
    creative_card=None,
):
    video_goal = str(video_goal or "project_ad").strip()
    if video_goal not in VIDEO_GOALS:
        video_goal = "project_ad"
    presenter_mode = "none" if str(presenter_mode or "").strip() == "none" else "platform"
    creation_mode = normalize_creation_mode(creation_mode)
    target_duration = normalize_target_duration(target_duration)
    creative_module_ids = [str(value) for value in (creative_module_ids or []) if str(value).strip()]
    if presenter_mode == "none":
        video_goal = "project_ad"
        ad_kind = "product"
    object_name = (object_name or store.get("main_project") or "到店体验").strip()
    modules = modules_by_ids(creative_module_ids) if creation_mode == "creative" else []
    card = default_creative_card(store, creative_module_ids, target_duration, object_name, creative_card) if creation_mode == "creative" else None
    # The model used here can reason for a long time. Keep this first pass tiny;
    # local rules enrich the fields needed by the page and the later script step.
    prompt = f"""
为实体门店生成 3 个同为 {target_duration} 秒的短视频广告创意。只返回严格 JSON，不要解释或 Markdown。

视频目标：{VIDEO_GOALS.get(video_goal, VIDEO_GOALS['project_ad'])}
广告类型：{ad_kind}
对象：{object_name}
行业：{store.get('industry', '')}
	补充要求：{object_description or '无'}
	出镜方式：{'无人物，只展示产品、仪器和无人门店空间' if presenter_mode == 'none' else '单人物出镜'}
	创作模式：{'创意版：题材世界和叙事机关必须贯穿到产品角色与结尾' if creation_mode == 'creative' else '稳妥成片版：真实、清楚、容易执行'}
	已选创意板块：{json.dumps(modules, ensure_ascii=False) if modules else '无'}
	Chat 创意确认卡：{json.dumps(card, ensure_ascii=False) if card else '无'}

返回 {{"ideas":[...]}}，严格 3 条，每条 duration_tier 都必须是 {target_duration}。
每条包含：duration_tier、title、first_hook、core_selling_point、creative_mechanism、world_setting、visual_hook、product_role、customer_tension、why_this_works、generation_difficulty、risk_notes。
每个文本字段尽量不超过 50 个中文字符。
	三条必须是同一时长下三个真正不同的执行方向；creative_mechanism 和 first_hook 不得相同；第一秒必须有可见动作或冲突。
	{'标题、钩子和画面不得出现人物、店长、顾客、真人手部或身体，产品或仪器必须是唯一视觉主体。' if presenter_mode == 'none' else ('允许题材化、多场景的完整微剧情，但每镜动作要可生成；困难方案同时给出可简化空间。' if creation_mode == 'creative' else '保持单人物、单门店场景。')}
	{'必须明确使用上面的创意板块，不得只把普通门店口播换服装；Chat 卡里的世界规则、冲突、产品角色和结尾优先级最高。' if creation_mode == 'creative' else ''}
	不编造价格、优惠、疗效、资质、案例、名额或检测结论。
	""".strip()
    try:
        raw = _chat_json(
            prompt,
            "你是实体门店广告创意总监，只返回严格 JSON。",
            max_tokens=1500,
            temperature=0.8 if creation_mode == "creative" else 0.72,
        )
        return _validate_ideas(
            _extract_json_object(raw), ad_kind, object_name, video_goal, presenter_mode,
            target_duration, creation_mode, creative_module_ids, card,
        ), "volcengine", None
    except Exception as exc:
        warning = str(exc)[:300]
        if creation_mode == "creative":
            ideas = _fallback_creative_ideas(
                store, video_goal, ad_kind, object_name, object_description, product,
                presenter_mode, target_duration, creative_module_ids, card,
            )
        else:
            ideas = _fallback_ideas(
                store, video_goal, ad_kind, object_name, object_description, product,
                presenter_mode, target_duration, creation_mode, creative_module_ids, card,
            )
        return ideas, "fallback", warning


def _duration_profile(duration):
    duration = int(duration or 30)
    if duration == 10:  # Existing saved ideas remain replayable.
        return 10, [10]
    if duration == 12:
        return 12, [4, 4, 4]
    if duration == 15:
        return 15, [5, 5, 5]
    if duration == 20:
        return 20, [7, 7, 6]
    if duration == 30:
        return 30, [8, 8, 7, 7]
    if duration == 40:
        return 40, [8, 8, 8, 8, 8]
    return 30, [8, 8, 7, 7]


def _build_execution_plan(selected_idea, video_goal, template, offer):
    """V5: 广告执行方案层 — 在脚本生成前，将创意转成具体执行动作，防止脚本变干。"""
    profile = CAMERA_PROFILES.get(video_goal, CAMERA_PROFILES["project_ad"])
    visual_hook = (selected_idea or {}).get("visual_hook") or template.get("visual", "")
    world_setting = (selected_idea or {}).get("world_setting", "") or template.get("structure", "")
    creative_mechanism = (selected_idea or {}).get("creative_mechanism", "") or template.get("name", "")
    title = (selected_idea or {}).get("title") or template.get("name", "")
    goal = video_goal or "project_ad"

    if (selected_idea or {}).get("creation_mode") == "creative":
        card = (selected_idea or {}).get("creative_card") if isinstance((selected_idea or {}).get("creative_card"), dict) else {}
        world_setting = world_setting or card.get("world_setting") or "原创题材世界"
        product_role = (selected_idea or {}).get("product_role") or card.get("product_role") or f"{offer}是改变局势的关键"
        ending = card.get("ending") or "回收第一秒的视觉符号并落到品牌记忆句"
        return {
            "video_goal": goal,
            "creation_mode": "creative",
            "creative_mechanism": creative_mechanism,
            "world_setting": world_setting,
            "visual_hook": visual_hook or card.get("opening_hook"),
            "ad_event": f"在{world_setting}中触发异常事件：{visual_hook or card.get('opening_hook') or title}",
            "main_action": f"沿{creative_mechanism}的规则推进冲突，不切回普通门店讲解",
            "scene_logic": f"所有场景属于{world_setting}，环境必须参与冲突与升级",
            "visual_memory_point": card.get("visual_motif") or visual_hook or title,
            "ending_action": f"由{product_role}完成转折；{ending}",
            "product_role": product_role,
            "conflict": (selected_idea or {}).get("customer_tension") or card.get("conflict") or "日常需求与题材世界规则发生冲突",
            "escalation": card.get("escalation") or "冲突至少升级两次，再由产品介入",
            "ending": ending,
            "camera_profile": {
                "visual_style": f"{world_setting}题材短片，强视觉符号贯穿",
                "camera": "第一镜快速建立世界，中段随冲突推进，结尾稳定回收首镜意象",
                "action_pool": ["世界规则显现", "冲突升级", "产品改变局势", "意象回收"],
                "ending": ending,
                "tone": card.get("tone") or "高概念、有反差、产品事实清楚",
            },
            "risk_limits": [
                "只使用原创人物和公共文化母题",
                "不复刻影视角色、演员脸、受保护造型、台词或配乐",
                "产品事实不得被题材包装改写",
            ],
        }

    if goal == "ip_building":
        ad_event = f"人物停下工作动作，抬眼说出{title}的核心观点"
        main_action = profile["action_pool"][0]
        scene_logic = "门店工作场景代表真实工作状态，不是销售现场"
        visual_memory_point = "人物停顿后认真看向镜头，说出原则性一句话"
        ending_action = "点头或轻微停顿，观点收口，不做预约动作"
    elif goal == "store_traffic":
        ad_event = "人物在接待区做出到店邀请动作，降低用户到店门槛"
        main_action = profile["action_pool"][0]
        scene_logic = "接待区或门口代表到店理由和欢迎感"
        visual_memory_point = "人物做出'先来看看'的手势，邀请感强"
        ending_action = "人物侧身让出咨询位，给出具体到店下一步"
    else:  # project_ad
        ad_event = "人物抬手暂停或推回项目卡，打断顾客默认购买动作"
        main_action = profile["action_pool"][0]
        scene_logic = "接待区代表首次咨询，护理床代表服务判断依据"
        visual_memory_point = "项目卡被轻轻推回，或人物抬手暂停"
        ending_action = "人物看向镜头停顿半秒，邀请先预约判断"

    return {
        "video_goal": goal,
        "creative_mechanism": creative_mechanism,
        "world_setting": world_setting,
        "visual_hook": visual_hook,
        "ad_event": ad_event,
        "main_action": main_action,
        "scene_logic": scene_logic,
        "visual_memory_point": visual_memory_point,
        "ending_action": ending_action,
        "camera_profile": profile,
        "risk_limits": ["不新增真实案例", "不生成价格和二维码", "每镜只做一个主动作"],
    }


def _fallback(store, person, scene, creative_brief, template_id="refuse_to_sell", video_goal="project_ad", product=None, selected_idea=None):
    person = person or {}
    scene = scene or {}
    offer = store.get("main_project") or "首次到店体验"
    industry = store.get("industry") or "实体门店"
    template = template_hint(template_id)
    goal = template.get("goal") or video_goal or "project_ad"
    proposition = f"{offer}不要盲目下单，到店先判断，再安排更合适"
    product_name = (product or {}).get("name") or offer
    if template_id == "peer_signal":
        title = template["name"]
        device = "同行共情"
        concept = template["structure"]
        conflict = "同行都懂的难处，普通顾客未必知道"
        turn = "人物说出行业真话，引发同行评论和关注"
        tagline = "懂的人，自然会懂。"
        dialogue = template["sample"]
        action = "人物停下手中工作，认真看向镜头像对同行说话，最后轻轻点头"
        proposition = f"用{industry}行业真话吸引同行共情和人物关注"
    elif goal == "ip_building":
        title = template["name"]
        device = "人物 IP"
        concept = template["structure"]
        conflict = "用户先看到这个人的真实态度，而不是马上看到销售话术"
        turn = "人物用一个工作习惯或专业原则，建立长期信任"
        tagline = "先把人做真，再把事做好。"
        dialogue = template["sample"]
        action = "人物先看向镜头表达观点，再做一个简单工作动作，最后认真点头收尾"
        proposition = f"通过{industry}人物观点建立信任，而不是直接硬卖{offer}"
    elif template_id == "talking_product":
        title = "产品别只看名字"
        device = "产品广告"
        concept = "用产品或项目素材做卖点提醒，再回到到店判断"
        conflict = "用户只看产品名称或套餐名字，忽略是否适合自己"
        turn = "产品不是随便推荐，而是要结合顾客需求"
        tagline = "不是卖给所有人，是帮你选对。"
        dialogue = f"{product_name}要是会说话，一定先说：别急着买，先看需不需要。"
        action = "人物先指向产品或护理区域，再看向镜头提醒，最后做预约邀请"
        proposition = f"把{product_name}包装成需要专业判断的产品或项目"
    elif goal == "store_traffic":
        title = template["name"]
        device = "到店引流"
        concept = template["structure"]
        conflict = "用户想快点选择项目，但第一次到店更需要降低决策压力"
        turn = "门店把选择门槛降低为先到店看状态，再安排"
        tagline = "先到店看清楚，再决定怎么做。"
        dialogue = template["sample"]
        action = "人物先做提醒手势，再指向护理床或服务区域，最后看向镜头邀请预约"
        proposition = f"把{offer}包装成低门槛到店理由，推动用户预约"
    else:
        title = template["name"]
        device = "项目广告"
        concept = template["structure"]
        conflict = "用户想快速选择项目，店长用一个反常动作先拦住"
        turn = f"把{offer}从普通项目变成需要先判断再安排的选择"
        tagline = "不是不让你做，是先帮你选对。"
        dialogue = template["sample"]
        action = "人物先做暂停或提醒手势，再指向服务区域，最后看向镜头邀请预约"
    selected_idea = selected_idea or {}
    if selected_idea.get("creation_mode") == "creative":
        title = selected_idea.get("title") or title
        device = selected_idea.get("creative_mechanism") or device
        concept = selected_idea.get("world_setting") or concept
        conflict = selected_idea.get("customer_tension") or conflict
        turn = f"让{selected_idea.get('product_role') or offer}真正改变故事走向"
        tagline = selected_idea.get("first_hook") or tagline
        dialogue = selected_idea.get("first_hook") or dialogue
        action = f"在{selected_idea.get('world_setting') or '题材世界'}中触发第一秒异常事件，随后沿同一世界规则推进"
        proposition = selected_idea.get("core_selling_point") or proposition
    duration, durations = _duration_profile(selected_idea.get("duration_tier", 30))
    visual_hook = (selected_idea or {}).get("visual_hook") or template["visual"]
    world_setting = (selected_idea or {}).get("world_setting", "")
    product_role = (selected_idea or {}).get("product_role", "")
    # V5: 广告执行方案层
    exec_plan = _build_execution_plan(selected_idea, goal, template, offer)
    cam = exec_plan["camera_profile"]
    is_creative = selected_idea.get("creation_mode") == "creative"
    creative_conflict = exec_plan.get("conflict") or selected_idea.get("customer_tension") or conflict
    creative_escalation = exec_plan.get("escalation") or "冲突沿同一世界规则继续升级"
    has_asset_contract = isinstance(selected_idea.get("required_assets"), list)
    declared_assets = (
        [
            role for role in selected_idea.get("required_assets", [])
            if role in ("person", "scene", "product")
        ]
        if has_asset_contract else ["person", "scene"]
    )
    product_hero_index = 1 if len(durations) == 1 else 2
    shots = []
    for index, shot_duration in enumerate(durations, 1):
        if index == 1:
            shot_visual = f"第一秒画面：{visual_hook}。广告世界观：{world_setting or concept}"
            shot_action = action
            shot_dialogue = dialogue[:35]
            opening_frame = (
                f"{world_setting or concept}的规则已在第一帧可见，主体正触发异常事件：{visual_hook}"
                if is_creative else "人物在门店中，身体略侧，已有动作准备，场景有前景线索"
            )
            task_action = exec_plan["ad_event"]
            scene_role = exec_plan["scene_logic"]
            camera_plan = cam["camera"]
            performance_note = f"表情主动，{cam['tone']}"
        elif index == len(durations):
            shot_visual = (
                f"留在{world_setting or concept}中，由{product_role or offer}完成转折并回收首镜意象"
                if is_creative else f"回到门店真实服务区，用{product_role or '门店服务'}完成广告收口"
            )
            shot_action = exec_plan["ending_action"]
            shot_dialogue = tagline
            opening_frame = (
                f"{world_setting or concept}进入结局状态，首镜视觉符号再次出现，产品角色清晰可见"
                if is_creative else "人物回到镜头前，表情专业自然，场景稳定"
            )
            task_action = exec_plan["ending_action"]
            scene_role = (
                f"结尾仍属于{world_setting or concept}，负责证明产品改变了故事并回收视觉符号"
                if is_creative else "结尾场景代表信任和预约入口"
            )
            camera_plan = f"结尾稳定近景，{cam['ending']}"
            performance_note = f"语气收敛，{cam['ending']}"
        else:
            shot_visual = (
                f"{world_setting or concept}中的第{index - 1}次推进：{creative_conflict if index == 2 else creative_escalation}"
                if is_creative else f"围绕{product_role or offer}解释为什么不能乱选，门店场景参与说明"
            )
            shot_action = (
                f"按{selected_idea.get('creative_mechanism') or device}的规则完成一次明确动作，让冲突继续升级"
                if is_creative else "人物从接待区或服务区轻微侧身，指向场景中的服务位置，动作干净"
            )
            shot_dialogue = (creative_conflict if index == 2 else proposition)[:30]
            opening_frame = (
                f"镜头延续{world_setting or concept}的空间、角色关系和视觉符号，不出现普通门店口播画面"
                if is_creative else f"人物在服务区，指向{product_role or offer}相关区域"
            )
            task_action = (
                f"执行第{index - 1}次剧情升级；产品尚未介入时继续埋伏笔，介入后明确改变局势"
                if is_creative else "人物指向服务区或产品，解释判断依据"
            )
            scene_role = exec_plan["scene_logic"]
            camera_plan = (
                "中段只做一次推进或横移，跟随本镜的冲突动作，不跳出题材世界"
                if is_creative else "中段轻微侧移，带出服务区空间"
            )
            performance_note = (
                f"情绪比上一镜更紧，保持{cam['tone']}，为产品转折留出停顿"
                if is_creative else "语气专业克制，动作指向性明确"
            )
        shot_required_assets = [
            role for role in declared_assets if role != "product"
        ]
        if "product" in declared_assets and index == product_hero_index:
            shot_required_assets.append("product")
        shots.append({
            "order": index,
            "duration": shot_duration,
            "shot_type": cam["camera"],
            "visual": shot_visual,
            "character_action": shot_action,
            "dialogue": shot_dialogue,
            "voice_role": "店长或专业服务人员",
            "required_assets": shot_required_assets,
            # V5 新增分镜字段
            "opening_frame": opening_frame,
            "task_action": task_action,
            "scene_role": scene_role,
            "camera_plan": camera_plan,
            "performance_note": performance_note,
            "video_prompt": "",
            "negative_prompt": "",
        })
    return {
        "store": {
            "name": store.get("name", ""),
            "industry": industry,
            "main_offer": offer,
        },
        "asset_analysis": {
            "person_role": person.get("description") or "店长或专业服务人员",
            "usable_scene": scene.get("description") or "真实门店服务区域",
            "visible_props": [],
            "production_constraints": (
                ["题材世界、角色关系和视觉符号必须跨镜头连续", "参考人物身份保持一致", "不生成价格和二维码"]
                if is_creative else ["只允许一个主要人物出镜", "不生成门店招牌、价格和二维码"]
            ),
        },
        "strategy": {
            "inferred_audience_tension": creative_conflict if is_creative else "首次到店时容易在不了解自身需求的情况下直接选择项目",
            "single_minded_proposition": proposition,
            "desired_action": "到店先沟通需求，再开始体验",
        },
        "creative": {
            "title": title,
            "device": device,
            "concept": concept,
            "conflict": conflict,
            "turn": turn,
            "world_setting": world_setting,
            "product_role": product_role,
            "visual_hook": visual_hook,
            "tagline": tagline,
        },
        "execution_plan": exec_plan,
        "duration": duration,
        "script_text": "".join(shot["dialogue"] for shot in shots),
        "shots": shots,
        "postprocess": {
            "caption_text": tagline,
            "cta": f"{offer}，现在预约",
            "music_mood": (f"符合{world_setting or concept}的题材节奏，冲突递进，结尾回收" if is_creative else "强钩子广告节奏，开头抓人，结尾明确转化"),
        },
        "compliance": {"unsupported_claims_removed": [], "review_notes": []},
        "production": {
            "generation_difficulty": selected_idea.get("generation_difficulty", "medium" if is_creative else "low"),
            "risk_points": list(selected_idea.get("risk_notes") or []),
            "fallback_plan": (
                f"保留{world_setting or concept}、第一秒钩子和产品角色，减少次要角色与场景，不改回普通口播"
                if is_creative else "顾客始终使用画外音，只保留一个可见人物"
            ),
        },
    }


def _adapt_no_person_script(content, scene=None, product=None, include_product=True):
    """Turn the shared result into a no-person execution without losing creative DNA.

    ``include_product=False`` is the intentional space/symbol narrative path.
    It must not manufacture a product dependency merely because no presenter is
    visible.
    """
    content = content or {}
    product_name = (
        (product or {}).get("name")
        or (content.get("store") or {}).get("main_offer")
        or "产品或仪器"
    )
    subject_name = product_name if include_product else "空间、象征物与光影"
    include_scene = bool(scene)
    required_assets = (
        (["scene"] if include_scene else [])
        + (["product"] if include_product else [])
    )
    execution = content.setdefault("execution_plan", {})
    is_creative = execution.get("creation_mode") == "creative" or content.get("creation_mode") == "creative"
    creative = content.setdefault("creative", {})
    world_setting = _no_person_safe_text(
        execution.get("world_setting") or creative.get("world_setting"),
        "原创物件题材空间",
    )

    asset_analysis = content.setdefault("asset_analysis", {})
    asset_analysis.update({
        "person_role": "不使用人像素材",
        "usable_scene": (scene or {}).get("description") or ("真实门店无人空间" if include_scene else "干净商业背景"),
        "visible_props": [product_name] if include_product else [],
        "production_constraints": [
            "全程无人画面",
            "不得出现人体局部或人影",
            "不生成价格和二维码",
            *([] if include_product else ["不得凭空添加产品或仪器"]),
        ],
    })
    strategy = content.setdefault("strategy", {})
    if is_creative:
        # Preserve the selected world, mechanism, hook, conflict, product role
        # and ending. Only move every visible action onto the product, props,
        # environment or camera.
        for key in ("inferred_audience_tension", "single_minded_proposition"):
            if strategy.get(key):
                strategy[key] = _no_person_safe_text(strategy[key])
        strategy.setdefault("desired_action", "了解产品或项目后再咨询门店")
        for key in (
            "title", "device", "concept", "conflict", "turn", "world_setting",
            "product_role", "visual_hook", "tagline",
        ):
            if creative.get(key):
                creative[key] = _no_person_safe_text(creative[key])
        creative["world_setting"] = world_setting
        creative["product_role"] = _no_person_safe_text(
            creative.get("product_role"),
            (
                f"{product_name}是改变题材局势的唯一视觉主体"
                if include_product
                else "空间规则、象征物与光影共同承担视觉主体"
            ),
        )
        creative["visual_hook"] = _no_person_safe_text(
            creative.get("visual_hook"),
            f"第一秒，{subject_name}触发{world_setting}的异常规则",
        )
        execution["video_goal"] = "project_ad"
        execution["creation_mode"] = "creative"
        execution["world_setting"] = world_setting
        for key in (
            "creative_mechanism", "visual_hook", "ad_event", "main_action", "scene_logic",
            "visual_memory_point", "ending_action", "product_role", "conflict",
            "escalation", "ending",
        ):
            if execution.get(key):
                execution[key] = _no_person_safe_text(execution[key])
        execution["product_role"] = execution.get("product_role") or creative["product_role"]
        execution["visual_hook"] = execution.get("visual_hook") or creative["visual_hook"]
        execution["ad_event"] = execution.get("ad_event") or f"{subject_name}触发{world_setting}的第一秒异常事件"
        execution["main_action"] = execution.get("main_action") or (
            "产品、道具与环境沿既定题材规则完成一次明确变化"
            if include_product
            else "象征物、光影与空间沿既定题材规则完成一次明确变化"
        )
        execution["scene_logic"] = execution.get("scene_logic") or f"全部画面留在{world_setting}，空间参与冲突升级"
        execution["ending_action"] = execution.get("ending_action") or f"由{subject_name}完成转折并回收首镜意象"
    elif include_product:
        strategy.update({
            "inferred_audience_tension": "用户难以从静态包装快速看清产品、仪器和真实使用空间",
            "single_minded_proposition": f"通过外观、材质和环境细节清楚展示{product_name}",
            "desired_action": "了解产品或项目后再咨询门店",
        })
        creative.update({
            "title": f"{product_name}细节展示",
            "device": "产品与空间视觉叙事",
            "concept": "通过外观、材质、光影和门店空间完成广告表达",
            "conflict": "静态图片难以同时呈现产品细节与真实使用环境",
            "turn": "镜头从整体外观推进到关键细节，再回到使用空间",
            "world_setting": "安静整洁的产品展示台与无人门店空间",
            "product_role": f"{product_name}是画面唯一主体和记忆点",
            "visual_hook": f"第一秒快速推近{product_name}的包装、材质或仪器细节",
            "tagline": "先看清细节，再决定是否适合。",
        })
        execution.update({
            "video_goal": "project_ad",
            "creative_mechanism": "产品细节与空间关系",
            "world_setting": "无人产品展示空间",
            "visual_hook": f"{product_name}细节在第一秒清晰出现",
            "ad_event": "产品或仪器通过外观、材质和空间关系完成第一秒视觉钩子",
            "main_action": "镜头围绕产品或仪器完成一次稳定运动",
            "scene_logic": "空间只用于说明真实服务环境，始终保持无人画面",
            "visual_memory_point": "包装、材质或仪器关键细节特写",
            "ending_action": "镜头停留在清晰产品特写上完成收口",
            "camera_profile": {
                "visual_style": "产品细节与真实空间展示",
                "camera": "稳定推近或轻微横移，每镜只做一次运动",
                "action_pool": ["产品外观推近", "材质细节横移", "仪器结构特写"],
                "ending": "清晰产品特写收口",
                "tone": "克制、干净、真实",
            },
        })
    else:
        strategy.update({
            "inferred_audience_tension": "用户需要通过空间变化理解项目气质与服务节奏",
            "single_minded_proposition": "让空间、象征物与光影自己完成叙事",
            "desired_action": "理解空间表达后再咨询门店",
        })
        creative.update({
            "title": "空间与光影叙事",
            "device": "空间、象征物与光影变化",
            "concept": "不依赖人物或产品，用环境线索完成广告表达",
            "conflict": "静止空间缺少可感知的情绪与节奏",
            "turn": "光影、动线和象征物依次变化并在结尾收口",
            "world_setting": "克制、干净的无人叙事空间",
            "product_role": "不使用产品，空间本身承担主体作用",
            "visual_hook": "第一秒出现明确的光影或空间规则变化",
            "tagline": "让空间自己说话。",
        })
        execution.update({
            "video_goal": "project_ad",
            "creative_mechanism": "空间与象征物叙事",
            "world_setting": "无人空间与抽象光影",
            "visual_hook": "第一秒出现可见的空间或光影变化",
            "ad_event": "空间规则发生一次清晰变化",
            "main_action": "光线、动线或象征物完成一次稳定变化",
            "scene_logic": "全程保持无人且不出现产品或仪器",
            "visual_memory_point": "光影边界、空间动线或象征物的变化",
            "ending_action": "空间恢复稳定构图并完成收口",
            "camera_profile": {
                "visual_style": "克制的空间与光影叙事",
                "camera": "稳定推近或轻微横移，每镜只做一次运动",
                "action_pool": ["光影移动", "空间动线显现", "象征物轻微变化"],
                "ending": "稳定空间构图收口",
                "tone": "克制、干净、真实",
            },
        })
    for index, shot in enumerate(content.get("shots") or [], 1):
        shot["required_assets"] = list(required_assets)
        shot["voice_role"] = "画外音"
        if is_creative:
            shot["opening_frame"] = _no_person_safe_text(
                shot.get("opening_frame"),
                f"{world_setting}的规则已在第一帧可见，{subject_name}正触发异常变化",
            )
            shot["visual"] = _no_person_safe_text(
                shot.get("visual"),
                f"{world_setting}中的第 {index} 镜，由{subject_name}推进冲突",
            )
            shot["character_action"] = _no_person_safe_text(
                shot.get("character_action") or shot.get("task_action"),
                (
                    "产品、道具、光影或镜头完成一次明确变化"
                    if include_product
                    else "象征物、光影、空间或镜头完成一次明确变化"
                ),
            )
            shot["task_action"] = _no_person_safe_text(
                shot.get("task_action") or shot.get("character_action"),
                (
                    "产品、道具或环境按既定题材规则完成本镜推进"
                    if include_product
                    else "象征物、光影或空间按既定题材规则完成本镜推进"
                ),
            )
            shot["scene_role"] = _no_person_safe_text(
                shot.get("scene_role"), f"{world_setting}承担本镜冲突与视觉符号递进",
            )
            shot["camera_plan"] = _no_person_safe_text(
                shot.get("camera_plan"), "只做一次稳定推进或横移，跟随本镜物件变化",
            )
            shot["performance_note"] = "以物件变化、光影和空间节奏递进信息，声音仅使用画外音"
        elif include_product:
            shot.update({
                "opening_frame": (
                    f"{product_name}置于真实门店服务区，镜头从空间自然落到主体"
                    if include_scene else f"{product_name}独立置于干净台面，镜头准备展示外观与细节"
                ),
                "visual": f"无人产品展示，第 {index} 镜突出{product_name}外观、材质与关键细节",
                "character_action": "镜头围绕产品或仪器完成一次稳定推近、横移或景别变化",
                "task_action": "主体保持稳定，通过单次镜头运动展示包装、材质或仪器结构",
                "scene_role": (
                    "门店空间用于说明真实服务环境，画面始终保持无人状态"
                    if include_scene else "简洁商业背景用于突出产品主体，画面始终保持无人状态"
                ),
                "performance_note": "以特写和空间节奏递进信息，声音仅使用画外音",
            })
        else:
            shot.update({
                "opening_frame": (
                    "真实无人空间中，第一束光或空间边界准备发生变化"
                    if include_scene
                    else "干净的无人空间中，光影边界清晰可见"
                ),
                "visual": f"无人空间叙事，第 {index} 镜由光影、动线或象征物推进",
                "character_action": "光线、空间边界或象征物完成一次明确变化",
                "task_action": "通过单次镜头运动展示空间节奏，不出现人物或产品",
                "scene_role": (
                    "真实门店空间承担叙事主体，画面始终保持无人状态"
                    if include_scene else "模型生成的简洁空间承担叙事主体"
                ),
                "performance_note": "以物件变化、光影和空间节奏递进信息，声音仅使用画外音",
            })
    content["script_text"] = "".join(str(shot.get("dialogue", "")) for shot in content.get("shots") or [])
    postprocess = content.setdefault("postprocess", {})
    if not is_creative:
        postprocess.update({
            "caption_text": "先看清细节，再决定是否适合。",
            "cta": "了解产品与项目后再咨询门店",
        })
    production = content.setdefault("production", {})
    production.update({
        "fallback_plan": (
            (
                f"保留{world_setting}和第一秒钩子，只用产品、道具、环境与镜头推进"
                if include_product
                else f"保留{world_setting}和第一秒钩子，只用象征物、光影、空间与镜头推进"
            )
            if is_creative else (
                "只展示产品、仪器和门店空间"
                if include_product else "只展示空间、象征物与光影变化"
            )
        ),
        "no_person_rule": "不得出现人体局部、人影或镜中倒影",
    })
    content["presenter_mode"] = "none"
    return content


def _validate(content, store, expected_duration=30):
    if not isinstance(content, dict) or not isinstance(content.get("shots"), list) or not content["shots"]:
        raise ValueError("广告脚本必须包含至少一个镜头")
    expected_duration, fallback_durations = _duration_profile(expected_duration)
    if len(content["shots"]) != len(fallback_durations):
        raise ValueError(f"{expected_duration} 秒广告脚本必须包含 {len(fallback_durations)} 个镜头")
    content["duration"] = expected_duration
    content["store"] = {
        "name": store.get("name", ""),
        "industry": store.get("industry", ""),
        "main_offer": store.get("main_project", ""),
    }
    for index, shot in enumerate(content["shots"], 1):
        shot["order"] = index
        shot["duration"] = int(shot.get("duration") or fallback_durations[index - 1])
        if not 2 <= shot["duration"] <= 10:
            shot["duration"] = fallback_durations[index - 1]
        shot["required_assets"] = ["person", "scene"]
        shot["video_prompt"] = ""
        shot["negative_prompt"] = ""
        for key in ("visual", "character_action", "dialogue", "voice_role", "shot_type"):
            shot[key] = str(shot.get(key, "")).strip()
        if not shot["dialogue"] or not shot["visual"] or not shot["character_action"]:
            raise ValueError("广告脚本缺少台词、画面或人物动作")
        # V5: 保留并规范化新增分镜字段（LLM 有生成即保留，没有则留空字符串）
        for v5_key in ("opening_frame", "task_action", "scene_role", "camera_plan", "performance_note"):
            shot[v5_key] = str(shot.get(v5_key, "")).strip()
    if sum(int(shot["duration"]) for shot in content["shots"]) != expected_duration:
        for shot, duration in zip(content["shots"], fallback_durations):
            shot["duration"] = duration
    content["script_text"] = str(content.get("script_text") or "".join(shot["dialogue"] for shot in content["shots"])).strip()
    return content


def _merge_compact_script(base, raw, store, expected_duration):
    """Use AI for the creative core while keeping execution metadata deterministic."""
    compact = _validate(_extract_json(raw), store, expected_duration)
    for base_shot, compact_shot in zip(base["shots"], compact["shots"]):
        for key in ("dialogue", "visual", "character_action"):
            base_shot[key] = compact_shot[key]
    base["script_text"] = "".join(shot["dialogue"] for shot in base["shots"])
    return base


def generate_ad_script(store, person, scene, creative_brief="", template_id="refuse_to_sell", video_goal="project_ad", product=None, selected_idea=None, presenter_mode="platform"):
    person = person or {}
    scene = scene or {}
    no_person = str(presenter_mode or "").strip() == "none"
    selected_required_assets = (
        (selected_idea or {}).get("required_assets")
        if isinstance((selected_idea or {}).get("required_assets"), list)
        else []
    )
    include_product = bool(product) or "product" in selected_required_assets
    expected_duration, durations = _duration_profile((selected_idea or {}).get("duration_tier", 30))
    base = _fallback(store, person, scene, creative_brief, template_id, video_goal, product, selected_idea)
    if no_person:
        base = _adapt_no_person_script(
            base, scene, product, include_product=include_product,
        )
    api_key = llm_config()["api_key"]
    if not api_key:
        return base, "fallback", "未配置火山文本模型 API Key，已使用本地备用脚本"
    # Generate only the three creative fields per shot. The remaining Seedance
    # execution structure comes from the deterministic local template below.
    selected = selected_idea or {}
    compact_prompt = f"""
为实体门店生成 {expected_duration} 秒短视频脚本。只返回严格 JSON，不要解释。
对象：{store.get('main_project', '')}；方向：{video_goal}
已选创意：标题 {selected.get('title', '')}；钩子 {selected.get('first_hook', '')}；卖点 {selected.get('core_selling_point', '')}；玩法 {selected.get('creative_mechanism', '')}
创意世界：{selected.get('world_setting', '')}；第一秒画面：{selected.get('visual_hook', '')}；产品角色：{selected.get('product_role', '')}
创意板块：{json.dumps(selected.get('creative_module_ids') or [], ensure_ascii=False)}
Chat 创意确认卡：{json.dumps(selected.get('creative_card') or {}, ensure_ascii=False)}
用户补充：{creative_brief or '无'}
严格返回 {{"shots":[...]}}，必须正好 {len(durations)} 镜。
每镜只含 dialogue、visual、character_action 三个字段；每个字段不超过 36 个中文字符。
	第一镜必须有可见动作或冲突；{'全程不得出现人物、真人手部或身体，visual 和 character_action 只能描述产品、仪器、镜头或无人空间的变化' if no_person else ('必须保持上述题材世界、冲突升级和产品角色，不能退回普通门店口播' if selected.get('creation_mode') == 'creative' else '单人物、单门店场景')}；不编造价格、优惠、疗效、资质、案例或名额。
""".strip()
    try:
        max_tokens = {10: 360, 20: 560, 30: 700, 40: 900}.get(expected_duration, 700)
        message, _ = chat_json(
            [{"role": "system", "content": "你是实体门店短视频文案导演，只返回严格 JSON。"}, {"role": "user", "content": compact_prompt}],
            max_tokens=max_tokens,
            temperature=0.72,
        )
        merged = _merge_compact_script(base, message, store, expected_duration)
        return (
            _adapt_no_person_script(
                merged, scene, product, include_product=include_product,
            )
            if no_person else merged
        ), "volcengine", None
    except Exception as exc:
        return base, "fallback", str(exc)[:300]

    # Legacy full-schema prompt retained below for reference only; it is
    # intentionally unreachable because its 2400-token response times out.
    template = template_hint(template_id)
    goal_desc = VIDEO_GOALS.get(str(video_goal or "").strip()) or VIDEO_GOALS.get(template.get("goal"), VIDEO_GOALS["project_ad"])
    prompt = f"""
把用户选定的广告方案扩写成可由 Seedance 2.0 执行的门店短视频脚本。只返回严格 JSON，不要解释或 Markdown。

本次输入：
- 门店名称：{store.get('name', '')}
- 行业：{store.get('industry', '')}
- 主推项目：{store.get('main_project', '')}
- 人物素材名称：{person.get('name', '')}
- 人物素材说明：{person.get('description', '') or '正面人物参考图，可作为唯一出镜人物'}
- 场景素材名称：{scene.get('name', '')}
- 场景素材说明：{scene.get('description', '') or '真实门店环境参考图'}
- 产品/项目素材名称：{(product or {}).get('name', '')}
- 产品/项目素材说明：{(product or {}).get('description', '') or '如模板需要产品，则参考该产品或项目素材；如不需要，可忽略'}
- 本次视频目标：{goal_desc}
- 本次固定广告模板：{template['name']}
- 模板所属方向：{template.get('goal', video_goal)}
- 模板结构：{template['structure']}
- 模板参考开头：{template['hook']}
- 模板参考脚本：{template['sample']}
- 模板画面动作：{template['visual']}
- 用户已选广告想法：{json.dumps(selected_idea or {}, ensure_ascii=False)}
- 用户补充要求：{creative_brief or '无，由你选择最有网感且容易执行的创意'}

必须生成一条 {expected_duration} 秒、一个主要可见人物、单门店场景的短视频。
镜头数量必须严格为 {len(durations)} 个，镜头时长依次为：{durations}。
若“用户已选广告想法”不为空，必须优先服从该想法的 duration_tier、核心宣传点、前两秒钩子、创意机制、广告世界观、产品/项目角色和画面钩子，不要换题。
第一镜第一秒必须发生可见广告事件，不能是普通寒暄、普通科普或门店介绍。
每个镜头只做一个主要动作，但要有广告镜头感：开场推近、中段停顿、结尾近景收口。
若目标是项目广告或到店引流，结尾必须引导预约；若目标是人物 IP 或同行共情，结尾必须形成观点记忆点，不要硬卖。

V5 新要求 - 每个镜头必须包含以下字段（不能只写台词和普通动作）：
- opening_frame: 第一帧画面描述（人物要离镜头近、身体略侧、场景有前景线索，不能死站正中）
- task_action: 人物正在完成的具体任务动作（不能写"自然介绍"或"面对镜头讲解"，要写具体行为如"轻轻把项目卡推回"）
- scene_role: 门店场景在本镜的叙事作用（接待区/护理床/产品区分别代表什么含义，不是"背景是门店"）
- camera_plan: 机位和运镜（每镜只允许一次镜头运动，不能要求环绕、多次推拉、大幅走位）
- performance_note: 人物表情和语气变化节点（开场→转折→结尾的情绪弧线）

视频方向镜头风格（必须根据 video_goal 使用对应风格）：
- ip_building: 真实工作记录，轻微手持，结尾停在表情，不硬卖
- project_ad: 开场快速推近，中段轻微侧移，结尾近景收口，第一秒必须有广告事件
- store_traffic: 接待区中景，轻微横移带出空间，结尾温和近景，低门槛邀请到店

顶层 JSON 必须包含：store、assets、strategy、creative、execution_plan、duration、script_text、shots、postprocess、compliance、production。
creative 至少包含 title、device、concept、conflict、turn、world_setting、product_role、visual_hook、tagline。
每个 shots 项必须包含 order、duration、shot_type、visual、character_action、dialogue、voice_role、required_assets、opening_frame、task_action、scene_role、camera_plan、performance_note。
不编造价格、优惠、疗效、资质、案例、名额和检测结论；字幕、门店名、价格、二维码全部留给后期。
""".strip()
    payload = {
        "model": llm_config()["model"],
        "messages": [
            {"role": "system", "content": "你是实体门店短视频内容总监，能分别创作人物 IP、项目广告、到店引流和同行共情内容，只返回严格 JSON。每个镜头必须包含 opening_frame、task_action、scene_role、camera_plan、performance_note 字段。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.9,
        "max_tokens": 2400,
        "response_format": {"type": "json_object"},
    }
    try:
        message, _ = chat_json(payload["messages"], max_tokens=payload["max_tokens"], temperature=payload["temperature"])
        return _validate(_extract_json(message), store, expected_duration), "volcengine", None
    except Exception as exc:
        warning = str(exc)[:300]
        return _fallback(store, person, scene, creative_brief, template_id, video_goal, product, selected_idea), "fallback", warning


def campaign_script_route(route_id, script_pack_type=None):
    """Resolve one of the five stable local-life campaign directions."""
    route_id = str(route_id or "").strip()
    routes = (
        MASSAGE_C_END_SCRIPT_ROUTES
        if route_id.startswith("massage_") else
        campaign_script_routes(script_pack_type)
    )
    return next(
        (item for item in routes if item["route_id"] == route_id),
        routes[0],
    )


CAMPAIGN_CONTENT_MODES = {"boss_talk", "ai_micro_story"}


def campaign_template_spec(
    content_mode=None,
    target_duration=None,
    script_pack_type=None,
):
    """Return the native execution contract for a local campaign template.

    ``content_mode=None`` deliberately keeps the V0.2 20-second campaign
    contract replayable.  New one-click runs always persist an explicit mode.
    """
    mode = str(content_mode or "").strip().lower()
    if not mode:
        return {
            "content_mode": None,
            "duration": 20,
            "durations": [7, 7, 6],
            "creation_mode": "standard",
        }
    if mode not in CAMPAIGN_CONTENT_MODES:
        raise ValueError("视频类型只能选择老板口播或 AI 微剧情")
    if (
        mode == "boss_talk"
        and str(script_pack_type or "").strip() == MASSAGE_C_END_SCRIPT_PACK
    ):
        return {
            "content_mode": mode,
            "duration": 15,
            "durations": [5, 5, 5],
            "creation_mode": "standard",
            "generation_mode": "single_task",
        }
    if mode == "ai_micro_story":
        duration = 15 if int(target_duration or 0) == 15 else 12
        return {
            "content_mode": mode,
            "duration": duration,
            "durations": [5, 5, 5] if duration == 15 else [4, 4, 4],
            "creation_mode": "creative",
        }
    return {
        "content_mode": mode,
        "duration": 20,
        "durations": [7, 7, 6],
        "creation_mode": "standard",
    }


def _campaign_string_list(value):
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(
        str(item).strip()
        for item in value
        if str(item or "").strip()
    ))


_CAMPAIGN_PRESENTER_TEXT_FIELDS = (
    "display_name",
    "role_title",
    "speaking_tone",
    "voice_strategy",
)
_CAMPAIGN_PRESENTER_LIST_FIELDS = (
    "persona_keywords",
    "business_beliefs",
    "service_promises",
    "preferred_phrases",
    "forbidden_phrases",
)


def _campaign_safe_presenter_profile(value):
    """Keep only bounded, non-provider persona fields for script writing."""
    source = value if isinstance(value, dict) else {}
    snapshot = {}
    for key in _CAMPAIGN_PRESENTER_TEXT_FIELDS:
        text = str(source.get(key) or "").strip()[:200]
        if text:
            snapshot[key] = text
    for key in _CAMPAIGN_PRESENTER_LIST_FIELDS:
        items = [
            str(item or "").strip()[:120]
            for item in _campaign_string_list(source.get(key))
            if str(item or "").strip()
        ][:20]
        if items:
            snapshot[key] = items
    return snapshot


def _campaign_offer_snapshot(offer):
    offer = offer if isinstance(offer, dict) else {}
    snapshot = {}
    for key in (
        "id",
        "version",
        "name",
        "original_price",
        "deal_price",
        "service_duration",
        "confirmed_total_duration",
        "usage_limits",
        "validity_text",
        "default_cta",
        "source_text",
        "fact_source",
    ):
        value = str(offer.get(key) or "").strip()
        if key == "source_text" and value:
            value = _campaign_safe_offer_summary(offer)
        elif key == "name" and value and _campaign_unsafe_claims(value):
            value = _campaign_remove_unsafe_claims(value)
        elif key == "service_duration" and value:
            duration_match = re.search(r"\d{1,3}\s*分钟", value)
            value = value if duration_match else ""
        if value:
            snapshot[key] = value
    components = _campaign_offer_components(offer)
    if components:
        snapshot["components"] = components
        snapshot["components_confirmed"] = bool(
            offer.get("components_confirmed")
        )
    for key in ("platforms", "service_items", "benefits", "target_customers", "selling_points"):
        values = [
            (
                _campaign_remove_unsafe_claims(value)
                if _campaign_unsafe_claims(value) else value
            )
            for value in _campaign_string_list(offer.get(key))
            if (
                _campaign_remove_unsafe_claims(value)
                if _campaign_unsafe_claims(value) else value
            )
        ]
        values = [
            cleaned for cleaned in values
            if cleaned and not _campaign_unsafe_claims(cleaned)
        ]
        if values:
            snapshot[key] = values
    return snapshot


def _campaign_platform(platform):
    value = str(platform or "").strip().lower()
    aliases = {
        "抖音": "douyin",
        "美团": "meituan",
        "douyin": "douyin",
        "meituan": "meituan",
    }
    return aliases.get(value, value or "douyin")


def _campaign_price_text(value):
    value = str(value or "").strip()
    if not value:
        return ""
    match = re.search(r"[￥¥]?\s*\d+(?:\.\d+)?\s*(?:元)?", value)
    if not match:
        return ""
    price = re.sub(r"\s+", "", match.group(0))
    return price if price.endswith("元") else f"{price}元"


def _campaign_duration_text(value):
    value = str(value or "").strip()
    if not value:
        return ""
    match = re.search(
        r"(?<![\d.])(\d+(?:\.\d+)?)\s*(分钟|小时)(?!\d)",
        value,
    )
    if match:
        return (
            f"{_campaign_decimal_token(match.group(1))}"
            f"{match.group(2)}"
        )
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return f"{_campaign_decimal_token(value)}分钟"
    return value


def _campaign_offer_components(offer):
    """Return confirmed ordered components without inventing legacy pairings."""
    offer = offer if isinstance(offer, dict) else {}
    raw_components = (
        offer.get("components")
        if isinstance(offer.get("components"), list)
        else []
    )
    components = []
    for index, raw in enumerate(raw_components, 1):
        if not isinstance(raw, dict):
            continue
        name = _campaign_remove_unsafe_claims(raw.get("name"))
        if not name or _campaign_unsafe_claims(name):
            continue
        duration_text = _campaign_duration_text(
            raw.get("duration_text")
        )
        component_id = str(
            raw.get("component_id") or f"component_{index}"
        ).strip()
        components.append({
            "component_id": component_id,
            "name": name,
            "duration_text": duration_text,
            "duration_minutes": raw.get("duration_minutes"),
            "source_text": str(raw.get("source_text") or "").strip(),
            "order": index,
            "label": f"{duration_text}{name}" if duration_text else name,
        })
    return components


def _campaign_has_offer_info(offer):
    offer = offer if isinstance(offer, dict) else {}
    return bool(
        offer.get("id")
        or str(offer.get("source_text") or "").strip()
        or str(offer.get("deal_price") or "").strip()
        or str(offer.get("original_price") or "").strip()
        or str(offer.get("service_duration") or "").strip()
        or _campaign_offer_components(offer)
        or _campaign_string_list(offer.get("service_items"))
        or _campaign_string_list(offer.get("benefits"))
    )


def _campaign_cta(store, offer, platform):
    offer = offer if isinstance(offer, dict) else {}
    supplied = str(
        offer.get("default_cta")
        or (store or {}).get("default_cta")
        or ""
    ).strip()
    # 成片需要同时适配抖音和美团。商家可以提供自己的行动文案，但
    # 单平台位置词和“系统已经挂链”一律不进入口播。
    if supplied and not re.search(
        r"(系统|平台).{0,6}(自动|已经).{0,6}(挂|绑定).{0,4}链接"
        r"|自动挂链|抖音|美团|左下角|视频下方",
        supplied,
    ):
        return supplied
    has_offer_info = _campaign_has_offer_info(offer)
    if not has_offer_info:
        return "想了解具体项目和到店安排，可以先留言问问。"
    return "点开团购看看项目详情，拿不准可以先留言问问。"


def _campaign_massage_cta(route_id, store, offer, platform):
    """Give every massage direction a distinct, cross-platform closing beat."""
    has_offer_info = _campaign_has_offer_info(offer)
    if route_id == "massage_pain_seed":
        return _campaign_cta(store, offer, platform)
    if route_id == "massage_project_compare":
        return (
            "先看清团购里的项目内容，拿不准就留言问门店，再决定怎么选。"
            if has_offer_info else
            "先看清项目再选，拿不准就留言问门店，确认以后再安排。"
        )
    if route_id == "massage_trust_commitment":
        return (
            "第一次来想先问清楚的，看看团购内容，再向门店确认预约安排。"
            if has_offer_info else
            "第一次来想先问清楚的，留言问好项目和预约安排再决定。"
        )
    if route_id == "massage_after_work":
        return (
            "想给下班留一段放松时间，点开团购看看项目详情。"
            if has_offer_info else
            "想给下班留一段放松时间，先点开看看项目和到店安排。"
        )
    if route_id == "massage_local_benefit":
        return (
            "同城想来体验的，先看清团购内容和使用方式再预约。"
            if has_offer_info else
            "同城想了解的，先看看项目，再问清到店安排。"
        )
    return _campaign_cta(store, offer, platform)


def _campaign_offer_fact_line(offer, *, benefit_first=False):
    offer = offer if isinstance(offer, dict) else {}
    source_text = str(offer.get("source_text") or "").strip()
    if source_text:
        safe_summary = _campaign_safe_offer_summary(offer)
        if safe_summary:
            return safe_summary
    offer_name = _campaign_remove_unsafe_claims(
        offer.get("name") or "本次团购"
    ) or "本次团购"
    original_price = _campaign_price_text(offer.get("original_price"))
    deal_price = _campaign_price_text(offer.get("deal_price"))
    service_items = [
        cleaned for cleaned in (
            _campaign_remove_unsafe_claims(value)
            for value in _campaign_string_list(offer.get("service_items"))
        )
        if cleaned and not _campaign_unsafe_claims(cleaned)
    ]
    benefits = [
        cleaned for cleaned in (
            _campaign_remove_unsafe_claims(value)
            for value in _campaign_string_list(offer.get("benefits"))
        )
        if cleaned and not _campaign_unsafe_claims(cleaned)
    ]
    duration_match = re.search(
        r"\d{1,3}\s*分钟",
        str(offer.get("service_duration") or ""),
    )
    service_duration = (
        re.sub(r"\s+", "", duration_match.group(0))
        if duration_match else ""
    )

    price_part = ""
    if original_price and deal_price:
        price_part = f"原价{original_price}，团购价{deal_price}"
    elif deal_price:
        price_part = f"团购价{deal_price}"
    elif original_price:
        price_part = f"页面原价{original_price}"
    service_part = "、".join(service_items[:2])
    if service_part and service_duration:
        service_part = f"{service_part}，服务{service_duration}"
    elif service_duration:
        service_part = f"服务{service_duration}"
    benefit_part = "、".join(benefits[:2])
    if benefit_part:
        benefit_part = f"另含{benefit_part}"

    ordered = (
        (benefit_part, price_part, service_part)
        if benefit_first else (price_part, service_part, benefit_part)
    )
    facts = [item for item in ordered if item]
    return "；".join(facts[:2]) or (
        f"可以先了解{offer_name}，具体项目和到店安排以门店实际信息为准"
    )


def _campaign_store_scene(store):
    store = store if isinstance(store, dict) else {}
    strengths = _campaign_string_list(store.get("environment_strengths"))
    features = _campaign_string_list(store.get("store_features"))
    return (strengths + features + ["真实门店空间"])[0]


def _campaign_route_family(route_id):
    route_id = str(route_id or "").strip()
    aliases = {
        "massage_pain_seed": "pain_point",
        "massage_project_compare": "group_buy_benefit",
        "massage_trust_commitment": "professional_trust",
        "massage_after_work": "real_store_scene",
        "massage_local_benefit": "group_buy_benefit",
    }
    return aliases.get(route_id, route_id)


def _campaign_merchant_facts(store, offer):
    store = store if isinstance(store, dict) else {}
    offer = offer if isinstance(offer, dict) else {}
    store_brief = str(
        store.get("source_text")
        or store.get("natural_language_intro")
        or ""
    ).strip()
    offer_brief = str(offer.get("source_text") or "").strip()
    return store_brief, offer_brief


_CAMPAIGN_UNSAFE_CLAIM_PATTERNS = (
    ("根治", r"根治"),
    ("治愈", r"治愈"),
    ("治疗", r"治疗"),
    ("颈椎病", r"颈椎病"),
    ("腰椎病", r"腰椎病"),
    ("改善失眠", r"改善失眠"),
    ("保证", r"保证(?:有效|见效|治愈|改善)?"),
    ("百分百", r"(?:百分之百|100\s*%)"),
    ("绝对有效", r"绝对(?:有效|见效)"),
    ("药到病除", r"药到病除"),
)
_CAMPAIGN_EXPLICIT_COMMITMENTS = (
    "不会强推办卡",
    "不强推办卡",
    "无推销",
    "不推销",
    "不强行推销",
    "无隐形消费",
    "不临时加价",
    "不办卡",
    "不强制办卡",
    "一客一换",
    "用品消毒",
    "环境干净",
    "正规门店",
)
_CAMPAIGN_META_SIGNALS = (
    "视频真实自然",
    "真实自然一点",
    "视频自然一点",
    "不要太夸张",
    "帮我生成",
    "做成视频",
    "适合抖音",
    "适合美团",
    "想要引流",
)


def _campaign_has_spoken_meta(*texts):
    """Keep internal fact/safety wording out of publishable dialogue."""
    joined = " ".join(str(text or "") for text in texts)
    forbidden = load_massage_script_contract().get(
        "forbidden_spoken_meta",
        [],
    )
    return any(str(term or "") in joined for term in forbidden if term)


def _campaign_unsafe_claims(*texts):
    joined = " ".join(str(text or "") for text in texts)
    result = []
    for label, pattern in _CAMPAIGN_UNSAFE_CLAIM_PATTERNS:
        if re.search(pattern, joined, re.IGNORECASE) and label not in result:
            result.append(label)
    return result


def _campaign_remove_unsafe_claims(text):
    value = str(text or "").strip()
    for _, pattern in _CAMPAIGN_UNSAFE_CLAIM_PATTERNS:
        value = re.sub(pattern, "", value, flags=re.IGNORECASE)
    return re.sub(r"\s+", "", value).strip("，。；、,; ")


def _campaign_timed_projects(*texts):
    projects = []
    service_markers = (
        "推拿", "按摩", "spa", "精油", "足疗", "采耳", "艾灸", "理疗",
        "肩颈", "腰背", "全身放松",
    )
    for text in texts:
        value = str(text or "")
        duration_matches = list(re.finditer(
            r"(?<!\d)(\d{1,3})\s*分钟",
            value,
            re.IGNORECASE,
        ))
        for index, match in enumerate(duration_matches):
            duration = f"{match.group(1)}分钟"
            next_start = (
                duration_matches[index + 1].start()
                if index + 1 < len(duration_matches) else len(value)
            )
            raw_name = value[match.end():next_start]
            raw_name = re.split(
                r"[，。；、,\n]",
                raw_name,
                maxsplit=1,
            )[0]
            name = re.split(
                r"[（(]|适合|针对|主打|团购|价格|想吸引|想要|视频"
                r"|(?:仅需|只要|到手价)?\s*[¥￥]?\s*\d+(?:\.\d+)?\s*元",
                raw_name,
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0]
            name = _campaign_remove_unsafe_claims(name)
            name = re.sub(
                r"^(?:做|体验|项目是|和|与|及|以及|/)+",
                "",
                name,
            ).strip()
            name = re.sub(r"(?:和|与|及|以及|/)+$", "", name).strip()
            if (
                len(name) < 2
                or not any(marker in name.lower() for marker in service_markers)
            ):
                continue
            item = {
                "name": name,
                "duration": duration,
                "label": f"{duration}{name}",
            }
            if item["label"] not in [row["label"] for row in projects]:
                projects.append(item)
    return projects[:4]


def _campaign_fact_profile(store, offer):
    store = store if isinstance(store, dict) else {}
    offer = offer if isinstance(offer, dict) else {}
    store_brief, offer_brief = _campaign_merchant_facts(store, offer)
    source_texts = [store_brief, offer_brief]
    unsafe_claims = _campaign_unsafe_claims(
        *source_texts,
        json.dumps(
            {
                "store_strengths": store.get("professional_strengths") or [],
                "offer_points": offer.get("selling_points") or [],
                "benefits": offer.get("benefits") or [],
            },
            ensure_ascii=False,
        ),
    )
    structured_components = _campaign_offer_components(offer)
    projects = [
        {
            "name": item["name"],
            "duration": item["duration_text"],
            "label": item["label"],
        }
        for item in structured_components
    ]
    if not structured_components:
        projects = _campaign_timed_projects(*source_texts)
        structured_items = _campaign_string_list(offer.get("service_items"))
        structured_duration_match = re.search(
            r"\d{1,3}\s*分钟",
            str(offer.get("service_duration") or ""),
        )
        structured_duration = (
            re.sub(r"\s+", "", structured_duration_match.group(0))
            if structured_duration_match else ""
        )
        for index, raw_name in enumerate(structured_items):
            name = _campaign_remove_unsafe_claims(raw_name)
            if not name or _campaign_unsafe_claims(name):
                continue
            duration = structured_duration if len(structured_items) == 1 else ""
            label = f"{duration}{name}" if duration else name
            if label not in [row["label"] for row in projects]:
                projects.append({
                    "name": name,
                    "duration": duration,
                    "label": label,
                })
    projects = projects[:4]

    combined_source = " ".join(source_texts)
    store_kind_match = re.search(
        r"(按摩店|推拿店|养生馆|理疗馆|SPA馆|spa馆|按摩馆)",
        combined_source,
        re.IGNORECASE,
    )
    store_kind = (
        store_kind_match.group(1)
        if store_kind_match else
        str(store.get("industry") or "按摩门店").strip()
    )
    source_city = ""
    if store_kind_match:
        store_kind_pattern = (
            r"(?:按摩店|推拿店|养生馆|理疗馆|SPA馆|spa馆|按摩馆)"
        )
        natural_location = re.search(
            r"(?:我在|我们在|位于|坐标在?)"
            r"([\u4e00-\u9fff]{2,8}?)"
            r"(?=(?:开了|开着|经营|有|做)(?:一间|一家|家)?"
            + store_kind_pattern
            + r")",
            combined_source,
            re.IGNORECASE,
        )
        compact_location = re.search(
            r"([\u4e00-\u9fff]{2,6})(?=" + store_kind_pattern + r")",
            combined_source,
            re.IGNORECASE,
        )
        source_city = (
            natural_location.group(1)
            if natural_location else
            compact_location.group(1)
            if compact_location else ""
        )
    # The city is a separately confirmed profile field in the new flow, so it
    # is more trustworthy than a guess from conversational prose.
    city = str(store.get("city") or "").strip() or source_city

    target_customers = (
        _campaign_string_list(offer.get("target_customers"))
        or _campaign_string_list(store.get("target_customers"))
    )
    if target_customers:
        target_audience = "、".join(target_customers[:2])
    elif "上班族" in combined_source:
        modifiers = []
        if "久坐" in combined_source:
            modifiers.append("久坐")
        if "下班累" in combined_source or "下班疲惫" in combined_source:
            modifiers.append("下班疲惫")
        target_audience = (
            f"{'、'.join(modifiers)}的上班族"
            if modifiers else "上班族"
        )
    else:
        target_audience = "同城有放松需求的顾客"

    commitments = [
        phrase for phrase in _CAMPAIGN_EXPLICIT_COMMITMENTS
        if phrase in combined_source
        or phrase in json.dumps(store, ensure_ascii=False)
        or phrase in json.dumps(offer, ensure_ascii=False)
    ]
    prices = []
    for value in (
        _campaign_price_text(offer.get("deal_price")),
        _campaign_price_text(offer.get("original_price")),
    ):
        if value and value not in prices:
            prices.append(value)
    for text in source_texts:
        for value in re.findall(
            r"(?:团购价|到手价|仅需|只要|价格)?\s*[¥￥]?\s*\d+(?:\.\d+)?\s*元",
            str(text or ""),
        ):
            value = re.sub(r"\s+", "", value)
            if value and value not in prices:
                prices.append(value)

    benefits = []
    for value in _campaign_string_list(offer.get("benefits")):
        cleaned = _campaign_remove_unsafe_claims(value)
        if cleaned and not _campaign_unsafe_claims(cleaned):
            benefits.append(cleaned)

    facts_used = []
    store_label = f"{city}{store_kind}" if city else store_kind
    if store_label:
        facts_used.append(store_label)
    facts_used.extend(row["label"] for row in projects[:2])
    if target_audience != "同城有放松需求的顾客":
        facts_used.append(f"目标人群：{target_audience}")
    facts_used.extend(prices[:1])
    facts_used.extend(commitments[:2])
    facts_used.extend(benefits[:1])
    return {
        "city": city,
        "store_kind": store_kind,
        "store_label": store_label or "按摩门店",
        "projects": projects,
        "target_audience": target_audience,
        "commitments": list(dict.fromkeys(commitments)),
        "prices": prices,
        "benefits": benefits,
        "unsafe_claims_filtered": unsafe_claims,
        "meta_signals_removed": [
            signal for signal in _CAMPAIGN_META_SIGNALS
            if signal in combined_source
        ],
        "facts_used": list(dict.fromkeys(facts_used)),
    }


def campaign_store_facts_from_brief(store_brief):
    """Compile the current massage brief without inheriting an old store profile."""
    store_brief = str(store_brief or "").strip()
    profile = _campaign_fact_profile(
        {
            "source_text": store_brief,
            "natural_language_intro": store_brief,
        },
        {},
    )
    projects = [row["label"] for row in profile["projects"][:4]]
    return {
        "name": profile["store_label"] or "按摩门店",
        "industry": "按摩推拿",
        "city": profile["city"],
        "main_project": "、".join(projects) or "按摩推拿到店服务",
        "target_customers": (
            [profile["target_audience"]]
            if profile["target_audience"] != "同城有放松需求的顾客"
            else []
        ),
    }


def _campaign_safe_offer_summary(offer):
    profile = _campaign_fact_profile({}, offer)
    parts = [
        *[row["label"] for row in profile["projects"][:2]],
        *profile["prices"][:1],
        *profile["benefits"][:1],
        *profile["commitments"][:1],
    ]
    return "，".join(list(dict.fromkeys(part for part in parts if part)))


def _campaign_delivery_metadata(route_id, store, offer):
    store_brief, offer_brief = _campaign_merchant_facts(store, offer)
    fact_profile = _campaign_fact_profile(store, offer)
    route_family = _campaign_route_family(route_id)
    bgm_by_route = {
        "pain_point": {
            "track_id": "healing_soft_01",
            "mood": "轻柔治愈、开场有轻微停顿感",
            "instruction": "使用不抢人声的轻音乐，第一句后留半拍。",
        },
        "group_buy_benefit": {
            "track_id": "local_bright_01",
            "mood": "轻快清楚的本地生活科普感",
            "instruction": "节奏稳定，不使用夸张促销音效。",
        },
        "professional_trust": {
            "track_id": "steady_trust_01",
            "mood": "稳重、温和、真诚",
            "instruction": "低音量铺底，承诺或说明处不做煽情音效。",
        },
        "real_store_scene": {
            "track_id": "healing_soft_01",
            "mood": "下班后的舒缓夜间氛围",
            "instruction": "节奏放松但不拖沓，保留真实环境声空间。",
        },
    }
    if route_id == "massage_local_benefit":
        bgm = {
            "track_id": "local_bright_01",
            "mood": "轻快同城引流节奏",
            "instruction": "开场干脆，结尾 CTA 轻落点，不使用抢购警报音效。",
        }
    else:
        bgm = bgm_by_route.get(
            route_family,
            {
                "track_id": "healing_soft_01",
                "mood": "自然克制的本地生活节奏",
                "instruction": "音乐不抢人声，不制造虚假紧迫感。",
            },
        )
    selling_points = list(fact_profile["facts_used"])
    if not selling_points:
        name = str(offer.get("name") or store.get("main_project") or "").strip()
        if name:
            selling_points.append(name)
    fact_notes = [
        "门店信息只采用商家填写的门店介绍和已保存资料。",
        (
            "团购信息采用商家填写的团购原文。"
            if offer_brief else
            "商家未提供团购一句话，不展示具体价格、折扣、赠品或限时福利。"
        ),
    ]
    if fact_profile["meta_signals_removed"]:
        fact_notes.append("拍法和引流要求仅用于创作，不会原样写进人物台词。")
    if fact_profile["unsafe_claims_filtered"]:
        fact_notes.append(
            "已过滤商家输入中的医疗或绝对化表述："
            + "、".join(fact_profile["unsafe_claims_filtered"])
            + "。"
        )
    risk_notes = [
        "不得补造价格、优惠、赠品、服务时长、资质、案例或名额。",
        "不得把日常疲惫、紧绷等感受写成医疗诊断或效果承诺。",
        "发布和挂团购链接由商家自行完成，脚本不得声称系统已自动挂链。",
    ]
    if fact_profile["unsafe_claims_filtered"]:
        risk_notes.append("输入中的高风险功效承诺已降级，成片不得恢复。")
    return {
        "selling_points": selling_points,
        "bgm": bgm,
        "fact_notes": fact_notes,
        "risk_notes": risk_notes,
        "fact_profile": fact_profile,
        "fact_status": {
            "store_brief_provided": bool(store_brief),
            "offer_brief_provided": bool(offer_brief),
            "unsafe_claims_filtered": bool(
                fact_profile["unsafe_claims_filtered"]
            ),
        },
        "generation_strategy": (
            massage_script_strategy_metadata()
            if str(route_id or "").startswith("massage_")
            else {}
        ),
    }


def _campaign_fallback_idea(
    store,
    offer,
    platform,
    focuses,
    extra_instruction,
    route,
    presenter_mode,
    template_spec=None,
):
    store = store if isinstance(store, dict) else {}
    offer = offer if isinstance(offer, dict) else {}
    has_offer_info = _campaign_has_offer_info(offer)
    offer_name = _campaign_remove_unsafe_claims(
        offer.get("name") or store.get("main_project") or "到店体验"
    ) or "到店体验"
    scene_name = _campaign_store_scene(store)
    target_customers = (
        _campaign_string_list(offer.get("target_customers"))
        or _campaign_string_list(store.get("target_customers"))
    )
    target_audience = "、".join(target_customers[:2]) or "附近有相关服务需求的用户"
    selling_points = (
        _campaign_string_list(offer.get("selling_points"))
        or _campaign_string_list(store.get("professional_strengths"))
    )
    selling_points = [
        cleaned
        for cleaned in (
            _campaign_remove_unsafe_claims(value) for value in selling_points
        )
        if cleaned and not _campaign_unsafe_claims(cleaned)
    ]
    delivery = _campaign_delivery_metadata(route["route_id"], store, offer)
    if route["route_id"].startswith("massage_"):
        target_audience = delivery["fact_profile"]["target_audience"]
    selling_point = (
        selling_points[0]
        if selling_points else
        (delivery["selling_points"] or [f"围绕{offer_name}说明到店信息"])[0]
    )
    fact_line = _campaign_offer_fact_line(
        offer,
        benefit_first=_campaign_route_family(route["route_id"]) == "group_buy_benefit",
    )
    template_spec = template_spec or campaign_template_spec()
    content_mode = template_spec["content_mode"]
    is_micro_story = content_mode == "ai_micro_story"
    no_person = presenter_mode == "none"
    route_copy = {
        "pain_point": {
            "title": f"{offer_name}，先别凭感觉选",
            "customer_tension": "有体验需求，却担心项目不合适或信息看不明白",
            "mechanism": "日常犹豫切入，再用真实团购信息解除顾虑",
            "world": "真实门店接待区与项目区",
            "hook": "第一秒出现项目选择被暂停的动作，画外音提出常见犹豫" if no_person else "第一秒，服务人员把项目单轻放桌面，先问一句真实困扰",
            "first_hook": "一直想体验，又怕项目选不对？",
            "why": "先说出选择顾虑，再给真实信息，转化路径短",
        },
        "group_buy_benefit": {
            "title": f"{offer_name}团购内容一次讲清",
            "customer_tension": "团购名称很多，用户最怕价格和服务内容看不明白",
            "mechanism": "价格与服务内容逐项揭示",
            "world": "真实门店服务区与团购信息卡",
            "hook": "第一秒由镜头快速带出项目区，团购信息随后准确叠字" if no_person else "第一秒，服务人员指向项目区，马上讲团购里到底有什么",
            "first_hook": "这次团购不绕弯，价格和内容直接讲清。",
            "why": "真实价格和服务内容能降低下单前的不确定感",
        },
        "real_store_scene": {
            "title": f"先看看{offer_name}会在哪里体验",
            "customer_tension": "线上看到团购，却不确定线下环境是否真实",
            "mechanism": "真实空间路线带出团购项目",
            "world": scene_name,
            "hook": f"第一秒从{scene_name}的真实细节开始，镜头沿到店动线推进",
            "first_hook": "团购先别急着下单，先看看真实环境。",
            "why": "门店空间直接参与叙事，更容易建立到店预期",
        },
        "professional_trust": {
            "title": f"{offer_name}为什么要先把需求问清",
            "customer_tension": "用户担心只被推套餐，缺少真实服务依据",
            "mechanism": "服务步骤与真实卖点建立信任",
            "world": "真实门店接待区与服务准备区",
            "hook": "第一秒出现服务准备步骤和项目用品，画外音说明先了解需求" if no_person else "第一秒，服务人员先整理项目用品，再确认需求",
            "first_hook": "我们不急着让你选，先把需求问清。",
            "why": "展示真实流程，比泛泛承诺更容易建立专业信任",
        },
        "light_story": {
            "title": f"本来只想看看{offer_name}",
            "customer_tension": "用户对团购有兴趣，但还差一个低压力的到店理由",
            "mechanism": "一次选择犹豫和小转折串起三镜",
            "world": "从门店入口到项目区的真实动线",
            "hook": "第一秒门店入口灯光亮起，镜头跟随项目指引进入店内" if no_person else "第一秒，服务人员侧身让出门店入口，像在回应一次临时咨询",
            "first_hook": "本来只想随便看看，先把这份团购问明白。",
            "why": "轻量情节让广告不生硬，同时保留清晰转化动作",
        },
    }[_campaign_route_family(route["route_id"])]
    massage_copy = {
        "massage_pain_seed": {
            "title": f"{offer_name}｜久坐低头后的放松选择",
            "customer_tension": "久坐、低头或忙碌后容易感到紧绷疲惫，但不知道该怎么选到店项目",
            "mechanism": "日常感受钩子，再用商家原文说明门店与项目",
            "world": "真实门店空间与服务细节",
            "hook": "第一秒用真实门店细节配合画外音提出日常紧绷感" if no_person else "第一秒由老板提出久坐低头后的常见感受",
            "first_hook": "久坐、低头或忙了一天，身体总觉得紧绷疲惫？",
            "why": "生活化痛点容易被同城用户理解，又不触碰医疗结论",
        },
        "massage_project_compare": {
            "title": f"{offer_name}｜项目怎么选",
            "customer_tension": "项目名称相近，第一次了解时不知道如何按自己的需求选择",
            "mechanism": "先提出选择题，资料足够才做项目对比，资料不足就引导咨询",
            "world": "真实门店空间与项目信息卡",
            "hook": "第一秒让两个空白项目卡位置同框，具体文字全部留给后期" if no_person else "第一秒由老板拿起项目单提出怎么选",
            "first_hook": "按摩项目怎么选？先别只看名字，按自己的需求问清楚。",
            "why": "帮助用户做选择，同时避免补造不存在的项目差异",
        },
        "massage_trust_commitment": {
            "title": f"{offer_name}｜先把信息讲明白",
            "customer_tension": "第一次线上了解门店，担心项目内容、到店安排和实际体验说不清",
            "mechanism": "以信息透明建立信任，只呈现商家已经提供的承诺",
            "world": "真实门店空间与服务准备细节",
            "hook": "第一秒扫过真实空间，画外音先说信息讲清楚" if no_person else "第一秒由老板直视镜头说明只讲已确认的信息",
            "first_hook": "第一次了解按摩门店，最重要的是先把项目和到店信息讲明白。",
            "why": "克制表达比补写无推销、卫生等未确认承诺更可信",
        },
        "massage_after_work": {
            "title": f"{offer_name}｜下班后的放松时刻",
            "customer_tension": "忙完一天仍觉得疲惫，希望找一个低压力的到店放松选择",
            "mechanism": "下班情境切入，沿真实门店空间自然带出项目",
            "world": "真实门店空间的傍晚或夜间氛围",
            "hook": "第一秒从门店灯光和安静空间开始，配合下班画外音" if no_person else "第一秒由老板侧身带出门店空间，提出下班放松场景",
            "first_hook": "下班以后还绷着？可以先给自己留一段安静的放松时间。",
            "why": "场景明确、情绪自然，不需要编造助眠或疗效",
        },
        "massage_local_benefit": {
            "title": f"{offer_name}｜同城到店信息",
            "customer_tension": "同城用户刷到门店后，希望快速知道项目和当前页面信息是否适合自己",
            "mechanism": (
                "同城点名开场，准确展示已提供的团购信息"
                if has_offer_info else
                "同城点名开场，只说明已提供的项目与到店信息"
            ),
            "world": "真实门店空间与同城信息卡",
            "hook": "第一秒用门店空间建立本地感，画外音直接称呼同城朋友" if no_person else "第一秒由老板向同城用户自然招呼",
            "first_hook": "同城的朋友，如果你正在找一个到店放松的地方，可以先了解一下。",
            "why": "直接承接本地流量，并明确避免虚构福利",
        },
    }
    if route["route_id"] in massage_copy:
        route_copy = massage_copy[route["route_id"]]
    if is_micro_story:
        route_copy.update({
            "mechanism": f"原创角色用一次{route_copy['mechanism']}完成三拍反转",
            "world": "生活化原创同城小剧场",
            "hook": f"固定原创角色在第一秒做出反常反应：{route_copy['first_hook']}",
            "why": (
                "用短冲突吸引停留，再用真实团购卡完成转化"
                if has_offer_info else
                "用短冲突吸引停留，再用真实项目信息完成到店引导"
            ),
        })
    raw = {
        # The generic idea normalizer knows the legacy duration tiers.  The
        # native duration is applied immediately after normalization.
        "duration_tier": 20,
        "suggested_structure": (
            (
                "角色钩子 → 对话反转 → 真实团购卡 CTA"
                if has_offer_info else
                "角色钩子 → 对话反转 → 真实项目到店 CTA"
            )
            if is_micro_story else
            (
                "3 秒钩子 → 真实门店与团购信息 → 平台 CTA"
                if has_offer_info else
                "3 秒钩子 → 真实门店与项目信息 → 到店咨询 CTA"
            )
        ),
        "target_audience": target_audience,
        "generation_difficulty": "medium",
        "title": route_copy["title"],
        "customer_tension": route_copy["customer_tension"],
        "core_selling_point": f"{selling_point}；{fact_line}",
        "safe_expression": "只使用门店和团购项目已填写的事实，不承诺疗效、资质、案例或名额",
        "creative_mechanism": route_copy["mechanism"],
        "world_setting": route_copy["world"],
        "visual_hook": route_copy["hook"],
        "product_role": (
            (
                f"{offer_name}只在后期真实团购卡中准确出现"
                if has_offer_info else
                f"{offer_name}只在后期真实项目信息卡中准确出现"
            )
            if is_micro_story else
            f"{offer_name}是三镜叙事中的真实到店理由"
        ),
        "first_hook": route_copy["first_hook"],
        "why_this_works": route_copy["why"],
        "recommended_template": "first_visit_guard",
        "required_assets": (
            ["person"] if is_micro_story
            else ["scene"] if no_person
            else ["person", "scene"]
        ),
        "risk_notes": list(delivery["risk_notes"]),
    }
    if no_person:
        # Idea 卡描述的是可见执行，不把合法但带“真人/手法”等字样的
        # 锁定团购事实误判成人物出镜；原始事实仍完整保存在 offer_snapshot
        # 和第二镜台词中。
        raw["core_selling_point"] = (
            "用真实空间讲清本次团购内容，价格与服务以锁定信息为准"
            if has_offer_info else
            "用真实空间讲清当前项目和到店信息，项目与时长只用商家已提供内容"
        )
        raw["product_role"] = (
            "本次团购是三镜叙事中的真实到店理由"
            if has_offer_info else
            "当前项目是三镜叙事中的真实到店理由"
        )
        for key in NO_PERSON_VISIBLE_IDEA_FIELDS:
            if key in raw:
                raw[key] = _no_person_safe_text(raw[key], "真实门店空间与本次团购")
    idea = _normalize_idea(
        raw,
        "project",
        offer_name,
        video_goal="store_traffic",
        presenter_mode=presenter_mode,
        target_duration=20,
        creation_mode=template_spec["creation_mode"],
    )
    idea["duration_tier"] = template_spec["duration"]
    idea["duration_label"] = (
        f"{template_spec['duration']}s AI 微剧情"
        if is_micro_story else "20s 老板种草"
        if content_mode == "boss_talk" else idea.get("duration_label")
    )
    idea["creation_mode"] = template_spec["creation_mode"]
    idea["content_mode"] = content_mode
    if is_micro_story:
        idea["required_assets"] = ["person"]
        idea["recommended_template"] = "first_visit_guard"
    elif no_person:
        # Campaign videos can be driven by real store-space footage and
        # voiceover alone.  The generic no-presenter path defaults to a product
        # hero shot, which is not appropriate for a store-fidelity campaign.
        idea["required_assets"] = ["scene"]
        idea["recommended_template"] = "first_visit_guard"
    idea.update({
        "route_id": route["route_id"],
        "direction_type": route["direction_type"],
        "platform": platform,
        "focuses": list(focuses),
        "extra_instruction": extra_instruction,
        "offer_snapshot": _campaign_offer_snapshot(offer),
        "content_mode": content_mode,
        "direction": {
            "id": route["route_id"],
            "name": route["direction_type"],
            "objective": route["instruction"],
        },
        "duration_seconds": template_spec["duration"],
        "selling_points": list(delivery["selling_points"]),
        "bgm": dict(delivery["bgm"]),
        "fact_notes": list(delivery["fact_notes"]),
        "fact_status": dict(delivery["fact_status"]),
    })
    return idea


def _campaign_execution_copy(text, has_offer_info):
    value = str(text or "")
    if has_offer_info:
        return value
    for source, replacement in (
        ("团购标题", "项目名称"),
        ("团购信息", "项目信息"),
        ("团购详情", "项目详情"),
        ("团购内容", "项目内容"),
        ("团购卡", "项目信息卡"),
        ("团购 CTA", "到店咨询 CTA"),
        ("价格与服务内容", "项目与到店信息"),
        ("团购", "项目"),
        ("价格", "项目信息"),
    ):
        value = value.replace(source, replacement)
    return value


def _campaign_shot_copy(
    route_id,
    no_person,
    scene_name,
    has_offer_info=True,
):
    route_id = _campaign_route_family(route_id)
    if no_person:
        shot_copy = {
            "pain_point": (
                ("项目单与真实服务区同框，镜头快速推近", "项目单停在选择位置，空间保持无人"),
                ("镜头转向项目用品和真实服务区域", "用一次横移展示服务内容对应的区域"),
                ("镜头回到门店入口与稳定全景", "空间灯光稳定，留出后期 CTA 叠字区"),
            ),
            "group_buy_benefit": (
                ("真实项目区进入画面，后期团购标题准确叠字", "镜头一次推近，立即建立项目主体"),
                ("服务用品和项目区域依次清晰出现", "用一次横移承接价格与服务内容"),
                ("门店入口与项目区形成完整到店动线", "镜头稳定停留，留出团购 CTA 叠字区"),
            ),
            "real_store_scene": (
                (f"{scene_name}的真实细节进入第一帧", "镜头沿真实空间做一次平稳推进"),
                ("前台与项目区保持同一门店视觉连续", "镜头沿到店动线做一次轻微横移"),
                ("真实门店全景稳定收口", "空间保持原貌，留出后期团购 CTA 叠字区"),
            ),
            "professional_trust": (
                ("项目用品已按真实服务流程摆放", "镜头推近用品与服务区，不出现虚构证书"),
                ("项目区细节与真实服务内容对应", "用一次横移展示准备步骤"),
                ("真实服务区域稳定收口", "镜头停稳，留出后期团购 CTA 叠字区"),
            ),
            "light_story": (
                ("门店入口灯光亮起，项目指引进入画面", "镜头从门口沿真实动线推进"),
                ("镜头到达项目区，画面完成一次小转折", "项目用品从虚焦变清晰"),
                ("镜头回望入口与项目区", "空间稳定收口，留出后期团购 CTA 叠字区"),
            ),
        }[route_id]
    else:
        shot_copy = {
            "pain_point": (
                ("服务人员在真实门店轻放项目单，开场动作明确", "先轻放项目单，再看向镜头提出常见犹豫"),
                ("服务人员侧身带出项目区和用品", "指向对应服务区域，动作简洁"),
                ("服务人员站在门店入口旁温和收口", "侧身让出到店动线并看向镜头"),
            ),
            "group_buy_benefit": (
                ("服务人员在项目区旁直接进入主题", "指向真实项目区，第一秒不寒暄"),
                ("项目用品和服务区域同框", "依次指向服务内容对应区域"),
                ("服务人员与门店入口同框", "做出查看团购详情的邀请动作"),
            ),
            "real_store_scene": (
                (f"服务人员从{scene_name}侧前方进入画面", "沿真实到店动线做一次自然引导"),
                ("前台与项目区保持同一门店视觉连续", "侧身带出真实服务区域"),
                ("服务人员停在门店入口旁", "让出完整空间，温和看向镜头"),
            ),
            "professional_trust": (
                ("服务人员正在整理真实项目用品", "先完成准备动作，再抬眼说明服务原则"),
                ("服务人员与项目区细节同框", "指向真实流程对应区域，不展示虚构资质"),
                ("服务人员回到稳定中景", "收好用品，给出低压力行动邀请"),
            ),
            "light_story": (
                ("服务人员侧身让出门店入口，像回应临时咨询", "从入口转向项目区，形成第一次选择"),
                ("项目区出现后，服务人员停下解释团购内容", "用一个停顿完成剧情小转折"),
                ("服务人员回到入口旁回应镜头", "微笑让出到店动线，完成故事收口"),
            ),
        }[route_id]
    return tuple(
        (
            _campaign_execution_copy(visual, has_offer_info),
            _campaign_execution_copy(action, has_offer_info),
        )
        for visual, action in shot_copy
    )


def _campaign_micro_story_shot_copy(route_id, has_offer_info=True):
    route_id = _campaign_route_family(route_id)
    middle_actions = {
        "pain_point": "角色听到常见顾虑后停顿半秒，马上给出反向回答",
        "group_buy_benefit": "角色看到团购信息后先误会，再露出恍然大悟的反应",
        "real_store_scene": "角色以为要去复杂场景，转身发现选择其实很简单",
        "professional_trust": "角色准备冲动下单，被一句先问清需求的话及时叫停",
        "light_story": "角色本来只想划走，听到关键信息后立刻回头",
    }
    shot_copy = (
        (
            "原创同城角色以夸张但生活化的表情进入第一帧，立即抛出问题",
            "角色完成一个清楚的反常动作，第一秒建立冲突",
        ),
        (
            "同一角色、同一发型服装，在生活化题材空间中完成一次短反转",
            middle_actions[route_id],
        ),
        (
            "同一角色看向镜头完成反应收口，画面下半区留出真实团购卡安全区",
            "角色用一个点头或回看动作收尾，不表演虚构价格和福利",
        ),
    )
    return tuple(
        (
            _campaign_execution_copy(visual, has_offer_info),
            _campaign_execution_copy(action, has_offer_info),
        )
        for visual, action in shot_copy
    )


def _campaign_dialogue_character_count(dialogues):
    return len(re.sub(
        r"[\s，。！？；、,.!?;：:“”‘’\"'（）()《》—-]+",
        "",
        "".join(str(line or "") for line in dialogues),
    ))


def _campaign_short_project(project):
    if not isinstance(project, dict):
        return "到店按摩项目"
    duration = str(project.get("duration") or "").strip()
    name = str(project.get("name") or "").strip()
    if len(name) > 8:
        name = "按摩项目"
    return f"{duration}{name}" or "到店按摩项目"


def _campaign_massage_dialogues(route_id, store, offer):
    """Write compact, fact-locked interaction that can actually fit 15 seconds."""
    profile = _campaign_fact_profile(store, offer)
    offer_profile = _campaign_fact_profile({}, offer)
    projects = profile["projects"]
    offer_project = (
        offer_profile["projects"][0]
        if offer_profile["projects"] else
        projects[0] if projects else None
    )
    first_project = projects[0] if projects else None
    second_project = projects[1] if len(projects) > 1 else None
    project_label = _campaign_short_project(offer_project or first_project)
    project_name = str((offer_project or first_project or {}).get("name") or "").strip()
    duration = str((offer_project or first_project or {}).get("duration") or "").strip()
    price = profile["prices"][0] if profile["prices"] else ""
    commitments = profile["commitments"]
    environment = next(
        (item for item in commitments if "环境" in item),
        "",
    )
    no_sales = next(
        (
            item for item in commitments
            if "推销" in item or "办卡" in item or "隐形消费" in item
        ),
        "",
    )
    store_brief, offer_brief = _campaign_merchant_facts(store, offer)
    requires_booking = bool(re.search(
        r"(?:需|需要|请|要)\s*提前预约|提前\s*预约",
        f"{store_brief} {offer_brief}",
    ))
    booking_close = (
        "需要提前预约，想来就赶紧约。"
        if requires_booking else
        "想来就先问问。"
    )

    if route_id == "massage_pain_seed":
        if price and duration:
            question = f"{price}，真能按{duration}？"
        elif price:
            question = f"{price}，真能体验这个项目？"
        elif duration:
            question = f"新客真能做{duration}？"
        else:
            question = "忙了一天还紧绷着，能来放松一下吗？"
        if project_name and duration:
            answer = f"当然可以啦！{project_name}就是{duration}"
        elif project_label:
            answer = f"当然可以啦！这次就是{project_label}"
        else:
            answer = "当然可以，项目和到店安排都能先问清楚"
        proof = [
            "环境也干净" if environment else "",
            no_sales,
        ]
        proof = [item for item in proof if item]
        if proof:
            answer += "，" + "，".join(proof)
        lines = [question, answer + "。", booking_close]
    elif route_id == "massage_project_compare":
        if price and project_label:
            lines = [
                f"{price}能体验到什么？",
                f"就是{project_label}"
                + ("，环境干净。" if environment else "。"),
                "选好后提前预约就行。" if requires_booking else "想了解就先问问。",
            ]
        elif first_project and second_project:
            first_label = _campaign_short_project(first_project)
            second_label = _campaign_short_project(second_project)
            lines = [
                f"{first_project['name']}和{second_project['name']}怎么选？",
                f"赶时间看{first_label}，想多留会儿看{second_label}。",
                "拿不准就先问门店。",
            ]
        else:
            lines = [
                "第一次来，项目怎么选？",
                f"先看清{project_label}的内容和时间。",
                "拿不准就先问门店。",
            ]
    elif route_id == "massage_trust_commitment":
        if no_sales:
            lines = [
                "第一次来，会不会一直推办卡？",
                f"放心，做项目时{no_sales}"
                + ("，环境也干净。" if environment else "。"),
                "想来记得提前预约。" if requires_booking else "想来可以先问问。",
            ]
        elif environment:
            lines = [
                "第一次来，店里环境怎么样？",
                f"放心，{environment}，项目和时长也能先看清。",
                "想来记得提前预约。" if requires_booking else "想来可以先问问。",
            ]
        else:
            lines = [
                "第一次来，项目和时间说得清吗？",
                f"可以，{project_label}的内容和安排都能先问清。",
                "确认好再预约就行。",
            ]
    elif route_id == "massage_after_work":
        lines = [
            "下班累了，还想给自己留点时间？",
            f"可以呀，{_campaign_short_project(first_project or offer_project)}"
            + ("，店里环境干净。" if environment else "，按自己的时间安排。"),
            (
                "提前约好，下班再来。"
                if requires_booking else
                "下班想来，先看看安排。"
            ),
        ]
    else:
        city = profile["city"] or "同城"
        if price and project_label:
            lines = [
                f"{city}的朋友，{price}团购值不值？",
                f"包含{project_label}"
                + ("，需提前预约。" if requires_booking else "，项目内容清楚。"),
                "想来就赶紧约。" if requires_booking else "想了解就先问问。",
            ]
        else:
            lines = [
                f"{city}想找个按摩店？",
                f"这里有{project_label}，到店安排可以先问。",
                "想来就先了解一下。",
            ]

    if _campaign_dialogue_character_count(lines) <= 56:
        return lines
    # Long merchant project names must never force a chopped sentence. Keep the
    # locked duration/price, drop optional proof, and use a complete short CTA.
    compact_answer = (
        f"当然可以，{duration}到店项目。"
        if duration else
        "可以，项目和到店安排都能先问清。"
    )
    return [
        lines[0] if len(lines[0]) <= 18 else "这个到店项目，第一次来合适吗？",
        compact_answer,
        "记得提前预约。" if requires_booking else "想来就先问问。",
    ]


def _campaign_dialogues(idea, store, offer, platform):
    """Build three fact-locked spoken beats for both local and model outputs."""
    route_id = str(idea.get("route_id") or "").strip()
    if route_id.startswith("massage_"):
        return _campaign_massage_dialogues(route_id, store, offer)
    return [
        str(idea.get("first_hook") or "先了解门店和项目，再决定是否到店。").strip(),
        _campaign_offer_fact_line(
            offer,
            benefit_first=_campaign_route_family(route_id) == "group_buy_benefit",
        ),
        _campaign_cta(store, offer, platform),
    ]


def _campaign_model_dialogues_usable(
    dialogues,
    store,
    offer,
    extra_instruction,
    presenter_profile=None,
    *,
    max_spoken_characters=None,
    require_opening_question=False,
):
    if (
        not isinstance(dialogues, list)
        or len(dialogues) != 3
        or any(not 8 <= len(str(line or "").strip()) <= 70 for line in dialogues)
    ):
        return False
    if (
        max_spoken_characters
        and _campaign_dialogue_character_count(dialogues)
        > int(max_spoken_characters)
    ):
        return False
    if (
        require_opening_question
        and not str(dialogues[0] or "").rstrip().endswith(("？", "?"))
    ):
        return False
    dialogue_text = " ".join(str(line or "") for line in dialogues)
    if any(signal in dialogue_text for signal in _CAMPAIGN_META_SIGNALS):
        return False
    if _campaign_has_spoken_meta(dialogue_text):
        return False
    if not any(
        token in str(dialogues[-1])
        for token in ("留言", "页面", "团购", "预约", "到店", "了解")
    ):
        return False
    return _campaign_generated_claims_are_safe(
        {
            "idea": {},
            "shots": [
                {"dialogue": str(line or "").strip()}
                for line in dialogues
            ],
        },
        store,
        offer,
        extra_instruction,
        presenter_profile,
    )


def _campaign_finalize_script(
    base,
    idea,
    store,
    offer,
    platform,
    focuses,
    extra_instruction,
    presenter_mode,
    *,
    preserve_generated=False,
    template_spec=None,
    presenter_profile=None,
):
    offer = offer if isinstance(offer, dict) else {}
    offer_name = _campaign_remove_unsafe_claims(
        offer.get("name") or store.get("main_project") or "到店体验"
    ) or "到店体验"
    route_id = idea["route_id"]
    template_spec = template_spec or campaign_template_spec(
        idea.get("content_mode"),
        idea.get("duration_tier"),
    )
    content_mode = template_spec["content_mode"]
    is_micro_story = content_mode == "ai_micro_story"
    no_person = presenter_mode == "none"
    has_offer_info = _campaign_has_offer_info(offer)
    fact_line = _campaign_offer_fact_line(
        offer,
        benefit_first=_campaign_route_family(route_id) == "group_buy_benefit",
    )
    cta = _campaign_cta(store, offer, platform)
    delivery = _campaign_delivery_metadata(route_id, store, offer)
    scene_name = _campaign_store_scene(store)
    shot_copy = (
        _campaign_micro_story_shot_copy(route_id, has_offer_info)
        if is_micro_story else
        _campaign_shot_copy(
            route_id,
            no_person,
            scene_name,
            has_offer_info,
        )
    )
    fallback_dialogues = _campaign_dialogues(idea, store, offer, platform)
    generated_dialogues = [
        str(shot.get("dialogue") or "").strip()
        for shot in (base.get("shots") or [])
    ]
    dialogues = (
        generated_dialogues
        if preserve_generated
        and _campaign_model_dialogues_usable(
            generated_dialogues,
            store,
            offer,
            extra_instruction,
            presenter_profile,
            max_spoken_characters=(
                56
                if route_id.startswith("massage_")
                and template_spec["duration"] == 15
                else None
            ),
            require_opening_question=(
                route_id.startswith("massage_")
                and template_spec["duration"] == 15
            ),
        )
        else fallback_dialogues
    )
    if route_id.startswith("massage_"):
        # Five model calls are independent, so they can otherwise converge on
        # the same generic CTA. Keep the generated hook/body but lock the final
        # beat to the audited direction-specific, cross-platform closing.
        dialogues[-1] = fallback_dialogues[-1]
        cta = dialogues[-1]
    durations = template_spec["durations"]
    narrative_roles = ("hook", "offer_proof", "cta")
    character_bible = (
        "同一位原创同城角色，固定年轻成年人外貌、深色短发、简洁日常服装，"
        "表情灵活但不过度夸张，不对应任何真人身份"
    )
    for index, shot in enumerate(base.get("shots") or []):
        fallback_visual, fallback_action = shot_copy[index]
        visual = (
            str(shot.get("visual") or "").strip()
            if preserve_generated else ""
        ) or fallback_visual
        action = (
            str(shot.get("character_action") or "").strip()
            if preserve_generated else ""
        ) or fallback_action
        if is_micro_story:
            required_assets = ["person"]
            voice_role = "原创剧情角色"
            person_strategy_hint = "generated_character"
            scene_strategy_hint = "generated_world"
            source_intent = "generated_world"
            scene_role = "原创生活化题材空间承载短冲突；真实团购信息只由后期卡片呈现"
            performance_note = "保持角色外貌、发型和服装连续；动作短、反应清楚"
        elif content_mode == "boss_talk" and not no_person:
            required_assets = ["scene"] if index == 1 else ["person", "scene"]
            voice_role = "老板或店长"
            person_strategy_hint = "no_people" if index == 1 else "brand_person"
            scene_strategy_hint = "store_reference"
            source_intent = (
                "exact_store_photo" if index == 1
                else "generated_with_references"
            )
            scene_role = f"{scene_name}承担真实门店证据和第{index + 1}镜信息推进"
            performance_note = (
                "真实环境证据镜头保持无人，使用画外音"
                if index == 1 else
                "老板动作先于台词，语气自然，不做僵硬站立口播"
            )
        else:
            required_assets = ["scene"] if no_person else ["person", "scene"]
            voice_role = "画外音" if no_person else "店长或专业服务人员"
            person_strategy_hint = "no_people" if no_person else "brand_person"
            scene_strategy_hint = "store_reference"
            source_intent = None
            scene_role = f"{scene_name}承担真实门店证据和第{index + 1}镜信息推进"
            performance_note = (
                "声音自然清楚，重点词留停顿"
                if no_person else "动作先于台词，语气自然，不做纯站立口播"
            )
        semantic_fields = {}
        if content_mode:
            semantic_fields = {
                "narrative_role": narrative_roles[index],
                "person_strategy_hint": person_strategy_hint,
                "scene_strategy_hint": scene_strategy_hint,
                "source_intent": source_intent,
            }
        shot.update({
            "order": index + 1,
            "duration": durations[index],
            "visual": visual,
            "character_action": action,
            "dialogue": dialogues[index],
            "voice_role": voice_role,
            "required_assets": required_assets,
            "opening_frame": visual,
            "task_action": action,
            "scene_role": scene_role,
            "camera_plan": (
                "竖屏稳定构图，本镜只做一次明确动作或镜头运动"
                if is_micro_story else
                "竖屏稳定构图，本镜只做一次推近或横移，保留真实门店结构"
            ),
            "performance_note": performance_note,
            "video_prompt": "",
            "negative_prompt": "",
            **semantic_fields,
        })
    base["duration"] = template_spec["duration"]
    base["duration_seconds"] = template_spec["duration"]
    base["presenter_mode"] = presenter_mode
    if content_mode:
        base["content_mode"] = content_mode
    base["script_text"] = "".join(dialogues)
    base["full_dialogue"] = "\n".join(dialogues)
    elapsed = 0
    subtitle_cues = []
    for index, (dialogue, duration) in enumerate(zip(dialogues, durations), 1):
        subtitle_cues.append({
            "order": index,
            "start_seconds": elapsed,
            "end_seconds": elapsed + int(duration),
            "text": dialogue,
        })
        elapsed += int(duration)
    base["subtitle_cues"] = subtitle_cues
    base["direction"] = {
        "id": route_id,
        "name": idea["direction_type"],
        "objective": str(
            campaign_script_route(
                route_id,
                MASSAGE_C_END_SCRIPT_PACK
                if route_id.startswith("massage_") else
                None,
            ).get("instruction") or ""
        ),
    }
    base["selling_points"] = list(delivery["selling_points"])
    base["bgm"] = dict(delivery["bgm"])
    base["cta"] = cta
    base["fact_notes"] = list(delivery["fact_notes"])
    base["risk_notes"] = list(delivery["risk_notes"])
    base["fact_status"] = dict(delivery["fact_status"])
    if delivery["generation_strategy"]:
        base["generation_strategy"] = dict(
            delivery["generation_strategy"]
        )
    material_suggestions = []
    required_assets = _campaign_string_list(idea.get("required_assets"))
    if "person" in required_assets:
        material_suggestions.append("已获授权的老板或店长正面照片")
    if "scene" in required_assets:
        material_suggestions.append("门头、真实门店空间或实际项目过程照片")
    missing_facts = []
    if not delivery["fact_status"]["offer_brief_provided"]:
        missing_facts.append(
            "未提供团购或福利，因此不写具体价格、折扣、赠品或限时信息"
        )
    if not delivery["fact_profile"]["commitments"]:
        missing_facts.append(
            "未提供卫生、无推销等服务承诺，因此脚本不作相关承诺"
        )
    if delivery["fact_profile"]["unsafe_claims_filtered"]:
        missing_facts.append("医疗或绝对化功效表述已过滤，不进入发布台词")
    base["delivery_v2"] = {
        "direction_id": route_id,
        "direction_label": idea["direction_type"],
        "title": idea.get("title") or "",
        "duration_seconds": template_spec["duration"],
        "target_audience": idea.get("target_audience") or "",
        "opening_hook": idea.get("first_hook") or "",
        "core_selling_point": idea["core_selling_point"],
        "why_it_works": idea.get("why_this_works") or "",
        "full_dialogue": base["full_dialogue"],
        "shots": base["shots"],
        "subtitle_beats": subtitle_cues,
        "bgm": dict(delivery["bgm"]),
        "cta": cta,
        "material_suggestions": material_suggestions,
        "facts_used": list(delivery["selling_points"]),
        "missing_facts": missing_facts,
        "fact_notes": list(delivery["fact_notes"]),
        "risk_notes": list(delivery["risk_notes"]),
        "generation_strategy": dict(delivery["generation_strategy"]),
    }
    base["offer_snapshot"] = _campaign_offer_snapshot(offer)
    base["campaign"] = {
        "route_id": route_id,
        "direction_type": idea["direction_type"],
        "platform": platform,
        "focuses": list(focuses),
        "extra_instruction": extra_instruction,
        "content_mode": content_mode,
        "merchant_publishes_and_attaches_offer": bool(
            offer.get("id") or str(offer.get("source_text") or "").strip()
        ),
        "generation_strategy": dict(delivery["generation_strategy"]),
    }
    base["store"] = {
        "name": str(store.get("name") or "").strip(),
        "industry": str(store.get("industry") or "").strip(),
        "main_offer": offer_name,
    }
    base["strategy"] = {
        "inferred_audience_tension": idea["customer_tension"],
        "single_minded_proposition": idea["core_selling_point"],
        "desired_action": cta,
    }
    base["creative"] = {
        "title": idea["title"],
        "device": idea["creative_mechanism"],
        "concept": idea["suggested_structure"],
        "conflict": idea["customer_tension"],
        "turn": fact_line,
        "world_setting": idea["world_setting"],
        "product_role": idea["product_role"],
        "visual_hook": idea["visual_hook"],
        "tagline": cta,
    }
    if is_micro_story:
        base["creative"]["character_bible"] = character_bible
    execution = base.setdefault("execution_plan", {})
    execution.update({
        "video_goal": "store_traffic",
        "creation_mode": template_spec["creation_mode"],
        "content_mode": content_mode,
        "campaign_route_id": route_id,
        "creative_mechanism": idea["creative_mechanism"],
        "world_setting": idea["world_setting"],
        "visual_hook": idea["visual_hook"],
        "scene_logic": (
            (
                "三镜保持同一原创角色与题材世界；最后一镜预留真实团购卡区域"
                if has_offer_info else
                "三镜保持同一原创角色与题材世界；最后一镜预留真实项目信息区域"
            )
            if is_micro_story else
            f"三镜使用老板人物、真实门店与环境证据混合，重点区域为{scene_name}"
            if content_mode == "boss_talk" else
            f"三镜均使用可识别的真实门店空间，重点区域为{scene_name}"
        ),
        "ending_action": cta,
        "risk_limits": list(delivery["risk_notes"]),
    })
    base["postprocess"] = {
        "caption_text": fact_line,
        "cta": cta,
        "subtitle_cues": subtitle_cues,
        "bgm_track_id": delivery["bgm"]["track_id"],
        "music_mood": delivery["bgm"]["mood"],
    }
    compliance = base.setdefault("compliance", {})
    compliance["unsupported_claims_removed"] = []
    compliance["review_notes"] = list(delivery["fact_notes"]) + [
        "发布和挂团购链接由商家自行完成。"
    ]
    production = base.setdefault("production", {})
    production.update({
        "generation_difficulty": idea.get("generation_difficulty", "medium"),
        "risk_points": list(delivery["risk_notes"]),
        "fallback_plan": (
            "保留三镜同一原创角色，简化动作，不改成门店老板或真人口播"
            if is_micro_story else
            "保留老板—环境证据—老板的三镜结构，减少动作复杂度"
            if content_mode == "boss_talk" else
            "保留三镜真实门店结构，减少动作复杂度，不改为纯站立口播"
        ),
        "fact_lock": "merchant_briefs_and_offer_snapshot",
    })
    idea.update({
        "duration_seconds": template_spec["duration"],
        "full_dialogue": base["full_dialogue"],
        "shots": base["shots"],
        "subtitle_cues": subtitle_cues,
        "bgm": dict(delivery["bgm"]),
        "cta": cta,
        "selling_points": list(delivery["selling_points"]),
        "fact_notes": list(delivery["fact_notes"]),
        "risk_notes": list(delivery["risk_notes"]),
        "fact_status": dict(delivery["fact_status"]),
        "generation_strategy": dict(delivery["generation_strategy"]),
        "delivery_v2": base["delivery_v2"],
    })
    return base


def _campaign_decimal_token(value):
    try:
        decimal = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)
    if decimal == decimal.to_integral():
        return str(decimal.quantize(Decimal("1")))
    return format(decimal.normalize(), "f")


def _campaign_commercial_tokens(text, *, include_counts=True):
    """Extract complete commercial tokens, never arbitrary director numbers."""
    text = str(text or "")
    tokens = set()
    for match in re.finditer(
        r"(?<![\d.])(?:[¥￥]\s*)?(\d+(?:\.\d+)?)\s*(元|块)(?!\d)",
        text,
    ):
        tokens.add(f"price:{_campaign_decimal_token(match.group(1))}")
    for match in re.finditer(
        r"(?:只要|仅需|到手价?|团购价|新客价|活动价|优惠价|"
        r"原价|现价|售价|价格)\s*[¥￥]?\s*"
        r"(?<![\d.])(\d+(?:\.\d+)?)(?![\d.])",
        text,
    ):
        tokens.add(f"price:{_campaign_decimal_token(match.group(1))}")
    for match in re.finditer(
        r"[¥￥]\s*(\d+(?:\.\d+)?)(?![\d.元块])",
        text,
    ):
        tokens.add(f"price:{_campaign_decimal_token(match.group(1))}")
    for match in re.finditer(
        r"(?<![\d.])(\d+(?:\.\d+)?)\s*(分钟|小时)(?!\d)",
        text,
    ):
        tokens.add(
            f"duration:{_campaign_decimal_token(match.group(1))}"
            f"{match.group(2)}"
        )
    for match in re.finditer(
        r"(?<![\d.])(\d+(?:\.\d+)?)\s*"
        r"(min(?:ute)?s?|hrs?|hours?)(?![A-Za-z])",
        text,
        re.I,
    ):
        unit = match.group(2).lower()
        normalized_unit = "小时" if unit.startswith(("h", "hr")) else "分钟"
        tokens.add(
            f"duration:{_campaign_decimal_token(match.group(1))}"
            f"{normalized_unit}"
        )
    for match in re.finditer(
        r"(?<![\d.])(\d+(?:\.\d+)?)\s*折(?!\d)",
        text,
    ):
        tokens.add(f"discount:{_campaign_decimal_token(match.group(1))}折")
    if include_counts:
        for match in re.finditer(
            r"(?<![\d.])(\d+(?:\.\d+)?)\s*(次|份|人|天)(?!\d)",
            text,
        ):
            tokens.add(
                f"count:{_campaign_decimal_token(match.group(1))}"
                f"{match.group(2)}"
            )
    return tokens


def _campaign_offer_commercial_tokens(offer):
    """Read units from known structured fields as well as merchant prose."""
    offer = offer if isinstance(offer, dict) else {}
    tokens = _campaign_commercial_tokens(
        json.dumps(offer, ensure_ascii=False)
    )
    for field in ("deal_price", "original_price"):
        tokens.update(
            _campaign_commercial_tokens(
                _campaign_price_text(offer.get(field))
            )
        )
    tokens.update(
        _campaign_commercial_tokens(
            _campaign_duration_text(offer.get("service_duration"))
        )
    )
    return tokens


def _campaign_claim_surfaces(parsed):
    """Return spoken/public claims separately from director-only instructions."""
    parsed = parsed if isinstance(parsed, dict) else {}
    idea = parsed.get("idea") if isinstance(parsed.get("idea"), dict) else {}
    script = (
        parsed.get("script")
        if isinstance(parsed.get("script"), dict)
        else parsed
    )
    verbal = [
        idea.get("title"),
        idea.get("customer_tension"),
        idea.get("creative_mechanism"),
        idea.get("creative_event"),
        idea.get("interaction_trigger"),
        idea.get("emotional_turn"),
        idea.get("offer_value_expression"),
        idea.get("first_hook"),
        idea.get("core_selling_point"),
        idea.get("why_this_works"),
        idea.get("target_audience"),
        script.get("creative_hook"),
        script.get("cta"),
    ]
    visual = [
        idea.get("world_setting"),
        idea.get("visual_hook"),
        idea.get("product_role"),
    ]
    for shot in parsed.get("shots") or script.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        verbal.append(shot.get("dialogue"))
        visual.extend((
            shot.get("visual"),
            shot.get("character_action"),
            shot.get("task_action"),
            shot.get("scene_role"),
        ))
    for segment in script.get("dialogue_segments") or []:
        if isinstance(segment, dict):
            verbal.append(segment.get("exact_text"))
    for beat in script.get("visual_beats") or []:
        if not isinstance(beat, dict):
            continue
        visual.extend((
            beat.get("purpose"),
            beat.get("visual"),
            beat.get("primary_action"),
        ))
    asset_plan = (
        script.get("asset_requirements")
        if isinstance(script.get("asset_requirements"), dict)
        else {}
    )
    for requirement in asset_plan.get("requirements") or []:
        if isinstance(requirement, dict):
            visual.extend((
                requirement.get("label"),
                requirement.get("purpose"),
            ))
    return (
        " ".join(str(value or "") for value in verbal),
        " ".join(str(value or "") for value in visual),
    )


def _campaign_publishable_claim_text(parsed):
    """Return only copy that can actually be heard or shown to viewers.

    The scripts-first model no longer authors a storyboard.  Internal idea
    notes, rough visual directions and material labels must therefore never
    authorize or reject a merchant-facing script claim.
    """
    parsed = parsed if isinstance(parsed, dict) else {}
    idea = parsed.get("idea") if isinstance(parsed.get("idea"), dict) else {}
    script = (
        parsed.get("script")
        if isinstance(parsed.get("script"), dict)
        else parsed
    )
    values = [idea.get("title")]
    for segment in script.get("dialogue_segments") or []:
        if isinstance(segment, dict):
            values.append(segment.get("exact_text"))
    if not script.get("dialogue_segments"):
        values.extend((script.get("script_text"), script.get("full_dialogue")))
    values.append(script.get("cta"))
    return " ".join(str(value or "") for value in values).strip()


def _campaign_unbound_service_claim_error(
    claim_text,
    fact_payload,
    *,
    explicit_offering_only=False,
):
    """Reject unbound service names while allowing two derived safe aliases.

    Exact current-offer/component phrases remain the source of truth for named
    services.  A store may still use its declared industry category as a
    generic noun (for example, a 按摩推拿 store saying ``做推拿前``).  This
    exception is deliberately derived only from ``store_identity.industry``;
    names, stale profile copy, and asset descriptions cannot authorize it.
    A unique tail alias already derived from one confirmed component (for
    example ``开穴`` -> ``精油经络开穴``) may be used as shorthand.  Any
    nearby duration is still checked separately against that component.
    """
    fact_payload = fact_payload if isinstance(fact_payload, dict) else {}
    normalized_claim = re.sub(
        r"\s+",
        " ",
        str(claim_text or ""),
    ).strip().lower()
    root_matches = [
        match
        for root in _CAMPAIGN_SERVICE_ROOTS
        for match in re.finditer(re.escape(root), normalized_claim)
    ]
    if not root_matches:
        return ""

    identity = (
        fact_payload.get("store_identity")
        if isinstance(fact_payload.get("store_identity"), dict)
        else {}
    )
    stable_profile = (
        fact_payload.get("stable_store_profile")
        if isinstance(fact_payload.get("stable_store_profile"), dict)
        else {}
    )
    current_offer = (
        fact_payload.get("current_campaign_offer")
        if isinstance(fact_payload.get("current_campaign_offer"), dict)
        else {}
    )
    components = [
        component
        for component in (
            fact_payload.get("current_campaign_components") or []
        )
        if isinstance(component, dict)
    ]
    phrases = [
        identity.get("name"),
        identity.get("industry"),
        stable_profile.get("main_project"),
        current_offer.get("name"),
        *(
            current_offer.get("service_items")
            if isinstance(current_offer.get("service_items"), list)
            else []
        ),
        *(
            component.get("name")
            for component in components
        ),
        *(
            value
            for field in (
                "store_features",
                "professional_strengths",
                "environment_strengths",
                "core_services",
            )
            for value in (
                stable_profile.get(field)
                if isinstance(stable_profile.get(field), list)
                else []
            )
        ),
        *(
            value
            for asset in (
                fact_payload.get("asset_evidence") or []
            )
            if isinstance(asset, dict)
            for value in (
                asset.get("name"),
                asset.get("description"),
            )
        ),
    ]
    normalized_phrases = list(dict.fromkeys(
        re.sub(r"\s+", " ", str(value or "")).strip().lower()
        for value in phrases
        if len(re.sub(r"\s+", "", str(value or ""))) >= 2
    ))
    allowed_ranges = [
        (match.start(), match.end())
        for phrase in normalized_phrases
        for match in re.finditer(re.escape(phrase), normalized_claim)
    ]
    industry_text = re.sub(
        r"\s+",
        "",
        str(identity.get("industry") or ""),
    ).lower()
    generic_industry_roots = {
        root for root in _CAMPAIGN_SERVICE_ROOTS
        if root in industry_text
    }
    _, component_aliases = _campaign_component_aliases(fact_payload)
    confirmed_component_alias_roots = {
        alias.lower()
        for aliases in component_aliases.values()
        for alias in aliases[1:]
        if alias.lower() in _CAMPAIGN_SERVICE_ROOTS
    }

    def is_generic_offer_label(match):
        """Allow a generic package label only when real components follow.

        ``调理套餐`` and ``护理体验`` are marketing labels rather than new
        service items.  They remain unsafe when the copy does not also name a
        confirmed component, or when a duration is bound directly to the
        generic word (for example ``60分钟调理套餐``).
        """
        root = match.group(0)
        if root not in {"调理", "护理"} or not components:
            return False
        suffix = normalized_claim[match.end():match.end() + 6]
        if not re.match(r"(?:套餐|团购|体验|方案|内容|服务)", suffix):
            return False
        nearby_prefix = normalized_claim[max(0, match.start() - 12):match.start()]
        if re.search(r"\d+(?:\.\d+)?(?:分钟|小时)\s*$", nearby_prefix):
            return False
        return any(
            alias and alias.lower() in normalized_claim
            for aliases in component_aliases.values()
            for alias in aliases
        )

    def is_generic_industry_reference(match):
        root = match.group(0)
        if root not in generic_industry_roots:
            return False
        prefix_match = re.search(
            r"[\u4e00-\u9fffa-zA-Z]{0,10}$",
            normalized_claim[:match.start()],
        )
        suffix_match = re.match(
            r"[\u4e00-\u9fffa-zA-Z]{0,10}",
            normalized_claim[match.end():],
        )
        prefix = prefix_match.group(0) if prefix_match else ""
        suffix = suffix_match.group(0) if suffix_match else ""
        generic_prefixes = (
            "做", "想做", "先做", "体验", "想体验", "先体验",
            "可以体验", "选择", "选", "本次", "这次", "问",
            "聊", "看", "说", "把", "对", "在", "是", "和",
            "与", "的", "关于", "门店", "到店", "到", "来",
            "本地", "同城", "附近",
        )
        generic_suffixes = (
            "店", "门店", "行业", "项目", "服务", "体验", "手法",
            "过程", "动作", "内容", "怎么", "如何", "到底", "该",
            "要", "能", "会", "是", "和", "与", "还是", "时",
            "前", "后", "里", "中", "区别", "选择", "疑问", "问题",
        )
        return (
            (not prefix or any(
                prefix.endswith(value) for value in generic_prefixes
            ))
            and (not suffix or any(
                suffix.startswith(value) for value in generic_suffixes
            ))
        )

    fallback_evidence = re.sub(
        r"\s+",
        " ",
        json.dumps(
            {
                "identity": identity,
                "stable_profile": stable_profile,
                "current_offer": current_offer,
                "assets": fact_payload.get("asset_evidence") or [],
            },
            ensure_ascii=False,
        ),
    ).lower()

    def legacy_evidence_allows(match):
        if components:
            return False
        root = match.group(0)

        def service_phrases(text, phrase_match):
            prefix_match = re.search(
                r"[\u4e00-\u9fffa-zA-Z]{0,8}$",
                text[:phrase_match.start()],
            )
            prefix = prefix_match.group(0).lower() if prefix_match else ""
            return {
                f"{prefix[-length:]}{root}"
                for length in range(1, min(6, len(prefix)) + 1)
            }

        claim_phrases = service_phrases(
            normalized_claim,
            match,
        )
        evidence_phrases = set()
        for evidence_match in re.finditer(
            re.escape(root),
            fallback_evidence,
        ):
            evidence_phrases.update(service_phrases(
                fallback_evidence,
                evidence_match,
            ))
        prefix_match = re.search(
            r"[\u4e00-\u9fffa-zA-Z]{0,8}$",
            normalized_claim[:match.start()],
        )
        claim_prefix = (
            prefix_match.group(0).lower()
            if prefix_match else ""
        )
        generic_prefixes = (
            "做", "想做", "先做", "体验", "想体验",
            "先体验", "可以体验", "选择", "本次", "这次",
        )
        return (
            root in fallback_evidence
            and (
                any(
                    phrase in evidence_phrases
                    for phrase in claim_phrases
                    if len(phrase) > len(root)
                )
                or not claim_prefix
                or any(
                    claim_prefix.endswith(prefix)
                    for prefix in generic_prefixes
                )
            )
        )

    for match in root_matches:
        if any(
            start <= match.start() and match.end() <= end
            for start, end in allowed_ranges
        ):
            continue
        if is_generic_industry_reference(match):
            continue
        if match.group(0) in confirmed_component_alias_roots:
            continue
        if is_generic_offer_label(match):
            continue
        if legacy_evidence_allows(match):
            continue
        if explicit_offering_only:
            prefix = normalized_claim[max(0, match.start() - 14):match.start()]
            suffix = normalized_claim[match.end():match.end() + 8]
            explicitly_offered = (
                re.search(
                    r"(?:主打|包含|包括|提供|项目有|套餐有|套餐是|"
                    r"团购有|可做|可以做|能做|来做|到店做)"
                    r"[\u4e00-\u9fffa-zA-Z]{0,6}\s*$",
                    prefix,
                )
                or re.match(r"(?:项目|服务)", suffix)
            )
            if not explicitly_offered:
                continue
        context_start = max(0, match.start() - 12)
        context_end = min(len(normalized_claim), match.end() + 12)
        context = normalized_claim[context_start:context_end].strip()
        return (
            f"脚本写入了事实表没有完整提供的具体服务“{match.group(0)}”；"
            "请逐字使用已确认的完整项目名或服务组成名，"
            "没有具体服务事实时改用“本次到店体验”；"
            f"内部定位：“{context}”"
        )
    return ""


def _campaign_target_audience_error(value, fact_payload):
    """Keep the audience field descriptive instead of turning it into an offer."""
    text = re.sub(r"\s+", "", str(value or "")).lower()
    if not text:
        return ""
    fact_payload = fact_payload if isinstance(fact_payload, dict) else {}
    identity = (
        fact_payload.get("store_identity")
        if isinstance(fact_payload.get("store_identity"), dict)
        else {}
    )
    current_offer = (
        fact_payload.get("current_campaign_offer")
        if isinstance(fact_payload.get("current_campaign_offer"), dict)
        else {}
    )
    components = [
        component
        for component in (
            fact_payload.get("current_campaign_components") or []
        )
        if isinstance(component, dict)
    ]
    forbidden_phrases = {
        re.sub(r"\s+", "", str(item or "")).lower()
        for item in (
            identity.get("name"),
            identity.get("city"),
            identity.get("industry"),
            current_offer.get("name"),
            *(component.get("name") for component in components),
        )
        if len(re.sub(r"\s+", "", str(item or ""))) >= 2
    }
    if (
        _campaign_commercial_tokens(text)
        or any(root in text for root in _CAMPAIGN_SERVICE_ROOTS)
        or any(phrase in text for phrase in forbidden_phrases)
    ):
        return (
            "目标人群只能描述顾客阶段或决策状态，"
            "不能复述店名、城市、行业、服务、项目简称、价格或时长"
        )
    return ""


def _campaign_component_claims_are_safe(
    claim_text,
    fact_payload,
    referenced_ids,
):
    """Keep every spoken service duration bound to its confirmed component."""
    return not _campaign_component_claim_error(
        claim_text,
        fact_payload,
        referenced_ids,
    )


def _campaign_component_aliases(fact_payload):
    components = (
        fact_payload.get("current_campaign_components")
        if isinstance(fact_payload, dict)
        and isinstance(
            fact_payload.get("current_campaign_components"),
            list,
        )
        else []
    )
    aliases_by_index = {}
    tail_owners = {}
    for index, component in enumerate(components, 1):
        name = re.sub(r"\s+", "", str(component.get("name") or ""))
        aliases = [name] if name else []
        tail = name[-2:] if len(name) >= 2 else ""
        if tail and tail not in {"服务", "项目", "套餐", "体验"}:
            tail_owners.setdefault(tail, []).append(index)
        aliases_by_index[index] = aliases
    for tail, owners in tail_owners.items():
        if len(owners) == 1:
            aliases_by_index[owners[0]].append(tail)
    return components, aliases_by_index


def _campaign_component_claim_error(
    claim_text,
    fact_payload,
    referenced_ids=None,
):
    """Explain an unsafe service-duration pairing without rewriting it."""
    components, aliases_by_index = _campaign_component_aliases(fact_payload)
    if not components:
        return ""
    compact_claim = re.sub(r"\s+", "", str(claim_text or ""))
    referenced_ids = (
        set(_campaign_string_list(
            list(referenced_ids)
            if isinstance(referenced_ids, (set, tuple))
            else referenced_ids
        ))
        if referenced_ids is not None else None
    )

    for index, component in enumerate(components, 1):
        fact_id = f"current_campaign_component_{index}"
        expected_duration = _campaign_duration_text(
            component.get("duration_text")
        )
        used_aliases = [
            alias for alias in aliases_by_index[index]
            if alias and alias in compact_claim
        ]
        if not used_aliases:
            continue
        if referenced_ids is not None and fact_id not in referenced_ids:
            return (
                f"脚本使用了「{component.get('name') or '团购服务'}」，"
                "但后台没有建立对应的团购事实引用"
            )
        for alias in used_aliases:
            duration_patterns = (
                rf"(?P<duration>\d+(?:\.\d+)?(?:分钟|小时))"
                rf"(?:的|做|可以做|体验)?{re.escape(alias)}",
                rf"{re.escape(alias)}(?:项目|体验|服务)?"
                rf"(?:是|做|有|共)?"
                rf"(?P<duration>\d+(?:\.\d+)?(?:分钟|小时))",
            )
            for pattern in duration_patterns:
                for match in re.finditer(pattern, compact_claim):
                    claimed_duration = _campaign_duration_text(
                        match.group("duration")
                    )
                    if (
                        not expected_duration
                        or claimed_duration != expected_duration
                    ):
                        if expected_duration:
                            return (
                                "团购服务与时长不匹配："
                                f"「{component.get('name') or alias}」"
                                f"已确认是{expected_duration}，"
                                f"脚本写成了{claimed_duration}。"
                                "系统没有改写台词，请重新生成这一条"
                            )
                        return (
                            "团购服务与时长不匹配："
                            f"「{component.get('name') or alias}」"
                            f"没有确认服务时长，脚本写成了{claimed_duration}。"
                            "系统没有改写台词，请重新生成这一条"
                        )
    return ""


def _campaign_generated_claim_error(
    parsed,
    store,
    offer,
    extra_instruction,
    presenter_profile=None,
    asset_evidence=None,
    fact_payload=None,
    fact_refs=None,
    publishable_only=False,
):
    """Explain the first unsafe publishable claim without rewriting it."""
    if publishable_only:
        verbal_text = _campaign_publishable_claim_text(parsed)
        visual_text = ""
    else:
        verbal_text, visual_text = _campaign_claim_surfaces(parsed)
    if _campaign_has_spoken_meta(verbal_text):
        return "台词写入了后台审核、资料缺口或系统说明"
    claim_text = f"{verbal_text} {visual_text}".strip()
    # Medical and absolute claims remain forbidden even when merchant input
    # contains them.
    unsafe_claims = _campaign_unsafe_claims(claim_text)
    if unsafe_claims:
        return "脚本包含不允许的疗效或绝对化表达：" + "、".join(
            unsafe_claims
        )

    # Current price, duration, discount and quantity claims may only come from
    # the explicitly selected/current offer.  Stable store prose, creative
    # preferences and presenter persona cannot authorize volatile numbers.
    allowed_tokens = (
        _campaign_offer_commercial_tokens(offer)
        if _campaign_has_offer_info(offer)
        else set()
    )
    claimed_tokens = _campaign_commercial_tokens(verbal_text)
    claimed_tokens.update(
        _campaign_commercial_tokens(
            visual_text,
            include_counts=False,
        )
    )
    if claimed_tokens - allowed_tokens:
        return "脚本写入了本次团购未提供的价格、时长或数量"

    if isinstance(fact_payload, dict):
        service_claim_error = _campaign_unbound_service_claim_error(
            claim_text,
            fact_payload,
            explicit_offering_only=publishable_only,
        )
        if service_claim_error:
            return service_claim_error

    if isinstance(fact_payload, dict):
        referenced_ids = set(
            _campaign_string_list(
                fact_refs
                if fact_refs is not None else
                (
                    (
                        parsed.get("script")
                        if isinstance(parsed.get("script"), dict)
                        else parsed
                    ).get("fact_refs")
                    if isinstance(parsed, dict) else []
                )
            )
        )
        component_error = _campaign_component_claim_error(
            claim_text,
            fact_payload,
            referenced_ids,
        )
        if component_error:
            return component_error
        fact_values = {
            str(item.get("fact_id") or "").strip(): str(
                item.get("value") or ""
            )
            for item in fact_payload.get("fact_table") or []
            if isinstance(item, dict)
            and str(item.get("fact_id") or "").strip()
        }
        referenced_evidence_text = " ".join(
            fact_values[fact_id]
            for fact_id in referenced_ids
            if fact_id in fact_values
        )
        referenced_asset_text = " ".join(
            fact_values[fact_id]
            for fact_id in referenced_ids
            if fact_id.startswith("asset_evidence_")
            and fact_id in fact_values
        )
        evidence_bound_terms = (
            "免费", "赠送", "立减", "到手价", "限时", "限量", "名额",
            "无推销", "无隐形消费", "不加价", "一客一换",
            "一次性用品", "消毒", "持证", "资质", "助眠", "包间",
            "独立房", "前台", "正规", "卫生", "私密",
            "老师傅", "多年经验", "老店",
        )
        unreferenced_term = next(
            (
                term
                for term in evidence_bound_terms
                if term in claim_text
                and term not in referenced_evidence_text
            ),
            "",
        )
        if unreferenced_term:
            return (
                "脚本使用了没有对应事实或素材证明的"
                f"“{unreferenced_term}”"
            )
        unbound_visual_term = next(
            (
                term
                for term in (
                "包间",
                "独立房",
                "前台",
                "门头",
                "接待区",
                "毛巾",
                "床铺",
                "仪器",
            )
                if term in visual_text
                and term not in referenced_asset_text
            ),
            "",
        )
        if unbound_visual_term:
            return (
                "画面要求了没有对应素材证明的"
                f"“{unbound_visual_term}”"
            )

    locked_evidence_text = json.dumps(
        {
            "store": store or {},
            "offer": offer or {},
            "assets": (
                asset_evidence if isinstance(asset_evidence, list) else []
            ),
        },
        ensure_ascii=False,
    )
    for keyword in (
        "免费", "赠送", "立减", "到手价", "限时", "限量", "名额",
        "无推销", "无隐形消费", "不加价", "一客一换", "一次性用品",
        "消毒", "持证", "资质", "助眠", "包间", "独立房", "前台",
        "正规", "卫生", "私密", "老师傅", "多年经验", "老店",
    ):
        if keyword in claim_text and keyword not in locked_evidence_text:
            return f"脚本写入了门店未确认的“{keyword}”"
    for location in re.findall(
        r"(?:位于|地址在|导航到|坐标在|门店在|我们在)"
        r"([\u4e00-\u9fff]{2,16}(?:市|区|县|路|街|商圈))",
        claim_text,
    ):
        if location not in locked_evidence_text:
            return f"脚本写入了门店未确认的位置“{location}”"
    return ""


def _campaign_generated_claims_are_safe(
    parsed,
    store,
    offer,
    extra_instruction,
    presenter_profile=None,
    asset_evidence=None,
    fact_payload=None,
    fact_refs=None,
):
    """Return whether publishable claims stay inside the frozen facts."""
    return not _campaign_generated_claim_error(
        parsed,
        store,
        offer,
        extra_instruction,
        presenter_profile,
        asset_evidence,
        fact_payload,
        fact_refs,
    )


def _campaign_strip_volatile_store_text(text):
    """Keep stable service words while removing stale offer-shaped numbers."""
    value = str(text or "")
    value = re.sub(
        r"(?:[¥￥]\s*)?\d+(?:\.\d+)?\s*(?:元|块)(?:左右|起|以内|以下)?",
        "",
        value,
    )
    value = re.sub(r"\d+(?:\.\d+)?\s*(?:分钟|小时)", "", value)
    value = re.sub(r"\d+(?:\.\d+)?\s*折", "", value)
    value = re.sub(
        r"\d+(?:\.\d+)?\s*(?:次|份|人|天)(?:体验|套餐|名额)?",
        "",
        value,
    )
    value = re.sub(
        r"(?:限时|限量|仅限|名额|立减|到手价)\s*[:：]?\s*",
        "",
        value,
    )
    return re.sub(r"\s+", " ", value).strip(" ，。；、,;")


def _campaign_stable_string_list(value):
    return list(dict.fromkeys(
        cleaned
        for cleaned in (
            _campaign_strip_volatile_store_text(item)
            for item in _campaign_string_list(value)
        )
        if cleaned
    ))


def _campaign_confirmed_store_information(store):
    """Return public, merchant-confirmed stable facts grouped by category."""
    store = store if isinstance(store, dict) else {}
    allowed_categories = {
        "brand_scale",
        "service_promise",
        "target_customer",
        "professional_strength",
        "core_service",
        "environment",
        "location",
        "other",
    }
    grouped = {category: [] for category in allowed_categories}
    for item in (
        store.get("information_items")
        if isinstance(store.get("information_items"), list)
        else []
    ):
        if not isinstance(item, dict) or item.get("confirmed") is not True:
            continue
        category = str(item.get("category") or "other").strip()
        if category not in allowed_categories:
            category = "other"
        value = _campaign_strip_volatile_store_text(item.get("value"))
        if value and value not in grouped[category]:
            grouped[category].append(value)
    return grouped


def _campaign_dynamic_fact_payload(store, offer, asset_evidence):
    """Build the model fact table with volatile facts isolated to this run."""
    store = store if isinstance(store, dict) else {}
    offer = offer if isinstance(offer, dict) else {}
    asset_evidence = (
        asset_evidence if isinstance(asset_evidence, list) else []
    )
    stable_description = _campaign_strip_volatile_store_text(
        store.get("source_text")
        or store.get("natural_language_intro")
        or store.get("description")
    )
    stable_main_project = _campaign_strip_volatile_store_text(
        store.get("main_project")
    )
    confirmed_information = _campaign_confirmed_store_information(store)
    store_identity = {
        "name": str(store.get("name") or "").strip(),
        "city": str(store.get("city") or "").strip(),
        "industry": str(store.get("industry") or "").strip(),
    }
    stable_profile = {
        "main_project": stable_main_project,
        "description": stable_description,
        "store_features": list(dict.fromkeys([
            *_campaign_stable_string_list(store.get("store_features")),
            *confirmed_information["brand_scale"],
            *confirmed_information["service_promise"],
            *confirmed_information["other"],
        ])),
        "professional_strengths": list(dict.fromkeys([
            *_campaign_stable_string_list(store.get("professional_strengths")),
            *confirmed_information["professional_strength"],
        ])),
        "environment_strengths": list(dict.fromkeys([
            *_campaign_stable_string_list(store.get("environment_strengths")),
            *confirmed_information["environment"],
        ])),
        "target_customers": list(dict.fromkeys([
            *_campaign_stable_string_list(store.get("target_customers")),
            *confirmed_information["target_customer"],
        ])),
        "core_services": list(confirmed_information["core_service"]),
        "location_notes": list(confirmed_information["location"]),
    }
    current_offer = None
    if _campaign_has_offer_info(offer):
        current_offer = {
            key: json.loads(json.dumps(offer.get(key), ensure_ascii=False))
            for key in (
                "id",
                "version",
                "name",
                "original_price",
                "deal_price",
                "service_items",
                "service_duration",
                "confirmed_total_duration",
                "components",
                "components_confirmed",
                "benefits",
                "target_customers",
                "selling_points",
                "usage_limits",
                "validity_text",
                "default_cta",
                "source_text",
            )
            if offer.get(key) not in (None, "", [])
        }
        if current_offer.get("deal_price"):
            current_offer["deal_price"] = _campaign_price_text(
                current_offer["deal_price"]
            )
        if current_offer.get("original_price"):
            current_offer["original_price"] = _campaign_price_text(
                current_offer["original_price"]
            )
        if current_offer.get("service_duration"):
            current_offer["service_duration"] = _campaign_duration_text(
                current_offer["service_duration"]
            )
        current_offer["components"] = _campaign_offer_components(offer)
        if not current_offer["components"]:
            current_offer.pop("components")
        # The selected campaign offer is the only service truth for this run.
        # Keep stable space/profile evidence, but do not let a historical
        # main-project label compete with the currently selected package.
        stable_profile["main_project"] = ""
    safe_assets = []
    for raw in asset_evidence:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("kind") or "").strip()
        if kind not in ("person", "scene", "product"):
            continue
        safe_asset = {
            "asset_id": raw.get("asset_id"),
            "kind": kind,
            "media_capability": "static_image_reference",
            "is_platform_asset": bool(raw.get("is_platform_asset")),
        }
        for key in ("name", "description"):
            cleaned = _campaign_strip_volatile_store_text(raw.get(key))
            if cleaned:
                safe_asset[key] = cleaned
        scene_role = str(raw.get("scene_role") or "").strip()
        if scene_role:
            safe_asset["scene_role"] = scene_role
        safe_assets.append(safe_asset)
    fact_table = []
    for fact_id, value, source in (
        ("store_name", store_identity["name"], "store_identity"),
        ("store_city", store_identity["city"], "store_identity"),
        ("store_industry", store_identity["industry"], "store_identity"),
        (
            "stable_main_project",
            stable_profile["main_project"],
            "stable_store_profile",
        ),
        (
            "stable_description",
            stable_profile["description"],
            "stable_store_profile",
        ),
    ):
        if value:
            fact_table.append({
                "fact_id": fact_id,
                "value": value,
                "source": source,
            })
    for field in (
        "store_features",
        "professional_strengths",
        "environment_strengths",
        "target_customers",
        "core_services",
        "location_notes",
    ):
        for index, value in enumerate(stable_profile[field], 1):
            fact_table.append({
                "fact_id": f"store_{field}_{index}",
                "value": value,
                "source": "stable_store_profile",
            })
    component_facts = (
        list(current_offer.get("components") or [])
        if current_offer else []
    )
    if current_offer:
        offer_level_fact = json.loads(json.dumps(
            current_offer,
            ensure_ascii=False,
        ))
        if component_facts:
            for key in ("components", "service_items", "source_text"):
                offer_level_fact.pop(key, None)
        fact_table.append({
            "fact_id": "current_campaign_offer",
            "value": json.dumps(offer_level_fact, ensure_ascii=False),
            "source": "current_campaign_offer",
        })
    for index, component in enumerate(component_facts, 1):
        fact_table.append({
            "fact_id": f"current_campaign_component_{index}",
            "value": component["label"],
            "source": "current_campaign_component",
            "offer_id": (current_offer or {}).get("id"),
            "offer_version": (current_offer or {}).get("version"),
            "component_id": component["component_id"],
        })
    for index, asset in enumerate(safe_assets, 1):
        fact_table.append({
            "fact_id": f"asset_evidence_{index}",
            "value": json.dumps(asset, ensure_ascii=False),
            "source": "asset_evidence",
        })
    return {
        "store_identity": store_identity,
        "stable_store_profile": stable_profile,
        "current_campaign_offer": current_offer,
        "current_campaign_components": component_facts,
        "asset_evidence": safe_assets,
        "fact_table": fact_table,
    }


def _campaign_derive_fact_refs(
    parsed,
    fact_payload,
    evidence_asset_ids=None,
):
    """Derive internal fact IDs from claims and validated asset bindings.

    The model owns the creative text and asset plan, but it must not be tested
    on copying backend-only identifiers.  This function never edits a claim:
    it only records which locked facts the already-generated claim actually
    uses.
    """
    verbal_text, visual_text = _campaign_claim_surfaces(parsed)
    claim_text = f"{verbal_text} {visual_text}".strip()
    compact_claim = re.sub(r"\s+", "", claim_text)
    fact_table = [
        item for item in fact_payload.get("fact_table") or []
        if isinstance(item, dict)
        and str(item.get("fact_id") or "").strip()
    ]
    facts_by_id = {
        str(item["fact_id"]).strip(): str(item.get("value") or "")
        for item in fact_table
    }
    derived = []

    def add(fact_id):
        if fact_id in facts_by_id and fact_id not in derived:
            derived.append(fact_id)

    # Exact identity/profile use and evidence-bound phrases are safe to infer
    # because the referenced value itself still has to contain the phrase.
    offer_bound_terms = (
        "免费", "赠送", "立减", "到手价", "限时", "限量", "名额",
        "无推销", "无隐形消费", "不加价", "一客一换",
        "一次性用品", "消毒", "持证", "资质", "助眠", "包间",
        "独立房", "前台", "门头", "接待区", "毛巾", "床铺", "仪器",
        "专业", "正规", "卫生", "私密", "老师傅", "多年经验", "老店",
    )
    evidence_terms = offer_bound_terms
    for fact_id, value in facts_by_id.items():
        if (
            fact_id == "current_campaign_offer"
            or
            fact_id.startswith("current_campaign_component_")
            or fact_id.startswith("asset_evidence_")
        ):
            continue
        compact_value = re.sub(r"\s+", "", value)
        if compact_value and compact_value in compact_claim:
            add(fact_id)
            continue
        if any(
            term in claim_text and term in value
            for term in evidence_terms
        ):
            add(fact_id)

    # A specific service name (or its unambiguous short tail) binds directly
    # to its confirmed component.  The pairing validator separately rejects a
    # wrong duration, even if that number exists on another component.
    components, aliases_by_index = _campaign_component_aliases(fact_payload)
    for index, _component in enumerate(components, 1):
        if any(
            alias and alias in compact_claim
            for alias in aliases_by_index.get(index, [])
        ):
            add(f"current_campaign_component_{index}")

    # Price, confirmed total duration and other overall offer tokens are
    # derived only when both the script and offer-level fact contain them.
    offer_fact = facts_by_id.get("current_campaign_offer", "")
    if offer_fact:
        claim_tokens = _campaign_commercial_tokens(claim_text)
        offer_tokens = _campaign_commercial_tokens(offer_fact)
        current_offer = (
            fact_payload.get("current_campaign_offer")
            if isinstance(
                fact_payload.get("current_campaign_offer"),
                dict,
            )
            else {}
        )
        offer_name = re.sub(
            r"\s+",
            "",
            str(current_offer.get("name") or ""),
        )
        if (
            claim_tokens & offer_tokens
            or (
                offer_name
                and offer_name in compact_claim
            )
            or any(
                term in claim_text and term in offer_fact
                for term in offer_bound_terms
            )
        ):
            add("current_campaign_offer")

    asset_fact_by_id = {
        int(asset.get("asset_id") or 0): f"asset_evidence_{index}"
        for index, asset in enumerate(
            fact_payload.get("asset_evidence") or [],
            1,
        )
        if int(asset.get("asset_id") or 0) > 0
    }
    for asset_id in evidence_asset_ids or []:
        fact_id = asset_fact_by_id.get(int(asset_id or 0))
        if fact_id:
            add(fact_id)
    return derived


def _campaign_dynamic_candidate_from_parsed(
    parsed,
    *,
    route,
    store,
    offer,
    platform,
    focuses,
    extra_instruction,
    presenter_mode,
    presenter_profile,
    asset_evidence,
    fact_payload,
    validate_asset_availability=True,
    validation_profile="full",
):
    if not isinstance(parsed, dict):
        raise ValueError("模型没有返回 JSON 对象")
    raw_idea = parsed.get("idea")
    raw_script = parsed.get("script")
    if not isinstance(raw_idea, dict) or not isinstance(raw_script, dict):
        raise ValueError("脚本必须同时包含 idea 和 script")
    required_idea_fields = (
        "title",
        "customer_tension",
        "core_selling_point",
        "creative_mechanism",
        "creative_event",
        "interaction_trigger",
        "emotional_turn",
        "offer_value_expression",
        "visual_hook",
        "first_hook",
        "why_this_works",
    )
    missing_fields = [
        field for field in required_idea_fields
        if not str(raw_idea.get(field) or "").strip()
    ]
    if missing_fields:
        raise ValueError(
            "创意字段不完整：" + "、".join(missing_fields)
        )
    duration_seconds = int(raw_script.get("duration_seconds") or 0)
    if duration_seconds not in (15, 30):
        raise ValueError("常规引流脚本 duration_seconds 必须为 15 或 30")
    audience_error = _campaign_target_audience_error(
        raw_idea.get("target_audience"),
        fact_payload,
    )
    if audience_error:
        raise ValueError(audience_error)
    asset_kind_by_id = {
        int(asset.get("asset_id") or 0): str(asset.get("kind") or "")
        for asset in fact_payload.get("asset_evidence") or []
        if int(asset.get("asset_id") or 0) > 0
    }
    raw_requirements = (
        raw_script.get("asset_requirements", {}).get("requirements")
        if isinstance(raw_script.get("asset_requirements"), dict)
        and isinstance(
            raw_script["asset_requirements"].get("requirements"),
            list,
        )
        else []
    )
    declared_evidence_ids = set()
    for requirement in raw_requirements:
        if not isinstance(requirement, dict):
            continue
        allowed_kinds = _campaign_string_list(
            requirement.get("allowed_asset_kinds")
        )
        for raw_asset_id in (
            requirement.get("evidence_asset_ids")
            if isinstance(
                requirement.get("evidence_asset_ids"),
                list,
            )
            else []
        ):
            try:
                evidence_asset_id = int(raw_asset_id or 0)
            except (TypeError, ValueError) as exc:
                raise ValueError("素材位引用了无效的证据素材 ID") from exc
            if evidence_asset_id not in asset_kind_by_id:
                raise ValueError("素材位引用了本次事实表之外的素材")
            if asset_kind_by_id[evidence_asset_id] not in allowed_kinds:
                raise ValueError("素材位类型与证据素材类型不一致")
            declared_evidence_ids.add(evidence_asset_id)
    fact_refs = _campaign_derive_fact_refs(
        parsed,
        fact_payload,
        sorted(declared_evidence_ids),
    )
    value_dialogue_ids = {
        segment_id
        for beat in raw_script.get("visual_beats") or []
        if isinstance(beat, dict)
        and str(beat.get("narrative_role") or "").strip() == "value"
        for segment_id in (
            beat.get("dialogue_segment_ids")
            if isinstance(beat.get("dialogue_segment_ids"), list)
            else []
        )
    }
    value_dialogue_segments = [
        segment
        for segment in raw_script.get("dialogue_segments") or []
        if isinstance(segment, dict)
        and segment.get("segment_id") in value_dialogue_ids
    ]
    current_offer_value_fact_refs = _campaign_derive_fact_refs(
        {
            "idea": {},
            "script": {
                "dialogue_segments": value_dialogue_segments,
            },
        },
        fact_payload,
    )
    idea = {
        key: str(raw_idea.get(key) or "").strip()
        for key in (
            "title",
            "customer_tension",
            "core_selling_point",
            "creative_mechanism",
            "creative_event",
            "interaction_trigger",
            "emotional_turn",
            "offer_value_expression",
            "world_setting",
            "visual_hook",
            "product_role",
            "first_hook",
            "why_this_works",
            "target_audience",
        )
    }
    idea.update({
        "route_id": route["route_id"],
        "direction_type": (
            str(raw_idea.get("direction_type") or "").strip()
            or route["direction_type"]
        ),
        "direction_instruction": route["instruction"],
        "suggested_structure": str(
            raw_idea.get("suggested_structure")
            or raw_idea.get("creative_mechanism")
            or ""
        ).strip(),
        "platform": platform,
        "focuses": list(focuses),
        "extra_instruction": extra_instruction,
        "content_mode": "boss_talk",
        "duration_tier": duration_seconds,
        "duration_seconds": duration_seconds,
        "creation_mode": "standard",
        "required_assets": list(dict.fromkeys(
            kind
            for requirement in (
                (raw_script.get("asset_requirements") or {}).get(
                    "requirements", []
                )
                if isinstance(
                    raw_script.get("asset_requirements"), dict
                ) else []
            )
            if isinstance(requirement, dict)
            for kind in _campaign_string_list(
                requirement.get("allowed_asset_kinds")
            )
        )),
    })
    raw_visual_route = (
        raw_script.get("visual_route")
        if isinstance(raw_script.get("visual_route"), dict)
        else {}
    )
    idea["visual_route_id"] = str(
        raw_idea.get("visual_route_id")
        or raw_visual_route.get("visual_route_id")
        or ""
    ).strip()
    idea["visual_route_name"] = str(
        raw_idea.get("visual_route_name")
        or raw_visual_route.get("name")
        or ""
    ).strip()
    raw_cta_route = (
        raw_script.get("cta_route")
        if isinstance(raw_script.get("cta_route"), dict)
        else {}
    )
    idea["cta_route_id"] = str(
        raw_idea.get("cta_route_id")
        or raw_cta_route.get("cta_route_id")
        or ""
    ).strip()
    idea["cta_route_name"] = str(
        raw_idea.get("cta_route_name")
        or raw_cta_route.get("name")
        or ""
    ).strip()
    script = json.loads(json.dumps(raw_script, ensure_ascii=False))
    script.update({
        "fact_table": json.loads(json.dumps(
            fact_payload["fact_table"], ensure_ascii=False,
        )),
        "fact_refs": fact_refs,
        "store": {
            "name": fact_payload["store_identity"]["name"],
            "industry": fact_payload["store_identity"]["industry"],
            "city": fact_payload["store_identity"]["city"],
            "main_offer": (
                (fact_payload["current_campaign_offer"] or {}).get("name")
                or fact_payload["stable_store_profile"]["main_project"]
                or fact_payload["store_identity"]["industry"]
            ),
        },
        "offer_snapshot": (
            json.loads(json.dumps(
                fact_payload["current_campaign_offer"],
                ensure_ascii=False,
            ))
            if fact_payload["current_campaign_offer"] else {}
        ),
        "creative": {
            "title": idea["title"],
            "device": idea["creative_mechanism"],
            "concept": idea["suggested_structure"],
            "conflict": idea["customer_tension"],
            "world_setting": idea["world_setting"],
            "product_role": idea["product_role"],
            "visual_hook": idea["visual_hook"],
            "tagline": str(raw_script.get("cta") or "").strip(),
        },
        "strategy": {
            "inferred_audience_tension": idea["customer_tension"],
            "single_minded_proposition": idea["core_selling_point"],
            "desired_action": str(raw_script.get("cta") or "").strip(),
        },
        "campaign": {
            "route_id": route["route_id"],
            "direction_type": idea["direction_type"],
            "platform": platform,
            "focuses": list(focuses),
            "creative_preference": extra_instruction,
            "content_mode": "boss_talk",
            "visual_route_id": idea["visual_route_id"],
            "visual_route_name": idea["visual_route_name"],
            "cta_route_id": idea["cta_route_id"],
            "cta_route_name": idea["cta_route_name"],
        },
        "direction": {
            "id": route["route_id"],
            "name": idea["direction_type"],
            "objective": route["instruction"],
        },
    })
    candidate = {
        **idea,
        "facts_used": fact_refs,
        "fact_notes": [],
        "risk_notes": _campaign_string_list(
            raw_script.get("risk_notes")
        ),
        "script_json": script,
    }
    candidate = upgrade_massage_candidate(
        candidate,
        presenter_mode=presenter_mode,
    )
    if validation_profile == "full":
        validate_massage_candidate_quality(
            candidate,
            store_name=fact_payload["store_identity"]["name"],
            city=fact_payload["store_identity"]["city"],
            has_current_offer=bool(
                fact_payload.get("current_campaign_offer")
            ),
            current_offer_value_fact_refs=current_offer_value_fact_refs,
            confirmed_cta_text=" ".join(filter(None, (
                str(store.get("default_cta") or "").strip(),
                str(offer.get("default_cta") or "").strip(),
            ))),
            available_asset_kinds={
                str(asset.get("kind") or "").strip()
                for asset in fact_payload.get("asset_evidence") or []
                if str(asset.get("kind") or "").strip()
            } if validate_asset_availability else None,
        )
    elif fact_payload.get("current_campaign_offer") and not any(
        fact_id == "current_campaign_offer"
        or fact_id.startswith("current_campaign_component_")
        for fact_id in current_offer_value_fact_refs
    ):
        raise ValueError("正文没有准确写入本次套餐中的项目组成")
    normalized_claim_error = _campaign_generated_claim_error(
        {
            "idea": candidate,
            "script": candidate["script_json"],
        },
        store,
        offer,
        extra_instruction,
        presenter_profile,
        asset_evidence,
        fact_payload,
        fact_refs,
        publishable_only=(validation_profile != "full"),
    )
    if normalized_claim_error:
        raise ValueError(normalized_claim_error)
    return candidate


def revise_campaign_script_dialogue(
    original_candidate,
    dialogue_updates,
    locked_scope,
    visual_brief=None,
):
    """Revalidate merchant-edited dialogue and visual direction in one script.

    Dialogue words and one plain-language visual brief are editable.  The
    existing structure, delivery direction, rough beats, asset requirements,
    and frozen store facts stay attached to the selected candidate.  The
    visual brief is authored guidance for the later storyboard, not a second
    generation pipeline.
    """
    if not isinstance(original_candidate, dict):
        raise ValueError("选中的脚本不存在，请重新选择")
    locked_scope = locked_scope if isinstance(locked_scope, dict) else {}
    if (
        str(locked_scope.get("script_pack_type") or "").strip()
        != MASSAGE_C_END_SCRIPT_PACK
    ):
        raise ValueError("当前脚本版本暂不支持逐段微调")
    script = original_candidate.get("script_json")
    if not isinstance(script, dict):
        raise ValueError("选中的脚本缺少完整台词")
    original_segments = script.get("dialogue_segments")
    if not isinstance(original_segments, list) or not original_segments:
        raise ValueError("选中的脚本缺少可编辑台词段")
    if not isinstance(dialogue_updates, list):
        raise ValueError("台词修改格式无效")

    expected_ids = [
        str(segment.get("segment_id") or "").strip()
        for segment in original_segments
        if isinstance(segment, dict)
    ]
    if (
        len(expected_ids) != len(original_segments)
        or not all(expected_ids)
        or len(set(expected_ids)) != len(expected_ids)
    ):
        raise ValueError("选中的脚本台词段标识无效")
    update_text_by_id = {}
    for item in dialogue_updates:
        if not isinstance(item, dict):
            raise ValueError("台词修改格式无效")
        segment_id = str(item.get("segment_id") or "").strip()
        exact_text = str(item.get("exact_text") or "").strip()
        if not segment_id or segment_id in update_text_by_id:
            raise ValueError("台词修改包含重复或空白的段落")
        if segment_id not in expected_ids:
            raise ValueError("台词修改与已选脚本不一致，请刷新后重试")
        if not exact_text:
            raise ValueError("每一段台词都需要保留内容")
        update_text_by_id[segment_id] = exact_text
    if set(update_text_by_id) != set(expected_ids):
        raise ValueError("请确认全部台词段后再进入素材选择")

    existing_visual_brief = str(
        script.get("source_visual_requirements")
        or original_candidate.get("visual_hook")
        or "真实门店场景，画面随口播自然推进"
    ).strip()
    confirmed_visual_brief = str(
        visual_brief
        if visual_brief is not None
        else existing_visual_brief
    ).strip()
    if len(confirmed_visual_brief) < 4:
        raise ValueError("请用一句话说明想要的画面")
    if len(confirmed_visual_brief) > 600:
        raise ValueError("画面想法太长，请精简到 600 个字以内")

    raw_script_fields = (
        "script_id",
        "duration_seconds",
        "creative_hook",
        "dialogue_segments",
        "visual_beats",
        "source_visual_requirements",
        "asset_requirements",
        "cta",
        "risk_notes",
        "visual_route",
        "cta_route",
    )
    raw_script = {
        key: json.loads(json.dumps(script.get(key), ensure_ascii=False))
        for key in raw_script_fields
        if key in script
    }
    revised_segments = json.loads(json.dumps(
        original_segments,
        ensure_ascii=False,
    ))
    for segment in revised_segments:
        segment["exact_text"] = update_text_by_id[segment["segment_id"]]
    raw_script["dialogue_segments"] = revised_segments
    raw_script["cta"] = revised_segments[-1]["exact_text"]
    raw_script["creative_hook"] = revised_segments[0]["exact_text"]
    raw_script["duration_seconds"] = int(
        script.get("duration_seconds") or 30
    )
    raw_script["source_visual_requirements"] = confirmed_visual_brief

    idea_fields = (
        "title",
        "direction_type",
        "customer_tension",
        "core_selling_point",
        "creative_mechanism",
        "creative_event",
        "interaction_trigger",
        "emotional_turn",
        "offer_value_expression",
        "world_setting",
        "visual_hook",
        "product_role",
        "first_hook",
        "why_this_works",
        "target_audience",
        "visual_route_id",
        "visual_route_name",
        "cta_route_id",
        "cta_route_name",
    )
    parsed = {
        "idea": {
            key: json.loads(json.dumps(
                original_candidate.get(key),
                ensure_ascii=False,
            ))
            for key in idea_fields
        },
        "script": raw_script,
    }
    parsed["idea"]["first_hook"] = revised_segments[0]["exact_text"]
    parsed["idea"]["customer_tension"] = revised_segments[0]["exact_text"]
    parsed["idea"]["visual_hook"] = confirmed_visual_brief
    parsed["idea"]["world_setting"] = confirmed_visual_brief
    store = (
        locked_scope.get("store")
        if isinstance(locked_scope.get("store"), dict)
        else {}
    )
    offer = (
        locked_scope.get("offer")
        if isinstance(locked_scope.get("offer"), dict)
        else {}
    )
    asset_evidence = (
        locked_scope.get("asset_evidence")
        if isinstance(locked_scope.get("asset_evidence"), list)
        else []
    )
    presenter_mode = str(
        locked_scope.get("presenter_mode") or "none"
    ).strip()
    presenter_profile = (
        _campaign_safe_presenter_profile(
            locked_scope.get("presenter_profile")
        )
        if presenter_mode in ("own", "platform")
        else {}
    )
    route = campaign_script_route(
        original_candidate.get("route_id"),
        locked_scope.get("script_pack_type"),
    )
    revised = _campaign_dynamic_candidate_from_parsed(
        parsed,
        route=route,
        store=store,
        offer=offer,
        platform=locked_scope.get("platform") or "douyin",
        focuses=locked_scope.get("focuses") or [],
        extra_instruction=locked_scope.get("extra_instruction") or "",
        presenter_mode=presenter_mode,
        presenter_profile=presenter_profile,
        asset_evidence=asset_evidence,
        fact_payload=_campaign_dynamic_fact_payload(
            store,
            offer,
            asset_evidence,
        ),
        validation_profile="public_copy",
    )
    for key in ("candidate_id", "display_order"):
        if original_candidate.get(key) not in (None, ""):
            revised[key] = original_candidate[key]
    return revised


def _campaign_compact_copy_scope(store, offer, route):
    """Keep phase-one facts centered on the selected offer.

    Store history, old main-project labels and unselected asset descriptions do
    not belong in a copywriting prompt.  Trust facts are the one exception and
    only enter the trust route after explicit merchant confirmation.
    """
    store = store if isinstance(store, dict) else {}
    allowed_trust_categories = {
        "brand_scale",
        "service_promise",
        "professional_strength",
    }
    information_items = []
    if route.get("route_id") == "massage_trust_commitment":
        information_items = [
            json.loads(json.dumps(item, ensure_ascii=False))
            for item in store.get("information_items") or []
            if isinstance(item, dict)
            and item.get("confirmed") is True
            and str(item.get("category") or "").strip()
            in allowed_trust_categories
            and str(item.get("value") or "").strip()
        ]
    safe_store = {
        "name": str(store.get("name") or "").strip(),
        "city": str(store.get("city") or "").strip(),
        "industry": "",
        "information_items": information_items,
    }
    return safe_store, _campaign_dynamic_fact_payload(
        safe_store,
        offer,
        [],
    )


def _campaign_compact_spoken_count(copy):
    return len(re.sub(
        r"[\s，。！？、；：,.!?;:'\"“”‘’（）()\[\]《》—…-]",
        "",
        "".join(
            str(copy.get(key) or "").strip()
            for key in ("hook", "body", "cta")
        ),
    ))


def _campaign_normalize_compact_copy(parsed):
    if not isinstance(parsed, dict):
        raise ValueError("模型没有返回 JSON 对象")
    copy = {
        key: str(parsed.get(key) or "").strip()
        for key in ("title", "hook", "body", "cta")
    }
    missing = [
        key for key in ("hook", "body", "cta")
        if not copy[key]
    ]
    if missing:
        raise ValueError("精简口播字段不完整：" + "、".join(missing))
    copy["title"] = copy["title"] or "本次到店体验"
    copy["visual_direction"] = str(
        parsed.get("visual_direction")
        or "真实门店质感，画面跟随口播自然推进"
    ).strip()
    copy["people_plan"] = _campaign_string_list(
        parsed.get("people") or parsed.get("people_plan")
    )[:4]
    copy["scene_plan"] = _campaign_string_list(
        parsed.get("scenes") or parsed.get("scene_plan")
    )[:6]
    raw_visual_beats = parsed.get("visual_beats")
    raw_visual_beats = (
        raw_visual_beats if isinstance(raw_visual_beats, list) else []
    )
    copy["visual_plan"] = [
        str(
            item.get("visual") or item.get("description") or ""
            if isinstance(item, dict) else item or ""
        ).strip()
        for item in raw_visual_beats
        if str(
            item.get("visual") or item.get("description") or ""
            if isinstance(item, dict) else item or ""
        ).strip()
    ][:6]
    copy["visual_beat_drafts"] = [
        {
            "start_seconds": item.get("start_seconds"),
            "end_seconds": item.get("end_seconds"),
            "visual": str(
                item.get("visual") or item.get("description") or ""
            ).strip(),
            "primary_action": str(
                item.get("primary_action") or item.get("action") or ""
            ).strip(),
            "camera": str(
                item.get("camera") or item.get("camera_plan") or ""
            ).strip(),
        }
        for item in raw_visual_beats
        if isinstance(item, dict)
    ][:6]
    return copy


def _campaign_compact_quality_issue(copy, target_duration=30):
    """Return one improvement request without making copy unusable.

    The model gets one chance to improve pacing and the hook.  A second draft
    that is still a little short or long remains selectable as long as it is
    non-empty and passes publish-safety and locked-fact checks later.
    """
    spoken_count = _campaign_compact_spoken_count(copy)
    short_form = int(target_duration or 30) == 15
    minimum, maximum = (38, 60) if short_form else (60, 120)
    if not minimum <= spoken_count <= maximum:
        return (
            f"这条口播当前约 {spoken_count} 个字，"
            f"{15 if short_form else 30} 秒口播建议控制在 {minimum} 至 {maximum} 个字"
        )
    hook_count = len(re.sub(r"\W+", "", copy["hook"]))
    if not 7 <= hook_count <= 26:
        return (
            f"前3秒钩子当前约 {hook_count} 个字，建议控制在 7 至 26 个字"
        )
    attention_signals = (
        "是不是", "有没有", "还在", "为什么", "别急", "先别",
        "千万别", "你以为", "很多人", "真正", "难怪", "结果",
        "却", "最容易", "最怕", "累", "酸", "紧", "疼", "放松",
        "省心", "只要",
    )
    if not (
        any(signal in copy["hook"] for signal in attention_signals)
        or re.search(r"[？?！!\d]", copy["hook"])
    ):
        return (
            "开头没有形成前3秒钩子，请改成具体痛点、反常识判断或明确利益点"
        )
    body_count = len(re.sub(r"\W+", "", copy["body"]))
    if body_count < (22 if short_form else 40):
        return "正文偏短，请讲清顾客处境、项目价值和信任理由"
    return ""


def _campaign_compact_cta_issue(copy, cta_route):
    """Require a concrete next step instead of a vague relaxation farewell."""
    if not isinstance(cta_route, dict):
        return ""
    cta = str(copy.get("cta") or "").strip()
    vague_phrase = next(
        (phrase for phrase in MASSAGE_CTA_FORBIDDEN_PHRASES if phrase in cta),
        "",
    )
    if vague_phrase:
        return (
            f"结尾不能使用空泛寒暄“{vague_phrase}”，"
            "请明确告诉观众下一步做什么"
        )
    forbidden_term = next(
        (
            term for term in cta_route.get("forbidden_platform_terms") or []
            if str(term or "").strip() in cta
        ),
        "",
    )
    if forbidden_term:
        return (
            f"本条结尾任务不能使用“{forbidden_term}”，"
            f"请按“{cta_route['name']}”完成明确引导"
        )
    for group in cta_route.get("required_signal_groups") or []:
        signals = [str(term or "").strip() for term in group if str(term or "").strip()]
        if signals and not any(signal in cta for signal in signals):
            return (
                f"本条结尾需要完成“{cta_route['name']}”任务，"
                f"至少明确使用一个行动信号：{'、'.join(signals)}"
            )
    return ""


def _campaign_short_visual_route_spec(visual_route_id, offer):
    """Materialize one local visual grammar without another model call."""
    spec = massage_visual_route(visual_route_id)
    components = _campaign_offer_components(offer)
    primary_name = (
        components[0]["name"] if components else "本次套餐的主要服务"
    )
    secondary_name = (
        components[1]["name"]
        if len(components) > 1 else "同一服务的后续动作"
    )
    accent_name = (
        secondary_name
        if visual_route_id == "offer_component_handoff"
        and len(components) > 1
        else primary_name
    )
    replacements = {
        "本条视觉点缀服务": accent_name,
        "本次套餐第一项已确认服务": primary_name,
        "本次套餐第二项已确认服务组成": secondary_name,
        "第一项服务": primary_name,
        "第二项服务组成": secondary_name,
        "第一项动作": f"{primary_name}动作",
        "第二项动作": f"{secondary_name}动作",
    }
    for key in (
        "visual_subject", "creative_mechanism", "creative_event",
        "interaction_trigger", "emotional_turn", "why_this_works",
        "camera_grammar", "ending_payoff", "model_visual_sequence",
        "diversity_rule", "service_visual_budget",
    ):
        value = str(spec.get(key) or "")
        for source, target in replacements.items():
            value = value.replace(source, target)
        spec[key] = value
    for key in ("event_types", "non_service_event_pool", "director_event_blueprint"):
        spec[key] = [
            next_value
            for item in spec.get(key) or []
            for next_value in [str(item or "")]
        ]
        for index, value in enumerate(spec[key]):
            for source, target in replacements.items():
                value = value.replace(source, target)
            spec[key][index] = value
    for beat in spec.get("beats") or []:
        for key in ("purpose", "visual", "primary_action", "camera"):
            value = str(beat.get(key) or "")
            for source, target in replacements.items():
                value = value.replace(source, target)
            beat[key] = value
    spec["rough_scene_modes"] = [
        str(beat.get("scene_mode") or "store_reference")
        for beat in spec.get("beats") or []
    ]
    return spec


_CAMPAIGN_ROUGH_VISUAL_FORBIDDEN_TERMS = (
    "门头", "外立面", "前台", "走廊", "招牌", "店招",
    "字幕", "价格卡", "团购卡", "二维码", "屏幕文字", "贴纸",
)
_CAMPAIGN_ROUGH_ACTION_SIGNALS = (
    "进入", "接触", "按", "推", "转", "抬", "放", "坐", "起",
    "移", "松", "拿", "落", "贴", "覆", "换", "离开", "退出",
    "收手", "呼吸", "涂", "擦", "展开", "停下",
)
_CAMPAIGN_ROUGH_CAMERA_SIGNALS = (
    "近景", "中景", "全景", "俯", "侧", "跟", "推", "拉", "移",
    "固定", "视角", "构图", "焦点", "景别", "镜头",
)


def _campaign_compact_text(value):
    return re.sub(
        r"[\s，。！？、；：,.!?;:'\"“”‘’（）()\[\]《》—…-]+",
        "",
        str(value or "").lower(),
    )


def _campaign_component_visual_signal(name):
    name = _campaign_compact_text(name)
    matched = [
        term for term in _CAMPAIGN_SERVICE_ROOTS
        if len(term) >= 2 and term.lower() in name
    ]
    return max(matched, key=len) if matched else ""


def _campaign_short_route_timing(visual_route_id):
    return {
        "customer_state_change": ((0.0, 3.0), (3.0, 11.0), (11.0, 15.0)),
        "staff_action_chain": ((0.0, 2.5), (2.5, 12.0), (12.0, 15.0)),
        "offer_component_handoff": ((0.0, 4.0), (4.0, 10.0), (10.0, 15.0)),
    }.get(
        str(visual_route_id or "").strip(),
        ((0.0, 4.0), (4.0, 12.0), (12.0, 15.0)),
    )


def _campaign_reference_person_beat_ids(visual_route_id, beat_ids):
    """Bind the reference person from the locked route, not model wording.

    Same-call storyboard drafts are allowed to say 店员、技师、手部 or omit a
    repeated role label when the action already makes the subject obvious.
    Asset ownership therefore has to follow the route contract; inferring it
    again from free-form words can create an unused requirement and reject an
    otherwise valid candidate.
    """
    route_person_beats = {
        "customer_state_change": {
            "customer_service", "customer_payoff",
        },
        "staff_action_chain": {
            "staff_contact", "staff_progression", "staff_release",
        },
        "offer_component_handoff": {
            "component_primary", "component_handoff", "component_payoff",
        },
    }
    required = route_person_beats.get(
        str(visual_route_id or "").strip(),
        set(beat_ids),
    )
    return [beat_id for beat_id in beat_ids if beat_id in required]


def _campaign_life_context_pair(copy):
    hook = str(copy.get("hook") or "")
    if any(term in hook for term in ("回家", "到家", "居家", "沙发", "睡前")):
        return (
            "居家沙发旁，匿名成年顾客只露肩颈和背影，放下手机后尝试转颈",
            "回到同一居家沙发旁，顾客把手机放到一侧，再次转颈并自然落肩",
        )
    if any(term in hook for term in ("通勤", "地铁", "开车", "堵车", "路上")):
        return (
            "通勤座位的局部画面里，匿名成年顾客只露肩颈和手臂，结束低头动作后尝试转颈",
            "回到同一通勤座位局部，顾客调整肩包或坐姿后再次转颈并自然落肩",
        )
    return (
        "办公桌边，匿名成年顾客只露肩颈、手部和背影，结束伏案动作后抬头尝试转颈",
        "回到同一办公桌边，顾客双手离开键盘，再次转颈并自然落肩",
    )


def _campaign_model_short_storyboard(copy, visual_route, offer):
    """Use same-call visual details when they remain concrete and route-safe.

    The route contract still owns narrative purpose and beat identity.  Model
    fields may specialize the visible event, action, camera and pacing, but an
    incomplete visual draft falls back locally without another provider call.
    """
    route_beats = [dict(item) for item in visual_route.get("beats") or []]
    if (
        str(visual_route.get("visual_route_id") or "")
        == "customer_state_change"
        and len(route_beats) == 3
    ):
        opening, payoff = _campaign_life_context_pair(copy)
        route_beats[0]["visual"] = opening
        route_beats[2]["visual"] = payoff
    drafts = copy.get("visual_beat_drafts")
    drafts = drafts if isinstance(drafts, list) else []
    if len(route_beats) != 3 or len(drafts) != 3:
        return route_beats, "route_fallback"

    normalized = []
    for draft in drafts:
        visual = str(draft.get("visual") or "").strip()
        action = str(draft.get("primary_action") or "").strip()
        camera = str(draft.get("camera") or "").strip()
        combined = " ".join((visual, action, camera))
        if (
            not 8 <= len(visual) <= 140
            or not 8 <= len(action) <= 140
            or not 4 <= len(camera) <= 100
            or _campaign_compact_text(visual)
            == _campaign_compact_text(action)
            or any(term in combined for term in _CAMPAIGN_ROUGH_VISUAL_FORBIDDEN_TERMS)
            or not any(term in action for term in _CAMPAIGN_ROUGH_ACTION_SIGNALS)
            or not any(term in camera for term in _CAMPAIGN_ROUGH_CAMERA_SIGNALS)
        ):
            return route_beats, "route_fallback"
        normalized.append({
            "visual": visual,
            "primary_action": action,
            "camera": camera,
            "start_seconds": draft.get("start_seconds"),
            "end_seconds": draft.get("end_seconds"),
        })

    event_texts = {
        _campaign_compact_text(
            " ".join((item["visual"], item["primary_action"]))
        )
        for item in normalized
    }
    if len(event_texts) != 3:
        return route_beats, "route_fallback"

    route_id = str(visual_route.get("visual_route_id") or "").strip()

    timing = []
    try:
        timing = [
            (
                float(item.get("start_seconds")),
                float(item.get("end_seconds")),
            )
            for item in normalized
        ]
    except (TypeError, ValueError):
        timing = []
    valid_timing = bool(
        len(timing) == 3
        and abs(timing[0][0]) <= 0.01
        and abs(timing[-1][1] - 15.0) <= 0.01
        and all(end - start >= 2.0 for start, end in timing)
        and timing[1][1] - timing[1][0] >= 4.0
        and all(
            abs(timing[index][1] - timing[index + 1][0]) <= 0.01
            for index in range(2)
        )
    )
    default_timing = _campaign_short_route_timing(route_id)
    result = []
    for index, (route_beat, draft) in enumerate(zip(route_beats, normalized)):
        start_seconds, end_seconds = (
            timing[index] if valid_timing else default_timing[index]
        )
        result.append({
            **route_beat,
            "visual": draft["visual"],
            "primary_action": draft["primary_action"],
            "camera": draft["camera"],
            "start_seconds": start_seconds,
            "end_seconds": end_seconds,
        })
    return result, "model_same_call"


def _campaign_compile_short_candidate(
    copy,
    *,
    route,
    store,
    offer,
    platform,
    focuses,
    extra_instruction,
    presenter_mode,
    presenter_profile,
    fact_payload,
    visual_route_id=None,
    cta_route_id=None,
):
    """Compile one concise 15-second task from an independent visual route."""
    spoken_count = _campaign_compact_spoken_count(copy)
    if spoken_count > 65:
        raise ValueError(
            f"15秒执行口播共 {spoken_count} 个字，最多保留65个字，请继续压缩"
        )
    dialogue_segments = [
        {
            "segment_id": "hook",
            "speaker_role": "画外音",
            "visibility": "voice_over",
            "exact_text": copy["hook"],
            "delivery": "前三秒直接说具体痛点或利益点",
            "start_at_hint": 0,
        },
        {
            "segment_id": "body",
            "speaker_role": "画外音",
            "visibility": "voice_over",
            "exact_text": copy["body"],
            "delivery": "快速讲清项目内容和价值，不重复",
            "start_at_hint": 3,
        },
        {
            "segment_id": "cta",
            "speaker_role": "画外音",
            "visibility": "voice_over",
            "exact_text": copy["cta"],
            "delivery": "一句自然邀请，马上收尾",
            "start_at_hint": 12,
        },
    ]
    visual_route = _campaign_short_visual_route_spec(
        visual_route_id, offer,
    )
    cta_route = massage_cta_route(cta_route_id)
    route_beats, visual_design_source = _campaign_model_short_storyboard(
        copy, visual_route, offer,
    )
    default_timing = _campaign_short_route_timing(
        visual_route["visual_route_id"],
    )
    for index, segment in enumerate(dialogue_segments):
        segment["start_at_hint"] = float(
            route_beats[index].get("start_seconds")
            if route_beats[index].get("start_seconds") is not None
            else default_timing[index][0]
        )
    needs_reference_person = (
        presenter_mode in ("platform", "own", "deferred")
        or (
            presenter_mode != "generated"
            and _campaign_visual_needs_reference_person(copy)
        )
    )
    beat_ids = [beat["beat_id"] for beat in route_beats]
    store_scene_beat_ids = [
        beat["beat_id"] for beat in route_beats
        if str(beat.get("scene_mode") or "store_reference")
        == "store_reference"
    ]
    reference_person_beat_ids = [
        beat_id
        for beat_id in _campaign_reference_person_beat_ids(
            visual_route["visual_route_id"], beat_ids,
        )
        if beat_id in store_scene_beat_ids
    ]
    scene_requirement = {
        "requirement_id": "store_scene",
        "label": "本次视频实际使用的一张门店场景照片",
        "purpose": (
            "门店内镜头只能使用用户最终选择的这一处真实场景；"
            "scene_mode=generated_life_context 的日常生活镜头不使用门店素材，"
            "也不得生成可读品牌、招牌或商家信息"
        ),
        "allowed_asset_kinds": ["scene"],
        "count": 1,
        "required": True,
        "used_by_visual_beats": store_scene_beat_ids,
        "evidence_asset_ids": [],
    }
    person_requirement = {
        "requirement_id": "reference_person",
        "label": "出镜店员或店长",
        "purpose": (
            "只用于店员服务画面，绝不能扮演身体不适或接受服务的顾客；"
            "同一画面中只能出现一次"
        ),
        "allowed_asset_kinds": ["person"],
        "count": 1,
        "required": True,
        "used_by_visual_beats": reference_person_beat_ids,
        "evidence_asset_ids": [],
    }
    asset_requirements = (
        [person_requirement, scene_requirement]
        if needs_reference_person else [scene_requirement]
    )
    parsed = {
        "idea": {
            "title": copy["title"],
            "direction_type": route["direction_type"],
            "customer_tension": copy["hook"],
            "core_selling_point": copy["body"],
            "creative_mechanism": visual_route["creative_mechanism"],
            "creative_event": visual_route["creative_event"],
            "interaction_trigger": visual_route["interaction_trigger"],
            "emotional_turn": visual_route["emotional_turn"],
            "offer_value_expression": copy["body"],
            "world_setting": (
                f"{copy['visual_direction']}。{visual_route['camera_grammar']}。"
                "门店内镜头只使用最终选择的同一真实场景；"
                "视觉路线明确标为生活场景的镜头可以文字生成通用日常环境。"
                "全程不要字幕、价格卡、贴纸或任何屏幕文字"
            ),
            "visual_hook": (
                f"{copy['visual_direction']}；{route_beats[0]['visual']}；"
                "全程不要字幕或任何屏幕文字"
            ),
            "product_role": "本次套餐信息通过连续画外音自然出现",
            "first_hook": copy["hook"],
            "why_this_works": visual_route["why_this_works"],
            "target_audience": "正在比较到店选择的同城顾客",
            "visual_route_id": visual_route["visual_route_id"],
            "visual_route_name": visual_route["name"],
            "cta_route_id": cta_route["cta_route_id"],
            "cta_route_name": cta_route["name"],
        },
        "script": {
            "script_id": route["route_id"],
            "duration_seconds": 15,
            "creative_hook": copy["hook"],
            "source_visual_requirements": (
                f"{copy['visual_direction']}。门店内镜头只使用最终选中的一处真实场景；"
                "scene_mode=generated_life_context 的镜头允许生成办公、居家或通勤的"
                "通用生活局部，但不生成可读品牌、公司、住宅身份或商家信息。"
                "没有对应参考图的其他门店房间一律不生成。"
                "全程不要字幕、价格卡、贴纸或任何屏幕文字"
            ),
            "people_plan": list(copy.get("people_plan") or []),
            "scene_plan": [
                "用户最终选择的一处真实门店场景",
                "视觉路线明确需要时文字生成一处通用日常生活局部",
            ],
            "visual_route": {
                key: visual_route[key]
                for key in (
                    "visual_route_id", "name", "visual_subject",
                    "visual_grammar_id", "event_types", "diversity_rule",
                    "service_visual_budget", "non_service_event_pool",
                    "director_event_blueprint", "rough_scene_modes",
                    "camera_grammar", "ending_payoff",
                )
            },
            "visual_design_source": visual_design_source,
            "visual_design_fingerprint": {
                "route_id": visual_route["visual_route_id"],
                "timing": [
                    float(
                        beat.get("end_seconds")
                        if beat.get("end_seconds") is not None
                        else default_timing[index][1]
                    )
                    for index, beat in enumerate(route_beats)
                ],
                "opening_action": route_beats[0]["primary_action"],
                "middle_action": route_beats[1]["primary_action"],
                "ending_action": route_beats[2]["primary_action"],
                "camera_sequence": [
                    beat["camera"] for beat in route_beats
                ],
            },
            "cta_route": {
                key: cta_route[key]
                for key in ("cta_route_id", "name", "instruction")
            },
            "dialogue_segments": dialogue_segments,
            "visual_beats": [
                {
                    **beat,
                    "start_seconds": float(
                        beat.get("start_seconds")
                        if beat.get("start_seconds") is not None
                        else default_timing[index][0]
                    ),
                    "end_seconds": float(
                        beat.get("end_seconds")
                        if beat.get("end_seconds") is not None
                        else default_timing[index][1]
                    ),
                    "dialogue_segment_ids": (["hook"], ["body"], ["cta"])[index],
                    "sound_continuity": (
                        "画外音从第一秒开始",
                        "画外音连续，人物闭口不对嘴",
                        "CTA只说一次，说完立即停止",
                    )[index],
                    "asset_requirement_ids": [
                        requirement_id
                        for requirement_id, applies in (
                            (
                                "reference_person",
                                needs_reference_person
                                and beat["beat_id"]
                                in person_requirement["used_by_visual_beats"],
                            ),
                            (
                                "store_scene",
                                beat["beat_id"] in store_scene_beat_ids,
                            ),
                        )
                        if applies
                    ],
                }
                for index, beat in enumerate(route_beats)
            ],
            "asset_requirements": {
                "requirements": asset_requirements,
                "selection_guidance": (
                    "选择一位店员和一张实际拍摄的门店场景；日常生活镜头由文字生成"
                    if needs_reference_person else
                    "选择一张实际拍摄的门店场景；日常生活镜头由文字生成"
                ),
            },
            "cta": copy["cta"],
            "risk_notes": [],
        },
    }
    return _campaign_dynamic_candidate_from_parsed(
        parsed,
        route=route,
        store=store,
        offer=offer,
        platform=platform,
        focuses=focuses,
        extra_instruction=extra_instruction,
        presenter_mode=("deferred" if needs_reference_person else presenter_mode),
        presenter_profile=presenter_profile,
        asset_evidence=[],
        fact_payload=fact_payload,
        validate_asset_availability=False,
        validation_profile="public_copy",
    )


def _campaign_split_compact_body(body):
    """Split one natural body into two edit-safe sections."""
    body = str(body or "").strip()
    sentences = [
        item.strip()
        for item in re.split(r"(?<=[，。！？；,.!?;])", body)
        if item.strip()
    ]
    if len(sentences) < 2:
        midpoint = max(1, len(body) // 2)
        split_at = next(
            (
                index for index in range(midpoint, len(body))
                if body[index] in "，。！？；,.!?;"
            ),
            midpoint,
        )
        return body[:split_at + 1].strip(), body[split_at + 1:].strip()
    target = len(body) / 2
    best_index = min(
        range(1, len(sentences)),
        key=lambda index: abs(len("".join(sentences[:index])) - target),
    )
    return (
        "".join(sentences[:best_index]).strip(),
        "".join(sentences[best_index:]).strip(),
    )


def _campaign_visual_needs_reference_person(copy):
    """Treat visible staff/customer actions as a real person requirement."""
    visual_text = "；".join([
        str(copy.get("visual_direction") or ""),
        *[str(item or "") for item in copy.get("people_plan") or []],
        *[str(item or "") for item in copy.get("visual_plan") or []],
    ])
    for phrase in (
        "全程无人出镜", "无人出镜", "无人物出镜", "不出现人物",
        "不要人物", "纯空镜", "只有空镜",
    ):
        visual_text = visual_text.replace(phrase, "")
    return bool(re.search(
        r"店员|店长|老板|技师|推拿师|按摩师|理疗师|护理师|美容师|"
        r"产康师|服务人员|工作人员|顾问|顾客|客人|客户|用户|女生|女性|"
        r"男生|男性|宝妈|妈妈|上班族|真人|人像|人物动作|手部操作|双手操作",
        visual_text,
    ))


def _campaign_compile_compact_candidate(
    copy,
    *,
    route,
    store,
    offer,
    platform,
    focuses,
    extra_instruction,
    presenter_mode,
    presenter_profile,
    fact_payload,
    target_duration=30,
    visual_route_id=None,
    cta_route_id=None,
):
    """Compile a neutral compatibility preview without planning materials."""
    if int(target_duration or 30) == 15:
        return _campaign_compile_short_candidate(
            copy,
            route=route,
            store=store,
            offer=offer,
            platform=platform,
            focuses=focuses,
            extra_instruction=extra_instruction,
            presenter_mode=presenter_mode,
            presenter_profile=presenter_profile,
            fact_payload=fact_payload,
            visual_route_id=visual_route_id,
            cta_route_id=cta_route_id,
        )
    body_open, body_value = _campaign_split_compact_body(copy["body"])
    if not body_open or not body_value:
        raise ValueError("正文需要至少两个自然推进的句子")
    dialogue_segments = [
        {
            "segment_id": "hook",
            "speaker_role": "画外音",
            "visibility": "voice_over",
            "exact_text": copy["hook"],
            "delivery": "先说真实感受，语气自然",
            "start_at_hint": 0,
        },
        {
            "segment_id": "body_open",
            "speaker_role": "画外音",
            "visibility": "voice_over",
            "exact_text": body_open,
            "delivery": "顺着钩子解释顾客处境，语气有共鸣",
            "start_at_hint": 7.5,
        },
        {
            "segment_id": "body_value",
            "speaker_role": "画外音",
            "visibility": "voice_over",
            "exact_text": body_value,
            "delivery": "转入项目价值和信任理由，表达清楚",
            "start_at_hint": 15,
        },
        {
            "segment_id": "cta",
            "speaker_role": "画外音",
            "visibility": "voice_over",
            "exact_text": copy["cta"],
            "delivery": "轻松邀请，不催促",
            "start_at_hint": 22.5,
        },
    ]
    beat_ids = [
        "trigger", "reaction", "arrival",
        "preparation", "service_detail", "cta",
    ]
    people_plan = list(copy.get("people_plan") or [])
    scene_plan = list(copy.get("scene_plan") or [])
    visual_plan = list(copy.get("visual_plan") or [])
    visual_defaults = (
        (
            "空调风吹动桌面纸张或灯光变化，用环境细节承接疲惫痛点",
            "办公椅、靠枕或散落用品形成久坐后的生活痕迹，无人物出镜",
            "门店入口或护理空间快速建立真实到店环境，不出现屏幕文字",
            "精油、毛巾或本次项目用品依次进入特写，无真人手部",
            "项目用品和护理床细节通过一次推近展示，无人物和人体局部",
            "干净门店空镜与柔和光线自然收束，不出现任何屏幕文字",
        )
        if presenter_mode == "none"
        and not _campaign_visual_needs_reference_person(copy)
        else (
            "顾客肩颈疲惫或身体发沉的生活化近景，用具体状态承接开场钩子",
            "办公或居家久坐后的疲惫动作，切换景别形成第二个生活画面",
            "门店入口或护理空间快速建立真实到店环境，不出现屏幕文字",
            "店员准备精油、毛巾或本次项目用品，近景展示一个准备动作",
            "项目手法或用品操作细节，只完成一个清楚服务动作",
            "顾客放松状态或干净门店空镜收束，不出现任何屏幕文字",
        )
    )
    if visual_defaults[0].startswith("顾客"):
        staff_terms = (
            "店员", "店长", "老板", "技师", "推拿师", "按摩师",
            "理疗师", "护理师", "美容师", "产康师", "工作人员",
        )
        customer_terms = (
            "顾客", "客人", "客户", "用户", "女生", "女性", "男生",
            "男性", "宝妈", "妈妈", "上班族", "疲惫", "久坐", "按揉",
            "摸脖子", "肩颈", "腰背", "酸", "累", "不舒服",
        )
        scene_terms = (
            "门店", "门头", "入口", "前台", "护理空间", "服务间",
            "操作间", "环境", "空镜", "房间", "走廊",
        )
        staff_visuals = [
            item for item in visual_plan
            if any(term in str(item) for term in staff_terms)
        ]
        customer_visuals = [
            item for item in visual_plan
            if not any(term in str(item) for term in staff_terms)
            and any(term in str(item) for term in customer_terms)
        ]
        scene_visuals = [
            item for item in visual_plan
            if not any(term in str(item) for term in staff_terms)
            and any(term in str(item) for term in scene_terms)
            and item not in customer_visuals
        ]
        visual_plan = [
            customer_visuals[0] if customer_visuals else visual_defaults[0],
            customer_visuals[1] if len(customer_visuals) > 1 else visual_defaults[1],
            scene_visuals[0] if scene_visuals else visual_defaults[2],
            staff_visuals[0] if staff_visuals else visual_defaults[3],
            staff_visuals[1] if len(staff_visuals) > 1 else visual_defaults[4],
            scene_visuals[-1] if len(scene_visuals) > 1 else visual_defaults[5],
        ]
    else:
        while len(visual_plan) < 6:
            visual_plan.append(visual_defaults[len(visual_plan)])
    visual_brief_parts = [copy["visual_direction"]]
    if people_plan:
        visual_brief_parts.append("人物：" + "；".join(people_plan))
    if scene_plan:
        visual_brief_parts.append("场景：" + "；".join(scene_plan))
    visual_brief_parts.append("全程不要字幕、价格卡、贴纸或其他屏幕文字")
    full_visual_brief = "。".join(
        part.rstrip("。") for part in visual_brief_parts if part
    )
    scene_requirement = {
        "requirement_id": "store_scene",
        "label": (
            "门店场景照片：" + "、".join(scene_plan[:3])
            if scene_plan else "门头、服务房或项目过程等真实门店照片"
        ),
        "purpose": "用于还原脚本中的真实空间；缺少时下一步再确认是否用 AI 画面替代",
        "allowed_asset_kinds": ["scene"],
        "count": 1,
        "required": True,
        "used_by_visual_beats": beat_ids,
        "evidence_asset_ids": [],
    }
    needs_reference_person = (
        presenter_mode in ("platform", "own", "deferred")
        or (
            presenter_mode != "generated"
            and _campaign_visual_needs_reference_person(copy)
        )
    )
    person_requirement = {
        "requirement_id": "reference_person",
        "label": "出镜店员或店长",
        "purpose": (
            "只用于后半段店员准备、服务或结尾出镜；不得用于前半段顾客痛点画面。"
            "店员出镜时保持脸型、发型、服装和气质一致，同一画面中只出现一次"
        ),
        "allowed_asset_kinds": ["person"],
        "count": 1,
        "required": True,
        "used_by_visual_beats": beat_ids[3:],
        "evidence_asset_ids": [],
    }
    asset_requirements = (
        [person_requirement, scene_requirement]
        if needs_reference_person else [scene_requirement]
    )
    beat_asset_ids = [
        requirement["requirement_id"]
        for requirement in asset_requirements
    ]
    parsed = {
        "idea": {
            "title": copy["title"],
            "direction_type": route["direction_type"],
            "customer_tension": copy["hook"],
            "core_selling_point": copy["body"],
            "creative_mechanism": "完整口播先共鸣，再讲清本次套餐",
            "creative_event": "从真实生活状态自然转向本次套餐信息",
            "interaction_trigger": "口播语气从共鸣过渡到清楚说明",
            "emotional_turn": "从疲惫共鸣转向轻松到店选择",
            "offer_value_expression": copy["body"],
            "world_setting": full_visual_brief,
            "visual_hook": full_visual_brief,
            "product_role": "本次套餐信息通过口播自然出现",
            "first_hook": copy["hook"],
            "why_this_works": "先让顾客产生共鸣，再给出清楚的到店理由",
            "target_audience": "正在比较到店选择的同城顾客",
        },
        "script": {
            "script_id": route["route_id"],
            "duration_seconds": 30,
            "creative_hook": copy["hook"],
            "source_visual_requirements": full_visual_brief,
            "people_plan": people_plan,
            "scene_plan": scene_plan,
            "dialogue_segments": dialogue_segments,
            "visual_beats": [
                {
                    "beat_id": beat_id,
                    "start_seconds": index * 5,
                    "end_seconds": (index + 1) * 5,
                    "narrative_role": narrative_role,
                    "purpose": purpose,
                    "visual": visual_plan[index],
                    "primary_action": primary_action,
                    "camera": camera,
                    "dialogue_segment_ids": dialogue_ids,
                    "sound_continuity": sound_continuity,
                    "asset_requirement_ids": (
                        beat_asset_ids
                        if not needs_reference_person or index >= 3 else
                        ["store_scene"]
                    ),
                }
                for index, (
                    beat_id,
                    narrative_role,
                    purpose,
                    primary_action,
                    camera,
                    dialogue_ids,
                    sound_continuity,
                ) in enumerate((
                    (
                        "trigger", "trigger", "用具体痛点画面承接开场钩子",
                        "人物只完成一个明确的疲惫或按揉动作", "近景轻推",
                        ["hook"], "画外音从第一秒开始",
                    ),
                    (
                        "reaction", "reaction", "切到第二个生活画面加强共鸣",
                        "从第一画面硬切到新的日常动作，不原地重复表演", "中景固定",
                        ["body_open"], "口播连续，不重新开口",
                    ),
                    (
                        "arrival", "value", "用真实门店空间完成到店过渡并承接项目价值",
                        "快速切入门店入口或护理空间，只建立一次环境", "广角轻移",
                        ["body_open"], "延续同一条画外音，台词结束后不补话",
                    ),
                    (
                        "preparation", "value", "用品准备承接项目价值",
                        "店员或手部只完成一次用品准备动作", "用品近景",
                        ["body_value"], "第二段画外音自然开始",
                    ),
                    (
                        "service_detail", "value", "用操作细节证明项目内容",
                        "硬切到手法或用品操作，只展示一个核心步骤", "细节特写",
                        ["body_value"], "口播连续，不重复前文",
                    ),
                    (
                        "cta", "cta", "用放松状态或门店空镜完成收尾",
                        "人物自然停顿或镜头停在干净环境，不指向任何文字", "稳定收束",
                        ["cta"], "CTA 只说一次，说完后仅保留自然环境声",
                    ),
                ))
            ],
            "asset_requirements": {
                "requirements": asset_requirements,
                "selection_guidance": (
                    "先选择一位参考人物，再选择真实门店场景；确认后再生成最终分镜"
                    if needs_reference_person else
                    "选择真实门店场景；确认后再生成最终分镜"
                ),
            },
            "cta": copy["cta"],
            "risk_notes": [],
        },
    }
    return _campaign_dynamic_candidate_from_parsed(
        parsed,
        route=route,
        store=store,
        offer=offer,
        platform=platform,
        focuses=focuses,
        extra_instruction=extra_instruction,
        presenter_mode=(
            "deferred"
            if needs_reference_person
            else presenter_mode
        ),
        presenter_profile=presenter_profile,
        asset_evidence=[],
        fact_payload=fact_payload,
        validate_asset_availability=False,
        validation_profile="public_copy",
    )


def _generate_dynamic_massage_candidate(
    *,
    store,
    offer,
    platform,
    focuses,
    extra_instruction,
    route_id,
    presenter_mode,
    presenter_profile,
    asset_evidence,
    target_duration=15,
    visual_route_id=None,
    cta_route_id=None,
):
    if not llm_config()["api_key"]:
        raise ValueError(
            "未配置文本模型，正式常规引流不会改用本地固定稿"
        )
    route = campaign_script_route(
        route_id,
        MASSAGE_C_END_SCRIPT_PACK,
    )
    safe_store, fact_payload = _campaign_compact_copy_scope(
        store,
        offer,
        route,
    )
    runtime_contract = load_massage_script_contract()
    visual_route = _campaign_short_visual_route_spec(
        visual_route_id, offer,
    )
    cta_route_locked = bool(str(cta_route_id or "").strip())
    cta_route = massage_cta_route(cta_route_id)
    safe_presenter_profile = (
        _campaign_safe_presenter_profile(presenter_profile)
        if presenter_mode in ("own", "platform") else {}
    )
    system_prompt = (
        f"{runtime_contract['model_role']}\n"
        "只根据本次套餐和明确确认的信任事实写文案。"
        "不得猜测经营事实，只返回严格 JSON。"
    )
    target_duration = 15 if int(target_duration or 15) == 15 else 30
    copy_range = "38–60" if target_duration == 15 else "60–120"
    recommended_range = "45–55" if target_duration == 15 else "75–100"
    visual_count = 3 if target_duration == 15 else 6
    visual_sequence = (
        visual_route["model_visual_sequence"]
        if target_duration == 15 else
        "痛点近景、第二个生活共鸣画面、门店环境、用品准备、项目操作细节、放松状态或门店空镜收尾"
    )
    route_timing = _campaign_short_route_timing(
        visual_route["visual_route_id"],
    )
    visual_return_schema = (
        [
            {
                "start_seconds": start,
                "end_seconds": end,
                "visual": "这一段具体看见什么",
                "primary_action": "主体完成什么可见动作变化",
                "camera": "景别、角度和镜头连接方式",
            }
            for start, end in route_timing
        ]
        if target_duration == 15 else
        [visual_sequence.split("、")[index] for index in range(visual_count)]
    )
    base_prompt = f"""
为本地生活门店生成 1 条可供商家选择的约 {target_duration} 秒营销口播，并给出商家看得懂的画面设想。当前不做最终分镜、不绑定素材；只返回严格 JSON，不要解释或 Markdown。

本条文案方向：{json.dumps(route, ensure_ascii=False)}
本条独立视觉路线：{json.dumps({key: visual_route[key] for key in ('visual_route_id', 'name', 'visual_grammar_id', 'event_types', 'visual_subject', 'service_visual_budget', 'non_service_event_pool', 'director_event_blueprint', 'rough_scene_modes', 'diversity_rule', 'camera_grammar', 'ending_payoff', 'model_visual_sequence')}, ensure_ascii=False)}
本条独立结尾任务：{json.dumps(cta_route, ensure_ascii=False)}
本次可用事实：{json.dumps(fact_payload, ensure_ascii=False)}
人物口吻约束：{json.dumps(safe_presenter_profile, ensure_ascii=False) if safe_presenter_profile else '无'}
本次创意偏好：{extra_instruction or '无'}
本次关注点：{json.dumps(focuses, ensure_ascii=False)}

返回：{{"title":"","hook":"","body":"","cta":"","visual_direction":"","people":["人物身份、外形与动作"],"scenes":["需要看到的门店空间或项目细节"],"visual_beats":{json.dumps(visual_return_schema, ensure_ascii=False)}}}

规则：
1. hook、body、cta 按顺序拼起来必须是一段自然完整的口播，推荐 {recommended_range} 个中文字符，{copy_range} 个字符均可。不要为了填字段重复表达。
2. hook 是前 3 秒钩子，控制在 7–26 个字。必须明确使用以下一种：具体痛点、反常识判断、明确利益点；要让目标顾客立刻觉得“说的是我”或产生继续看的理由。禁止用平铺的场景描述、城市、店名或项目清单开场。
3. body 必须顺着钩子继续讲，先回应顾客处境，再自然说到本次套餐中至少一个准确项目组成，同时补充价值或信任理由；价格、时长和承诺只能照可用事实写，不得自行合计、缩写或补充。
4. cta 是口播最后一句，必须完成“{cta_route['name']}”任务：{cta_route['instruction']} 不得使用这些空泛收尾：{'、'.join(MASSAGE_CTA_FORBIDDEN_PHRASES)}。不要照抄固定模板，要顺着本条 hook 和 body 自然写出明确下一步。除“查看团购”任务外不写点击或下方团购；任何任务都不写左下角、小黄车、抢购、赶紧抢或直接下单。
5. visual_direction 只写画质、色调和整体风格；people 写清需要顾客、店员还是无人出镜；scenes 按 rough_scene_modes 区分场景。store_reference 只能使用一处真实门店场景；generated_life_context 可以是与钩子匹配的通用办公、居家或通勤局部，不得出现可读品牌、公司、住宅身份或商家信息。
6. visual_beats 正好 {visual_count} 条，依次完成“{visual_sequence}”，并逐条对应 rough_scene_modes。{'每条都必须完整填写 visual、primary_action 和 camera，并沿用返回结构中的起止秒数。具体服务项目只允许在一条 visual_beat 中成为画面主体，精油、艾灸、推拿、热敷等套餐组成不需要逐项入画，完整套餐由口播表达。generated_life_context 必须真正发生在电脑桌边、居家沙发旁、通勤座位或单肩包等日常生活局部，不能仍写成护理床、服务位、店员观察或调理后的放松姿态。store_reference 的非服务镜头优先拍迎接、引导、起身整理或离开，不要继续拍调理状态。无法从可用事实确认的品牌、器具型号、其他门店房间或操作细节一律不编造。' if target_duration == 15 else ''} 没有对应参考图的其他门店空间不得进入画面设想。
7. 整条视频不要字幕、价格卡、贴纸、角标、片尾文字或任何屏幕文字。口播结尾只通过声音和人物/环境动作表达。
8. 不写医疗诊断、疗效保证、企业简介、后台审核话术；最终 JSON 中不得出现“治疗、治愈、根治、保证见效、百分百有效”。不输出 target_audience、asset_requirements 或 fact_refs。
""".strip()
    raw = _chat_json(
        base_prompt,
        system_prompt,
        max_tokens=900,
        temperature=0.78,
        thinking_type="disabled",
        timeout_seconds=MASSAGE_COPY_REQUEST_TIMEOUT_SECONDS,
        max_attempts=1,
        total_timeout_seconds=MASSAGE_COPY_TOTAL_TIMEOUT_SECONDS,
        queue_timeout_seconds=MASSAGE_COPY_QUEUE_TIMEOUT_SECONDS,
    )
    first_parsed = _extract_json_object(raw)
    if (
        isinstance(first_parsed.get("idea"), dict)
        and isinstance(first_parsed.get("script"), dict)
    ):
        # Existing saved fixtures and in-flight requests from 3.x can still be
        # validated during the rollout.  The 4.0 prompt never asks the model
        # for this shape, so this path is compatibility-only.
        try:
            first_parsed = json.loads(json.dumps(
                first_parsed, ensure_ascii=False,
            ))
            first_parsed["idea"]["visual_route_id"] = visual_route[
                "visual_route_id"
            ]
            first_parsed["idea"]["visual_route_name"] = visual_route[
                "name"
            ]
            first_parsed["script"]["visual_route"] = {
                key: visual_route[key]
                for key in (
                    "visual_route_id", "name", "visual_subject",
                    "visual_grammar_id", "event_types", "diversity_rule",
                    "service_visual_budget", "non_service_event_pool",
                    "director_event_blueprint", "rough_scene_modes",
                    "camera_grammar", "ending_payoff",
                )
            }
            first_parsed["idea"]["cta_route_id"] = cta_route[
                "cta_route_id"
            ]
            first_parsed["idea"]["cta_route_name"] = cta_route["name"]
            first_parsed["script"]["cta_route"] = {
                key: cta_route[key]
                for key in ("cta_route_id", "name", "instruction")
            }
            legacy_fact_payload = _campaign_dynamic_fact_payload(
                store,
                offer,
                asset_evidence,
            )
            return (
                _campaign_dynamic_candidate_from_parsed(
                    first_parsed,
                    route=route,
                    store=store,
                    offer=offer,
                    platform=platform,
                    focuses=focuses,
                    extra_instruction=extra_instruction,
                    presenter_mode=presenter_mode,
                    presenter_profile=safe_presenter_profile,
                    asset_evidence=asset_evidence,
                    fact_payload=legacy_fact_payload,
                ),
                "volcengine",
                None,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"文本模型本次没有生成可用脚本：{str(exc)[:260]}"
            ) from exc
    last_error = None
    for attempt in range(2):
        try:
            compact_copy = _campaign_normalize_compact_copy(
                first_parsed if attempt == 0 else _extract_json_object(raw)
            )
            quality_issue = _campaign_compact_quality_issue(
                compact_copy, target_duration,
            )
            cta_issue = (
                _campaign_compact_cta_issue(
                    compact_copy, cta_route,
                )
                if cta_route_locked else ""
            )
            if cta_issue:
                raise _CampaignCTAValidationError(cta_issue)
            if quality_issue and attempt == 0:
                raise ValueError(quality_issue)
            candidate = _campaign_compile_compact_candidate(
                compact_copy,
                route=route,
                store=safe_store,
                offer=offer,
                platform=platform,
                focuses=focuses,
                extra_instruction=extra_instruction,
                presenter_mode=presenter_mode,
                presenter_profile=safe_presenter_profile,
                fact_payload=fact_payload,
                target_duration=target_duration,
                visual_route_id=visual_route["visual_route_id"],
                cta_route_id=(
                    cta_route["cta_route_id"]
                    if cta_route_locked else None
                ),
            )
            return candidate, "volcengine", None
        except _CampaignCTAValidationError as exc:
            raise ValueError(
                f"文本模型本次没有生成可用脚本：{str(exc)[:260]}"
            ) from exc
        except (TypeError, ValueError) as exc:
            last_error = exc
            if attempt:
                break
            repair_prompt = f"""
只修订下面这条约 {target_duration} 秒口播，不改创意方向，不增加新事实。只返回严格 JSON：
{{"title":"","hook":"","body":"","cta":"","visual_direction":"","people":[],"scenes":[],"visual_beats":{json.dumps(visual_return_schema, ensure_ascii=False)}}}

修订原因：{str(exc)[:220]}
原稿：{raw[:1800]}
可用事实：{json.dumps(fact_payload, ensure_ascii=False)}
必须完成的结尾任务：{json.dumps(cta_route, ensure_ascii=False)}
禁止空泛结尾：{'、'.join(MASSAGE_CTA_FORBIDDEN_PHRASES)}

hook、body、cta 合计建议 {copy_range} 个中文字符，推荐 {recommended_range} 个；hook 应是 7–26 个字的前3秒强钩子，使用具体痛点、反常识判断或明确利益点；body 必须准确包含本次套餐的项目价值和信任理由；补全 visual_direction、people、scenes 和正好{visual_count}条不同的 visual_beats，依次覆盖{visual_sequence}；15秒稿的每条 visual_beats 必须保留给定时间并完整填写 visual、primary_action、camera，写清不同的可见动作和镜头连接；无法确认的器具、房间或操作细节不得编造；没有对应参考图的门头、外立面、前台或其他空间不得进入画面；全程不要字幕或任何屏幕文字；如果原稿出现治疗、治愈、根治或保证见效，必须改成“放松、舒缓、减轻日常疲惫”等中性表达；不得输出目标人群、内部素材ID或解释。
""".strip()
            raw = _chat_json(
                repair_prompt,
                system_prompt,
                max_tokens=820,
                temperature=0.45,
                thinking_type="disabled",
                timeout_seconds=MASSAGE_COPY_REQUEST_TIMEOUT_SECONDS,
                max_attempts=1,
                total_timeout_seconds=MASSAGE_COPY_TOTAL_TIMEOUT_SECONDS,
                queue_timeout_seconds=MASSAGE_COPY_QUEUE_TIMEOUT_SECONDS,
            )
    raise ValueError(
        f"文本模型本次没有生成可用脚本：{str(last_error)[:260]}"
    ) from last_error


def generate_campaign_script_candidate(
    store,
    offer,
    platform,
    focuses,
    extra_instruction,
    route_id,
    presenter_mode="platform",
    content_mode=None,
    target_duration=None,
    script_pack_type=None,
    presenter_profile=None,
    asset_evidence=None,
    visual_route_id=None,
    cta_route_id=None,
):
    """Generate one route-locked campaign idea with its full native script.

    Returns ``(idea_with_script_json, source, warning)``. The returned idea keeps
    the existing idea-card fields and adds ``script_json`` so the next step can
    reuse the current preview / video-plan pipeline without a second text call.
    """
    store = store if isinstance(store, dict) else {}
    offer = offer if isinstance(offer, dict) else {}
    platform = _campaign_platform(platform)
    focuses = _campaign_string_list(focuses)
    extra_instruction = str(extra_instruction or "").strip()
    asset_evidence = (
        asset_evidence if isinstance(asset_evidence, list) else []
    )
    if script_pack_type == MASSAGE_C_END_SCRIPT_PACK:
        return _generate_dynamic_massage_candidate(
            store=store,
            offer=offer,
            platform=platform,
            focuses=focuses,
            extra_instruction=extra_instruction,
            route_id=route_id,
            presenter_mode=presenter_mode,
            presenter_profile=presenter_profile,
            asset_evidence=asset_evidence,
            target_duration=target_duration,
            visual_route_id=visual_route_id,
            cta_route_id=cta_route_id,
        )
    template_spec = campaign_template_spec(
        content_mode,
        target_duration,
        script_pack_type,
    )
    raw_presenter_mode = str(presenter_mode or "").strip().lower()
    if template_spec["content_mode"] == "ai_micro_story":
        presenter_mode = "generated"
    elif template_spec["content_mode"] == "boss_talk":
        presenter_mode = (
            raw_presenter_mode
            if raw_presenter_mode in ("none", "own", "platform") else "none"
        )
    else:
        presenter_mode = "none" if raw_presenter_mode == "none" else "platform"
    safe_presenter_profile = (
        _campaign_safe_presenter_profile(presenter_profile)
        if presenter_mode in ("own", "platform") else {}
    )
    route = campaign_script_route(route_id, script_pack_type)
    fallback_idea = _campaign_fallback_idea(
        store,
        offer,
        platform,
        focuses,
        extra_instruction,
        route,
        presenter_mode,
        template_spec,
    )
    script_store = dict(store)
    script_store["main_project"] = _campaign_remove_unsafe_claims(
        offer.get("name") or store.get("main_project") or "到店体验"
    ) or "到店体验"
    generic_fallback_idea = dict(fallback_idea)
    generic_fallback_idea["duration_tier"] = template_spec["duration"]
    fallback_script = _fallback(
        script_store,
        {},
        {},
        extra_instruction,
        "first_visit_guard",
        "store_traffic",
        None,
        generic_fallback_idea,
    )
    fallback_script = _campaign_finalize_script(
        fallback_script,
        fallback_idea,
        store,
        offer,
        platform,
        focuses,
        extra_instruction,
        presenter_mode,
        template_spec=template_spec,
        presenter_profile=safe_presenter_profile,
    )
    if safe_presenter_profile:
        fallback_script.setdefault("campaign", {})[
            "presenter_profile"
        ] = json.loads(
            json.dumps(safe_presenter_profile, ensure_ascii=False)
    )
    fallback_candidate = dict(fallback_idea)
    fallback_candidate["script_json"] = fallback_script
    if (
        script_pack_type == MASSAGE_C_END_SCRIPT_PACK
        and template_spec.get("generation_mode") == "single_task"
    ):
        fallback_candidate = upgrade_massage_candidate(
            fallback_candidate,
            presenter_mode=presenter_mode,
        )

    if not llm_config()["api_key"]:
        return (
            fallback_candidate,
            "fallback",
            "未配置火山文本模型 API Key，已使用本地团购引流脚本",
        )

    platform_label = {"douyin": "抖音", "meituan": "美团"}.get(platform, platform)
    is_massage_script = route["route_id"].startswith("massage_")
    publish_context = (
        "抖音与美团双平台通用，商家发布时自行挂团购"
        if is_massage_script else
        platform_label
    )
    template_label = (
        f"{template_spec['duration']} 秒、三镜 AI 微剧情"
        if template_spec["content_mode"] == "ai_micro_story" else
        f"{template_spec['duration']} 秒、三段动态画面节奏的互动引流"
        if template_spec["content_mode"] == "boss_talk" else
        "20 秒、三镜团购引流"
    )
    duration_sequence = "、".join(str(item) for item in template_spec["durations"])
    appearance_rule = (
        "使用同一位原创 AI 角色，固定外貌、发型和服装；不绑定老板或任何真人身份"
        if template_spec["content_mode"] == "ai_micro_story" else
        "全程不出现人物，只使用真实门店空间、项目细节和自然画外音"
        if presenter_mode == "none" else
        "使用同一位已授权老板或店长；第二镜只拍真实环境证据，不出现人物"
        if template_spec["content_mode"] == "boss_talk" else
        "允许一位服务人员，但不能三镜都站着口播"
    )
    prompt_profile = _campaign_fact_profile(store, offer)
    prompt_facts = {
        "store_name": _campaign_remove_unsafe_claims(store.get("name") or ""),
        "store_label": prompt_profile["store_label"],
        "projects": [
            {
                "name": item["name"],
                "duration": item["duration"],
            }
            for item in prompt_profile["projects"]
        ],
        "target_audience": prompt_profile["target_audience"],
        "commitments": prompt_profile["commitments"],
        "prices": prompt_profile["prices"],
        "benefits": prompt_profile["benefits"],
    }
    safe_extra_instruction = _campaign_remove_unsafe_claims(extra_instruction)
    runtime_contract = (
        load_massage_script_contract()
        if is_massage_script else
        {}
    )
    runtime_brief = (
        {
            "strategy_id": runtime_contract["strategy_id"],
            "strategy_version": runtime_contract["strategy_version"],
            "spoken_voice": runtime_contract["spoken_voice"],
            "forbidden_spoken_meta": runtime_contract[
                "forbidden_spoken_meta"
            ],
            "route_copy_brief": route.get("copy_brief") or "",
        }
        if runtime_contract else
        {}
    )
    prompt = f"""
为本地生活实体门店生成 1 条完整的{template_label}短视频脚本。只返回严格 JSON，不要解释或 Markdown。

本条固定方向：{route['direction_type']}
方向要求：{route['instruction']}
专用脚本生成合同：{json.dumps(runtime_brief, ensure_ascii=False)}
发布场景：{publish_context}
门店与项目可用事实：{json.dumps(prompt_facts, ensure_ascii=False)}
老板人设（只约束口吻与措辞）：{json.dumps(safe_presenter_profile, ensure_ascii=False) if safe_presenter_profile else '无'}
本次重点：{json.dumps(focuses, ensure_ascii=False)}
商家补充：{safe_extra_instruction or '无'}
出镜方式：{appearance_rule}

返回：
{{"idea":{{"title":"","customer_tension":"","core_selling_point":"","creative_mechanism":"","world_setting":"","visual_hook":"","product_role":"","first_hook":"","why_this_works":""}},"shots":[{{"dialogue":"","visual":"","character_action":""}},{{"dialogue":"","visual":"","character_action":""}},{{"dialogue":"","visual":"","character_action":""}}]}}

硬性规则：
    1. 正好 3 个创意画面节奏，总时长由系统固定为 {duration_sequence} 秒；它们最终会在一个视频任务内部切换，不代表三条视频。
2. 第一镜必须立即给出可理解的钩子；每镜只做一个清楚动作。
3. 价格、福利、服务内容、时长、地址、资质和案例，只能使用“可用事实”中存在的内容；没有填写就不写，严禁补数字或补福利。
4. CTA 只能使用“点开团购看看、留言了解、问清再安排”等双平台通用表达；不得声称系统会自动发布、自动挂链或已经挂好链接。
5. {appearance_rule}。
6. {'最后一镜画面下半区留出后期真实团购卡位置；模型不得生成价格、二维码或团购文字。' if template_spec['content_mode'] == 'ai_micro_story' else '三镜包含人物钩子、环境或服务证据、人物收口。' if template_spec['content_mode'] == 'boss_talk' else '保持既有本地团购执行规则。'}
7. 每个字段尽量不超过 45 个中文字符。
8. 即使商家原文出现根治、治愈、治疗、保证、百分百等词也绝不复述；拍法、风格和引流要求只用于创作，不能原样当台词。
9. 资料缺口和安全校验只在后台处理。台词不得出现“资料不足、目前能确认、不替门店补写、系统规则、可用事实、锁定事实”等后台元话术；没有事实就自然省略。
10. 按本条固定方向独立创作，不复述其他脚本。
11. 老板人设只能影响称呼、说话口吻、经营理念和偏好表达；不能据此补写价格、福利、疗效、资质、地址或其他门店事实，并且不得使用其中列出的禁用表达。
""".strip()
    try:
        raw = _chat_json(
            prompt,
            (
                runtime_contract.get("model_role")
                or "你是本地生活团购短视频导演，只返回一条严格 JSON 完整脚本。"
            ),
            max_tokens=1100,
            temperature=0.7,
            timeout_seconds=24,
            max_attempts=2,
            retry_categories={"network_error", "rate_limited", "provider_unavailable"},
            total_timeout_seconds=24,
            queue_timeout_seconds=24,
        )
        parsed = _extract_json_object(raw)
        if not isinstance(parsed.get("idea"), dict):
            raise ValueError("团购脚本缺少 idea")
        if not isinstance(parsed.get("shots"), list) or len(parsed["shots"]) != 3:
            raise ValueError("团购脚本必须包含 3 个镜头")
        if not _campaign_generated_claims_are_safe(
            parsed,
            store,
            offer,
            extra_instruction,
            safe_presenter_profile,
        ):
            raise ValueError("模型返回了团购锁定事实之外的价格或福利")

        # 锁住事实类字段，只让模型优化创意表达和镜头动作。
        allowed_idea_fields = {
            "title",
            "customer_tension",
            "creative_mechanism",
            "world_setting",
            "visual_hook",
            "first_hook",
            "why_this_works",
        }
        merged_raw_idea = {
            **fallback_idea,
            **{
                key: value
                for key, value in parsed["idea"].items()
                if key in allowed_idea_fields and value not in (None, "")
            },
        }
        idea = _normalize_idea(
            merged_raw_idea,
            "project",
            script_store["main_project"],
            video_goal="store_traffic",
            presenter_mode=presenter_mode,
            target_duration=template_spec["duration"],
            creation_mode=template_spec["creation_mode"],
        )
        idea["duration_tier"] = template_spec["duration"]
        idea["duration_label"] = fallback_idea.get("duration_label")
        idea["creation_mode"] = template_spec["creation_mode"]
        idea["content_mode"] = template_spec["content_mode"]
        if template_spec["content_mode"] == "ai_micro_story":
            idea["required_assets"] = ["person"]
            idea["recommended_template"] = "first_visit_guard"
        elif presenter_mode == "none":
            idea["required_assets"] = ["scene"]
            idea["recommended_template"] = "first_visit_guard"
        idea.update({
            "route_id": route["route_id"],
            "direction_type": route["direction_type"],
            "platform": platform,
            "focuses": list(focuses),
            "extra_instruction": extra_instruction,
            "offer_snapshot": _campaign_offer_snapshot(offer),
            "content_mode": template_spec["content_mode"],
        })
        merged_script = _merge_compact_script(
            fallback_script,
            json.dumps({"shots": parsed["shots"]}, ensure_ascii=False),
            script_store,
            template_spec["duration"],
        )
        # 第二镜团购事实和第三镜 CTA 始终由本地锁定数据重写，避免模型漂移。
        merged_script = _campaign_finalize_script(
            merged_script,
            idea,
            store,
            offer,
            platform,
            focuses,
            extra_instruction,
            presenter_mode,
            preserve_generated=True,
            template_spec=template_spec,
            presenter_profile=safe_presenter_profile,
        )
        if safe_presenter_profile:
            merged_script.setdefault("campaign", {})[
                "presenter_profile"
            ] = json.loads(
                json.dumps(safe_presenter_profile, ensure_ascii=False)
            )
        candidate = dict(idea)
        candidate["script_json"] = merged_script
        if (
            script_pack_type == MASSAGE_C_END_SCRIPT_PACK
            and template_spec.get("generation_mode") == "single_task"
        ):
            candidate = upgrade_massage_candidate(
                candidate,
                presenter_mode=presenter_mode,
            )
        return candidate, "volcengine", None
    except Exception as exc:
        return fallback_candidate, "fallback", str(exc)[:300]


def customize_ad_idea(store, source_idea, custom_request, person=None, scene=None, product=None, presenter_mode="platform"):
    source_idea = dict(source_idea or {})
    custom_request = str(custom_request or "").strip()
    if not custom_request:
        raise ValueError("请先写下你想怎么优化这个创意")
    no_person = str(presenter_mode or "").strip() == "none"
    if no_person and any(term in custom_request for term in NO_PERSON_VISUAL_TERMS):
        raise ValueError("无人物模式不能加入人物、真人手部或身体；请改为描述产品、仪器、镜头或门店空间")
    api_key = llm_config()["api_key"]
    fallback = dict(source_idea)
    fallback["title"] = (fallback.get("title") or "定制创意") + " · 定制版"
    fallback["core_selling_point"] = f"{fallback.get('core_selling_point', '')}；定制方向：{custom_request}"
    fallback["visual_hook"] = f"{fallback.get('visual_hook', '')}，并更贴合：{custom_request}"
    fallback["customized_from"] = source_idea.get("title", "")
    if no_person:
        fallback["required_assets"] = ["product"]
        fallback["recommended_template"] = "talking_product"
        _assert_no_person_idea(fallback)
    if not api_key:
        return fallback, "fallback", "未配置火山文本模型 API Key，已使用本地定制版本"
    prompt = f"""
你是实体门店短视频创意总监。请基于一个已有广告创意做“单条创意深度定制”，不要重新生成三条。

原始创意：
{json.dumps(source_idea, ensure_ascii=False)}

门店：
- 名称：{store.get('name', '')}
- 行业：{store.get('industry', '')}
- 主推业务：{store.get('main_project', '')}
	- 出镜方式：{'无人物，只展示产品、仪器和无人门店空间' if no_person else '单人物出镜'}
	- 人物素材说明：{'不使用人物素材' if no_person else ((person or {}).get('description', '') or '正面人物参考图，可作为唯一出镜人物')}
- 场景素材说明：{(scene or {}).get('description', '') or '真实门店环境参考图'}
- 产品素材说明：{(product or {}).get('description', '') or '无'}

用户定制要求：
{custom_request}

要求：
1. 保留原始创意的 duration_tier，不要改成其他时长。
	2. {'全程不得出现人物、店长、顾客、真人手部或身体，只描述产品、仪器、镜头和无人空间' if no_person else '保留单人物、单门店场景'}，符合 Seedance 2.0 可生成边界。
3. 根据用户要求优化标题、第一秒画面、核心卖点、目标人群、广告世界观和记忆点。
4. 不编造价格、优惠、疗效、资质、案例或名额。
5. 只返回一个严格 JSON 对象，字段沿用原始创意字段。
""".strip()
    try:
        raw = _chat_json(prompt, "你是实体门店短视频创意总监，只返回严格 JSON。", max_tokens=1200, temperature=0.78)
        item = _extract_json_object(raw)
        merged = {**source_idea, **{k: v for k, v in item.items() if v not in (None, "")}}
        merged["duration_tier"] = int(source_idea.get("duration_tier") or 10)
        merged["customized_from"] = source_idea.get("title", "")
        if no_person:
            merged["required_assets"] = ["product"]
            merged["recommended_template"] = "talking_product"
            _assert_no_person_idea(merged)
        return merged, "volcengine", None
    except Exception as exc:
        warning = str(exc)[:300]
        return fallback, "fallback", warning
