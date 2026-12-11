"""Pure domain helpers for the group-buy lead-generation workspace.

The workspace deliberately stops at a confirmed ``CreationRun`` preset.  It
does not create scripts, previews, video plans, or video jobs.  Recognition is
read-only; persistence, when a proposal is confirmed, is delegated to one
caller-supplied callback so the HTTP layer can keep using its existing lock and
database transaction boundary.
"""

from __future__ import annotations

import copy
import re
from difflib import SequenceMatcher


WORKSPACE_SCHEMA_VERSION = 1
GROUP_BUY_DOMAIN = "group_buy_lead_generation"
MASSAGE_QUICK_TEMPLATE_ID = "massage_group_buy_quick"
MASSAGE_QUICK_TEMPLATE_VERSION = "massage_group_buy_quick_v1"

_USABLE_IMAGE_ASSET_STATUSES = {"active", "normal"}
_AUTHORIZED_CONSENT_STATUSES = {"approved", "verified", "platform"}
_MASSAGE_SIGNALS = (
    "按摩",
    "推拿",
    "肩颈",
    "腰背",
    "经络",
    "艾灸",
    "热敷",
    "理疗",
    "足疗",
)
_MASSAGE_FORBIDDEN_EXTERIOR_TERMS = (
    "门头",
    "外立面",
    "门外",
    "店外",
    "入口",
    "招牌",
    "店招",
    "外景",
    "街景",
)
_MASSAGE_VISUAL_ROW_FIELDS = (
    "visual",
    "visual_brief",
    "visual_direction",
    "primary_action",
    "purpose",
    "reason",
    "label",
    "description",
    "camera",
    "opening_frame",
    "task_action",
    "scene_role",
    "preserve_rule",
    "reference_usage",
)
_MASSAGE_NEGATIVE_FIELD_MARKERS = (
    "negative",
    "forbidden",
    "prohibited",
    "exclude",
    "avoid",
)
_MASSAGE_NEGATION_CUE_RE = re.compile(
    r"(?:不要|不得|不能|不可|不使用|不展示|不出现|不拍摄|不拍|不生成|"
    r"不加入|不包含|不涉及|不呈现|不进入|不入镜|不替代|不作为|不在|"
    r"禁止|严禁|避免|无需|无须|勿|排除|去掉|移除|没有|并非|不是|无)"
)
_MASSAGE_NEGATION_SUFFIX_RE = re.compile(
    r"^(?:不要|不得|不能|不可|不使用|不展示|不出现|不拍摄|不拍|不生成|"
    r"不加入|不包含|不涉及|不呈现|不进入|不入镜|不替代|不作为|"
    r"禁止|严禁|避免|无需|无须|勿)"
    r"(?:被|再|继续|用于|作为|替代|出现|展示|拍摄|生成|进入|入镜|"
    r"使用|采用|可用)?"
)
_MASSAGE_VISUAL_CLAUSE_RE = re.compile(r"[，,。！？!?；;\n]+")
_STORE_NAME_RE = re.compile(
    r"([\u4e00-\u9fffA-Za-z0-9·]{2,30}(?:按摩店|推拿店|养生馆|理疗馆|SPA馆|会所|中心))",
    re.IGNORECASE,
)
_PRICE_PATTERNS = {
    "original_price": re.compile(
        r"(?:原价)\s*[¥￥]?\s*(\d+(?:\.\d+)?)\s*(?:元|块)?"
    ),
    "deal_price": re.compile(
        r"(?:团购价|新客价|活动价|到手价|现价|仅需|只要)\s*[¥￥]?\s*"
        r"(\d+(?:\.\d+)?)\s*(?:元|块)?"
    ),
}
_DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(分钟|小时)")


class GroupBuyWorkspaceError(ValueError):
    """A stable domain error suitable for an HTTP ``error_code`` field."""

    def __init__(self, code, message, *, details=None):
        super().__init__(message)
        self.code = str(code)
        self.details = copy.deepcopy(details) if isinstance(details, dict) else {}

    def as_dict(self):
        result = {"error_code": self.code, "error": str(self)}
        if self.details:
            result["details"] = copy.deepcopy(self.details)
        return result


def _snapshot(value):
    return copy.deepcopy(value)


def _text(value, *, limit=1000):
    if isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value or "").strip()[:limit]


def _identity(value):
    return re.sub(
        r"[\s·•\-—_（）()【】\[\]，,。.!！?？:：]+",
        "",
        _text(value).casefold(),
    )


def _walk_visual_text(value, path):
    """Yield text only from a visual-semantic subtree, not its deny lists."""

    if isinstance(value, str):
        text = value.strip()
        if text:
            yield path, text
        return
    if isinstance(value, dict):
        for raw_key, child in value.items():
            key = str(raw_key or "")
            lowered = key.casefold()
            if any(marker in lowered for marker in _MASSAGE_NEGATIVE_FIELD_MARKERS):
                continue
            yield from _walk_visual_text(child, f"{path}.{key}" if path else key)
        return
    if isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            yield from _walk_visual_text(child, f"{path}[{index}]")


def _visual_row_texts(rows, path):
    if not isinstance(rows, list):
        return
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        for field in _MASSAGE_VISUAL_ROW_FIELDS:
            if field in row:
                yield from _walk_visual_text(
                    row[field],
                    f"{path}[{index}].{field}",
                )


def _massage_visual_texts(selected_script, asset_plan):
    candidate = selected_script if isinstance(selected_script, dict) else {}
    script = (
        candidate.get("script_json")
        if isinstance(candidate.get("script_json"), dict)
        else candidate
    )
    if script is not candidate:
        for field in (
            "visual_brief",
            "visual_direction",
            "source_visual_requirements",
            "visual_route",
            "visual_reference_plan",
            "visual_adaptation_map",
        ):
            if field in candidate:
                yield from _walk_visual_text(
                    candidate[field],
                    f"selected_script.{field}",
                )
    for field in (
        "visual_brief",
        "visual_direction",
        "source_visual_requirements",
        "visual_route",
        "visual_reference_plan",
        "visual_adaptation_map",
    ):
        if field in script:
            yield from _walk_visual_text(script[field], f"script.{field}")
    for field in ("visual_beats", "shots"):
        yield from _visual_row_texts(script.get(field), f"script.{field}")
    script_requirements = script.get("asset_requirements")
    if isinstance(script_requirements, dict):
        if "selection_guidance" in script_requirements:
            yield from _walk_visual_text(
                script_requirements["selection_guidance"],
                "script.asset_requirements.selection_guidance",
            )
        yield from _visual_row_texts(
            script_requirements.get("requirements"),
            "script.asset_requirements.requirements",
        )

    plan = asset_plan if isinstance(asset_plan, dict) else {}
    if "selection_guidance" in plan:
        yield from _walk_visual_text(
            plan["selection_guidance"],
            "asset_plan.selection_guidance",
        )
    for field in (
        "requirements",
        "per_shot_requirements",
        "shots",
        "shot_asset_roles",
    ):
        yield from _visual_row_texts(plan.get(field), f"asset_plan.{field}")
    for field in ("person", "scene", "product"):
        row = plan.get(field)
        if isinstance(row, dict):
            yield from _visual_row_texts([row], f"asset_plan.{field}")


def _negation_scope_only(value):
    remainder = str(value or "")
    for term in _MASSAGE_FORBIDDEN_EXTERIOR_TERMS:
        remainder = remainder.replace(term, "")
    remainder = re.sub(
        r"(?:任何|全部|所有|一切|相关|真实|虚构|店铺|门店|店面|建筑|画面|"
        r"镜头|素材|照片|参考图|拍摄|拍|生成|展示|出现|使用|加入|包含|涉及|"
        r"呈现|进入|入镜|替代|作为|再|继续|以及|或者|和|与|或|及|、|的|都|"
        r"一律|\s)+",
        "",
        remainder,
    )
    return not remainder


def _term_is_negated(clause, start, end):
    before = clause[:start]
    cues = list(_MASSAGE_NEGATION_CUE_RE.finditer(before))
    if cues and _negation_scope_only(before[cues[-1].end():]):
        return True

    after = clause[end:].strip()
    if _MASSAGE_NEGATION_SUFFIX_RE.match(after):
        return True
    reduced_after = after
    for term in _MASSAGE_FORBIDDEN_EXTERIOR_TERMS:
        reduced_after = reduced_after.replace(term, "")
    reduced_after = re.sub(r"(?:以及|或者|和|与|或|及|、|都|全部|一律|\s)+", "", reduced_after)
    return bool(_MASSAGE_NEGATION_SUFFIX_RE.fullmatch(reduced_after))


def inspect_massage_quick_template_visual_semantics(selected_script, asset_plan):
    """Reject positive exterior requests while allowing explicit deny rules."""

    matches = []
    for path, text in _massage_visual_texts(selected_script, asset_plan):
        for clause in _MASSAGE_VISUAL_CLAUSE_RE.split(text):
            clause = clause.strip()
            if not clause:
                continue
            for term in _MASSAGE_FORBIDDEN_EXTERIOR_TERMS:
                for found in re.finditer(re.escape(term), clause):
                    if _term_is_negated(clause, found.start(), found.end()):
                        continue
                    matches.append({
                        "path": path,
                        "term": term,
                        "text": clause[:240],
                    })
    return {
        "ready": not matches,
        "errors": (
            []
            if not matches
            else [{
                "code": "massage_template_exterior_visual_forbidden",
                "message": (
                    "按摩自动模板只能使用已确认的护理室画面，不能包含门头、"
                    "入口、外景或招牌等视觉要求"
                ),
                "matches": matches,
            }]
        ),
        "matches": matches,
    }


def validate_massage_quick_template_visual_semantics(selected_script, asset_plan):
    result = inspect_massage_quick_template_visual_semantics(
        selected_script,
        asset_plan,
    )
    if result["errors"]:
        first = result["errors"][0]
        raise GroupBuyWorkspaceError(
            first["code"],
            first["message"],
            details={"matches": first["matches"]},
        )
    return result


def _positive_id(value):
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _requested_id(source, keys, *, code, message):
    raw = next(
        (source.get(key) for key in keys if source.get(key) not in (None, "")),
        None,
    )
    if raw is None:
        return None
    parsed = _positive_id(raw)
    if not parsed:
        raise GroupBuyWorkspaceError(code, message)
    return parsed


def _string_list(value, *, limit=20):
    if not isinstance(value, list):
        return []
    result = []
    for raw in value:
        item = _text(raw, limit=160)
        if item and item not in result:
            result.append(item)
        if len(result) >= limit:
            break
    return result


def _deterministic_store_draft(value):
    if isinstance(value, str):
        source_text = _text(value, limit=1000)
        match = _STORE_NAME_RE.search(source_text)
        fallback_name = re.split(r"[，,。；;\n]", source_text, maxsplit=1)[0]
        return {
            "requested_id": None,
            "name": _text(match.group(1) if match else fallback_name, limit=60),
            "city": "",
            "industry": "",
            "main_project": "",
            "address": "",
            "description": source_text,
        }
    source = value if isinstance(value, dict) else {}
    return {
        "requested_id": _requested_id(
            source,
            ("requested_id", "id", "store_id"),
            code="store_id_invalid",
            message="门店标识无效",
        ),
        "name": _text(source.get("name") or source.get("store_name"), limit=60),
        "city": _text(source.get("city"), limit=30),
        "industry": _text(source.get("industry"), limit=60),
        "main_project": _text(source.get("main_project"), limit=120),
        "address": _text(source.get("address"), limit=240),
        "description": _text(
            source.get("description") or source.get("store_brief"), limit=1000
        ),
    }


def _price_from_text(source_text, field):
    match = _PRICE_PATTERNS[field].search(source_text)
    return f"{match.group(1)}元" if match else ""


def _offer_name_from_text(source_text):
    prefix = re.split(
        r"(?:团购价|新客价|活动价|到手价|原价|现价|仅需|只要|[，,。；;\n])",
        source_text,
        maxsplit=1,
    )[0]
    return _text(prefix or source_text, limit=80)


def _deterministic_offer_draft(value):
    if isinstance(value, str):
        source_text = _text(value, limit=2000)
        duration = _DURATION_RE.search(source_text)
        return {
            "requested_id": None,
            "name": _offer_name_from_text(source_text),
            "source_text": source_text,
            "original_price": _price_from_text(source_text, "original_price"),
            "deal_price": _price_from_text(source_text, "deal_price"),
            "service_duration": (
                f"{duration.group(1)}{duration.group(2)}" if duration else ""
            ),
            "usage_limits": "",
            "validity_text": "",
            "default_cta": "",
            "service_items": [],
            "benefits": [],
            "target_customers": [],
            "selling_points": [],
            "platforms": ["douyin", "meituan"],
        }
    source = value if isinstance(value, dict) else {}
    source_text = _text(
        source.get("source_text") or source.get("offer_brief"), limit=2000
    )
    duration = _text(
        source.get("service_duration") or source.get("duration"), limit=80
    )
    return {
        "requested_id": _requested_id(
            source,
            ("requested_id", "id", "offer_id"),
            code="offer_id_invalid",
            message="团购项目标识无效",
        ),
        "name": _text(
            source.get("name") or source.get("offer_name"), limit=80
        ) or _offer_name_from_text(source_text),
        "source_text": source_text,
        "original_price": _text(source.get("original_price"), limit=80)
        or _price_from_text(source_text, "original_price"),
        "deal_price": _text(
            source.get("deal_price") or source.get("price"), limit=80
        ) or _price_from_text(source_text, "deal_price"),
        "service_duration": duration
        or (
            f"{match.group(1)}{match.group(2)}"
            if (match := _DURATION_RE.search(source_text))
            else ""
        ),
        "usage_limits": _text(source.get("usage_limits"), limit=500),
        "validity_text": _text(source.get("validity_text"), limit=240),
        "default_cta": _text(source.get("default_cta"), limit=240),
        "service_items": _string_list(source.get("service_items")),
        "benefits": _string_list(source.get("benefits")),
        "target_customers": _string_list(source.get("target_customers")),
        "selling_points": _string_list(source.get("selling_points")),
        "platforms": _string_list(source.get("platforms"))
        or ["douyin", "meituan"],
    }


def _apply_organizer(store_draft, offer_draft, organizer, payload):
    if organizer is None:
        return store_draft, offer_draft, "deterministic"
    try:
        if callable(organizer):
            organized = organizer(_snapshot(payload))
        elif callable(getattr(organizer, "organize", None)):
            organized = organizer.organize(_snapshot(payload))
        else:
            raise TypeError("organizer must be callable")
    except GroupBuyWorkspaceError:
        raise
    except Exception as exc:
        raise GroupBuyWorkspaceError(
            "organizer_failed",
            "团购资料智能整理暂时失败，请检查原始内容后重试",
            details={"reason": str(exc)[:160]},
        ) from exc
    if not isinstance(organized, dict):
        raise GroupBuyWorkspaceError(
            "organizer_invalid_response", "团购资料智能整理结果格式无效"
        )
    store_overlay = organized.get("store")
    offer_overlay = organized.get("offer")
    if store_overlay is not None and not isinstance(store_overlay, dict):
        raise GroupBuyWorkspaceError(
            "organizer_invalid_response", "智能整理的门店资料格式无效"
        )
    if offer_overlay is not None and not isinstance(offer_overlay, dict):
        raise GroupBuyWorkspaceError(
            "organizer_invalid_response", "智能整理的团购资料格式无效"
        )

    requested_store_id = store_draft.get("requested_id")
    requested_offer_id = offer_draft.get("requested_id")
    # Empty organizer values mean “no model-backed extraction”, not “erase the
    # safe deterministic value”.  This is especially important for an existing
    # store selected by ID, where no private store prose is sent to the model.
    merged_store = {
        **store_draft,
        **{
            key: value for key, value in (store_overlay or {}).items()
            if value not in (None, "", [])
        },
    }
    merged_offer = {
        **offer_draft,
        **{
            key: value for key, value in (offer_overlay or {}).items()
            if value not in (None, "", [])
        },
    }
    # Identity is resolved by this service, never trusted to the organizer.
    merged_store.pop("id", None)
    merged_store.pop("store_id", None)
    merged_offer.pop("id", None)
    merged_offer.pop("offer_id", None)
    merged_store["requested_id"] = requested_store_id
    merged_offer["requested_id"] = requested_offer_id
    return (
        _deterministic_store_draft(merged_store),
        _deterministic_offer_draft(merged_offer),
        "injected_organizer",
    )


def _store_by_id(stores, store_id):
    return next(
        (
            item
            for item in stores
            if isinstance(item, dict) and _positive_id(item.get("id")) == store_id
        ),
        None,
    )


def _offer_by_id(offers, offer_id):
    return next(
        (
            item
            for item in offers
            if isinstance(item, dict) and _positive_id(item.get("id")) == offer_id
        ),
        None,
    )


def _exact_store_match(draft, stores, user_id):
    name = _identity(draft.get("name"))
    city = _identity(draft.get("city"))
    if not name:
        return None, False
    matches = [
        item
        for item in stores
        if isinstance(item, dict)
        and _positive_id(item.get("user_id")) == user_id
        and _identity(item.get("name")) == name
        and (not city or _identity(item.get("city")) == city)
    ]
    if len(matches) == 1:
        return matches[0], False
    return None, len(matches) > 1


def _exact_offer_match(draft, offers, store_id):
    name = _identity(draft.get("name"))
    if not name or not store_id:
        return None, False
    matches = [
        item
        for item in offers
        if isinstance(item, dict)
        and _positive_id(item.get("store_id")) == store_id
        and _identity(item.get("name")) == name
        and str(item.get("status") or "active").strip().lower() == "active"
    ]
    if len(matches) == 1:
        return matches[0], False
    return None, len(matches) > 1


def _looks_similar(left, right):
    left_id = _identity(left)
    right_id = _identity(right)
    if not left_id or not right_id:
        return False
    if left_id == right_id:
        return True
    shorter, longer = sorted((left_id, right_id), key=len)
    if len(shorter) >= 4 and shorter in longer:
        return True
    return SequenceMatcher(None, left_id, right_id).ratio() >= 0.78


def _possible_store_duplicates(draft, stores, user_id):
    city = _identity(draft.get("city"))
    result = []
    for item in stores:
        if not isinstance(item, dict) or _positive_id(item.get("user_id")) != user_id:
            continue
        item_city = _identity(item.get("city"))
        if city and item_city and city != item_city:
            continue
        if _looks_similar(draft.get("name"), item.get("name")):
            result.append(
                {
                    "id": _positive_id(item.get("id")),
                    "name": _text(item.get("name"), limit=60),
                    "city": _text(item.get("city"), limit=30),
                }
            )
    return result


def _possible_offer_duplicates(draft, offers, store_id):
    return [
        {
            "id": _positive_id(item.get("id")),
            "name": _text(item.get("name"), limit=80),
            "status": _text(item.get("status") or "active", limit=20),
        }
        for item in offers
        if isinstance(item, dict)
        and _positive_id(item.get("store_id")) == store_id
        and _looks_similar(draft.get("name"), item.get("name"))
    ]


def _store_resolution(draft, stores, user_id):
    requested_id = draft.get("requested_id")
    if requested_id:
        store = _store_by_id(stores, requested_id)
        if not store:
            raise GroupBuyWorkspaceError("store_not_found", "所选门店不存在或已失效")
        if _positive_id(store.get("user_id")) != user_id:
            raise GroupBuyWorkspaceError("store_not_owned", "不能使用其他账号的门店")
        return {"resolution": "existing", "record": _snapshot(store)}
    existing, ambiguous = _exact_store_match(draft, stores, user_id)
    if ambiguous:
        raise GroupBuyWorkspaceError(
            "ambiguous_store_match", "存在多个同名门店，请明确选择其中一家"
        )
    if existing:
        return {"resolution": "existing", "record": _snapshot(existing)}
    if not _text(draft.get("name"), limit=60):
        raise GroupBuyWorkspaceError("store_name_required", "请填写门店名称")
    proposal = {key: _snapshot(value) for key, value in draft.items() if key != "requested_id"}
    return {"resolution": "proposal", "proposal": proposal}


def _offer_resolution(draft, offers, store_resolution):
    store = store_resolution.get("record") or {}
    store_id = _positive_id(store.get("id"))
    requested_id = draft.get("requested_id")
    if requested_id:
        offer = _offer_by_id(offers, requested_id)
        if not offer:
            raise GroupBuyWorkspaceError("offer_not_found", "所选团购项目不存在或已失效")
        if not store_id:
            raise GroupBuyWorkspaceError(
                "offer_store_unresolved", "请先确认团购项目所属门店"
            )
        if _positive_id(offer.get("store_id")) != store_id:
            raise GroupBuyWorkspaceError(
                "offer_store_mismatch", "团购项目不属于当前门店"
            )
        if str(offer.get("status") or "active").strip().lower() != "active":
            raise GroupBuyWorkspaceError("offer_inactive", "所选团购项目已停用")
        return {"resolution": "existing", "record": _snapshot(offer)}
    existing, ambiguous = _exact_offer_match(draft, offers, store_id)
    if ambiguous:
        raise GroupBuyWorkspaceError(
            "ambiguous_offer_match", "当前门店存在多个同名团购项目，请明确选择"
        )
    if existing:
        return {"resolution": "existing", "record": _snapshot(existing)}
    if not _text(draft.get("name"), limit=80):
        raise GroupBuyWorkspaceError("offer_name_required", "请填写团购项目名称")
    proposal = {key: _snapshot(value) for key, value in draft.items() if key != "requested_id"}
    return {"resolution": "proposal", "proposal": proposal}


def _recognition_warnings(store_result, offer_result, stores, offers, user_id):
    warnings = []
    if store_result.get("resolution") == "proposal":
        candidates = _possible_store_duplicates(
            store_result["proposal"], stores, user_id
        )
        if candidates:
            warnings.append(
                {
                    "code": "possible_duplicate_store",
                    "message": "发现名称相近的门店，确认前请检查是否应复用已有门店",
                    "candidates": candidates,
                }
            )
    store_id = _positive_id((store_result.get("record") or {}).get("id"))
    if offer_result.get("resolution") == "proposal" and store_id:
        candidates = _possible_offer_duplicates(
            offer_result["proposal"], offers, store_id
        )
        if candidates:
            warnings.append(
                {
                    "code": "possible_duplicate_offer",
                    "message": "发现名称相近的团购项目，确认前请检查是否应复用已有项目",
                    "candidates": candidates,
                }
            )
    return warnings


def recognize_group_buy_workspace(
    user_id,
    store_input,
    offer_input,
    *,
    stores,
    offers,
    organizer=None,
):
    """Recognize existing records or return a proposal without writing data."""

    user_id = _positive_id(user_id)
    if not user_id:
        raise GroupBuyWorkspaceError("user_id_invalid", "商家账号标识无效")
    store_rows = list(stores) if isinstance(stores, (list, tuple)) else []
    offer_rows = list(offers) if isinstance(offers, (list, tuple)) else []
    store_draft = _deterministic_store_draft(store_input)
    offer_draft = _deterministic_offer_draft(offer_input)
    owned_store_ids = {
        _positive_id(item.get("id"))
        for item in store_rows
        if isinstance(item, dict) and _positive_id(item.get("user_id")) == user_id
    }
    organizer_payload = {
        "schema_version": WORKSPACE_SCHEMA_VERSION,
        "store_input": _snapshot(store_input),
        "offer_input": _snapshot(offer_input),
        "known_stores": _snapshot(
            [item for item in store_rows if item.get("user_id") == user_id]
        ),
        "known_offers": _snapshot(
            [
                item
                for item in offer_rows
                if isinstance(item, dict)
                and _positive_id(item.get("store_id")) in owned_store_ids
            ]
        ),
    }
    store_draft, offer_draft, source = _apply_organizer(
        store_draft, offer_draft, organizer, organizer_payload
    )
    store_result = _store_resolution(store_draft, store_rows, user_id)
    offer_result = _offer_resolution(offer_draft, offer_rows, store_result)
    warnings = _recognition_warnings(
        store_result, offer_result, store_rows, offer_rows, user_id
    )
    return {
        "schema_version": WORKSPACE_SCHEMA_VERSION,
        "kind": "group_buy_workspace_recognition",
        "domain": GROUP_BUY_DOMAIN,
        "user_id": user_id,
        "organization_source": source,
        "requires_confirmation": True,
        "has_new_proposal": any(
            item.get("resolution") == "proposal"
            for item in (store_result, offer_result)
        ),
        "store": store_result,
        "offer": offer_result,
        "warnings": warnings,
    }


def _validate_recognition(recognition, user_id):
    if not isinstance(recognition, dict):
        raise GroupBuyWorkspaceError(
            "recognition_invalid", "待确认的团购识别结果格式无效"
        )
    if recognition.get("schema_version") != WORKSPACE_SCHEMA_VERSION:
        raise GroupBuyWorkspaceError(
            "recognition_version_unsupported", "待确认的团购识别结果版本不受支持"
        )
    if recognition.get("kind") != "group_buy_workspace_recognition":
        raise GroupBuyWorkspaceError(
            "recognition_invalid", "待确认的团购识别结果类型无效"
        )
    if _positive_id(recognition.get("user_id")) != user_id:
        raise GroupBuyWorkspaceError(
            "recognition_user_mismatch", "这份识别结果不属于当前账号"
        )


def _current_store_from_recognition(selection, stores, user_id):
    if not isinstance(selection, dict):
        raise GroupBuyWorkspaceError("recognition_invalid", "门店识别结果缺失")
    if selection.get("resolution") == "existing":
        store_id = _positive_id((selection.get("record") or {}).get("id"))
        store = _store_by_id(stores, store_id)
        if not store:
            raise GroupBuyWorkspaceError("store_not_found", "所选门店不存在或已失效")
        if _positive_id(store.get("user_id")) != user_id:
            raise GroupBuyWorkspaceError("store_not_owned", "不能使用其他账号的门店")
        return store, None
    if selection.get("resolution") != "proposal":
        raise GroupBuyWorkspaceError("recognition_invalid", "门店识别状态无效")
    proposal = selection.get("proposal")
    if not isinstance(proposal, dict) or not _text(proposal.get("name"), limit=60):
        raise GroupBuyWorkspaceError("store_name_required", "请填写门店名称")
    existing, ambiguous = _exact_store_match(proposal, stores, user_id)
    if ambiguous:
        raise GroupBuyWorkspaceError(
            "ambiguous_store_match", "存在多个同名门店，请明确选择其中一家"
        )
    return existing, _snapshot(proposal) if not existing else None


def _current_offer_from_recognition(selection, offers, store_id):
    if not isinstance(selection, dict):
        raise GroupBuyWorkspaceError("recognition_invalid", "团购识别结果缺失")
    if selection.get("resolution") == "existing":
        offer_id = _positive_id((selection.get("record") or {}).get("id"))
        offer = _offer_by_id(offers, offer_id)
        if not offer:
            raise GroupBuyWorkspaceError("offer_not_found", "所选团购项目不存在或已失效")
        if _positive_id(offer.get("store_id")) != store_id:
            raise GroupBuyWorkspaceError(
                "offer_store_mismatch", "团购项目不属于当前门店"
            )
        if str(offer.get("status") or "active").strip().lower() != "active":
            raise GroupBuyWorkspaceError("offer_inactive", "所选团购项目已停用")
        return offer, None
    if selection.get("resolution") != "proposal":
        raise GroupBuyWorkspaceError("recognition_invalid", "团购识别状态无效")
    proposal = selection.get("proposal")
    if not isinstance(proposal, dict) or not _text(proposal.get("name"), limit=80):
        raise GroupBuyWorkspaceError("offer_name_required", "请填写团购项目名称")
    existing, ambiguous = _exact_offer_match(proposal, offers, store_id)
    if ambiguous:
        raise GroupBuyWorkspaceError(
            "ambiguous_offer_match", "当前门店存在多个同名团购项目，请明确选择"
        )
    return existing, _snapshot(proposal) if not existing else None


def build_creation_run_preset_context(store, offer):
    """Freeze only the group-buy input needed to start the existing run flow."""

    if not isinstance(store, dict) or not isinstance(offer, dict):
        raise GroupBuyWorkspaceError(
            "confirmed_records_invalid", "已确认的门店或团购项目格式无效"
        )
    store_id = _positive_id(store.get("id"))
    offer_id = _positive_id(offer.get("id"))
    if not store_id or not offer_id:
        raise GroupBuyWorkspaceError(
            "confirmed_records_missing_id", "已确认的门店或团购项目尚未保存"
        )
    if _positive_id(offer.get("store_id")) != store_id:
        raise GroupBuyWorkspaceError(
            "offer_store_mismatch", "团购项目不属于已确认门店"
        )
    store_snapshot = {
        key: _snapshot(store.get(key))
        for key in (
            "id",
            "name",
            "city",
            "industry",
            "main_project",
            "address",
            "description",
        )
        if key in store
    }
    offer_snapshot = {
        key: _snapshot(offer.get(key))
        for key in (
            "id",
            "store_id",
            "version",
            "name",
            "source_text",
            "original_price",
            "deal_price",
            "service_duration",
            "usage_limits",
            "validity_text",
            "service_items",
            "benefits",
            "target_customers",
            "selling_points",
            "platforms",
        )
        if key in offer
    }
    return {
        "schema_version": WORKSPACE_SCHEMA_VERSION,
        "source": "group_buy_workspace",
        "domain": GROUP_BUY_DOMAIN,
        "store_id": store_id,
        "offer_id": offer_id,
        "offer_version": int(offer.get("version") or 1),
        "locked_input": {"store": store_snapshot, "offer": offer_snapshot},
    }


def confirm_group_buy_workspace(
    recognition,
    *,
    user_id,
    stores,
    offers,
    acknowledge_possible_duplicates=False,
    persist=None,
):
    """Confirm ownership/linkage, then optionally persist one atomic plan.

    ``persist`` is called at most once and only after all pre-write checks.  It
    receives ``{"store": {action, values}, "offer": {action, values}}`` and
    must return ``{"store": saved_store, "offer": saved_offer}``.
    """

    user_id = _positive_id(user_id)
    if not user_id:
        raise GroupBuyWorkspaceError("user_id_invalid", "商家账号标识无效")
    _validate_recognition(recognition, user_id)
    store_rows = list(stores) if isinstance(stores, (list, tuple)) else []
    offer_rows = list(offers) if isinstance(offers, (list, tuple)) else []

    store, store_proposal = _current_store_from_recognition(
        recognition.get("store"), store_rows, user_id
    )
    duplicate_warnings = []
    if store_proposal:
        candidates = _possible_store_duplicates(store_proposal, store_rows, user_id)
        if candidates:
            duplicate_warnings.append(
                {
                    "code": "possible_duplicate_store",
                    "message": "发现名称相近的门店",
                    "candidates": candidates,
                }
            )
    if duplicate_warnings and not acknowledge_possible_duplicates:
        raise GroupBuyWorkspaceError(
            "possible_duplicate_requires_confirmation",
            "发现疑似重复门店，请确认仍要新建，或改选已有门店",
            details={"warnings": duplicate_warnings},
        )

    store_id = _positive_id((store or {}).get("id"))
    if store_id:
        offer, offer_proposal = _current_offer_from_recognition(
            recognition.get("offer"), offer_rows, store_id
        )
        if offer_proposal:
            candidates = _possible_offer_duplicates(
                offer_proposal, offer_rows, store_id
            )
            if candidates:
                duplicate_warnings.append(
                    {
                        "code": "possible_duplicate_offer",
                        "message": "发现名称相近的团购项目",
                        "candidates": candidates,
                    }
                )
    else:
        selection = recognition.get("offer") or {}
        if selection.get("resolution") == "existing":
            raise GroupBuyWorkspaceError(
                "offer_store_unresolved", "新门店尚未保存，不能关联已有团购项目"
            )
        offer = None
        offer_proposal = _snapshot(selection.get("proposal"))
        if not isinstance(offer_proposal, dict) or not _text(
            offer_proposal.get("name"), limit=80
        ):
            raise GroupBuyWorkspaceError("offer_name_required", "请填写团购项目名称")

    if (
        len(duplicate_warnings) > (1 if store_proposal else 0)
        and not acknowledge_possible_duplicates
    ):
        raise GroupBuyWorkspaceError(
            "possible_duplicate_requires_confirmation",
            "发现疑似重复团购项目，请确认仍要新建，或改选已有项目",
            details={"warnings": duplicate_warnings},
        )

    store_plan = (
        {"action": "reuse", "values": _snapshot(store)}
        if store
        else {"action": "create", "values": _snapshot(store_proposal)}
    )
    offer_values = _snapshot(offer or offer_proposal)
    if offer:
        offer_plan = {"action": "reuse", "values": offer_values}
    else:
        if store_id:
            offer_values["store_id"] = store_id
        offer_plan = {
            "action": "create",
            "values": offer_values,
            "store_id_from": "store.id",
        }
    persistence_plan = {
        "schema_version": WORKSPACE_SCHEMA_VERSION,
        "user_id": user_id,
        "store": store_plan,
        "offer": offer_plan,
    }
    needs_persistence = any(
        item["action"] == "create" for item in (store_plan, offer_plan)
    )
    if needs_persistence:
        if not callable(persist):
            raise GroupBuyWorkspaceError(
                "persistence_handler_required",
                "新门店或团购项目需要由现有数据层完成一次原子保存",
                details={"persistence_plan": persistence_plan},
            )
        try:
            persisted = persist(_snapshot(persistence_plan))
        except GroupBuyWorkspaceError:
            raise
        except Exception as exc:
            raise GroupBuyWorkspaceError(
                "persistence_failed",
                "门店与团购项目未能完成保存",
                details={"reason": str(exc)[:160]},
            ) from exc
        if not isinstance(persisted, dict):
            raise GroupBuyWorkspaceError(
                "persistence_result_invalid", "数据层返回的保存结果格式无效"
            )
        store = persisted.get("store") or store
        offer = persisted.get("offer") or offer

    store = _snapshot(store)
    offer = _snapshot(offer)
    if not isinstance(store, dict) or not _positive_id(store.get("id")):
        raise GroupBuyWorkspaceError(
            "persisted_store_invalid", "已保存门店缺少有效标识"
        )
    if _positive_id(store.get("user_id")) != user_id:
        raise GroupBuyWorkspaceError(
            "store_not_owned", "保存结果中的门店不属于当前账号"
        )
    expected_store_id = _positive_id(store_plan["values"].get("id"))
    if (
        store_plan["action"] == "reuse"
        and _positive_id(store.get("id")) != expected_store_id
    ):
        raise GroupBuyWorkspaceError(
            "persistence_result_invalid", "数据层改变了已确认的门店选择"
        )
    if not isinstance(offer, dict) or not _positive_id(offer.get("id")):
        raise GroupBuyWorkspaceError(
            "persisted_offer_invalid", "已保存团购项目缺少有效标识"
        )
    if _positive_id(offer.get("store_id")) != _positive_id(store.get("id")):
        raise GroupBuyWorkspaceError(
            "offer_store_mismatch", "保存结果中的团购项目未关联到已确认门店"
        )
    expected_offer_id = _positive_id(offer_plan["values"].get("id"))
    if (
        offer_plan["action"] == "reuse"
        and _positive_id(offer.get("id")) != expected_offer_id
    ):
        raise GroupBuyWorkspaceError(
            "persistence_result_invalid", "数据层改变了已确认的团购项目选择"
        )
    if str(offer.get("status") or "active").strip().lower() != "active":
        raise GroupBuyWorkspaceError("offer_inactive", "已确认团购项目不可用")

    return {
        "schema_version": WORKSPACE_SCHEMA_VERSION,
        "kind": "group_buy_workspace_confirmation",
        "status": "confirmed",
        "domain": GROUP_BUY_DOMAIN,
        "user_id": user_id,
        "store": store,
        "offer": offer,
        "duplicate_warnings_acknowledged": bool(duplicate_warnings),
        "preset_context": build_creation_run_preset_context(store, offer),
    }


def massage_quick_template_applicability(store, offer):
    """Return deterministic applicability; no model call or persistence."""

    if not isinstance(store, dict) or not isinstance(offer, dict):
        return {
            "template_id": MASSAGE_QUICK_TEMPLATE_ID,
            "version_id": MASSAGE_QUICK_TEMPLATE_VERSION,
            "applicable": False,
            "reasons": [
                {
                    "code": "massage_context_invalid",
                    "message": "门店与团购资料不完整",
                }
            ],
        }
    if str(offer.get("status") or "active").strip().lower() != "active":
        reasons = [{"code": "offer_inactive", "message": "团购项目已停用"}]
    else:
        haystack = " ".join(
            _text(value)
            for value in (
                store.get("name"),
                store.get("industry"),
                store.get("main_project"),
                store.get("description"),
                offer.get("name"),
                offer.get("source_text"),
                *(offer.get("service_items") or []),
            )
        )
        reasons = [] if any(signal in haystack for signal in _MASSAGE_SIGNALS) else [
            {
                "code": "massage_signal_missing",
                "message": "当前门店与团购资料未体现按摩或推拿服务",
            }
        ]
    return {
        "template_id": MASSAGE_QUICK_TEMPLATE_ID,
        "version_id": MASSAGE_QUICK_TEMPLATE_VERSION,
        "applicable": not reasons,
        "reasons": reasons,
        "required_slots": [
            {
                "slot_id": "presenter_person",
                "kind": "person",
                "requires": ["same_store", "active", "authorized"],
            },
            {
                "slot_id": "service_room",
                "kind": "scene",
                "requires": ["same_store", "active", "scene_role=service_room"],
            },
            {
                "slot_id": "reference_voice",
                "kind": "voice",
                "requires": ["same_user", "same_store", "active", "consent"],
            },
        ],
    }


def _has_consent(record):
    return bool(
        record.get("consent_checked") is True
        or record.get("consent_confirmed") is True
        or str(record.get("consent_status") or "").strip().lower()
        in _AUTHORIZED_CONSENT_STATUSES
    )


def _slot_error(errors, slot_id, code, message):
    errors.append({"slot_id": slot_id, "code": code, "message": message})


def inspect_massage_quick_template_assets(
    *,
    user_id,
    store,
    assets,
    voice_assets,
    person_asset_id,
    service_room_asset_id,
    voice_asset_id,
):
    """Inspect every required slot and return all actionable errors."""

    user_id = _positive_id(user_id)
    store_id = _positive_id((store or {}).get("id")) if isinstance(store, dict) else None
    errors = []
    if not user_id or not store_id:
        _slot_error(
            errors,
            "workspace",
            "massage_context_invalid",
            "门店或商家账号标识无效",
        )
    elif _positive_id(store.get("user_id")) != user_id:
        _slot_error(
            errors, "workspace", "store_not_owned", "不能使用其他账号的门店"
        )

    asset_rows = list(assets) if isinstance(assets, (list, tuple)) else []
    voice_rows = (
        list(voice_assets) if isinstance(voice_assets, (list, tuple)) else []
    )
    person_id = _positive_id(person_asset_id)
    room_id = _positive_id(service_room_asset_id)
    voice_id = _positive_id(voice_asset_id)

    person = (
        next(
            (
                item
                for item in asset_rows
                if isinstance(item, dict)
                and _positive_id(item.get("id")) == person_id
            ),
            None,
        )
        if person_id
        else None
    )
    if not person:
        _slot_error(
            errors,
            "presenter_person",
            "person_asset_not_found",
            "请选择一张已授权的店长或角色图片",
        )
    elif _positive_id(person.get("store_id")) != store_id:
        _slot_error(
            errors,
            "presenter_person",
            "person_asset_wrong_store",
            "人物图片不属于当前门店",
        )
    elif person.get("kind") != "person":
        _slot_error(
            errors,
            "presenter_person",
            "person_asset_kind_invalid",
            "所选素材不是人物图片",
        )
    elif (
        str(person.get("status") or "normal").strip().lower()
        not in _USABLE_IMAGE_ASSET_STATUSES
    ):
        _slot_error(
            errors,
            "presenter_person",
            "person_asset_inactive",
            "人物图片已停用",
        )
    elif not _has_consent(person):
        _slot_error(
            errors,
            "presenter_person",
            "person_consent_required",
            "人物图片尚未确认使用授权",
        )

    room = (
        next(
            (
                item
                for item in asset_rows
                if isinstance(item, dict)
                and _positive_id(item.get("id")) == room_id
            ),
            None,
        )
        if room_id
        else None
    )
    if not room:
        _slot_error(
            errors,
            "service_room",
            "service_room_asset_not_found",
            "请选择护理室、项目房或包间图片",
        )
    elif _positive_id(room.get("store_id")) != store_id:
        _slot_error(
            errors,
            "service_room",
            "service_room_asset_wrong_store",
            "护理室图片不属于当前门店",
        )
    elif room.get("kind") != "scene":
        _slot_error(
            errors,
            "service_room",
            "service_room_asset_kind_invalid",
            "所选素材不是门店场景图片",
        )
    elif (
        str(room.get("status") or "normal").strip().lower()
        not in _USABLE_IMAGE_ASSET_STATUSES
    ):
        _slot_error(
            errors,
            "service_room",
            "service_room_asset_inactive",
            "护理室图片已停用",
        )
    elif room.get("scene_role") == "storefront":
        _slot_error(
            errors,
            "service_room",
            "storefront_cannot_replace_service_room",
            "门头图不能替代护理室、项目房或包间图片",
        )
    elif room.get("scene_role") != "service_room":
        _slot_error(
            errors,
            "service_room",
            "service_room_scene_required",
            "所选场景必须标记为项目房或包间",
        )

    voice = (
        next(
            (
                item
                for item in voice_rows
                if isinstance(item, dict)
                and _positive_id(item.get("id")) == voice_id
            ),
            None,
        )
        if voice_id
        else None
    )
    if not voice:
        _slot_error(
            errors,
            "reference_voice",
            "voice_asset_not_found",
            "请选择一段已授权的角色参考声音",
        )
    elif _positive_id(voice.get("user_id")) != user_id:
        _slot_error(
            errors,
            "reference_voice",
            "voice_asset_not_owned",
            "参考声音不属于当前账号",
        )
    elif _positive_id(voice.get("store_id")) != store_id:
        _slot_error(
            errors,
            "reference_voice",
            "voice_asset_wrong_store",
            "参考声音不属于当前门店",
        )
    elif str(voice.get("status") or "").strip().lower() != "active":
        _slot_error(
            errors,
            "reference_voice",
            "voice_asset_inactive",
            "参考声音已停用",
        )
    elif str(voice.get("purpose") or "voice_style") != "voice_style":
        _slot_error(
            errors,
            "reference_voice",
            "voice_asset_purpose_invalid",
            "所选音频不是人物声音参考",
        )
    elif not _has_consent(voice):
        _slot_error(
            errors,
            "reference_voice",
            "voice_consent_required",
            "参考声音尚未确认使用授权",
        )

    return {
        "template_id": MASSAGE_QUICK_TEMPLATE_ID,
        "version_id": MASSAGE_QUICK_TEMPLATE_VERSION,
        "ready": not errors,
        "errors": errors,
        "bindings": (
            {
                "presenter_person_asset_id": person_id,
                "service_room_asset_id": room_id,
                "voice_asset_id": voice_id,
            }
            if not errors
            else {}
        ),
    }


def validate_massage_quick_template_assets(**kwargs):
    result = inspect_massage_quick_template_assets(**kwargs)
    if result["errors"]:
        first = result["errors"][0]
        raise GroupBuyWorkspaceError(
            first["code"],
            first["message"],
            details={"slot_id": first["slot_id"], "errors": result["errors"]},
        )
    return result


def build_massage_quick_template_preset_context(
    store,
    offer,
    *,
    user_id,
    assets,
    voice_assets,
    person_asset_id,
    service_room_asset_id,
    voice_asset_id,
):
    """Build an existing-CreationRun preset; never creates a video task."""

    applicability = massage_quick_template_applicability(store, offer)
    if not applicability["applicable"]:
        first = applicability["reasons"][0]
        raise GroupBuyWorkspaceError(
            first["code"], first["message"], details={"reasons": applicability["reasons"]}
        )
    validation = validate_massage_quick_template_assets(
        user_id=user_id,
        store=store,
        assets=assets,
        voice_assets=voice_assets,
        person_asset_id=person_asset_id,
        service_room_asset_id=service_room_asset_id,
        voice_asset_id=voice_asset_id,
    )
    context = build_creation_run_preset_context(store, offer)
    bindings = validation["bindings"]
    context["template_preset"] = {
        "template_id": MASSAGE_QUICK_TEMPLATE_ID,
        "version_id": MASSAGE_QUICK_TEMPLATE_VERSION,
        "asset_bindings": [
            {
                "slot_id": "presenter_person",
                "kind": "person",
                "asset_id": bindings["presenter_person_asset_id"],
            },
            {
                "slot_id": "service_room",
                "kind": "scene",
                "asset_id": bindings["service_room_asset_id"],
                "required_scene_role": "service_room",
            },
            {
                "slot_id": "reference_voice",
                "kind": "voice",
                "voice_asset_id": bindings["voice_asset_id"],
                "requires_consent": True,
            },
        ],
        "rules": {
            "storefront_can_replace_service_room": False,
            "person_requires_authorization": True,
            "voice_requires_active_consent": True,
        },
    }
    return context
