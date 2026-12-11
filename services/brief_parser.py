"""Deterministic V0.3 request parsing for the one-click creation flow.

P0 deliberately keeps parsing local and predictable.  The raw instruction is
always retained by ``creation_runs``; this module only derives routing hints
and never rewrites locked store or offer facts.
"""

from __future__ import annotations

import json
import re


CONTENT_MODES = {"boss_talk", "ai_micro_story"}
PLATFORMS = {"douyin", "meituan"}

_STORY_SIGNALS = (
    "剧情", "有梗", "反差", "搞笑", "地铁", "热点", "对话", "小剧场",
    "故事", "创意演绎",
)
_BOSS_SIGNALS = (
    "老板", "店长", "承诺", "讲清", "专业", "信任", "不推销", "实在",
    "真人", "口播",
)
_TRUST_SIGNALS = {
    "不推销": "不强行推销",
    "无推销": "不强行推销",
    "隐形消费": "无隐形消费",
    "加价": "不临时加价",
    "卫生": "环境与用品卫生",
    "干净": "门店干净",
    "正规": "门店正规",
}
_TONE_SIGNALS = {
    "实在": "实在自然",
    "真诚": "真诚自然",
    "温柔": "温和耐心",
    "温和": "温和耐心",
    "专业": "专业克制",
    "搞笑": "轻松有梗",
    "有梗": "轻松有梗",
}


class BriefParseError(ValueError):
    """Raised when a user request cannot safely enter the creation flow."""


def _dedupe(values):
    result = []
    for value in values:
        value = str(value or "").strip()
        if value and value not in result:
            result.append(value)
    return result


def _requested_duration(text):
    match = re.search(r"(?<!\d)(10|12|15|20|25|30)\s*秒", text)
    return int(match.group(1)) if match else None


def parse_creation_brief(
    raw_instruction,
    *,
    platform,
    offer,
    store,
    presenter_profile=None,
    requested_content_mode=None,
):
    """Parse one merchant sentence without changing any locked business fact."""
    text = str(raw_instruction or "").strip()
    if not text:
        text = "围绕本次团购生成一条真实、自然的同城引流视频"
    if len(text) > 500:
        raise BriefParseError("一句话需求不能超过 500 个字")

    platform = str(platform or "").strip().lower()
    if platform not in PLATFORMS:
        raise BriefParseError("发布平台只能选择抖音或美团")

    requested_content_mode = str(requested_content_mode or "").strip().lower()
    if requested_content_mode and requested_content_mode not in CONTENT_MODES:
        raise BriefParseError("视频类型只能选择老板口播或 AI 微剧情")

    story_hits = [word for word in _STORY_SIGNALS if word in text]
    boss_hits = [word for word in _BOSS_SIGNALS if word in text]
    if requested_content_mode:
        content_mode = requested_content_mode
    elif story_hits and not ("不要剧情" in text or "不做剧情" in text):
        content_mode = "ai_micro_story"
    else:
        content_mode = "boss_talk"

    no_presenter_requested = (
        "不要老板" in text
        or "老板不出镜" in text
        or "不露脸" in text
    )
    if no_presenter_requested:
        content_mode = "boss_talk"
    if "不要剧情" in text or "不做剧情" in text:
        content_mode = "boss_talk"

    target_audience = ""
    for candidate in (
        *(store.get("target_customers") or []),
        *(offer.get("target_customers") or []),
    ):
        if candidate and str(candidate) in text:
            target_audience = str(candidate)
            break
    if not target_audience:
        nearby = re.search(
            r"(?:吸引|针对|给)([^，。；]{2,24}?)(?:的|来|做|看|用户|顾客)",
            text,
        )
        target_audience = (
            nearby.group(1).strip()
            if nearby else
            str((offer.get("target_customers") or store.get("target_customers") or ["同城顾客"])[0])
        )

    trust_focus = _dedupe(
        label for signal, label in _TRUST_SIGNALS.items() if signal in text
    )
    tone = next(
        (label for signal, label in _TONE_SIGNALS.items() if signal in text),
        str((presenter_profile or {}).get("speaking_tone") or "真诚、自然、接地气"),
    )
    requested_duration = _requested_duration(text)
    if content_mode == "ai_micro_story":
        # Seedance currently accepts 4–15 seconds per generated shot.  A
        # three-shot story therefore cannot be shorter than 12 seconds.
        execution_duration = 15 if requested_duration == 15 else 12
    else:
        execution_duration = 15

    must_include = _dedupe([
        offer.get("name"),
        *(trust_focus or []),
        *(
            [offer.get("default_cta") or store.get("default_cta")]
            if (offer.get("default_cta") or store.get("default_cta"))
            else []
        ),
    ])
    must_avoid = _dedupe([
        *(store.get("forbidden_claims") or []),
        *((presenter_profile or {}).get("forbidden_phrases") or []),
    ])
    ambiguities = []
    if content_mode == "boss_talk" and not presenter_profile:
        ambiguities.append("尚未配置已授权老板人物；脚本先按真实门店画面配画外音生成")
    if requested_duration and requested_duration != execution_duration:
        if content_mode == "ai_micro_story" and requested_duration == 10:
            ambiguities.append("三镜视频每镜至少 4 秒，10 秒需求已安全调整为 12 秒")
        else:
            ambiguities.append(
                f"{content_mode} 原生模板按 {execution_duration} 秒执行"
            )

    return {
        "platform": platform,
        "offer_ids": [offer.get("id")],
        "primary_offer_id": offer.get("id"),
        "objective": "c_end_group_buy_conversion",
        "target_audience": target_audience,
        "primary_message": str(offer.get("name") or store.get("main_project") or "").strip(),
        "trust_focus": trust_focus,
        "tone": tone,
        "requested_template": content_mode,
        "content_mode": content_mode,
        "presenter_mode_hint": "none" if no_presenter_requested or not presenter_profile else None,
        "requested_duration": requested_duration,
        "execution_duration": execution_duration,
        "creative_reference": "、".join(story_hits or boss_hits),
        "must_include": must_include,
        "must_avoid": must_avoid,
        "cta_intent": str(
            offer.get("default_cta")
            or store.get("default_cta")
            or ("点击视频下方团购链接看详情" if platform == "douyin" else "进入团购页查看并预约")
        ).strip(),
        "ambiguities": ambiguities,
    }


def locked_facts_snapshot(
    store,
    offer,
    platform,
    presenter_profile=None,
    presenter_snapshot=None,
):
    """Return the immutable facts all later script and overlay stages may use."""
    return {
        "store": {
            key: store.get(key)
            for key in (
                "id", "name", "industry", "city", "business_district", "address",
                "main_project", "store_features", "professional_strengths",
                "environment_strengths", "target_customers", "default_cta",
                "forbidden_claims", "description", "source_text",
                "natural_language_intro", "fact_source", "information_items",
            )
        },
        "offer": {
            key: offer.get(key)
            for key in (
                "id", "version", "name", "platforms", "original_price",
                "deal_price", "service_items", "service_duration",
                "confirmed_total_duration", "components",
                "components_confirmed", "benefits",
                "target_customers", "selling_points", "usage_limits",
                "validity_text", "default_cta", "source_text", "fact_source",
            )
        },
        "platform": platform,
        "presenter_profile": (
            {
                key: presenter_profile.get(key)
                for key in (
                    "id", "display_name", "role_title", "persona_keywords",
                    "speaking_tone", "business_beliefs", "service_promises",
                    "preferred_phrases", "forbidden_phrases",
                    "default_person_asset_id", "voice_strategy", "consent_status",
                )
            }
            if presenter_profile else None
        ),
        "presenter": (
            json.loads(json.dumps(presenter_snapshot, ensure_ascii=False))
            if isinstance(presenter_snapshot, dict) else None
        ),
    }
