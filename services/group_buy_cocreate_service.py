"""Persisted domain model for the group-buy AI co-creation workspace.

This module deliberately stops at a confirmed-script handoff payload.  It does
not create a CreationRun, preview, plan, job, or any massage-template record.
The HTTP layer owns authentication and the existing video transaction; this
service owns durable chat, one applied draft, pending proposals, optimistic
concurrency, and the frozen group-buy facts used by the draft.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import threading
import time
from datetime import datetime, timezone


COCREATE_SCHEMA_VERSION = 2
COCREATE_DOMAIN = "group_buy_ai_cocreate"

MIN_TARGET_DURATION_SECONDS = 15
MAX_TARGET_DURATION_SECONDS = 40
MIN_GENERATION_SEGMENT_SECONDS = 4
MAX_GENERATION_SEGMENT_SECONDS = 15
MAX_GENERATION_SEGMENTS = 3
_MAX_SPEECH_UNITS_PER_SECOND = 6.0
# A small natural-language tolerance over the "about four" guidance avoids
# rejecting an otherwise normal sentence for a single unit in short windows.
_RECOMMENDED_SPEECH_UNITS_PER_SECOND = 4.1
COCREATE_RESPONSE_TYPES = frozenset({"discussion", "clarification", "proposal"})
COCREATE_APPLY_SECTIONS = ("dialogue", "visual", "meta")
CHAT_OPERATION_ACTIVE_STATUSES = frozenset({
    "queued",
    "running",
    "retrying",
    "cancel_requested",
})
CHAT_OPERATION_TERMINAL_STATUSES = frozenset({
    "succeeded",
    "failed",
    "cancelled",
})
CHAT_OPERATION_RECOVERABLE_CATEGORIES = frozenset({
    "timeout",
    "network",
    "rate_limited",
    "provider_unavailable",
    "invalid_response",
})
CHAT_OPERATION_MAX_ATTEMPTS = 3
_COMPLETE_PROPOSAL_FIELDS = frozenset({
    "title",
    "target_duration",
    "visual_brief",
    "visual_beats",
    "dialogue_segments",
    "asset_requirements",
})
_PARTIAL_TIMELINE_ERROR_CODES = frozenset({
    "target_duration_invalid",
    "target_duration_conflict",
    "timeline_seconds_invalid",
    "timeline_allocation_failed",
    "dialogue_timeline_incomplete",
    "dialogue_timeline_out_of_range",
    "dialogue_timeline_overlap",
    "dialogue_too_dense",
    "visual_timeline_incomplete",
    "visual_timeline_overlap",
    "visual_timeline_gap",
    "visual_timeline_out_of_range",
    "dialogue_generation_partition_invalid",
})
_STRICT_CONFIRMATION_MESSAGES = frozenset({
    "好就这样",
    "好的就这样",
    "可以就这样",
    "就这样",
    "就这样吧",
    "好就这么改",
    "按这个改",
    "就按这个改",
    "就按这版改",
    "全部应用",
    "同步到左边",
    "同步到左边吧",
    "应用这版",
    "应用这版吧",
})
_INITIAL_DRAFT_FALLBACK_ERROR_CODES = frozenset({
    "script_draft_invalid",
    "script_segments_invalid",
    "script_too_long",
    "visual_brief_invalid",
    "asset_requirements_invalid",
    "target_duration_invalid",
    "target_duration_conflict",
    "timeline_seconds_invalid",
    "timeline_allocation_failed",
    "dialogue_timeline_incomplete",
    "dialogue_timeline_out_of_range",
    "dialogue_timeline_overlap",
    "dialogue_too_dense",
    "visual_beats_invalid",
    "visual_timeline_incomplete",
    "visual_timeline_overlap",
    "visual_timeline_gap",
    "visual_timeline_out_of_range",
    "dialogue_generation_partition_invalid",
})
_REPAIRABLE_AI_VALIDATION_CODES = frozenset({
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
_SAFE_REPAIR_NUMBER_FIELDS = frozenset({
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

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,96}$")
_EXPLICIT_SECONDS_RE = re.compile(
    r"(?<![\d.])(?P<seconds>\d+(?:\.\d+)?)\s*(?:秒|[sS](?![A-Za-z]))"
)
_CONTEXTUAL_DURATION_REPLY_RE = re.compile(
    r"^\s*(?:(?:我想|想要|那就|就按|按|改成|调整到|做到|做成|大概|差不多|约)\s*)?"
    r"(?P<seconds>\d+(?:\.\d+)?)\s*(?:左右|上下)?\s*(?:吧|呢|可以)?"
    r"[。！!？?]?\s*$"
)
_DURATION_QUESTION_RE = re.compile(
    r"(?:时长.{0,24}?(?:多少|多久|多长|几\s*秒)|(?:多少|几)\s*秒)"
)
_DURATION_EXTENSION_RE = re.compile(
    r"(?:时长|时间|视频|成片|脚本|口播).{0,12}"
    r"(?:太短|不够|加长|延长|拉长|扩写|扩充|增加|变长|做长)"
    r"|(?:加长|延长|拉长|扩写|扩充|扩到|延到|增加时长|做长)"
    r".{0,12}(?:视频|成片|脚本|口播|时长|时间|秒|[sS])?"
    r"|(?:调整|改|做到|做成|扩|延长).{0,5}(?:到|为|成)\s*"
    r"\d+(?:\.\d+)?\s*(?:秒|[sS](?![A-Za-z]))"
)
_DURATION_CONFIRMATION_RE = re.compile(
    r"(?:要不要|是否|要按|就按|按).{0,16}?\d+(?:\.\d+)?\s*"
    r"(?:秒|[sS](?![A-Za-z])).{0,10}?(?:调整|改|制作|做|可以|吗|么)"
)
_SHORT_AFFIRMATIVE_RE = re.compile(
    r"^\s*(?:ok(?:ay)?|好|好的|可以|行|嗯|对|是|就这样|就按这个|按这个来)"
    r"[。！!？?~～]?\s*$",
    re.IGNORECASE,
)
_VISUAL_ONLY_EXTENSION_RE = re.compile(
    r"只(?:要|需|用)?(?:把)?(?:画面|镜头|分镜).{0,16}"
    r"(?:延长|加长|拉长|扩展|铺满|补足)"
    r"|(?:把|将)?[^，。！？]{0,10}(?:画面|镜头|分镜)"
    r"[^，。！？]{0,10}(?:延长|加长|拉长|扩展|铺满|补足)"
    r"|(?:口播|台词|文案).{0,12}"
    r"(?:保持不变|维持不变|不变|别改|不要改|不用改|原样|不增加|不用增加|不用加)"
    r"|(?:纯画面|画面留白|空镜|静音留白).{0,12}"
    r"(?:延长|加长|补足|即可|就行|就好)"
)
_DIALOGUE_EXTENSION_REQUIRED_RE = re.compile(
    r"(?:不要|不能)只.{0,12}(?:画面|镜头|分镜)"
    r"|(?:口播|台词|文案).{0,12}(?:也|要|需要|一起|同时).{0,8}"
    r"(?:加|扩|延长|增加|补充|重写)"
)
_DIALOGUE_SEMANTIC_NOISE_RE = re.compile(
    r"[\s，。！？、；：,.!?;:'\"“”‘’（）()【】\[\]—_-]+"
)
_MEASURED_FACT_RE = re.compile(
    r"(?<![A-Za-z0-9])\d+(?:\.\d+)?(?:\s*(?:元|块|分钟|小时|折|次|人|天|个月|年))?"
)
_UNSAFE_CLAIM_RULES = (
    (
        "medical_treatment_claim",
        re.compile(r"(?:根治|治愈|治好|治疗|药到病除|永不复发|彻底康复)"),
    ),
    (
        "guaranteed_result_claim",
        re.compile(r"(?:保证有效|保证见效|包治|立刻见效|马上见效|无效退款)"),
    ),
    (
        "absolute_marketing_claim",
        re.compile(r"(?:百分之百|100\s*%|全网最低|绝对有效|效果最好|行业第一|唯一选择)"),
    ),
)
_STORE_FACT_FIELDS = (
    "id",
    "name",
    "city",
    "industry",
    "main_project",
    "address",
    "description",
)
_OFFER_FACT_FIELDS = (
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


class GroupBuyCocreateError(ValueError):
    """Stable domain error suitable for an HTTP ``error_code`` field."""

    def __init__(self, code, message, *, status=409, details=None):
        super().__init__(message)
        self.code = str(code)
        self.status = int(status)
        self.details = copy.deepcopy(details) if isinstance(details, dict) else {}

    def as_dict(self):
        result = {"error_code": self.code, "error": str(self)}
        if self.details:
            result["details"] = copy.deepcopy(self.details)
        return result


class InvalidCocreateResponseError(ValueError):
    """A provider response was present but did not satisfy the chat contract."""

    code = "invalid_response"
    category = "invalid_response"
    status = 502
    retryable = True


def _snapshot(value):
    return copy.deepcopy(value)


def _chat_error_category(exc):
    """Return the stable retry category without discarding model metadata."""

    raw = _text(getattr(exc, "category", None), 80).lower()
    if raw == "network_error":
        return "network"
    if raw == "queue_busy":
        return "rate_limited"
    if raw == "circuit_open":
        return "provider_unavailable"
    if raw:
        return raw
    # Domain validation reached from an AI proposal is an invalid provider
    # response.  Preserve the more specific domain code separately so legacy
    # synchronous callers still receive the exact validation error.
    if isinstance(exc, GroupBuyCocreateError):
        if exc.code in {"ai_model_unavailable", "missing_api_key"}:
            return exc.code
        return "invalid_response"
    return ""


def _chat_failure(exc):
    category = _chat_error_category(exc)
    if isinstance(exc, GroupBuyCocreateError):
        code = exc.code
        status = exc.status
        message = str(exc)
        details = _snapshot(exc.details)
    else:
        code = _text(getattr(exc, "code", None), 80)
        if not code and getattr(exc, "category", None):
            code = category
        code = code or "ai_generation_failed"
        status = int(getattr(exc, "status", 503) or 503)
        message = (
            "AI 对话暂不可用，请配置文字模型后重试"
            if code == "ai_model_unavailable"
            else str(exc)
            if category
            else "AI 暂未完成这次回复，请重新发起一轮"
        )
        details = {}
    retry_mode = (
        "repair"
        if isinstance(exc, GroupBuyCocreateError)
        and code in _REPAIRABLE_AI_VALIDATION_CODES
        else "transient"
        if category in CHAT_OPERATION_RECOVERABLE_CATEGORIES
        else "none"
    )
    return {
        "code": code,
        "message": _text(message, 300) or "AI 暂未完成这次回复，请重试",
        "status": status,
        "details": details,
        "error_category": category or None,
        "retry_mode": retry_mode,
        "retryable": retry_mode != "none",
    }


def _chat_status_message(
    status,
    *,
    attempt=0,
    max_attempts=3,
    category=None,
    retry_mode=None,
    failure_code=None,
):
    if status == "queued":
        return "收到，正在准备本轮回复…"
    if status == "running":
        return "正在调整画面和口播…"
    if status == "retrying":
        retry_index = max(1, int(attempt or 0))
        retry_total = max(1, int(max_attempts or 1) - 1)
        if retry_mode == "repair":
            action = {
                "script_too_long": "口播稍长，正在自动精简",
                "dialogue_too_dense": "局部口播偏快，正在重新分配时间",
                "dialogue_generation_partition_invalid": (
                    "口播跨过生成切点，正在重新安排停顿"
                ),
                "ai_duration_extension_incomplete": (
                    "口播没有铺满目标时长，正在重新编排"
                ),
            }.get(failure_code, "脚本时间安排未通过检查，正在自动修正")
            return f"{action}（{retry_index}/{retry_total}）…"
        if category in {"rate_limited", "provider_unavailable", "network"}:
            return f"AI 服务繁忙，正在加速请求（{retry_index}/{retry_total}）…"
        return f"AI 响应有点慢，正在加速请求（{retry_index}/{retry_total}）…"
    if status == "cancel_requested":
        return "正在停止当前请求，完成后可重试…"
    if status == "cancelled":
        return "已停止生成，原稿没有改变"
    if status == "succeeded":
        return "本轮回复已完成"
    if status == "failed":
        return "连续尝试后仍未完成，原稿没有改变"
    return ""


def mark_interrupted_cocreate_chat_operations(sessions, now_fn=None):
    """Close orphaned paid-call states on process start; never auto-resume them."""

    stamp = str((now_fn or _timestamp)())
    changed = False
    for session in sessions or []:
        if not isinstance(session, dict):
            continue
        session_changed = False
        for operation in session.get("operations") or []:
            if (
                operation.get("action") == "send_message"
                and operation.get("status")
                in (CHAT_OPERATION_ACTIVE_STATUSES | {"pending"})
            ):
                operation.update({
                    "status": "failed",
                    "error_category": "interrupted",
                    "retryable": True,
                    "status_message": (
                        "服务曾重启，本轮请求已安全停止；原稿没有改变，可手动重试"
                    ),
                    "failure": {
                        "code": "chat_operation_interrupted",
                        "message": "服务重启中断了本轮 AI 回复，请手动重试",
                        "status": 503,
                        "error_category": "interrupted",
                        "retryable": True,
                    },
                    "updated_at": stamp,
                    "completed_at": stamp,
                })
                changed = True
                session_changed = True
        if session_changed:
            session["updated_at"] = stamp
    return changed


def _text(value, limit=1000):
    if isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value or "").strip()[:limit]


def _requests_duration_above_limit(content, previous_message=None):
    """Recognize an explicit unsupported target without guessing other numbers."""

    content = _text(content, 300)
    explicit_seconds = []
    for match in _EXPLICIT_SECONDS_RE.finditer(content):
        # “第45秒画面” points to a timeline position, not a target duration.
        if content[:match.start()].rstrip().endswith("第"):
            continue
        explicit_seconds.append(float(match.group("seconds")))
    if any(value > MAX_TARGET_DURATION_SECONDS for value in explicit_seconds):
        return True

    if not isinstance(previous_message, dict) or (
        previous_message.get("role") != "assistant"
    ):
        return False
    previous_content = _text(previous_message.get("content"), 600)
    if not _DURATION_QUESTION_RE.search(previous_content):
        return False
    contextual = _CONTEXTUAL_DURATION_REPLY_RE.fullmatch(content)
    return bool(
        contextual
        and float(contextual.group("seconds")) > MAX_TARGET_DURATION_SECONDS
    )


def _explicit_duration_seconds(value):
    text_value = _text(value, 600)
    result = []
    for match in _EXPLICIT_SECONDS_RE.finditer(text_value):
        if text_value[:match.start()].rstrip().endswith("第"):
            continue
        result.append(float(match.group("seconds")))
    return result


def _duration_extension_intent(content, current_duration, history):
    """Return whether this turn expects dialogue to grow with the duration."""

    content = _text(content, 300)
    history = [row for row in history if isinstance(row, dict)]
    direct_seconds = _explicit_duration_seconds(content)
    direct_extension = bool(
        _DURATION_EXTENSION_RE.search(content)
        or any(value > current_duration for value in direct_seconds)
    )
    context_rows = [content]
    contextual_extension = False
    if _SHORT_AFFIRMATIVE_RE.fullmatch(content):
        previous_assistant = next(
            (
                row for row in reversed(history)
                if row.get("role") == "assistant"
            ),
            None,
        )
        if previous_assistant:
            assistant_content = _text(
                previous_assistant.get("content"), 600
            )
            assistant_seconds = _explicit_duration_seconds(
                assistant_content
            )
            contextual_extension = bool(
                _DURATION_CONFIRMATION_RE.search(assistant_content)
                and any(
                    value > current_duration for value in assistant_seconds
                )
            )
            if contextual_extension:
                context_rows.append(assistant_content)
                previous_assistant_id = int(
                    previous_assistant.get("id") or 0
                )
                previous_user = next(
                    (
                        row for row in reversed(history)
                        if row.get("role") == "user"
                        and int(row.get("id") or 0) < previous_assistant_id
                    ),
                    None,
                )
                if previous_user:
                    context_rows.append(
                        _text(previous_user.get("content"), 300)
                    )
    intent_text = "；".join(context_rows)
    visual_only = bool(_VISUAL_ONLY_EXTENSION_RE.search(intent_text))
    if _DIALOGUE_EXTENSION_REQUIRED_RE.search(intent_text):
        visual_only = False
    return {
        "duration_extension": bool(direct_extension or contextual_extension),
        "visual_only": visual_only,
    }


def _dialogue_signature(rows):
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        semantic_text = _DIALOGUE_SEMANTIC_NOISE_RE.sub(
            "", _text(row.get("exact_text"), 1000)
        ).lower()
        result.append((
            semantic_text,
            int(row.get("start") or 0),
            int(row.get("end") or 0),
        ))
    return result


def _validate_duration_extension_proposal(current, proposal, intent):
    if not isinstance(intent, dict) or not intent.get("duration_extension"):
        return
    if intent.get("visual_only"):
        return
    current_duration = int((current or {}).get("target_duration") or 0)
    proposal_duration = int((proposal or {}).get("target_duration") or 0)
    if proposal_duration <= current_duration:
        return
    current_dialogue = (current or {}).get("dialogue_segments") or []
    proposal_dialogue = (proposal or {}).get("dialogue_segments") or []
    unchanged = (
        _dialogue_signature(current_dialogue)
        == _dialogue_signature(proposal_dialogue)
    )
    last_dialogue_end = max(
        (int(row.get("end") or 0) for row in proposal_dialogue),
        default=0,
    )
    trailing_silence = max(0, proposal_duration - last_dialogue_end)
    allowed_trailing_silence = min(5.0, proposal_duration * 0.20)
    if not unchanged and trailing_silence <= allowed_trailing_silence:
        return
    raise GroupBuyCocreateError(
        "ai_duration_extension_incomplete",
        "AI 没有按新时长完整扩写口播，可能只拉长了画面或口播结束过早，请重新生成这版建议",
        status=503,
        details={
            "current_duration": current_duration,
            "proposal_duration": proposal_duration,
            "dialogue_unchanged": unchanged,
            "last_dialogue_end": last_dialogue_end,
            "trailing_silence": trailing_silence,
            "allowed_trailing_silence": allowed_trailing_silence,
        },
    )


def _complete_proposal(value):
    if not isinstance(value, dict):
        raise GroupBuyCocreateError(
            "ai_proposal_invalid",
            "AI 没有返回完整的画面与口播建议，请重新发送",
            status=503,
        )
    missing = sorted(_COMPLETE_PROPOSAL_FIELDS - set(value))
    if missing:
        raise GroupBuyCocreateError(
            "ai_proposal_invalid",
            "AI 没有返回完整的画面与口播建议，请重新发送",
            status=503,
            details={"missing_fields": missing},
        )
    return value


def _apply_sections(value):
    """Normalize optional public section names; empty means full apply."""

    if value is None or value == []:
        return list(COCREATE_APPLY_SECTIONS), False
    if not isinstance(value, list):
        raise GroupBuyCocreateError(
            "apply_sections_invalid",
            "sections 必须是 dialogue、visual、meta 组成的列表",
            status=400,
        )
    normalized_value = [_text(item, 20).lower() for item in value]
    invalid = sorted({
        item for item in normalized_value if item not in COCREATE_APPLY_SECTIONS
    })
    if invalid:
        raise GroupBuyCocreateError(
            "apply_sections_invalid",
            "sections 只支持 dialogue、visual、meta",
            status=400,
            details={"invalid_sections": invalid},
        )
    selected = [
        section for section in COCREATE_APPLY_SECTIONS
        if section in normalized_value
    ]
    # An explicit empty list intentionally retains full-apply compatibility.
    if not selected:
        return list(COCREATE_APPLY_SECTIONS), False
    return selected, len(selected) != len(COCREATE_APPLY_SECTIONS)


def _strict_confirmation_message(value):
    if value is None:
        return None
    message = _text(value, 40)
    normalized = re.sub(
        r"[\s，,。.!！?？、；;：:“”'\"（）()【】\[\]]",
        "",
        message.lower(),
    )
    if normalized not in _STRICT_CONFIRMATION_MESSAGES:
        raise GroupBuyCocreateError(
            "confirmation_message_invalid",
            "只有明确、简短的确认语才能直接同步脚本",
            status=400,
        )
    return message


def _positive_id(value, *, code="id_invalid", message="标识无效"):
    if isinstance(value, bool):
        raise GroupBuyCocreateError(code, message, status=400)
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise GroupBuyCocreateError(code, message, status=400) from exc
    if result <= 0:
        raise GroupBuyCocreateError(code, message, status=400)
    return result


def _request_id(value):
    result = _text(value, 96)
    if not _REQUEST_ID_RE.fullmatch(result):
        raise GroupBuyCocreateError(
            "request_id_invalid",
            "request_id 格式无效",
            status=400,
        )
    return result


def _pending_draft_hash(value):
    """Validate the optimistic-lock digest for one pending working draft."""

    if not isinstance(value, str):
        raise GroupBuyCocreateError(
            "pending_draft_hash_required",
            "请携带当前 AI 新稿的内容校验值",
            status=400,
        )
    result = value.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", result):
        raise GroupBuyCocreateError(
            "pending_draft_hash_required",
            "AI 新稿内容校验值格式无效",
            status=400,
        )
    return result


def _timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _canonical_digest(value):
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_cocreate_locked_context(store, offer):
    """Build the stable fact subset shared with the model and handoff layer."""

    if not isinstance(store, dict) or not isinstance(offer, dict):
        raise GroupBuyCocreateError(
            "confirmed_context_invalid",
            "已确认的门店或团购资料格式无效",
            status=400,
        )
    store_id = _positive_id(
        store.get("id"),
        code="store_id_invalid",
        message="门店标识无效",
    )
    offer_id = _positive_id(
        offer.get("id"),
        code="offer_id_invalid",
        message="团购项目标识无效",
    )
    if _positive_id(
        offer.get("store_id"),
        code="offer_store_invalid",
        message="团购项目缺少有效门店关联",
    ) != store_id:
        raise GroupBuyCocreateError(
            "offer_store_mismatch",
            "团购项目不属于已确认门店",
        )
    if _text(offer.get("status") or "active", 20).lower() != "active":
        raise GroupBuyCocreateError("offer_inactive", "已确认团购项目已停用")
    try:
        version = int(offer.get("version") or 1)
    except (TypeError, ValueError) as exc:
        raise GroupBuyCocreateError(
            "offer_version_invalid",
            "团购资料版本无效",
            status=400,
        ) from exc
    if version <= 0:
        raise GroupBuyCocreateError(
            "offer_version_invalid",
            "团购资料版本无效",
            status=400,
        )
    locked = {
        "store": {
            key: _snapshot(store.get(key))
            for key in _STORE_FACT_FIELDS
            if key in store
        },
        "offer": {
            key: _snapshot(offer.get(key))
            for key in _OFFER_FACT_FIELDS
            if key in offer
        },
    }
    locked["offer"]["version"] = version
    locked["offer"]["id"] = offer_id
    locked["offer"]["store_id"] = store_id
    locked["store"]["id"] = store_id
    return locked


def cocreate_facts_digest(store, offer):
    return _canonical_digest(build_cocreate_locked_context(store, offer))


def _measured_tokens(value):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return {
        re.sub(r"\s+", "", match.group(0))
        for match in _MEASURED_FACT_RE.finditer(text)
    }


def _string_leaves(value):
    """Return user-visible strings without treating schema numbers as claims."""

    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        result = []
        for key, child in value.items():
            normalized_key = str(key or "").lower()
            if (
                normalized_key in {
                    "schema_version",
                    "target_duration",
                    "target_duration_seconds",
                    "total_duration",
                    "start",
                    "end",
                    "start_seconds",
                    "end_seconds",
                }
                or normalized_key == "id"
                or normalized_key.endswith("_id")
            ):
                continue
            result.extend(_string_leaves(child))
        return result
    if isinstance(value, (list, tuple)):
        result = []
        for child in value:
            result.extend(_string_leaves(child))
        return result
    return []


def _confirmed_claim_tokens(locked_context):
    """Only business copy is an allow-list; ids and versions are not claims."""

    store = locked_context.get("store") or {}
    offer = locked_context.get("offer") or {}
    claim_context = {
        "store": {
            key: value
            for key, value in store.items()
            if key not in {"id"}
        },
        "offer": {
            key: value
            for key, value in offer.items()
            if key not in {"id", "store_id", "version"}
        },
    }
    return _measured_tokens(claim_context)


def _speech_units(value):
    return sum(
        1
        for character in str(value or "")
        if character.isalnum() or "\u3400" <= character <= "\u9fff"
    )


def _suggested_generation_segments(target_duration):
    """Return balanced technical clips; their boundaries cost no speech time."""

    target_duration = max(
        MIN_TARGET_DURATION_SECONDS,
        min(MAX_TARGET_DURATION_SECONDS, int(target_duration or 18)),
    )
    count = max(1, int(math.ceil(
        target_duration / MAX_GENERATION_SEGMENT_SECONDS
    )))
    durations = _positive_integer_allocation(target_duration, [1] * count)
    result = []
    cursor = 0
    for index, duration in enumerate(durations, 1):
        result.append({
            "index": index,
            "start": cursor,
            "end": cursor + duration,
        })
        cursor += duration
    return result


def _speech_budget(target_duration, *, playable_window_seconds=None):
    """Build the prompt/repair budget using punctuation-free speech units.

    About four units/second is the natural AI-writing target (4.1 keeps a
    one-unit short-window tolerance). Six units/second is the absolute
    per-dialogue-segment safety gate enforced by normalization.
    A technical cut is an instantaneous boundary, so it does not itself
    subtract a second; any silence authored around it naturally reduces the
    playable window and therefore the recommended budget.
    """

    target_duration = max(
        MIN_TARGET_DURATION_SECONDS,
        min(MAX_TARGET_DURATION_SECONDS, int(target_duration or 18)),
    )
    if playable_window_seconds is None:
        playable_window_seconds = target_duration
    playable_window_seconds = max(
        1,
        min(target_duration, int(playable_window_seconds or target_duration)),
    )
    clips = _suggested_generation_segments(target_duration)
    return {
        "target_duration_seconds": target_duration,
        "playable_window_seconds": playable_window_seconds,
        "recommended_units_per_second": (
            _RECOMMENDED_SPEECH_UNITS_PER_SECOND
        ),
        "recommended_max_speech_units": int(math.floor(
            playable_window_seconds * _RECOMMENDED_SPEECH_UNITS_PER_SECOND
        )),
        "absolute_max_units_per_segment_second": (
            _MAX_SPEECH_UNITS_PER_SECOND
        ),
        "counting_rule": "仅统计中英文、字母和数字，标点与空格不计",
        "suggested_generation_segments": clips,
        "preferred_pause_boundaries_seconds": [
            row["end"] for row in clips[:-1]
        ],
        "pause_rule": (
            "口播段不要跨越建议切点；切点落在句末或静音空档即可，"
            "切点本身不额外扣除口播秒数"
        ),
    }


def _requested_target_duration(payload):
    """Infer the prompt budget duration, including short contextual replies."""

    payload = payload if isinstance(payload, dict) else {}
    # ``current_draft`` remains the applied/left-side comparison source.
    # Once a pending proposal exists, later turns edit that right-side working
    # copy, so its duration must drive prompt budgets and validation.
    current = (
        payload.get("working_draft")
        or payload.get("pending_draft")
        or payload.get("current_draft")
        or {}
    )
    try:
        current_duration = int(current.get("target_duration") or 18)
    except (TypeError, ValueError):
        current_duration = 18
    instruction = _text(payload.get("instruction"), 300)
    direct = [
        int(value) for value in _explicit_duration_seconds(instruction)
        if float(value).is_integer()
        and MIN_TARGET_DURATION_SECONDS <= int(value)
        <= MAX_TARGET_DURATION_SECONDS
    ]
    if direct:
        return direct[-1]
    if _SHORT_AFFIRMATIVE_RE.fullmatch(instruction):
        for row in reversed(payload.get("history") or []):
            if not isinstance(row, dict) or row.get("role") != "assistant":
                continue
            contextual = [
                int(value)
                for value in _explicit_duration_seconds(row.get("content"))
                if float(value).is_integer()
                and MIN_TARGET_DURATION_SECONDS <= int(value)
                <= MAX_TARGET_DURATION_SECONDS
            ]
            if contextual:
                return contextual[-1]
            break
    return max(
        MIN_TARGET_DURATION_SECONDS,
        min(MAX_TARGET_DURATION_SECONDS, current_duration),
    )


def _with_speech_budget(payload):
    result = _snapshot(payload if isinstance(payload, dict) else {})
    result["speech_budget"] = _speech_budget(
        _requested_target_duration(result)
    )
    return result


def _safe_failure_details(code, details):
    """Expose only numeric validation facts, never provider/raw-draft data."""

    details = details if isinstance(details, dict) else {}
    result = {
        key: value
        for key, value in details.items()
        if key in _SAFE_REPAIR_NUMBER_FIELDS
        and not isinstance(value, bool)
        and isinstance(value, (int, float))
    }
    boundaries = details.get("preferred_pause_boundaries_seconds")
    if isinstance(boundaries, list) and all(
        not isinstance(value, bool) and isinstance(value, (int, float))
        for value in boundaries
    ):
        result["preferred_pause_boundaries_seconds"] = boundaries[:2]
    return result


def _repair_context(failure, budget, repair_round):
    """Return the only validation feedback permitted to reach the model."""

    failure = failure if isinstance(failure, dict) else {}
    code = _text(failure.get("code"), 80)
    if code not in _REPAIRABLE_AI_VALIDATION_CODES:
        return None
    budget = budget if isinstance(budget, dict) else _speech_budget(18)
    values = _safe_failure_details(code, failure.get("details"))
    values.setdefault(
        "target_duration",
        int(budget.get("target_duration_seconds") or 18),
    )
    if code == "script_too_long":
        values.setdefault(
            "max_speech_units",
            int(budget.get("recommended_max_speech_units") or 72),
        )
        instruction = (
            "保持已确认事实、目标时长和核心卖点不变，精简重复表达；"
            "按有效口播单位预算重写，并重新核对每段时间。"
        )
    elif code == "dialogue_too_dense":
        values.setdefault(
            "max_units_per_second",
            _MAX_SPEECH_UNITS_PER_SECOND,
        )
        instruction = (
            "保持事实和用户意图不变，精简过密段落或给它增加可播时长；"
            "任何单段不得超过绝对语速上限。"
        )
    elif code == "dialogue_generation_partition_invalid":
        values["preferred_pause_boundaries_seconds"] = list(
            budget.get("preferred_pause_boundaries_seconds") or []
        )[:2]
        instruction = (
            "重新安排口播起止时间，让每个建议切点落在句末或静音空档；"
            "不要让任何口播段跨越建议切点，画面仍连续覆盖总时长。"
        )
    elif code == "ai_duration_extension_incomplete":
        instruction = (
            "新版口播也要匹配目标时长：保持事实不变，补足或重排口播，"
            "末句后自然静音不得超过给定上限。"
        )
    elif code in {"ai_proposal_invalid", "ai_repair_incomplete"}:
        instruction = (
            "本轮必须返回 response_type=proposal，并返回字段齐全的完整双轨稿；"
            "不能只回复说明、讨论或追问。"
        )
    elif code in {
        "unsafe_script_claim", "unconfirmed_measured_fact",
    }:
        instruction = (
            "删除未经确认的数字、疗效或绝对化表达，只使用输入中已确认事实，"
            "然后返回完整双轨稿。"
        )
    else:
        instruction = (
            "保持已确认事实和用户意图不变，只修正时间线或缺失结构；"
            "返回字段完整、画面连续、口播不重叠的完整双轨稿。"
        )
    return {
        "code": code,
        "repair_round": max(1, int(repair_round or 1)),
        "safe_values": values,
        "instruction": instruction,
    }


def _timeline_second(row, field):
    aliases = {
        "start": ("start", "start_seconds", "startSeconds"),
        "end": ("end", "end_seconds", "endSeconds"),
    }
    raw = next(
        (row.get(key) for key in aliases[field] if row.get(key) is not None),
        None,
    )
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise GroupBuyCocreateError(
            "timeline_seconds_invalid",
            "画面与口播时间必须使用整秒",
            status=422,
            details={"field": field},
        )
    try:
        number = float(raw)
    except (TypeError, ValueError) as exc:
        raise GroupBuyCocreateError(
            "timeline_seconds_invalid",
            "画面与口播时间必须使用整秒",
            status=422,
            details={"field": field},
        ) from exc
    if not number.is_integer():
        raise GroupBuyCocreateError(
            "timeline_seconds_invalid",
            "画面与口播时间必须使用整秒",
            status=422,
            details={"field": field},
        )
    return int(number)


def _positive_integer_allocation(total, weights):
    count = len(weights)
    if count <= 0 or total < count:
        raise GroupBuyCocreateError(
            "timeline_allocation_failed",
            "当前总时长无法容纳已有内容",
            status=422,
        )
    normalized_weights = [max(1, int(value or 0)) for value in weights]
    weight_total = sum(normalized_weights)
    ideals = [total * weight / weight_total for weight in normalized_weights]
    allocated = [max(1, int(math.floor(value))) for value in ideals]
    while sum(allocated) < total:
        selected = max(
            range(count),
            key=lambda index: (ideals[index] - allocated[index], -index),
        )
        allocated[selected] += 1
    while sum(allocated) > total:
        candidates = [index for index, value in enumerate(allocated) if value > 1]
        if not candidates:
            raise GroupBuyCocreateError(
                "timeline_allocation_failed",
                "当前总时长无法容纳已有内容",
                status=422,
            )
        selected = max(
            candidates,
            key=lambda index: (allocated[index] - ideals[index], index),
        )
        allocated[selected] -= 1
    return allocated


def _normalize_segments(value, *, target_duration, legacy_timing):
    if not isinstance(value, list) or not 1 <= len(value) <= 8:
        raise GroupBuyCocreateError(
            "script_segments_invalid",
            "脚本需要包含 1 至 8 个口播段落",
            status=422,
        )
    result = []
    seen = set()
    for index, row in enumerate(value, 1):
        if not isinstance(row, dict):
            raise GroupBuyCocreateError(
                "script_segments_invalid",
                "脚本段落格式无效",
                status=422,
            )
        segment_id = _text(
            row.get("segment_id")
            or row.get("segmentId")
            or row.get("id"),
            48,
        )
        exact_text = _text(
            row.get("exact_text")
            or row.get("exactText")
            or row.get("text"),
            240,
        )
        if not segment_id or segment_id in seen or not exact_text:
            raise GroupBuyCocreateError(
                "script_segments_invalid",
                "脚本段落需要唯一标识和完整台词",
                status=422,
                details={"segment_index": index},
            )
        seen.add(segment_id)
        result.append({
            "segment_id": segment_id,
            "exact_text": exact_text,
            "start": _timeline_second(row, "start"),
            "end": _timeline_second(row, "end"),
        })
    missing_timing = any(
        row["start"] is None or row["end"] is None for row in result
    )
    if missing_timing:
        if not legacy_timing and any(
            row["start"] is not None or row["end"] is not None for row in result
        ):
            raise GroupBuyCocreateError(
                "dialogue_timeline_incomplete",
                "每段口播都需要完整的开始和结束时间",
                status=422,
            )
        speech_weights = [_speech_units(row["exact_text"]) for row in result]
        speech_window = min(
            target_duration,
            max(len(result), int(math.ceil(sum(speech_weights) / 4.0))),
        )
        durations = _positive_integer_allocation(
            speech_window,
            speech_weights,
        )
        slots = _positive_integer_allocation(target_duration, speech_weights)
        cursor = 0
        for row, duration, slot in zip(result, durations, slots):
            if duration > slot:
                raise GroupBuyCocreateError(
                    "dialogue_too_dense",
                    "当前总时长无法自然安排全部口播，请增加时长或精简台词",
                    status=422,
                )
            row["start"] = cursor
            row["end"] = cursor + duration
            cursor += slot
    else:
        result.sort(key=lambda row: (row["start"], row["end"], row["segment_id"]))

    previous_end = 0
    for index, row in enumerate(result, 1):
        start = row["start"]
        end = row["end"]
        if start < 0 or end <= start or end > target_duration:
            raise GroupBuyCocreateError(
                "dialogue_timeline_out_of_range",
                "口播时间必须位于成片总时长内",
                status=422,
                details={"segment_index": index},
            )
        if start < previous_end:
            raise GroupBuyCocreateError(
                "dialogue_timeline_overlap",
                "口播段落不能相互重叠",
                status=422,
                details={"segment_index": index},
            )
        duration = end - start
        speech_units = _speech_units(row["exact_text"])
        density = speech_units / duration
        if density > _MAX_SPEECH_UNITS_PER_SECOND:
            raise GroupBuyCocreateError(
                "dialogue_too_dense",
                "这段口播无法在当前时间内自然说完，请增加时长或精简台词",
                status=422,
                details={
                    "segment_index": index,
                    "speech_units": speech_units,
                    "segment_duration_seconds": duration,
                    "speech_units_per_second": round(density, 2),
                    "max_units_per_second": _MAX_SPEECH_UNITS_PER_SECOND,
                },
            )
        previous_end = end
    return result


def _target_duration(value, raw_segments, *, legacy_schema=False):
    declared = []
    for field in ("target_duration", "target_duration_seconds", "total_duration"):
        if value.get(field) is None:
            continue
        raw = value.get(field)
        if isinstance(raw, bool):
            raise GroupBuyCocreateError(
                "target_duration_invalid",
                "成片总时长必须是 15 至 40 秒的整数",
                status=422,
            )
        try:
            number = float(raw)
        except (TypeError, ValueError) as exc:
            raise GroupBuyCocreateError(
                "target_duration_invalid",
                "成片总时长必须是 15 至 40 秒的整数",
                status=422,
            ) from exc
        if not number.is_integer():
            raise GroupBuyCocreateError(
                "target_duration_invalid",
                "成片总时长必须是 15 至 40 秒的整数",
                status=422,
            )
        declared.append((field, int(number)))
    if len({number for _field, number in declared}) > 1:
        raise GroupBuyCocreateError(
            "target_duration_conflict",
            "成片总时长字段不一致，请刷新后重试",
            status=422,
        )
    speech_units_by_row = [
        _speech_units(
            (row or {}).get("exact_text")
            or (row or {}).get("exactText")
            or (row or {}).get("text")
        )
        for row in raw_segments
        if isinstance(row, dict)
    ]
    spoken_units = sum(speech_units_by_row)
    explicit_ends = []
    for row in raw_segments:
        if not isinstance(row, dict):
            continue
        end = _timeline_second(row, "end")
        if end is not None:
            explicit_ends.append(end)
    inferred_minimum = max(
        MIN_TARGET_DURATION_SECONDS,
        max(explicit_ends, default=0),
        int(math.ceil(spoken_units / 4.0)),
    )
    compatibility_minimum = max(
        MIN_TARGET_DURATION_SECONDS,
        max(explicit_ends, default=0),
        sum(
            max(1, int(math.ceil(units / _MAX_SPEECH_UNITS_PER_SECOND)))
            for units in speech_units_by_row
        ),
    )
    if declared:
        duration = declared[0][1]
        if legacy_schema:
            duration = max(duration, compatibility_minimum)
    else:
        duration = inferred_minimum
    if not MIN_TARGET_DURATION_SECONDS <= duration <= MAX_TARGET_DURATION_SECONDS:
        raise GroupBuyCocreateError(
            "target_duration_invalid",
            "成片总时长必须是 15 至 40 秒",
            status=422,
            details={"target_duration": duration},
        )
    return duration


def _default_visual_beats(visual_brief, target_duration):
    count = 4 if target_duration >= 18 else 3
    durations = _positive_integer_allocation(target_duration, [2, 4, 4, 3][:count])
    titles = ("环境建立", "服务展开", "细节推进", "自然收尾")[:count]
    visuals = (
        "真实门店空间与服务环境建立",
        "围绕已确认项目呈现自然服务过程",
        "用真实空间与服务细节承接内容重点",
        "回到整洁门店氛围完成自然邀请",
    )[:count]
    result = []
    cursor = 0
    for index, (title, visual, duration) in enumerate(
        zip(titles, visuals, durations), 1
    ):
        # The normal co-create draft is a店长口播, not the old anonymous
        # scene-only template.  A later explicit "无人出镜" rewrite may remove
        # ``person`` from these roles; until then the material step must expose
        # a real presenter choice instead of silently discarding it.
        reference_roles = ["person", "store_scene"]
        result.append({
            "id": f"visual-{index}",
            "title": title,
            "start": cursor,
            "end": cursor + duration,
            "visual": visual if visual_brief else visual,
            "action": "完成一个自然、连续、可见的画面动作",
            "camera": "稳定单一运镜",
            "reference_roles": reference_roles,
        })
        cursor += duration
    return result


def _normalize_visual_beats(value, *, visual_brief, target_duration, legacy_timing):
    if value in (None, []):
        return _default_visual_beats(visual_brief, target_duration)
    if not isinstance(value, list) or not 1 <= len(value) <= 8:
        raise GroupBuyCocreateError(
            "visual_beats_invalid",
            "画面分镜需要包含 1 至 8 个画面",
            status=422,
        )
    result = []
    seen = set()
    ordinal_titles = ("一", "二", "三", "四", "五", "六", "七", "八")
    for index, row in enumerate(value, 1):
        if not isinstance(row, dict):
            raise GroupBuyCocreateError(
                "visual_beats_invalid",
                "画面分镜格式无效",
                status=422,
                details={"visual_index": index},
            )
        beat_id = _text(row.get("id") or row.get("beat_id"), 48) or f"visual-{index}"
        if beat_id in seen:
            raise GroupBuyCocreateError(
                "visual_beats_invalid",
                "画面分镜标识不能重复",
                status=422,
                details={"visual_index": index},
            )
        seen.add(beat_id)
        visual = _text(
            row.get("visual")
            or row.get("content")
            or row.get("visual_intent")
            or row.get("purpose"),
            500,
        )
        if not visual:
            raise GroupBuyCocreateError(
                "visual_beats_invalid",
                "每个画面分镜都需要清楚说明准备拍什么",
                status=422,
                details={"visual_index": index},
            )
        roles = row.get("reference_roles")
        if roles is None:
            roles = row.get("asset_requirement_ids")
        if roles is None:
            roles = []
        if not isinstance(roles, list):
            raise GroupBuyCocreateError(
                "visual_beats_invalid",
                "画面分镜的参考素材角色格式无效",
                status=422,
                details={"visual_index": index},
            )
        normalized_roles = []
        for raw_role in roles:
            role = _text(raw_role, 64)
            if role and role not in normalized_roles:
                normalized_roles.append(role)
        result.append({
            "id": beat_id,
            "title": _text(row.get("title") or row.get("purpose"), 80)
            or f"画面{ordinal_titles[index - 1]}",
            "start": _timeline_second(row, "start"),
            "end": _timeline_second(row, "end"),
            "visual": visual,
            "action": _text(row.get("action") or row.get("primary_action"), 500)
            or "围绕当前画面完成一个自然连续动作",
            "camera": _text(row.get("camera") or row.get("camera_plan"), 240)
            or "稳定单一运镜",
            "reference_roles": normalized_roles,
        })
    missing_timing = any(
        row["start"] is None or row["end"] is None for row in result
    )
    if missing_timing:
        if not legacy_timing and any(
            row["start"] is not None or row["end"] is not None for row in result
        ):
            raise GroupBuyCocreateError(
                "visual_timeline_incomplete",
                "每个画面分镜都需要完整的开始和结束时间",
                status=422,
            )
        durations = _positive_integer_allocation(target_duration, [1] * len(result))
        cursor = 0
        for row, duration in zip(result, durations):
            row["start"] = cursor
            cursor += duration
            row["end"] = cursor
    else:
        result.sort(key=lambda row: (row["start"], row["end"], row["id"]))
    previous_end = 0
    for index, row in enumerate(result, 1):
        if row["start"] != previous_end:
            code = "visual_timeline_overlap" if row["start"] < previous_end else "visual_timeline_gap"
            message = "画面分镜不能相互重叠" if row["start"] < previous_end else "画面分镜需要连续覆盖整条成片"
            raise GroupBuyCocreateError(
                code,
                message,
                status=422,
                details={"visual_index": index},
            )
        if row["end"] <= row["start"] or row["end"] > target_duration:
            raise GroupBuyCocreateError(
                "visual_timeline_out_of_range",
                "画面分镜时间必须位于成片总时长内",
                status=422,
                details={"visual_index": index},
            )
        previous_end = row["end"]
    if previous_end != target_duration:
        raise GroupBuyCocreateError(
            "visual_timeline_gap",
            "画面分镜需要连续覆盖整条成片",
            status=422,
        )
    return result


def _technical_partition_exists(target_duration, segments):
    minimum_count = int(math.ceil(target_duration / MAX_GENERATION_SEGMENT_SECONDS))

    def boundary_allowed(second):
        return not any(
            row["start"] < second < row["end"] for row in segments
        )

    def search(cursor, remaining):
        if remaining == 1:
            duration = target_duration - cursor
            return MIN_GENERATION_SEGMENT_SECONDS <= duration <= MAX_GENERATION_SEGMENT_SECONDS
        minimum_tail = MIN_GENERATION_SEGMENT_SECONDS * (remaining - 1)
        maximum_tail = MAX_GENERATION_SEGMENT_SECONDS * (remaining - 1)
        for boundary in range(
            cursor + MIN_GENERATION_SEGMENT_SECONDS,
            min(cursor + MAX_GENERATION_SEGMENT_SECONDS, target_duration - minimum_tail) + 1,
        ):
            tail = target_duration - boundary
            if tail > maximum_tail or not boundary_allowed(boundary):
                continue
            if search(boundary, remaining - 1):
                return True
        return False

    return any(
        search(0, count)
        for count in range(minimum_count, MAX_GENERATION_SEGMENTS + 1)
        if count * MIN_GENERATION_SEGMENT_SECONDS <= target_duration
        <= count * MAX_GENERATION_SEGMENT_SECONDS
    )


def normalize_cocreate_draft(value, *, locked_context=None, expected_segment_ids=None):
    """Validate one complete, downstream-neutral structured script draft."""

    if not isinstance(value, dict):
        raise GroupBuyCocreateError(
            "script_draft_invalid",
            "脚本草稿格式无效",
            status=422,
        )
    raw_segments = value.get("dialogue_segments") or value.get("segments")
    if not isinstance(raw_segments, list):
        raw_segments = []
    try:
        incoming_schema = int(value.get("schema_version") or 1)
    except (TypeError, ValueError):
        incoming_schema = 1
    legacy_timing = incoming_schema < COCREATE_SCHEMA_VERSION
    target_duration = _target_duration(
        value,
        raw_segments,
        legacy_schema=legacy_timing,
    )
    segments = _normalize_segments(
        raw_segments,
        target_duration=target_duration,
        legacy_timing=legacy_timing,
    )
    segment_ids = [row["segment_id"] for row in segments]
    if expected_segment_ids is not None and segment_ids != list(expected_segment_ids):
        raise GroupBuyCocreateError(
            "script_structure_changed",
            "AI 建议改变了脚本段落结构，本次建议没有保存",
            status=422,
        )
    visual_brief = _text(value.get("visual_brief"), 600)
    visual_beats = _normalize_visual_beats(
        value.get("visual_beats"),
        visual_brief=visual_brief,
        target_duration=target_duration,
        legacy_timing=legacy_timing,
    )
    if len(visual_brief) < 4:
        visual_brief = "；".join(row["visual"] for row in visual_beats)[:600]
    if not 4 <= len(visual_brief) <= 600:
        raise GroupBuyCocreateError(
            "visual_brief_invalid",
            "脚本需要包含清楚的画面想法",
            status=422,
        )
    asset_requirements = value.get("asset_requirements") or {}
    if not isinstance(asset_requirements, dict):
        raise GroupBuyCocreateError(
            "asset_requirements_invalid",
            "素材需求格式无效",
            status=422,
        )
    normalized = {
        "schema_version": COCREATE_SCHEMA_VERSION,
        "title": _text(value.get("title"), 80) or "团购引流脚本",
        "dialogue_segments": segments,
        "visual_brief": visual_brief,
        "visual_beats": visual_beats,
        "asset_requirements": _snapshot(asset_requirements),
        "target_duration": target_duration,
    }
    if not _technical_partition_exists(target_duration, segments):
        budget = _speech_budget(target_duration)
        raise GroupBuyCocreateError(
            "dialogue_generation_partition_invalid",
            "当前口播时间跨过了必要的生成切点，请留出自然停顿或调整口播时间",
            status=422,
            details={
                "target_duration": target_duration,
                "preferred_pause_boundaries_seconds": (
                    budget["preferred_pause_boundaries_seconds"]
                ),
            },
        )
    visible_copy = "\n".join(_string_leaves({
        "title": normalized["title"],
        "dialogue_segments": normalized["dialogue_segments"],
        "visual_brief": normalized["visual_brief"],
        "visual_beats": normalized["visual_beats"],
        "asset_requirements": normalized["asset_requirements"],
    }))
    unsafe_claims = [
        {"rule": code, "match": match.group(0)}
        for code, pattern in _UNSAFE_CLAIM_RULES
        if (match := pattern.search(visible_copy))
    ]
    if unsafe_claims:
        raise GroupBuyCocreateError(
            "unsafe_script_claim",
            "脚本含有医疗效果或绝对化承诺，本次内容没有保存",
            status=422,
            details={"claims": unsafe_claims},
        )
    unsupported = sorted(
        _measured_tokens(visible_copy) - _confirmed_claim_tokens(locked_context)
    ) if isinstance(locked_context, dict) else []
    if unsupported:
        raise GroupBuyCocreateError(
            "unconfirmed_measured_fact",
            "脚本加入了未经确认的数字信息，本次内容没有保存",
            status=422,
            details={"tokens": unsupported[:5]},
        )
    return normalized


def _validate_ai_speech_budget(draft):
    """Apply natural-speed guidance only to AI proposals, not saved drafts."""

    rows = (draft or {}).get("dialogue_segments") or []
    playable_window = sum(
        max(0, int(row.get("end") or 0) - int(row.get("start") or 0))
        for row in rows if isinstance(row, dict)
    )
    speech_units = sum(
        _speech_units(row.get("exact_text"))
        for row in rows if isinstance(row, dict)
    )
    target_duration = int((draft or {}).get("target_duration") or 18)
    budget = _speech_budget(
        target_duration,
        playable_window_seconds=playable_window or target_duration,
    )
    max_units = int(budget["recommended_max_speech_units"])
    if speech_units <= max_units:
        return budget
    estimated_seconds = int(math.ceil(
        speech_units / _RECOMMENDED_SPEECH_UNITS_PER_SECOND
    ))
    raise GroupBuyCocreateError(
        "script_too_long",
        (
            f"口播按自然语速预计需要约{estimated_seconds}秒，"
            f"当前可播窗口为{budget['playable_window_seconds']}秒，请自动精简"
        ),
        status=422,
        details={
            "target_duration": target_duration,
            "playable_window_seconds": budget["playable_window_seconds"],
            "speech_units": speech_units,
            "max_speech_units": max_units,
            "estimated_speech_seconds": estimated_seconds,
            "max_units_per_second": _RECOMMENDED_SPEECH_UNITS_PER_SECOND,
        },
    )


def _safe_initial_draft(locked_context):
    store_name = _text((locked_context.get("store") or {}).get("name"), 40)
    offer_name = _text((locked_context.get("offer") or {}).get("name"), 60)
    return {
        "schema_version": COCREATE_SCHEMA_VERSION,
        "title": f"{offer_name or '团购项目'}引流脚本",
        "target_duration": 18,
        "dialogue_segments": [
            {
                "segment_id": "hook",
                "exact_text": f"想找一项到店服务，可以先看看{store_name or '这家门店'}。",
            },
            {
                "segment_id": "value",
                "exact_text": f"这次主推{offer_name or '已确认的团购项目'}，具体内容以团购详情为准。",
            },
            {
                "segment_id": "cta",
                "exact_text": "觉得合适，再按页面说明预约到店。",
            },
        ],
        "visual_brief": (
            "使用后续明确选择的店长人物与真实门店素材，由店长自然口播并呈现"
            "到店与服务氛围；"
            "无字幕、无贴纸、无屏幕文字。"
        ),
        "visual_beats": [],
        "asset_requirements": {
            "required_asset_roles": ["person", "voice", "store_scene"],
            "person_required": True,
            "voice_required": True,
        },
    }


def deterministic_cocreate_generator(payload):
    """Safe offline fallback for the first draft only."""

    action = _text((payload or {}).get("action"), 30)
    locked = _snapshot((payload or {}).get("locked_context") or {})
    if action == "initial_draft":
        return {
            "reply": "我先按已确认的门店和团购资料起了一版安全单稿。",
            "draft": _safe_initial_draft(locked),
        }
    raise GroupBuyCocreateError(
        "ai_model_unavailable",
        "AI 对话暂不可用，请配置文字模型后重试",
        status=503,
    )


class GroupBuyCocreateService:
    """Repository-backed aggregate service for persistent co-creation.

    ``sessions``, ``messages`` and ``revisions`` are caller-owned mutable
    collections.  ``persist`` receives a deep state snapshot after each atomic
    mutation; a raised exception restores all three collections.  A production
    integration should keep one service instance or supply the same outer lock
    used by its datastore.
    """

    def __init__(
        self,
        *,
        sessions=None,
        messages=None,
        revisions=None,
        creation_runs=None,
        persist=None,
        ai_generator=None,
        lock=None,
        now_fn=None,
        submit_fn=None,
        sleep_fn=None,
        retry_delay_fn=None,
        chat_max_attempts=CHAT_OPERATION_MAX_ATTEMPTS,
    ):
        self.sessions = sessions if sessions is not None else []
        self.messages = messages if messages is not None else []
        self.revisions = revisions if revisions is not None else []
        # CreationRun remains owned by the existing production transaction.
        # This read-only reference lets cancellation make the handoff boundary
        # atomic under the shared datastore lock, including historical rows
        # whose reverse link was committed before the session link was saved.
        self.creation_runs = (
            creation_runs if creation_runs is not None else []
        )
        self.persist = persist
        self.ai_generator = ai_generator or deterministic_cocreate_generator
        self.lock = lock or threading.RLock()
        self.now_fn = now_fn or _timestamp
        self.submit_fn = submit_fn
        self.sleep_fn = sleep_fn or time.sleep
        # The HTTP integration supplies the production backoff.  A zero-delay
        # domain default keeps direct/in-memory callers deterministic; tests
        # can inject both this function and ``sleep_fn`` explicitly.
        self.retry_delay_fn = retry_delay_fn or (lambda _completed_attempt: 0)
        self.chat_max_attempts = max(
            1, min(CHAT_OPERATION_MAX_ATTEMPTS, int(chat_max_attempts or 1))
        )

    def _now(self):
        return str(self.now_fn())

    def _state(self):
        return {
            "sessions": _snapshot(self.sessions),
            "messages": _snapshot(self.messages),
            "revisions": _snapshot(self.revisions),
        }

    def _restore(self, state):
        self.sessions[:] = _snapshot(state["sessions"])
        self.messages[:] = _snapshot(state["messages"])
        self.revisions[:] = _snapshot(state["revisions"])

    def _commit(self, previous):
        if not self.persist:
            return
        try:
            self.persist(self._state())
        except Exception as exc:
            self._restore(previous)
            raise GroupBuyCocreateError(
                "persistence_failed",
                "团购共创内容保存失败，请重试",
                status=500,
                details={"reason": str(exc)[:160]},
            ) from exc

    @staticmethod
    def _next_id(rows):
        return max(
            (int(row.get("id") or 0) for row in rows if isinstance(row, dict)),
            default=0,
        ) + 1

    def _session(self, session_id, user_id):
        session_id = _positive_id(
            session_id,
            code="session_id_invalid",
            message="共创会话标识无效",
        )
        user_id = _positive_id(
            user_id,
            code="user_id_invalid",
            message="账号标识无效",
        )
        session = next(
            (
                row for row in self.sessions
                if row.get("id") == session_id and row.get("user_id") == user_id
            ),
            None,
        )
        if not session:
            raise GroupBuyCocreateError(
                "session_not_found",
                "共创会话不存在或不属于当前账号",
                status=404,
            )
        return session

    def _revision_by_id(self, session, revision_id):
        revision_id = _positive_id(
            revision_id,
            code="revision_id_invalid",
            message="脚本版本标识无效",
        )
        revision = next(
            (
                row for row in self.revisions
                if row.get("id") == revision_id
                and row.get("session_id") == session.get("id")
                and row.get("user_id") == session.get("user_id")
            ),
            None,
        )
        if not revision:
            raise GroupBuyCocreateError(
                "revision_not_found",
                "脚本版本不存在或不属于当前会话",
                status=404,
            )
        return revision

    def _public_session(self, session):
        result = _snapshot(session)
        result.pop("operations", None)
        result.pop("handoff_context", None)
        return result

    @staticmethod
    def _public_chat_operation(operation):
        if not isinstance(operation, dict) or (
            operation.get("action") != "send_message"
        ):
            return None
        fields = (
            "request_id",
            "status",
            "attempt",
            "max_attempts",
            "error_category",
            "failure_code",
            "failure_details",
            "retry_mode",
            "repair_round",
            "status_message",
            "retryable",
            "user_message_id",
            "client_message_id",
            "retry_of_request_id",
            "response_type",
            "assistant_message_id",
            "proposal_revision_id",
            "stale",
            "created_at",
            "updated_at",
            "started_at",
            "completed_at",
        )
        result = {
            key: _snapshot(operation.get(key))
            for key in fields
            if operation.get(key) is not None
        }
        result.setdefault("attempt", 0)
        result.setdefault("max_attempts", CHAT_OPERATION_MAX_ATTEMPTS)
        result.setdefault("error_category", None)
        result.setdefault("retryable", False)
        result.setdefault("retry_mode", "none")
        result.setdefault("repair_round", 0)
        if operation.get("status") == "succeeded":
            result.setdefault("response_type", None)
            result.setdefault("assistant_message_id", None)
            result.setdefault("proposal_revision_id", None)
            result["stale"] = bool(operation.get("stale"))
        result.setdefault("status_message", _chat_status_message(
            operation.get("status"),
            attempt=operation.get("attempt"),
            max_attempts=operation.get("max_attempts"),
            category=operation.get("error_category"),
            retry_mode=operation.get("retry_mode"),
            failure_code=operation.get("failure_code"),
        ))
        return result

    def _chat_operation_snapshot(self, session):
        chat_operations = [
            operation for operation in session.get("operations") or []
            if operation.get("action") == "send_message"
        ]
        latest = chat_operations[-1] if chat_operations else None
        active = next(
            (
                operation for operation in reversed(chat_operations)
                if operation.get("status") in CHAT_OPERATION_ACTIVE_STATUSES
            ),
            None,
        )
        return {
            "active_chat_operation": self._public_chat_operation(active),
            "latest_chat_operation": self._public_chat_operation(latest),
        }

    def _canonical_revision_draft(self, revision, session):
        if not revision:
            return None
        return normalize_cocreate_draft(
            _snapshot(revision.get("draft") or {}),
            locked_context=_snapshot(session.get("locked_context") or {}),
        )

    def _public_revision(self, revision, session):
        if not revision:
            return None
        result = _snapshot(revision)
        try:
            draft = self._canonical_revision_draft(revision, session)
        except GroupBuyCocreateError as exc:
            # A historical unsafe or malformed revision must remain readable.
            # It cannot be confirmed until the merchant saves a valid v2 draft.
            result["timeline_upgrade_error"] = exc.as_dict()
            return result
        public_draft = _snapshot(draft)
        public_draft["total_duration"] = public_draft["target_duration"]
        result["draft"] = public_draft
        result["draft_hash"] = _canonical_digest(draft)
        return result

    def _aggregate(self, session, *, include_history=True):
        current = None
        pending = None
        if session.get("current_revision_id"):
            current = self._revision_by_id(
                session, session["current_revision_id"]
            )
        if session.get("pending_revision_id"):
            pending = self._revision_by_id(
                session, session["pending_revision_id"]
            )
        result = {
            "session": self._public_session(session),
            "current_revision": self._public_revision(current, session),
            "pending_revision": self._public_revision(pending, session),
            "handoff": _snapshot(session.get("handoff_context"))
            if session.get("state") in {"handoff_ready", "handed_off"}
            else None,
            **self._chat_operation_snapshot(session),
        }
        if include_history:
            result["messages"] = _snapshot([
                row for row in self.messages
                if row.get("session_id") == session.get("id")
                and row.get("user_id") == session.get("user_id")
            ])
        return result

    def _operation(self, user_id, request_id):
        for session in self.sessions:
            if session.get("user_id") != user_id:
                continue
            for operation in session.get("operations") or []:
                if operation.get("request_id") == request_id:
                    return session, operation
        return None, None

    def _replay(self, user_id, request_id, action, session_id=None):
        owner, operation = self._operation(user_id, request_id)
        if not operation:
            return None
        if (
            operation.get("action") != action
            or (
                session_id is not None
                and int(owner.get("id") or 0) != int(session_id or 0)
            )
        ):
            raise GroupBuyCocreateError(
                "idempotency_conflict",
                "request_id 已用于另一项共创操作",
            )
        if operation.get("status") in (
            {"pending"} | CHAT_OPERATION_ACTIVE_STATUSES
        ):
            raise GroupBuyCocreateError(
                "request_in_progress",
                "这次共创请求仍在处理中",
            )
        if operation.get("status") in {"failed", "cancelled"}:
            failure = operation.get("failure") or {}
            raise GroupBuyCocreateError(
                failure.get("code") or (
                    "chat_operation_cancelled"
                    if operation.get("status") == "cancelled"
                    else "operation_failed"
                ),
                failure.get("message") or operation.get("status_message")
                or "这次共创操作未完成",
                status=int(failure.get("status") or 409),
                details=failure.get("details"),
            )
        response = _snapshot(operation.get("response") or {})
        response["idempotent_replay"] = True
        return response

    @staticmethod
    def _check_active(session):
        if session.get("state") == "cancelled":
            raise GroupBuyCocreateError(
                "session_cancelled",
                "共创会话已取消",
                status=410,
            )
        if session.get("state") in {"handoff_ready", "handed_off"}:
            raise GroupBuyCocreateError(
                "script_already_confirmed",
                "脚本已经确认并准备交接",
            )
        if session.get("state") != "active":
            raise GroupBuyCocreateError(
                "session_state_conflict",
                "当前共创会话暂不能修改",
            )

    @staticmethod
    def _check_cas(session, *, base_revision, session_version):
        try:
            base_revision = int(base_revision)
            session_version = int(session_version)
        except (TypeError, ValueError) as exc:
            raise GroupBuyCocreateError(
                "version_required",
                "请携带当前脚本版本和会话版本",
                status=400,
            ) from exc
        if session_version != int(session.get("session_version") or 0):
            raise GroupBuyCocreateError(
                "session_version_conflict",
                "会话已在其他页面更新，请刷新后重试",
                details={"current_session_version": session.get("session_version")},
            )
        if base_revision != int(session.get("current_revision") or 0):
            raise GroupBuyCocreateError(
                "script_revision_conflict",
                "脚本已发生变化，请基于最新版继续",
                details={"current_revision": session.get("current_revision")},
            )

    def create_session(
        self,
        *,
        user_id,
        confirmation,
        request_id,
        expected_offer_version=None,
        expected_facts_digest=None,
        initial_instruction="",
    ):
        """Create one durable session and its first applied single draft."""

        user_id = _positive_id(
            user_id,
            code="user_id_invalid",
            message="账号标识无效",
        )
        request_id = _request_id(request_id)
        with self.lock:
            replay = self._replay(user_id, request_id, "create_session")
            if replay:
                return replay

        if not isinstance(confirmation, dict) or (
            confirmation.get("kind") != "group_buy_workspace_confirmation"
            or confirmation.get("status") != "confirmed"
        ):
            raise GroupBuyCocreateError(
                "confirmation_required",
                "请先确认门店与团购资料",
                status=400,
            )
        if int(confirmation.get("user_id") or 0) != user_id:
            raise GroupBuyCocreateError(
                "confirmation_not_owned",
                "已确认资料不属于当前账号",
                status=403,
            )
        store = confirmation.get("store") or {}
        offer = confirmation.get("offer") or {}
        if int(store.get("user_id") or 0) != user_id:
            raise GroupBuyCocreateError(
                "store_not_owned",
                "已确认门店不属于当前账号",
                status=403,
            )
        locked_context = build_cocreate_locked_context(store, offer)
        offer_version = int((locked_context.get("offer") or {}).get("version") or 1)
        digest = _canonical_digest(locked_context)
        preset = confirmation.get("preset_context") or {}
        if preset and (
            int(preset.get("store_id") or 0) != int(store.get("id") or 0)
            or int(preset.get("offer_id") or 0) != int(offer.get("id") or 0)
            or int(preset.get("offer_version") or 0) != offer_version
        ):
            raise GroupBuyCocreateError(
                "confirmation_context_mismatch",
                "已确认资料的门店、团购或版本不一致",
            )
        if expected_offer_version is not None and int(expected_offer_version) != offer_version:
            raise GroupBuyCocreateError(
                "offer_version_conflict",
                "团购资料版本已经变化，请重新确认",
            )
        if expected_facts_digest and _text(expected_facts_digest, 64) != digest:
            raise GroupBuyCocreateError(
                "facts_digest_conflict",
                "门店或团购事实已经变化，请重新确认",
            )

        generator_payload = _with_speech_budget({
            "action": "initial_draft",
            "instruction": _text(initial_instruction, 300),
            "locked_context": _snapshot(locked_context),
        })
        try:
            generated = self.ai_generator(generator_payload)
            raw_draft = (generated or {}).get("draft")
            draft = normalize_cocreate_draft(
                raw_draft,
                locked_context=locked_context,
            )
        except GroupBuyCocreateError as exc:
            if exc.code not in _INITIAL_DRAFT_FALLBACK_ERROR_CODES:
                raise
            generated = deterministic_cocreate_generator(generator_payload)
            draft = normalize_cocreate_draft(
                generated.get("draft"),
                locked_context=locked_context,
            )
        except Exception:
            # The first screen must never become unusable because the model
            # provider timed out or returned something that could not be
            # decoded.  Safety and fact validation still run on the local
            # fallback before anything is persisted.
            generated = deterministic_cocreate_generator(generator_payload)
            draft = normalize_cocreate_draft(
                generated.get("draft"),
                locked_context=locked_context,
            )

        with self.lock:
            replay = self._replay(user_id, request_id, "create_session")
            if replay:
                return replay
            previous = self._state()
            stamp = self._now()
            session_id = self._next_id(self.sessions)
            revision_id = self._next_id(self.revisions)
            message_id = self._next_id(self.messages)
            session = {
                "id": session_id,
                "schema_version": COCREATE_SCHEMA_VERSION,
                "domain": COCREATE_DOMAIN,
                "user_id": user_id,
                "store_id": int(store["id"]),
                "offer_id": int(offer["id"]),
                "offer_version": offer_version,
                "facts_digest": digest,
                "locked_context": _snapshot(locked_context),
                "state": "active",
                "session_version": 1,
                # A script revision may be confirmed again after production
                # is reopened without changing any text.  This epoch gives
                # that confirmation a fresh downstream idempotency scope.
                "confirmation_epoch": 1,
                "current_revision": 1,
                "current_revision_id": revision_id,
                "pending_revision_id": None,
                "confirmed_revision_id": None,
                "creation_run_id": None,
                "operations": [],
                "created_at": stamp,
                "updated_at": stamp,
                "confirmed_at": None,
                "cancelled_at": None,
            }
            revision = {
                "id": revision_id,
                "session_id": session_id,
                "user_id": user_id,
                "revision": 1,
                "parent_revision": None,
                "status": "applied",
                "source": "initial_draft",
                "request_id": request_id,
                "draft": draft,
                "draft_hash": _canonical_digest(draft),
                "facts_digest": digest,
                "change_summary": "基于已确认资料形成首稿",
                "created_at": stamp,
                "applied_at": stamp,
                "confirmed_at": None,
            }
            assistant_message = {
                "id": message_id,
                "session_id": session_id,
                "user_id": user_id,
                "request_id": request_id,
                "role": "assistant",
                "kind": "initial_draft",
                "content": _text((generated or {}).get("reply"), 600)
                or "首稿已准备好，可以继续讨论或直接编辑。",
                "revision_id": revision_id,
                "created_at": stamp,
            }
            self.sessions.append(session)
            self.revisions.append(revision)
            self.messages.append(assistant_message)
            response = {
                **self._aggregate(session),
                "assistant_message": _snapshot(assistant_message),
                "idempotent_replay": False,
            }
            session["operations"].append({
                "request_id": request_id,
                "action": "create_session",
                "status": "succeeded",
                "response": _snapshot(response),
                "created_at": stamp,
            })
            self._commit(previous)
            return response

    def get_session(self, *, user_id, session_id, include_history=True):
        with self.lock:
            session = self._session(session_id, user_id)
            return self._aggregate(session, include_history=include_history)

    def list_unfinished_sessions(
        self,
        *,
        user_id,
        limit=20,
        excluded_session_ids=None,
    ):
        """Return lightweight resume cards for one merchant's unfinished work.

        This is deliberately a read-only projection.  It does not repair old
        sessions, create a ``CreationRun``, or invoke the text model.  The HTTP
        integration can pass session ids already linked from the run table so
        a partially completed handoff cannot appear as a second draft card.
        """

        user_id = _positive_id(
            user_id,
            code="user_id_invalid",
            message="账号标识无效",
        )
        try:
            limit = int(20 if limit in (None, "") else limit)
        except (TypeError, ValueError) as exc:
            raise GroupBuyCocreateError(
                "session_limit_invalid",
                "未完成共创数量参数无效",
                status=400,
            ) from exc
        if limit < 1 or limit > 100:
            raise GroupBuyCocreateError(
                "session_limit_invalid",
                "未完成共创数量需在 1 到 100 之间",
                status=400,
            )
        excluded_ids = set()
        for raw_id in excluded_session_ids or ():
            try:
                value = int(raw_id or 0)
            except (TypeError, ValueError):
                continue
            if value > 0:
                excluded_ids.add(value)

        with self.lock:
            rows = [
                session for session in self.sessions
                if int(session.get("user_id") or 0) == user_id
                and session.get("state") not in {"cancelled", "handed_off"}
                and not session.get("creation_run_id")
                and int(session.get("id") or 0) not in excluded_ids
            ]
            rows.sort(
                key=lambda session: (
                    str(
                        session.get("updated_at")
                        or session.get("created_at")
                        or ""
                    ),
                    int(session.get("id") or 0),
                ),
                reverse=True,
            )
            return {
                "items": [
                    self._unfinished_session_summary(session)
                    for session in rows[:limit]
                ]
            }

    def _unfinished_session_summary(self, session):
        current = None
        current_id = int(session.get("current_revision_id") or 0)
        if current_id:
            current = next(
                (
                    revision for revision in self.revisions
                    if int(revision.get("id") or 0) == current_id
                    and int(revision.get("session_id") or 0)
                    == int(session.get("id") or 0)
                    and int(revision.get("user_id") or 0)
                    == int(session.get("user_id") or 0)
                ),
                None,
            )
        draft = (current or {}).get("draft") or {}
        locked_context = session.get("locked_context") or {}
        store = locked_context.get("store") or {}
        offer = locked_context.get("offer") or {}
        active_operation = self._chat_operation_snapshot(session).get(
            "active_chat_operation"
        )
        state = str(session.get("state") or "active")

        if state == "handoff_ready":
            display_status = "awaiting_materials"
            status_label = "待选择参考素材"
            status_message = (
                "脚本已确认，继续选择人物、声音和场景并确认费用"
            )
            action_label = "继续选择素材"
        elif active_operation:
            display_status = "ai_working"
            status_label = "AI 正在处理"
            status_message = (
                active_operation.get("status_message")
                or "AI 正在根据你的要求更新脚本"
            )
            action_label = "返回查看"
        elif session.get("pending_revision_id"):
            display_status = "pending_review"
            status_label = "AI 修改待确认"
            status_message = "有一版修改建议等你查看，确认后才会覆盖当前脚本"
            action_label = "查看修改"
        else:
            display_status = "draft"
            status_label = "共创草稿"
            status_message = "脚本还在共创中，可以继续讨论或直接确认"
            action_label = "继续创作"

        session_id = int(session.get("id") or 0)
        title = _text(draft.get("title"), 80)
        if not title:
            title = f"{_text(offer.get('name'), 60) or '团购项目'}引流脚本"
        try:
            target_duration = int(
                draft.get("target_duration")
                or draft.get("total_duration")
                or 0
            )
        except (TypeError, ValueError):
            target_duration = 0
        return {
            "id": session_id,
            "title": title,
            "target_duration": target_duration or None,
            "state": state,
            "display_status": display_status,
            "status_label": status_label,
            "status_message": status_message,
            "action_label": action_label,
            "resume_path": f"/group-buy/ai/{session_id}",
            "store_id": int(session.get("store_id") or store.get("id") or 0)
            or None,
            "store_name": _text(store.get("name"), 80),
            "offer_id": int(session.get("offer_id") or offer.get("id") or 0)
            or None,
            "offer_name": _text(offer.get("name"), 100),
            "created_at": session.get("created_at"),
            "updated_at": session.get("updated_at") or session.get("created_at"),
            "pending_revision_id": session.get("pending_revision_id"),
            "session_version": int(session.get("session_version") or 0),
            "creation_run_id": session.get("creation_run_id"),
            "active_chat_operation": active_operation,
        }

    def list_messages(
        self,
        *,
        user_id,
        session_id,
        after_id=0,
        before_id=None,
        limit=50,
        latest=False,
    ):
        """Read chat history oldest-to-newest, defaulting to the latest page."""

        with self.lock:
            session = self._session(session_id, user_id)
            try:
                after_id = max(0, int(after_id or 0))
                before_id = (
                    max(1, int(before_id))
                    if before_id not in (None, "") else None
                )
                limit = min(100, max(1, int(limit or 50)))
            except (TypeError, ValueError) as exc:
                raise GroupBuyCocreateError(
                    "message_cursor_invalid",
                    "消息分页参数无效",
                    status=400,
                ) from exc
            all_rows = sorted(
                (
                    row for row in self.messages
                    if row.get("session_id") == session.get("id")
                    and row.get("user_id") == session.get("user_id")
                ),
                key=lambda row: int(row.get("id") or 0),
            )
            if before_id is not None:
                eligible = [
                    row for row in all_rows
                    if int(row.get("id") or 0) < before_id
                ]
                page = eligible[-limit:]
                has_older = len(eligible) > len(page)
                has_more = False
            elif latest:
                page = all_rows[-limit:]
                has_older = len(all_rows) > len(page)
                has_more = False
            else:
                eligible = [
                    row for row in all_rows
                    if int(row.get("id") or 0) > after_id
                ]
                page = eligible[:limit]
                has_older = False
                has_more = len(eligible) > len(page)
            return {
                "messages": _snapshot(page),
                "next_cursor": int(page[-1]["id"]) if page else after_id,
                "previous_cursor": (
                    int(page[0]["id"]) if page and has_older else None
                ),
                "has_more": has_more,
                "has_older": has_older,
            }

    def list_revisions(self, *, user_id, session_id):
        """Read revision metadata for an owned session, newest first."""

        with self.lock:
            session = self._session(session_id, user_id)
            rows = sorted(
                (
                    row for row in self.revisions
                    if row.get("session_id") == session.get("id")
                    and row.get("user_id") == session.get("user_id")
                ),
                key=lambda row: int(row.get("revision") or 0),
                reverse=True,
            )
            return {
                "revisions": [
                    self._public_revision(row, session) for row in rows
                ]
            }

    def get_revision(self, *, user_id, session_id, revision_id):
        with self.lock:
            session = self._session(session_id, user_id)
            return {
                "revision": self._public_revision(
                    self._revision_by_id(session, revision_id),
                    session,
                )
            }

    def send_message(
        self,
        *,
        user_id,
        session_id,
        request_id,
        content,
        base_revision,
        session_version,
        action="rewrite",
        client_message_id=None,
    ):
        """Synchronous compatibility wrapper around the durable chat worker."""

        accepted = self.enqueue_message(
            user_id=user_id,
            session_id=session_id,
            request_id=request_id,
            content=content,
            base_revision=base_revision,
            session_version=session_version,
            action=action,
            client_message_id=client_message_id,
            dispatch=False,
            allow_client_replay=False,
        )
        operation = accepted.get("operation") or {}
        return self.run_chat_operation(
            user_id=user_id,
            session_id=session_id,
            request_id=operation.get("request_id") or request_id,
            raise_on_failure=True,
        )

    def _accepted_chat_response(
        self,
        session,
        operation,
        *,
        idempotent_replay,
    ):
        user_message = next(
            (
                row for row in self.messages
                if int(row.get("id") or 0)
                == int(operation.get("user_message_id") or 0)
            ),
            None,
        )
        return {
            **self._aggregate(session),
            "operation": self._public_chat_operation(operation),
            "user_message": _snapshot(user_message),
            "idempotent_replay": bool(idempotent_replay),
        }

    def enqueue_message(
        self,
        *,
        user_id,
        session_id,
        request_id,
        content,
        base_revision,
        session_version,
        action="rewrite",
        client_message_id=None,
        dispatch=True,
        allow_client_replay=True,
    ):
        """Persist one chat turn and queue it before any provider call starts."""

        request_id = _request_id(request_id)
        client_message_id = _request_id(client_message_id or request_id)
        content = _text(content, 300)
        if len(content) < 2:
            raise GroupBuyCocreateError(
                "message_too_short",
                "请说说这版脚本想怎么调整",
                status=400,
            )
        action = _text(action, 20).lower() or "rewrite"
        if action not in {"auto", "discuss", "rewrite"}:
            raise GroupBuyCocreateError(
                "message_action_invalid",
                "共创操作只支持自动判断、讨论或提出改稿建议",
                status=400,
            )
        user_id = _positive_id(
            user_id, code="user_id_invalid", message="账号标识无效"
        )
        session_id = _positive_id(
            session_id, code="session_id_invalid", message="共创会话标识无效"
        )
        request_fingerprint = _canonical_digest({
            "session_id": session_id,
            "client_message_id": client_message_id,
            "content": content,
            "base_revision": base_revision,
            "intent_action": action,
        })
        queued = False
        with self.lock:
            owner, existing = self._operation(user_id, request_id)
            if existing:
                if (
                    existing.get("action") != "send_message"
                    or int(owner.get("id") or 0) != session_id
                ):
                    raise GroupBuyCocreateError(
                        "idempotency_conflict",
                        "request_id 已用于另一项共创操作",
                    )
                if (
                    existing.get("request_fingerprint")
                    and existing.get("request_fingerprint")
                    != request_fingerprint
                ):
                    raise GroupBuyCocreateError(
                        "idempotency_conflict",
                        "同一 request_id 的消息内容或版本不一致",
                    )
                return self._accepted_chat_response(
                    owner, existing, idempotent_replay=True
                )

            session = self._session(session_id, user_id)
            self._check_active(session)
            duplicate_client_message = next(
                (
                    row for row in self.messages
                    if row.get("session_id") == session_id
                    and row.get("user_id") == user_id
                    and row.get("role") == "user"
                    and row.get("client_message_id") == client_message_id
                ),
                None,
            )
            if duplicate_client_message:
                _, duplicate_operation = self._operation(
                    user_id, duplicate_client_message.get("request_id")
                )
                same_payload = bool(
                    duplicate_operation
                    and duplicate_client_message.get("content") == content
                    and duplicate_operation.get("intent_action") == action
                )
                if allow_client_replay and same_payload:
                    return self._accepted_chat_response(
                        session,
                        duplicate_operation,
                        idempotent_replay=True,
                    )
                raise GroupBuyCocreateError(
                    "client_message_id_conflict",
                    "这条消息已经发送，请刷新会话查看结果",
                )
            if any(
                operation.get("action") == "send_message"
                and operation.get("status") in CHAT_OPERATION_ACTIVE_STATUSES
                for operation in session.get("operations") or []
            ):
                raise GroupBuyCocreateError(
                    "chat_operation_in_progress",
                    "上一条消息仍在处理中，可先停止后再发送",
                )
            self._check_cas(
                session,
                base_revision=base_revision,
                session_version=session_version,
            )
            current = self._revision_by_id(
                session, session["current_revision_id"]
            )
            pending = (
                self._revision_by_id(session, session["pending_revision_id"])
                if session.get("pending_revision_id")
                else None
            )
            session_history = [
                row for row in self.messages
                if row.get("session_id") == session_id
                and row.get("user_id") == user_id
            ]
            current_draft = self._canonical_revision_draft(current, session)
            pending_draft = (
                self._canonical_revision_draft(pending, session)
                if pending else None
            )
            working_draft = pending_draft or current_draft
            previous_message = max(
                (
                    row for row in session_history
                    if row.get("role") == "assistant"
                ),
                key=lambda row: int(row.get("id") or 0),
                default=None,
            )
            duration_above_limit = _requests_duration_above_limit(
                content, previous_message
            )
            duration_extension_intent = _duration_extension_intent(
                content,
                int(working_draft.get("target_duration") or 0),
                session_history,
            )
            previous = self._state()
            stamp = self._now()
            user_message = {
                "id": self._next_id(self.messages),
                "session_id": session_id,
                "user_id": user_id,
                "request_id": request_id,
                "client_message_id": client_message_id,
                "role": "user",
                "kind": "instruction",
                "content": content,
                "revision_id": current["id"],
                "created_at": stamp,
            }
            generator_payload = _with_speech_budget({
                "action": action,
                "instruction": content,
                "locked_context": _snapshot(session["locked_context"]),
                "current_draft": _snapshot(current_draft),
                "pending_draft": _snapshot(pending_draft),
                "working_draft": _snapshot(working_draft),
                "base_revision": int(base_revision),
                "intent_constraints": _snapshot(duration_extension_intent),
                "history": _snapshot([
                    {
                        "role": row.get("role"),
                        "content": row.get("content"),
                    }
                    for row in self.messages + [user_message]
                    if row.get("session_id") == session_id
                ][-8:]),
            })
            operation = {
                "request_id": request_id,
                "action": "send_message",
                "intent_action": action,
                "status": "queued",
                "attempt": 0,
                "max_attempts": self.chat_max_attempts,
                "error_category": None,
                "retryable": False,
                "retry_mode": None,
                "repair_round": 0,
                "status_message": _chat_status_message("queued"),
                "base_revision": int(base_revision),
                "base_revision_id": current["id"],
                # The provider result is only allowed to publish while both
                # the applied draft and the pending working copy are exactly
                # the versions used to build ``generator_payload``.  Enqueue
                # itself advances the session version once, so this is the
                # version the worker must still observe when it returns.
                "accepted_session_version": (
                    int(session.get("session_version") or 0) + 1
                ),
                "base_pending_revision_id": (
                    pending.get("id") if pending else None
                ),
                "user_message_id": user_message["id"],
                "client_message_id": client_message_id,
                "request_fingerprint": request_fingerprint,
                "generator_payload": generator_payload,
                "duration_above_limit": bool(duration_above_limit),
                "created_at": stamp,
                "updated_at": stamp,
            }
            self.messages.append(user_message)
            session.setdefault("operations", []).append(operation)
            session["session_version"] += 1
            session["updated_at"] = stamp
            self._commit(previous)
            response = self._accepted_chat_response(
                session, operation, idempotent_replay=False
            )
            queued = True

        if dispatch and queued:
            self._dispatch_chat_operation(
                user_id=user_id,
                session_id=session_id,
                request_id=request_id,
            )
        return response

    def _dispatch_chat_operation(self, *, user_id, session_id, request_id):
        if not self.submit_fn:
            return False
        try:
            self.submit_fn(lambda: self._run_chat_operation_safely(
                user_id=user_id,
                session_id=session_id,
                request_id=request_id,
            ))
            return True
        except Exception as exc:
            failure = {
                "code": "chat_dispatch_failed",
                "message": "AI 任务暂未启动，请手动重试",
                "status": 503,
                "details": {"reason": str(exc)[:120]},
                "error_category": "dispatch_failed",
                "retryable": True,
            }
            with self.lock:
                previous = self._state()
                session = self._session(session_id, user_id)
                _, operation = self._operation(user_id, request_id)
                if operation and operation.get("status") == "queued":
                    stamp = self._now()
                    operation.update({
                        "status": "failed",
                        "error_category": "dispatch_failed",
                        "retryable": True,
                        "status_message": failure["message"],
                        "failure": failure,
                        "updated_at": stamp,
                        "completed_at": stamp,
                    })
                    session["updated_at"] = stamp
                    self._commit(previous)
            return False

    def _run_chat_operation_safely(self, *, user_id, session_id, request_id):
        """Best-effort terminalization for unexpected worker exceptions."""

        try:
            return self.run_chat_operation(
                user_id=user_id,
                session_id=session_id,
                request_id=request_id,
                raise_on_failure=False,
            )
        except Exception:
            try:
                with self.lock:
                    previous = self._state()
                    session = self._session(session_id, user_id)
                    _, operation = self._operation(user_id, request_id)
                    if not operation or (
                        operation.get("status")
                        not in CHAT_OPERATION_ACTIVE_STATUSES
                    ):
                        return None
                    if operation.get("status") == "cancel_requested":
                        self._finish_cancelled_operation(session, operation)
                    else:
                        stamp = self._now()
                        operation.update({
                            "status": "failed",
                            "error_category": "internal_error",
                            "retryable": True,
                            "status_message": (
                                "后台处理意外中断，原稿没有改变，可重新生成"
                            ),
                            "failure": {
                                "code": "chat_worker_interrupted",
                                "message": (
                                    "后台处理意外中断，原稿没有改变，可重新生成"
                                ),
                                "status": 500,
                                "error_category": "internal_error",
                                "retryable": True,
                            },
                            "updated_at": stamp,
                            "completed_at": stamp,
                        })
                        session["updated_at"] = stamp
                    try:
                        self._commit(previous)
                    except GroupBuyCocreateError:
                        # Persistence already restored ``previous``.  Keep the
                        # process-visible state terminal as a final fallback;
                        # startup recovery will close the durable row later.
                        session = self._session(session_id, user_id)
                        _, operation = self._operation(user_id, request_id)
                        if operation and (
                            operation.get("status")
                            in CHAT_OPERATION_ACTIVE_STATUSES
                        ):
                            stamp = self._now()
                            operation.update({
                                "status": "failed",
                                "error_category": "internal_error",
                                "retryable": True,
                                "status_message": (
                                    "后台处理意外中断，原稿没有改变，可重新生成"
                                ),
                                "updated_at": stamp,
                                "completed_at": stamp,
                            })
                            session["updated_at"] = stamp
                    return None
            except Exception:
                return None

    def _cancelled_chat_response(self, session, operation):
        return {
            **self._aggregate(session),
            "operation": self._public_chat_operation(operation),
            "idempotent_replay": False,
        }

    def _finish_cancelled_operation(self, session, operation):
        stamp = self._now()
        operation.update({
            "status": "cancelled",
            "error_category": None,
            "retryable": True,
            "status_message": _chat_status_message("cancelled"),
            "updated_at": stamp,
            "completed_at": stamp,
        })
        operation.pop("failure", None)
        session["updated_at"] = stamp

    def run_chat_operation(
        self,
        *,
        user_id,
        session_id,
        request_id,
        raise_on_failure=False,
    ):
        """Run one accepted operation with bounded, category-aware retries."""

        user_id = _positive_id(
            user_id, code="user_id_invalid", message="账号标识无效"
        )
        session_id = _positive_id(
            session_id, code="session_id_invalid", message="共创会话标识无效"
        )
        request_id = _request_id(request_id)
        while True:
            with self.lock:
                previous = self._state()
                session = self._session(session_id, user_id)
                owner, operation = self._operation(user_id, request_id)
                if (
                    not operation
                    or int(owner.get("id") or 0) != session_id
                    or operation.get("action") != "send_message"
                ):
                    raise GroupBuyCocreateError(
                        "chat_operation_not_found",
                        "本轮 AI 请求不存在",
                        status=404,
                    )
                status = operation.get("status")
                if status == "succeeded":
                    response = _snapshot(operation.get("response") or {})
                    response["idempotent_replay"] = True
                    return response
                if status in {"failed", "cancelled"}:
                    if status == "failed" and raise_on_failure:
                        failure = operation.get("failure") or {}
                        raise GroupBuyCocreateError(
                            failure.get("code") or "ai_generation_failed",
                            failure.get("message") or operation.get(
                                "status_message"
                            ) or "AI 暂未完成这次回复",
                            status=int(failure.get("status") or 503),
                            details=failure.get("details"),
                        )
                    return self._cancelled_chat_response(session, operation)
                if status == "cancel_requested":
                    self._finish_cancelled_operation(session, operation)
                    self._commit(previous)
                    return self._cancelled_chat_response(session, operation)
                if status not in {"queued", "retrying"}:
                    raise GroupBuyCocreateError(
                        "operation_state_invalid",
                        "共创请求状态已经变化，请刷新后重试",
                    )
                stamp = self._now()
                operation["attempt"] = int(operation.get("attempt") or 0) + 1
                operation.update({
                    "status": "running",
                    "status_message": (
                        "正在按检查结果修正画面和口播…"
                        if operation.get("repair_context")
                        else _chat_status_message("running")
                    ),
                    "error_category": None,
                    "retryable": False,
                    "started_at": operation.get("started_at") or stamp,
                    "updated_at": stamp,
                })
                session["updated_at"] = stamp
                base_generator_payload = _with_speech_budget(
                    operation.get("generator_payload") or {}
                )
                operation["generator_payload"] = _snapshot(
                    base_generator_payload
                )
                generator_payload = _snapshot(base_generator_payload)
                if isinstance(operation.get("repair_context"), dict):
                    generator_payload["repair_context"] = _snapshot(
                        operation["repair_context"]
                    )
                duration_above_limit = bool(
                    operation.get("duration_above_limit")
                )
                action = operation.get("intent_action") or "rewrite"
                base_revision = int(operation.get("base_revision") or 0)
                self._commit(previous)

            proposal_draft = None
            try:
                generated = (
                    {
                        "response_type": "clarification",
                        "reply": (
                            "目前成片最多支持40秒，只能按40秒以内制作。"
                            "要按40秒调整吗？"
                        ),
                    }
                    if duration_above_limit
                    else self.ai_generator(generator_payload)
                )
                if not isinstance(generated, dict):
                    raise InvalidCocreateResponseError(
                        "generator response must be a mapping"
                    )
                response_type = _text(
                    generated.get("response_type"), 30
                ).lower()
                if not response_type:
                    if action == "auto":
                        raise InvalidCocreateResponseError(
                            "auto response must contain response_type"
                        )
                    response_type = (
                        "discussion" if action == "discuss" else "proposal"
                    )
                if action == "discuss" and response_type == "proposal":
                    response_type = "discussion"
                if response_type not in COCREATE_RESPONSE_TYPES:
                    raise InvalidCocreateResponseError(
                        "generator response_type is invalid"
                    )
                if (
                    isinstance(generator_payload.get("repair_context"), dict)
                    and response_type != "proposal"
                ):
                    raise GroupBuyCocreateError(
                        "ai_repair_incomplete",
                        "AI 修复没有返回完整双轨稿，正在继续按原检查结果修正",
                        status=422,
                    )
                reply = _text(generated.get("reply"), 600)
                if not reply:
                    raise InvalidCocreateResponseError(
                        "generator response must contain a reply"
                    )
                raw_proposal = (
                    generated.get("proposal")
                    if response_type == "proposal" else None
                )
                if response_type == "proposal":
                    proposal_draft = normalize_cocreate_draft(
                        _complete_proposal(raw_proposal),
                        locked_context=generator_payload["locked_context"],
                    )
                    _validate_ai_speech_budget(proposal_draft)
                    _validate_duration_extension_proposal(
                        generator_payload.get("working_draft")
                        or generator_payload["current_draft"],
                        proposal_draft,
                        generator_payload.get("intent_constraints"),
                    )
            except Exception as exc:
                failure = _chat_failure(exc)
                should_retry = False
                with self.lock:
                    previous = self._state()
                    session = self._session(session_id, user_id)
                    _, operation = self._operation(user_id, request_id)
                    if not operation:
                        raise GroupBuyCocreateError(
                            "chat_operation_not_found",
                            "本轮 AI 请求不存在",
                            status=404,
                        ) from exc
                    if operation.get("status") in {
                        "cancel_requested", "cancelled"
                    }:
                        if operation.get("status") == "cancel_requested":
                            self._finish_cancelled_operation(session, operation)
                            self._commit(previous)
                        return self._cancelled_chat_response(
                            session, operation
                        )
                    attempt = int(operation.get("attempt") or 0)
                    max_attempts = int(
                        operation.get("max_attempts")
                        or CHAT_OPERATION_MAX_ATTEMPTS
                    )
                    should_retry = bool(
                        failure["retryable"] and attempt < max_attempts
                    )
                    retry_mode = failure.get("retry_mode") or "none"
                    safe_details = _safe_failure_details(
                        failure.get("code"), failure.get("details")
                    )
                    if retry_mode == "repair" and should_retry:
                        repair_round = int(
                            operation.get("repair_round") or 0
                        ) + 1
                        if (
                            failure.get("code") == "ai_repair_incomplete"
                            and isinstance(
                                operation.get("repair_context"), dict
                            )
                        ):
                            context = _snapshot(
                                operation["repair_context"]
                            )
                            context["repair_round"] = repair_round
                        else:
                            context = _repair_context(
                                failure,
                                (
                                    operation.get("generator_payload") or {}
                                ).get("speech_budget"),
                                repair_round,
                            )
                        if context:
                            operation["repair_context"] = context
                            operation["repair_round"] = repair_round
                    stamp = self._now()
                    if should_retry:
                        operation.update({
                            "status": "retrying",
                            "error_category": failure["error_category"],
                            "failure_code": failure["code"],
                            "failure_details": safe_details,
                            "retry_mode": retry_mode,
                            "retryable": True,
                            "status_message": _chat_status_message(
                                "retrying",
                                attempt=attempt,
                                max_attempts=max_attempts,
                                category=failure["error_category"],
                                retry_mode=retry_mode,
                                failure_code=failure["code"],
                            ),
                            "last_failure": _snapshot(failure),
                            "updated_at": stamp,
                        })
                    else:
                        status_message = (
                            _chat_status_message("failed")
                            if failure["retryable"]
                            else failure["message"]
                        )
                        operation.update({
                            "status": "failed",
                            "error_category": failure["error_category"],
                            "failure_code": failure["code"],
                            "failure_details": safe_details,
                            "retry_mode": retry_mode,
                            "retryable": bool(failure["retryable"]),
                            "status_message": status_message,
                            "failure": _snapshot(failure),
                            "updated_at": stamp,
                            "completed_at": stamp,
                        })
                    session["updated_at"] = stamp
                    self._commit(previous)
                if should_retry:
                    self.sleep_fn(max(
                        0.0, float(self.retry_delay_fn(attempt) or 0)
                    ))
                    continue
                if raise_on_failure:
                    if isinstance(exc, GroupBuyCocreateError):
                        raise exc
                    raise GroupBuyCocreateError(
                        failure["code"],
                        failure["message"],
                        status=failure["status"],
                        details=failure.get("details"),
                    ) from exc
                with self.lock:
                    session = self._session(session_id, user_id)
                    _, operation = self._operation(user_id, request_id)
                    return self._cancelled_chat_response(session, operation)

            with self.lock:
                previous = self._state()
                session = self._session(session_id, user_id)
                _, operation = self._operation(user_id, request_id)
                if not operation:
                    raise GroupBuyCocreateError(
                        "chat_operation_not_found",
                        "本轮 AI 请求不存在",
                        status=404,
                    )
                if operation.get("status") in {
                    "cancel_requested", "cancelled"
                }:
                    if operation.get("status") == "cancel_requested":
                        self._finish_cancelled_operation(session, operation)
                        self._commit(previous)
                    return self._cancelled_chat_response(session, operation)
                if operation.get("status") != "running":
                    raise GroupBuyCocreateError(
                        "operation_state_invalid",
                        "共创请求状态已经变化，请刷新后重试",
                    )
                stale = (
                    session.get("state") != "active"
                    or int(session.get("current_revision") or 0)
                    != base_revision
                    or int(session.get("current_revision_id") or 0)
                    != int(operation.get("base_revision_id") or 0)
                    or (
                        operation.get("accepted_session_version") is not None
                        and int(session.get("session_version") or 0)
                        != int(operation.get("accepted_session_version") or 0)
                    )
                    or (
                        "base_pending_revision_id" in operation
                        and int(session.get("pending_revision_id") or 0)
                        != int(operation.get("base_pending_revision_id") or 0)
                    )
                )
                stamp = self._now()
                user_message = next(
                    (
                        row for row in self.messages
                        if int(row.get("id") or 0)
                        == int(operation.get("user_message_id") or 0)
                    ),
                    None,
                )
                assistant_message = {
                    "id": self._next_id(self.messages),
                    "session_id": session_id,
                    "user_id": user_id,
                    "request_id": request_id,
                    "role": "assistant",
                    "kind": response_type,
                    "content": reply,
                    "revision_id": None,
                    "stale": bool(stale),
                    "created_at": stamp,
                }
                self.messages.append(assistant_message)
                proposal_revision = None
                if proposal_draft is not None:
                    revision_number = max(
                        (
                            int(row.get("revision") or 0)
                            for row in self.revisions
                            if row.get("session_id") == session_id
                        ),
                        default=0,
                    ) + 1
                    proposal_revision = {
                        "id": self._next_id(self.revisions),
                        "session_id": session_id,
                        "user_id": user_id,
                        "revision": revision_number,
                        "parent_revision": base_revision,
                        "status": "stale" if stale else "pending",
                        "source": "ai_proposal",
                        "request_id": request_id,
                        "draft": proposal_draft,
                        "draft_hash": _canonical_digest(proposal_draft),
                        "facts_digest": session["facts_digest"],
                        "change_summary": _text(
                            generated.get("change_summary"), 200
                        ) or "AI 根据本轮沟通给出的整稿建议",
                        "created_at": stamp,
                        "applied_at": None,
                        "confirmed_at": None,
                    }
                    self.revisions.append(proposal_revision)
                    assistant_message["revision_id"] = proposal_revision["id"]
                    if not stale:
                        if session.get("pending_revision_id"):
                            old_pending = self._revision_by_id(
                                session, session["pending_revision_id"]
                            )
                            if old_pending.get("status") == "pending":
                                old_pending["status"] = "superseded"
                        session["pending_revision_id"] = proposal_revision["id"]
                session["session_version"] += 1
                session["updated_at"] = stamp
                operation.update({
                    "status": "succeeded",
                    "error_category": None,
                    "retryable": False,
                    "status_message": _chat_status_message("succeeded"),
                    "response_type": response_type,
                    "assistant_message_id": assistant_message["id"],
                    "proposal_revision_id": (
                        proposal_revision["id"]
                        if proposal_revision is not None else None
                    ),
                    "stale": bool(stale),
                    "updated_at": stamp,
                    "completed_at": stamp,
                })
                operation.pop("failure_code", None)
                operation.pop("failure_details", None)
                response = {
                    **self._aggregate(session),
                    "operation": self._public_chat_operation(operation),
                    "user_message": _snapshot(user_message),
                    "assistant_message": _snapshot(assistant_message),
                    "response_type": response_type,
                    "proposal": self._public_revision(
                        proposal_revision, session
                    ),
                    "stale": bool(stale),
                    "idempotent_replay": False,
                }
                operation["response"] = _snapshot(response)
                self._commit(previous)
                return response

    def cancel_chat_operation(
        self, *, user_id, session_id, request_id
    ):
        """Stop future attempts and reject any late provider result."""

        user_id = _positive_id(
            user_id, code="user_id_invalid", message="账号标识无效"
        )
        session_id = _positive_id(
            session_id, code="session_id_invalid", message="共创会话标识无效"
        )
        request_id = _request_id(request_id)
        with self.lock:
            previous = self._state()
            session = self._session(session_id, user_id)
            owner, operation = self._operation(user_id, request_id)
            if (
                not operation
                or int(owner.get("id") or 0) != session_id
                or operation.get("action") != "send_message"
            ):
                raise GroupBuyCocreateError(
                    "chat_operation_not_found",
                    "本轮 AI 请求不存在",
                    status=404,
                )
            status = operation.get("status")
            if status in {"queued", "retrying"}:
                self._finish_cancelled_operation(session, operation)
            elif status == "running":
                stamp = self._now()
                operation.update({
                    "status": "cancel_requested",
                    "status_message": _chat_status_message(
                        "cancel_requested"
                    ),
                    "updated_at": stamp,
                })
                session["updated_at"] = stamp
            self._commit(previous)
            return self._cancelled_chat_response(session, operation)

    def retry_chat_operation(
        self,
        *,
        user_id,
        session_id,
        source_request_id,
        request_id,
        dispatch=True,
    ):
        """Queue a traceable retry without adding a second user message."""

        user_id = _positive_id(
            user_id, code="user_id_invalid", message="账号标识无效"
        )
        session_id = _positive_id(
            session_id, code="session_id_invalid", message="共创会话标识无效"
        )
        source_request_id = _request_id(source_request_id)
        request_id = _request_id(request_id)
        queued = False
        with self.lock:
            session = self._session(session_id, user_id)
            self._check_active(session)
            owner, source = self._operation(user_id, source_request_id)
            if (
                not source
                or int(owner.get("id") or 0) != session_id
                or source.get("action") != "send_message"
            ):
                raise GroupBuyCocreateError(
                    "chat_operation_not_found",
                    "原来的 AI 请求不存在",
                    status=404,
                )
            if source.get("status") not in {"failed", "cancelled"}:
                raise GroupBuyCocreateError(
                    "chat_operation_not_retryable",
                    "这轮请求尚未失败或停止，不能重新生成",
                )
            existing_owner, existing = self._operation(user_id, request_id)
            if existing:
                if (
                    int(existing_owner.get("id") or 0) == session_id
                    and existing.get("retry_of_request_id")
                    == source_request_id
                ):
                    return self._accepted_chat_response(
                        session, existing, idempotent_replay=True
                    )
                raise GroupBuyCocreateError(
                    "idempotency_conflict",
                    "request_id 已用于另一项共创操作",
                )
            if any(
                operation.get("action") == "send_message"
                and operation.get("status") in CHAT_OPERATION_ACTIVE_STATUSES
                for operation in session.get("operations") or []
            ):
                raise GroupBuyCocreateError(
                    "chat_operation_in_progress",
                    "已有一轮 AI 回复正在处理中",
                )
            if (
                int(session.get("current_revision") or 0)
                != int(source.get("base_revision") or 0)
                or int(session.get("current_revision_id") or 0)
                != int(source.get("base_revision_id") or 0)
            ):
                raise GroupBuyCocreateError(
                    "script_revision_conflict",
                    "左侧脚本已经变化，请基于最新版重新发送要求",
                )
            if (
                source.get("accepted_session_version") is not None
                and int(session.get("session_version") or 0)
                != int(source.get("accepted_session_version") or 0)
            ):
                raise GroupBuyCocreateError(
                    "session_version_conflict",
                    "AI 新稿已经更新，请基于最新版重新发送要求",
                    details={
                        "current_session_version": session.get(
                            "session_version"
                        )
                    },
                )
            previous = self._state()
            stamp = self._now()
            generator_payload = _with_speech_budget(
                source.get("generator_payload") or {}
            )
            source_failure = (
                source.get("failure")
                if isinstance(source.get("failure"), dict)
                else source.get("last_failure")
                if isinstance(source.get("last_failure"), dict)
                else {}
            )
            source_failure = _snapshot(source_failure)
            source_failure.setdefault(
                "code", source.get("failure_code")
            )
            repair_round = 0
            repair_context = None
            if source_failure.get("code") in _REPAIRABLE_AI_VALIDATION_CODES:
                repair_round = 1
                if isinstance(source.get("repair_context"), dict):
                    repair_context = _snapshot(source["repair_context"])
                    repair_context["repair_round"] = repair_round
                else:
                    repair_context = _repair_context(
                        source_failure,
                        generator_payload.get("speech_budget"),
                        repair_round,
                    )
            operation = {
                **{
                    key: _snapshot(source.get(key))
                    for key in (
                        "intent_action",
                        "base_revision",
                        "base_revision_id",
                        "user_message_id",
                        "client_message_id",
                        "duration_above_limit",
                    )
                },
                "generator_payload": generator_payload,
                "request_id": request_id,
                "action": "send_message",
                "retry_of_request_id": source_request_id,
                "accepted_session_version": int(
                    session.get("session_version") or 0
                ),
                "base_pending_revision_id": session.get(
                    "pending_revision_id"
                ),
                "status": "queued",
                "attempt": 0,
                "max_attempts": self.chat_max_attempts,
                "error_category": None,
                "retryable": False,
                "retry_mode": "repair" if repair_context else None,
                "repair_round": repair_round,
                "failure_code": (
                    source_failure.get("code") if repair_context else None
                ),
                "failure_details": (
                    _safe_failure_details(
                        source_failure.get("code"),
                        source_failure.get("details"),
                    )
                    if repair_context else None
                ),
                "status_message": _chat_status_message("queued"),
                "created_at": stamp,
                "updated_at": stamp,
            }
            if repair_context:
                operation["repair_context"] = repair_context
            session.setdefault("operations", []).append(operation)
            session["updated_at"] = stamp
            self._commit(previous)
            response = self._accepted_chat_response(
                session, operation, idempotent_replay=False
            )
            queued = True
        if dispatch and queued:
            self._dispatch_chat_operation(
                user_id=user_id,
                session_id=session_id,
                request_id=request_id,
            )
        return response

    def _pending_revision_for_mutation(
        self,
        session,
        *,
        revision_id,
        base_revision,
        expected_pending_hash,
    ):
        """Resolve exactly the pending draft a merchant has on screen."""

        revision = self._revision_by_id(session, revision_id)
        if revision.get("status") != "pending" or (
            int(session.get("pending_revision_id") or 0)
            != int(revision.get("id") or 0)
        ):
            raise GroupBuyCocreateError(
                "proposal_not_pending",
                "这版 AI 新稿已失效，请刷新后继续",
            )
        if int(revision.get("parent_revision") or 0) != int(base_revision):
            raise GroupBuyCocreateError(
                "script_revision_conflict",
                "AI 新稿所基于的当前稿已经变化，请刷新后继续",
            )
        if revision.get("facts_digest") != session.get("facts_digest"):
            raise GroupBuyCocreateError(
                "proposal_facts_conflict",
                "AI 新稿使用的门店或团购事实已经变化",
            )
        canonical = self._canonical_revision_draft(revision, session)
        canonical_hash = _canonical_digest(canonical)
        if expected_pending_hash != canonical_hash:
            raise GroupBuyCocreateError(
                "pending_draft_hash_conflict",
                "AI 新稿已经变化，请刷新后再修改",
                details={
                    "current_pending_revision_id": revision.get("id"),
                    "current_pending_hash": canonical_hash,
                    "current_session_version": session.get(
                        "session_version"
                    ),
                },
            )
        return revision, canonical, canonical_hash

    def save_pending_draft(
        self,
        *,
        user_id,
        session_id,
        request_id,
        revision_id,
        draft,
        base_revision,
        session_version,
        expected_pending_hash,
    ):
        """Save an editable AI working copy without touching the applied draft."""

        request_id = _request_id(request_id)
        user_id = _positive_id(
            user_id, code="user_id_invalid", message="账号标识无效"
        )
        session_id = _positive_id(
            session_id,
            code="session_id_invalid",
            message="共创会话标识无效",
        )
        revision_id = _positive_id(
            revision_id,
            code="revision_id_invalid",
            message="AI 新稿版本标识无效",
        )
        expected_pending_hash = _pending_draft_hash(
            expected_pending_hash
        )
        if not isinstance(draft, dict):
            raise GroupBuyCocreateError(
                "script_draft_invalid",
                "请提交完整的 AI 新稿",
                status=400,
            )
        missing_fields = sorted(
            field for field in _COMPLETE_PROPOSAL_FIELDS
            if field not in draft
        )
        if missing_fields:
            raise GroupBuyCocreateError(
                "pending_draft_incomplete",
                "AI 新稿必须包含完整画面、口播、标题和时长",
                status=400,
                details={"missing_fields": missing_fields},
            )

        with self.lock:
            replay = self._replay(
                user_id, request_id, "save_pending_draft", session_id
            )
            if replay:
                return replay
            session = self._session(session_id, user_id)
            self._check_active(session)
            self._check_cas(
                session,
                base_revision=base_revision,
                session_version=session_version,
            )
            pending, _old_draft, _old_hash = (
                self._pending_revision_for_mutation(
                    session,
                    revision_id=revision_id,
                    base_revision=base_revision,
                    expected_pending_hash=expected_pending_hash,
                )
            )
            normalized = normalize_cocreate_draft(
                draft,
                locked_context=session["locked_context"],
            )
            normalized_hash = _canonical_digest(normalized)
            previous = self._state()
            stamp = self._now()

            if normalized_hash == expected_pending_hash:
                response = {
                    **self._aggregate(session),
                    "saved_revision": self._public_revision(
                        pending, session
                    ),
                    "replaced_revision_id": None,
                    "unchanged": True,
                    "idempotent_replay": False,
                }
                session.setdefault("operations", []).append({
                    "request_id": request_id,
                    "action": "save_pending_draft",
                    "status": "succeeded",
                    "response": _snapshot(response),
                    "created_at": stamp,
                })
                self._commit(previous)
                return response

            revision_number = max(
                (
                    int(row.get("revision") or 0)
                    for row in self.revisions
                    if row.get("session_id") == session_id
                ),
                default=0,
            ) + 1
            saved = {
                "id": self._next_id(self.revisions),
                "session_id": session_id,
                "user_id": user_id,
                "revision": revision_number,
                "parent_revision": int(base_revision),
                "status": "pending",
                "source": "manual_pending_edit",
                "source_revision_id": pending["id"],
                "request_id": request_id,
                "draft": normalized,
                "draft_hash": normalized_hash,
                "facts_digest": session["facts_digest"],
                "change_summary": "商家调整 AI 新稿",
                "created_at": stamp,
                "applied_at": None,
                "confirmed_at": None,
            }
            pending["status"] = "superseded"
            self.revisions.append(saved)
            session["pending_revision_id"] = saved["id"]
            session["session_version"] += 1
            session["updated_at"] = stamp
            response = {
                **self._aggregate(session),
                "saved_revision": self._public_revision(saved, session),
                "replaced_revision_id": pending["id"],
                "unchanged": False,
                "idempotent_replay": False,
            }
            session.setdefault("operations", []).append({
                "request_id": request_id,
                "action": "save_pending_draft",
                "status": "succeeded",
                "response": _snapshot(response),
                "created_at": stamp,
            })
            self._commit(previous)
            return response

    def discard_pending_proposal(
        self,
        *,
        user_id,
        session_id,
        request_id,
        revision_id,
        base_revision,
        session_version,
        expected_pending_hash,
    ):
        """Discard the visible AI working copy while preserving current."""

        request_id = _request_id(request_id)
        user_id = _positive_id(
            user_id, code="user_id_invalid", message="账号标识无效"
        )
        session_id = _positive_id(
            session_id,
            code="session_id_invalid",
            message="共创会话标识无效",
        )
        revision_id = _positive_id(
            revision_id,
            code="revision_id_invalid",
            message="AI 新稿版本标识无效",
        )
        expected_pending_hash = _pending_draft_hash(
            expected_pending_hash
        )

        with self.lock:
            replay = self._replay(
                user_id,
                request_id,
                "discard_pending_proposal",
                session_id,
            )
            if replay:
                return replay
            session = self._session(session_id, user_id)
            self._check_active(session)
            self._check_cas(
                session,
                base_revision=base_revision,
                session_version=session_version,
            )
            pending, _draft, _draft_hash = (
                self._pending_revision_for_mutation(
                    session,
                    revision_id=revision_id,
                    base_revision=base_revision,
                    expected_pending_hash=expected_pending_hash,
                )
            )
            previous = self._state()
            stamp = self._now()
            pending["status"] = "discarded"
            pending["discarded_at"] = stamp
            session["pending_revision_id"] = None
            session["session_version"] += 1
            session["updated_at"] = stamp
            response = {
                **self._aggregate(session),
                "discarded_revision": self._public_revision(
                    pending, session
                ),
                "discarded": True,
                "idempotent_replay": False,
            }
            session.setdefault("operations", []).append({
                "request_id": request_id,
                "action": "discard_pending_proposal",
                "status": "succeeded",
                "response": _snapshot(response),
                "created_at": stamp,
            })
            self._commit(previous)
            return response

    def apply_proposal(
        self,
        *,
        user_id,
        session_id,
        request_id,
        revision_id,
        base_revision,
        session_version,
        sections=None,
        confirmation_message=None,
        client_message_id=None,
    ):
        return self._apply_draft_change(
            action="apply_proposal",
            user_id=user_id,
            session_id=session_id,
            request_id=request_id,
            revision_id=revision_id,
            base_revision=base_revision,
            session_version=session_version,
            sections=sections,
            confirmation_message=confirmation_message,
            client_message_id=client_message_id,
        )

    def _apply_draft_change(
        self,
        *,
        action,
        user_id,
        session_id,
        request_id,
        revision_id,
        base_revision,
        session_version,
        sections=None,
        confirmation_message=None,
        client_message_id=None,
    ):
        request_id = _request_id(request_id)
        applied_sections, is_partial = _apply_sections(sections)
        confirmation_message = _strict_confirmation_message(
            confirmation_message
        )
        if client_message_id and not confirmation_message:
            raise GroupBuyCocreateError(
                "confirmation_message_required",
                "client_message_id 只能与确认短句一起提交",
                status=400,
            )
        confirmation_client_message_id = (
            _request_id(client_message_id or request_id)
            if confirmation_message else None
        )
        user_id = _positive_id(user_id, code="user_id_invalid", message="账号标识无效")
        session_id = _positive_id(
            session_id, code="session_id_invalid", message="共创会话标识无效"
        )
        with self.lock:
            replay = self._replay(user_id, request_id, action, session_id)
            if replay:
                return replay
            session = self._session(session_id, user_id)
            self._check_active(session)
            self._check_cas(
                session,
                base_revision=base_revision,
                session_version=session_version,
            )
            revision = self._revision_by_id(session, revision_id)
            if revision.get("status") != "pending" or (
                int(session.get("pending_revision_id") or 0) != revision["id"]
            ):
                raise GroupBuyCocreateError(
                    "proposal_not_pending",
                    "这版建议已失效或不是当前待应用建议",
                )
            if int(revision.get("parent_revision") or 0) != int(base_revision):
                raise GroupBuyCocreateError(
                    "script_revision_conflict",
                    "建议所基于的脚本已经变化，请重新生成建议",
                )
            if confirmation_client_message_id:
                duplicate_confirmation = next(
                    (
                        row for row in self.messages
                        if row.get("session_id") == session_id
                        and row.get("user_id") == user_id
                        and row.get("role") == "user"
                        and row.get("client_message_id")
                        == confirmation_client_message_id
                    ),
                    None,
                )
                if duplicate_confirmation:
                    raise GroupBuyCocreateError(
                        "client_message_id_conflict",
                        "这条确认消息已经发送，请刷新会话查看结果",
                    )
            previous = self._state()
            stamp = self._now()
            old_current = self._revision_by_id(
                session, session["current_revision_id"]
            )

            applied_revision = revision
            if is_partial:
                current_draft = self._canonical_revision_draft(
                    old_current, session
                )
                proposal_draft = self._canonical_revision_draft(
                    revision, session
                )
                merged = _snapshot(current_draft)
                if "dialogue" in applied_sections:
                    merged["dialogue_segments"] = _snapshot(
                        proposal_draft["dialogue_segments"]
                    )
                if "visual" in applied_sections:
                    for field in (
                        "visual_brief",
                        "visual_beats",
                        "asset_requirements",
                    ):
                        merged[field] = _snapshot(proposal_draft[field])
                if "meta" in applied_sections:
                    merged["title"] = _snapshot(proposal_draft["title"])
                    merged["target_duration"] = _snapshot(
                        proposal_draft["target_duration"]
                    )
                try:
                    merged = normalize_cocreate_draft(
                        merged,
                        locked_context=session["locked_context"],
                    )
                except GroupBuyCocreateError as exc:
                    duration_changed = (
                        int(proposal_draft.get("target_duration") or 0)
                        != int(current_draft.get("target_duration") or 0)
                    )
                    if (
                        "meta" not in applied_sections
                        and duration_changed
                        and exc.code in _PARTIAL_TIMELINE_ERROR_CODES
                    ):
                        raise GroupBuyCocreateError(
                            "partial_apply_requires_meta",
                            "所选内容使用了建议稿的新时长，请同时选择 meta 后再同步",
                            status=422,
                            details={
                                "selected_sections": applied_sections,
                                "reason_code": exc.code,
                            },
                        ) from exc
                    raise
                next_revision_number = max(
                    (
                        int(row.get("revision") or 0)
                        for row in self.revisions
                        if row.get("session_id") == session_id
                    ),
                    default=0,
                ) + 1
                applied_revision = {
                    "id": self._next_id(self.revisions),
                    "session_id": session_id,
                    "user_id": user_id,
                    "revision": next_revision_number,
                    "parent_revision": int(base_revision),
                    "status": "applied",
                    "source": "ai_proposal_partial_apply",
                    "source_revision_id": revision["id"],
                    "request_id": request_id,
                    "draft": merged,
                    "draft_hash": _canonical_digest(merged),
                    "facts_digest": session["facts_digest"],
                    "change_summary": (
                        "同步 AI 建议中的 " + "、".join(applied_sections)
                    ),
                    "applied_sections": _snapshot(applied_sections),
                    "created_at": stamp,
                    "applied_at": stamp,
                    "confirmed_at": None,
                }
                self.revisions.append(applied_revision)

            if old_current.get("status") == "applied":
                old_current["status"] = "superseded"
            if is_partial:
                revision["status"] = "superseded"
            else:
                revision["status"] = "applied"
                revision["applied_at"] = stamp
                revision["applied_sections"] = _snapshot(applied_sections)
            session["current_revision"] = applied_revision["revision"]
            session["current_revision_id"] = applied_revision["id"]
            session["pending_revision_id"] = None
            session["session_version"] += 1
            session["updated_at"] = stamp

            confirmation_user_message = None
            confirmation_assistant_message = None
            if confirmation_message:
                confirmation_user_message = {
                    "id": self._next_id(self.messages),
                    "session_id": session_id,
                    "user_id": user_id,
                    "request_id": request_id,
                    "client_message_id": confirmation_client_message_id,
                    "role": "user",
                    "kind": "confirmation",
                    "content": confirmation_message,
                    "revision_id": revision["id"],
                    "created_at": stamp,
                }
                self.messages.append(confirmation_user_message)
                confirmation_assistant_message = {
                    "id": self._next_id(self.messages),
                    "session_id": session_id,
                    "user_id": user_id,
                    "request_id": request_id,
                    "role": "assistant",
                    "kind": "sync_confirmation",
                    "content": "已同步到左侧",
                    "revision_id": applied_revision["id"],
                    "created_at": stamp,
                }
                self.messages.append(confirmation_assistant_message)
            response = {
                **self._aggregate(session),
                "applied_revision": self._public_revision(
                    applied_revision, session
                ),
                "applied_sections": _snapshot(applied_sections),
                "confirmation_user_message": _snapshot(
                    confirmation_user_message
                ),
                "assistant_message": _snapshot(
                    confirmation_assistant_message
                ),
                "idempotent_replay": False,
            }
            session.setdefault("operations", []).append({
                "request_id": request_id,
                "action": action,
                "status": "succeeded",
                "response": _snapshot(response),
                "created_at": stamp,
            })
            self._commit(previous)
            return response

    def save_manual_draft(
        self,
        *,
        user_id,
        session_id,
        request_id,
        draft,
        base_revision,
        session_version,
    ):
        """Save manual editing as a new applied revision, never in place."""

        request_id = _request_id(request_id)
        user_id = _positive_id(user_id, code="user_id_invalid", message="账号标识无效")
        session_id = _positive_id(
            session_id, code="session_id_invalid", message="共创会话标识无效"
        )
        with self.lock:
            replay = self._replay(
                user_id, request_id, "save_manual_draft", session_id
            )
            if replay:
                return replay
            session = self._session(session_id, user_id)
            self._check_active(session)
            self._check_cas(
                session,
                base_revision=base_revision,
                session_version=session_version,
            )
            current = self._revision_by_id(
                session, session["current_revision_id"]
            )
            normalized = normalize_cocreate_draft(
                draft,
                locked_context=session["locked_context"],
            )
            previous = self._state()
            stamp = self._now()
            normalized_hash = _canonical_digest(normalized)
            if normalized_hash == current.get("draft_hash"):
                response = {
                    **self._aggregate(session),
                    "saved_revision": self._public_revision(current, session),
                    "unchanged": True,
                    "idempotent_replay": False,
                }
                session.setdefault("operations", []).append({
                    "request_id": request_id,
                    "action": "save_manual_draft",
                    "status": "succeeded",
                    "response": _snapshot(response),
                    "created_at": stamp,
                })
                self._commit(previous)
                return response
            revision_number = max(
                int(row.get("revision") or 0)
                for row in self.revisions
                if row.get("session_id") == session_id
            ) + 1
            revision = {
                "id": self._next_id(self.revisions),
                "session_id": session_id,
                "user_id": user_id,
                "revision": revision_number,
                "parent_revision": int(base_revision),
                "status": "applied",
                "source": "manual_edit",
                "request_id": request_id,
                "draft": normalized,
                "draft_hash": normalized_hash,
                "facts_digest": session["facts_digest"],
                "change_summary": "商家手动编辑",
                "created_at": stamp,
                "applied_at": stamp,
                "confirmed_at": None,
            }
            current["status"] = "superseded"
            if session.get("pending_revision_id"):
                pending = self._revision_by_id(
                    session, session["pending_revision_id"]
                )
                if pending.get("status") == "pending":
                    pending["status"] = "superseded"
            self.revisions.append(revision)
            session["current_revision"] = revision_number
            session["current_revision_id"] = revision["id"]
            session["pending_revision_id"] = None
            session["session_version"] += 1
            session["updated_at"] = stamp
            response = {
                **self._aggregate(session),
                "saved_revision": self._public_revision(revision, session),
                "unchanged": False,
                "idempotent_replay": False,
            }
            session.setdefault("operations", []).append({
                "request_id": request_id,
                "action": "save_manual_draft",
                "status": "succeeded",
                "response": _snapshot(response),
                "created_at": stamp,
            })
            self._commit(previous)
            return response

    def confirm_for_handoff(
        self,
        *,
        user_id,
        session_id,
        request_id,
        revision,
        draft_hash,
        session_version,
        current_store,
        current_offer,
    ):
        """Freeze the applied draft and return context for the existing run."""

        request_id = _request_id(request_id)
        user_id = _positive_id(user_id, code="user_id_invalid", message="账号标识无效")
        session_id = _positive_id(
            session_id, code="session_id_invalid", message="共创会话标识无效"
        )
        with self.lock:
            replay = self._replay(
                user_id, request_id, "confirm_for_handoff", session_id
            )
            if replay:
                return replay
            session = self._session(session_id, user_id)
            if session.get("state") == "handoff_ready":
                return {
                    **self._aggregate(session),
                    "handoff": _snapshot(session.get("handoff_context")),
                    "already_confirmed": True,
                    "idempotent_replay": False,
                }
            self._check_active(session)
            try:
                revision = int(revision)
                session_version = int(session_version)
            except (TypeError, ValueError) as exc:
                raise GroupBuyCocreateError(
                    "version_required",
                    "请携带当前脚本版本和会话版本",
                    status=400,
                ) from exc
            self._check_cas(
                session,
                base_revision=revision,
                session_version=session_version,
            )
            current = self._revision_by_id(
                session, session["current_revision_id"]
            )
            canonical_draft = self._canonical_revision_draft(current, session)
            canonical_hash = _canonical_digest(canonical_draft)
            if _text(draft_hash, 64) != canonical_hash:
                raise GroupBuyCocreateError(
                    "draft_hash_conflict",
                    "脚本内容已变化，请刷新后重新确认",
                )
            if int((current_store or {}).get("user_id") or 0) != user_id:
                raise GroupBuyCocreateError(
                    "store_not_owned",
                    "当前门店不属于当前账号",
                    status=403,
                )
            current_locked = build_cocreate_locked_context(
                current_store, current_offer
            )
            if (
                int((current_locked.get("store") or {}).get("id") or 0)
                != session["store_id"]
                or int((current_locked.get("offer") or {}).get("id") or 0)
                != session["offer_id"]
            ):
                raise GroupBuyCocreateError(
                    "confirmed_context_changed",
                    "门店或团购选择已经变化，请重新确认资料",
                )
            current_version = int(
                (current_locked.get("offer") or {}).get("version") or 0
            )
            current_digest = _canonical_digest(current_locked)
            if (
                current_version != session["offer_version"]
                or current_digest != session["facts_digest"]
            ):
                raise GroupBuyCocreateError(
                    "facts_need_reconfirmation",
                    "门店或团购事实在共创期间发生了变化，请重新确认",
                    details={
                        "expected_offer_version": session["offer_version"],
                        "current_offer_version": current_version,
                    },
                )
            previous = self._state()
            stamp = self._now()
            if session.get("pending_revision_id"):
                pending = self._revision_by_id(
                    session, session["pending_revision_id"]
                )
                if pending.get("status") == "pending":
                    pending["status"] = "superseded"
            current["status"] = "confirmed"
            current["confirmed_at"] = stamp
            confirmation_epoch = max(
                1, int(session.get("confirmation_epoch") or 1)
            )
            handoff = {
                "schema_version": COCREATE_SCHEMA_VERSION,
                "source_type": "group_buy_workspace",
                "group_buy_mode": "ai_co_create",
                "session_id": session_id,
                "user_id": user_id,
                "store_id": session["store_id"],
                "offer_id": session["offer_id"],
                "offer_version": session["offer_version"],
                "facts_digest": session["facts_digest"],
                "locked_context": _snapshot(session["locked_context"]),
                "script_revision": current["revision"],
                "script_revision_id": current["id"],
                "confirmation_epoch": confirmation_epoch,
                "script_hash": canonical_hash,
                "script_draft": _snapshot(canonical_draft),
                "confirmed_at": stamp,
            }
            session["state"] = "handoff_ready"
            session["confirmed_revision_id"] = current["id"]
            session["pending_revision_id"] = None
            session["handoff_context"] = _snapshot(handoff)
            session["confirmed_at"] = stamp
            session["session_version"] += 1
            session["updated_at"] = stamp
            response = {
                **self._aggregate(session),
                "handoff": _snapshot(handoff),
                "already_confirmed": False,
                "idempotent_replay": False,
            }
            session.setdefault("operations", []).append({
                "request_id": request_id,
                "action": "confirm_for_handoff",
                "status": "succeeded",
                "response": _snapshot(response),
                "created_at": stamp,
            })
            self._commit(previous)
            return response

    def mark_handed_off(
        self,
        *,
        user_id,
        session_id,
        request_id,
        creation_run_id,
        session_version,
    ):
        """Attach the existing CreationRun only after its transaction commits."""

        request_id = _request_id(request_id)
        user_id = _positive_id(
            user_id,
            code="user_id_invalid",
            message="账号标识无效",
        )
        session_id = _positive_id(
            session_id,
            code="session_id_invalid",
            message="共创会话标识无效",
        )
        creation_run_id = _positive_id(
            creation_run_id,
            code="creation_run_id_invalid",
            message="创作任务标识无效",
        )
        with self.lock:
            replay = self._replay(
                user_id, request_id, "mark_handed_off", session_id
            )
            if replay:
                return replay
            session = self._session(session_id, user_id)
            if session.get("state") == "handed_off":
                if int(session.get("creation_run_id") or 0) != creation_run_id:
                    raise GroupBuyCocreateError(
                        "creation_run_conflict",
                        "共创会话已经交接到另一项创作任务",
                    )
                return {
                    **self._aggregate(session),
                    "already_handed_off": True,
                    "idempotent_replay": False,
                }
            if session.get("state") != "handoff_ready":
                raise GroupBuyCocreateError(
                    "handoff_not_ready",
                    "请先确认脚本，再进入素材与生成阶段",
                )
            try:
                expected_version = int(session_version)
            except (TypeError, ValueError) as exc:
                raise GroupBuyCocreateError(
                    "version_required",
                    "请携带当前会话版本",
                    status=400,
                ) from exc
            if expected_version != int(session.get("session_version") or 0):
                raise GroupBuyCocreateError(
                    "session_version_conflict",
                    "会话已在其他页面更新，请刷新后重试",
                    details={
                        "current_session_version": session.get("session_version")
                    },
                )
            previous = self._state()
            stamp = self._now()
            session["state"] = "handed_off"
            session["creation_run_id"] = creation_run_id
            session["handed_off_at"] = stamp
            session["session_version"] += 1
            session["updated_at"] = stamp
            response = {
                **self._aggregate(session),
                "already_handed_off": False,
                "idempotent_replay": False,
            }
            session.setdefault("operations", []).append({
                "request_id": request_id,
                "action": "mark_handed_off",
                "status": "succeeded",
                "response": _snapshot(response),
                "created_at": stamp,
            })
            self._commit(previous)
            return response

    def reopen_for_editing(
        self,
        *,
        user_id,
        session_id,
        request_id,
        session_version,
        retained_material_selection=None,
        selection_reset_reason=None,
    ):
        """Return a confirmed, unsubmitted script to the same chat workspace.

        The confirmed revision remains in history.  The next manual save or AI
        proposal creates another applied revision instead of mutating it.
        """

        request_id = _request_id(request_id)
        user_id = _positive_id(
            user_id, code="user_id_invalid", message="账号标识无效"
        )
        session_id = _positive_id(
            session_id, code="session_id_invalid", message="共创会话标识无效"
        )
        with self.lock:
            replay = self._replay(
                user_id, request_id, "reopen_for_editing", session_id
            )
            if replay:
                return replay
            session = self._session(session_id, user_id)
            if session.get("state") == "active":
                return {
                    **self._aggregate(session),
                    "already_reopened": True,
                    "retained_material_selection": _snapshot(
                        session.get("reopened_material_selection")
                    ),
                    "selection_reset_reason": _snapshot(
                        session.get("selection_reset_reason")
                    ),
                    "idempotent_replay": False,
                }
            if session.get("state") == "handed_off" or session.get(
                "creation_run_id"
            ):
                raise GroupBuyCocreateError(
                    "creation_run_already_created",
                    "成片任务已经创建，不能返回修改这版脚本",
                )
            if session.get("state") != "handoff_ready":
                raise GroupBuyCocreateError(
                    "session_state_conflict",
                    "当前共创会话不能返回修改脚本",
                )
            try:
                expected_version = int(session_version)
            except (TypeError, ValueError) as exc:
                raise GroupBuyCocreateError(
                    "version_required",
                    "请携带当前会话版本",
                    status=400,
                ) from exc
            if expected_version != int(session.get("session_version") or 0):
                raise GroupBuyCocreateError(
                    "session_version_conflict",
                    "会话已在其他页面更新，请刷新后重试",
                    details={
                        "current_session_version": session.get("session_version")
                    },
                )
            previous = self._state()
            stamp = self._now()
            session["state"] = "active"
            session["handoff_context"] = None
            session["confirmed_revision_id"] = None
            session["confirmed_at"] = None
            session["confirmation_epoch"] = (
                max(1, int(session.get("confirmation_epoch") or 1)) + 1
            )
            session["reopened_material_selection"] = _snapshot(
                retained_material_selection
            ) if isinstance(retained_material_selection, dict) else None
            session["selection_reset_reason"] = _snapshot(
                selection_reset_reason
            ) if isinstance(selection_reset_reason, dict) else None
            session["session_version"] += 1
            session["updated_at"] = stamp
            response = {
                **self._aggregate(session),
                "already_reopened": False,
                "retained_material_selection": _snapshot(
                    session.get("reopened_material_selection")
                ),
                "selection_reset_reason": _snapshot(
                    session.get("selection_reset_reason")
                ),
                "idempotent_replay": False,
            }
            session.setdefault("operations", []).append({
                "request_id": request_id,
                "action": "reopen_for_editing",
                "status": "succeeded",
                "response": _snapshot(response),
                "created_at": stamp,
            })
            self._commit(previous)
            return response

    def cancel_session(
        self,
        *,
        user_id,
        session_id,
        request_id,
        session_version,
    ):
        request_id = _request_id(request_id)
        user_id = _positive_id(user_id, code="user_id_invalid", message="账号标识无效")
        session_id = _positive_id(
            session_id, code="session_id_invalid", message="共创会话标识无效"
        )
        with self.lock:
            replay = self._replay(
                user_id, request_id, "cancel_session", session_id
            )
            if replay:
                return replay
            session = self._session(session_id, user_id)
            if session.get("state") == "cancelled":
                return {
                    **self._aggregate(session),
                    "already_cancelled": True,
                    "idempotent_replay": False,
                }
            linked_run = next(
                (
                    run for run in self.creation_runs
                    if int(run.get("group_buy_cocreate_session_id") or 0)
                    == session_id
                ),
                None,
            )
            direct_run_value = session.get("creation_run_id")
            direct_run_linked = direct_run_value not in (None, "", 0, "0")
            try:
                linked_run_id = int(
                    direct_run_value or (linked_run or {}).get("id") or 0
                )
            except (TypeError, ValueError):
                linked_run_id = 0
            if (
                session.get("state") == "handed_off"
                or direct_run_linked
                or linked_run is not None
            ):
                raise GroupBuyCocreateError(
                    "creation_run_already_created",
                    "成片任务已经创建，请到“创作与作品”使用停止任务功能",
                    details={
                        "creation_run_id": linked_run_id or None,
                        "action": "stop_creation_run",
                    },
                )
            try:
                expected_version = int(session_version)
            except (TypeError, ValueError) as exc:
                raise GroupBuyCocreateError(
                    "version_required",
                    "请携带当前会话版本",
                    status=400,
                ) from exc
            if expected_version != int(session.get("session_version") or 0):
                raise GroupBuyCocreateError(
                    "session_version_conflict",
                    "会话已在其他页面更新，请刷新后重试",
                )
            previous = self._state()
            stamp = self._now()
            # Session cancellation also terminalizes the currently accepted AI
            # turn.  A provider call already in flight cannot be interrupted,
            # but its late result will observe cancel_requested and be dropped.
            for operation in session.get("operations") or []:
                if (
                    operation.get("action") == "send_message"
                    and operation.get("status")
                    in CHAT_OPERATION_ACTIVE_STATUSES
                ):
                    if operation.get("status") == "running":
                        operation.update({
                            "status": "cancel_requested",
                            "status_message": _chat_status_message(
                                "cancel_requested"
                            ),
                            "updated_at": stamp,
                        })
                    else:
                        self._finish_cancelled_operation(session, operation)
            if session.get("pending_revision_id"):
                pending = self._revision_by_id(
                    session, session["pending_revision_id"]
                )
                if pending.get("status") == "pending":
                    pending["status"] = "superseded"
            session["pending_revision_id"] = None
            session["state"] = "cancelled"
            session["session_version"] += 1
            session["cancelled_at"] = stamp
            session["updated_at"] = stamp
            response = {
                **self._aggregate(session),
                "already_cancelled": False,
                "idempotent_replay": False,
            }
            session.setdefault("operations", []).append({
                "request_id": request_id,
                "action": "cancel_session",
                "status": "succeeded",
                "response": _snapshot(response),
                "created_at": stamp,
            })
            self._commit(previous)
            return response
