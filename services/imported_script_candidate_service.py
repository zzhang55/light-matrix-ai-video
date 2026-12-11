"""Adapt a confirmed imported script to the canonical 15-second candidate.

This module is deliberately deterministic.  It keeps the merchant's original
script as an immutable snapshot, then authors a separate short candidate from
the confirmed store and offer inputs.  In particular, prices and service
durations are never copied out of the source script.
"""

from __future__ import annotations

import copy
import re
from typing import Iterable

from services.massage_script_service import (
    upgrade_massage_candidate,
    validate_massage_candidate_quality,
)
from services.script_reference_image_service import build_visual_reference_plan


_SPOKEN_PUNCTUATION_RE = re.compile(
    r"[\s，。！？、；：,.!?;:'\"“”‘’（）()\[\]《》—…-]"
)
_OUTCOME_CLAIM_RE = re.compile(
    r"治愈|治好|根治|治疗|康复|修复|改善|调理|缓解|"
    r"气血不足|驱寒|渗透全身|催乳"
)
_SOURCE_PRICE_TOKEN_RE = re.compile(
    r"(?:[¥￥]\s*)?\d+(?:\.\d+)?\s*(?:元|块)"
)
_SOURCE_DURATION_TOKEN_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:分钟|小时)"
)
_VISIBLE_SUBJECT_TERMS_RE = re.compile(
    r"上班族|顾客|客人|宝妈|妈妈|女性|技师|产康师|"
    r"工作人员|真人|人物|身体|背影|侧脸|双手|手法操作|"
    r"揉肩|捶背|按肩颈|腰背特写|舒展|放松状态|"
    r"疲惫画面|身材焦虑|酸痛"
)
_PRICE_RE = re.compile(
    r"(?:[¥￥]\s*)?(?P<number>\d+(?:\.\d+)?)\s*(?:元|块)?"
)
_DURATION_RE = re.compile(
    r"(?P<number>\d+(?:\.\d+)?)\s*(?P<unit>分钟|小时)"
)
_PRICE_IN_NAME_RE = re.compile(
    r"(?:[¥￥]\s*)?\d+(?:\.\d+)?\s*(?:元|块)"
)
_DURATION_IN_NAME_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:分钟|小时)"
)


def _text(value: object) -> str:
    return str(value or "").strip()


def _spoken_character_count(lines: Iterable[str]) -> int:
    return len(_SPOKEN_PUNCTUATION_RE.sub("", "".join(lines)))


def _number_text(value: str) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return str(number).rstrip("0").rstrip(".")


def _source_spoken_text(script: dict) -> str:
    for key in ("spoken_text", "script_text", "voiceover", "source_text"):
        value = _text(script.get(key))
        if value:
            return value
    return ""


def _first_sentence(source_text: str) -> str:
    """Return the author's first spoken sentence, including its punctuation."""

    for line in source_text.splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.match(r".*?[。！？!?](?:\s|$|(?=.))", line)
        return (match.group(0) if match else line).strip()
    return ""


def _neutralize_health_language(value: str) -> str:
    replacements = (
        (r"治愈|治好|根治|治疗", "关注"),
        (r"康复|修复|改善|调理|缓解", "养护"),
        (r"气血不足", "状态起伏"),
        (r"驱寒|渗透全身", "温热感受"),
        (r"催乳", "哺乳期支持"),
        (r"瞬间(?:就)?舒展", "感受更放松"),
    )
    result = value
    for pattern, replacement in replacements:
        result = re.sub(pattern, replacement, result)
    return result


def _strip_unconfirmed_offer_facts(value: str) -> str:
    result = _SOURCE_PRICE_TOKEN_RE.sub("", value)
    result = _SOURCE_DURATION_TOKEN_RE.sub("", result)
    result = re.sub(r"\s+", "", result)
    result = re.sub(r"([，,、])(?:\s*[，,、])+", r"\1", result)
    result = re.sub(r"^[，,、；;：:]+|[，,、；;：:]+(?=[。！？!?]?$)", "", result)
    return result.strip()


def _safe_source_hook(source_text: str, script: dict, store: dict) -> str:
    """Keep the script's own hook while removing unconfirmed hard facts."""

    first = _first_sentence(source_text)
    hook = _strip_unconfirmed_offer_facts(
        _neutralize_health_language(first)
    )
    store_name = _text(store.get("name"))
    if store_name and re.match(rf"^{re.escape(store_name)}[，,]", hook):
        hook = f"想了解{hook}"
    if _spoken_character_count([hook]) >= 6:
        return hook

    title = _strip_unconfirmed_offer_facts(
        _neutralize_health_language(_text(script.get("title")))
    )
    title = re.sub(r"[（(].*?[）)]", "", title).strip()
    if title:
        return f"{title}，先从真实需求说起。"
    return "这次先把真实需求和到店顾虑说清。"


def _short_hook_variant(hook: str) -> str:
    plain = hook.rstrip("。！？.!?")
    clauses = [item.strip() for item in re.split(r"[，,；;]", plain) if item.strip()]
    selected = ""
    for clause in clauses:
        proposal = f"{selected}，{clause}" if selected else clause
        if _spoken_character_count([proposal]) > 22 and selected:
            break
        selected = proposal
        if _spoken_character_count([selected]) >= 12:
            break
    if not selected:
        selected = plain[:22]
    punctuation = "？" if hook.endswith(("？", "?")) else "！" if hook.endswith(("！", "!")) else "。"
    return f"{selected}{punctuation}"


def _declared_duration(script: dict):
    raw = script.get(
        "declared_duration_seconds",
        script.get("duration_seconds", script.get("duration")),
    )
    if raw in (None, ""):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    return int(value) if value.is_integer() else value


def _offer_has_facts(offer: dict | None) -> bool:
    if not isinstance(offer, dict):
        return False
    scalar_keys = (
        "id",
        "name",
        "price",
        "price_text",
        "deal_price",
        "confirmed_total_duration",
        "total_duration",
        "service_duration",
        "source_text",
    )
    if any(_text(offer.get(key)) for key in scalar_keys):
        return True
    components = offer.get("components")
    if isinstance(components, list) and any(
        isinstance(item, dict) and _text(item.get("name"))
        for item in components
    ):
        return True
    service_items = offer.get("service_items")
    return isinstance(service_items, list) and any(
        _text(item) for item in service_items
    )


def _offer_price(offer: dict) -> str:
    for key in ("price", "price_text", "deal_price"):
        raw = _text(offer.get(key))
        if not raw:
            continue
        match = _PRICE_RE.fullmatch(raw)
        if match:
            return f"{_number_text(match.group('number'))}元"
    return ""


def _offer_duration(offer: dict) -> str:
    for key in (
        "confirmed_total_duration",
        "total_duration",
        "service_duration",
        "duration",
    ):
        raw_value = offer.get(key)
        if raw_value in (None, ""):
            continue
        if isinstance(raw_value, (int, float)):
            return f"{_number_text(str(raw_value))}分钟"
        raw = _text(raw_value)
        match = _DURATION_RE.fullmatch(raw)
        if match:
            return (
                f"{_number_text(match.group('number'))}"
                f"{match.group('unit')}"
            )
    return ""


def _neutral_service_name(value: object) -> str:
    name = _text(value)
    name = _PRICE_IN_NAME_RE.sub("", name)
    name = _DURATION_IN_NAME_RE.sub("", name)
    name = _OUTCOME_CLAIM_RE.sub("养护", name)
    name = re.sub(
        r"(?:新客|专享|福利|王牌|特价|优惠|套餐|体验)",
        "",
        name,
    )
    return name.strip(" ，,。；;！!：:+＋➕-_")


def _offer_service_label(offer: dict) -> str:
    names = []
    components = offer.get("components")
    if isinstance(components, list):
        names.extend(
            _neutral_service_name(item.get("name"))
            for item in components
            if isinstance(item, dict)
        )
    service_items = offer.get("service_items")
    if isinstance(service_items, list):
        names.extend(_neutral_service_name(item) for item in service_items)
    names.append(_neutral_service_name(offer.get("name")))
    names = list(dict.fromkeys(name for name in names if name))
    joined = " ".join(names)
    lowered = joined.casefold()
    if "推拿" in joined and "热敷" in joined:
        return "推拿热敷"
    if "按摩" in joined and "热敷" in joined:
        return "按摩热敷"
    if "精油" in joined and "spa" in lowered:
        return "精油SPA"
    if "推拿" in joined:
        return "推拿项目"
    if "按摩" in joined:
        return "按摩项目"
    if "产康" in joined or "孕产" in joined:
        return "孕产养护"
    first = names[0] if names else ""
    if first and _spoken_character_count([first]) <= 8:
        return first
    return "本次项目"


def _offer_value_line(offer: dict, *, compact: bool = False) -> str:
    price = _offer_price(offer)
    duration = _offer_duration(offer)
    label = "" if compact else _offer_service_label(offer)
    if duration and price:
        if compact:
            return f"{duration}，{price}。"
        return f"{duration}{label}，{price}。"
    if duration:
        if compact:
            return f"本次{duration}，内容以确认信息为准。"
        return f"{duration}{label}，内容以确认信息为准。"
    if price:
        if compact:
            return f"本次{price}。"
        return f"{label}，本次{price}。"
    if label != "本次项目":
        return f"本次是{label}，内容按确认信息说明。"
    return "先看清本次服务内容，再决定怎么安排。"


def _non_offer_value_line(source_text: str) -> str:
    claims = []
    if re.search(r"不(?:会|用)?推销|零推销|没有推销", source_text):
        claims.append("不推销")
    if re.search(r"不(?:用|需)?办卡|无需办卡", source_text):
        claims.append("不办卡")
    if re.search(r"按次(?:收费|买单|付费)", source_text):
        claims.append("按次收费")
    if claims:
        return "、".join(claims[:3]) + "，先把规则说清。"
    return "先看真实服务内容，再决定怎么安排。"


def _non_offer_value_options(source_text: str) -> tuple[str, ...]:
    full = _non_offer_value_line(source_text)
    compact = (
        "先确认收费和服务规则。"
        if re.search(r"推销|办卡|按次", source_text)
        else "先看真实服务内容。"
    )
    return tuple(dict.fromkeys((full, compact)))


def _dialogue_lines(
    source_text: str,
    script: dict,
    store: dict,
    offer: dict | None,
) -> list[str]:
    source_hook = _safe_source_hook(source_text, script, store)
    trigger_options = tuple(dict.fromkeys((
        source_hook,
        _short_hook_variant(source_hook),
    )))
    cta_options = (
        "到店前先确认规则。",
        "先确认内容和使用规则。",
    )
    if _offer_has_facts(offer):
        assert isinstance(offer, dict)
        value_options = (
            _offer_value_line(offer),
            _offer_value_line(offer, compact=True),
        )
    else:
        value_options = _non_offer_value_options(source_text)

    for trigger in trigger_options:
        candidates = []
        for value in value_options:
            for cta in cta_options:
                lines = [trigger, value, cta]
                count = _spoken_character_count(lines)
                candidates.append((count, lines))
                if 30 <= count <= 46:
                    return lines
        for count, lines in candidates:
            if 24 <= count <= 52:
                return lines
    raise ValueError("已确认项目信息过长，无法安全压缩到15秒")


def _adaptation_note(
    source_text: str,
    declared_duration,
    *,
    has_offer: bool,
) -> str:
    duration_text = (
        f"原稿声明{declared_duration}秒"
        if declared_duration is not None
        else "原稿未声明时长"
    )
    notes = [
        f"{duration_text}；已生成一份独立的15秒适配稿，"
        "原文完整保存在source_script_snapshot，未静默截断。"
    ]
    if _OUTCOME_CLAIM_RE.search(source_text):
        notes.append("原文效果承诺未进入锁定台词，已改为中性服务表达。")
    if has_offer:
        notes.append("价格和项目时长仅采用本次传入的已确认offer。")
    else:
        notes.append("未提供offer，因此15秒稿不写价格或项目时长。")
    return " ".join(notes)


def _safe_style_direction(script: dict) -> str:
    raw = " ".join((
        _text(script.get("style")),
        _text(script.get("title")),
    ))
    if re.search(r"专业|干货|简洁|干练|信任", raw):
        return "专业简洁、信息节奏清晰"
    if re.search(r"沉浸|第一视角", raw):
        return "沉浸真实、镜头节奏舒缓"
    if re.search(r"共情|温柔|走心", raw):
        return "温柔生活化、共情但不夸大"
    if re.search(r"舒适|治愈", raw):
        return "舒适柔和、空间氛围舒缓"
    if re.search(r"体验|口碑", raw):
        return "真实体验、细节跟拍感"
    if re.search(r"接地气|真实|种草", raw):
        return "真实直接、日常口语感"
    return "真实直接、画面跟随原稿需求"


def _source_visual_requirements(script: dict) -> list[str]:
    raw = script.get("visual_requirements")
    if isinstance(raw, list):
        return list(dict.fromkeys(_text(item) for item in raw if _text(item)))
    if isinstance(raw, str) and raw.strip():
        return [raw.strip()]
    return []


def _safe_visual_cue(value: str, *, allow_visible_subject: bool) -> str:
    """Translate a source visual request into an executable, evidence-safe cue."""

    source = _strip_unconfirmed_offer_facts(
        _neutralize_health_language(_text(value))
    )
    if not source:
        return "真实门店空间的局部空镜"
    if allow_visible_subject:
        return source

    if re.search(r"品牌\s*(?:logo)?|logo", source, re.I):
        if re.search(r"15\s*年|资质", source):
            return "品牌标识与已确认年限信息卡特写"
        return "品牌标识的稳定特写"
    if re.search(r"门头|入口|进店", source):
        if "第一视角" in source:
            return "第一视角沿入口推进到环境全景"
        return "门头与入口动线的快速推进镜头"
    if re.search(r"价目表|价格|时长|套餐", source):
        return "已确认项目价格与时长的大字信息卡"
    if re.search(r"草本|热敷", source):
        return "草本热敷用品与温热质感的局部特写"
    if re.search(r"精油|SPA", source, re.I):
        return "精油与项目用品的质感特写"
    if re.search(r"办公|手机|低头", source):
        return "办公桌、电脑与手机的久坐日常空镜"
    if re.search(r"暖色|温馨", source):
        return "暖色调温馨门店的环境空镜"
    if re.search(r"孕期|产后|育儿|备孕", source):
        return "孕期与产后服务范围的分阶段信息卡"
    if re.search(r"高清|柔和画质", source):
        return "柔和光线下的真实门店环境特写"
    if re.search(r"操作|服务|项目|精细化|一对一", source):
        return "项目用品与服务流程的中性细节特写"
    if re.search(r"门店|环境|全景|空间", source):
        return "真实门店环境的空间全景"
    if _VISIBLE_SUBJECT_TERMS_RE.search(source):
        return "与原需求同主题的真实服务空间空镜"
    return source


def _visual_adaptation_map(script: dict, presenter_mode: str) -> list[dict]:
    allow_visible_subject = presenter_mode in {"platform", "own", "generated"}
    source_rows = _source_visual_requirements(script)
    if not source_rows:
        source_rows = ["真实门店场景"]
    return [
        {
            "source": value,
            "execution": _safe_visual_cue(
                value,
                allow_visible_subject=allow_visible_subject,
            ),
        }
        for value in source_rows
    ]


def _imported_script_id(script: dict, route_id: str) -> str:
    raw = _text(script.get("temp_id") or script.get("id"))
    safe = re.sub(r"[^a-z0-9_-]+", "_", raw.casefold()).strip("_")
    if safe:
        return f"imported_{safe[:48]}"
    return f"imported_{route_id}"


def _asset_plan(
    presenter_mode: str,
    *,
    product_required: bool = False,
    store_required: bool = True,
    stable_person_required: bool = False,
    generated_story_frame_required: bool = False,
    generated_story_frame_subjects: list[str] | None = None,
) -> dict:
    requirements = []
    if store_required:
        requirements.append({
            "requirement_id": "store_scene",
            "label": "本条需要的真实门店场景",
            "purpose": "承载原口播压缩后的四个连续叙事节拍",
            "allowed_asset_kinds": ["scene"],
            "count": 1,
            "required": True,
            "used_by_visual_beats": [
                "opening_beat",
                "reaction_beat",
                "value_beat",
                "closing_beat",
            ],
        })
    if stable_person_required:
        requirements.append({
            "requirement_id": "character_reference",
            "label": "脚本反复出现的统一人物",
            "purpose": "固定跨画面人物身份，不承担镜内口播",
            "allowed_asset_kinds": ["person"],
            "count": 1,
            "required": True,
            "used_by_visual_beats": ["reaction_beat", "value_beat"],
        })
    if generated_story_frame_required:
        requirements.append({
            "requirement_id": "generated_story_frame",
            "label": "AI 按脚本生成的人物与服务参考画面",
            "purpose": (
                "固定人物状态、服务动作和脚本画面风格："
                + "；".join(generated_story_frame_subjects or [])[:500]
            ).rstrip("："),
            "allowed_asset_kinds": ["scene"],
            "count": 1,
            "required": True,
            "used_by_visual_beats": (
                ["reaction_beat", "value_beat"]
                if store_required else
                ["opening_beat", "reaction_beat", "value_beat", "closing_beat"]
            ),
        })
    if product_required:
        requirements.append({
            "requirement_id": "project_detail",
            "label": "脚本提到的项目或产品参考图",
            "purpose": "在价值节拍中使用商家确认的真实项目细节",
            "allowed_asset_kinds": ["product"],
            "count": 1,
            "required": True,
            "used_by_visual_beats": ["value_beat"],
        })
    return {
        "requirements": requirements,
        "selection_guidance": (
            "真实门店和指定实物只用商家素材；人物完全按脚本文字生成，"
            "不上传人物或 AI 人脸参考图。"
        ),
    }


def _visual_beats(
    presenter_mode: str,
    *,
    product_required: bool = False,
    store_required: bool = True,
    stable_person_required: bool = False,
    generated_story_frame_required: bool = False,
    visual_adaptation: list[dict] | None = None,
    style_direction: str = "",
) -> list[dict]:
    cues = [
        _text(item.get("execution"))
        for item in (visual_adaptation or [])
        if isinstance(item, dict) and _text(item.get("execution"))
    ]
    if not cues:
        cues = ["真实门店场景的局部空镜"]
    opening_cue = cues[0]
    reaction_cue = cues[1] if len(cues) > 1 else cues[0]
    value_cue = cues[2] if len(cues) > 2 else cues[-1]
    closing_cue = cues[3] if len(cues) > 3 else cues[-1]
    base_asset_ids = ["store_scene"] if store_required else []
    if generated_story_frame_required:
        base_asset_ids.append("generated_story_frame")
    if stable_person_required:
        base_asset_ids.append("character_reference")
    if not base_asset_ids:
        base_asset_ids = ["store_scene"]
    opening_asset_ids = (
        ["store_scene"] if store_required else [base_asset_ids[0]]
    )
    closing_asset_ids = list(opening_asset_ids)
    reaction_visual = (
        f"已授权出镜主体与{reaction_cue}"
        if presenter_mode in {"platform", "own"}
        else f"按脚本生成的统一人物画面与{reaction_cue}"
        if generated_story_frame_required
        else reaction_cue
    )
    reaction_action = (
        "第一句落下后，随原稿画面语义切换到中景"
        if presenter_mode in {"platform", "own"}
        else "第一句画外音落下，镜头立即切到该画面要求的另一构图"
    )
    value_visual = (
        f"已授权出镜主体与{value_cue}"
        if presenter_mode in {"platform", "own"}
        else f"按脚本生成的统一人物画面与{value_cue}"
        if generated_story_frame_required
        else value_cue
    )
    value_asset_ids = list(base_asset_ids)
    if product_required:
        value_asset_ids.append("project_detail")
        value_visual = (
            f"{value_cue}，并结合商家确认的项目细节参考"
        )
    style_note = style_direction or "跟随原稿风格"
    return [
        {
            "beat_id": "opening_beat",
            "start_seconds": 0,
            "end_seconds": 3.2,
            "narrative_role": "trigger",
            "purpose": f"用原稿独特开头建立刺激，执行风格：{style_note}",
            "visual": opening_cue,
            "primary_action": "环境声起后，镜头从第一个画面要点推进并建立空间关系",
            "camera": "原稿开场画面对应的局部中景",
            "dialogue_segment_ids": ["opening_voice"],
            "sound_continuity": "保留真实环境声",
            "asset_requirement_ids": opening_asset_ids,
        },
        {
            "beat_id": "reaction_beat",
            "start_seconds": 3.2,
            "end_seconds": 6.6,
            "narrative_role": "reaction",
            "purpose": "让原稿首句触发画面语义的立即切换",
            "visual": reaction_visual,
            "primary_action": reaction_action,
            "camera": "与第一画面要点形成差异的中景",
            "dialogue_segment_ids": ["value_voice"],
            "sound_continuity": "延续上一拍环境声",
            "asset_requirement_ids": list(base_asset_ids),
        },
        {
            "beat_id": "value_beat",
            "start_seconds": 6.6,
            "end_seconds": 11.2,
            "narrative_role": "value",
            "purpose": "用锁定台词落实已确认的本次信息，不读取原稿未确认价格时长",
            "visual": value_visual,
            "primary_action": "第二句声音进入时，焦点转向原稿指定的项目或信息细节",
            "camera": "信息细节中近景",
            "dialogue_segment_ids": ["value_voice"],
            "sound_continuity": "延续上一拍台词，不重复朗读",
            "asset_requirement_ids": value_asset_ids,
        },
        {
            "beat_id": "closing_beat",
            "start_seconds": 11.2,
            "end_seconds": 15,
            "narrative_role": "cta",
            "purpose": "用原稿最后一个画面要点完成低压力收口",
            "visual": closing_cue,
            "primary_action": "最后一句画外音响起，构图由细节拉回最后一个画面要点形成呼应",
            "camera": "原稿结尾画面对应的稳定镜头",
            "dialogue_segment_ids": ["closing_voice"],
            "sound_continuity": "画外音自然收尾",
            "asset_requirement_ids": closing_asset_ids,
        },
    ]


def build_imported_script_candidate(
    script,
    store,
    offer=None,
    presenter_mode="none",
    visual_reference_plan=None,
    has_generated_story_frame=False,
):
    """Return a validated canonical 15-second candidate for an imported script.

    ``source_script_snapshot`` is always a full deep copy.  The short dialogue
    is a new adaptation, never a prefix slice of the original text.  Monetary
    and duration facts come exclusively from the explicit ``offer`` argument.
    """

    if not isinstance(script, dict):
        raise ValueError("导入脚本必须是对象")
    if not isinstance(store, dict):
        raise ValueError("门店信息必须是对象")
    if offer is not None and not isinstance(offer, dict):
        raise ValueError("项目信息必须是对象")
    presenter_mode = _text(presenter_mode) or "none"
    if presenter_mode not in {"none", "platform", "own", "deferred", "generated"}:
        raise ValueError("常规引流人物模式无效")

    source_text = _source_spoken_text(script)
    if not source_text:
        raise ValueError("导入脚本缺少可压缩的口播台词")
    source_snapshot = copy.deepcopy(script)
    declared_duration = _declared_duration(script)
    has_offer = _offer_has_facts(offer)
    lines = _dialogue_lines(source_text, script, store, offer)
    cta = lines[-1]
    note = _adaptation_note(
        source_text,
        declared_duration,
        has_offer=has_offer,
    )
    route_id = "massage_local_benefit" if has_offer else "massage_after_work"
    offer_fact_refs = ["current_campaign_offer"] if has_offer else []
    if has_offer and isinstance(offer, dict):
        components = offer.get("components")
        if isinstance(components, list):
            offer_fact_refs.extend(
                f"current_campaign_component_{index}"
                for index, item in enumerate(components, 1)
                if isinstance(item, dict) and _text(item.get("name"))
            )
    fact_refs = [
        "store_identity",
        "imported_confirmed_script",
        *offer_fact_refs,
    ]
    health_claim_adjusted = bool(_OUTCOME_CLAIM_RE.search(source_text))
    reference_plan = (
        visual_reference_plan
        if isinstance(visual_reference_plan, dict)
        else build_visual_reference_plan(script)
    )
    has_visible_people = bool(reference_plan.get("has_visible_people"))
    product_required = bool(reference_plan.get("needs_reference_product"))
    # Imported-script P0 uses text-only fictional people.  Even if an older
    # client sends a generated story-frame flag, it must never become a video
    # reference binding.
    stable_person_required = False
    generated_story_frame_required = False
    store_required = True
    source_style = _text(script.get("style"))
    style_direction = _safe_style_direction(script)
    visual_adaptation = _visual_adaptation_map(script, presenter_mode)
    source_visual_requirements = _source_visual_requirements(script)
    visibility = (
        "on_screen" if presenter_mode in {"platform", "own"} else "voice_over"
    )
    title = _text(script.get("title")) or "已确认导入口播"
    value_expression = (
        _offer_value_line(offer, compact=True).rstrip("。")
        if has_offer and isinstance(offer, dict)
        else "不补写价格时长，只说真实服务内容"
    )
    opening_visual = visual_adaptation[0]["execution"]
    value_visual = visual_adaptation[min(2, len(visual_adaptation) - 1)][
        "execution"
    ]
    candidate = {
        "route_id": route_id,
        "direction_type": f"已确认长口播15秒适配·{style_direction}",
        "direction_instruction": (
            f"保留原稿首句与“{style_direction}”，"
            "将台词、价值与原画面需求锁定为15秒"
        ),
        "title": f"{title}·15秒适配",
        "creative_event": (
            f"原稿首句“{lines[0]}”触发画面从"
            f"“{opening_visual}”转到“{value_visual}”"
        ),
        "interaction_trigger": f"保留原口播独特刺激：{lines[0]}",
        "emotional_turn": f"按{style_direction}从开场需求转向确认内容和规则",
        "offer_value_expression": value_expression,
        "first_hook": lines[0],
        "core_selling_point": value_expression,
        "why_this_works": (
            "首句、风格和画面仍可追溯到该条原稿，"
            "价格与时长只用已确认信息"
        ),
        "target_audience": "正在比较到店选择的人",
        "source_style": source_style,
        "style_direction": style_direction,
        "source_visual_requirements": copy.deepcopy(source_visual_requirements),
        "visual_adaptation_map": copy.deepcopy(visual_adaptation),
        "source_script_snapshot": source_snapshot,
        "declared_duration_seconds": declared_duration,
        "adaptation_note": note,
        "source_offer_snapshot": copy.deepcopy(offer) if has_offer else None,
        "script_json": {
            "script_id": _imported_script_id(script, route_id),
            "duration_seconds": 15,
            "source_script_snapshot": copy.deepcopy(source_snapshot),
            "declared_duration_seconds": declared_duration,
            "adaptation_note": note,
            "source_offer_snapshot": copy.deepcopy(offer) if has_offer else None,
            "source_style": source_style,
            "style_direction": style_direction,
            "source_visual_requirements": copy.deepcopy(
                source_visual_requirements
            ),
            "visual_adaptation_map": copy.deepcopy(visual_adaptation),
            "dialogue_segments": [
                {
                    "segment_id": "opening_voice",
                    "speaker_role": "顾虑画外音",
                    "visibility": "voice_over",
                    "exact_text": lines[0],
                    "delivery": f"保留原稿首句语气，{style_direction}",
                    "start_at_hint": 0,
                },
                {
                    "segment_id": "value_voice",
                    "speaker_role": (
                        "出镜口播"
                        if presenter_mode in {"platform", "own"}
                        else "门店画外音"
                    ),
                    "visibility": visibility,
                    "exact_text": lines[1],
                    "delivery": "清楚落下已确认信息，不夸大",
                    "start_at_hint": 3.2,
                },
                {
                    "segment_id": "closing_voice",
                    "speaker_role": "收口画外音",
                    "visibility": "voice_over",
                    "exact_text": cta,
                    "delivery": "放慢语速，低压力收口",
                    "start_at_hint": 11.2,
                },
            ],
            "visual_beats": _visual_beats(
                presenter_mode,
                product_required=product_required,
                store_required=store_required,
                stable_person_required=stable_person_required,
                generated_story_frame_required=generated_story_frame_required,
                visual_adaptation=visual_adaptation,
                style_direction=style_direction,
            ),
            "asset_requirements": _asset_plan(
                presenter_mode,
                product_required=product_required,
                store_required=store_required,
                stable_person_required=stable_person_required,
                generated_story_frame_required=generated_story_frame_required,
                generated_story_frame_subjects=list(
                    reference_plan.get("person_subjects") or []
                ),
            ),
            "visual_reference_plan": copy.deepcopy(reference_plan),
            "cta": cta,
            "fact_refs": fact_refs,
            "risk_notes": (
                ["原口播包含效果承诺；15秒适配稿已使用中性服务表达。"]
                if health_claim_adjusted
                else []
            ),
        },
    }

    upgraded = upgrade_massage_candidate(
        candidate,
        presenter_mode=presenter_mode,
    )
    available_asset_kinds = {"scene"}
    if presenter_mode in {"platform", "own"} or stable_person_required:
        available_asset_kinds.add("person")
    if product_required:
        available_asset_kinds.add("product")
    validate_massage_candidate_quality(
        upgraded,
        store_name=_text(store.get("name")),
        city=_text(store.get("city")),
        has_current_offer=has_offer,
        current_offer_value_fact_refs=offer_fact_refs,
        confirmed_cta_text=cta,
        available_asset_kinds=available_asset_kinds,
    )
    return upgraded
