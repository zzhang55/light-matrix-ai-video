"""Normalize and safely organize merchant store and group-buy profiles."""

import json
import re

from services.store_information_service import (
    normalize_store_information_items,
)
from services.text_model_client import LLMCallError


STORE_PROFILE_TEXT_FIELDS = (
    "business_district",
    "address",
    "default_cta",
)
STORE_PROFILE_LIST_FIELDS = (
    "store_features",
    "professional_strengths",
    "environment_strengths",
    "target_customers",
    "forbidden_claims",
)
STORE_OFFER_TEXT_FIELDS = (
    "name",
    "source_text",
    "original_price",
    "deal_price",
    "service_duration",
    "confirmed_total_duration",
    "usage_limits",
    "validity_text",
    "default_cta",
)
STORE_OFFER_LIST_FIELDS = (
    "service_items",
    "benefits",
    "target_customers",
    "selling_points",
)
STORE_OFFER_PLATFORMS = {"douyin", "meituan"}
STORE_OFFER_STATUSES = {"active", "archived"}
SCRIPT_PROFILE_MAX_STORE_BRIEF = 500
SCRIPT_PROFILE_MAX_OFFER_IDEA = 600
SCRIPT_PROFILE_MAX_OFFER_BRIEF = 1000
SCRIPT_PROFILE_RISKY_PHRASES = {
    "保证治愈",
    "治愈",
    "百分百有效",
    "保证有效",
    "绝对有效",
    "永久根治",
    "根治",
    "无副作用",
    "包治百病",
    "药到病除",
    "医疗奇迹",
}
STORE_OFFER_MAX_COMPONENTS = 8
_OFFER_COMPONENT_ID = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_OFFER_DURATION = re.compile(
    r"(?<![\d.])(?P<value>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>分钟|小时)(?!\d)"
)
_OFFER_PRICE = re.compile(
    r"(?:团购价|新客价|活动价|到手价|原价|现价|价格|仅需|只要)?"
    r"\s*[¥￥]?\s*\d+(?:\.\d+)?\s*(?:元|块)"
)
_OFFER_RULE_SIGNAL = re.compile(
    r"(?:预约|限用|不可用|有效期|节假日|到店|使用规则|须知)"
)
_STORE_LOCATION_SIGNALS = (
    "位于",
    "商圈",
    "附近",
    "地铁",
    "停车",
    "公交",
    "导航",
    "地址",
    "路",
    "街",
    "大道",
    "广场",
    "商场",
    "写字楼",
    "园区",
    "软件园",
    "社区",
    "楼下",
    "出口",
    "步行",
    "车程",
    "交通",
)


def normalize_store_identity(value):
    """Normalize a store name or city for exact identity comparison."""
    return re.sub(
        r"[\s·•\-—_（）()【】\[\]]+",
        "",
        str(value or "").strip().casefold(),
    )


def match_existing_store_identity(name, city, stores):
    """Return one exact same-name, same-city store without mutating input."""
    normalized_name = normalize_store_identity(name)
    normalized_city = normalize_store_identity(city)
    if not normalized_name or not normalized_city:
        return None, False
    matches = [
        store for store in (stores if isinstance(stores, list) else [])
        if isinstance(store, dict)
        and normalize_store_identity(store.get("name")) == normalized_name
        and normalize_store_identity(store.get("city")) == normalized_city
    ]
    if len(matches) == 1:
        return matches[0], False
    return None, len(matches) > 1


def normalize_string_list(value, field_name, *, strict=True):
    if value is None and not strict:
        return []
    if not isinstance(value, list):
        if strict:
            raise ValueError(f"{field_name}必须是字符串数组")
        return []
    normalized = []
    for raw in value:
        if not isinstance(raw, str):
            if strict:
                raise ValueError(f"{field_name}必须是字符串数组")
            continue
        item = raw.strip()
        if item and item not in normalized:
            normalized.append(item)
    return normalized


def normalize_plain_text(value, field_name):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        raise ValueError(f"{field_name}必须是文本")
    return str(value).strip()


def normalized_store_profile(body, *, include_defaults=False):
    updates = {}
    for key in STORE_PROFILE_TEXT_FIELDS:
        if include_defaults or key in body:
            updates[key] = normalize_plain_text(body.get(key), key)
    for key in STORE_PROFILE_LIST_FIELDS:
        if include_defaults or key in body:
            updates[key] = normalize_string_list(
                body.get(key, []),
                key,
                strict=True,
            )
    if include_defaults or "information_items" in body:
        updates["information_items"] = normalize_store_information_items(
            body.get("information_items", []),
            strict=True,
        )
    return updates


def normalized_script_profile(body):
    """Validate reusable store identity without requiring merchant ad copy."""
    name = normalize_plain_text(body.get("name"), "name")
    city = normalize_plain_text(body.get("city"), "city")
    script_brief = normalize_plain_text(
        body.get("script_brief", body.get("store_brief")),
        "script_brief",
    )
    offer_brief = normalize_plain_text(
        body.get("offer_brief", body.get("group_buy_text")),
        "offer_brief",
    )
    if not name:
        raise ValueError("请填写门店名称")
    if len(name) > 60:
        raise ValueError("门店名称不能超过 60 个字")
    if not city:
        raise ValueError("请填写所在城市")
    if len(city) > 30:
        raise ValueError("所在城市不能超过 30 个字")
    if len(script_brief) > SCRIPT_PROFILE_MAX_STORE_BRIEF:
        raise ValueError(
            f"门店位置与到店补充不能超过 {SCRIPT_PROFILE_MAX_STORE_BRIEF} 个字"
        )
    if len(offer_brief) > SCRIPT_PROFILE_MAX_OFFER_BRIEF:
        raise ValueError(
            f"团购信息不能超过 {SCRIPT_PROFILE_MAX_OFFER_BRIEF} 个字"
        )
    risky_hit = next(
        (
            phrase
            for phrase in SCRIPT_PROFILE_RISKY_PHRASES
            if phrase in script_brief or phrase in offer_brief
        ),
        None,
    )
    if risky_hit:
        raise ValueError(
            f"资料中含有“{risky_hit}”这类高风险承诺，请改成客观体验描述"
        )
    return {
        "name": name,
        "city": city,
        "script_brief": script_brief,
        "offer_brief": offer_brief,
    }


def location_only_store_brief(value):
    """Keep only stable arrival/location clauses from the legacy brief field."""
    text = normalize_plain_text(value, "门店位置与到店补充")
    clauses = [
        clause.strip()
        for clause in re.split(r"[，。；;\n\r]+", text)
        if clause.strip()
    ]
    return "；".join(
        clause
        for clause in clauses
        if any(signal in clause for signal in _STORE_LOCATION_SIGNALS)
    )


def _first_match(text, patterns):
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return str(match.group(1) or "").strip(" ，。；;")
    return ""


def _decimal_text(value):
    number = float(value)
    return str(int(number)) if number.is_integer() else str(number).rstrip("0").rstrip(".")


def _duration_payload(match):
    value_text = _decimal_text(match.group("value"))
    unit = match.group("unit")
    minutes = float(match.group("value")) * (60 if unit == "小时" else 1)
    return {
        "duration_text": f"{value_text}{unit}",
        "duration_minutes": (
            int(minutes) if float(minutes).is_integer() else minutes
        ),
    }


def _clean_component_name(text):
    value = _OFFER_PRICE.sub("", str(text or ""))
    value = re.split(
        r"(?:需|须|请)?提前预约|(?:预约|使用|购买)(?:规则|须知)",
        value,
        maxsplit=1,
    )[0]
    value = re.sub(
        r"^(?:项目|服务|套餐|体验|包含|含)\s*[:：]?\s*",
        "",
        value,
    )
    return value.strip(" +＋➕，,；;。:：、")


def parse_offer_components(source_text):
    """Parse ordered service components without inferring package totals."""
    source_text = normalize_plain_text(source_text, "团购项目原文")
    if not source_text:
        return []
    raw_parts = [
        item.strip()
        for item in re.split(r"[+＋➕，,；;、\n\r]+", source_text)
        if item.strip()
    ]
    components = []
    for raw_part in raw_parts:
        duration_match = _OFFER_DURATION.search(raw_part)
        if duration_match:
            before = raw_part[:duration_match.start()].strip()
            after = raw_part[duration_match.end():].strip()
            name = _clean_component_name(after or before)
            if not name:
                continue
            duration = _duration_payload(duration_match)
        else:
            if _OFFER_PRICE.search(raw_part) or _OFFER_RULE_SIGNAL.search(raw_part):
                continue
            name = _clean_component_name(raw_part)
            if len(name) < 2:
                continue
            duration = {
                "duration_text": "",
                "duration_minutes": None,
            }
        component_id = f"component_{len(components) + 1}"
        component = {
            "component_id": component_id,
            "name": name[:120],
            "duration_text": duration["duration_text"],
            "duration_minutes": duration["duration_minutes"],
            "source_text": raw_part[:240],
            "order": len(components) + 1,
        }
        components.append(component)
        if len(components) >= STORE_OFFER_MAX_COMPONENTS:
            break
    return components


def normalize_offer_components(value, *, source_text=""):
    if value is None:
        return parse_offer_components(source_text)
    if not isinstance(value, list):
        raise ValueError("components必须是数组")
    if len(value) > STORE_OFFER_MAX_COMPONENTS:
        raise ValueError(
            f"一个团购项目最多包含 {STORE_OFFER_MAX_COMPONENTS} 个服务组成"
        )
    components = []
    seen_ids = set()
    for index, raw in enumerate(value, 1):
        if not isinstance(raw, dict):
            raise ValueError("团购服务组成格式无效")
        component_id = str(
            raw.get("component_id") or f"component_{index}"
        ).strip().lower()
        if not _OFFER_COMPONENT_ID.fullmatch(component_id):
            raise ValueError("团购服务组成 ID 无效")
        if component_id in seen_ids:
            raise ValueError("团购服务组成 ID 不能重复")
        seen_ids.add(component_id)
        name = normalize_plain_text(raw.get("name"), "服务组成名称")
        if not name:
            raise ValueError("请确认每个服务组成的名称")
        if len(name) > 120:
            raise ValueError("服务组成名称不能超过 120 个字")
        duration_text = normalize_plain_text(
            raw.get("duration_text"),
            "服务组成时长",
        )
        duration_match = _OFFER_DURATION.search(duration_text)
        if duration_text and not duration_match:
            raise ValueError("服务组成时长请填写为“60分钟”或“1小时”")
        duration = (
            _duration_payload(duration_match)
            if duration_match else {
                "duration_text": "",
                "duration_minutes": None,
            }
        )
        components.append({
            "component_id": component_id,
            "name": name,
            "duration_text": duration["duration_text"],
            "duration_minutes": duration["duration_minutes"],
            "source_text": normalize_plain_text(
                raw.get("source_text"),
                "服务组成原文",
            )[:240],
            "order": index,
        })
    return components


def _safe_offer_draft(source_text):
    """Create an editable, non-inventive draft when the text model is absent."""
    source_text = str(source_text or "").strip()
    duration = _first_match(
        source_text,
        (r"(\d+(?:\.\d+)?\s*(?:分钟|小时))",),
    )
    price = _first_match(
        source_text,
        (
            r"((?:大概|约|控制在|不超过|低于|高于)?\s*"
            r"[¥￥]?\s*\d+(?:\.\d+)?\s*元(?:左右|以内|以下|以上)?)",
        ),
    )
    audience = _first_match(
        source_text,
        (
            r"(?:面向|适合|针对|吸引)([^，。；;]{2,30})",
            r"([^，。；;]{2,20}(?:上班族|宝妈|学生|居民|顾客|人群))",
        ),
    )
    confirmations = []
    if not duration:
        confirmations.append("服务时长")
    if not price:
        confirmations.append("最终价格")
    confirmations.extend(["实际服务内容", "预约和使用规则"])
    package_markers = re.findall(
        r"(?:套餐|项目)\s*(?:[一二三四五六七八九十\d]+|[A-Za-z])\s*[:：]?",
        source_text,
        re.IGNORECASE,
    )
    requires_split_confirmation = len(package_markers) >= 2
    if requires_split_confirmation:
        confirmations.append("这段文字可能包含多个套餐，请拆成多张项目卡")
    confirmations = list(dict.fromkeys(confirmations))
    components = parse_offer_components(source_text)
    structured_duration = (
        components[0]["duration_text"]
        if len(components) == 1 else ""
    )
    name = source_text[:80]
    structured = {
        "name": name,
        "source_text": source_text,
        "components": components,
        "service_items": [item["name"] for item in components],
        # Multiple component durations remain independent.  A package total is
        # only stored after the merchant explicitly confirms one.
        "service_duration": structured_duration,
        "confirmed_total_duration": "",
        "original_price": "",
        "deal_price": price,
        "benefits": [],
        "target_customers": [audience] if audience else [],
        "selling_points": [],
        "usage_limits": "",
        "validity_text": "",
        "default_cta": "",
        "platforms": ["douyin", "meituan"],
        "components_confirmed": False,
        "requires_split_confirmation": requires_split_confirmation,
    }
    return {
        **structured,
        "draft_text": "\n".join(
            (
                f"建议团购名称：{name or '待确认'}",
                f"项目内容：{source_text}",
                f"服务时长：{structured_duration or '请逐项确认，不自动相加'}",
                f"价格：{price or '待确认'}",
                f"适合人群：{audience or '待确认'}",
                "使用说明：以门店最终确认和实际团购页面为准",
                f"仍需确认：{'、'.join(confirmations)}",
            )
        ),
        "needs_confirmation": confirmations,
        "source": "safe_template",
        "warning": "已按现有信息整理，未补写未知价格、赠品或使用规则。",
    }


def organize_offer_draft(source_text, *, chat_json):
    """Organize a rough offer idea while keeping unknown facts explicit."""
    source_text = normalize_plain_text(source_text, "团购想法")
    if not source_text:
        raise ValueError("先写一点团购信息或想法，AI 才能帮你整理")
    if len(source_text) > SCRIPT_PROFILE_MAX_OFFER_IDEA:
        raise ValueError(
            f"团购想法不能超过 {SCRIPT_PROFILE_MAX_OFFER_IDEA} 个字"
        )
    fallback = _safe_offer_draft(source_text)
    prompt = f"""
你是本地生活门店的团购信息整理助手。请把商家原话整理成可编辑草案。

严格规则：
1. 只能整理原话里明确存在的事实，不能新增价格、赠品、时长、有效期、预约规则、服务承诺或效果承诺。
2. 不确定的信息统一写“待确认”。
3. 不写抖音或美团专属话术，不写医疗、治愈、根治和绝对化承诺。
4. 返回 JSON，格式：
{{
  "draft_text": "建议团购名称：...\\n项目内容：...\\n服务时长：...\\n价格：...\\n适合人群：...\\n使用说明：...\\n仍需确认：...",
  "needs_confirmation": ["待确认项"]
}}

商家原话：
{source_text}
""".strip()
    try:
        raw, _ = chat_json(
            [{"role": "user", "content": prompt}],
            max_tokens=500,
            temperature=0.1,
            timeout_seconds=10,
            max_attempts=1,
            total_timeout_seconds=10,
        )
        parsed = json.loads(raw)
        draft_text = str(parsed.get("draft_text") or "").strip()
        needs_confirmation = normalize_string_list(
            parsed.get("needs_confirmation", []),
            "needs_confirmation",
            strict=False,
        )
        source_numbers = set(re.findall(r"\d+(?:\.\d+)?", source_text))
        draft_numbers = set(re.findall(r"\d+(?:\.\d+)?", draft_text))
        draft_lines = {}
        for line in draft_text.splitlines():
            label, separator, value = line.partition("：")
            if separator:
                draft_lines[label.strip()] = value.strip()
        unsupported_fact = any(
            value
            and value not in ("待确认", "未提供")
            and value not in source_text
            for label, value in draft_lines.items()
            if label
            in (
                "建议团购名称",
                "项目内容",
                "服务时长",
                "价格",
                "适合人群",
            )
        )
        risky_hit = next(
            (
                phrase
                for phrase in SCRIPT_PROFILE_RISKY_PHRASES
                if phrase in draft_text
            ),
            None,
        )
        if (
            not draft_text
            or not all(
                label in draft_text
                for label in (
                    "建议团购名称：",
                    "项目内容：",
                    "服务时长：",
                    "价格：",
                    "适合人群：",
                    "使用说明：",
                    "仍需确认：",
                )
            )
            or draft_numbers - source_numbers
            or unsupported_fact
            or risky_hit
        ):
            return fallback
        return {
            **fallback,
            "draft_text": draft_text[:SCRIPT_PROFILE_MAX_OFFER_BRIEF],
            "needs_confirmation": needs_confirmation,
            "source": "ai",
            "warning": "",
        }
    except (LLMCallError, ValueError, TypeError, json.JSONDecodeError):
        return fallback


def normalized_store_offer(body, *, existing=None):
    result = {
        key: json.loads(json.dumps(value, ensure_ascii=False))
        for key, value in (existing or {}).items()
    }
    for key in STORE_OFFER_TEXT_FIELDS:
        if existing is None or key in body:
            result[key] = normalize_plain_text(body.get(key), key)
    for key in STORE_OFFER_LIST_FIELDS:
        if existing is None or key in body:
            result[key] = normalize_string_list(
                body.get(key, []),
                key,
                strict=True,
            )
    if existing is None or "components" in body or "source_text" in body:
        source_text = str(result.get("source_text") or "").strip()
        package_markers = re.findall(
            r"(?:套餐|项目)\s*(?:[一二三四五六七八九十\d]+|[A-Za-z])\s*[:：]?",
            source_text,
            re.IGNORECASE,
        )
        if (
            len(package_markers) >= 2
            and body.get("confirm_single_project") is not True
        ):
            raise ValueError("这段文字可能包含多个套餐，请拆成多张项目卡")
        result["components"] = normalize_offer_components(
            body.get("components") if "components" in body else None,
            source_text=source_text,
        )
        if source_text and body.get("components_confirmed") is not True:
            raise ValueError("请先确认系统识别出的团购服务组成和时长")
        result["components_confirmed"] = bool(
            body.get("components_confirmed")
        )
        if result["components"]:
            result["service_items"] = [
                item["name"] for item in result["components"]
            ]
            confirmed_total = str(
                result.get("confirmed_total_duration") or ""
            ).strip()
            if confirmed_total:
                total_match = _OFFER_DURATION.search(confirmed_total)
                if not total_match:
                    raise ValueError("确认总时长请填写为“80分钟”或“1.5小时”")
                result["confirmed_total_duration"] = _duration_payload(
                    total_match
                )["duration_text"]
                result["service_duration"] = result[
                    "confirmed_total_duration"
                ]
            elif len(result["components"]) == 1:
                result["service_duration"] = result["components"][0][
                    "duration_text"
                ]
            else:
                result["service_duration"] = ""
    if existing is None or "platforms" in body:
        platforms = [
            item.lower()
            for item in normalize_string_list(
                body.get("platforms", []),
                "platforms",
                strict=True,
            )
        ]
        platforms = list(dict.fromkeys(platforms))
        invalid = [
            item for item in platforms if item not in STORE_OFFER_PLATFORMS
        ]
        if invalid:
            raise ValueError("发布平台只能选择 douyin 或 meituan")
        result["platforms"] = platforms
    if not result.get("name") and result.get("source_text"):
        result["name"] = str(result["source_text"])[:80]
    if not result.get("name"):
        raise ValueError("请填写团购项目名称")
    if not result.get("platforms"):
        raise ValueError("请至少选择一个发布平台")
    return result
