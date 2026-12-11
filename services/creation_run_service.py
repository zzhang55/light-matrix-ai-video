"""Persisted orchestration primitives for V0.3 one-click creation runs.

This service never generates media and never charges a user.  The server
supplies the existing script, preview, plan, and Job callbacks; the run merely
holds their IDs and provides a recoverable coordinator.
"""

from __future__ import annotations

import json
import threading


RUNNING_STATUSES = {
    "created",
    "validating",
    "parsing_brief",
    "generating_scripts",
    "selecting_script",
    "resolving_assets",
    "planning_video",
    "submitting",
    "submitted",
    "generating_media",
    "editing",
    "validating_output",
}
WAITING_STATUSES = {
    "scripts_ready",
    "awaiting_script_edit",
    "awaiting_materials",
    "awaiting_confirmation",
}
ACTIVE_STATUSES = RUNNING_STATUSES | WAITING_STATUSES
TERMINAL_STATUSES = {"success", "failed", "cancelled"}
RECOVERABLE_SCRIPT_BATCH_STATUSES = {
    "queued",
    "generating",
    "validating",
    "awaiting_retry",
    "ready_fallback",
    "ready_ai",
}
SCRIPT_BATCH_FAILURE_CODES = {
    "script_batch_awaiting_retry",
    "script_batch_timeout",
    "script_fallback_rejected",
    "scripts_not_ready",
}

_RUNNING_LOCK = threading.Lock()
_RUNNING_IDS = set()
_DEFAULT_RUNTIME_SCOPE = object()


def active_creation_run_for(db, user_id, store_id=None):
    matches = [
        run for run in db.get("creation_runs", [])
        if run.get("user_id") == user_id
        and run.get("status") in ACTIVE_STATUSES
        and (store_id is None or run.get("store_id") == store_id)
    ]
    return max(matches, key=lambda item: int(item.get("id") or 0), default=None)


def recover_creation_runs_for_script_batches(db, now):
    """Repair runs written by the old all-or-nothing script coordinator.

    Older code marked a CreationRun failed when only some candidates needed a
    rewrite, even though its linked batch remained ``awaiting_retry`` and held
    the authorization.  Keep that original run and batch associated, but treat
    completed candidates as immediately selectable.  Rewriting a failed slot is
    an optional action and must not leave the run looking like active work.
    """
    changed = False
    batches = {
        item.get("id"): item
        for item in db.get("ad_idea_batches", [])
        if item.get("flow_type") == "local_campaign"
    }
    for run in db.get("creation_runs", []):
        batch = batches.get(run.get("script_batch_id"))
        if (
            not batch
            or batch.get("status") not in RECOVERABLE_SCRIPT_BATCH_STATUSES
            or (
                batch.get("status") == "ready_ai"
                and not batch.get("idea_record_id")
            )
            or run.get("job_id")
            or run.get("idea_record_id")
        ):
            continue
        error_code = str(run.get("error_code") or "")
        recover_failed = (
            run.get("status") == "failed"
            and (
                error_code in SCRIPT_BATCH_FAILURE_CODES
                or run.get("retryable_stage") == "generating_scripts"
            )
        )
        keep_waiting = (
            run.get("status") == "generating_scripts"
            and batch.get("status") in ("awaiting_retry", "ready_fallback")
        )
        if not recover_failed and not keep_waiting:
            continue
        stamp = now()
        ready_candidates = [
            candidate for candidate in batch.get("candidates", [])
            if candidate.get("status") == "ready_ai"
            and isinstance(candidate.get("result"), dict)
        ]
        has_selectable_script = bool(ready_candidates)
        next_status = (
            "scripts_ready" if has_selectable_script else "generating_scripts"
        )
        required_action = (
            {
                "type": "select_script",
                "recommended_script_index": max(
                    0,
                    int(ready_candidates[0].get("display_order") or 1) - 1,
                ),
                "message": (
                    f"已有 {len(ready_candidates)} 条脚本可以直接选择；"
                    "未完成的方向可按需重新生成"
                ),
            }
            if has_selectable_script
            else {
                "type": "retry_script_candidates",
                "batch_id": batch.get("id"),
                "message": "本批暂时没有可用脚本，可按需重新生成失败项",
            }
        )
        run_needs_update = (
            recover_failed
            or run.get("status") != next_status
            or any(
                (
                    run.get("error_code"),
                    run.get("error_message"),
                    run.get("retryable_stage"),
                    run.get("finished_at"),
                )
            )
            or run.get("required_action") != required_action
        )
        if run_needs_update:
            run.update(
                {
                    "status": next_status,
                    "stage_progress": {
                        "percent": 40 if has_selectable_script else 25,
                        "label": (
                            f"已有 {len(ready_candidates)} 条脚本可选择"
                            if has_selectable_script
                            else "本批脚本暂时未完成"
                        ),
                        "current_step": 3 if has_selectable_script else 2,
                        "total_steps": 7,
                    },
                    "error_code": None,
                    "error_message": None,
                    "retryable_stage": None,
                    "finished_at": None,
                    "required_action": required_action,
                    "updated_at": stamp,
                }
            )
            changed = True
        if batch.get("creation_run_id") != run.get("id"):
            batch["creation_run_id"] = run.get("id")
            batch["updated_at"] = stamp
            changed = True
    return changed


def public_creation_run(run, *, job=None, scripts=None):
    result = json.loads(json.dumps(run, ensure_ascii=False))
    result.pop("billing_authorization", None)
    result.pop("locked_facts_snapshot", None)
    result.pop("selected_script_snapshot", None)
    result.pop("selected_script_original_dialogue_segments", None)
    result.pop("selected_script_original_hash", None)
    result.pop("script_dialogue_segments", None)
    result.pop("template_spec_snapshot", None)
    result.pop("template_input_snapshot", None)
    result.pop("template_execution_snapshot", None)
    result.pop("template_input_sources", None)
    result.pop("internal_error", None)
    if scripts is not None:
        result["scripts"] = json.loads(json.dumps(scripts, ensure_ascii=False))
    if job is not None:
        safe_job = json.loads(json.dumps(job, ensure_ascii=False))
        result["job"] = safe_job
        if safe_job.get("result_video_url"):
            result["result_video_url"] = safe_job["result_video_url"]
    return result


def start_creation_run(run_id, *, advance, runtime_scope_key=None):
    """Run one server-owned coordinator at a time for a persisted run."""
    run_id = int(run_id)
    runtime_scope = (
        runtime_scope_key
        if runtime_scope_key is not None
        else _DEFAULT_RUNTIME_SCOPE
    )
    running_key = (id(runtime_scope), run_id)
    with _RUNNING_LOCK:
        if running_key in _RUNNING_IDS:
            return False
        _RUNNING_IDS.add(running_key)

    def runner():
        try:
            advance(run_id)
        finally:
            with _RUNNING_LOCK:
                _RUNNING_IDS.discard(running_key)

    threading.Thread(
        target=runner,
        daemon=True,
        name=f"creation-run-{run_id}",
    ).start()
    return True


def match_scene_assets(asset_plan, script_json, assets):
    """Backend counterpart of the former campaign-page scene matcher."""
    scenes = [
        asset for asset in assets
        if asset.get("kind") == "scene"
        and asset.get("status", "normal") == "normal"
    ]
    if not scenes:
        return None
    rows = (
        asset_plan.get("per_shot_requirements")
        or asset_plan.get("shots")
        or script_json.get("shots")
        or []
    )
    script_shots = script_json.get("shots") or []
    keywords = (
        "门头", "入口", "前台", "大厅", "走廊", "项目区", "服务区",
        "房间", "床", "仪器", "休息区", "包间", "卫生",
    )
    assignments = []
    for index, row in enumerate(rows):
        shot = script_shots[index] if index < len(script_shots) else {}
        shot_text = " ".join(str(value or "") for value in (
            row.get("reason"),
            row.get("scene_role"),
            shot.get("visual"),
            shot.get("scene_role"),
            shot.get("task_action"),
        ))
        best_index = index % len(scenes)
        best_score = -1
        for scene_index, scene in enumerate(scenes):
            scene_text = " ".join([
                str(scene.get("name") or ""),
                str(scene.get("description") or ""),
                str(scene.get("scene_role") or ""),
                " ".join(str(tag) for tag in (scene.get("tags") or [])),
            ])
            score = sum(
                1 for keyword in keywords
                if keyword in shot_text and keyword in scene_text
            )
            if str(shot.get("scene_role") or "") and (
                str(shot.get("scene_role")) == str(scene.get("scene_role") or "")
            ):
                score += 3
            if score > best_score:
                best_score = score
                best_index = scene_index
        assignments.append({
            "shot_order": int(
                row.get("shot_order")
                or row.get("order")
                or shot.get("order")
                or index + 1
            ),
            "scene_asset_id": scenes[best_index]["id"],
        })
    return {
        "confirmed": True,
        "person_strategy": "no_people",
        "person_asset_id": None,
        "scene_strategy": "store_reference",
        "scene_asset_id": assignments[0]["scene_asset_id"] if assignments else scenes[0]["id"],
        "shot_scene_assignments": assignments,
        "product_asset_id": None,
    }
