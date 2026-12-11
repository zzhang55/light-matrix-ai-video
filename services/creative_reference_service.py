"""Analyze a merchant-supplied creative reference for the current store.

This service deliberately analyzes merchant-provided text.  It does not
download, transcribe, or pretend to understand a platform video from a URL
alone.
"""

from __future__ import annotations

import json
import re

from services.text_model_client import LLMCallError, chat_json


REFERENCE_INPUT_MAX_LENGTH = 1200
_URL_PATTERN = re.compile(r"https?://[^\s]+", re.I)


class CreativeReferenceError(ValueError):
    """A safe error that can be returned by the creative-analysis endpoint."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = int(status)


def _text(value, maximum=0):
    result = str(value or "").strip()
    if maximum and len(result) > maximum:
        return result[:maximum].rstrip()
    return result


def _text_list(value, maximum_items=4, item_length=18):
    if not isinstance(value, list):
        return []
    result = []
    for raw in value:
        item = _text(raw, item_length)
        if item and item not in result:
            result.append(item)
        if len(result) >= maximum_items:
            break
    return result


def _extract_json_object(raw):
    source = _text(raw)
    candidates = [source]
    fenced = re.search(r"```(?:json)?\s*(.*?)```", source, re.S | re.I)
    if fenced:
        candidates.insert(0, fenced.group(1).strip())
    decoder = json.JSONDecoder()
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        for match in re.finditer(r"\{", candidate):
            try:
                parsed, _ = decoder.raw_decode(candidate[match.start():])
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue
    raise CreativeReferenceError(
        "AI 暂时没能整理出可用的创意分析，请重新试一次",
        502,
    )


def _reference_input(value):
    text = _text(value)
    if len(text) < 4:
        raise CreativeReferenceError("请先粘贴标题、文案或写一句创意描述")
    if len(text) > REFERENCE_INPUT_MAX_LENGTH:
        raise CreativeReferenceError(
            f"参考内容不能超过 {REFERENCE_INPUT_MAX_LENGTH} 个字"
        )
    without_urls = _URL_PATTERN.sub("", text)
    readable = re.sub(r"[\s，。！？、：；,.!?;:_-]+", "", without_urls)
    if _URL_PATTERN.search(text) and len(readable) < 4:
        raise CreativeReferenceError(
            "暂时不能只凭链接读懂平台视频，请在链接后补充视频标题或一句内容描述"
        )
    return text


def _store_facts(store):
    store = store if isinstance(store, dict) else {}
    return {
        "name": _text(store.get("name"), 60),
        "city": _text(store.get("city"), 30),
        "industry": _text(store.get("industry"), 40),
        "description": _text(
            store.get("script_brief")
            or store.get("description")
            or store.get("source_text"),
            500,
        ),
    }


def _offer_facts(offer):
    offer = offer if isinstance(offer, dict) else {}
    components = []
    for raw in offer.get("components") or []:
        if not isinstance(raw, dict):
            continue
        name = _text(raw.get("name"), 60)
        duration = _text(raw.get("duration_text"), 30)
        if name or duration:
            components.append({
                "name": name,
                "duration": duration,
            })
        if len(components) >= 8:
            break
    return {
        "name": _text(offer.get("name"), 80),
        "source_text": _text(offer.get("source_text"), 500),
        "price": _text(
            offer.get("price_text") or offer.get("deal_price"),
            40,
        ),
        "duration": _text(
            offer.get("confirmed_total_duration")
            or offer.get("service_duration"),
            40,
        ),
        "booking_rule": _text(
            offer.get("booking_rule") or offer.get("usage_limits"),
            120,
        ),
        "components": components,
    }


def _normalized_analysis(parsed):
    mechanisms = _text_list(parsed.get("mechanisms"))
    if not mechanisms:
        raise CreativeReferenceError(
            "AI 暂时没能识别出明确的创意机制，请补充哪里吸引你后再试",
            502,
        )
    result = {
        "source_summary": _text(parsed.get("source_summary"), 80),
        "mechanism_summary": _text(parsed.get("mechanism_summary"), 120),
        "mechanisms": mechanisms,
        "adaptation_direction": _text(
            parsed.get("adaptation_direction"),
            120,
        ),
        "interaction_idea": _text(parsed.get("interaction_idea"), 90),
        "shooting_note": _text(parsed.get("shooting_note"), 100),
        "copy_risk": _text(parsed.get("copy_risk"), 100),
    }
    required = (
        "source_summary",
        "mechanism_summary",
        "adaptation_direction",
        "interaction_idea",
    )
    if any(not result[key] for key in required):
        raise CreativeReferenceError(
            "AI 返回的创意分析不完整，请重新试一次",
            502,
        )
    instruction_parts = [
        "仅迁移机制，不照抄原文和镜头",
        f"参考摘要：{result['source_summary']}",
        f"迁移机制：{'、'.join(mechanisms)}",
        f"门店化方向：{result['adaptation_direction']}",
        f"互动方式：{result['interaction_idea']}",
    ]
    result["generation_instruction"] = "；".join(instruction_parts)[:240]
    return result


def analyze_creative_reference(text, *, store=None, offer=None):
    """Return a safe, compact creative analysis for the current campaign."""
    reference = _reference_input(text)
    facts = {
        "store": _store_facts(store),
        "offer": _offer_facts(offer),
    }
    prompt = f"""
分析商家刷到的一条参考内容，并把它转译成适合当前门店的短视频创意方向。只返回 JSON，不要解释或 Markdown。

商家粘贴的参考内容：
{reference}

当前已确认事实：
{json.dumps(facts, ensure_ascii=False)}

返回字段：
{{
  "source_summary": "用一句话概括参考内容，不声称读过链接中的完整视频",
  "mechanism_summary": "解释它为什么容易让人停留、代入或互动",
  "mechanisms": ["最多4个短标签"],
  "adaptation_direction": "结合当前门店的原创改编方向",
  "interaction_idea": "一个能制造张力的简单人物互动或声音互动",
  "shooting_note": "怎样用门店场景执行",
  "copy_risk": "需要主动更换或避免照抄的内容"
}}

规则：
1. 只根据商家粘贴的文字判断；若其中有链接，不得假装已经观看链接里的完整视频。
2. 提取的是钩子、身份代入、互动、反差、盘点或叙事结构，不复制原标题、台词、人物、镜头组合、音乐或受保护角色。
3. adaptation_direction 和 interaction_idea 必须能用于当前门店，但不得新增事实中没有的价格、时长、福利、地址、排名、热度、承诺、资质或疗效。
4. 不把参考内容称为实时热点、平台榜单或官方趋势。
5. 表达具体、简短，避免“增强吸引力”“提高转化”等空话。
""".strip()
    try:
        content, _ = chat_json(
            [
                {
                    "role": "system",
                    "content": (
                        "你是本地生活短视频创意分析师。"
                        "只迁移创意机制，不复刻参考作品，不编造门店事实。"
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=700,
            temperature=0.45,
            timeout_seconds=18,
            max_attempts=2,
            retry_categories={
                "network_error",
                "rate_limited",
                "provider_unavailable",
            },
            total_timeout_seconds=20,
            queue_timeout_seconds=10,
        )
    except LLMCallError as exc:
        raise CreativeReferenceError(str(exc), 503) from exc
    return _normalized_analysis(_extract_json_object(content))
