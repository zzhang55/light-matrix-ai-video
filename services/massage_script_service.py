"""Evidence-adaptive contract for regular local-life store scripts.

This service owns the current massage-specific generation contract, direction
selection, and structural normalization.  The text model owns the public
copy.  Before material selection, local code only compiles a neutral preview
structure so copy generation is not coupled to storyboard planning.
"""

from __future__ import annotations

import copy
import hashlib
import json
from functools import lru_cache
from pathlib import Path
import re


MASSAGE_SCRIPT_STRATEGY_ID = "massage-local-life-script-factory"
MASSAGE_SCRIPT_STRATEGY_VERSION = "4.6.0"
MASSAGE_SCRIPT_CONTRACT_PATH = Path(__file__).with_name(
    "massage_script_contract.json"
)
# Keep the persisted pack identifier stable so existing CreationRun records can
# still be read. Strategy metadata carries the generation contract version.
MASSAGE_C_END_SCRIPT_PACK = "massage_c_end_v2"
LEGACY_MASSAGE_C_END_SCRIPT_PACK = "massage_c_end_v1"
MASSAGE_SCRIPT_CANDIDATE_COUNT = 3
_ALLOWED_ASSET_KINDS = {"person", "scene", "product"}
_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_VISIBLE_PERSON_PATTERN = re.compile(
    r"(?:真人手部|人物手部|一只手|双手|身体|背影|侧脸|人影|"
    r"人物倒影|真人倒影|看向镜头|面对镜头|抬手|点头|微笑|"
    r"推门进入|走入画面|站在镜头|坐在镜头|递出|接过)"
)
_VISIBLE_PERSON_ROLE_PATTERN = re.compile(
    r"(?:(?:顾客|客人|工作人员|店员|老板|店长|技师|按摩师|"
    r"服务人员|真人|人物)[^，。；\n]{0,12}"
    r"(?:出镜|入镜|出现|可见|进入画面|走入画面|走进画面|"
    r"站在镜头|坐在镜头|推门|抬手|点头|微笑|递出|接过|"
    r"转身|回头|看向镜头)|"
    r"(?:镜头|画面)(?:中|里|内)?"
    r"(?:出现|可见|拍到|看见|带出|进入)[^，。；\n]{0,8}"
    r"(?:顾客|客人|工作人员|店员|老板|店长|技师|按摩师|"
    r"服务人员|真人|人物))"
)
_OFFSCREEN_PERSON_CONTEXT_PATTERNS = (
    re.compile(
        r"(?:顾客|客人|工作人员|店员|老板|店长|技师|按摩师|"
        r"服务人员|真人|人物)[^，。；\n]{0,12}"
        r"(?:画外音|画外声音|声音|口播|对白)"
    ),
    re.compile(
        r"(?:画外音|画外声音|声音|口播|对白)[^，。；\n]{0,12}"
        r"(?:顾客|客人|工作人员|店员|老板|店长|技师|按摩师|"
        r"服务人员|真人|人物)"
    ),
)


def _text(value):
    return str(value or "").strip()


def _text_list(value):
    if not isinstance(value, list):
        return []
    result = []
    for raw in value:
        item = _text(raw)
        if item and item not in result:
            result.append(item)
    return result


def _positive_int_list(value):
    if not isinstance(value, list):
        return []
    result = []
    for raw in value:
        try:
            item = int(raw or 0)
        except (TypeError, ValueError) as exc:
            raise ValueError("素材证据 ID 无效") from exc
        if item <= 0:
            raise ValueError("素材证据 ID 必须大于 0")
        if item not in result:
            result.append(item)
    return result


@lru_cache(maxsize=1)
def load_massage_script_contract():
    """Load and validate the contract consumed by the live generator."""
    contract = json.loads(
        MASSAGE_SCRIPT_CONTRACT_PATH.read_text(encoding="utf-8")
    )
    if contract.get("strategy_id") != MASSAGE_SCRIPT_STRATEGY_ID:
        raise ValueError("按摩脚本生成合同的 strategy_id 不匹配")
    if contract.get("strategy_version") != MASSAGE_SCRIPT_STRATEGY_VERSION:
        raise ValueError("按摩脚本生成合同的版本不匹配")
    if contract.get("script_pack_type") != MASSAGE_C_END_SCRIPT_PACK:
        raise ValueError("按摩脚本生成合同的脚本包版本不匹配")
    if (
        int(contract.get("candidate_count") or 0)
        != MASSAGE_SCRIPT_CANDIDATE_COUNT
    ):
        raise ValueError("按摩脚本生成合同的候选数量不匹配")
    lenses = contract.get("creative_lenses")
    if not isinstance(lenses, list) or len(lenses) < 7:
        raise ValueError("按摩脚本生成合同需要足够的动态创意镜头池")
    required_fields = {
        "route_id",
        "direction_type",
        "instruction",
        "copy_brief",
        "base_route_id",
    }
    route_ids = []
    for lens in lenses:
        if not isinstance(lens, dict) or not required_fields.issubset(lens):
            raise ValueError("按摩脚本生成合同的创意镜头字段不完整")
        route_id = _text(lens.get("route_id"))
        if not _ID_PATTERN.fullmatch(route_id):
            raise ValueError("按摩脚本生成合同的 route_id 无效")
        if route_id in route_ids:
            raise ValueError("按摩脚本生成合同的 route_id 不能重复")
        route_ids.append(route_id)
        for field in ("requires_any", "boost_tags"):
            if field in lens and not isinstance(lens.get(field), list):
                raise ValueError(f"按摩脚本生成合同的 {field} 必须是数组")
    visual_routes = contract.get("visual_routes")
    if (
        not isinstance(visual_routes, list)
        or len(visual_routes) != MASSAGE_SCRIPT_CANDIDATE_COUNT
    ):
        raise ValueError("按摩脚本生成合同需要三条独立视觉路线")
    visual_route_ids = []
    visual_grammar_ids = []
    required_visual_route_fields = {
        "visual_route_id",
        "name",
        "visual_grammar_id",
        "event_types",
        "diversity_rule",
        "service_visual_budget",
        "non_service_event_pool",
        "director_event_blueprint",
        "visual_subject",
        "creative_mechanism",
        "creative_event",
        "interaction_trigger",
        "emotional_turn",
        "why_this_works",
        "camera_grammar",
        "ending_payoff",
        "model_visual_sequence",
        "beats",
    }
    for visual_route in visual_routes:
        if (
            not isinstance(visual_route, dict)
            or not required_visual_route_fields.issubset(visual_route)
        ):
            raise ValueError("按摩脚本生成合同的视觉路线字段不完整")
        visual_route_id = _text(visual_route.get("visual_route_id"))
        if not _ID_PATTERN.fullmatch(visual_route_id):
            raise ValueError("按摩脚本生成合同的 visual_route_id 无效")
        if visual_route_id in visual_route_ids:
            raise ValueError("按摩脚本生成合同的 visual_route_id 不能重复")
        visual_route_ids.append(visual_route_id)
        visual_grammar_id = _text(visual_route.get("visual_grammar_id"))
        if (
            not _ID_PATTERN.fullmatch(visual_grammar_id)
            or visual_grammar_id in visual_grammar_ids
        ):
            raise ValueError("按摩脚本生成合同的视觉语法标识无效或重复")
        visual_grammar_ids.append(visual_grammar_id)
        event_types = visual_route.get("event_types")
        if not isinstance(event_types, list) or len(event_types) < 3:
            raise ValueError("每条视觉路线必须包含至少三种事件类型")
        if not isinstance(visual_route.get("non_service_event_pool"), list):
            raise ValueError("每条视觉路线必须包含非服务事件池")
        if len(visual_route.get("director_event_blueprint") or []) != 5:
            raise ValueError("每条视觉路线必须包含五个导演事件蓝图")
        beats = visual_route.get("beats")
        if not isinstance(beats, list) or len(beats) != 3:
            raise ValueError("每条视觉路线必须包含三个粗节拍")
        beat_ids = []
        for beat in beats:
            if not isinstance(beat, dict) or not {
                "beat_id", "narrative_role", "purpose", "visual",
                "primary_action", "camera",
            }.issubset(beat):
                raise ValueError("视觉路线粗节拍字段不完整")
            beat_id = _text(beat.get("beat_id"))
            if not _ID_PATTERN.fullmatch(beat_id) or beat_id in beat_ids:
                raise ValueError("视觉路线粗节拍标识无效或重复")
            beat_ids.append(beat_id)
    cta_routes = contract.get("cta_routes")
    if (
        not isinstance(cta_routes, list)
        or len(cta_routes) != MASSAGE_SCRIPT_CANDIDATE_COUNT
    ):
        raise ValueError("按摩脚本生成合同需要三条独立结尾路线")
    cta_route_ids = []
    for cta_route in cta_routes:
        if not isinstance(cta_route, dict) or not {
            "cta_route_id", "name", "instruction",
            "required_signal_groups", "forbidden_platform_terms",
        }.issubset(cta_route):
            raise ValueError("按摩脚本生成合同的结尾路线字段不完整")
        cta_route_id = _text(cta_route.get("cta_route_id"))
        if not _ID_PATTERN.fullmatch(cta_route_id):
            raise ValueError("按摩脚本生成合同的 cta_route_id 无效")
        if cta_route_id in cta_route_ids:
            raise ValueError("按摩脚本生成合同的 cta_route_id 不能重复")
        cta_route_ids.append(cta_route_id)
        signal_groups = cta_route.get("required_signal_groups")
        if (
            not isinstance(signal_groups, list)
            or not signal_groups
            or any(not _text_list(group) for group in signal_groups)
        ):
            raise ValueError("结尾路线必须声明明确行动信号")
        if not isinstance(cta_route.get("forbidden_platform_terms"), list):
            raise ValueError("结尾路线禁用平台词必须是数组")
    if not _text_list(contract.get("cta_forbidden_phrases")):
        raise ValueError("按摩脚本生成合同必须声明空泛结尾禁用词")
    return contract


_MASSAGE_SCRIPT_CONTRACT = load_massage_script_contract()
_MASSAGE_QUALITY_GATE = _MASSAGE_SCRIPT_CONTRACT.get("quality_gate") or {}
_ALLOWED_NARRATIVE_ROLES = set(
    _text_list(_MASSAGE_QUALITY_GATE.get("allowed_narrative_roles"))
)
_ROUGH_STORYBOARD_STAGE = (
    _text(_MASSAGE_QUALITY_GATE.get("rough_storyboard_stage"))
    or "pre_material_rough"
)
MASSAGE_C_END_SCRIPT_ROUTES = tuple(
    {
        key: copy.deepcopy(route.get(key))
        for key in (
            "route_id",
            "direction_type",
            "instruction",
            "copy_brief",
            "base_route_id",
            "requires_any",
            "boost_tags",
            "base_priority",
        )
        if key in route
    }
    for route in _MASSAGE_SCRIPT_CONTRACT["creative_lenses"]
)
MASSAGE_ROUTE_IDS = tuple(
    route["route_id"] for route in MASSAGE_C_END_SCRIPT_ROUTES
)
MASSAGE_VISUAL_ROUTES = tuple(
    copy.deepcopy(route)
    for route in _MASSAGE_SCRIPT_CONTRACT["visual_routes"]
)
MASSAGE_VISUAL_ROUTE_IDS = tuple(
    route["visual_route_id"] for route in MASSAGE_VISUAL_ROUTES
)
MASSAGE_CTA_ROUTES = tuple(
    copy.deepcopy(route)
    for route in _MASSAGE_SCRIPT_CONTRACT["cta_routes"]
)
MASSAGE_CTA_ROUTE_IDS = tuple(
    route["cta_route_id"] for route in MASSAGE_CTA_ROUTES
)
MASSAGE_CTA_FORBIDDEN_PHRASES = tuple(
    _text_list(_MASSAGE_SCRIPT_CONTRACT["cta_forbidden_phrases"])
)


def massage_script_strategy_metadata():
    """Return strategy metadata persisted with newly generated scripts."""
    return {
        "id": MASSAGE_SCRIPT_STRATEGY_ID,
        "name": "按摩门店常规引流生成策略",
        "version": MASSAGE_SCRIPT_STRATEGY_VERSION,
        "contract_path": "services/massage_script_contract.json",
        "script_pack_type": MASSAGE_C_END_SCRIPT_PACK,
        "visual_route_count": len(MASSAGE_VISUAL_ROUTES),
        "cta_route_count": len(MASSAGE_CTA_ROUTES),
    }


def massage_visual_route(visual_route_id=None):
    """Return one visual grammar without consulting the copy route."""
    visual_route_id = _text(visual_route_id)
    route = next(
        (
            item for item in MASSAGE_VISUAL_ROUTES
            if item["visual_route_id"] == visual_route_id
        ),
        MASSAGE_VISUAL_ROUTES[0],
    )
    return copy.deepcopy(route)


def select_massage_visual_routes(*, selection_seed=""):
    """Select all visual routes in a seed-stable order independent of copy."""
    ranked = sorted(
        MASSAGE_VISUAL_ROUTES,
        key=lambda route: hashlib.sha256(
            f"{selection_seed}|visual|{route['visual_route_id']}".encode(
                "utf-8"
            )
        ).hexdigest(),
    )
    return tuple(copy.deepcopy(route) for route in ranked)


def massage_cta_route(cta_route_id=None):
    """Return one action-oriented ending task without fixed final copy."""
    cta_route_id = _text(cta_route_id)
    route = next(
        (
            item for item in MASSAGE_CTA_ROUTES
            if item["cta_route_id"] == cta_route_id
        ),
        MASSAGE_CTA_ROUTES[0],
    )
    return copy.deepcopy(route)


def select_massage_cta_routes(*, selection_seed=""):
    """Select all CTA tasks in a seed-stable order independent of copy."""
    ranked = sorted(
        MASSAGE_CTA_ROUTES,
        key=lambda route: hashlib.sha256(
            f"{selection_seed}|cta|{route['cta_route_id']}".encode(
                "utf-8"
            )
        ).hexdigest(),
    )
    return tuple(copy.deepcopy(route) for route in ranked)


def _offer_has_current_facts(offer):
    offer = offer if isinstance(offer, dict) else {}
    return bool(
        offer.get("id")
        or _text(offer.get("source_text"))
        or _text(offer.get("deal_price"))
        or _text(offer.get("original_price"))
        or _text(offer.get("service_duration"))
        or (
            isinstance(offer.get("components"), list)
            and any(
                isinstance(item, dict) and _text(item.get("name"))
                for item in offer.get("components")
            )
        )
        or _text_list(offer.get("service_items"))
        or _text_list(offer.get("benefits"))
    )


def _evidence_tags(store, offer, asset_evidence):
    store = store if isinstance(store, dict) else {}
    offer = offer if isinstance(offer, dict) else {}
    asset_evidence = (
        asset_evidence if isinstance(asset_evidence, list) else []
    )
    tags = {"store_identity"}
    confirmed_information = [
        item
        for item in (
            store.get("information_items")
            if isinstance(store.get("information_items"), list)
            else []
        )
        if isinstance(item, dict)
        and item.get("confirmed") is True
        and _text(item.get("value"))
    ]
    if _text(store.get("city")):
        tags.add("city")
    if _text(
        store.get("source_text")
        or store.get("description")
        or store.get("main_project")
    ) or confirmed_information:
        tags.add("store_profile")
    if any(
        _text(item.get("category")) == "professional_strength"
        for item in confirmed_information
    ):
        tags.add("professional_strength")
    if any(
        _text(item.get("category")) == "brand_scale"
        for item in confirmed_information
    ):
        tags.add("brand_scale")
    if (
        _text(store.get("main_project"))
        or _text(store.get("industry"))
        or (
            isinstance(offer.get("components"), list)
            and any(
                isinstance(item, dict) and _text(item.get("name"))
                for item in offer.get("components")
            )
        )
        or _text_list(offer.get("service_items"))
        or any(
            _text(item.get("category")) == "core_service"
            for item in confirmed_information
        )
    ):
        tags.add("service")
    if _offer_has_current_facts(offer):
        tags.add("offer")
    offer_source = " ".join(
        _text(value)
        for value in (
            offer.get("source_text"),
            offer.get("deal_price"),
            offer.get("original_price"),
            offer.get("service_duration"),
        )
    )
    if re.search(r"(?:[¥￥]\s*)?\d+(?:\.\d+)?\s*(?:元|块)", offer_source):
        tags.add("price")
    component_items = [
        _text(item.get("name"))
        for item in (
            offer.get("components")
            if isinstance(offer.get("components"), list)
            else []
        )
        if isinstance(item, dict) and _text(item.get("name"))
    ]
    service_items = component_items or _text_list(offer.get("service_items"))
    if len(service_items) >= 2:
        tags.add("multiple_services")
    store_claims = json.dumps(
        {
            "features": store.get("store_features") or [],
            "professional": store.get("professional_strengths") or [],
            "environment": store.get("environment_strengths") or [],
            "description": store.get("source_text") or store.get("description"),
            "confirmed_information": [
                {
                    "category": item.get("category"),
                    "value": item.get("value"),
                }
                for item in confirmed_information
            ],
        },
        ensure_ascii=False,
    )
    if any(
        phrase in store_claims
        for phrase in (
            "不推销",
            "不强推",
            "一客一换",
            "独立包间",
            "预约",
        )
    ):
        tags.add("confirmed_commitment")
    for asset in asset_evidence:
        if not isinstance(asset, dict):
            continue
        kind = _text(asset.get("kind"))
        if kind in _ALLOWED_ASSET_KINDS:
            tags.add(f"{kind}_asset")
        asset_text = " ".join(
            _text(asset.get(key))
            for key in ("name", "description", "scene_role")
        )
        if any(
            term in asset_text
            for term in ("床", "毛巾", "用品", "准备", "细节", "服务")
        ):
            tags.add("service_detail_asset")
        if any(
            term in asset_text
            for term in ("门头", "入口", "前台", "房间", "包间", "环境")
        ):
            tags.add("space_asset")
    return tags


def select_massage_script_routes(
    store=None,
    offer=None,
    asset_evidence=None,
    *,
    selection_seed="",
):
    """Select three offer-led lenses without using unselected assets."""
    # Phase-one directions depend on the selected offer and confirmed store
    # facts only. Unselected assets are intentionally ignored here.
    tags = _evidence_tags(store, offer, [])
    ranked = []
    for route in MASSAGE_C_END_SCRIPT_ROUTES:
        requires_any = set(_text_list(route.get("requires_any")))
        if requires_any and not requires_any.intersection(tags):
            continue
        boost_tags = set(_text_list(route.get("boost_tags")))
        score = int(route.get("base_priority") or 0)
        score += 10 * len(boost_tags.intersection(tags))
        tie_break = hashlib.sha256(
            (
                f"{selection_seed}|{route['route_id']}|"
                f"{','.join(sorted(tags))}"
            ).encode("utf-8")
        ).hexdigest()
        ranked.append((score, tie_break, route))
    if len(ranked) < MASSAGE_SCRIPT_CANDIDATE_COUNT:
        raise ValueError("当前创意镜头池不足以生成三个方向")
    ranked.sort(key=lambda item: (-item[0], item[1]))
    ranked_by_id = {item[2]["route_id"]: item for item in ranked}
    selected = []
    for route_id in ("massage_pain_seed", "massage_after_work"):
        item = ranked_by_id.get(route_id)
        if item:
            selected.append(item)
    middle_route_id = (
        "massage_trust_commitment"
        if "massage_trust_commitment" in ranked_by_id
        else "massage_local_benefit"
    )
    if middle_route_id in ranked_by_id:
        selected.insert(1, ranked_by_id[middle_route_id])
    selected_ids = {item[2]["route_id"] for item in selected}
    for item in ranked:
        if item[2]["route_id"] not in selected_ids:
            selected.append(item)
            selected_ids.add(item[2]["route_id"])
        if len(selected) >= MASSAGE_SCRIPT_CANDIDATE_COUNT:
            break
    return tuple(
        copy.deepcopy(item[2])
        for item in selected[:MASSAGE_SCRIPT_CANDIDATE_COUNT]
    )


def _valid_id(value, label):
    value = _text(value)
    if not _ID_PATTERN.fullmatch(value):
        raise ValueError(f"{label}无效")
    return value


def _float(value, label):
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}无效") from exc
    if result < 0:
        raise ValueError(f"{label}不能小于 0")
    return round(result, 3)


def _spoken_character_count(segments):
    return len(
        re.sub(
            r"[\s，。！？、；：,.!?;:'\"“”‘’（）()\[\]《》—…-]",
            "",
            "".join(item["exact_text"] for item in segments),
        )
    )


def _normalize_dialogue_segments(raw_segments, presenter_mode):
    if not isinstance(raw_segments, list) or not 1 <= len(raw_segments) <= 6:
        raise ValueError("脚本必须包含 1 至 6 段有效台词")
    result = []
    seen = set()
    for index, raw in enumerate(raw_segments, 1):
        if not isinstance(raw, dict):
            raise ValueError("台词段格式无效")
        segment_id = _valid_id(
            raw.get("segment_id") or f"dialogue_{index}",
            "台词段 ID",
        )
        if segment_id in seen:
            raise ValueError("台词段 ID 不能重复")
        seen.add(segment_id)
        exact_text = _text(raw.get("exact_text"))
        if not exact_text:
            raise ValueError("台词段缺少 exact_text")
        visibility = _text(raw.get("visibility")) or "voice_over"
        if visibility not in {"off_screen", "on_screen", "voice_over"}:
            raise ValueError("台词段 visibility 无效")
        if presenter_mode == "none" and visibility == "on_screen":
            raise ValueError("无人出镜脚本不能包含镜内人物台词")
        result.append({
            "segment_id": segment_id,
            "speaker_role": _text(raw.get("speaker_role")) or "画外音",
            "visibility": visibility,
            "exact_text": exact_text,
            "delivery": _text(raw.get("delivery")),
            "start_at_hint": _float(
                raw.get("start_at_hint", 0),
                "台词开始时间",
            ),
        })
    maximum = int(
        _MASSAGE_QUALITY_GATE.get("maximum_spoken_characters") or 120
    )
    if _spoken_character_count(result) > maximum:
        raise ValueError(f"锁定台词超过 {maximum} 个字")
    return result


def _normalize_asset_requirements(raw_plan):
    if not isinstance(raw_plan, dict):
        raise ValueError("脚本缺少 asset_requirements")
    raw_requirements = raw_plan.get("requirements")
    if not isinstance(raw_requirements, list):
        raise ValueError("素材需求必须是数组")
    requirements = []
    seen = set()
    for index, raw in enumerate(raw_requirements, 1):
        if not isinstance(raw, dict):
            raise ValueError("素材需求格式无效")
        requirement_id = _valid_id(
            raw.get("requirement_id") or f"asset_{index}",
            "素材需求 ID",
        )
        if requirement_id in seen:
            raise ValueError("素材需求 ID 不能重复")
        seen.add(requirement_id)
        kinds = _text_list(raw.get("allowed_asset_kinds"))
        if not kinds or any(kind not in _ALLOWED_ASSET_KINDS for kind in kinds):
            raise ValueError("素材需求类型无效")
        if len(kinds) != 1:
            raise ValueError("每个素材位必须明确选择一种素材类型")
        try:
            count = int(raw.get("count") or 1)
        except (TypeError, ValueError) as exc:
            raise ValueError("素材需求数量无效") from exc
        if count <= 0:
            raise ValueError("素材需求数量必须大于 0")
        if raw.get("required") is not True:
            raise ValueError("画面使用的素材位必须设为必选")
        requirements.append({
            "requirement_id": requirement_id,
            "label": _text(raw.get("label")) or f"素材 {index}",
            "purpose": _text(raw.get("purpose")),
            "allowed_asset_kinds": kinds,
            "count": count,
            "required": True,
            "used_by_visual_beats": _text_list(
                raw.get("used_by_visual_beats")
            ),
            "evidence_asset_ids": _positive_int_list(
                raw.get("evidence_asset_ids")
            ),
        })
    if not any(
        "scene" in requirement["allowed_asset_kinds"]
        for requirement in requirements
    ):
        raise ValueError("常规门店视频至少需要一个真实门店场景素材位")
    return {
        "requirements": requirements,
        "selection_guidance": _text(raw_plan.get("selection_guidance")),
    }


def _visible_person_term(visual_beats):
    """Find a visible-human instruction while allowing explicit off-screen audio."""
    visual_text = " ".join(
        str(value or "")
        for beat in visual_beats
        if isinstance(beat, dict)
        for value in (
            beat.get("purpose"),
            beat.get("visual"),
            beat.get("primary_action"),
        )
    )
    for pattern in _OFFSCREEN_PERSON_CONTEXT_PATTERNS:
        visual_text = pattern.sub("", visual_text)
    match = (
        _VISIBLE_PERSON_PATTERN.search(visual_text)
        or _VISIBLE_PERSON_ROLE_PATTERN.search(visual_text)
    )
    return match.group(0) if match else ""


def _normalize_visual_beats(
    raw_beats,
    dialogue_segments,
    asset_requirements,
    duration_seconds=15,
):
    if not isinstance(raw_beats, list) or not 2 <= len(raw_beats) <= 8:
        raise ValueError("脚本必须包含 2 至 8 个动态画面节拍")
    dialogue_ids = {
        item["segment_id"] for item in dialogue_segments
    }
    requirement_ids = {
        item["requirement_id"]
        for item in asset_requirements["requirements"]
    }
    beats = []
    beat_ids = set()
    cursor = 0.0
    used_dialogues = set()
    used_requirements = set()
    for index, raw in enumerate(raw_beats, 1):
        if not isinstance(raw, dict):
            raise ValueError("画面节拍格式无效")
        beat_id = _valid_id(
            raw.get("beat_id") or f"beat_{index}",
            "画面节拍 ID",
        )
        if beat_id in beat_ids:
            raise ValueError("画面节拍 ID 不能重复")
        beat_ids.add(beat_id)
        start = _float(raw.get("start_seconds"), "画面开始时间")
        end = _float(raw.get("end_seconds"), "画面结束时间")
        if abs(start - cursor) > 0.05:
            raise ValueError("visual_beats 时间必须连续且不重叠")
        if end <= start:
            raise ValueError("visual_beats 每拍结束时间必须晚于开始时间")
        if end > float(duration_seconds) + 0.01:
            raise ValueError(
                f"visual_beats 不能超过 {duration_seconds} 秒"
            )
        segment_ids = _text_list(raw.get("dialogue_segment_ids"))
        if any(segment_id not in dialogue_ids for segment_id in segment_ids):
            raise ValueError("visual_beats 引用了不存在的台词段")
        asset_ids = _text_list(raw.get("asset_requirement_ids"))
        if any(asset_id not in requirement_ids for asset_id in asset_ids):
            raise ValueError("visual_beats 引用了不存在的素材需求")
        used_dialogues.update(segment_ids)
        used_requirements.update(asset_ids)
        visual = _text(raw.get("visual"))
        action = _text(raw.get("primary_action"))
        if not visual or not action:
            raise ValueError("每个画面节拍必须包含画面和主要动作")
        beats.append({
            "beat_id": beat_id,
            "start_seconds": start,
            "end_seconds": end,
            "narrative_role": _text(raw.get("narrative_role")),
            "purpose": _text(raw.get("purpose")),
            "visual": visual,
            "primary_action": action,
            "camera": _text(raw.get("camera")),
            "dialogue_segment_ids": segment_ids,
            "sound_continuity": _text(raw.get("sound_continuity")),
            "asset_requirement_ids": asset_ids,
        })
        cursor = end
    if abs(cursor - float(duration_seconds)) > 0.05:
        raise ValueError(
            f"visual_beats 必须连续覆盖到 {duration_seconds} 秒"
        )
    if dialogue_ids - used_dialogues:
        raise ValueError("存在没有进入任何画面的台词段")
    if requirement_ids - used_requirements:
        raise ValueError("存在没有被画面使用的素材需求")
    for requirement in asset_requirements["requirements"]:
        declared_beats = set(requirement["used_by_visual_beats"])
        if declared_beats and not declared_beats.issubset(beat_ids):
            raise ValueError("素材需求引用了不存在的画面节拍")
        actual_beats = {
            beat["beat_id"]
            for beat in beats
            if requirement["requirement_id"]
            in beat["asset_requirement_ids"]
        }
        if declared_beats and declared_beats != actual_beats:
            raise ValueError("素材需求与画面节拍的引用不一致")
        requirement["used_by_visual_beats"] = sorted(actual_beats)
    return beats


def _delivery_shots(
    visual_beats,
    dialogue_segments,
    asset_requirements,
):
    """Build compatibility rows without turning rough beats into final shots."""
    dialogue_by_id = {
        item["segment_id"]: item for item in dialogue_segments
    }
    requirement_by_id = {
        item["requirement_id"]: item
        for item in asset_requirements["requirements"]
    }
    seen_dialogue_ids = set()
    rows = []
    for index, beat in enumerate(visual_beats, 1):
        fresh_dialogue_ids = [
            segment_id
            for segment_id in beat["dialogue_segment_ids"]
            if segment_id not in seen_dialogue_ids
        ]
        continuing_dialogue_ids = [
            segment_id
            for segment_id in beat["dialogue_segment_ids"]
            if segment_id in seen_dialogue_ids
        ]
        seen_dialogue_ids.update(fresh_dialogue_ids)
        requirement_rows = [
            requirement_by_id[requirement_id]
            for requirement_id in beat["asset_requirement_ids"]
            if requirement_id in requirement_by_id
        ]
        required_asset_kinds = list(dict.fromkeys(
            kind
            for requirement in requirement_rows
            for kind in requirement["allowed_asset_kinds"]
        ))
        performance_note = beat["sound_continuity"]
        if continuing_dialogue_ids and not fresh_dialogue_ids:
            performance_note = "；".join(filter(None, (
                performance_note,
                "延续上一拍已开始的声音，不重复朗读台词",
            )))
        rows.append({
            "order": index,
            "duration": round(
                beat["end_seconds"] - beat["start_seconds"],
                3,
            ),
            "dialogue": "\n".join(
                dialogue_by_id[segment_id]["exact_text"]
                for segment_id in fresh_dialogue_ids
            ),
            "voice_role": " / ".join(
                dict.fromkeys(
                    dialogue_by_id[segment_id]["speaker_role"]
                    for segment_id in fresh_dialogue_ids
                )
            ),
            "visual": beat["visual"],
            "character_action": beat["primary_action"],
            "camera_plan": beat["camera"],
            "performance_note": performance_note,
            "required_assets": required_asset_kinds,
            "asset_requirement_ids": list(
                beat["asset_requirement_ids"]
            ),
            "narrative_role": beat.get("narrative_role") or "",
            "storyboard_stage": _ROUGH_STORYBOARD_STAGE,
        })
    return rows


def validate_massage_candidate_quality(
    candidate,
    *,
    store_name="",
    city="",
    has_current_offer=False,
    current_offer_value_fact_refs=None,
    confirmed_cta_text="",
    available_asset_kinds=None,
):
    """Reject structurally valid but unusable short-video concepts."""
    candidate = candidate if isinstance(candidate, dict) else {}
    script = (
        candidate.get("script_json")
        if isinstance(candidate.get("script_json"), dict)
        else {}
    )
    required_idea_fields = _text_list(
        _MASSAGE_QUALITY_GATE.get("required_idea_fields")
    )
    missing = [
        field for field in required_idea_fields
        if not _text(candidate.get(field))
    ]
    if missing:
        raise ValueError(
            "创意事件字段不完整：" + "、".join(missing)
        )
    for field in required_idea_fields:
        if len(re.sub(r"\W+", "", _text(candidate.get(field)))) < 4:
            raise ValueError(f"创意事件字段过于空泛：{field}")

    dialogues = script.get("dialogue_segments")
    dialogues = dialogues if isinstance(dialogues, list) else []
    duration_seconds = int(script.get("duration_seconds") or 30)
    minimum_dialogues = (
        int(_MASSAGE_QUALITY_GATE.get("minimum_dialogue_segments") or 4)
        if duration_seconds == 30 else 2
    )
    maximum_dialogues = (
        int(_MASSAGE_QUALITY_GATE.get("maximum_dialogue_segments") or 6)
        if duration_seconds == 30 else 5
    )
    if not minimum_dialogues <= len(dialogues) <= maximum_dialogues:
        raise ValueError(
            f"约{duration_seconds}秒口播必须使用{minimum_dialogues}至"
            f"{maximum_dialogues}段台词承载刺激与回应"
        )
    spoken_count = _spoken_character_count(dialogues)
    minimum_spoken = (
        int(_MASSAGE_QUALITY_GATE.get("minimum_spoken_characters") or 60)
        if duration_seconds == 30 else 24
    )
    maximum_spoken = (
        int(_MASSAGE_QUALITY_GATE.get("maximum_spoken_characters") or 120)
        if duration_seconds == 30 else 56
    )
    if not minimum_spoken <= spoken_count <= maximum_spoken:
        preferred_minimum = (
            int(_MASSAGE_QUALITY_GATE.get(
                "preferred_minimum_spoken_characters"
            ) or 75) if duration_seconds == 30 else 30
        )
        preferred_maximum = (
            int(_MASSAGE_QUALITY_GATE.get(
                "preferred_maximum_spoken_characters"
            ) or 100) if duration_seconds == 30 else 46
        )
        raise ValueError(
            f"约{duration_seconds}秒口播需控制在{minimum_spoken}至"
            f"{maximum_spoken}个中文字符，当前为{spoken_count}个；"
            f"修订稿请直接压到{preferred_minimum}至"
            f"{preferred_maximum}个字符，不要贴着硬上限写"
        )
    delivery_states = {
        _text(item.get("delivery"))
        for item in dialogues
        if isinstance(item, dict) and _text(item.get("delivery"))
    }
    if len(delivery_states) < 2:
        raise ValueError("台词缺少可执行的情绪变化")

    beats = script.get("visual_beats")
    beats = beats if isinstance(beats, list) else []
    minimum_beats = int(
        _MASSAGE_QUALITY_GATE.get("minimum_visual_beats") or 4
    )
    maximum_beats = int(
        _MASSAGE_QUALITY_GATE.get("maximum_visual_beats") or 7
    )
    if not minimum_beats <= len(beats) <= maximum_beats:
        raise ValueError(
            f"素材选择前需生成{minimum_beats}至"
            f"{maximum_beats}个粗粒度叙事节拍"
        )
    roles = [_text(item.get("narrative_role")) for item in beats]
    if any(
        not role or role not in _ALLOWED_NARRATIVE_ROLES
        for role in roles
    ):
        raise ValueError("粗节拍 narrative_role 无效")
    required_roles = set(_text_list(
        _MASSAGE_QUALITY_GATE.get("required_narrative_roles")
    ))
    if required_roles - set(roles):
        raise ValueError(
            "粗节拍缺少刺激、反应、项目价值或收口"
        )
    if roles[0] != "trigger":
        raise ValueError("第一拍必须是具体刺激")
    if roles[-1] != "cta":
        raise ValueError("最后一拍必须承载锁定 CTA")

    static_terms = _text_list(
        _MASSAGE_QUALITY_GATE.get("static_padding_terms")
    )
    for beat in beats:
        visual = _text(beat.get("visual"))
        action = _text(beat.get("primary_action"))
        if visual == action:
            raise ValueError("粗节拍的画面与动作不能复制成同一句")
        matched_static = next(
            (term for term in static_terms if term in action),
            "",
        )
        if matched_static:
            raise ValueError(
                f"粗节拍不能用“{matched_static}”静止补时；"
                "请让声音或上一拍刺激触发场景切换、焦点转移、"
                "构图反打或首尾呼应，并在 primary_action 写清可见变化"
            )

    first_dialogue = _text(dialogues[0].get("exact_text"))
    hook_count = len(re.sub(r"\W+", "", first_dialogue))
    minimum_hook = int(
        _MASSAGE_QUALITY_GATE.get("minimum_hook_characters") or 7
    )
    maximum_hook = int(
        _MASSAGE_QUALITY_GATE.get("maximum_hook_characters") or 26
    )
    if (
        duration_seconds == 30
        and not minimum_hook <= hook_count <= maximum_hook
    ):
        raise ValueError(
            f"前3秒钩子需控制在{minimum_hook}至{maximum_hook}个字，"
            f"当前为{hook_count}个"
        )
    generic_prefixes = _text_list(
        _MASSAGE_QUALITY_GATE.get("generic_opening_prefixes")
    )
    city = _text(city)
    store_name = _text(store_name)
    dynamic_prefixes = [
        f"{city}的朋友" if city else "",
        f"{city}朋友" if city else "",
        f"{city}同城" if city else "",
        f"{city}{store_name}" if city and store_name else "",
        f"{store_name}，" if store_name else "",
        f"{store_name}," if store_name else "",
    ]
    bad_prefix = next(
        (
            prefix for prefix in [*generic_prefixes, *dynamic_prefixes]
            if prefix and first_dialogue.startswith(prefix)
        ),
        "",
    )
    if bad_prefix:
        raise ValueError(
            f"第一句不能用“{bad_prefix}”介绍门店，必须先发生刺激"
        )
    attention_signals = _text_list(
        _MASSAGE_QUALITY_GATE.get("hook_attention_signals")
    )
    has_attention_signal = (
        any(signal in first_dialogue for signal in attention_signals)
        or bool(re.search(r"[？?！!]", first_dialogue))
        or bool(re.search(r"\d", first_dialogue))
    )
    if duration_seconds == 30 and not has_attention_signal:
        raise ValueError(
            "第一句没有形成前3秒钩子；请用具体痛点、反常识判断"
            "或明确利益点制造继续看下去的理由"
        )

    cta = _text(script.get("cta"))
    last_dialogue = _text(dialogues[-1].get("exact_text"))
    final_segment_ids = set(
        beats[-1].get("dialogue_segment_ids") or []
    )
    final_dialogue = "".join(
        _text(item.get("exact_text"))
        for item in dialogues
        if item.get("segment_id") in final_segment_ids
    )
    if not cta or cta != last_dialogue:
        raise ValueError(
            "script.cta 必须逐字等于 dialogue_segments 最后一段 exact_text"
        )
    last_segment_id = _text(dialogues[-1].get("segment_id"))
    if (
        not last_segment_id
        or last_segment_id not in final_segment_ids
        or cta not in final_dialogue
    ):
        raise ValueError(
            "最后一个 cta 节拍必须引用最后一段台词，实际说出 script.cta"
        )
    confirmed_cta_text = _text(confirmed_cta_text)
    full_dialogue = "".join(
        _text(item.get("exact_text")) for item in dialogues
    )
    platform_terms = _text_list(
        _MASSAGE_QUALITY_GATE.get(
            "unconfirmed_platform_cta_terms"
        )
    )
    unconfirmed_term = next(
        (
            term for term in platform_terms
            if term in full_dialogue and term not in confirmed_cta_text
        ),
        "",
    )
    if unconfirmed_term:
        raise ValueError(
            f"未确认平台动作，台词不能写“{unconfirmed_term}”"
        )

    if has_current_offer:
        fact_refs = set(_text_list(script.get("fact_refs")))
        if not any(
            fact_id == "current_campaign_offer"
            or fact_id.startswith("current_campaign_component_")
            for fact_id in fact_refs
        ):
            raise ValueError("脚本没有让当次项目价值进入事件")
        value_dialogue_ids = {
            segment_id
            for beat in beats
            if beat.get("narrative_role") == "value"
            for segment_id in (
                beat.get("dialogue_segment_ids") or []
            )
        }
        if not value_dialogue_ids:
            raise ValueError("项目价值节拍必须由锁定台词承载")
        value_fact_refs = set(_text_list(
            current_offer_value_fact_refs
        ))
        if not any(
            fact_id == "current_campaign_offer"
            or fact_id.startswith("current_campaign_component_")
            for fact_id in value_fact_refs
        ):
            raise ValueError(
                "当次项目价值必须实际出现在 value 节拍的锁定台词中"
            )

    if available_asset_kinds is not None:
        available = {
            _text(kind) for kind in available_asset_kinds if _text(kind)
        }
        requirements = (
            (script.get("asset_requirements") or {}).get(
                "requirements", []
            )
            if isinstance(script.get("asset_requirements"), dict)
            else []
        )
        missing_kind = next(
            (
                kind
                for requirement in requirements
                if isinstance(requirement, dict)
                and requirement.get("required") is True
                for kind in _text_list(
                    requirement.get("allowed_asset_kinds")
                )
                if kind != "scene" and kind not in available
            ),
            "",
        )
        if missing_kind:
            raise ValueError(
                f"当前素材库没有{missing_kind}素材，不能声明为必选"
            )
    return candidate


def upgrade_massage_candidate(candidate, *, presenter_mode="platform"):
    """Validate and persist model-authored fields without rewriting them."""
    result = copy.deepcopy(candidate if isinstance(candidate, dict) else {})
    script = result.get("script_json")
    if not isinstance(script, dict):
        raise ValueError("按摩脚本缺少 script_json")
    route_id = _valid_id(
        result.get("route_id")
        or (script.get("direction") or {}).get("id")
        or (script.get("campaign") or {}).get("route_id"),
        "按摩脚本方向",
    )
    if route_id not in MASSAGE_ROUTE_IDS:
        raise ValueError("按摩脚本方向不在当前创意镜头池中")
    presenter_mode = _text(presenter_mode) or "none"
    if presenter_mode not in {"none", "platform", "own", "deferred", "generated"}:
        raise ValueError("常规引流人物模式无效")
    try:
        duration_seconds = int(
            script.get("duration_seconds")
            or result.get("duration_seconds")
            or _MASSAGE_SCRIPT_CONTRACT.get("duration_seconds")
            or 30
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("常规引流脚本时长无效") from exc
    if duration_seconds not in (15, 30):
        raise ValueError("常规引流脚本当前只支持约15秒或约30秒")
    dialogue_segments = _normalize_dialogue_segments(
        script.get("dialogue_segments"),
        presenter_mode,
    )
    asset_requirements = _normalize_asset_requirements(
        script.get("asset_requirements")
    )
    visual_beats = _normalize_visual_beats(
        script.get("visual_beats"),
        dialogue_segments,
        asset_requirements,
        duration_seconds,
    )
    has_on_screen_dialogue = any(
        segment["visibility"] == "on_screen"
        for segment in dialogue_segments
    )
    has_person_requirement = any(
        "person" in requirement["allowed_asset_kinds"]
        for requirement in asset_requirements["requirements"]
    )
    visible_person_term = _visible_person_term(visual_beats)
    if presenter_mode == "none" and has_person_requirement:
        raise ValueError("无人出镜脚本不能声明人物素材需求")
    if presenter_mode == "none" and visible_person_term:
        raise ValueError(
            f"无人出镜脚本不能要求可见人物或身体动作“{visible_person_term}”"
        )
    if presenter_mode in {"platform", "own"} and not has_person_requirement:
        raise ValueError("已选择人物出镜时，脚本必须声明对应人物素材需求")
    if (
        (has_on_screen_dialogue or visible_person_term)
        and not has_person_requirement
        and presenter_mode != "generated"
    ):
        raise ValueError("镜内人物台词必须声明人物素材需求")
    full_dialogue = "\n".join(
        segment["exact_text"] for segment in dialogue_segments
    )
    cta = _text(script.get("cta"))
    if not cta:
        raise ValueError("脚本缺少 CTA")
    if cta not in full_dialogue:
        raise ValueError("CTA 必须来自锁定台词，不能另写一套结尾")
    direction_type = (
        _text(result.get("direction_type"))
        or _text((script.get("direction") or {}).get("name"))
        or "创意方案"
    )
    delivery_shots = _delivery_shots(
        visual_beats,
        dialogue_segments,
        asset_requirements,
    )
    required_asset_kinds = list(dict.fromkeys(
        kind
        for requirement in asset_requirements["requirements"]
        for kind in requirement["allowed_asset_kinds"]
    ))
    whole_video_shot = {
        "order": 1,
        "duration": duration_seconds,
        "dialogue": full_dialogue,
        "voice_role": "按 dialogue_segments 使用锁定声音关系",
        "visual": "；".join(beat["visual"] for beat in visual_beats),
        "character_action": "素材选择后再把粗粒度 primary_action 转成可执行动作",
        "opening_frame": visual_beats[0]["visual"],
        "task_action": "在后续视频提示词层把粗节拍转成门店引流视频",
        "camera_plan": "当前只锁定叙事窗口，最终运镜由所选素材和视频模型决定",
        "performance_note": "严格使用 dialogue_segments 的 delivery，不增删台词",
        "audio_delivery": (
            "voice_over"
            if all(
                item["visibility"] in {"voice_over", "off_screen"}
                for item in dialogue_segments
            ) else "mixed"
        ),
        "person_reference_policy": (
            "brand_staff" if has_person_requirement else "no_people"
        ),
        "timeline_beats": copy.deepcopy(visual_beats),
        "required_assets": required_asset_kinds,
        "reference_roles": required_asset_kinds,
        "source_policy": "generated_with_references",
        "storyboard_stage": _ROUGH_STORYBOARD_STAGE,
    }
    if duration_seconds == 30:
        split_at = max(1, len(dialogue_segments) // 2)
        segment_groups = [
            dialogue_segments[:split_at],
            dialogue_segments[split_at:],
        ]
        beats_per_clip = (
            3 if len(visual_beats) >= 6
            else max(1, (len(visual_beats) + 1) // 2)
        )
        clip_shots = []
        for index, group in enumerate(segment_groups, 1):
            related_beats = visual_beats[
                (index - 1) * beats_per_clip:index * beats_per_clip
            ] or visual_beats
            clip_start = float((index - 1) * 15)
            timeline_beats = [
                {
                    **copy.deepcopy(beat),
                    "start_seconds": round(max(
                        0.0,
                        float(beat["start_seconds"]) - clip_start,
                    ), 2),
                    "end_seconds": round(min(
                        15.0,
                        float(beat["end_seconds"]) - clip_start,
                    ), 2),
                }
                for beat in related_beats
                if (
                    float(beat["end_seconds"]) > clip_start
                    and float(beat["start_seconds"]) < clip_start + 15
                )
            ]
            voice_over_only = all(
                item["visibility"] in {"voice_over", "off_screen"}
                for item in group
            )
            if has_person_requirement:
                person_reference_policy = (
                    "anonymous_customer" if index == 1 else "brand_staff"
                )
            else:
                person_reference_policy = "no_people"
            clip_required_assets = [
                kind for kind in required_asset_kinds
                if kind != "person"
            ]
            if person_reference_policy == "brand_staff":
                clip_required_assets.insert(0, "person")
            clip_shots.append({
                "order": index,
                "duration": 15,
                "dialogue": "\n".join(
                    item["exact_text"] for item in group
                ),
                "voice_role": " / ".join(dict.fromkeys(
                    item["speaker_role"] for item in group
                )),
                "audio_delivery": (
                    "voice_over" if voice_over_only else "mixed"
                ),
                "person_reference_policy": person_reference_policy,
                "visual": "；".join(
                    beat["visual"] for beat in related_beats
                ),
                "character_action": "；".join(
                    beat["primary_action"] for beat in related_beats
                ),
                "opening_frame": related_beats[0]["visual"],
                "task_action": (
                    "严格按内部时间轴完成三个不同画面并在指定秒数硬切；"
                    "每个画面只做一个主要动作，不用单一正面口播填满15秒"
                ),
                "camera_plan": "；".join(
                    beat["camera"] for beat in related_beats
                    if beat["camera"]
                ),
                "performance_note": (
                    "本段锁定旁白只说一次，不增删、不重复；画面人物不对嘴、不开口；"
                    "说完后不得补话，仅保留自然环境声和无文字收尾画面"
                    if voice_over_only else
                    "本段锁定台词只说一次，不增删、不重复；"
                    "非说话画面的人物保持闭口，说完后不得补话"
                ),
                "timeline_beats": timeline_beats,
                "required_assets": clip_required_assets,
                "reference_roles": clip_required_assets,
                "source_policy": "generated_with_references",
                "storyboard_stage": _ROUGH_STORYBOARD_STAGE,
            })
    else:
        clip_shots = [whole_video_shot]
    generation_mode = (
        "multi_clip" if duration_seconds == 30 else "single_task"
    )
    metadata = massage_script_strategy_metadata()
    fact_refs = _text_list(script.get("fact_refs"))
    risk_notes = _text_list(script.get("risk_notes"))
    material_suggestions = [
        requirement["label"]
        for requirement in asset_requirements["requirements"]
        if requirement["label"]
    ]
    script.update({
        "schema_version": 3,
        "script_pack_type": MASSAGE_C_END_SCRIPT_PACK,
        "script_id": _text(script.get("script_id")) or route_id,
        "duration": duration_seconds,
        "duration_seconds": duration_seconds,
        "duration_target": duration_seconds,
        "generation_mode": generation_mode,
        "content_mode": "boss_talk",
        "creation_mode": "standard",
        "presenter_mode": presenter_mode,
        "full_dialogue": full_dialogue,
        "script_text": "".join(
            segment["exact_text"] for segment in dialogue_segments
        ),
        "dialogue_segments": dialogue_segments,
        "visual_beats": visual_beats,
        "visual_beats_stage": _ROUGH_STORYBOARD_STAGE,
        "asset_requirements": asset_requirements,
        "shots": clip_shots,
        "cta": cta,
        "fact_refs": fact_refs,
        "risk_notes": risk_notes,
        "subtitle_cues": [],
        "bgm": {
            "track_id": None,
            "mood": "不使用 BGM，保留人物原声和自然环境声",
        },
        "generation_strategy": metadata,
        "postprocess": {
            "subtitles": False,
            "text_overlays": False,
            "caption_text": "",
            "cta": "",
            "subtitle_cues": [],
            "bgm_track_id": None,
            "music_mood": "",
        },
    })
    delivery = script.get("delivery_v2")
    if not isinstance(delivery, dict):
        delivery = {}
        script["delivery_v2"] = delivery
    delivery.update({
        "direction_id": route_id,
        "direction_label": direction_type,
        "title": _text(result.get("title")),
        "duration_seconds": duration_seconds,
        "target_audience": _text(result.get("target_audience")),
        "opening_hook": _text(result.get("first_hook")),
        "core_selling_point": _text(result.get("core_selling_point")),
        "why_it_works": _text(result.get("why_this_works")),
        "full_dialogue": full_dialogue,
        "dialogue_segments": copy.deepcopy(dialogue_segments),
        "visual_beats": copy.deepcopy(visual_beats),
        "visual_beats_stage": _ROUGH_STORYBOARD_STAGE,
        "asset_requirements": copy.deepcopy(asset_requirements),
        "shots": copy.deepcopy(clip_shots),
        "subtitle_beats": [],
        "bgm": copy.deepcopy(script["bgm"]),
        "cta": cta,
        "material_suggestions": material_suggestions,
        "facts_used": fact_refs,
        "risk_notes": risk_notes,
        "generation_strategy": metadata,
    })
    campaign = script.setdefault("campaign", {})
    campaign.update({
        "route_id": route_id,
        "direction_type": direction_type,
        "generation_strategy": metadata,
        "script_pack_type": MASSAGE_C_END_SCRIPT_PACK,
    })
    script["direction"] = {
        "id": route_id,
        "name": direction_type,
        "objective": _text(result.get("direction_instruction")),
    }
    execution = script.setdefault("execution_plan", {})
    execution.update({
        "generation_mode": generation_mode,
        "target_duration": duration_seconds,
        "scene_logic": "visual_beats 仅为素材选择前的粗粒度叙事窗口",
        "storyboard_stage": _ROUGH_STORYBOARD_STAGE,
    })
    production = script.setdefault("production", {})
    production.update({
        "generation_mode": generation_mode,
        "no_subtitles": True,
        "no_bgm": True,
        "reference_strategy": "ordered_dynamic_bindings",
        "storyboard_stage": _ROUGH_STORYBOARD_STAGE,
    })
    result.update({
        "route_id": route_id,
        "direction_type": direction_type,
        "duration_tier": duration_seconds,
        "duration_seconds": duration_seconds,
        "full_dialogue": full_dialogue,
        "shots": copy.deepcopy(clip_shots),
        "dialogue_segments": copy.deepcopy(dialogue_segments),
        "visual_beats": copy.deepcopy(visual_beats),
        "visual_beats_stage": _ROUGH_STORYBOARD_STAGE,
        "asset_requirements": copy.deepcopy(asset_requirements),
        "subtitle_cues": [],
        "bgm": copy.deepcopy(script["bgm"]),
        "cta": cta,
        "generation_strategy": metadata,
        "delivery_v2": copy.deepcopy(delivery),
        "script_json": script,
    })
    return result
