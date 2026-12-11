"""Validation and public-state helpers for confirmed script import batches."""

from __future__ import annotations

import copy
import re

from services.script_reference_image_service import build_visual_reference_plan


MAX_SELECTED_SCRIPTS = 20
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,96}$")


class ScriptImportReviewError(ValueError):
    def __init__(self, message, *, details=None):
        super().__init__(message)
        self.details = list(details or [])


def _text(value, *, limit=10_000):
    if isinstance(value, (dict, list)):
        return ""
    return str(value or "").strip()[:limit]


def _string_list(value, *, limit=80, item_limit=1000):
    if not isinstance(value, list):
        return []
    result = []
    for raw in value[:limit]:
        item = _text(raw, limit=item_limit)
        if item and item not in result:
            result.append(item)
    return result


def _draft_id(value, fallback):
    value = _text(value, limit=96)
    return value if _ID_RE.fullmatch(value) else fallback


def _positive_id(value):
    try:
        parsed = int(value or 0)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _material_requirements(value):
    source = value if isinstance(value, dict) else {}
    return {
        "people": _string_list(source.get("people")),
        "scenes": _string_list(source.get("scenes")),
        "products": _string_list(source.get("products")),
        "reference_images": _string_list(source.get("reference_images")),
    }


def _uploaded_reference_images(value):
    if not isinstance(value, list):
        return []
    result = []
    for index, raw in enumerate(value[:12], 1):
        if isinstance(raw, str):
            raw = {"data_url": raw}
        if not isinstance(raw, dict):
            continue
        data_url = _text(
            raw.get("data_url", raw.get("image_data")),
            limit=12 * 1024 * 1024,
        )
        if not data_url.startswith("data:image/"):
            continue
        kind = _text(raw.get("kind"), limit=20).lower() or "scene"
        if kind not in ("person", "scene", "product"):
            kind = "scene"
        reference_role = (
            _text(raw.get("reference_role"), limit=60)
            if _text(raw.get("reference_role"), limit=60)
            in {"store_scene", "generated_story_frame", "project_detail"}
            else ""
        )
        # P0 reference inputs only carry real appearance anchors.  People are
        # generated from the confirmed script text; forwarding uploaded or
        # AI-generated faces is both unnecessary and rejected by the provider
        # in common cases.  Older review payloads are migrated by dropping the
        # obsolete person/story-frame entries before any preview or submit.
        if (
            kind == "person"
            or reference_role == "generated_story_frame"
            or bool(raw.get("contains_generated_person"))
        ):
            continue
        result.append({
            "id": _draft_id(raw.get("id"), f"upload_{index}"),
            "name": _text(raw.get("name"), limit=120) or f"参考图片 {index}",
            "kind": kind,
            "data_url": data_url,
            "consent_checked": bool(raw.get("consent_checked")),
            "asset_origin": (
                "ai_generated"
                if _text(raw.get("asset_origin"), limit=40) == "ai_generated"
                else "merchant_upload"
            ),
            "reference_role": reference_role,
            "contains_generated_person": bool(
                raw.get("contains_generated_person")
            ),
            "generated_from_person_asset_id": _positive_id(
                raw.get("generated_from_person_asset_id")
            ),
            "generated_from_store_asset_id": _positive_id(
                raw.get("generated_from_store_asset_id")
            ),
            "prompt_summary": _text(raw.get("prompt_summary"), limit=300),
        })
    return result


def _uploaded_reference_audio(value):
    if not isinstance(value, dict):
        return None
    data_url = _text(
        value.get("data_url", value.get("audio_data")),
        limit=24 * 1024 * 1024,
    )
    if not data_url.startswith("data:audio/"):
        return None
    purpose = _text(value.get("purpose"), limit=32).lower() or "voice_style"
    if purpose not in ("voice_style", "music_mood", "rhythm"):
        purpose = "voice_style"
    try:
        size_bytes = max(0, int(value.get("size_bytes") or 0))
    except (TypeError, ValueError):
        size_bytes = 0
    return {
        "name": _text(value.get("name"), limit=160) or "参考音频",
        "mime_type": _text(value.get("mime_type"), limit=80),
        "data_url": data_url,
        "size_bytes": size_bytes,
        "purpose": purpose,
    }


def normalize_uploaded_reference_audio_draft(value):
    """Public wrapper used by the start endpoint for one shared batch clip."""
    return _uploaded_reference_audio(value)


def normalize_reviewed_store_groups(value):
    """Normalize the editable review payload without inventing any facts."""
    if not isinstance(value, list) or not value:
        raise ValueError("确认信息不能为空")
    groups = []
    seen_group_ids = set()
    seen_script_ids = set()
    for group_index, raw_group in enumerate(value[:20], 1):
        if not isinstance(raw_group, dict):
            raise ValueError("门店分组格式无效")
        group_id = _draft_id(
            raw_group.get("temp_id", raw_group.get("id")),
            f"store_{group_index}",
        )
        if group_id in seen_group_ids:
            raise ValueError("门店分组编号重复")
        seen_group_ids.add(group_id)
        nested_store = (
            raw_group.get("store")
            if isinstance(raw_group.get("store"), dict) else {}
        )
        name = _text(raw_group.get("name", nested_store.get("name")), limit=60)
        city = _text(raw_group.get("city", nested_store.get("city")), limit=30)
        industry = _text(
            raw_group.get("industry", nested_store.get("industry")),
            limit=60,
        )
        try:
            matched_store_id = int(
                raw_group.get("matched_store_id")
                or nested_store.get("matched_store_id")
                or 0
            ) or None
        except (TypeError, ValueError):
            matched_store_id = None

        facts = []
        raw_facts = raw_group.get("store_facts")
        if not isinstance(raw_facts, list):
            raw_facts = raw_group.get("information_items")
        for fact_index, raw_fact in enumerate(
            raw_facts if isinstance(raw_facts, list) else [], 1,
        ):
            if not isinstance(raw_fact, dict):
                continue
            label = _text(raw_fact.get("label"), limit=40)
            fact_value = _text(raw_fact.get("value"), limit=1000)
            if not label or not fact_value:
                continue
            facts.append({
                "id": _draft_id(raw_fact.get("id"), f"{group_id}_fact_{fact_index}"),
                "label": label,
                "value": fact_value,
                "category": _text(raw_fact.get("category"), limit=40) or "other",
                "source_text": _text(raw_fact.get("source_text"), limit=1000) or fact_value,
                "confirmed": True,
            })

        offers = []
        for offer_index, raw_offer in enumerate(
            raw_group.get("offers") if isinstance(raw_group.get("offers"), list) else [],
            1,
        ):
            if not isinstance(raw_offer, dict):
                continue
            components = []
            raw_components = raw_offer.get("components")
            if isinstance(raw_components, list):
                for component_index, raw_component in enumerate(raw_components[:8], 1):
                    if isinstance(raw_component, str):
                        raw_component = {"name": raw_component}
                    if not isinstance(raw_component, dict):
                        continue
                    component_name = _text(raw_component.get("name"), limit=120)
                    if not component_name:
                        continue
                    duration = _text(
                        raw_component.get("duration", raw_component.get("duration_text")),
                        limit=40,
                    )
                    components.append({
                        "component_id": f"component_{component_index}",
                        "name": component_name,
                        "duration_text": duration,
                        "source_text": _text(raw_component.get("source_text"), limit=240),
                    })
            offers.append({
                "temp_id": _draft_id(
                    raw_offer.get("temp_id", raw_offer.get("id")),
                    f"{group_id}_offer_{offer_index}",
                ),
                "name": _text(raw_offer.get("name"), limit=120),
                "price": _text(
                    raw_offer.get("price", raw_offer.get("deal_price")),
                    limit=60,
                ),
                "total_duration": _text(
                    raw_offer.get("total_duration", raw_offer.get("duration")),
                    limit=60,
                ),
                "components": components,
                "source_text": _text(raw_offer.get("source_text"), limit=2000),
                "needs_confirmation": _string_list(raw_offer.get("needs_confirmation")),
            })

        scripts = []
        for script_index, raw_script in enumerate(
            raw_group.get("scripts") if isinstance(raw_group.get("scripts"), list) else [],
            1,
        ):
            if not isinstance(raw_script, dict):
                continue
            script_id = _draft_id(
                raw_script.get("temp_id", raw_script.get("id")),
                f"{group_id}_script_{script_index}",
            )
            if script_id in seen_script_ids:
                raise ValueError("脚本编号重复")
            seen_script_ids.add(script_id)
            raw_duration = raw_script.get(
                "declared_duration_seconds", raw_script.get("duration_seconds"),
            )
            try:
                declared_duration = float(raw_duration) if raw_duration not in (None, "") else None
                if declared_duration is not None and declared_duration.is_integer():
                    declared_duration = int(declared_duration)
            except (TypeError, ValueError):
                declared_duration = None
            material = _material_requirements(
                raw_script.get("material_requirements", raw_script.get("asset_requirements")),
            )
            uploads = _uploaded_reference_images(
                raw_script.get("uploaded_reference_images")
                or raw_script.get("reference_image_uploads")
                or []
            )
            # Backward-compatible UI payloads may place newly selected data URLs
            # in material_requirements.reference_images. Preserve requirement text
            # while extracting only actual image data as uploads.
            if not uploads:
                uploads = _uploaded_reference_images(material["reference_images"])
                material["reference_images"] = [
                    item for item in material["reference_images"]
                    if not item.startswith("data:image/")
                ]
            normalized_script = {
                "temp_id": script_id,
                "selected_offer_temp_id": _draft_id(
                    raw_script.get("selected_offer_temp_id"),
                    "",
                ),
                "title": _text(raw_script.get("title"), limit=160),
                "declared_duration_seconds": declared_duration,
                "style": _text(raw_script.get("style"), limit=500),
                "spoken_text": _text(
                    raw_script.get("spoken_text", raw_script.get("voiceover")),
                    limit=12_000,
                ),
                "ending_text": _text(
                    raw_script.get("ending_text", raw_script.get("ending_subtitle")),
                    limit=1000,
                ),
                "visual_requirements": _string_list(
                    raw_script.get("visual_requirements")
                    if isinstance(raw_script.get("visual_requirements"), list)
                    else [raw_script.get("visual_notes")],
                    item_limit=1000,
                ),
                "material_requirements": material,
                "uploaded_reference_images": uploads,
                "uploaded_reference_audio": _uploaded_reference_audio(
                    raw_script.get("uploaded_reference_audio")
                    or raw_script.get("reference_audio")
                ),
                "reference_person_asset_id": None,
                "reference_store_asset_id": _positive_id(
                    raw_script.get("reference_store_asset_id")
                ),
                "risk_warnings": _string_list(
                    raw_script.get("risk_warnings", raw_script.get("warnings")),
                ),
                "source_text": _text(raw_script.get("source_text"), limit=20_000),
            }
            normalized_script["visual_reference_plan"] = (
                build_visual_reference_plan(normalized_script)
            )
            scripts.append(normalized_script)

        groups.append({
            "temp_id": group_id,
            "name": name,
            "city": city,
            "industry": industry,
            "matched_store_id": matched_store_id,
            "store_facts": facts,
            "offers": offers,
            "scripts": scripts,
            "source_text": _text(raw_group.get("source_text"), limit=40_000),
        })
    return groups


def validate_selected_scripts(
    groups,
    selected_script_ids,
    *,
    shared_reference_audio=None,
):
    if not isinstance(selected_script_ids, list):
        raise ValueError("请选择要生成的脚本")
    selected = list(dict.fromkeys(
        _text(value, limit=96) for value in selected_script_ids
        if _text(value, limit=96)
    ))
    if not selected:
        raise ValueError("请至少选择一条信息完整的脚本")
    if len(selected) > MAX_SELECTED_SCRIPTS:
        raise ValueError(f"一次最多选择 {MAX_SELECTED_SCRIPTS} 条脚本")
    scripts = {
        script["temp_id"]: (group, script)
        for group in groups
        for script in group.get("scripts", [])
    }
    unknown = [script_id for script_id in selected if script_id not in scripts]
    if unknown:
        raise ValueError("选中的脚本已失效，请重新确认")
    errors = []
    multiple_videos = len(selected) > 1
    for script_id in selected:
        group, script = scripts[script_id]
        missing = []
        if not group.get("name"):
            missing.append("门店名称")
        if not group.get("city"):
            missing.append("所在城市")
        if not group.get("industry"):
            missing.append("行业")
        if not script.get("title"):
            missing.append("脚本标题")
        if not script.get("style"):
            missing.append("脚本风格")
        if not script.get("spoken_text"):
            missing.append("口播台词")
        uploads = script.get("uploaded_reference_images") or []
        material = script.get("material_requirements") or {}
        visual_plan = build_visual_reference_plan(script)
        offer_ids = {
            str(item.get("temp_id") or "")
            for item in group.get("offers") or []
            if isinstance(item, dict) and item.get("temp_id")
        }
        selected_offer_temp_id = str(
            script.get("selected_offer_temp_id") or ""
        )
        if offer_ids and selected_offer_temp_id not in offer_ids:
            missing.append("推广项目")
        has_real_store_upload = any(
            item.get("kind") == "scene"
            and item.get("asset_origin") != "ai_generated"
            and item.get("reference_role") != "generated_story_frame"
            for item in uploads
        )
        if (
            visual_plan.get("needs_reference_store")
            and not script.get("reference_store_asset_id")
            and not has_real_store_upload
        ):
            missing.append("门店场景参考图")
        if visual_plan.get("needs_reference_product") and not any(
            item.get("kind") == "product" for item in uploads
        ):
            missing.append("项目或产品参考图")
        if any(
            item.get("kind") == "person"
            and not item.get("consent_checked")
            for item in uploads
        ):
            missing.append("人物图片授权确认")
        if missing:
            errors.append({
                "script_id": script_id,
                "title": script.get("title") or "未命名脚本",
                "missing_fields": missing,
            })
    if errors:
        raise ScriptImportReviewError(
            "选中的脚本还有信息需要补充",
            details=errors,
        )
    return selected, scripts


def public_script_import_batch(batch):
    result = copy.deepcopy(batch)
    result.pop("user_id", None)
    result.pop("reference_image_generations", None)
    if isinstance(result.get("shared_reference_audio"), dict):
        result["shared_reference_audio"].pop("data_url", None)
    for group in result.get("store_groups", []):
        group.pop("source_text", None)
        for script in group.get("scripts", []):
            script.pop("source_text", None)
            for image in script.get("uploaded_reference_images", []):
                image.pop("data_url", None)
            if isinstance(script.get("uploaded_reference_audio"), dict):
                script["uploaded_reference_audio"].pop("data_url", None)
    for item in result.get("items", []):
        item.pop("candidate_snapshot", None)
        item.pop("asset_bindings_snapshot", None)
    return result
