"""Text-model adapter for the independent group-buy co-creation domain."""

from __future__ import annotations

import copy
import json

from services.text_model_client import config as text_model_config


_SYSTEM_PROMPT = """你是本地生活团购短视频的共创编剧。右侧是你与商家的真实对话，左侧是只有商家确认后才会改变的脚本。你要先判断本轮是在讨论、需要追问，还是已经足够明确，可以形成一份待同步建议。

只返回 JSON。除首稿外，每轮都必须返回 response_type，且只能是 discussion、clarification、proposal 三者之一：
- discussion：回答问题、分析方向或继续讨论，只返回 {"response_type":"discussion","reply":"..."}。
- clarification：修改意图还不够明确，先问一个最关键的问题，只返回 {"response_type":"clarification","reply":"..."}。
- proposal：用户已经明确要求修改，返回完整双轨稿；不能只返回改动片段。

首稿或 proposal 返回：
{
  "response_type":"proposal",
  "reply":"给商家的简短说明",
  "change_summary":"本版调整摘要",
  "draft":{
    "title":"",
    "target_duration":18,
    "visual_brief":"兼容用的整体画面摘要",
    "visual_beats":[{"id":"visual-1","title":"","start":0,"end":3,"visual":"","action":"","camera":"","reference_roles":["person","store_scene"]}],
    "dialogue_segments":[{"segment_id":"hook","exact_text":"逐字口播","start":0,"end":7}],
    "asset_requirements":{"required_asset_roles":["person","voice","store_scene"],"person_required":true,"voice_required":true}
  }
}

硬规则：
1. target_duration 是 15 至 40 的整数。start/end 都是相对整秒。
2. 画面轨 1 至 8 段，按时间连续覆盖 0 至 target_duration，同轨不重叠；每段都写清画面、动作和单一运镜。
3. 口播轨 1 至 8 段，同轨不重叠但允许静音空档；一句口播可以跨多个画面，不能为了和画面数量对齐而硬拆台词。
4. proposal 必须显式返回 title、target_duration、visual_brief、visual_beats、dialogue_segments、asset_requirements 组成的完整 draft。除非用户明确要求，不要改变另一条轨道；涉及“晚一点说、从某画面开始说”等请求时只调整时间关系，不擅自改台词。
5. 只能使用输入中已确认的门店和团购事实。不得新增价格、服务时长、疗效或具体素材事实；不得使用治疗、治愈、根治、保证见效、全网最低等表达。正常首稿按“店长本人自然口播”设计，保留 person、voice、store_scene 三类素材角色；只有商家明确要求无人出镜时，才移除 person，并把画面改为真实场景承接口播。
6. 生成前只是画面设计，不得声称已有成片、缩略图或实际生成画面；不要要求字幕、价格卡、Logo、水印或二维码。
7. current_draft 只是左侧已应用稿，用来对照；working_draft 是本轮唯一编辑基线。存在 pending_draft 时，working_draft 就是这份尚未同步的新稿，proposal 必须从 working_draft 继续修改，不能退回 current_draft 重写。不要把 pending_draft 当成已经应用，也不要声称已经替用户同步。
8. 若 intent_constraints.duration_extension=true 且 visual_only=false，并且新版 target_duration 增加，必须同步扩写或重新安排口播；不能只把画面拉长并让原口播很早结束。末句后最多保留自然静音 min(5秒, 总时长20%)。若 visual_only=true，则按用户要求保留原口播。
9. speech_budget 是本轮口播与拼接的明确预算：有效口播单位只统计中英文、字母和数字，标点与空格不计；口播总量不得超过 recommended_max_speech_units。若自行增加静音空档，每少1秒可播窗口就相应减少 recommended_units_per_second 个单位。任何单段都不得超过 absolute_max_units_per_segment_second。口播段不得跨越 preferred_pause_boundaries_seconds，切点应落在句末或静音空档；切点本身不额外占用一秒。
10. repair_context（若有）表示上一候选稿未通过本地检查。只按其中 instruction 和 safe_values 修正本轮完整稿，不要复述错误，不要改变已确认事实，也不要假装上一候选稿已经同步到左侧。
"""


_RESPONSE_TYPES = frozenset({"discussion", "clarification", "proposal"})
_COMPLETE_DRAFT_FIELDS = frozenset({
    "title",
    "target_duration",
    "visual_brief",
    "visual_beats",
    "dialogue_segments",
    "asset_requirements",
})
_REPAIR_CODES = frozenset({
    "ai_duration_extension_incomplete",
    "ai_proposal_invalid",
    "ai_repair_incomplete",
    "asset_requirements_invalid",
    "dialogue_generation_partition_invalid",
    "dialogue_timeline_incomplete",
    "dialogue_timeline_out_of_range",
    "dialogue_timeline_overlap",
    "dialogue_too_dense",
    "script_draft_invalid",
    "script_segments_invalid",
    "script_too_long",
    "target_duration_conflict",
    "target_duration_invalid",
    "timeline_allocation_failed",
    "timeline_seconds_invalid",
    "unconfirmed_measured_fact",
    "unsafe_script_claim",
    "visual_beats_invalid",
    "visual_brief_invalid",
    "visual_timeline_gap",
    "visual_timeline_incomplete",
    "visual_timeline_out_of_range",
    "visual_timeline_overlap",
})
_REPAIR_NUMBER_FIELDS = frozenset({
    "allowed_trailing_silence",
    "current_duration",
    "estimated_speech_seconds",
    "last_dialogue_end",
    "max_speech_units",
    "max_units_per_second",
    "playable_window_seconds",
    "proposal_duration",
    "segment_duration_seconds",
    "segment_index",
    "speech_units",
    "speech_units_per_second",
    "target_duration",
    "trailing_silence",
    "visual_index",
})


class CocreateModelUnavailableError(RuntimeError):
    """Raised when a later chat turn has no configured text model."""

    code = "ai_model_unavailable"
    status = 503


class CocreateInvalidResponseError(ValueError):
    """Safe, retryable marker for malformed model output."""

    code = "invalid_response"
    category = "invalid_response"
    status = 502
    retryable = True


def _initial_instruction(payload):
    instruction = str((payload or {}).get("instruction") or "").strip()
    if instruction:
        return instruction[:300]
    return "商家暂时没有具体想法。先写一版真诚、直接、不夸大效果的团购引流口播。"


def _initial_seed(locked_context):
    store = (locked_context or {}).get("store") or {}
    offer = (locked_context or {}).get("offer") or {}
    store_name = str(store.get("name") or "这家门店").strip()
    offer_name = str(offer.get("name") or "已确认团购").strip()
    return {
        "schema_version": 2,
        "title": f"{offer_name}引流脚本",
        "target_duration": 18,
        "dialogue_segments": [
            {
                "segment_id": "hook",
                "exact_text": f"想找靠谱的到店服务，可以先看看{store_name}。",
                "start": 0,
                "end": 6,
            },
            {
                "segment_id": "value",
                "exact_text": f"这次主推{offer_name}，具体内容以团购详情为准。",
                "start": 6,
                "end": 14,
            },
            {
                "segment_id": "cta",
                "exact_text": "觉得适合自己，再按页面说明预约到店。",
                "start": 14,
                "end": 18,
            },
        ],
        "visual_brief": (
            "使用后续选择的店长人物与真实门店素材，由店长自然口播并呈现"
            "到店与服务氛围；"
            "无字幕、无贴纸、无屏幕文字。"
        ),
        "visual_beats": [
            {
                "id": "visual-1",
                "title": "门店环境建立",
                "start": 0,
                "end": 3,
                "visual": "选定店长在真实门店空间自然开场",
                "action": "店长面对镜头自然开口，镜头带出整洁服务区域",
                "camera": "中景缓慢推进",
                "reference_roles": ["person", "store_scene"],
            },
            {
                "id": "visual-2",
                "title": "服务氛围",
                "start": 3,
                "end": 8,
                "visual": "选定店长围绕已确认项目呈现自然服务氛围",
                "action": "店长完成一个连续可见的服务准备动作",
                "camera": "稳定中景",
                "reference_roles": ["person", "store_scene"],
            },
            {
                "id": "visual-3",
                "title": "真实细节",
                "start": 8,
                "end": 14,
                "visual": "真实空间与服务细节承接口播重点",
                "action": "沿同一空间自然展示整洁细节",
                "camera": "单一细节推进",
                "reference_roles": ["person", "store_scene"],
            },
            {
                "id": "visual-4",
                "title": "自然收尾",
                "start": 14,
                "end": 18,
                "visual": "选定店长在门店整体氛围中完成自然邀请",
                "action": "店长自然收尾，镜头稳定停留后结束",
                "camera": "中景缓慢收束",
                "reference_roles": ["person", "store_scene"],
            },
        ],
        "asset_requirements": {
            "required_asset_roles": ["person", "voice", "store_scene"],
            "person_required": True,
            "voice_required": True,
        },
    }


def _safe_speech_budget(value):
    if not isinstance(value, dict):
        return None
    number_fields = (
        "target_duration_seconds",
        "playable_window_seconds",
        "recommended_units_per_second",
        "recommended_max_speech_units",
        "absolute_max_units_per_segment_second",
    )
    result = {
        key: value.get(key)
        for key in number_fields
        if not isinstance(value.get(key), bool)
        and isinstance(value.get(key), (int, float))
    }
    boundaries = value.get("preferred_pause_boundaries_seconds")
    if isinstance(boundaries, list) and all(
        not isinstance(item, bool) and isinstance(item, (int, float))
        for item in boundaries
    ):
        result["preferred_pause_boundaries_seconds"] = boundaries[:2]
    clips = value.get("suggested_generation_segments")
    if isinstance(clips, list):
        safe_clips = []
        for row in clips[:3]:
            if not isinstance(row, dict):
                continue
            safe_row = {
                key: row.get(key)
                for key in ("index", "start", "end")
                if not isinstance(row.get(key), bool)
                and isinstance(row.get(key), (int, float))
            }
            if {"start", "end"} <= set(safe_row):
                safe_clips.append(safe_row)
        if safe_clips:
            result["suggested_generation_segments"] = safe_clips
    result["counting_rule"] = "仅统计中英文、字母和数字，标点与空格不计"
    result["pause_rule"] = (
        "口播段不要跨越建议切点；切点落在句末或静音空档即可，"
        "切点本身不额外扣除口播秒数"
    )
    return result or None


def _safe_repair_context(value):
    if not isinstance(value, dict):
        return None
    code = str(value.get("code") or "").strip()[:80]
    instruction = str(value.get("instruction") or "").strip()[:300]
    try:
        repair_round = max(1, min(3, int(value.get("repair_round") or 1)))
    except (TypeError, ValueError):
        repair_round = 1
    if code not in _REPAIR_CODES or not instruction:
        return None
    safe_values = {}
    for key, item in (value.get("safe_values") or {}).items():
        if not isinstance(key, str):
            continue
        if (
            key in _REPAIR_NUMBER_FIELDS
            and not isinstance(item, bool)
            and isinstance(item, (int, float))
        ):
            safe_values[key[:80]] = item
        elif key == "preferred_pause_boundaries_seconds" and (
            isinstance(item, list)
            and all(
                not isinstance(number, bool)
                and isinstance(number, (int, float))
                for number in item
            )
        ):
            safe_values[key] = item[:2]
    return {
        "code": code,
        "repair_round": repair_round,
        "safe_values": safe_values,
        "instruction": instruction,
    }


def _decode_json_response(response):
    content = response[0] if isinstance(response, tuple) else response
    if isinstance(content, dict):
        result = content
    else:
        raw = str(content or "").strip()
        if raw.startswith("```"):
            lines = raw.splitlines()
            raw = "\n".join(lines[1:-1]).strip() if len(lines) > 2 else ""
        try:
            result = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise CocreateInvalidResponseError(
                "co-create model response must be valid JSON"
            ) from exc
    if not isinstance(result, dict):
        raise CocreateInvalidResponseError(
            "co-create model response must be a mapping"
        )
    return result


def _with_compatible_timing(rows, reference_rows):
    rows = rows if isinstance(rows, list) else []
    references = {
        str(row.get("segment_id") or row.get("id") or "").strip(): row
        for row in reference_rows if isinstance(row, dict)
    }
    result = []
    for index, raw in enumerate(rows, 1):
        if not isinstance(raw, dict):
            result.append(raw)
            continue
        row = copy.deepcopy(raw)
        segment_id = str(
            row.get("segment_id") or row.get("id") or f"line-{index}"
        ).strip()
        row["segment_id"] = segment_id
        if not row.get("exact_text") and row.get("text"):
            row["exact_text"] = row.get("text")
        reference = references.get(segment_id) or {}
        if row.get("start") is None and row.get("start_seconds") is None:
            row["start"] = reference.get("start")
        if row.get("end") is None and row.get("end_seconds") is None:
            row["end"] = reference.get("end")
        result.append(row)
    return result


def _proposed_mapping(result):
    return (
        result.get("draft")
        if isinstance(result.get("draft"), dict)
        else result.get("proposal")
        if isinstance(result.get("proposal"), dict)
        else result
    )


def _proposal_draft(result, reference, *, require_complete=False):
    proposed = _proposed_mapping(result)
    if require_complete:
        missing = sorted(_COMPLETE_DRAFT_FIELDS - set(proposed))
        if missing:
            raise CocreateInvalidResponseError(
                "co-create proposal must contain a complete dual-track draft: "
                + ", ".join(missing)
            )
        # Do not repair a later proposal from the applied draft.  A partial
        # model response is a failed turn, never a silently completed version.
        return {
            "schema_version": 2,
            "title": copy.deepcopy(proposed.get("title")),
            "target_duration": copy.deepcopy(proposed.get("target_duration")),
            "dialogue_segments": copy.deepcopy(
                proposed.get("dialogue_segments")
            ),
            "visual_brief": copy.deepcopy(proposed.get("visual_brief")),
            "visual_beats": copy.deepcopy(proposed.get("visual_beats")),
            "asset_requirements": copy.deepcopy(
                proposed.get("asset_requirements")
            ),
        }
    dialogue = (
        proposed.get("dialogue_segments")
        or proposed.get("segments")
        or reference.get("dialogue_segments")
        or []
    )
    return {
        **copy.deepcopy(reference),
        "schema_version": 2,
        "title": proposed.get("title") or reference.get("title"),
        "target_duration": (
            proposed.get("target_duration")
            or proposed.get("target_duration_seconds")
            or proposed.get("total_duration")
            or reference.get("target_duration")
            or 18
        ),
        "dialogue_segments": _with_compatible_timing(
            dialogue,
            reference.get("dialogue_segments") or [],
        ),
        "visual_brief": (
            proposed.get("visual_brief") or reference.get("visual_brief") or ""
        ),
        "visual_beats": copy.deepcopy(
            proposed.get("visual_beats")
            or reference.get("visual_beats")
            or []
        ),
        "asset_requirements": copy.deepcopy(
            proposed.get("asset_requirements")
            if isinstance(proposed.get("asset_requirements"), dict)
            else reference.get("asset_requirements") or {}
        ),
    }


def generate_group_buy_cocreate(payload, *, chat_json_fn):
    """Return the service generator contract using the configured text model.

    With no text-model key, callers should use the deterministic domain
    generator. The configured builder recovers the first draft locally;
    later-turn provider and parsing errors bubble up so the service can mark
    only that turn failed without mutating the current applied draft.
    """

    action = str((payload or {}).get("action") or "").strip().lower()
    locked_context = copy.deepcopy((payload or {}).get("locked_context") or {})
    seed = _initial_seed(locked_context)
    current = copy.deepcopy((payload or {}).get("current_draft") or seed)
    pending = (payload or {}).get("pending_draft")
    working_source = (payload or {}).get("working_draft")
    if not isinstance(working_source, dict):
        working_source = pending if isinstance(pending, dict) else current
    working = copy.deepcopy(working_source)
    user_payload = {
        "action": action,
        "instruction": (
            _initial_instruction(payload)
            if action == "initial_draft"
            else str((payload or {}).get("instruction") or "").strip()[:300]
        ),
        "confirmed_store_and_offer": locked_context,
        "current_draft": current,
        "working_draft": working,
        "intent_constraints": copy.deepcopy(
            (payload or {}).get("intent_constraints") or {}
        ),
        "recent_history": (payload or {}).get("history") or [],
    }
    speech_budget = _safe_speech_budget(
        (payload or {}).get("speech_budget")
    )
    if speech_budget:
        user_payload["speech_budget"] = speech_budget
    repair_context = _safe_repair_context(
        (payload or {}).get("repair_context")
    )
    if repair_context:
        user_payload["repair_context"] = repair_context
    if isinstance(pending, dict):
        user_payload["pending_draft"] = copy.deepcopy(pending)
    response = chat_json_fn(
        [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    user_payload,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            },
        ],
        max_tokens=2600,
        temperature=0.25,
        thinking_type="disabled",
        timeout_seconds=30,
        total_timeout_seconds=32,
        max_attempts=1,
    )
    result = _decode_json_response(response)
    if action == "initial_draft":
        draft = _proposal_draft(result, seed)
        return {
            "response_type": "proposal",
            "reply": result.get("reply") or "我先起了一版画面与口播双轨草稿。",
            "draft": draft,
        }

    raw_response_type = str(result.get("response_type") or "").strip().lower()
    if action == "discuss":
        response_type = (
            raw_response_type
            if raw_response_type in {"discussion", "clarification"}
            else "discussion"
        )
    elif action == "rewrite" and not raw_response_type:
        # Compatibility for callers that explicitly use the old rewrite
        # action.  New auto turns always require the model classification.
        response_type = "proposal"
    else:
        response_type = raw_response_type
    if response_type not in _RESPONSE_TYPES:
        raise CocreateInvalidResponseError(
            "co-create response_type must be discussion, clarification, or proposal"
        )
    reply = str(result.get("reply") or "").strip()
    if not reply:
        raise CocreateInvalidResponseError(
            "co-create response must contain a reply"
        )
    if response_type != "proposal":
        return {
            "response_type": response_type,
            "reply": reply,
            "proposal": None,
        }

    draft = _proposal_draft(result, working, require_complete=True)
    return {
        "response_type": "proposal",
        "reply": reply,
        "change_summary": result.get("change_summary") or "已按本轮方向调整完整双轨草稿。",
        "proposal": draft,
    }


def build_group_buy_cocreate_generator(*, chat_json_fn, fallback):
    """Use a local safety draft only for the first screen.

    Later chat turns require the real text model.  Returning a deterministic
    no-op as though it were a conversation would create a false success and is
    therefore deliberately forbidden even when no API key is configured.
    """

    configured = bool(text_model_config().get("api_key"))

    def generate(payload):
        action = str((payload or {}).get("action") or "").strip().lower()
        if not configured:
            if action == "initial_draft":
                return fallback(payload)
            raise CocreateModelUnavailableError(
                "text model is required for co-create chat turns"
            )
        try:
            return generate_group_buy_cocreate(payload, chat_json_fn=chat_json_fn)
        except Exception:
            # The first screen must remain usable during a temporary provider
            # outage, invalid JSON or malformed dual-track response. Later
            # turns surface the failure so the service can mark only that chat
            # operation failed and preserve the applied draft.
            if action == "initial_draft":
                return fallback(payload)
            raise

    return generate
