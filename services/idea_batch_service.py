"""Persisted orchestration for progressive ad-idea and script batches.

The service owns only runtime progress.  The caller supplies the existing
candidate generator and the single official ``ad_ideas`` persistence callback,
so this module never becomes a second content or billing pipeline.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed


ACTIVE_BATCH_STATUSES = {"queued", "generating", "validating", "awaiting_retry", "ready_fallback"}
RUNNING_BATCH_STATUSES = {"queued", "generating", "validating"}
TERMINAL_CANDIDATE_STATUSES = {
    "ready_ai",
    "ready_fallback",
    "failed",
    "ignored",
}
RETRYABLE_CANDIDATE_STATUSES = {"ready_fallback", "failed"}

_RUNNING_LOCK = threading.Lock()
_RUNNING_KEYS = set()


def _now_fallback():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _close_all_failed_batch(batch, db, stamp):
    """Release a batch that has no usable candidate and unblock a new group."""
    authorization = batch.get("billing_authorization") or {}
    batch.update(
        {
            "status": "failed",
            "billing_status": "released",
            "billing_authorization": {
                **authorization,
                "status": "released",
                "released_at": stamp,
            },
            "warning": "本次没有形成新方案，未扣费；可以重新生成一组",
            "completed_at": stamp,
            "updated_at": stamp,
        }
    )
    for state in db.get("idea_goal_states", []):
        if state.get("active_batch_id") == batch.get("id"):
            state["active_batch_id"] = None
            state["updated_at"] = stamp


def merchant_failure_message(category, raw_message=""):
    """Turn internal candidate failures into actionable merchant-facing copy."""
    category = str(category or "").strip()
    raw_message = str(raw_message or "").strip()
    fixed = {
        "timeout": "AI 回答超时了，请重写这一条",
        "rate_limited": "AI 服务现在比较忙，请重写这一条",
        "provider_unavailable": "AI 服务暂时不可用，请稍后重写这一条",
        "network_error": "当前网络无法连接 AI 服务，请检查网络后再试",
        "circuit_open": "AI 服务刚刚连续超时，请 1 分钟后再试",
        "server_interrupted": "生成被服务重启中断了，请重写这一条",
        "duplicate_candidate": "这条和已经完成的方向太相似，请重写这一条",
        "batch_validation": "这条脚本的结构不完整，请重写这一条",
        "fallback_rejected": "AI 没有完整写出这条脚本，请重写这一条",
    }
    if category in fixed:
        return fixed[category]
    component_mismatch_marker = "团购服务与时长不匹配："
    if component_mismatch_marker in raw_message:
        detail = raw_message.split(component_mismatch_marker, 1)[1].strip()
        if detail:
            return detail
    if "事实 ID" in raw_message or "事实ID" in raw_message:
        return "这条脚本没有正确使用本次门店资料，请重写这一条"
    if "未确认的经营事实" in raw_message or "锁定事实之外" in raw_message:
        return "这条脚本把服务项目、时长或价格写错了，请重写这一条"
    unbound_service = re.search(
        r"事实表没有完整提供的具体服务[“\"]([^”\"]+)[”\"]",
        raw_message,
    )
    if unbound_service:
        return (
            f"这条写入了门店资料里没有确认的服务"
            f"“{unbound_service.group(1)}”，请重写这一条"
        )
    unsafe_claim = re.search(
        r"疗效或绝对化表达[:：]([^；\n]+)",
        raw_message,
    )
    if unsafe_claim:
        term = unsafe_claim.group(1).split("、", 1)[0].strip()
        return (
            f"这条用了不适合广告的疗效词“{term}”，"
            "系统没有让它直接发布"
        )
    unsupported_visual = re.search(
        r"没有对应事实或素材证明的[“\"]([^”\"]+)[”\"]",
        raw_message,
    )
    if unsupported_visual:
        return (
            f"这条写入了现有资料或场景图不能证明的"
            f"“{unsupported_visual.group(1)}”，请重写这一条"
        )
    if "时长" in raw_message and (
        "交换" in raw_message or "不匹配" in raw_message or "组成" in raw_message
    ):
        return "这条脚本把服务项目和时长配错了，请重写这一条"
    if (
        "创意事件字段不完整" in raw_message
        or "创意事件字段过于空泛" in raw_message
    ):
        return "AI 没有写出一件具体会发生的事，请重写这一条"
    if "目标人群只能描述顾客阶段或决策状态" in raw_message:
        return "这条把服务项目写进了目标人群，请重写这一条"
    if "台词缺少可执行的情绪变化" in raw_message:
        return "这条只有平铺直叙的介绍，没有人物情绪变化，请重写这一条"
    if "必须使用" in raw_message and "段台词承载刺激与回应" in raw_message:
        return "这条没有形成完整的“刺激—回应”互动，请重写这一条"
    if "15秒口播需控制在" in raw_message:
        count = ""
        marker = "当前为"
        if marker in raw_message:
            count = raw_message.split(marker, 1)[1].split("个", 1)[0].strip()
        detail = f"（当前约 {count} 个字）" if count.isdigit() else ""
        return f"这条口播太短或太长{detail}，15 秒内说不自然，请重写这一条"
    if "30 秒口播请控制在" in raw_message:
        count_match = re.search(r"当前约\s*(\d+)\s*个字", raw_message)
        count = count_match.group(1) if count_match else ""
        detail = f"（当前约 {count} 个字）" if count else ""
        return f"这条口播长度不太自然{detail}，请重写这一条"
    if "素材选择前需生成" in raw_message and "粗粒度叙事节拍" in raw_message:
        return "这条没有拆出足够的动态画面变化，请重写这一条"
    if "粗节拍缺少刺激、反应、项目价值或收口" in raw_message:
        return "这条缺少刺激、回应、项目价值或结尾中的一环，请重写这一条"
    if "第一拍必须是具体刺激" in raw_message:
        return "这条开头没有立即发生刺激，容易变成普通介绍，请重写这一条"
    if "最后一拍必须承载锁定 CTA" in raw_message:
        return "这条结尾没有把邀请动作真正说出来，请重写这一条"
    if "静止补时" in raw_message:
        return "这条用静止画面凑满 15 秒，画面张力不够，请重写这一条"
    if "第一句不能用" in raw_message and "必须先发生刺激" in raw_message:
        return "这条第一句先介绍了门店，没有先发生互动，请重写这一条"
    if (
        "空泛寒暄" in raw_message
        or "结尾需要完成" in raw_message
        or "结尾任务不能使用" in raw_message
    ):
        return "这条结尾没有明确告诉顾客下一步做什么，请重写这一条"
    if "项目价值节拍必须由锁定台词承载" in raw_message:
        return "这条只在画面设想里提到项目，人物没有真正说清项目价值，请重写这一条"
    if "当次项目价值必须实际出现在" in raw_message:
        return "这条没有把本次团购内容真正说进台词，请重写这一条"
    if "脚本没有让当次项目价值进入事件" in raw_message:
        return "这条创意和本次团购没有发生关系，请重写这一条"
    if "未确认平台动作" in raw_message:
        return "这条用了门店尚未确认的平台下单方式，请重写这一条"
    if "当前素材库没有" in raw_message and "不能声明为必选" in raw_message:
        return "这条要求了素材库里没有的必选素材，请重写这一条"
    if "校验" in raw_message or "格式" in raw_message or "结构" in raw_message:
        return "这条脚本的内容结构没有写完整，请重写这一条"
    return "这条脚本没有通过内容检查，请重写这一条"


def public_batch(batch, idea_record=None):
    """Return a safe detached batch shape for polling clients."""
    result = json.loads(json.dumps(batch, ensure_ascii=False))
    result.pop("billing_authorization", None)
    result.pop("locked_scope", None)
    allow_candidate_retry = result.get("status") in ("awaiting_retry", "ready_fallback")
    candidates = result.get("candidates") if isinstance(result.get("candidates"), list) else []
    for candidate in candidates:
        if not allow_candidate_retry:
            candidate["retryable"] = False
        raw_message = candidate.get("failure_message")
        if raw_message:
            category = candidate.get("failure_category")
            candidate["failure_message"] = merchant_failure_message(
                category,
                raw_message,
            )
            candidate["failure_summary"] = candidate["failure_message"]
    result["candidate_count"] = len(candidates)
    result["completed_count"] = sum(
        1 for item in candidates if item.get("status") in TERMINAL_CANDIDATE_STATUSES
    )
    result["ready_count"] = sum(
        1 for item in candidates if item.get("status") in ("ready_ai", "ready_fallback")
    )
    if idea_record is not None:
        result["idea_record"] = json.loads(json.dumps(idea_record, ensure_ascii=False))
    return result


def active_batch_for(db, user_id, *, store_id=None, scope_key=None, base_scope_key=None):
    """Return the newest active batch, optionally narrowed to one idea scope."""
    matches = [
        item
        for item in db.get("ad_idea_batches", [])
        if item.get("user_id") == user_id
        and item.get("status") in ACTIVE_BATCH_STATUSES
        and not item.get("idea_record_id")
        and (store_id is None or item.get("store_id") == store_id)
        and (scope_key is None or item.get("scope_key") == scope_key)
        and (base_scope_key is None or item.get("base_scope_key") == base_scope_key)
    ]
    return max(matches, key=lambda item: int(item.get("id") or 0), default=None)


def batch_for_request(db, user_id, store_id, request_id):
    request_id = str(request_id or "").strip()
    if not request_id:
        return None
    return next(
        (
            item
            for item in db.get("ad_idea_batches", [])
            if item.get("user_id") == user_id
            and item.get("store_id") == store_id
            and item.get("request_id") == request_id
        ),
        None,
    )


def mark_interrupted_batches(db, now=None):
    """Make process-local work recoverable after a server restart."""
    changed = False
    stamp = (now or _now_fallback)()
    for batch in db.get("ad_idea_batches", []):
        if batch.get("status") not in RUNNING_BATCH_STATUSES:
            continue
        for candidate in batch.get("candidates", []):
            if candidate.get("status") not in TERMINAL_CANDIDATE_STATUSES:
                candidate.update(
                    {
                        "status": "failed",
                        "failure_category": "server_interrupted",
                        "failure_message": "服务重启中断了本条生成，请重试此条",
                        "retryable": True,
                        "updated_at": stamp,
                    }
                )
        batch.update(
            {
                "status": "awaiting_retry",
                "warning": "上次生成被服务重启中断，可只重试未完成方案",
                "updated_at": stamp,
            }
        )
        changed = True
    for batch in db.get("ad_idea_batches", []):
        candidates = batch.get("candidates") if isinstance(batch.get("candidates"), list) else []
        if (
            batch.get("status") == "awaiting_retry"
            and not batch.get("idea_record_id")
            and candidates
            and all(candidate.get("status") == "failed" for candidate in candidates)
        ):
            _close_all_failed_batch(batch, db, stamp)
            changed = True
    return changed


def start_batch(
    batch_id,
    *,
    db,
    lock,
    persist,
    generate_candidate,
    finalize_batch,
    now,
    max_workers=2,
    runtime_scope_key=None,
):
    """Start all unfinished candidates and return immediately."""
    # A numeric batch ID is unique only inside one runtime/DB scope.
    scope_key = (
        runtime_scope_key
        if runtime_scope_key is not None
        else id(db)
    )
    key = ("batch", scope_key, int(batch_id))
    with _RUNNING_LOCK:
        if key in _RUNNING_KEYS:
            return False
        _RUNNING_KEYS.add(key)

    def coordinator():
        try:
            with lock:
                batch = next(
                    (item for item in db.get("ad_idea_batches", []) if item.get("id") == int(batch_id)),
                    None,
                )
                if not batch or batch.get("status") in (
                    "ready_ai",
                    "selected",
                    "failed",
                    "cancelled",
                ):
                    return
                pending_ids = [
                    item.get("candidate_id")
                    for item in batch.get("candidates", [])
                    if item.get("status") not in TERMINAL_CANDIDATE_STATUSES
                ]
                if not pending_ids:
                    _finish_batch(batch_id, db, lock, persist, finalize_batch, now)
                    return
                batch["status"] = "generating"
                batch["updated_at"] = now()
                for candidate in batch.get("candidates", []):
                    if candidate.get("candidate_id") in pending_ids:
                        candidate["status"] = "generating"
                        candidate["started_at"] = candidate.get("started_at") or now()
                        candidate["updated_at"] = now()
                persist(db)
            workers = max(1, min(5, int(max_workers or 2)))
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=f"idea-batch-{batch_id}") as pool:
                futures = {
                    pool.submit(
                        _run_candidate,
                        batch_id,
                        candidate_id,
                        db,
                        lock,
                        persist,
                        generate_candidate,
                        now,
                    ): candidate_id
                    for candidate_id in pending_ids
                }
                for future in as_completed(futures):
                    # Worker exceptions are converted to candidate state.  This
                    # final result call only ensures the executor observes them.
                    future.result()
            _finish_batch(batch_id, db, lock, persist, finalize_batch, now)
        finally:
            with _RUNNING_LOCK:
                _RUNNING_KEYS.discard(key)

    threading.Thread(target=coordinator, daemon=True, name=f"idea-batch-{batch_id}").start()
    return True


def retry_candidate(
    batch_id,
    candidate_id,
    *,
    db,
    lock,
    persist,
    generate_candidate,
    finalize_batch,
    now,
    runtime_scope_key=None,
):
    """Retry one failed/fallback candidate without touching completed AI work."""
    scope_key = (
        runtime_scope_key
        if runtime_scope_key is not None
        else id(db)
    )
    key = (
        "candidate",
        scope_key,
        int(batch_id),
        str(candidate_id),
    )
    with _RUNNING_LOCK:
        if key in _RUNNING_KEYS:
            return False
        _RUNNING_KEYS.add(key)
    with lock:
        batch = next(
            (item for item in db.get("ad_idea_batches", []) if item.get("id") == int(batch_id)),
            None,
        )
        candidate = next(
            (
                item
                for item in (batch or {}).get("candidates", [])
                if item.get("candidate_id") == str(candidate_id)
            ),
            None,
        )
        authorization_status = (batch or {}).get("billing_authorization", {}).get("status")
        if (
            not batch
            or batch.get("idea_record_id")
            or batch.get("status") not in ("awaiting_retry", "ready_fallback")
            or authorization_status in ("settled", "released")
            or not candidate
            or candidate.get("status") not in RETRYABLE_CANDIDATE_STATUSES
        ):
            with _RUNNING_LOCK:
                _RUNNING_KEYS.discard(key)
            return False
        candidate.update(
            {
                "status": "generating",
                "result": None,
                "result_source": None,
                "failure_category": None,
                "failure_message": None,
                "retryable": False,
                "started_at": now(),
                "completed_at": None,
                "updated_at": now(),
            }
        )
        batch.update({"status": "generating", "warning": None, "updated_at": now()})
        persist(db)

    def runner():
        try:
            _run_candidate(
                batch_id,
                str(candidate_id),
                db,
                lock,
                persist,
                generate_candidate,
                now,
            )
            _finish_batch(batch_id, db, lock, persist, finalize_batch, now)
        finally:
            with _RUNNING_LOCK:
                _RUNNING_KEYS.discard(key)

    threading.Thread(
        target=runner,
        daemon=True,
        name=f"idea-batch-{batch_id}-{candidate_id}",
    ).start()
    return True


def cancel_batch(batch_id, *, db, lock, persist, now, reason="用户重新生成整组脚本"):
    """Cancel one unfinished batch and release its unconsumed authorization."""
    with lock:
        batch = next(
            (
                item for item in db.get("ad_idea_batches", [])
                if item.get("id") == int(batch_id)
            ),
            None,
        )
        if not batch or batch.get("idea_record_id"):
            return False
        if batch.get("status") in ("cancelled", "failed"):
            return batch.get("status") == "cancelled"
        if batch.get("status") not in ACTIVE_BATCH_STATUSES:
            return False
        stamp = now()
        authorization = batch.get("billing_authorization") or {}
        for candidate in batch.get("candidates", []):
            if candidate.get("status") not in TERMINAL_CANDIDATE_STATUSES:
                candidate.update(
                    {
                        "status": "failed",
                        "failure_category": "cancelled",
                        "failure_message": "这组脚本已取消",
                        "retryable": False,
                        "completed_at": stamp,
                        "updated_at": stamp,
                    }
                )
            else:
                candidate["retryable"] = False
        batch.update(
            {
                "status": "cancelled",
                "billing_status": "released",
                "billing_authorization": {
                    **authorization,
                    "status": "released",
                    "released_at": stamp,
                },
                "warning": str(reason or "这组脚本已取消")[:220],
                "completed_at": stamp,
                "updated_at": stamp,
            }
        )
        for state in db.get("idea_goal_states", []):
            if state.get("active_batch_id") == batch.get("id"):
                state["active_batch_id"] = None
                state["updated_at"] = stamp
        persist(db)
    return True


def _run_candidate(batch_id, candidate_id, db, lock, persist, generate_candidate, now):
    started = time.monotonic()
    with lock:
        batch = next(
            (item for item in db.get("ad_idea_batches", []) if item.get("id") == int(batch_id)),
            None,
        )
        candidate = next(
            (
                item
                for item in (batch or {}).get("candidates", [])
                if item.get("candidate_id") == str(candidate_id)
            ),
            None,
        )
        if (
            not batch
            or not candidate
            or batch.get("status") in ("selected", "cancelled", "failed")
        ):
            return
        candidate["attempt_count"] = int(candidate.get("attempt_count") or 0) + 1
        candidate["updated_at"] = now()
        candidate_snapshot = json.loads(json.dumps(candidate, ensure_ascii=False))
        batch_snapshot = json.loads(json.dumps(batch, ensure_ascii=False))
    try:
        result = generate_candidate(batch_snapshot, candidate_snapshot)
        idea = result.get("idea")
        source = "fallback" if result.get("source") == "fallback" else "ai"
        diagnostic = result.get("diagnostic") if isinstance(result.get("diagnostic"), dict) else {}
        warning = str(result.get("warning") or "")[:300] or None
        with lock:
            live_batch = next(
                (item for item in db.get("ad_idea_batches", []) if item.get("id") == int(batch_id)),
                None,
            )
            live = next(
                (
                    item
                    for item in (live_batch or {}).get("candidates", [])
                    if item.get("candidate_id") == str(candidate_id)
                ),
                None,
            )
            if (
                not live
                or (live_batch or {}).get("status")
                in ("selected", "cancelled", "failed")
            ):
                return
            if live.get("display_order") is None:
                used_orders = [
                    int(item.get("display_order"))
                    for item in live_batch.get("candidates", [])
                    if item.get("display_order") is not None
                ]
                live["display_order"] = max(used_orders, default=0) + 1
            live.update(
                {
                    "status": "ready_fallback" if source == "fallback" else "ready_ai",
                    "result": idea,
                    "result_source": source,
                    "failure_category": diagnostic.get("error_category") if source == "fallback" else None,
                    "failure_message": warning if source == "fallback" else None,
                    "retryable": source == "fallback",
                    "elapsed_ms": int((time.monotonic() - started) * 1000),
                    "request_id": diagnostic.get("request_id", ""),
                    "provider_request_id": diagnostic.get("provider_request_id", ""),
                    "provider_attempt_count": int(diagnostic.get("attempt_count") or 0),
                    "input_tokens": int(diagnostic.get("input_tokens") or 0),
                    "output_tokens": int(diagnostic.get("output_tokens") or 0),
                    "total_tokens": int(diagnostic.get("total_tokens") or 0),
                    "completed_at": now(),
                    "updated_at": now(),
                }
            )
            live_batch["updated_at"] = now()
            persist(db)
    except Exception as exc:
        with lock:
            live_batch = next(
                (item for item in db.get("ad_idea_batches", []) if item.get("id") == int(batch_id)),
                None,
            )
            live = next(
                (
                    item
                    for item in (live_batch or {}).get("candidates", [])
                    if item.get("candidate_id") == str(candidate_id)
                ),
                None,
            )
            if (
                not live
                or (live_batch or {}).get("status")
                in ("selected", "cancelled", "failed")
            ):
                return
            live.update(
                {
                    "status": "failed",
                    "result": None,
                    "result_source": None,
                    "failure_category": getattr(exc, "category", None) or "candidate_error",
                    "failure_message": str(exc)[:220],
                    "retryable": True,
                    "elapsed_ms": int((time.monotonic() - started) * 1000),
                    "completed_at": now(),
                    "updated_at": now(),
                }
            )
            live_batch["updated_at"] = now()
            persist(db)


def _finish_batch(batch_id, db, lock, persist, finalize_batch, now):
    with lock:
        batch = next(
            (item for item in db.get("ad_idea_batches", []) if item.get("id") == int(batch_id)),
            None,
        )
        if not batch:
            return
        if batch.get("status") in ("selected", "cancelled", "failed"):
            return
        candidates = batch.get("candidates") if isinstance(batch.get("candidates"), list) else []
        if any(item.get("status") not in TERMINAL_CANDIDATE_STATUSES for item in candidates):
            return
        if any(item.get("status") == "failed" for item in candidates):
            if candidates and all(item.get("status") == "failed" for item in candidates):
                _close_all_failed_batch(batch, db, now())
                persist(db)
                return
            batch.update(
                {
                    "status": "awaiting_retry",
                    "warning": "有方案未完成，可只重试失败方案",
                    "updated_at": now(),
                }
            )
            persist(db)
            return
        if any(item.get("status") == "ready_fallback" for item in candidates):
            batch.update(
                {
                    "status": "ready_fallback",
                    "warning": "本组含本地备用草稿，可保留备用或重试对应方案",
                    "updated_at": now(),
                }
            )
            persist(db)
            return
        batch.update({"status": "validating", "warning": None, "updated_at": now()})
        persist(db)
    try:
        outcome = finalize_batch(int(batch_id), False)
    except Exception as exc:
        outcome = {
            "status": "failed",
            "billing_status": "released",
            "warning": "这组方案未能安全保存，本次没有扣费，请重新发起",
        }
    with lock:
        batch = next(
            (item for item in db.get("ad_idea_batches", []) if item.get("id") == int(batch_id)),
            None,
        )
        if not batch:
            return
        # Selection is a terminal batch decision.  A coordinator that started
        # before the merchant clicked must never overwrite it with the result
        # of the now-obsolete five-candidate finalizer.
        if batch.get("status") == "selected":
            return
        batch.update(
            {
                "status": outcome.get("status") or "ready_ai",
                "idea_record_id": outcome.get("idea_record_id"),
                "billing_status": outcome.get("billing_status", batch.get("billing_status")),
                "warning": outcome.get("warning"),
                "updated_at": now(),
            }
        )
        if batch.get("status") == "failed":
            authorization = batch.get("billing_authorization") or {}
            batch["billing_authorization"] = {
                **authorization,
                "status": "released",
                "released_at": now(),
            }
            batch["completed_at"] = now()
        if batch.get("status") == "ready_ai":
            batch["completed_at"] = now()
        persist(db)


def configured_batch_concurrency(provider_limit=2):
    try:
        requested = int(os.environ.get("IDEA_BATCH_MAX_CONCURRENCY", "5"))
    except ValueError:
        requested = 5
    return max(1, min(5, requested, max(1, int(provider_limit or 2))))
