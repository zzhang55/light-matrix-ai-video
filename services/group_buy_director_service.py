"""Validated director plans for confirmed group-buy co-creation scripts.

The service is intentionally downstream-neutral: it decides how a confirmed
script should be split into Seedance-sized generation segments, but it does not
create a CreationRun, submit media jobs, charge coins, or concatenate videos.

An optional AI planner may propose the structure.  Its output is treated as
untrusted data: dialogue coverage, duration bounds, segment indexes, speaking
density, and all required fields are validated before use.  Invalid or failed
AI output falls back to the deterministic planner.  Coin cost and ``plan_hash``
are always supplied by this module, never trusted from model output.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import threading
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from services.group_buy_cocreate_service import (
    GroupBuyCocreateError,
    normalize_cocreate_draft,
)


DIRECTOR_SCHEMA_VERSION = 1
DIRECTOR_DOMAIN = "group_buy_ai_director"

MIN_TOTAL_DURATION_SECONDS = 15
MAX_TOTAL_DURATION_SECONDS = 40
MIN_SEGMENT_DURATION_SECONDS = 4
MAX_SEGMENT_DURATION_SECONDS = 15
MAX_SEGMENT_COUNT = 3

_MAX_VALID_SPEECH_UNITS_PER_SECOND = 6.0
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,96}$")
_ROLE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{1,63}$")


class GroupBuyDirectorError(ValueError):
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


def _snapshot(value):
    return copy.deepcopy(value)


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


def _text(value, *, limit, strip=True):
    if isinstance(value, (dict, list, tuple, set)):
        return ""
    result = str(value or "")
    if strip:
        result = result.strip()
    return result[:limit]


def _strict_positive_int(value, *, code, message):
    if isinstance(value, bool):
        raise GroupBuyDirectorError(code, message, status=400)
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise GroupBuyDirectorError(code, message, status=400) from exc
    if result <= 0:
        raise GroupBuyDirectorError(code, message, status=400)
    return result


def _strict_plan_int(value, *, field):
    if isinstance(value, bool) or not isinstance(value, int):
        raise GroupBuyDirectorError(
            "execution_plan_invalid",
            "AI 导演方案中的时长或分段数格式无效",
            status=422,
            details={"field": field},
        )
    return value


def _request_id(value):
    result = _text(value, limit=96)
    if not _REQUEST_ID_RE.fullmatch(result):
        raise GroupBuyDirectorError(
            "request_id_invalid",
            "request_id 格式无效",
            status=400,
        )
    return result


def _speech_units(value):
    """Return a deterministic approximation of spoken glyphs.

    Punctuation and whitespace do not consume a full spoken unit.  Counting
    each letter/digit/CJK glyph keeps the heuristic language-independent and,
    more importantly, stable across machines and model providers.
    """

    return sum(
        1
        for character in str(value or "")
        if character.isalnum() or "\u3400" <= character <= "\u9fff"
    )


def _normalize_script_draft(script_draft):
    try:
        canonical = normalize_cocreate_draft(
            _snapshot(script_draft),
            locked_context=None,
        )
    except GroupBuyCocreateError as exc:
        raise GroupBuyDirectorError(
            exc.code,
            str(exc),
            status=exc.status,
            details=exc.details,
        ) from exc
    dialogue_rows = _snapshot(canonical["dialogue_segments"])
    full_dialogue = "".join(row["exact_text"] for row in dialogue_rows)
    return {
        "draft": canonical,
        "target_duration": int(canonical["target_duration"]),
        "dialogue_rows": dialogue_rows,
        "visual_beats": _snapshot(canonical["visual_beats"]),
        "full_dialogue": full_dialogue,
        "spoken_units": _speech_units(full_dialogue),
    }


def _normalize_locked_context(locked_context):
    if not isinstance(locked_context, dict):
        raise GroupBuyDirectorError(
            "locked_context_invalid",
            "已锁定的门店与团购资料格式无效",
            status=422,
        )
    if not isinstance(locked_context.get("store"), dict) or not isinstance(
        locked_context.get("offer"), dict
    ):
        raise GroupBuyDirectorError(
            "locked_context_invalid",
            "已锁定资料缺少门店或团购快照",
            status=422,
        )
    return _snapshot(locked_context)


def director_input_from_handoff(handoff, *, user_id):
    """Verify and detach the confirmed co-creation handoff."""

    user_id = _strict_positive_int(
        user_id,
        code="user_id_invalid",
        message="账号标识无效",
    )
    if not isinstance(handoff, dict):
        raise GroupBuyDirectorError(
            "confirmed_handoff_required",
            "请先确认脚本再生成 AI 导演方案",
            status=400,
        )
    if handoff.get("source_type") != "group_buy_workspace" or not _text(
        handoff.get("confirmed_at"), limit=80
    ):
        raise GroupBuyDirectorError(
            "confirmed_handoff_required",
            "请先确认脚本再生成 AI 导演方案",
            status=400,
        )
    if int(handoff.get("user_id") or 0) != user_id:
        raise GroupBuyDirectorError(
            "handoff_not_owned",
            "已确认脚本不属于当前账号",
            status=403,
        )
    session_id = _strict_positive_int(
        handoff.get("session_id"),
        code="session_id_invalid",
        message="共创会话标识无效",
    )
    script_draft = _snapshot(handoff.get("script_draft"))
    _normalize_script_draft(script_draft)
    locked_context = _normalize_locked_context(handoff.get("locked_context"))
    script_hash = _canonical_digest(script_draft)
    facts_digest = _canonical_digest(locked_context)
    if _text(handoff.get("script_hash"), limit=64) != script_hash:
        raise GroupBuyDirectorError(
            "confirmed_script_changed",
            "已确认脚本快照已变化，请重新确认",
        )
    if _text(handoff.get("facts_digest"), limit=64) != facts_digest:
        raise GroupBuyDirectorError(
            "confirmed_context_changed",
            "已确认的门店或团购资料已变化，请重新确认",
        )
    confirmation_epoch = _strict_positive_int(
        handoff.get("confirmation_epoch") or 1,
        code="confirmation_epoch_invalid",
        message="脚本确认轮次无效，请重新确认",
    )
    return {
        "user_id": user_id,
        "session_id": session_id,
        "confirmation_epoch": confirmation_epoch,
        "script_revision": int(handoff.get("script_revision") or 0),
        "script_revision_id": int(handoff.get("script_revision_id") or 0),
        "script_hash": script_hash,
        "facts_digest": facts_digest,
        "script_draft": script_draft,
        "locked_context": locked_context,
        "confirmed_at": _text(handoff.get("confirmed_at"), limit=80),
    }


def _estimated_total_duration(script):
    return int(script["target_duration"])


def _boundary_splits_dialogue(dialogue_rows, boundary):
    return any(
        row["start"] < boundary < row["end"] for row in dialogue_rows
    )


def _technical_windows(script):
    """Choose deterministic technical windows without changing creative time."""

    total = script["target_duration"]
    minimum_count = int(math.ceil(total / MAX_SEGMENT_DURATION_SECONDS))
    dialogue_edges = {
        value
        for row in script["dialogue_rows"]
        for value in (row["start"], row["end"])
    }
    visual_edges = {
        row["end"] for row in script["visual_beats"][:-1]
    }
    solutions = []

    def search(boundaries, remaining):
        cursor = boundaries[-1]
        if remaining == 1:
            duration = total - cursor
            if MIN_SEGMENT_DURATION_SECONDS <= duration <= MAX_SEGMENT_DURATION_SECONDS:
                complete = [*boundaries, total]
                count = len(complete) - 1
                score = 0.0
                for cut_index, boundary in enumerate(complete[1:-1], 1):
                    ideal = total * cut_index / count
                    edge_penalty = (
                        0 if boundary in dialogue_edges
                        else 0.15 if boundary in visual_edges
                        else 0.35
                    )
                    score += abs(boundary - ideal) + edge_penalty
                solutions.append((round(score, 4), complete))
            return
        minimum_tail = MIN_SEGMENT_DURATION_SECONDS * (remaining - 1)
        maximum_tail = MAX_SEGMENT_DURATION_SECONDS * (remaining - 1)
        first = cursor + MIN_SEGMENT_DURATION_SECONDS
        last = min(
            cursor + MAX_SEGMENT_DURATION_SECONDS,
            total - minimum_tail,
        )
        for boundary in range(first, last + 1):
            tail = total - boundary
            if tail > maximum_tail:
                continue
            if _boundary_splits_dialogue(script["dialogue_rows"], boundary):
                continue
            search([*boundaries, boundary], remaining - 1)

    for count in range(minimum_count, MAX_SEGMENT_COUNT + 1):
        if not (
            count * MIN_SEGMENT_DURATION_SECONDS
            <= total
            <= count * MAX_SEGMENT_DURATION_SECONDS
        ):
            continue
        search([0], count)
        if solutions:
            break
    if not solutions:
        raise GroupBuyDirectorError(
            "dialogue_generation_partition_invalid",
            "已确认口播跨过了所有可用生成切点，请先调整口播时间",
            status=422,
        )
    return min(solutions, key=lambda item: (item[0], item[1]))[1]


def _overlaps(row, start, end):
    return row["start"] < end and row["end"] > start


def _visual_intent_for_window(visual_beats, start, end):
    selected = [
        row for row in visual_beats if _overlaps(row, start, end)
    ]
    return "；".join(
        (
            f"{row['title']}：{row['visual']}；"
            f"动作：{row['action']}；镜头：{row['camera']}"
        )
        for row in selected
    )[:1200]


def _compile_segments(script, boundaries, transitions=None):
    transitions = transitions if isinstance(transitions, list) else []
    segments = []
    for index, (start, end) in enumerate(
        zip(boundaries, boundaries[1:]), 1
    ):
        dialogue_rows = [
            row for row in script["dialogue_rows"] if _overlaps(row, start, end)
        ]
        visual_beats = [
            row for row in script["visual_beats"] if _overlaps(row, start, end)
        ]
        dialogue = "".join(row["exact_text"] for row in dialogue_rows)
        duration = end - start
        if dialogue and _speech_units(dialogue) / duration > _MAX_VALID_SPEECH_UNITS_PER_SECOND:
            raise GroupBuyDirectorError(
                "segment_dialogue_too_dense",
                "技术生成片段中的口播无法在规划时长内自然说完",
                status=422,
                details={"segment_index": index},
            )
        segments.append({
            "index": index,
            "start_seconds": start,
            "end_seconds": end,
            "duration_seconds": duration,
            "dialogue": dialogue,
            "dialogue_segment_ids": [
                row["segment_id"] for row in dialogue_rows
            ],
            "visual_intent": _visual_intent_for_window(
                script["visual_beats"], start, end
            ),
            "visual_beat_ids": [row["id"] for row in visual_beats],
            "transition": (
                transitions[index - 1]
                if index - 1 < len(transitions) and transitions[index - 1]
                else "natural_close"
                if end == script["target_duration"]
                else "cut_on_timeline_boundary"
            ),
            "reference_strategy": "locked_assets",
        })
    return segments


def _required_asset_roles(script_draft):
    requirements = script_draft.get("asset_requirements")
    roles = []
    if isinstance(requirements, dict):
        explicit = requirements.get("required_asset_roles")
        rows = explicit if isinstance(explicit, list) else requirements.get("requirements")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, str):
                    role = row.strip()
                elif isinstance(row, dict):
                    role = next(
                        (
                            _text(row.get(field), limit=64)
                            for field in (
                                "asset_role",
                                "role",
                                "requirement_id",
                                "kind",
                            )
                            if _text(row.get(field), limit=64)
                        ),
                        "",
                    )
                else:
                    role = ""
                if role and _ROLE_RE.fullmatch(role) and role not in roles:
                    roles.append(role)
    beats = script_draft.get("visual_beats")
    if isinstance(beats, list):
        for beat in beats:
            if not isinstance(beat, dict):
                continue
            for value in beat.get("reference_roles") or []:
                role = _text(value, limit=64)
                if role and _ROLE_RE.fullmatch(role) and role not in roles:
                    roles.append(role)
    return roles[:12] or ["store_interior"]


def _deterministic_plan_structure(*, script_draft, locked_context):
    script = _normalize_script_draft(script_draft)
    _normalize_locked_context(locked_context)
    total_duration = _estimated_total_duration(script)
    boundaries = _technical_windows(script)
    segments = _compile_segments(script, boundaries)
    return {
        "rationale": (
            f"保持已确认的 {total_duration} 秒画面与口播时间线不变，"
            f"仅编译成 {len(segments)} 个可生成技术片段；"
            "切点避开完整口播，并按时间重叠汇总原画面分镜。"
        ),
        "total_duration_seconds": total_duration,
        "segment_count": len(segments),
        "segments": segments,
        "required_asset_roles": _required_asset_roles(script["draft"]),
    }


def _normalize_plan_structure(plan, *, script_draft):
    if not isinstance(plan, dict):
        raise GroupBuyDirectorError(
            "execution_plan_invalid",
            "AI 导演方案格式无效",
            status=422,
        )
    script = _normalize_script_draft(script_draft)
    rationale = _text(plan.get("rationale"), limit=1200)
    if not rationale:
        raise GroupBuyDirectorError(
            "execution_plan_invalid",
            "AI 导演方案缺少规划理由",
            status=422,
            details={"field": "rationale"},
        )
    total_duration = _strict_plan_int(
        plan.get("total_duration_seconds"),
        field="total_duration_seconds",
    )
    segment_count = _strict_plan_int(
        plan.get("segment_count"),
        field="segment_count",
    )
    if not MIN_TOTAL_DURATION_SECONDS <= total_duration <= MAX_TOTAL_DURATION_SECONDS:
        raise GroupBuyDirectorError(
            "total_duration_out_of_range",
            "成片总时长必须在 15 至 40 秒之间",
            status=422,
        )
    if total_duration != script["target_duration"]:
        raise GroupBuyDirectorError(
            "confirmed_timeline_duration_conflict",
            "技术生成方案不能改变已确认的成片总时长",
            status=422,
            details={"confirmed_target_duration": script["target_duration"]},
        )
    if not 1 <= segment_count <= MAX_SEGMENT_COUNT:
        raise GroupBuyDirectorError(
            "segment_count_out_of_range",
            "生成片段必须为 1 至 3 段",
            status=422,
        )
    raw_segments = plan.get("segments")
    if not isinstance(raw_segments, list) or len(raw_segments) != segment_count:
        raise GroupBuyDirectorError(
            "segment_count_mismatch",
            "导演方案的片段数不一致",
            status=422,
        )
    boundaries = [0]
    transitions = []
    cursor = 0
    for expected_index, row in enumerate(raw_segments, 1):
        if not isinstance(row, dict):
            raise GroupBuyDirectorError(
                "execution_segment_invalid",
                "导演方案的片段格式无效",
                status=422,
                details={"segment_index": expected_index},
            )
        index = _strict_plan_int(row.get("index"), field="segments.index")
        duration = _strict_plan_int(
            row.get("duration_seconds"),
            field="segments.duration_seconds",
        )
        if index != expected_index:
            raise GroupBuyDirectorError(
                "segment_index_invalid",
                "导演方案的片段顺序无效",
                status=422,
            )
        if not MIN_SEGMENT_DURATION_SECONDS <= duration <= MAX_SEGMENT_DURATION_SECONDS:
            raise GroupBuyDirectorError(
                "segment_duration_out_of_range",
                "每个生成片段必须为 4 至 15 秒",
                status=422,
                details={"segment_index": expected_index},
            )
        start_value = row.get("start_seconds", row.get("start"))
        end_value = row.get("end_seconds", row.get("end"))
        if start_value is not None:
            start = _strict_plan_int(start_value, field="segments.start_seconds")
            if start != cursor:
                raise GroupBuyDirectorError(
                    "segment_timeline_not_contiguous",
                    "技术生成片段必须连续覆盖整条成片",
                    status=422,
                    details={"segment_index": expected_index},
                )
        else:
            start = cursor
        if end_value is not None:
            end = _strict_plan_int(end_value, field="segments.end_seconds")
            if end - start != duration:
                raise GroupBuyDirectorError(
                    "segment_duration_mismatch",
                    "技术片段起止时间与片段时长不一致",
                    status=422,
                    details={"segment_index": expected_index},
                )
        else:
            end = start + duration
        if end > total_duration:
            raise GroupBuyDirectorError(
                "segment_duration_mismatch",
                "技术生成片段超出已确认总时长",
                status=422,
                details={"segment_index": expected_index},
            )
        if expected_index < segment_count and _boundary_splits_dialogue(
            script["dialogue_rows"], end
        ):
            raise GroupBuyDirectorError(
                "segment_dialogue_boundary_invalid",
                "技术生成切点不能落在一段已确认口播中间",
                status=422,
                details={"segment_index": expected_index},
            )
        transition = _text(row.get("transition"), limit=160)
        reference_strategy = _text(
            row.get("reference_strategy") or "locked_assets",
            limit=240,
        )
        if reference_strategy != "locked_assets":
            raise GroupBuyDirectorError(
                "reference_strategy_unsupported",
                "当前版本只能沿用已锁定的真实素材保持跨段一致",
                status=422,
                details={"segment_index": expected_index},
            )
        cursor = end
        boundaries.append(end)
        transitions.append(transition)
    if cursor != total_duration:
        raise GroupBuyDirectorError(
            "segment_duration_mismatch",
            "各片段时长之和与成片总时长不一致",
            status=422,
        )
    segments = _compile_segments(script, boundaries, transitions)
    for expected, supplied in zip(segments, raw_segments):
        if supplied.get("dialogue") is not None and _text(
            supplied.get("dialogue"), limit=6000, strip=False
        ) != expected["dialogue"]:
            raise GroupBuyDirectorError(
                "dialogue_coverage_invalid",
                "AI 导演方案遗漏、重复或改动了已确认台词",
                status=422,
            )
        if supplied.get("visual_intent") is not None and _text(
            supplied.get("visual_intent"), limit=1200
        ) != expected["visual_intent"]:
            raise GroupBuyDirectorError(
                "visual_timeline_rewrite_invalid",
                "AI 导演只能汇总已确认画面，不能重新改写画面分镜",
                status=422,
            )
        for field in ("dialogue_segment_ids", "visual_beat_ids"):
            if supplied.get(field) is not None and list(
                supplied.get(field) or []
            ) != expected[field]:
                raise GroupBuyDirectorError(
                    "creative_timeline_relation_changed",
                    "技术生成方案不能改变画面与口播的时间关系",
                    status=422,
                    details={"field": field, "segment_index": expected["index"]},
                )
    raw_roles = plan.get("required_asset_roles")
    if not isinstance(raw_roles, list) or not 1 <= len(raw_roles) <= 12:
        raise GroupBuyDirectorError(
            "required_asset_roles_invalid",
            "导演方案的素材角色格式无效",
            status=422,
        )
    roles = []
    for value in raw_roles:
        role = _text(value, limit=64)
        if not _ROLE_RE.fullmatch(role) or role in roles:
            raise GroupBuyDirectorError(
                "required_asset_roles_invalid",
                "导演方案的素材角色格式无效",
                status=422,
            )
        roles.append(role)
    expected_roles = _required_asset_roles(script["draft"])
    if roles != expected_roles:
        raise GroupBuyDirectorError(
            "required_asset_roles_changed",
            "AI 导演不能新增或移除已确认画面需要的素材角色",
            status=422,
        )
    return {
        "rationale": rationale,
        "total_duration_seconds": total_duration,
        "segment_count": segment_count,
        "segments": segments,
        "required_asset_roles": expected_roles,
    }


def _estimate_cost(plan_structure, cost_fn):
    if not callable(cost_fn):
        raise GroupBuyDirectorError(
            "cost_estimator_required",
            "缺少可用的费用估算规则",
            status=500,
        )
    try:
        raw_cost = cost_fn(_snapshot(plan_structure))
    except GroupBuyDirectorError:
        raise
    except Exception as exc:
        raise GroupBuyDirectorError(
            "cost_estimation_failed",
            "暂时无法估算本次制作费用",
            status=503,
        ) from exc
    if isinstance(raw_cost, bool):
        raise GroupBuyDirectorError(
            "cost_estimation_invalid",
            "费用估算结果无效",
            status=500,
        )
    try:
        cost = Decimal(str(raw_cost))
    except (InvalidOperation, ValueError) as exc:
        raise GroupBuyDirectorError(
            "cost_estimation_invalid",
            "费用估算结果无效",
            status=500,
        ) from exc
    if not cost.is_finite() or cost < 0:
        raise GroupBuyDirectorError(
            "cost_estimation_invalid",
            "费用估算结果无效",
            status=500,
        )
    cost = cost.quantize(Decimal("0.0001")).normalize()
    return int(cost) if cost == cost.to_integral() else float(cost)


def _finalize_plan(plan_structure, *, cost_fn):
    result = _snapshot(plan_structure)
    result["estimated_coin_cost"] = _estimate_cost(result, cost_fn)
    result["plan_hash"] = _canonical_digest(result)
    return result


def build_deterministic_execution_plan(*, script_draft, locked_context, cost_fn):
    """Build the offline-safe plan using speech length and sentence boundaries.

    ``cost_fn`` receives a detached, validated plan mapping without
    ``estimated_coin_cost`` or ``plan_hash`` and must return a non-negative
    number.
    """

    structure = _deterministic_plan_structure(
        script_draft=script_draft,
        locked_context=locked_context,
    )
    structure = _normalize_plan_structure(structure, script_draft=script_draft)
    return _finalize_plan(structure, cost_fn=cost_fn)


def create_execution_plan(
    *,
    script_draft,
    locked_context,
    cost_fn,
    ai_planner=None,
    instruction="",
):
    """Return an AI plan or a deterministic fallback plus planner metadata."""

    locked_context = _normalize_locked_context(locked_context)
    deterministic = _deterministic_plan_structure(
        script_draft=script_draft,
        locked_context=locked_context,
    )
    selected = deterministic
    planner_source = "deterministic"
    planner_warning = None
    if ai_planner is not None:
        if not callable(ai_planner):
            raise GroupBuyDirectorError(
                "ai_planner_invalid",
                "AI 导演规划器不可用",
                status=500,
            )
        confirmed_script = _normalize_script_draft(script_draft)
        payload = {
            "schema_version": DIRECTOR_SCHEMA_VERSION,
            "action": "director_plan",
            "instruction": _text(instruction, limit=500),
            "script_draft": _snapshot(script_draft),
            "locked_context": _snapshot(locked_context),
            "constraints": {
                "total_duration_seconds": confirmed_script["target_duration"],
                "segment_count": [1, MAX_SEGMENT_COUNT],
                "segment_duration_seconds": [
                    MIN_SEGMENT_DURATION_SECONDS,
                    MAX_SEGMENT_DURATION_SECONDS,
                ],
                "creative_timeline_policy": "immutable_overlap_compilation",
                "segment_boundary_policy": "never_inside_dialogue_interval",
            },
            "deterministic_plan": _snapshot(deterministic),
        }
        try:
            generated = ai_planner(payload)
            candidate = (
                generated.get("execution_plan")
                if isinstance(generated, dict)
                and isinstance(generated.get("execution_plan"), dict)
                else generated
            )
            selected = _normalize_plan_structure(
                candidate,
                script_draft=script_draft,
            )
            planner_source = "ai"
        except GroupBuyDirectorError as exc:
            planner_warning = f"ai_plan_rejected:{exc.code}"
        except Exception:
            planner_warning = "ai_planner_failed"
    normalized = _normalize_plan_structure(selected, script_draft=script_draft)
    return {
        "execution_plan": _finalize_plan(normalized, cost_fn=cost_fn),
        "planner_source": planner_source,
        "planner_warning": planner_warning,
    }


def validate_execution_plan(execution_plan, *, script_draft, cost_fn):
    """Hard-validate a persisted plan, including system cost and hash."""

    structure = _normalize_plan_structure(
        execution_plan,
        script_draft=script_draft,
    )
    expected = _finalize_plan(structure, cost_fn=cost_fn)
    if execution_plan.get("estimated_coin_cost") != expected["estimated_coin_cost"]:
        raise GroupBuyDirectorError(
            "estimated_cost_conflict",
            "制作费用估算已变化，请重新确认方案",
        )
    if execution_plan.get("plan_hash") != expected["plan_hash"]:
        raise GroupBuyDirectorError(
            "plan_hash_conflict",
            "AI 导演方案内容已变化，请刷新后重试",
        )
    return expected


class GroupBuyDirectorService:
    """Small persisted aggregate for create/replan/confirm lifecycle."""

    def __init__(
        self,
        *,
        plans=None,
        cost_fn,
        ai_planner=None,
        persist=None,
        lock=None,
        now_fn=None,
    ):
        self.plans = plans if plans is not None else []
        self.cost_fn = cost_fn
        self.ai_planner = ai_planner
        self.persist = persist
        self.lock = lock or threading.RLock()
        self.now_fn = now_fn or _timestamp

    def _now(self):
        return str(self.now_fn())

    def _state(self):
        return {"plans": _snapshot(self.plans)}

    def _restore(self, state):
        self.plans[:] = _snapshot(state["plans"])

    def _commit(self, previous):
        if not self.persist:
            return
        try:
            self.persist(self._state())
        except Exception as exc:
            self._restore(previous)
            raise GroupBuyDirectorError(
                "persistence_failed",
                "AI 导演方案保存失败，请重试",
                status=500,
                details={"reason": str(exc)[:160]},
            ) from exc

    @staticmethod
    def _next_id(rows):
        return max(
            (int(row.get("id") or 0) for row in rows if isinstance(row, dict)),
            default=0,
        ) + 1

    @staticmethod
    def _public(record):
        result = _snapshot(record)
        for field in (
            "operations",
            "script_draft_snapshot",
            "locked_context_snapshot",
            "production_preparation",
            "production_quote_operations",
        ):
            result.pop(field, None)
        return result

    def _response(self, record, *, replay=False, already_exists=False, already_confirmed=False):
        return {
            "director_plan": self._public(record),
            "execution_plan": _snapshot(record["execution_plan"]),
            "idempotent_replay": bool(replay),
            "already_exists": bool(already_exists),
            "already_confirmed": bool(already_confirmed),
        }

    def _record(self, plan_id, user_id):
        plan_id = _strict_positive_int(
            plan_id,
            code="director_plan_id_invalid",
            message="AI 导演方案标识无效",
        )
        user_id = _strict_positive_int(
            user_id,
            code="user_id_invalid",
            message="账号标识无效",
        )
        record = next(
            (
                row
                for row in self.plans
                if int(row.get("id") or 0) == plan_id
                and int(row.get("user_id") or 0) == user_id
            ),
            None,
        )
        if not record:
            raise GroupBuyDirectorError(
                "director_plan_not_found",
                "AI 导演方案不存在或不属于当前账号",
                status=404,
            )
        return record

    def _operation(self, user_id, request_id):
        for record in self.plans:
            if int(record.get("user_id") or 0) != user_id:
                continue
            for operation in record.get("operations") or []:
                if operation.get("request_id") == request_id:
                    return record, operation
        return None, None

    def _replay(self, user_id, request_id, action, plan_id=None):
        owner, operation = self._operation(user_id, request_id)
        if not operation:
            return None
        if operation.get("action") != action or (
            plan_id is not None and int(owner.get("id") or 0) != int(plan_id or 0)
        ):
            raise GroupBuyDirectorError(
                "idempotency_conflict",
                "request_id 已用于另一项导演操作",
            )
        response = _snapshot(operation.get("response") or {})
        response["idempotent_replay"] = True
        return response

    @staticmethod
    def _check_editable(record):
        if record.get("status") == "confirmed":
            raise GroupBuyDirectorError(
                "director_plan_already_confirmed",
                "AI 导演方案已确认，不能再重新规划",
            )
        if record.get("status") != "draft":
            raise GroupBuyDirectorError(
                "director_plan_state_conflict",
                "AI 导演方案当前不可修改",
            )

    @staticmethod
    def _check_cas(record, *, expected_version, expected_plan_hash):
        if isinstance(expected_version, bool):
            raise GroupBuyDirectorError(
                "director_plan_version_required",
                "请携带当前导演方案版本",
                status=400,
            )
        try:
            version = int(expected_version)
        except (TypeError, ValueError) as exc:
            raise GroupBuyDirectorError(
                "director_plan_version_required",
                "请携带当前导演方案版本",
                status=400,
            ) from exc
        if version != int(record.get("version") or 0):
            raise GroupBuyDirectorError(
                "director_plan_version_conflict",
                "AI 导演方案已在其他页面更新，请刷新后重试",
                details={"current_version": record.get("version")},
            )
        if _text(expected_plan_hash, limit=64) != record["execution_plan"].get(
            "plan_hash"
        ):
            raise GroupBuyDirectorError(
                "plan_hash_conflict",
                "AI 导演方案内容已变化，请刷新后重试",
            )

    def create_plan(self, *, user_id, request_id, handoff, instruction=""):
        request_id = _request_id(request_id)
        director_input = director_input_from_handoff(handoff, user_id=user_id)
        user_id = director_input["user_id"]
        with self.lock:
            replay = self._replay(user_id, request_id, "create_plan")
            if replay:
                return replay
            existing = next(
                (
                    row
                    for row in self.plans
                    if int(row.get("user_id") or 0) == user_id
                    and int(row.get("session_id") or 0) == director_input["session_id"]
                    and row.get("status") != "superseded"
                ),
                None,
            )
            if existing:
                if (
                    existing.get("script_hash") != director_input["script_hash"]
                    or existing.get("facts_digest") != director_input["facts_digest"]
                ):
                    raise GroupBuyDirectorError(
                        "director_input_conflict",
                        "该共创会话已绑定另一份导演输入",
                    )
                return self._response(existing, already_exists=True)

        planned = create_execution_plan(
            script_draft=director_input["script_draft"],
            locked_context=director_input["locked_context"],
            cost_fn=self.cost_fn,
            ai_planner=self.ai_planner,
            instruction=instruction,
        )
        with self.lock:
            replay = self._replay(user_id, request_id, "create_plan")
            if replay:
                return replay
            existing = next(
                (
                    row
                    for row in self.plans
                    if int(row.get("user_id") or 0) == user_id
                    and int(row.get("session_id") or 0) == director_input["session_id"]
                    and row.get("status") != "superseded"
                ),
                None,
            )
            if existing:
                return self._response(existing, already_exists=True)
            previous = self._state()
            stamp = self._now()
            record = {
                "id": self._next_id(self.plans),
                "schema_version": DIRECTOR_SCHEMA_VERSION,
                "domain": DIRECTOR_DOMAIN,
                "user_id": user_id,
                "session_id": director_input["session_id"],
                "confirmation_epoch": director_input[
                    "confirmation_epoch"
                ],
                "script_revision": director_input["script_revision"],
                "script_revision_id": director_input["script_revision_id"],
                "script_hash": director_input["script_hash"],
                "facts_digest": director_input["facts_digest"],
                "script_draft_snapshot": _snapshot(director_input["script_draft"]),
                "locked_context_snapshot": _snapshot(director_input["locked_context"]),
                "status": "draft",
                "version": 1,
                "execution_plan": _snapshot(planned["execution_plan"]),
                "planner_source": planned["planner_source"],
                "planner_warning": planned["planner_warning"],
                "last_instruction": _text(instruction, limit=500),
                "operations": [],
                "created_at": stamp,
                "updated_at": stamp,
                "confirmed_at": None,
            }
            self.plans.append(record)
            response = self._response(record)
            record["operations"].append({
                "request_id": request_id,
                "action": "create_plan",
                "response": _snapshot(response),
                "created_at": stamp,
            })
            self._commit(previous)
            return response

    def replan_plan(
        self,
        *,
        user_id,
        plan_id,
        request_id,
        expected_version,
        expected_plan_hash,
        instruction,
    ):
        request_id = _request_id(request_id)
        user_id = _strict_positive_int(
            user_id,
            code="user_id_invalid",
            message="账号标识无效",
        )
        instruction = _text(instruction, limit=500)
        if len(instruction) < 2:
            raise GroupBuyDirectorError(
                "replan_instruction_required",
                "请说明想如何调整导演方案",
                status=400,
            )
        with self.lock:
            replay = self._replay(
                user_id, request_id, "replan_plan", plan_id
            )
            if replay:
                return replay
            record = self._record(plan_id, user_id)
            self._check_editable(record)
            self._check_cas(
                record,
                expected_version=expected_version,
                expected_plan_hash=expected_plan_hash,
            )
            captured_version = record["version"]
            captured_hash = record["execution_plan"]["plan_hash"]
            script_draft = _snapshot(record["script_draft_snapshot"])
            locked_context = _snapshot(record["locked_context_snapshot"])

        planned = create_execution_plan(
            script_draft=script_draft,
            locked_context=locked_context,
            cost_fn=self.cost_fn,
            ai_planner=self.ai_planner,
            instruction=instruction,
        )
        with self.lock:
            replay = self._replay(
                user_id, request_id, "replan_plan", plan_id
            )
            if replay:
                return replay
            record = self._record(plan_id, user_id)
            self._check_editable(record)
            self._check_cas(
                record,
                expected_version=captured_version,
                expected_plan_hash=captured_hash,
            )
            previous = self._state()
            stamp = self._now()
            record["execution_plan"] = _snapshot(planned["execution_plan"])
            record["planner_source"] = planned["planner_source"]
            record["planner_warning"] = planned["planner_warning"]
            record["last_instruction"] = instruction
            record["version"] += 1
            record["updated_at"] = stamp
            response = self._response(record)
            record["operations"].append({
                "request_id": request_id,
                "action": "replan_plan",
                "response": _snapshot(response),
                "created_at": stamp,
            })
            self._commit(previous)
            return response

    def confirm_plan(
        self,
        *,
        user_id,
        plan_id,
        request_id,
        expected_version,
        expected_plan_hash,
    ):
        request_id = _request_id(request_id)
        user_id = _strict_positive_int(
            user_id,
            code="user_id_invalid",
            message="账号标识无效",
        )
        with self.lock:
            replay = self._replay(
                user_id, request_id, "confirm_plan", plan_id
            )
            if replay:
                return replay
            record = self._record(plan_id, user_id)
            if record.get("status") == "confirmed":
                return self._response(record, already_confirmed=True)
            self._check_editable(record)
            self._check_cas(
                record,
                expected_version=expected_version,
                expected_plan_hash=expected_plan_hash,
            )
            validate_execution_plan(
                record["execution_plan"],
                script_draft=record["script_draft_snapshot"],
                cost_fn=self.cost_fn,
            )
            previous = self._state()
            stamp = self._now()
            record["status"] = "confirmed"
            record["version"] += 1
            record["confirmed_at"] = stamp
            record["updated_at"] = stamp
            response = self._response(record)
            record["operations"].append({
                "request_id": request_id,
                "action": "confirm_plan",
                "response": _snapshot(response),
                "created_at": stamp,
            })
            self._commit(previous)
            return response

    def get_plan(self, *, user_id, plan_id):
        with self.lock:
            return self._response(self._record(plan_id, user_id))

    # Short names keep the domain API convenient without hiding the explicit
    # names used by HTTP adapters and logs.
    def create(self, **kwargs):
        return self.create_plan(**kwargs)

    def replan(self, **kwargs):
        return self.replan_plan(**kwargs)

    def confirm(self, **kwargs):
        return self.confirm_plan(**kwargs)
