"""Deterministic compiler for immutable template-gallery recipes.

The gallery recipe is an authoring contract, not a second video pipeline.  A
validated ``format_version=2`` recipe is rendered with merchant-confirmed text
and compiled into the existing local-life ``single_task`` script contract.
Concrete asset ids are deliberately absent: the existing asset-plan and
CreationRun resume flow binds them after the script has been selected.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import unicodedata
from collections.abc import Mapping
from pathlib import Path


class TemplateRecipeError(ValueError):
    """Raised when a gallery recipe or its confirmed input is invalid."""


RECIPE_DIRECTORY = Path(__file__).with_name("template_recipes")
OFFICIAL_STORE_ATMOSPHERE_RECIPE = "store_atmosphere_offer_v1.json"
OFFICIAL_STORE_ATMOSPHERE_TEMPLATE_ID = "store_atmosphere_offer"
OFFICIAL_STORE_ATMOSPHERE_VERSION_ID = "store_atmosphere_offer_v1"
OFFICIAL_STORE_ATMOSPHERE_SPEC_SHA256 = (
    "a0df219a2b849fcfc37e0ca75774694b6783de95cb89770cbba5caa001c4e397"
)

_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")
_PLACEHOLDER_RE = re.compile(
    r"{{\s*([A-Za-z][A-Za-z0-9_.-]{0,63})\s*}}"
)
_EXTERNAL_LOCATION_RE = re.compile(
    r"(?:https?://|file://|tos://|/Users/|[A-Za-z]:\\\\)",
    re.IGNORECASE,
)
_ALLOWED_SLOT_TYPES = {"text", "scene", "product", "person"}
_ALLOWED_VISIBILITY = {"voice_over", "off_screen", "on_screen"}
_ALLOWED_CONTENT_MODES = {"boss_talk", "ai_micro_story"}
_ALLOWED_PRESENTER_MODES = {"none", "platform", "own", "generated"}
_MUTABLE_EXTERNAL_KEYS = {
    "asset_id",
    "asset_ids",
    "evidence_asset_ids",
    "endpoint",
    "external_lookup",
    "external_url",
    "file_path",
    "local_path",
    "lookup",
    "offer_id",
    "remote_id",
    "resolver",
    "store_id",
    "url",
}
_ROUGH_STORYBOARD_STAGE = "pre_material_rough"


def _canonical_json(value):
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise TemplateRecipeError("模板数据必须是可持久化的 JSON") from exc


def snapshot_sha256(value):
    """Return the stable SHA-256 of one JSON-compatible snapshot."""

    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _json_snapshot(value):
    """Detach a JSON value from all caller-owned mutable objects."""

    return json.loads(_canonical_json(value))


def _text(value):
    return str(value or "").strip()


def _required_text(mapping, key, label):
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise TemplateRecipeError(f"{label}不能为空")
    return value.strip()


def _positive_int(value, label, maximum=None):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise TemplateRecipeError(f"{label}必须是正整数")
    if maximum is not None and value > maximum:
        raise TemplateRecipeError(f"{label}不能超过{maximum}")
    return value


def _finite_number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TemplateRecipeError(f"{label}必须是数字")
    result = float(value)
    if not math.isfinite(result):
        raise TemplateRecipeError(f"{label}必须是有限数字")
    return result


def _unique_id(value, label, seen):
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise TemplateRecipeError(f"{label}格式无效")
    if value in seen:
        raise TemplateRecipeError(f"{label}重复：{value}")
    seen.add(value)
    return value


def _list_of_ids(value, label):
    if not isinstance(value, list):
        raise TemplateRecipeError(f"{label}必须是数组")
    result = []
    seen = set()
    for raw in value:
        if not isinstance(raw, str) or not _ID_RE.fullmatch(raw):
            raise TemplateRecipeError(f"{label}包含无效 ID")
        if raw in seen:
            raise TemplateRecipeError(f"{label}不能包含重复 ID")
        seen.add(raw)
        result.append(raw)
    return result


def _walk_strings(value, path="$"):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _walk_strings(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk_strings(child, f"{path}[{index}]")
    elif isinstance(value, str):
        yield path, value


def _walk_mapping_items(value, path="$"):
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}"
            yield child_path, str(key), child
            yield from _walk_mapping_items(child, child_path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk_mapping_items(child, f"{path}[{index}]")


def _placeholder_ids(value):
    result = set()
    for path, text in _walk_strings(value):
        matches = list(_PLACEHOLDER_RE.finditer(text))
        remainder = _PLACEHOLDER_RE.sub("", text)
        if "{{" in remainder or "}}" in remainder:
            raise TemplateRecipeError(f"{path} 含有格式无效的占位符")
        result.update(match.group(1) for match in matches)
    return result


def _has_value(value):
    return value not in (None, "", [], {})


def _validate_published_self_contained(recipe):
    publication = recipe.get("publication")
    if not isinstance(publication, dict):
        raise TemplateRecipeError("发布版本必须声明 publication")
    if publication.get("immutable") is not True:
        raise TemplateRecipeError("发布版本必须声明 immutable=true")
    if publication.get("rights_status") != "project_owned_or_authorized":
        raise TemplateRecipeError(
            "发布版本 rights_status 必须为 project_owned_or_authorized"
        )
    dependencies = publication.get("external_dependencies")
    if not isinstance(dependencies, list) or dependencies:
        raise TemplateRecipeError("发布版本不能依赖外部可变数据")

    for path, key, value in _walk_mapping_items(recipe):
        normalized_key = key.strip().lower()
        if normalized_key == "external_dependencies":
            if value:
                raise TemplateRecipeError(
                    f"{path} 不能声明外部可变依赖"
                )
            continue
        if normalized_key in _MUTABLE_EXTERNAL_KEYS and _has_value(value):
            raise TemplateRecipeError(
                f"发布版本不能固化外部可变字段：{path}"
            )
    for path, text in _walk_strings(recipe):
        if _EXTERNAL_LOCATION_RE.search(text):
            raise TemplateRecipeError(
                f"发布版本不能引用外部地址或本地路径：{path}"
            )


def _validate_audio_policy(recipe):
    policy = recipe.get("audio_policy")
    if not isinstance(policy, dict):
        raise TemplateRecipeError("模板必须声明 audio_policy")
    expected = {
        "bgm_mode": "disabled",
        "voice_reference_mode": "not_consumed",
        "allow_user_audio_upload": False,
        "allow_voice_clone": False,
    }
    if set(policy) != set(expected):
        raise TemplateRecipeError("audio_policy 字段与 P0 合同不一致")
    for key, expected_value in expected.items():
        actual_value = policy.get(key)
        value_matches = (
            actual_value is expected_value
            if isinstance(expected_value, bool)
            else actual_value == expected_value
        )
        if not value_matches:
            if key == "allow_voice_clone":
                raise TemplateRecipeError("P0 模板不能承诺声音复刻")
            if key == "allow_user_audio_upload":
                raise TemplateRecipeError("P0 模板不能允许用户上传音频")
            raise TemplateRecipeError(
                f"P0 模板的 {key} 必须为 {expected_value}"
            )


def _validate_postprocess_policy(recipe):
    policy = recipe.get("postprocess_policy")
    if not isinstance(policy, dict):
        raise TemplateRecipeError("模板必须声明 postprocess_policy")
    expected_keys = {"subtitles", "text_overlays", "allow_structure_edit"}
    if set(policy) != expected_keys:
        raise TemplateRecipeError("postprocess_policy 字段与 P0 合同不一致")
    for key in expected_keys:
        if policy.get(key) is not False:
            raise TemplateRecipeError(
                f"P0 模板的 postprocess_policy.{key} 必须为 false"
            )


def _validate_safety_policy(recipe):
    policy = recipe.get("safety")
    if not isinstance(policy, dict):
        raise TemplateRecipeError("模板必须声明 safety")
    expected = {
        "requires_confirmed_facts": True,
        "allow_unverified_claims": False,
        "requires_owned_or_authorized_assets": True,
    }
    if set(policy) != set(expected):
        raise TemplateRecipeError("safety 字段与 P0 合同不一致")
    for key, expected_value in expected.items():
        if policy.get(key) is not expected_value:
            expected_text = "true" if expected_value else "false"
            raise TemplateRecipeError(
                f"P0 模板的 safety.{key} 必须为 {expected_text}"
            )


def validate_template_recipe(recipe):
    """Validate and return a detached ``format_version=2`` recipe snapshot."""

    if not isinstance(recipe, Mapping):
        raise TemplateRecipeError("模板配方必须是对象")
    recipe = _json_snapshot(dict(recipe))

    if "template_id" in recipe or "template_version_id" in recipe:
        raise TemplateRecipeError(
            "模板广场必须使用 gallery_template_id/version_id，"
            "不能复用 CreationRun.template_id"
        )
    gallery_template_id = _unique_id(
        recipe.get("gallery_template_id"),
        "gallery_template_id",
        set(),
    )
    gallery_template_version_id = _unique_id(
        recipe.get("gallery_template_version_id"),
        "gallery_template_version_id",
        set(),
    )
    if gallery_template_id == gallery_template_version_id:
        raise TemplateRecipeError("模板 ID 与模板版本 ID 必须独立")
    _positive_int(recipe.get("version_number"), "version_number")
    if recipe.get("format_version") != 2:
        raise TemplateRecipeError("模板 format_version 必须为2")
    if recipe.get("duration_seconds") != 15:
        raise TemplateRecipeError("模板必须固定为15秒")
    if recipe.get("aspect_ratio") != "9:16":
        raise TemplateRecipeError("模板画幅必须为9:16")
    if recipe.get("generation_mode") != "single_task":
        raise TemplateRecipeError("模板必须使用 single_task")
    if recipe.get("content_mode") not in _ALLOWED_CONTENT_MODES:
        raise TemplateRecipeError("模板 content_mode 无效")
    if recipe.get("presenter_mode") not in _ALLOWED_PRESENTER_MODES:
        raise TemplateRecipeError("模板 presenter_mode 无效")
    _required_text(recipe, "title", "模板标题")
    _required_text(recipe, "summary", "模板摘要")
    _required_text(recipe, "selection_guidance", "素材选择说明")
    risk_notes = recipe.get("risk_notes")
    if not isinstance(risk_notes, list) or not risk_notes:
        raise TemplateRecipeError("risk_notes 必须是非空数组")
    normalized_risk_notes = []
    for index, note in enumerate(risk_notes, 1):
        if not isinstance(note, str) or not note.strip():
            raise TemplateRecipeError(
                f"risk_notes 第{index}项必须是非空文本"
            )
        if note.strip() in normalized_risk_notes:
            raise TemplateRecipeError("risk_notes 不能包含重复内容")
        normalized_risk_notes.append(note.strip())

    version_status = recipe.get("version_status")
    if version_status not in {"draft", "validating", "published", "retired"}:
        raise TemplateRecipeError("模板版本状态无效")
    if version_status == "published":
        _validate_published_self_contained(recipe)
    _validate_audio_policy(recipe)
    _validate_postprocess_policy(recipe)
    _validate_safety_policy(recipe)

    slots = recipe.get("slots")
    if not isinstance(slots, list) or not slots:
        raise TemplateRecipeError("模板必须声明 slots")
    slot_ids = set()
    text_slot_ids = set()
    asset_slot_ids = set()
    asset_slots = {}
    for index, slot in enumerate(slots, 1):
        if not isinstance(slot, dict):
            raise TemplateRecipeError(f"第{index}个槽位格式无效")
        slot_id = _unique_id(
            slot.get("slot_id"), f"第{index}个 slot_id", slot_ids
        )
        slot_type = slot.get("slot_type")
        if slot_type not in _ALLOWED_SLOT_TYPES:
            raise TemplateRecipeError(
                "P0 槽位只支持 text/scene/product/person"
            )
        _required_text(slot, "label", f"槽位 {slot_id} 的 label")
        if not isinstance(slot.get("required"), bool):
            raise TemplateRecipeError(
                f"槽位 {slot_id} 必须明确 required"
            )
        if slot_type == "text":
            text_slot_ids.add(slot_id)
            if slot.get("source") != "confirmed_input":
                raise TemplateRecipeError(
                    f"文本槽位 {slot_id} 必须来自 confirmed_input"
                )
            _positive_int(
                slot.get("max_chars"),
                f"文本槽位 {slot_id} 的 max_chars",
                maximum=200,
            )
            if "default" in slot or "default_from" in slot:
                raise TemplateRecipeError(
                    f"文本槽位 {slot_id} 不能依赖动态默认值"
                )
        else:
            asset_slot_ids.add(slot_id)
            if slot.get("required") is not True:
                raise TemplateRecipeError(
                    f"P0 素材槽位 {slot_id} 必须 required=true"
                )
            _required_text(slot, "purpose", f"素材槽位 {slot_id} 的 purpose")
            _positive_int(
                slot.get("count"),
                f"素材槽位 {slot_id} 的 count",
                maximum=9,
            )
            asset_slots[slot_id] = slot

    presenter_mode = recipe["presenter_mode"]
    person_slot_ids = {
        slot["slot_id"]
        for slot in slots
        if slot["slot_type"] == "person"
    }
    if presenter_mode in {"none", "generated"} and person_slot_ids:
        raise TemplateRecipeError(
            f"presenter_mode={presenter_mode} 不得声明 person 槽位"
        )
    if presenter_mode in {"platform", "own"} and not person_slot_ids:
        raise TemplateRecipeError(
            f"presenter_mode={presenter_mode} 必须声明 person 槽位"
        )

    segments = recipe.get("dialogue_segments_template")
    if not isinstance(segments, list) or not segments:
        raise TemplateRecipeError("模板必须声明 dialogue_segments_template")
    segment_ids = set()
    has_on_screen_dialogue = False
    for index, segment in enumerate(segments, 1):
        if not isinstance(segment, dict):
            raise TemplateRecipeError(f"第{index}个台词段格式无效")
        segment_id = _unique_id(
            segment.get("segment_id"),
            f"第{index}个 segment_id",
            segment_ids,
        )
        if segment.get("visibility") not in _ALLOWED_VISIBILITY:
            raise TemplateRecipeError(f"台词段 {segment_id} visibility 无效")
        if segment.get("visibility") == "on_screen":
            has_on_screen_dialogue = True
        _required_text(segment, "speaker_role", f"台词段 {segment_id} 的角色")
        _required_text(segment, "exact_text", f"台词段 {segment_id} 的原文")
        _required_text(segment, "delivery", f"台词段 {segment_id} 的表达")
        hint = _finite_number(
            segment.get("start_at_hint"),
            f"台词段 {segment_id} 的 start_at_hint",
        )
        if hint < 0 or hint >= 15:
            raise TemplateRecipeError(
                f"台词段 {segment_id} 的 start_at_hint 超出15秒"
            )
    if presenter_mode == "none" and has_on_screen_dialogue:
        raise TemplateRecipeError(
            "presenter_mode=none 不得包含 on_screen 台词"
        )

    beats = recipe.get("visual_beats_template")
    if not isinstance(beats, list) or not 4 <= len(beats) <= 7:
        raise TemplateRecipeError("模板必须包含4至7个连续画面节拍")
    beat_ids = set()
    used_segments = set()
    used_assets = {slot_id: set() for slot_id in asset_slot_ids}
    previous_end = 0.0
    for index, beat in enumerate(beats, 1):
        if not isinstance(beat, dict):
            raise TemplateRecipeError(f"第{index}个画面节拍格式无效")
        beat_id = _unique_id(
            beat.get("beat_id"), f"第{index}个 beat_id", beat_ids
        )
        start = _finite_number(
            beat.get("start_seconds"), f"节拍 {beat_id} 的开始时间"
        )
        end = _finite_number(
            beat.get("end_seconds"), f"节拍 {beat_id} 的结束时间"
        )
        if abs(start - previous_end) > 1e-6 or end <= start:
            raise TemplateRecipeError("画面节拍必须从0秒开始并连续无重叠")
        if end > 15 + 1e-6:
            raise TemplateRecipeError("画面节拍不能超过15秒")
        previous_end = end
        for key, label in (
            ("purpose", "目的"),
            ("visual", "画面"),
            ("primary_action", "动作"),
            ("camera", "运镜"),
            ("sound_continuity", "声音连续性"),
        ):
            _required_text(beat, key, f"节拍 {beat_id} 的{label}")
        dialogue_refs = _list_of_ids(
            beat.get("dialogue_segment_ids"),
            f"节拍 {beat_id} 的 dialogue_segment_ids",
        )
        unknown_dialogue = set(dialogue_refs) - segment_ids
        if unknown_dialogue:
            raise TemplateRecipeError(
                f"节拍 {beat_id} 引用了未知台词段"
            )
        used_segments.update(dialogue_refs)
        asset_refs = _list_of_ids(
            beat.get("asset_requirement_ids"),
            f"节拍 {beat_id} 的 asset_requirement_ids",
        )
        if not asset_refs:
            raise TemplateRecipeError(f"节拍 {beat_id} 必须引用素材槽位")
        unknown_assets = set(asset_refs) - asset_slot_ids
        if unknown_assets:
            raise TemplateRecipeError(
                f"节拍 {beat_id} 引用了未知素材槽位"
            )
        for slot_id in asset_refs:
            used_assets[slot_id].add(beat_id)

    if abs(previous_end - 15.0) > 1e-6:
        raise TemplateRecipeError("画面节拍必须连续覆盖到15秒")
    if used_segments != segment_ids:
        raise TemplateRecipeError("每个台词段都必须被画面节拍引用")
    for slot_id, slot in asset_slots.items():
        declared = set(_list_of_ids(
            slot.get("used_by_visual_beats"),
            f"素材槽位 {slot_id} 的 used_by_visual_beats",
        ))
        if declared - beat_ids:
            raise TemplateRecipeError(
                f"素材槽位 {slot_id} 引用了未知画面节拍"
            )
        if declared != used_assets[slot_id]:
            raise TemplateRecipeError("素材槽位与画面节拍的引用不一致")

    cta_slot_id = recipe.get("cta_slot_id")
    if cta_slot_id not in text_slot_ids:
        raise TemplateRecipeError("cta_slot_id 必须引用已声明文本槽位")
    dialogue_placeholders = _placeholder_ids(segments)
    if cta_slot_id not in dialogue_placeholders:
        raise TemplateRecipeError(
            "cta_slot_id 对应占位符必须出现在锁定台词原文中"
        )

    placeholders = _placeholder_ids(recipe)
    undeclared = placeholders - text_slot_ids
    if undeclared:
        raise TemplateRecipeError(
            "模板使用了未声明的文本占位符："
            + ", ".join(sorted(undeclared))
        )
    unused = text_slot_ids - placeholders
    if unused:
        raise TemplateRecipeError(
            "模板声明了未使用的文本槽位：" + ", ".join(sorted(unused))
        )

    candidate = recipe.get("candidate_template")
    if not isinstance(candidate, dict):
        raise TemplateRecipeError("模板必须声明 candidate_template")
    for key in (
        "title",
        "direction_type",
        "direction_instruction",
        "core_selling_point",
        "why_this_works",
        "target_audience",
    ):
        _required_text(candidate, key, f"candidate_template.{key}")

    return recipe


def load_template_recipe(path=None):
    """Load and validate an official recipe or an explicit JSON file path."""

    if path is None:
        recipe_path = RECIPE_DIRECTORY / OFFICIAL_STORE_ATMOSPHERE_RECIPE
    else:
        recipe_path = Path(path)
        if not recipe_path.is_absolute() and recipe_path.parent == Path("."):
            name = recipe_path.name
            if not name.endswith(".json"):
                name += ".json"
            recipe_path = RECIPE_DIRECTORY / name
    try:
        payload = json.loads(recipe_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TemplateRecipeError("无法读取模板配方") from exc
    return validate_template_recipe(payload)


def load_official_template_version(
    gallery_template_id,
    gallery_template_version_id,
):
    """Resolve the only P0 published gallery version without DB fallback."""

    if (
        str(gallery_template_id or "").strip()
        != OFFICIAL_STORE_ATMOSPHERE_TEMPLATE_ID
        or str(gallery_template_version_id or "").strip()
        != OFFICIAL_STORE_ATMOSPHERE_VERSION_ID
    ):
        raise TemplateRecipeError("模板或模板版本不存在")
    recipe = load_template_recipe()
    if (
        recipe.get("gallery_template_id")
        != OFFICIAL_STORE_ATMOSPHERE_TEMPLATE_ID
        or recipe.get("gallery_template_version_id")
        != OFFICIAL_STORE_ATMOSPHERE_VERSION_ID
        or recipe.get("version_status") != "published"
        or snapshot_sha256(recipe)
        != OFFICIAL_STORE_ATMOSPHERE_SPEC_SHA256
    ):
        raise TemplateRecipeError("官方模板发布版本校验失败")
    return recipe


def public_template_gallery_card(recipe):
    """Return a strict merchant-safe card; never expose executable content."""

    recipe = validate_template_recipe(recipe)
    if recipe["version_status"] != "published":
        raise TemplateRecipeError("模板广场只能展示已发布版本")
    slots = []
    required_asset_count = 0
    for slot in recipe["slots"]:
        row = {
            "slot_id": slot["slot_id"],
            "slot_type": slot["slot_type"],
            "label": slot["label"],
            "required": slot["required"],
        }
        if slot["slot_type"] == "text":
            row["max_chars"] = slot["max_chars"]
        else:
            row["count"] = slot["count"]
            required_asset_count += int(slot["count"])
        slots.append(row)
    return {
        "gallery_template_id": recipe["gallery_template_id"],
        "gallery_template_version_id": recipe[
            "gallery_template_version_id"
        ],
        "version_number": recipe["version_number"],
        "status": "active",
        "title": recipe["title"],
        "summary": recipe["summary"],
        "duration_seconds": recipe["duration_seconds"],
        "aspect_ratio": recipe["aspect_ratio"],
        "mode": "scripts_first",
        "presenter_mode": recipe["presenter_mode"],
        "requires_explicit_offer": True,
        "slots": slots,
        "required_asset_count": required_asset_count,
        "capabilities": {
            "bgm": False,
            "user_audio_upload": False,
            "voice_reference_consumed": False,
            "voice_clone": False,
            "subtitles": False,
            "text_overlays": False,
            "structure_edit": False,
        },
        "spec_sha256": snapshot_sha256(recipe),
    }


def official_template_gallery():
    """Return the P0 gallery as safe, display-only records."""

    return [public_template_gallery_card(load_official_template_version(
        OFFICIAL_STORE_ATMOSPHERE_TEMPLATE_ID,
        OFFICIAL_STORE_ATMOSPHERE_VERSION_ID,
    ))]


def _first_nonempty_text(value):
    if not isinstance(value, list):
        return ""
    return next(
        (
            str(item or "").strip()
            for item in value
            if str(item or "").strip()
        ),
        "",
    )


def derive_store_atmosphere_offer_variables(
    locked_facts_snapshot,
    template_inputs=None,
):
    """Derive official recipe inputs only from frozen facts and confirmations."""

    if not isinstance(locked_facts_snapshot, Mapping):
        raise TemplateRecipeError("模板生成缺少锁定门店与团购事实")
    store = locked_facts_snapshot.get("store")
    offer = locked_facts_snapshot.get("offer")
    if not isinstance(store, dict) or not isinstance(offer, dict):
        raise TemplateRecipeError("模板生成缺少锁定门店与团购事实")
    try:
        offer_id = int(offer.get("id") or 0)
    except (TypeError, ValueError):
        offer_id = 0
    if offer_id <= 0:
        raise TemplateRecipeError("模板生成必须显式选择有效团购项目")

    if template_inputs is None:
        template_inputs = {}
    if not isinstance(template_inputs, Mapping):
        raise TemplateRecipeError("template_inputs 必须是对象")
    allowed_overrides = {
        "project_name",
        "project_selling_point",
        "cta_text",
    }
    unknown = set(template_inputs) - allowed_overrides
    if unknown:
        raise TemplateRecipeError(
            "template_inputs 包含未开放字段："
            + ", ".join(sorted(unknown))
        )
    normalized_overrides = {}
    for key, raw in template_inputs.items():
        if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
            raise TemplateRecipeError(f"已确认变量 {key} 必须是文本或数字")
        if isinstance(raw, float) and not math.isfinite(raw):
            raise TemplateRecipeError(f"已确认变量 {key} 必须是有限数字")
        normalized_overrides[key] = unicodedata.normalize(
            "NFC", str(raw)
        ).strip()

    selling_point = (
        normalized_overrides.get("project_selling_point")
        if "project_selling_point" in normalized_overrides
        else _first_nonempty_text(offer.get("selling_points"))
        or _first_nonempty_text(offer.get("benefits"))
    )
    cta_text = (
        normalized_overrides.get("cta_text")
        if "cta_text" in normalized_overrides
        else str(
            offer.get("default_cta") or store.get("default_cta") or ""
        ).strip()
    )
    project_name = (
        normalized_overrides.get("project_name")
        if "project_name" in normalized_overrides
        else str(offer.get("name") or "").strip()
    )
    if not project_name:
        raise TemplateRecipeError(
            "团购项目缺少已确认名称，请提交 template_inputs.project_name"
        )
    if not selling_point:
        raise TemplateRecipeError(
            "团购项目缺少已确认卖点，请提交 "
            "template_inputs.project_selling_point"
        )
    if not cta_text:
        raise TemplateRecipeError(
            "门店与团购缺少已确认行动引导，请提交 "
            "template_inputs.cta_text"
        )
    return {
        "confirmed_variables": {
            "store_name": str(store.get("name") or "").strip(),
            "city": str(store.get("city") or "").strip(),
            "project_name": project_name,
            "project_selling_point": selling_point,
            "cta_text": cta_text,
        },
        "variable_sources": {
            "store_name": "locked_store.name",
            "city": "locked_store.city",
            "project_name": (
                "template_inputs.merchant_confirmed"
                if "project_name" in normalized_overrides
                else "locked_offer.name"
            ),
            "project_selling_point": (
                "template_inputs.merchant_confirmed"
                if "project_selling_point" in normalized_overrides
                else "locked_offer.selling_points[0]"
                if _first_nonempty_text(offer.get("selling_points"))
                else "locked_offer.benefits[0]"
            ),
            "cta_text": (
                "template_inputs.merchant_confirmed"
                if "cta_text" in normalized_overrides
                else "locked_offer.default_cta"
                if str(offer.get("default_cta") or "").strip()
                else "locked_store.default_cta"
            ),
        },
    }


def _normalize_confirmed_variables(recipe, confirmed_variables):
    if not isinstance(confirmed_variables, Mapping):
        raise TemplateRecipeError("confirmed_variables 必须是对象")
    slots = {
        slot["slot_id"]: slot
        for slot in recipe["slots"]
        if slot["slot_type"] == "text"
    }
    unknown = set(confirmed_variables) - set(slots)
    if unknown:
        raise TemplateRecipeError(
            "提交了模板未声明的变量：" + ", ".join(sorted(unknown))
        )

    normalized = {}
    for slot_id, slot in slots.items():
        raw = confirmed_variables.get(slot_id)
        if raw is None:
            value = ""
        elif isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
            raise TemplateRecipeError(f"变量 {slot_id} 必须是文本或数字")
        else:
            if isinstance(raw, float) and not math.isfinite(raw):
                raise TemplateRecipeError(f"变量 {slot_id} 必须是有限数字")
            value = unicodedata.normalize("NFC", str(raw)).strip()
        if slot["required"] and not value:
            raise TemplateRecipeError(f"缺少必填变量：{slot_id}")
        if "{{" in value or "}}" in value:
            raise TemplateRecipeError(
                f"变量 {slot_id} 不能包含模板占位符"
            )
        if len(value) > slot["max_chars"]:
            raise TemplateRecipeError(
                f"变量 {slot_id} 超过最大{slot['max_chars']}字"
            )
        if any(ord(character) < 32 for character in value):
            raise TemplateRecipeError(f"变量 {slot_id} 不能包含控制字符")
        normalized[slot_id] = value
    return _json_snapshot(normalized)


def _render_tree(value, variables):
    if isinstance(value, dict):
        return {
            key: _render_tree(child, variables)
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [_render_tree(child, variables) for child in value]
    if not isinstance(value, str):
        return copy.deepcopy(value)

    def replace(match):
        slot_id = match.group(1)
        if slot_id not in variables:
            raise TemplateRecipeError(f"缺少占位符变量：{slot_id}")
        return variables[slot_id]

    return _PLACEHOLDER_RE.sub(replace, value)


def _assert_fully_rendered(value):
    for path, text in _walk_strings(value):
        if _PLACEHOLDER_RE.search(text) or "{{" in text or "}}" in text:
            raise TemplateRecipeError(f"编译结果仍含未解析变量：{path}")


def _compile_asset_requirements(resolved_recipe):
    requirements = []
    for slot in resolved_recipe["slots"]:
        if slot["slot_type"] == "text":
            continue
        requirements.append({
            "requirement_id": slot["slot_id"],
            "label": slot["label"],
            "purpose": slot["purpose"],
            "allowed_asset_kinds": [slot["slot_type"]],
            "count": slot["count"],
            "required": slot["required"],
            "used_by_visual_beats": list(
                slot["used_by_visual_beats"]
            ),
            "evidence_asset_ids": [],
        })
    return {
        "requirements": requirements,
        "selection_guidance": resolved_recipe["selection_guidance"],
    }


def _whole_video_shot(script, required_asset_kinds):
    visual_beats = script["visual_beats"]
    dialogue_segments = script["dialogue_segments"]
    has_on_screen_dialogue = any(
        segment.get("visibility") == "on_screen"
        for segment in dialogue_segments
    )
    presenter_mode = script.get("presenter_mode")
    if "person" in required_asset_kinds:
        person_reference_policy = "brand_staff"
        people_note = "仅使用已授权人物参考"
    elif presenter_mode == "generated":
        person_reference_policy = "generated_character"
        people_note = "只生成脚本明确需要的虚构人物，不绑定真人身份"
    else:
        person_reference_policy = "no_people"
        people_note = "不生成真人、虚构人物或人物局部"
    return {
        "order": 1,
        "duration": 15,
        "dialogue": script["full_dialogue"],
        "voice_role": " / ".join(dict.fromkeys(
            segment["speaker_role"] for segment in dialogue_segments
        )),
        "audio_delivery": (
            "mixed" if has_on_screen_dialogue else "voice_over"
        ),
        "visual": "；".join(beat["visual"] for beat in visual_beats),
        "character_action": "；".join(
            beat["primary_action"] for beat in visual_beats
        ),
        "opening_frame": visual_beats[0]["visual"],
        "task_action": "按15秒连续节拍完成门店氛围与项目卖点叙事",
        "camera_plan": "；".join(beat["camera"] for beat in visual_beats),
        "performance_note": (
            "锁定台词只说一次，不增删、不重复；"
            f"{people_note}；不添加字幕或背景音乐"
        ),
        "person_reference_policy": person_reference_policy,
        "timeline_beats": copy.deepcopy(visual_beats),
        "required_assets": list(required_asset_kinds),
        "reference_roles": list(required_asset_kinds),
        "source_policy": "generated_with_references",
        "storyboard_stage": _ROUGH_STORYBOARD_STAGE,
    }


def compile_template_recipe(recipe, confirmed_variables):
    """Compile one validated recipe into the existing ``single_task`` shape.

    The result intentionally exposes ``gallery_template_*`` references only.
    It never emits the overloaded ``CreationRun.template_id`` field.
    """

    spec_snapshot = validate_template_recipe(recipe)
    if spec_snapshot["version_status"] != "published":
        raise TemplateRecipeError("模板广场只能编译已发布的不可变版本")
    normalized_variables = _normalize_confirmed_variables(
        spec_snapshot, confirmed_variables
    )
    input_snapshot = {
        "confirmed_variables": normalized_variables,
    }
    spec_sha256 = snapshot_sha256(spec_snapshot)
    input_sha256 = snapshot_sha256(input_snapshot)
    resolved_recipe = _render_tree(spec_snapshot, normalized_variables)
    _assert_fully_rendered(resolved_recipe)

    dialogue_segments = _json_snapshot(
        resolved_recipe["dialogue_segments_template"]
    )
    visual_beats = _json_snapshot(
        resolved_recipe["visual_beats_template"]
    )
    full_dialogue = "".join(
        segment["exact_text"] for segment in dialogue_segments
    )
    asset_requirements = _compile_asset_requirements(resolved_recipe)
    required_asset_kinds = list(dict.fromkeys(
        requirement["allowed_asset_kinds"][0]
        for requirement in asset_requirements["requirements"]
    ))
    script_id = (
        f"{spec_snapshot['gallery_template_version_id']}_"
        f"{input_sha256[:12]}"
    )
    script_json = {
        "schema_version": 3,
        "script_id": script_id,
        "duration": 15,
        "duration_seconds": 15,
        "duration_target": 15,
        "generation_mode": "single_task",
        "content_mode": spec_snapshot["content_mode"],
        "creation_mode": "standard",
        "presenter_mode": spec_snapshot["presenter_mode"],
        "full_dialogue": full_dialogue,
        "script_text": full_dialogue,
        "dialogue_segments": dialogue_segments,
        "visual_beats": visual_beats,
        "visual_beats_stage": _ROUGH_STORYBOARD_STAGE,
        "asset_requirements": asset_requirements,
        "cta": normalized_variables[spec_snapshot["cta_slot_id"]],
        "fact_refs": ["template_confirmed_input"],
        "risk_notes": list(resolved_recipe.get("risk_notes") or []),
        "subtitle_cues": [],
        "bgm": {
            "track_id": None,
            "mood": "不使用 BGM，仅保留画外音与自然环境声",
        },
        "audio_policy": copy.deepcopy(resolved_recipe["audio_policy"]),
        "postprocess_policy": copy.deepcopy(
            resolved_recipe["postprocess_policy"]
        ),
        "safety": copy.deepcopy(resolved_recipe["safety"]),
        "postprocess": {
            "subtitles": False,
            "text_overlays": False,
            "caption_text": "",
            "cta": "",
            "subtitle_cues": [],
            "bgm_track_id": None,
            "music_mood": "",
        },
    }
    script_json["shots"] = [
        _whole_video_shot(script_json, required_asset_kinds)
    ]
    _assert_fully_rendered(script_json)

    # Keep this import local so loading recipe metadata remains lightweight and
    # the compiler validates against the exact contract used by production.
    from services.local_life_storyboard_service import (
        preflight_local_life_script,
    )

    try:
        preflight = preflight_local_life_script(script_json)
    except ValueError as exc:
        raise TemplateRecipeError(
            f"编译脚本未通过现有15秒预检：{exc}"
        ) from exc

    candidate = _render_tree(
        resolved_recipe["candidate_template"], normalized_variables
    )
    candidate.update({
        "candidate_id": script_id,
        "route_id": spec_snapshot["gallery_template_version_id"],
        "first_hook": dialogue_segments[0]["exact_text"],
        "duration_tier": 15,
        "generation_mode": "single_task",
        "content_mode": spec_snapshot["content_mode"],
        "presenter_mode": spec_snapshot["presenter_mode"],
        "creation_mode": "standard",
        "required_assets": required_asset_kinds,
        "script_json": _json_snapshot(script_json),
    })
    _assert_fully_rendered(candidate)

    gallery_template_ref = {
        "gallery_template_id": spec_snapshot["gallery_template_id"],
    }
    gallery_template_version_ref = {
        "gallery_template_id": spec_snapshot["gallery_template_id"],
        "gallery_template_version_id": spec_snapshot[
            "gallery_template_version_id"
        ],
        "version_number": spec_snapshot["version_number"],
        "format_version": 2,
        "spec_sha256": spec_sha256,
        "rights_status": spec_snapshot["publication"]["rights_status"],
    }
    execution_snapshot = {
        "source_type": "template_gallery",
        "gallery_template_ref": gallery_template_ref,
        "gallery_template_version_ref": gallery_template_version_ref,
        "template_spec_sha256": spec_sha256,
        "template_input_sha256": input_sha256,
        "candidate": candidate,
        "preflight": preflight,
    }
    execution_snapshot = _json_snapshot(execution_snapshot)
    execution_sha256 = snapshot_sha256(execution_snapshot)

    return {
        "source_type": "template_gallery",
        "gallery_template_ref": _json_snapshot(gallery_template_ref),
        "gallery_template_version_ref": _json_snapshot(
            gallery_template_version_ref
        ),
        "template_spec_snapshot": _json_snapshot(spec_snapshot),
        "template_input_snapshot": _json_snapshot(input_snapshot),
        "template_execution_snapshot": _json_snapshot(execution_snapshot),
        "template_spec_sha256": spec_sha256,
        "template_input_sha256": input_sha256,
        "template_execution_sha256": execution_sha256,
        "candidate": _json_snapshot(candidate),
        "script_json": _json_snapshot(script_json),
        "preflight": _json_snapshot(preflight),
    }


def compile_official_store_atmosphere_recipe(confirmed_variables):
    """Compile the bundled no-person store-atmosphere recipe."""

    return compile_template_recipe(
        load_template_recipe(), confirmed_variables
    )


# Compact aliases make the service convenient for future HTTP integration.
validate_recipe = validate_template_recipe
compile_recipe = compile_template_recipe
load_recipe = load_template_recipe
