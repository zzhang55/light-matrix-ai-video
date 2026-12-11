"""Creative-universe catalogue and co-creation chat helpers.

The catalogue is content-owned by the project Skill.  Runtime code only reads
and normalises it; it does not duplicate the creative library in Python.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from services.text_model_client import chat_json, config as llm_config


ROOT = Path(__file__).resolve().parents[1]
CATALOGUE_FILE = ROOT / "skills" / "store-ad-script-generator" / "references" / "creative-modules.json"
VALID_DURATIONS = (20, 30, 40)


def normalize_target_duration(value, default=30, allow_legacy=False):
    """Return a supported duration without turning new requests into 10s ads."""
    try:
        duration = int(value)
    except (TypeError, ValueError):
        duration = int(default)
    allowed = (*VALID_DURATIONS, 10) if allow_legacy else VALID_DURATIONS
    return duration if duration in allowed else int(default)


def normalize_creation_mode(value):
    return "creative" if str(value or "").strip().lower() == "creative" else "standard"


def _text(value, limit=800):
    if isinstance(value, (list, tuple)):
        value = "、".join(str(item) for item in value if str(item).strip())
    return str(value or "").strip()[:limit]


def _slug(value, fallback):
    value = re.sub(r"[^\w-]+", "-", str(value or "").strip(), flags=re.UNICODE).strip("-").lower()
    return value or fallback


def _normalise_category(raw, index):
    raw = raw if isinstance(raw, dict) else {"name": raw}
    category_id = _slug(raw.get("id") or raw.get("key"), f"category-{index}")
    return {
        "id": category_id,
        "name": _text(raw.get("name") or raw.get("title") or category_id, 80),
        "description": _text(raw.get("description") or raw.get("summary")),
        "order": int(raw.get("order") or index),
    }


def _normalise_item(raw, index, category_id=""):
    if not isinstance(raw, dict):
        raw = {"name": raw}
    item_id = _slug(raw.get("id") or raw.get("key"), f"module-{index}")
    title = _text(raw.get("title") or raw.get("name") or item_id, 120)
    category = _slug(raw.get("category_id") or raw.get("category") or category_id, "uncategorized")
    tags = raw.get("tags") if isinstance(raw.get("tags"), list) else raw.get("fit_tags")
    tags = tags if isinstance(tags, list) else []
    product_roles = raw.get("product_roles") if isinstance(raw.get("product_roles"), list) else []
    risk_notes = raw.get("risk_notes") if isinstance(raw.get("risk_notes"), list) else raw.get("risk_tags")
    risk_notes = risk_notes if isinstance(risk_notes, list) else []
    # Preserve catalogue-specific fields so the UI and prompt can grow without
    # a server migration, while still exposing stable core fields.
    item = dict(raw)
    item.update({
        "id": item_id,
        "category_id": category,
        "title": title,
        "description": _text(raw.get("description") or raw.get("summary") or raw.get("creative_core")),
        "mechanism": _text(raw.get("mechanism") or raw.get("creative_mechanism") or raw.get("creative_core") or title),
        "world_setting": _text(raw.get("world_setting") or raw.get("world") or raw.get("setting") or title),
        "hook": _text(raw.get("hook") or raw.get("hook_pattern") or raw.get("visual_hook") or raw.get("opening_hook")),
        "product_role": _text(raw.get("product_role") or product_roles or raw.get("product_entry")),
        "ending": _text(raw.get("ending") or raw.get("ending_device")),
        "difficulty": _text(raw.get("difficulty") or raw.get("generation_difficulty") or "medium", 40),
        "risk_notes": [_text(note, 160) for note in risk_notes if _text(note, 160)],
        "tags": [_text(tag, 40) for tag in tags if _text(tag, 40)],
        "order": int(raw.get("order") or index),
    })
    return item


def load_creative_catalogue(path=None):
    """Load the Skill catalogue and tolerate both nested and flat JSON shapes."""
    source = Path(path) if path else CATALOGUE_FILE
    if not source.exists():
        return {"version": "missing", "categories": [], "items": [], "warning": "创意板块资料尚未安装"}
    try:
        data = json.loads(source.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"version": "invalid", "categories": [], "items": [], "warning": f"创意板块资料读取失败：{str(exc)[:120]}"}

    categories_raw = data.get("categories", []) if isinstance(data, dict) else []
    items_raw = []
    categories = []
    for cat_index, raw_category in enumerate(categories_raw, 1):
        category = _normalise_category(raw_category, cat_index)
        categories.append(category)
        if isinstance(raw_category, dict):
            nested = raw_category.get("items") or raw_category.get("modules") or raw_category.get("blocks") or []
            for raw_item in nested if isinstance(nested, list) else []:
                items_raw.append((raw_item, category["id"]))

    if isinstance(data, dict):
        flat = data.get("items") or data.get("modules") or data.get("blocks") or []
    else:
        flat = data if isinstance(data, list) else []
    for raw_item in flat if isinstance(flat, list) else []:
        items_raw.append((raw_item, ""))

    items = []
    seen = set()
    for item_index, (raw_item, category_id) in enumerate(items_raw, 1):
        item = _normalise_item(raw_item, item_index, category_id)
        if item["id"] in seen:
            continue
        seen.add(item["id"])
        items.append(item)

    known_categories = {item["category_id"] for item in items}
    category_ids = {category["id"] for category in categories}
    for category_id in sorted(known_categories - category_ids):
        categories.append({"id": category_id, "name": category_id, "description": "", "order": len(categories) + 1})

    counts = {category["id"]: 0 for category in categories}
    for item in items:
        counts[item["category_id"]] = counts.get(item["category_id"], 0) + 1
    for category in categories:
        category["item_count"] = counts.get(category["id"], 0)
    categories.sort(key=lambda item: (item.get("order", 9999), item["name"]))
    items.sort(key=lambda item: (item.get("order", 9999), item["title"]))
    return {
        "version": _text(data.get("version") if isinstance(data, dict) else "1", 40) or "1",
        "categories": categories,
        "items": items,
        "warning": "",
    }


def query_creative_modules(category_id="", search=""):
    catalogue = load_creative_catalogue()
    category_id = str(category_id or "").strip()
    search = str(search or "").strip().casefold()
    items = catalogue["items"]
    if category_id:
        items = [item for item in items if item.get("category_id") == category_id]
    if search:
        def matches(item):
            haystack = " ".join([
                item.get("title", ""), item.get("description", ""), item.get("mechanism", ""),
                item.get("world_setting", ""), item.get("hook", ""), item.get("product_role", ""),
                " ".join(item.get("tags") or []), " ".join(item.get("risk_notes") or []),
                " ".join(str(value) for value in (item.get("chat_starters") or [])),
            ]).casefold()
            return search in haystack
        items = [item for item in items if matches(item)]
    return {
        "version": catalogue["version"],
        "categories": catalogue["categories"],
        "items": items,
        "total": len(items),
        "warning": catalogue.get("warning", ""),
    }


def modules_by_ids(module_ids):
    requested = []
    for value in module_ids if isinstance(module_ids, list) else []:
        module_id = str(value or "").strip()
        if module_id and module_id not in requested:
            requested.append(module_id)
    lookup = {item["id"]: item for item in load_creative_catalogue()["items"]}
    return [lookup[module_id] for module_id in requested if module_id in lookup]


def default_creative_card(store, module_ids=None, target_duration=30, object_name="", seed=None):
    modules = modules_by_ids(module_ids or [])
    primary = modules[0] if modules else {}
    secondary = modules[1:3]
    offer = _text(object_name or (store or {}).get("main_project") or "本次产品/项目", 100)
    seed = seed if isinstance(seed, dict) else {}
    card = {
        "title": _text(seed.get("title") or (f"{primary.get('title')} × {offer}" if primary else f"{offer}创意方案"), 120),
        "one_line_story": _text(seed.get("one_line_story") or f"让{offer}进入{primary.get('world_setting') or '一个反常规故事世界'}，成为推动反转的关键。"),
        "target_duration": normalize_target_duration(seed.get("target_duration") or target_duration),
        "main_module_id": primary.get("id", ""),
        "auxiliary_module_ids": [item["id"] for item in secondary],
        "world_setting": _text(seed.get("world_setting") or primary.get("world_setting") or "反常规广告世界"),
        "characters": seed.get("characters") if isinstance(seed.get("characters"), list) else [],
        "opening_hook": _text(seed.get("opening_hook") or primary.get("hook") or f"第一秒让{offer}以不合常理的方式出现。"),
        "conflict": _text(seed.get("conflict") or f"用户对{offer}的常见误解，与故事世界的规则发生冲突。"),
        "escalation": _text(seed.get("escalation") or "误解被连续放大两次，再由产品角色打断。"),
        "product_role": _text(seed.get("product_role") or primary.get("product_role") or f"{offer}是关键证物、工具或转折钥匙。"),
        "ending": _text(seed.get("ending") or primary.get("ending") or "回收开场意象，形成一句可记忆的品牌收口。"),
        "visual_motif": _text(seed.get("visual_motif") or "鲜明、可重复、可在第一秒识别的视觉符号。"),
        "tone": _text(seed.get("tone") or "高概念、有反差、产品事实清楚", 120),
        "production_difficulty": _text(seed.get("production_difficulty") or primary.get("difficulty") or "medium", 40),
        "copyright_notes": seed.get("copyright_notes") if isinstance(seed.get("copyright_notes"), list) else ["使用原创人物和公共文化母题，不复刻影视角色、演员脸、造型、台词或配乐。"],
    }
    return card


def _extract_json_object(value):
    value = str(value or "").strip()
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
    raise ValueError("模型没有返回可解析的创意卡 JSON")


def _merge_card(current, update, store, module_ids, target_duration, object_name):
    base = default_creative_card(store, module_ids, target_duration, object_name, current)
    if isinstance(update, dict):
        for key in base:
            if key not in update:
                continue
            if key in ("target_duration", "main_module_id", "auxiliary_module_ids"):
                continue
            if key in ("characters", "copyright_notes"):
                if isinstance(update[key], list):
                    base[key] = update[key][:12]
            elif key == "target_duration":
                base[key] = normalize_target_duration(update[key], target_duration)
            else:
                base[key] = _text(update[key], 1000)
    base["target_duration"] = normalize_target_duration(target_duration)
    modules = modules_by_ids(module_ids or [])
    base["main_module_id"] = modules[0]["id"] if modules else ""
    base["auxiliary_module_ids"] = [item["id"] for item in modules[1:3]]
    return base


def generate_chat_turn(store, chat, user_message):
    """Return an assistant reply and a full structured card.

    Model failures are deliberately converted into a useful local turn; Chat
    remains available and never enters the billing path.
    """
    user_message = _text(user_message, 4000)
    modules = modules_by_ids(chat.get("creative_module_ids") or [])
    current = default_creative_card(
        store,
        chat.get("creative_module_ids") or [],
        chat.get("target_duration", 30),
        chat.get("object_name", ""),
        chat.get("pending_card") or chat.get("creative_card"),
    )
    history_items = list((chat.get("messages") or [])[-10:])
    if history_items and history_items[-1].get("role") == "user" and _text(history_items[-1].get("content"), 4000) == user_message:
        history_items = history_items[:-1]
    history = [
        {"role": item.get("role"), "content": _text(item.get("content"), 1200)}
        for item in history_items
        if item.get("role") in ("user", "assistant")
    ]
    prompt = f"""
你是“创意宇宙”的广告创意导演。用户正和你讨论一个 {chat.get('target_duration', 30)} 秒方案。

锁定的门店与产品事实（只读，不得改写）：{json.dumps(chat.get('locked_facts') or {'store': store, 'object_name': chat.get('object_name'), 'object_description': chat.get('object_description')}, ensure_ascii=False)}
业务上下文：{json.dumps({'video_goal': chat.get('video_goal'), 'ad_kind': chat.get('ad_kind'), 'presenter_mode': chat.get('presenter_mode'), 'phase': chat.get('phase', 'ideation')}, ensure_ascii=False)}
已选创意板块：{json.dumps(modules, ensure_ascii=False)}
当前创意确认卡：{json.dumps(current, ensure_ascii=False)}
最近对话：{json.dumps(history, ensure_ascii=False)}
用户新要求：{user_message}

只返回严格 JSON：{{"reply":"给用户的中文回复","creative_card":{{...完整创意卡...}}}}。
creative_card 必须完整保留这些字段：title、one_line_story、target_duration、main_module_id、auxiliary_module_ids、world_setting、characters、opening_hook、conflict、escalation、product_role、ending、visual_motif、tone、production_difficulty、copyright_notes。
必须锁定真实产品事实；创意世界观、冲突升级、产品角色和结尾要具体；不要复刻影视 IP、演员脸、受保护造型、台词或配乐。
回复要像导演共创：先明确本轮改了什么，再指出仍需收敛的一件事。不要声称已生成视频。
""".strip()
    try:
        if not llm_config().get("api_key"):
            raise RuntimeError("未配置文本模型")
        raw, _ = chat_json(
            [{"role": "system", "content": "你是广告创意导演，只返回严格 JSON。"}, {"role": "user", "content": prompt}],
            max_tokens=1500,
            temperature=0.82,
        )
        parsed = _extract_json_object(raw)
        reply = _text(parsed.get("reply"), 1600)
        card = _merge_card(current, parsed.get("creative_card"), store, chat.get("creative_module_ids"), chat.get("target_duration", 30), chat.get("object_name", ""))
        if not reply:
            raise ValueError("模型回复为空")
        return reply, card, "volcengine", None
    except Exception as exc:
        # The fallback intentionally captures the user's latest instruction in
        # the card, instead of returning a generic outage message.
        card = dict(current)
        if user_message:
            card["tone"] = _text(f"{current.get('tone', '')}；本轮要求：{user_message}", 1000)
        if "结尾" in user_message:
            card["ending"] = user_message
        if any(term in user_message for term in ("开头", "第一秒", "钩子")):
            card["opening_hook"] = user_message
        if any(term in user_message for term in ("世界", "时代", "背景", "换成")):
            card["world_setting"] = user_message
        if "产品" in user_message and any(term in user_message for term in ("角色", "出现", "证物", "钥匙", "道具")):
            card["product_role"] = user_message
        reply = (
            f"我先把“{user_message}”记入当前创意方向，并继续锁定 {card['target_duration']} 秒、"
            f"“{card['world_setting']}”的世界规则。下一步最值得收敛的是产品以“{card['product_role']}”"
            "出现时，开场冲突和结尾回收是否足够清楚。"
        )
        return reply, card, "fallback", str(exc)[:300]
