#!/usr/bin/env python3
import base64
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
import hashlib
import json
import mimetypes
import os
import re
import secrets
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs, quote

from services.video_pipeline_service import (
    benchmark_analysis,
    build_video_plan,
    compose_shots,
    generate_video_cover,
    media_metadata,
    template_from_analysis,
)
from services.legacy_script_planner import generate_script_content
from services.ad_script_generator_service import (
    IDEA_CANDIDATE_ROUTES,
    MASSAGE_C_END_SCRIPT_PACK,
    assemble_ad_idea_candidates,
    campaign_script_routes,
    customize_ad_idea,
    generate_ad_idea_candidate,
    generate_ad_ideas,
    generate_ad_script,
    generate_campaign_script_candidate,
    massage_script_strategy_metadata,
)
from services.massage_script_service import (
    MASSAGE_SCRIPT_CANDIDATE_COUNT,
    select_massage_cta_routes,
    select_massage_visual_routes,
)
from services.creative_universe_service import (
    default_creative_card,
    generate_chat_turn,
    modules_by_ids,
    normalize_creation_mode,
    normalize_target_duration,
    query_creative_modules,
)
from services.text_model_client import (
    chat_json as text_chat_json,
    config as text_llm_config,
    diagnose as diagnose_text_model,
    last_call as last_text_llm_call,
)
from services.store_profile_service import (
    SCRIPT_PROFILE_MAX_OFFER_BRIEF,
    SCRIPT_PROFILE_MAX_OFFER_IDEA,
    SCRIPT_PROFILE_MAX_STORE_BRIEF,
    SCRIPT_PROFILE_RISKY_PHRASES,
    STORE_OFFER_LIST_FIELDS,
    STORE_OFFER_PLATFORMS,
    STORE_OFFER_STATUSES,
    STORE_OFFER_TEXT_FIELDS,
    STORE_PROFILE_LIST_FIELDS,
    STORE_PROFILE_TEXT_FIELDS,
    _first_match,
    _safe_offer_draft,
    location_only_store_brief,
    match_existing_store_identity,
    normalize_plain_text,
    normalize_store_identity,
    normalize_string_list,
    normalized_script_profile,
    normalized_store_offer,
    normalized_store_profile,
    organize_offer_draft as _organize_offer_draft,
)
from services.store_information_service import (
    normalize_store_information_items,
    organize_store_information,
)
from services.script_import_service import analyze_script_packet
from services.script_segment_rewrite_service import (
    ScriptSegmentRewriteError,
    rewrite_script_segment,
)
from services.script_full_rewrite_service import (
    ScriptFullRewriteError,
    collaborate_script_rewrite,
)
from services.script_import_batch_service import (
    ScriptImportReviewError,
    normalize_uploaded_reference_audio_draft,
    normalize_reviewed_store_groups,
    public_script_import_batch,
    validate_selected_scripts,
)
from services.script_reference_audio_service import normalize_reference_audio
from services.role_reference_service import (
    normalize_role_reference_drafts,
    role_specs_for_dialogue,
)
from services.script_reference_image_service import (
    ArkImageGenerationProvider,
    ScriptReferenceImageError,
    build_reference_image_prompt,
    build_visual_reference_plan,
)
from services.asset_delivery import (
    delivery_for_asset,
    delivery_for_asset_bindings,
    local_upload_path,
    reference_for_asset,
    remove_local_upload,
    validate_image_bytes,
)
from services.asset_storage_service import (
    AssetStorageError,
    AssetStorageService,
)
from services.voice_reference_delivery_service import (
    VoiceReferenceDeliveryError,
    deliver_voice_asset,
    deliver_voice_reference,
    selected_voice_reference,
)
from services.voice_asset_service import VoiceAssetError, VoiceAssetService
from services.tos_storage import TOSStorage, TOSStorageError
from services.provider_errors import sanitize_provider_error
from services.security import password_hash, verify_password, redact_prompt_fields as _redact_prompt_fields
from services.presenter import normalize_presenter_mode, presenter_mode_for
from services.asset_plan_service import (
    build_asset_plan,
    normalize_asset_bindings,
    normalize_material_selection,
    shot_reference_roles,
)
from services.seedance_prompt_service import (
    apply_presenter_mode_to_script,
    compile_local_life_seedance_video,
    compile_seedance20_ad,
    compile_seedance20_ad_by_shot,
)
from services.local_life_video_plan_service import (
    build_local_life_single_task_plan,
)
from services.local_life_storyboard_service import (
    StoryboardGenerationError,
    generate_local_life_storyboard,
    preflight_local_life_execution,
    preflight_local_life_script,
)
from services.billing_catalog import (
    BILLING_NAME,
    BILLING_MEMBERSHIPS,
    BILLING_COSTS,
    billing_config,
    package_by_id,
    membership_by_id,
    video_coin_cost_for_duration,
)
from services.static_files import resolve_static_file, cache_control
from services.idea_batch_service import (
    active_batch_for,
    batch_for_request,
    cancel_batch as cancel_idea_batch,
    configured_batch_concurrency,
    mark_interrupted_batches,
    merchant_failure_message,
    public_batch as public_idea_batch,
    retry_candidate as retry_idea_batch_candidate,
    start_batch as start_idea_batch,
)
from services.brief_parser import (
    BriefParseError,
    locked_facts_snapshot,
    parse_creation_brief,
)
from services.creation_run_service import (
    ACTIVE_STATUSES as CREATION_RUN_ACTIVE_STATUSES,
    RUNNING_STATUSES as CREATION_RUN_RUNNING_STATUSES,
    active_creation_run_for,
    match_scene_assets,
    public_creation_run,
    recover_creation_runs_for_script_batches,
    start_creation_run,
)
from services.creation_history_service import build_creation_history
from services.script_selection_service import (
    ScriptSelectionError,
    select_best_script,
)
from services.edit_plan_service import build_edit_plan
from services.creative_reference_service import (
    CreativeReferenceError,
    analyze_creative_reference,
)
from services.template_recipe_service import (
    OFFICIAL_STORE_ATMOSPHERE_TEMPLATE_ID,
    OFFICIAL_STORE_ATMOSPHERE_VERSION_ID,
    TemplateRecipeError,
    compile_template_recipe,
    derive_store_atmosphere_offer_variables,
    load_official_template_version,
    official_template_gallery,
)
from services.group_buy_workspace_service import (
    GroupBuyWorkspaceError,
    build_creation_run_preset_context,
    build_massage_quick_template_preset_context,
    confirm_group_buy_workspace,
    massage_quick_template_applicability,
    recognize_group_buy_workspace,
    validate_massage_quick_template_assets,
    validate_massage_quick_template_visual_semantics,
)
from services.group_buy_ai_organizer import organize_group_buy_inputs_with_ai
from services.group_buy_cocreate_ai import build_group_buy_cocreate_generator
from services.group_buy_cocreate_service import (
    GroupBuyCocreateError,
    GroupBuyCocreateService,
    deterministic_cocreate_generator,
    mark_interrupted_cocreate_chat_operations,
)
from services.group_buy_director_ai import build_group_buy_director_planner
from services.group_buy_director_service import (
    GroupBuyDirectorError,
    GroupBuyDirectorService,
)
from services.group_buy_material_arrangement_service import (
    apply_ai_material_arrangement,
    build_material_arrangement,
    material_arrangement_ai_payload,
)
from services.group_buy_material_arrangement_ai import (
    build_group_buy_material_arrangement_planner,
)

ROOT = Path(__file__).resolve().parent
VERSION_FILE = ROOT / "VERSION"
APP_VERSION = VERSION_FILE.read_text(encoding="utf-8").strip()
if not re.fullmatch(r"\d{4}\.\d{2}\.\d{2}\.\d+", APP_VERSION):
    raise RuntimeError("VERSION 文件格式无效，应为 YYYY.MM.DD.N")
PUBLIC = ROOT / "public"
DATA = Path(os.environ.get("APP_DATA_DIR", ROOT / "data"))
UPLOADS = DATA / "uploads"
SCRIPT_REFERENCE_AUDIO = DATA / "script-reference-audio"
SCRIPT_REFERENCE_IMAGES = DATA / "script-reference-images"
VIDEOS = DATA / "videos"
BENCHMARKS = DATA / "benchmarks"
BACKUPS = ROOT / "backups"
DB_FILE = Path(os.environ.get("APP_DB_FILE", DATA / "db.json"))
LOCK = threading.RLock()
SCRIPT_IMPORT_SYNC_LOCK = threading.RLock()
RUNTIME_SCOPE_TOKEN = object()
SESSIONS = {}
SENSITIVE_WORDS = ["保证治愈", "百分百有效", "永久根治", "无副作用", "药到病除", "医疗奇迹"]


def public_demo_mode_enabled():
    return os.environ.get("LIGHT_MATRIX_PUBLIC_DEMO", "0").strip().lower() in ("1", "true", "yes", "on")


PLATFORM_PEOPLE = [
    {
        "key": "volc-qd6pw",
        "name": "测试店长",
        "asset_id": "asset-20260311090825-qd6pw",
        "url": "/platform-assets/volc-qd6pw.png",
        "object_position": "50% 35%",
    },
    {
        "key": "volc-4b5dk",
        "name": "测试顾问",
        "asset_id": "asset-20260330160351-4b5dk",
        "url": "/platform-assets/volc-4b5dk.png",
        "object_position": "50% 36%",
    },
    {
        "key": "volc-pxhbk",
        "name": "测试店员",
        "asset_id": "asset-20260320094312-pxhbk",
        "url": "/platform-assets/volc-pxhbk.png",
        "object_position": "50% 35%",
    },
    {
        "key": "volc-6z5p9",
        "name": "测试主播",
        "asset_id": "asset-20260320093350-6z5p9",
        "url": "/platform-assets/volc-6z5p9.png",
        "object_position": "50% 34%",
    },
]

PORTRAIT_VERIFICATION_STATUSES = {
    "pending",
    "qr_ready",
    "submitted",
    "completed",
    "rejected",
}
PORTRAIT_VERIFICATION_TRANSITIONS = {
    "pending": {"pending", "qr_ready", "rejected"},
    "qr_ready": {"qr_ready", "submitted", "completed", "rejected"},
    "submitted": {"submitted", "completed", "rejected"},
    "completed": {"completed"},
    "rejected": {"rejected"},
}

PRESENTER_PROFILE_LIST_FIELDS = (
    "persona_keywords",
    "business_beliefs",
    "service_promises",
    "preferred_phrases",
    "forbidden_phrases",
)
PRESENTER_PROFILE_TEXT_FIELDS = (
    "display_name",
    "role_title",
    "speaking_tone",
    "voice_strategy",
)
STORE_SCENE_ROLES = {
    "storefront",
    "front_desk",
    "lounge",
    "service_room",
    "service_process",
    "equipment",
    "product",
    "other",
}


def organize_offer_draft(source_text):
    return _organize_offer_draft(source_text, chat_json=text_chat_json)


def configured_video_profile():
    if public_demo_mode_enabled():
        return {
            "id": "local-demo",
            "display_name": "公开演示本地成片",
            "enabled": True,
            "availability": "available",
            "provider": "local",
            "model": "local-demo-v1",
            "supported_ratios": ["9:16"],
            "duration_options": list(range(4, 16)),
            "max_reference_images": 0,
            "reference_roles": [],
            "supports_native_audio": False,
            "prompt_format": "demo_fixture",
            "poll_interval_seconds": 1,
            "timeout_seconds": 30,
            "resolution": "720p",
            "ratio": "9:16",
            "unit_price_720p": 0,
        }
    return {
        "id": "seedance-2.0",
        "display_name": "Seedance 2.0 成片",
        "enabled": True,
        "availability": "available",
        "provider": "seedance",
        "model": os.environ.get("SEEDANCE_VIDEO_MODEL", "doubao-seedance-2-0-260128"),
        "supported_ratios": ["9:16", "16:9"],
        "duration_options": list(range(4, 16)),
        "max_reference_images": 9,
        "reference_roles": ["person", "scene", "product"],
        "supports_native_audio": True,
        "prompt_format": "seedance_text_with_images",
        "poll_interval_seconds": 20,
        "timeout_seconds": 1200,
        "resolution": "720p",
        "ratio": "9:16",
        "unit_price_720p": None,
    }

def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def initial_password(env_name):
    """Return an operator-provided initial password without shipping a default."""
    configured = os.environ.get(env_name, "").strip()
    return configured or secrets.token_urlsafe(32)


def seed_db():
    if public_demo_mode_enabled():
        return seed_public_demo_db()
    return {
        "users": [
            {"id": 1, "account": "admin", "password_hash": password_hash(initial_password("LIGHT_MATRIX_ADMIN_PASSWORD")), "role": "admin", "quota_total": 999, "quota_used": 0, "coin_balance": 999999, "enabled": True, "created_at": now()},
            {"id": 2, "account": os.environ.get("LIGHT_MATRIX_MERCHANT_ACCOUNT", "merchant").strip() or "merchant", "password_hash": password_hash(initial_password("LIGHT_MATRIX_MERCHANT_PASSWORD")), "role": "merchant", "quota_total": 10, "quota_used": 2, "coin_balance": 22000, "membership": {"plan_id": "growth", "plan_name": "增长版", "monthly_points": 22000, "started_at": now(), "expires_at": None}, "enabled": True, "created_at": now()},
            {"id": 3, "account": "debug", "password_hash": password_hash(initial_password("LIGHT_MATRIX_DEBUG_PASSWORD")), "role": "debugger", "quota_total": 999, "quota_used": 0, "coin_balance": 999999, "enabled": True, "created_at": now()},
        ],
        "stores": [{
            "id": 1,
            "user_id": 2,
            "name": "沐光美肌管理中心",
            "industry": "美业",
            "city": "杭州",
            "description": "专注科学护肤与面部管理，让每一次护理都轻松安心。",
            "main_project": "深层清洁与补水护理",
            "business_district": "",
            "address": "",
            "store_features": [],
            "professional_strengths": [],
            "environment_strengths": [],
            "target_customers": [],
            "default_cta": "",
            "forbidden_claims": [],
            "created_at": now(),
        }],
        "store_offers": [],
        "presenter_profiles": [],
        "creation_runs": [],
        "group_buy_cocreate_sessions": [],
        "group_buy_cocreate_messages": [],
        "group_buy_cocreate_revisions": [],
        "group_buy_director_plans": [],
        "script_import_batches": [],
        "script_reference_audio": [],
        "voice_assets": [],
        "voice_asset_cleanup_queue": [],
        "assets": [],
        "portrait_verifications": [],
        "templates": [
            {"id": 1, "title": "30 秒探店开场", "industry": "美业", "video_type": "门店介绍", "script_text": "藏在城市里的宝藏护理店，今天带你沉浸式体验。从进门的那一刻起，放松和专业就已经准备好了。", "prompt_template": "竖屏商业短片，人物自然引导，展示门店环境与护理细节，暖色电影光影", "risk_level": "normal", "status": "active", "created_at": now()},
            {"id": 2, "title": "店长 IP 专业口播", "industry": "美业", "video_type": "口播", "script_text": "很多人护肤花了不少时间，却忽略了真正适合自己的护理节奏。今天用一分钟，帮你理清日常护理思路。", "prompt_template": "专业店长面对镜头自然口播，镜头轻微推进，干净明亮的门店背景", "risk_level": "normal", "status": "active", "created_at": now()},
            {"id": 3, "title": "护理项目种草", "industry": "美业", "video_type": "项目介绍", "script_text": "工作一周后，给自己留一点恢复状态的时间。舒适的护理过程，从清洁、补水到放松，每一步都刚刚好。", "prompt_template": "护理过程特写，柔和光线，舒缓节奏，高级生活方式短片", "risk_level": "normal", "status": "active", "created_at": now()},
            {"id": 4, "title": "到店体验福利", "industry": "美业", "video_type": "优惠活动", "script_text": "第一次来店的朋友，我们准备了一份轻松体验礼。先了解你的需求，再选择合适的护理方案。", "prompt_template": "活力商业短片，店员热情欢迎，福利信息简洁呈现", "risk_level": "normal", "status": "active", "created_at": now()},
            {"id": 5, "title": "轻医美术前科普", "industry": "医美", "video_type": "科普种草", "script_text": "做项目之前，充分沟通和专业评估很重要。适合自己的方案，才是更稳妥的选择。", "prompt_template": "医生或咨询师专业科普，医疗空间整洁克制，不承诺效果", "risk_level": "medical_sensitive", "status": "active", "created_at": now()},
            {"id": 6, "title": "节气养生小知识", "industry": "中医", "video_type": "科普种草", "script_text": "顺应节气调整作息，是照顾身体的一种方式。今天分享三个简单、日常可做的小习惯。", "prompt_template": "中式空间，温润自然光，专业人士平和讲解养生常识", "risk_level": "medical_sensitive", "status": "active", "created_at": now()},
        ],
        "jobs": [],
        "benchmarks": [],
        "video_plans": [],
        "ad_previews": [],
        "ad_ideas": [],
        "ad_idea_batches": [],
        "ad_scripts": [],
        "creative_chats": [],
        "debug_runs": [],
        "debug_events": [],
        "text_model_diagnostics": [],
        "idea_goal_states": [],
        "idea_customizations": [],
        "coin_transactions": [],
        "billing_orders": [],
        "model_profiles": [configured_video_profile()],
    }


def seed_public_demo_db():
    """Create synthetic data for a public checkout without test credentials."""
    created = now()
    return {
        "users": [{
            "id": 1,
            "account": "public_demo",
            "password_hash": password_hash(secrets.token_urlsafe(32)),
            "role": "merchant",
            "quota_total": 999,
            "quota_used": 0,
            "coin_balance": 999999,
            "membership": {"plan_id": "demo", "plan_name": "公开演示", "monthly_points": 999999, "started_at": created, "expires_at": None},
            "enabled": True,
            "created_at": created,
        }],
        "stores": [{
            "id": 1,
            "user_id": 1,
            "name": "栖光舒压馆（演示）",
            "industry": "本地生活服务",
            "city": "杭州",
            "description": "用于公开演示的虚构门店资料。",
            "main_project": "肩颈舒缓体验",
            "business_district": "",
            "address": "",
            "store_features": [], "professional_strengths": [], "environment_strengths": [],
            "target_customers": [], "default_cta": "", "forbidden_claims": [], "created_at": created,
            "default_offer_id": 1,
        }],
        "store_offers": [{
            "id": 1,
            "store_id": 1,
            "name": "肩颈舒压体验 60 分钟（演示）",
            "platforms": ["douyin"],
            "original_price": "298.00",
            "deal_price": "99.00",
            "service_items": ["肩颈舒压体验"],
            "service_duration": "60 分钟",
            "benefits": ["赠热敷放松 10 分钟"],
            "target_customers": ["久坐办公人群"],
            "selling_points": ["安静独立项目房", "服务流程清晰"],
            "usage_limits": "需提前预约",
            "validity_text": "演示资料，不构成真实营销承诺",
            "default_cta": "点击团购了解体验详情",
            "status": "active",
            "created_at": created,
            "updated_at": created,
        }], "presenter_profiles": [], "creation_runs": [],
        "group_buy_cocreate_sessions": [], "group_buy_cocreate_messages": [], "group_buy_cocreate_revisions": [], "group_buy_director_plans": [],
        "script_import_batches": [], "script_reference_audio": [], "voice_assets": [], "voice_asset_cleanup_queue": [],
        "assets": [], "portrait_verifications": [], "templates": [], "jobs": [], "benchmarks": [], "video_plans": [],
        "ad_previews": [], "ad_ideas": [], "ad_idea_batches": [], "ad_scripts": [], "creative_chats": [],
        "debug_runs": [], "debug_events": [], "text_model_diagnostics": [], "idea_goal_states": [], "idea_customizations": [],
        "coin_transactions": [], "billing_orders": [], "model_profiles": [configured_video_profile()],
    }


def ensure_platform_assets_for_store(db, store):
    """Create or refresh the four platform presenters for one store.

    Platform presenters are stored per store so all existing asset ownership
    checks keep working.  This helper is intentionally safe to call more than
    once: startup migrations and live store creation share the same path
    without creating duplicates.
    """
    if not store or store.get("id") is None:
        return False
    assets = db.setdefault("assets", [])
    next_asset_id = max([asset.get("id", 0) for asset in assets], default=0) + 1
    changed = False
    for person in PLATFORM_PEOPLE:
        platform_key = f"{person['key']}-store-{store['id']}"
        expected_asset = {
            "store_id": store["id"],
            "kind": "person",
            "name": person["name"],
            "url": person["url"],
            "description": "平台预置测试人物，演示时可直接用于视频生成。",
            "consent_checked": True,
            "volcengine_asset_id": person["asset_id"],
            "status": "normal",
            "asset_origin": "volcengine_official_virtual",
            "platform_key": platform_key,
            "is_platform_asset": True,
            "object_position": person["object_position"],
            "focal_point": {
                "x": 50,
                "y": int(person["object_position"].split()[1].rstrip("%")),
            },
        }
        asset = next((item for item in assets if item.get("platform_key") == platform_key), None)
        if asset is None:
            assets.append({"id": next_asset_id, "created_at": now(), **expected_asset})
            next_asset_id += 1
            changed = True
        elif any(asset.get(key) != value for key, value in expected_asset.items()):
            asset.update(expected_asset)
            changed = True
    return changed


def load_db():
    DATA.mkdir(exist_ok=True)
    UPLOADS.mkdir(exist_ok=True)
    SCRIPT_REFERENCE_AUDIO.mkdir(exist_ok=True)
    SCRIPT_REFERENCE_IMAGES.mkdir(exist_ok=True)
    VIDEOS.mkdir(exist_ok=True)
    BENCHMARKS.mkdir(exist_ok=True)
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not DB_FILE.exists():
        db = seed_db()
        changed = True
    else:
        db = json.loads(DB_FILE.read_text("utf-8"))
        changed = False
    for key, default in (("benchmarks", []), ("video_plans", []), ("model_profiles", []), ("ad_previews", []), ("ad_ideas", []), ("ad_idea_batches", []), ("idea_goal_states", []), ("idea_customizations", []), ("coin_transactions", []), ("billing_orders", []), ("ad_scripts", []), ("creative_chats", []), ("debug_runs", []), ("debug_events", []), ("text_model_diagnostics", []), ("portrait_verifications", []), ("store_offers", []), ("presenter_profiles", []), ("creation_runs", []), ("group_buy_cocreate_sessions", []), ("group_buy_cocreate_messages", []), ("group_buy_cocreate_revisions", []), ("group_buy_director_plans", []), ("script_import_batches", []), ("script_reference_audio", []), ("voice_assets", []), ("voice_asset_cleanup_queue", [])):
        if key not in db:
            db[key] = default
            changed = True
    for store in db.get("stores", []):
        if "information_items" not in store:
            store["information_items"] = []
            changed = True
        for key in STORE_PROFILE_TEXT_FIELDS:
            if key not in store:
                store[key] = ""
                changed = True
            elif not isinstance(store.get(key), str):
                store[key] = str(store.get(key) or "").strip()
                changed = True
        for key in STORE_PROFILE_LIST_FIELDS:
            normalized = normalize_string_list(
                store.get(key, []),
                key,
                strict=False,
            )
            if store.get(key) != normalized:
                store[key] = normalized
                changed = True
    for profile in db.get("presenter_profiles", []):
        for key in PRESENTER_PROFILE_TEXT_FIELDS:
            normalized = str(profile.get(key, "") or "").strip()
            if profile.get(key) != normalized:
                profile[key] = normalized
                changed = True
        for key in PRESENTER_PROFILE_LIST_FIELDS:
            normalized = normalize_string_list(
                profile.get(key, []),
                key,
                strict=False,
            )
            if profile.get(key) != normalized:
                profile[key] = normalized
                changed = True
        for key, default in (
            ("is_default", True),
            ("status", "active"),
            ("consent_status", "pending"),
        ):
            if key not in profile:
                profile[key] = default
                changed = True
    if not public_demo_mode_enabled() and not any(u.get("account") == "debug" for u in db.get("users", [])):
        uid = max([u.get("id", 0) for u in db["users"]], default=0) + 1
        db["users"].append({
            "id": uid,
            "account": "debug",
            "password_hash": password_hash(initial_password("LIGHT_MATRIX_DEBUG_PASSWORD")),
            "role": "debugger",
            "quota_total": 999,
            "quota_used": 0,
            "coin_balance": 999999,
            "enabled": True,
            "created_at": now(),
        })
        changed = True
    for user in db.get("users", []):
        if "coin_balance" not in user:
            remain = max(0, int(user.get("quota_total", 0)) - int(user.get("quota_used", 0)))
            user["coin_balance"] = remain * 1000 if user.get("role") == "merchant" else 999999
            changed = True
        if user.get("role") == "merchant" and "membership" not in user:
            user["membership"] = {"plan_id": "free", "plan_name": "免费试用", "monthly_points": 300, "started_at": user.get("created_at", now()), "expires_at": None}
            changed = True
    for template in db.get("templates", []):
        if "version" not in template:
            template["version"] = 1
            template["updated_at"] = template.get("created_at", now())
            changed = True
        template_data = template.setdefault("template_json", {})
        if template_data.get("supported_durations") != [10, 20, 30, 40]:
            template_data["supported_durations"] = [10, 20, 30, 40]
            template_data["generation_modes"] = ["single_clip", "multi_clip"]
            changed = True
    if not any(t.get("title") == "服务现场拆误区" for t in db.get("templates", [])):
        tid = max([x["id"] for x in db["templates"]], default=0) + 1
        created = now()
        db["templates"].append({
            "id": tid,
            "title": "服务现场拆误区",
            "industry": "美业",
            "video_type": "服务讲解",
            "script_text": "很多人做护理只看项目名称，其实更重要的是先了解自己的状态。适合自己的护理节奏，才更安心。欢迎到店咨询。",
            "prompt_template": "真实门店服务现场，人物自然专业，柔和室内光，中景缓慢推进，避免夸张表演",
            "risk_level": "normal",
            "status": "active",
            "version": 1,
            "template_json": {
                "format_version": 1,
                "aspect_ratio": "9:16",
                "target_duration": 10,
                "difficulty": "low",
                "shots": [
                    {"order": 1, "duration": 5, "shot_type": "门店服务环境中景，轻微推进", "character_action": "技师提出顾客常见误区"},
                    {"order": 2, "duration": 5, "shot_type": "人物近景与服务细节", "character_action": "技师给出建议并邀请咨询"},
                ],
            },
            "created_at": created,
            "updated_at": created,
        })
        changed = True
    profiles_by_id = {p.get("id"): p for p in db["model_profiles"]}
    expected_profile = configured_video_profile()
    expected_profile_id = expected_profile["id"]
    if expected_profile_id not in profiles_by_id:
        db["model_profiles"].append(expected_profile)
        changed = True
    active_profile = next(p for p in db["model_profiles"] if p.get("id") == expected_profile_id)
    if any(active_profile.get(key) != value for key, value in expected_profile.items()):
        active_profile.update(expected_profile)
        changed = True
    if db["model_profiles"] != [active_profile]:
        db["model_profiles"] = [active_profile]
        changed = True
    legacy_platform_ids = {
        asset.get("id")
        for asset in db.get("assets", [])
        if asset.get("demo_only") or asset.get("asset_origin") == "platform_virtual"
    }
    if legacy_platform_ids:
        db["assets"] = [asset for asset in db["assets"] if asset.get("id") not in legacy_platform_ids]
        changed = True
    if not public_demo_mode_enabled():
        for store in db.get("stores", []):
            if ensure_platform_assets_for_store(db, store):
                changed = True
    for record in db.get("ad_ideas", []):
        if (
            "presenter_preference" not in record
            and "creation_mode" in record
            and "target_duration" in record
        ):
            mode = str(record.get("presenter_mode") or "platform").strip().lower()
            record["presenter_preference"] = "auto" if mode == "platform" else mode
            changed = True
    for state in db.get("idea_goal_states", []):
        if "ad_kind" not in state:
            record = next((x for x in db.get("ad_ideas", []) if x.get("id") == state.get("idea_record_id")), None)
            state["ad_kind"] = (record or {}).get("ad_kind", "project") if state.get("video_goal") == "project_ad" else "project"
            changed = True
        if "presenter_mode" not in state:
            record = next((x for x in db.get("ad_ideas", []) if x.get("id") == state.get("idea_record_id")), None)
            state["presenter_mode"] = str((record or {}).get("presenter_mode") or "platform")
            changed = True
        if (
            "presenter_preference" not in state
            and "creation_mode" in state
            and "target_duration" in state
        ):
            record = next(
                (x for x in db.get("ad_ideas", []) if x.get("id") == state.get("idea_record_id")),
                None,
            )
            mode = str(state.get("presenter_mode") or "platform").strip().lower()
            state["presenter_preference"] = (
                (record or {}).get("presenter_preference")
                or ("auto" if mode == "platform" else mode)
            )
            changed = True
    for chat in db.get("creative_chats", []):
        if "presenter_preference" not in chat:
            mode = str(chat.get("presenter_mode") or "platform").strip().lower()
            chat["presenter_preference"] = "auto" if mode == "platform" else mode
            changed = True
        versions = chat.get("versions") if isinstance(chat.get("versions"), list) else []
        if not versions and isinstance(chat.get("creative_card"), dict):
            versions = [{
                "id": 1,
                "creative_card": chat["creative_card"],
                "source": "legacy",
                "status": "applied",
                "created_at": chat.get("created_at", now()),
                "applied_at": chat.get("updated_at", chat.get("created_at", now())),
            }]
            chat["versions"] = versions
            changed = True
        if versions and "applied_version_id" not in chat:
            applied = next((item for item in reversed(versions) if item.get("status") == "applied"), versions[-1])
            applied["status"] = "applied"
            chat["applied_version_id"] = applied.get("id")
            changed = True
        if "pending_card" not in chat:
            chat["pending_card"] = None
            changed = True
        if "pending_version_id" not in chat:
            chat["pending_version_id"] = None
            changed = True
    if mark_interrupted_batches(db, now):
        changed = True
    if mark_interrupted_cocreate_chat_operations(
        db.get("group_buy_cocreate_sessions", []), now
    ):
        changed = True
    if recover_creation_runs_for_script_batches(db, now):
        changed = True
    reference = ROOT / "reference_videos" / "13426851628021243.mp4"
    if reference.exists() and not db["benchmarks"]:
        metadata = media_metadata(reference)
        db["benchmarks"].append({
            "id": 1,
            "file_path": str(reference.relative_to(ROOT)),
            "original_name": reference.name,
            "title": "首个验收样本：服务现场讲解",
            "industry": "美业",
            "operator_notes": "保留真实门店与服务感；去掉夸张玩梗，改成专业知识纠偏。",
            "duration": metadata["duration"],
            "transcript": "",
            "analysis_status": "uploaded",
            "analysis_json": None,
            "created_at": now(),
        })
        changed = True
    if changed:
        save_db(db)
    return db


def save_db(db):
    # Some background provider callbacks persist outside request handlers.
    # Serializing here as well as at call sites prevents two writers from
    # racing on the shared temporary file.
    with LOCK:
        tmp = DB_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(db, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(DB_FILE)


DB = load_db()


def model_profile_for_id(profile_id=None):
    profiles = DB.get("model_profiles") or []
    if profile_id:
        match = next((p for p in profiles if p.get("id") == profile_id), None)
        if match:
            return dict(match)
    configured = os.environ.get("DEFAULT_VIDEO_MODEL_ID", "").strip()
    if configured:
        match = next((p for p in profiles if p.get("id") == configured), None)
        if match:
            return dict(match)
    match = next((p for p in profiles if p.get("id") == configured_video_profile()["id"]), None)
    return dict(match or {"id": "local-mock", "provider": "local", "model": "local-mock-v1", "display_name": "本地演示"})


def next_id(items):
    return max([x["id"] for x in items], default=0) + 1


def normalize_volcengine_asset_id(value, required=False):
    asset_id = str(value or "").strip().removeprefix("asset://")
    if not asset_id:
        if required:
            raise ValueError("请填写火山素材详情中的 Asset ID")
        return ""
    if not re.fullmatch(r"asset-[A-Za-z0-9-]{4,160}", asset_id):
        raise ValueError("Asset ID 格式不正确，应类似 asset-xxxxxxxx")
    return asset_id


def decode_image_data(data_url, max_bytes=8 * 1024 * 1024):
    match = re.match(r"data:image/(jpeg|jpg|png|webp);base64,(.+)", str(data_url or ""), re.S)
    if not match:
        raise ValueError("仅支持 JPG、PNG 或 WebP 图片")
    try:
        raw = base64.b64decode(match.group(2), validate=True)
    except Exception as exc:
        raise ValueError("图片内容无法读取") from exc
    if len(raw) > max_bytes:
        raise ValueError(f"图片不能超过 {max_bytes // 1024 // 1024}MB")
    declared_ext = "jpg" if match.group(1) in ("jpeg", "jpg") else match.group(1)
    ext = validate_image_bytes(raw, declared_ext)
    return raw, ext


def public_portrait_verification(item, include_internal=False):
    result = json.loads(json.dumps(item, ensure_ascii=False))
    store = next((s for s in DB.get("stores", []) if s.get("id") == item.get("store_id")), {})
    user = next((u for u in DB.get("users", []) if u.get("id") == item.get("user_id")), {})
    asset = next((a for a in DB.get("assets", []) if a.get("id") == item.get("person_asset_id")), {})
    result.update({
        "account": user.get("account", ""),
        "store_name": store.get("name", ""),
        "person_name": asset.get("name", item.get("subject_name", "")),
        "person_image_url": asset.get("url", ""),
    })
    if include_internal:
        result["bound_asset_id"] = asset.get("volcengine_asset_id", "")
    else:
        result.pop("volcengine_asset_id", None)
        result.pop("bound_asset_id", None)
    return result


def public_user(user):
    return {k: v for k, v in user.items() if k != "password_hash"}


def current_asset_base_url():
    return os.environ.get("VOLCENGINE_ASSET_BASE_URL", "").strip().rstrip("/")


def create_asset_storage_service():
    """Create the storage boundary lazily; startup itself makes no network call."""
    return AssetStorageService()


def create_voice_asset_storage():
    """Create the private voice storage boundary without making a network call."""
    return TOSStorage()


def create_voice_asset_service(storage=None):
    return VoiceAssetService(
        DB,
        storage=storage if storage is not None else create_voice_asset_storage(),
    )


def public_voice_asset(asset):
    """Return reusable voice metadata without exposing private object details."""
    if not asset:
        return None
    visible_fields = (
        "id", "store_id", "name", "purpose", "mime_type", "extension",
        "size_bytes", "fingerprint", "consent_confirmed",
        "consent_confirmed_at", "storage_status", "status", "created_at",
        "updated_at", "deleted_at",
    )
    result = {
        key: json.loads(json.dumps(asset[key], ensure_ascii=False))
        for key in visible_fields
        if key in asset
    }
    result["playback_url"] = f"/api/voice-assets/{asset.get('id')}/play"
    return result


def remember_voice_asset_cleanup(storage_key, *, user_id=None, store_id=None, reason=""):
    """Persist a private object key that still needs an idempotent delete."""
    key = str(storage_key or "").strip()
    if not key:
        return None
    with LOCK:
        queue = DB.setdefault("voice_asset_cleanup_queue", [])
        record = next(
            (
                item for item in queue
                if item.get("storage_key") == key
                and item.get("status", "pending") == "pending"
            ),
            None,
        )
        timestamp = now()
        if record:
            record.update({
                "last_error": str(reason or "")[:240],
                "updated_at": timestamp,
                "attempt_count": int(record.get("attempt_count") or 0) + 1,
            })
        else:
            record = {
                "id": next_id(queue),
                "storage_provider": "tos",
                "storage_key": key,
                "user_id": int(user_id or 0) or None,
                "store_id": int(store_id or 0) or None,
                "status": "pending",
                "last_error": str(reason or "")[:240],
                "attempt_count": 1,
                "created_at": timestamp,
                "updated_at": timestamp,
            }
            queue.append(record)
        try:
            save_db(DB)
        except Exception as exc:
            print(
                "VOICE_ASSET_CLEANUP_QUEUE_SAVE_ERROR",
                key,
                str(exc)[:240],
            )
        return json.loads(json.dumps(record, ensure_ascii=False))


def asset_delivery_health(live=False):
    return create_asset_storage_service().health(live=live)


def trial_mode_enabled():
    return os.environ.get("LIGHT_MATRIX_TRIAL_MODE", "0").strip().lower() in ("1", "true", "yes", "on")


def test_payments_enabled():
    return os.environ.get("LIGHT_MATRIX_ALLOW_TEST_PAYMENTS", "0").strip().lower() in ("1", "true", "yes", "on")


def public_app_config():
    return {
        "trial_mode": trial_mode_enabled(),
        "public_demo_mode": public_demo_mode_enabled(),
        "test_payments_enabled": test_payments_enabled(),
        "app_version": APP_VERSION,
        "asset_delivery": asset_delivery_health(live=False),
    }


def public_asset(asset, live_check=False):
    visible_fields = (
        "id", "store_id", "kind", "name", "url", "description", "consent_checked",
        "status", "created_at", "is_platform_asset", "platform_key", "asset_origin",
        "verification_request_id", "verified_bound_at",
        "object_position", "focal_point", "scene_role",
    )
    result = {key: json.loads(json.dumps(asset[key], ensure_ascii=False)) for key in visible_fields if key in asset}
    delivery = delivery_for_asset(
        asset,
        current_asset_base_url(),
        UPLOADS,
        live_check=live_check,
        timeout=2.5,
        resolve_reference=False,
    )
    delivery.pop("reference", None)
    result["delivery"] = delivery
    if asset.get("kind") == "person":
        result.update(presenter_asset_usability(asset))
    return result


def cleanup_asset_storage(asset):
    """Delete cloud and local copies without holding the database lock."""
    create_asset_storage_service().delete_asset(asset)
    remove_local_upload(asset, UPLOADS)


def remember_delete_failure(asset, error):
    with LOCK:
        if asset not in DB.get("assets", []):
            return
        asset["status"] = "delete_pending"
        asset["storage_status"] = "delete_pending"
        asset["storage_error"] = str(error)[:300]
        asset["storage_updated_at"] = now()
        try:
            save_db(DB)
        except Exception:
            pass


def persist_pending_asset_cleanup(asset, error):
    """Keep an uploaded TOS object reachable when automatic rollback fails."""
    with LOCK:
        asset["id"] = asset.get("id") or next_id(DB.get("assets", []))
        asset["status"] = "delete_pending"
        asset["storage_provider"] = "tos"
        asset["storage_status"] = "delete_pending"
        asset["storage_error"] = str(error)[:300]
        asset["storage_updated_at"] = now()
        if asset not in DB.setdefault("assets", []):
            DB["assets"].append(asset)
        try:
            save_db(DB)
            return True
        except Exception as exc:
            # Keep a durable object-key pointer even if the main database is
            # temporarily unwritable.  The local file and in-memory record are
            # retained as additional recovery paths.
            try:
                BACKUPS.mkdir(parents=True, exist_ok=True)
                manifest = BACKUPS / (
                    f"tos-cleanup-pending-{asset['id']}-{int(time.time())}-{secrets.token_hex(3)}.json"
                )
                temp_manifest = manifest.with_suffix(".json.tmp")
                temp_manifest.write_text(json.dumps({
                    "asset_id": asset.get("id"),
                    "store_id": asset.get("store_id"),
                    "kind": asset.get("kind"),
                    "storage_key": asset.get("storage_key"),
                    "local_url": asset.get("url"),
                    "error": str(error)[:300],
                    "created_at": now(),
                }, ensure_ascii=False, indent=2), "utf-8")
                temp_manifest.replace(manifest)
                print(f"TOS cleanup record written to {manifest.name}", file=sys.stderr)
            except Exception as manifest_error:
                print(
                    "TOS cleanup record could not be persisted: "
                    f"{type(exc).__name__}/{type(manifest_error).__name__}",
                    file=sys.stderr,
                )
            return False


def public_ad_preview(preview):
    return _redact_prompt_fields(json.loads(json.dumps(preview, ensure_ascii=False)))


def public_ad_script(script_rec):
    """Return merchant-safe view of a saved script record (no internal prompts, no cost)."""
    rec = json.loads(json.dumps(script_rec, ensure_ascii=False))
    rec.pop("wan_compilation", None)
    rec.pop("planner_source", None)
    rec.pop("estimated_cost", None)
    for shot in (rec.get("script_json") or {}).get("shots") or []:
        shot.pop("video_prompt", None)
        shot.pop("negative_prompt", None)
        shot.pop("visual_prompt", None)
    preview = next(
        (
            item for item in DB.get("ad_previews", [])
            if item.get("id") == script_rec.get("preview_id")
            and item.get("user_id") == script_rec.get("user_id")
        ),
        None,
    )
    plan = None
    if preview:
        plan = next(
            (
                item for item in DB.get("video_plans", [])
                if item.get("id") == preview.get("plan_id")
                and item.get("user_id") == script_rec.get("user_id")
            ),
            None,
        )
        if not plan:
            candidates = [
                item for item in DB.get("video_plans", [])
                if item.get("ad_preview_id") == preview.get("id")
                and item.get("user_id") == script_rec.get("user_id")
                and item.get("status") != "invalidated"
            ]
            plan = max(candidates, key=lambda item: int(item.get("id") or 0), default=None)
    jobs = [
        item for item in DB.get("jobs", [])
        if plan
        and item.get("plan_id") == plan.get("id")
        and item.get("user_id") == script_rec.get("user_id")
    ]
    job = max(jobs, key=lambda item: int(item.get("id") or 0), default=None)
    rec.update({
        "preview_status": (preview or {}).get("status"),
        "plan_id": (plan or {}).get("id"),
        "plan_status": (plan or {}).get("status"),
        "job_id": (job or {}).get("id"),
        "job_status": (job or {}).get("status"),
        "generation_status": (
            (job or {}).get("status")
            or (plan or {}).get("status")
            or (preview or {}).get("status")
            or rec.get("status")
        ),
    })
    return rec


def public_video_plan(plan):
    return _redact_prompt_fields(json.loads(json.dumps(plan, ensure_ascii=False)))


class CreationRunStageError(RuntimeError):
    def __init__(self, message, status=400, code="creation_stage_failed", payload=None):
        super().__init__(message)
        self.status = int(status)
        self.code = str(code)
        self.payload = payload if isinstance(payload, dict) else {}


def public_presenter_profile(profile):
    if not profile:
        return None
    result = {
        key: json.loads(json.dumps(profile.get(key), ensure_ascii=False))
        for key in (
            "id", "store_id", "display_name", "role_title",
            *PRESENTER_PROFILE_LIST_FIELDS,
            "speaking_tone", "voice_strategy", "consent_status",
            "default_person_asset_id",
            "is_default", "status", "created_at", "updated_at",
        )
        if key in profile
    }
    asset = next(
        (
            item for item in DB.get("assets", [])
            if item.get("id") == profile.get("default_person_asset_id")
            and item.get("store_id") == profile.get("store_id")
            and item.get("kind") == "person"
        ),
        None,
    )
    result["has_person_asset"] = bool(asset)
    result["person_asset_name"] = (asset or {}).get("name")
    result["person_asset_origin"] = (asset or {}).get("asset_origin")
    return result


def safe_script_presenter_profile(profile):
    """Return only human-facing persona copy; never provider or asset fields."""
    source = profile if isinstance(profile, dict) else {}
    result = {}
    for key in (
        "display_name", "role_title", "speaking_tone", "voice_strategy",
    ):
        value = str(source.get(key) or "").strip()[:200]
        if value:
            result[key] = value
    for key in (
        "persona_keywords", "business_beliefs", "service_promises",
        "preferred_phrases", "forbidden_phrases",
    ):
        values = source.get(key)
        if not isinstance(values, list):
            continue
        cleaned = [
            str(value or "").strip()[:120]
            for value in values
            if str(value or "").strip()
        ][:20]
        if cleaned:
            result[key] = cleaned
    return result


def normalize_presenter_profile_input(body, store):
    person_asset_id = body.get("default_person_asset_id")
    try:
        person_asset_id = int(person_asset_id or 0) or None
    except (TypeError, ValueError) as exc:
        raise CreationRunStageError("老板人物素材标识无效") from exc
    person = next(
        (
            asset for asset in DB.get("assets", [])
            if person_asset_id
            and asset.get("id") == person_asset_id
            and asset.get("store_id") == store["id"]
            and asset.get("kind") == "person"
            and asset.get("status", "normal") == "normal"
        ),
        None,
    )
    if not person:
        raise CreationRunStageError("请选择当前门店可用的人物素材")
    is_platform = bool(person.get("is_platform_asset"))
    presenter_mode = "platform" if is_platform else "own"
    _validate_presenter_asset(store, person, presenter_mode)
    result = {}
    for key in PRESENTER_PROFILE_TEXT_FIELDS:
        value = str(body.get(key, "") or "").strip()
        if len(value) > 200:
            raise CreationRunStageError("老板人设文字不能超过 200 个字")
        result[key] = value
    result["display_name"] = result["display_name"] or str(person.get("name") or "门店老板")
    result["role_title"] = result["role_title"] or "门店老板"
    result["speaking_tone"] = result["speaking_tone"] or "真诚、自然、接地气"
    result["voice_strategy"] = result["voice_strategy"] or "provider_audio"
    if result["voice_strategy"] not in ("provider_audio", "platform_voice", "no_voice_clone"):
        raise CreationRunStageError("当前只支持平台原生语音策略")
    for key in PRESENTER_PROFILE_LIST_FIELDS:
        result[key] = normalize_string_list(body.get(key, []), key)
    result.update({
        "default_person_asset_id": person["id"],
        "consent_status": "platform" if is_platform else "verified",
        "is_default": True,
        "status": "active",
    })
    return result


def default_presenter_profile(store_id):
    profiles = [
        profile for profile in DB.get("presenter_profiles", [])
        if profile.get("store_id") == store_id
        and profile.get("status", "active") == "active"
    ]
    return next((item for item in profiles if item.get("is_default")), None) or (
        profiles[0] if profiles else None
    )


def presenter_asset_for_profile(profile, store_id=None):
    if not profile:
        return None
    expected_store_id = store_id or profile.get("store_id")
    asset = next(
        (
            asset for asset in DB.get("assets", [])
            if asset.get("id") == profile.get("default_person_asset_id")
            and asset.get("store_id") == expected_store_id
            and asset.get("kind") == "person"
        ),
        None,
    )
    if not asset:
        return None
    presenter_mode = (
        "platform" if asset.get("is_platform_asset") else "own"
    )
    try:
        _validate_presenter_asset(
            store_by_id(expected_store_id) or {},
            asset,
            presenter_mode,
        )
    except (CreationRunStageError, ValueError):
        return None
    return asset


def presenter_profile_ready(profile, store_id=None):
    return bool(
        profile
        and profile.get("consent_status") in ("approved", "verified", "platform")
        and presenter_asset_for_profile(profile, store_id)
    )


def _optional_positive_int(value, label):
    if value in (None, ""):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise CreationRunStageError(f"{label}无效") from exc
    if parsed <= 0:
        raise CreationRunStageError(f"{label}无效")
    return parsed


def _completed_portrait_verification(asset):
    verification_id = asset.get("verification_request_id")
    return next(
        (
            item for item in DB.get("portrait_verifications", [])
            if item.get("id") == verification_id
            and item.get("person_asset_id") == asset.get("id")
            and item.get("store_id") == asset.get("store_id")
            and item.get("status") == "completed"
        ),
        None,
    )


def _validate_presenter_asset(store, asset, presenter_mode):
    if not asset or asset.get("store_id") != store.get("id"):
        raise CreationRunStageError("请选择当前门店可用的人物素材", 409)
    if asset.get("kind") != "person" or asset.get("status", "normal") != "normal":
        raise CreationRunStageError("所选人物素材已失效，请重新选择", 409)
    if not asset.get("consent_checked"):
        raise CreationRunStageError("人物素材尚未确认授权，不能用于视频生成", 409)
    try:
        asset_id = normalize_volcengine_asset_id(
            asset.get("volcengine_asset_id")
        )
    except ValueError as exc:
        raise CreationRunStageError(
            "所选人物的火山素材绑定无效，请重新绑定",
            409,
        ) from exc
    if not asset_id:
        raise CreationRunStageError("所选人物尚未绑定火山素材", 409)
    is_platform = bool(asset.get("is_platform_asset"))
    if presenter_mode == "platform":
        if not is_platform:
            raise CreationRunStageError("所选人物不是平台预置人物", 409)
        if asset.get("asset_origin") != "volcengine_official_virtual":
            raise CreationRunStageError("平台人物来源校验失败，请重新选择", 409)
    elif presenter_mode == "own":
        if is_platform:
            raise CreationRunStageError("平台预置人物不能作为商家真人提交", 409)
        if not asset.get("verified_bound_at"):
            raise CreationRunStageError("商家真人尚未完成授权认证", 409)
        if not _completed_portrait_verification(asset):
            raise CreationRunStageError("商家真人认证记录已失效，请重新认证", 409)
    else:
        raise CreationRunStageError("人物出镜方式无效")
    return asset_id


def presenter_asset_usability(asset):
    """Expose one server-owned presenter eligibility decision to every client."""
    presenter_mode = (
        "platform" if (asset or {}).get("is_platform_asset") else "own"
    )
    try:
        _validate_presenter_asset(
            store_by_id((asset or {}).get("store_id")) or {},
            asset,
            presenter_mode,
        )
    except (CreationRunStageError, ValueError) as exc:
        return {
            "presenter_usable": False,
            "presenter_mode": presenter_mode,
            "presenter_unavailable_reason": str(exc),
        }
    return {
        "presenter_usable": True,
        "presenter_mode": presenter_mode,
        "presenter_unavailable_reason": "",
    }


def _presenter_snapshot(profile, asset, presenter_mode, selection_source):
    profile_fields = (
        "id", "display_name", "role_title", "persona_keywords",
        "speaking_tone", "business_beliefs", "service_promises",
        "preferred_phrases", "forbidden_phrases",
        "default_person_asset_id", "voice_strategy", "consent_status",
    )
    result = {
        "mode": presenter_mode,
        "selection_source": selection_source,
        "profile": (
            {
                key: json.loads(json.dumps(profile.get(key), ensure_ascii=False))
                for key in profile_fields
                if key in profile
            }
            if profile else None
        ),
        "asset": None,
        "provider_binding": None,
    }
    if asset:
        result["asset"] = {
            "id": asset.get("id"),
            "name": asset.get("name"),
            "is_platform_asset": bool(asset.get("is_platform_asset")),
            "asset_origin": asset.get("asset_origin"),
            "consent_checked": bool(asset.get("consent_checked")),
            "verification_request_id": asset.get("verification_request_id"),
            "verified_bound_at": asset.get("verified_bound_at"),
        }
        result["provider_binding"] = {
            # locked_facts_snapshot is stripped from every public run response.
            "volcengine_asset_id": normalize_volcengine_asset_id(
                asset.get("volcengine_asset_id")
            ),
            "verified_bound_at": asset.get("verified_bound_at"),
        }
    return result


def resolve_presenter_selection(
    store,
    *,
    presenter_mode=None,
    presenter_profile_id=None,
    person_asset_id=None,
    explicit=False,
):
    requested_mode = str(presenter_mode or "").strip().lower()
    if requested_mode and requested_mode not in ("platform", "own", "none"):
        raise CreationRunStageError("请选择平台人物、已认证真人或不出镜")
    profile_id = _optional_positive_int(
        presenter_profile_id, "人物人设标识",
    )
    asset_id = _optional_positive_int(person_asset_id, "人物素材标识")
    if requested_mode == "none":
        if profile_id or asset_id:
            raise CreationRunStageError("不出镜时不能同时选择人物", 409)
        return {
            "mode": "none",
            "profile": None,
            "asset": None,
            "selection_source": "explicit" if explicit else "automatic_none",
            "snapshot": _presenter_snapshot(
                None, None, "none",
                "explicit" if explicit else "automatic_none",
            ),
        }
    if requested_mode in ("platform", "own") and explicit and not (
        profile_id and asset_id
    ):
        raise CreationRunStageError(
            "选择人物出镜时必须同时提交人物人设和人物素材",
            409,
        )
    if bool(profile_id) != bool(asset_id):
        raise CreationRunStageError("人物人设和人物素材必须同时选择", 409)
    if profile_id:
        profile = next(
            (
                item for item in DB.get("presenter_profiles", [])
                if item.get("id") == profile_id
                and item.get("store_id") == store.get("id")
                and item.get("status", "active") == "active"
            ),
            None,
        )
        if not profile:
            raise CreationRunStageError("人物人设不属于当前门店或已失效", 409)
        if profile.get("default_person_asset_id") != asset_id:
            raise CreationRunStageError("人物人设与所选人物不一致", 409)
    else:
        profile = default_presenter_profile(store.get("id"))
        asset_id = (profile or {}).get("default_person_asset_id")
    asset = next(
        (
            item for item in DB.get("assets", [])
            if asset_id and item.get("id") == asset_id
        ),
        None,
    )
    if not profile or not asset:
        if requested_mode:
            raise CreationRunStageError("请先选择可用人物", 409)
        return {
            "mode": "none",
            "profile": None,
            "asset": None,
            "selection_source": "automatic_none",
            "snapshot": _presenter_snapshot(
                None, None, "none", "automatic_none",
            ),
        }
    inferred_mode = "platform" if asset.get("is_platform_asset") else "own"
    effective_mode = requested_mode or inferred_mode
    if effective_mode != inferred_mode:
        raise CreationRunStageError("人物类型与出镜方式不一致", 409)
    _validate_presenter_asset(store, asset, effective_mode)
    selection_source = "explicit" if explicit else "saved_default"
    return {
        "mode": effective_mode,
        "profile": profile,
        "asset": asset,
        "selection_source": selection_source,
        "snapshot": _presenter_snapshot(
            profile, asset, effective_mode, selection_source,
        ),
    }


def resolve_group_buy_quick_presenter_selection(store, person_asset_id):
    """Lock an authorized presenter without requiring a saved persona.

    The massage quick template asks for exactly three references on its entry
    page: voice, presenter and service room.  A separate presenter
    profile would be a hidden fourth prerequisite, so the existing creation
    run receives the selected person directly.  Merchant-owned people may
    reuse an existing persona, while platform people deliberately stay clear
    of merchant persona fields.
    """
    asset_id = _optional_positive_int(person_asset_id, "人物素材标识")
    if not asset_id:
        raise CreationRunStageError("请选择可用的店长或平台人物素材", 409)
    asset = next(
        (
            item for item in DB.get("assets", [])
            if item.get("id") == asset_id
            and item.get("store_id") == store.get("id")
        ),
        None,
    )
    presenter_mode = (
        "platform" if (asset or {}).get("is_platform_asset") else "own"
    )
    _validate_presenter_asset(store, asset, presenter_mode)
    profile = (
        next(
            (
                item for item in DB.get("presenter_profiles", [])
                if item.get("store_id") == store.get("id")
                and item.get("default_person_asset_id") == asset_id
                and item.get("status", "active") == "active"
            ),
            None,
        )
        if presenter_mode == "own"
        else None
    )
    return {
        "mode": presenter_mode,
        "profile": profile,
        "asset": asset,
        "selection_source": "group_buy_quick_template",
        "snapshot": _presenter_snapshot(
            profile,
            asset,
            presenter_mode,
            "group_buy_quick_template",
        ),
    }


def deferred_presenter_selection(store):
    """Choose a safe placeholder person until the script defines its slots."""
    for asset in DB.get("assets", []):
        if (
            asset.get("store_id") != store.get("id")
            or asset.get("kind") != "person"
            or not asset.get("is_platform_asset")
        ):
            continue
        try:
            _validate_presenter_asset(store, asset, "platform")
        except CreationRunStageError:
            continue
        return {
            "mode": "platform",
            "profile": None,
            "asset": asset,
            "selection_source": "deferred_platform_default",
            "snapshot": _presenter_snapshot(
                None,
                asset,
                "platform",
                "deferred_platform_default",
            ),
        }
    return resolve_presenter_selection(
        store,
        presenter_mode="none",
        explicit=False,
    )


def bind_creation_run_presenter(run, asset_bindings):
    """Lock the person explicitly selected after the script is known."""
    binding_was_deferred = bool(
        run.get("presenter_binding_deferred")
    )
    locked_mode = str(
        run.get("presenter_mode") or "none"
    ).strip().lower()
    rows = (
        asset_bindings.get("bindings")
        if isinstance(asset_bindings, dict)
        and isinstance(asset_bindings.get("bindings"), list)
        else []
    )
    person_binding = next(
        (item for item in rows if item.get("kind") == "person"),
        None,
    )
    if not person_binding:
        if run.get("presenter_binding_deferred"):
            snapshot = run.setdefault("locked_facts_snapshot", {})
            snapshot["presenter"] = _presenter_snapshot(
                None,
                None,
                "none",
                "script_material_selection_none",
            )
            run["presenter_profile_id"] = None
            run["presenter_mode"] = "none"
            run["person_asset_id"] = None
            run["presenter_selection_source"] = (
                "script_material_selection_none"
            )
            run["presenter_binding_deferred"] = False
            preview = next(
                (
                    item for item in DB.get("ad_previews", [])
                    if item.get("creation_run_id") == run.get("id")
                    and item.get("user_id") == run.get("user_id")
                ),
                None,
            )
            if preview:
                preview["presenter_mode"] = "none"
                preview["presenter_preference"] = "none"
                preview["person_asset_id"] = None
                input_snapshot = preview.setdefault(
                    "generation_input_snapshot", {}
                )
                input_snapshot["presenter_mode"] = "none"
                input_snapshot["presenter_preference"] = "none"
                input_snapshot["person_asset_id"] = None
                script_json = preview.get("script_json")
                if isinstance(script_json, dict):
                    script_json["presenter_mode"] = "none"
            return None
        if run.get("presenter_mode") in ("platform", "own"):
            raise CreationRunStageError(
                "这份脚本需要选择一位出镜人物",
                409,
                code="presenter_binding_missing",
            )
        return None
    try:
        asset_id = int(person_binding.get("asset_id") or 0)
    except (TypeError, ValueError) as exc:
        raise CreationRunStageError(
            "人物素材标识无效",
            409,
            code="presenter_binding_invalid",
        ) from exc
    store = store_by_id(run.get("store_id"))
    asset = next(
        (
            item for item in DB.get("assets", [])
            if item.get("id") == asset_id
            and item.get("store_id") == run.get("store_id")
            and item.get("kind") == "person"
        ),
        None,
    )
    mode = (
        "platform" if (asset or {}).get("is_platform_asset") else "own"
    )
    if not binding_was_deferred:
        if locked_mode == "none":
            raise CreationRunStageError(
                "这份脚本已锁定为无人出镜，不能再绑定人物",
                409,
                code="presenter_binding_conflict",
            )
        if locked_mode in ("platform", "own") and mode != locked_mode:
            raise CreationRunStageError(
                "所选人物类型与创建时锁定的出镜方式不一致",
                409,
                code="presenter_binding_conflict",
            )
    _validate_presenter_asset(store or {}, asset, mode)
    quick_template_platform = (
        mode == "platform"
        and run.get("source_type") == "group_buy_workspace"
        and run.get("group_buy_mode") == "massage_template"
    )
    matching_profile = (
        next(
            (
                item for item in DB.get("presenter_profiles", [])
                if item.get("store_id") == run.get("store_id")
                and item.get("default_person_asset_id") == asset_id
                and item.get("status", "active") == "active"
            ),
            None,
        )
        if not quick_template_platform
        else None
    )
    snapshot = run.setdefault("locked_facts_snapshot", {})
    snapshot["presenter"] = _presenter_snapshot(
        matching_profile,
        asset,
        mode,
        "script_material_selection",
    )
    run["presenter_profile_id"] = (
        matching_profile or {}
    ).get("id")
    run["presenter_mode"] = mode
    run["person_asset_id"] = asset_id
    run["presenter_selection_source"] = "script_material_selection"
    run["presenter_binding_deferred"] = False
    preview = next(
        (
            item for item in DB.get("ad_previews", [])
            if item.get("creation_run_id") == run.get("id")
            and item.get("user_id") == run.get("user_id")
        ),
        None,
    )
    if preview:
        preview["presenter_mode"] = mode
        preview["presenter_preference"] = mode
        preview["person_asset_id"] = asset_id
        input_snapshot = preview.setdefault(
            "generation_input_snapshot", {},
        )
        input_snapshot["presenter_mode"] = mode
        input_snapshot["presenter_preference"] = mode
        input_snapshot["person_asset_id"] = asset_id
        script_json = preview.get("script_json")
        if isinstance(script_json, dict):
            script_json["presenter_mode"] = mode
    return asset


def locked_presenter_asset_for_run(run):
    if int(run.get("schema_version") or 0) <= 4:
        profile = default_presenter_profile(run.get("store_id"))
        return presenter_asset_for_profile(profile, run.get("store_id"))
    mode = str(run.get("presenter_mode") or "none")
    if mode not in ("platform", "own"):
        return None
    store = store_by_id(run.get("store_id"))
    asset = next(
        (
            item for item in DB.get("assets", [])
            if item.get("id") == run.get("person_asset_id")
        ),
        None,
    )
    provider_asset_id = _validate_presenter_asset(store or {}, asset, mode)
    locked_binding = (
        ((run.get("locked_facts_snapshot") or {}).get("presenter") or {})
        .get("provider_binding") or {}
    )
    try:
        locked_provider_asset_id = normalize_volcengine_asset_id(
            locked_binding.get("volcengine_asset_id")
        )
    except ValueError:
        locked_provider_asset_id = ""
    if locked_provider_asset_id != provider_asset_id:
        raise CreationRunStageError(
            "所选人物的火山素材绑定已变化，请重新创建任务",
            409,
            code="presenter_binding_changed",
        )
    return asset


def validate_schema_five_presenter_contract(
    run,
    *,
    presenter_mode,
    person_asset_id,
):
    """Keep one schema-v5 run on its originally authorised presenter."""
    if not run or int(run.get("schema_version") or 0) < 5:
        return None
    expected_mode = str(run.get("presenter_mode") or "none").strip().lower()
    actual_mode = str(presenter_mode or "none").strip().lower()
    if actual_mode != expected_mode:
        raise CreationRunStageError(
            "人物出镜方式与本次任务锁定内容不一致，请重新创建任务",
            409,
            code="presenter_contract_mismatch",
        )
    try:
        actual_asset_id = int(person_asset_id or 0) or None
    except (TypeError, ValueError) as exc:
        raise CreationRunStageError(
            "人物素材与本次任务锁定内容不一致，请重新创建任务",
            409,
            code="presenter_contract_mismatch",
        ) from exc
    expected_asset_id = run.get("person_asset_id")
    if expected_mode in ("platform", "own"):
        if actual_asset_id != expected_asset_id:
            raise CreationRunStageError(
                "人物素材与本次任务锁定内容不一致，请重新创建任务",
                409,
                code="presenter_contract_mismatch",
            )
        return locked_presenter_asset_for_run(run)
    if actual_asset_id is not None or expected_asset_id is not None:
        raise CreationRunStageError(
            "本次任务未锁定真人素材，不能临时更换人物",
            409,
            code="presenter_contract_mismatch",
        )
    return None


def validate_job_presenter_lock(job, shot=None):
    """Re-check consent and provider binding before a shot can be submitted."""
    creation_run_id = (job or {}).get("creation_run_id")
    if not creation_run_id:
        return None
    run = _creation_run_by_id(creation_run_id)
    if (
        not run
        or run.get("user_id") != job.get("user_id")
        or run.get("store_id") != job.get("store_id")
    ):
        raise CreationRunStageError(
            "一键成片任务已失效，已停止提交视频",
            409,
            code="creation_run_missing",
        )
    asset = validate_schema_five_presenter_contract(
        run,
        presenter_mode=job.get("presenter_mode"),
        person_asset_id=job.get("person_asset_id"),
    )
    plan_snapshot = job.get("plan_json") or {}
    validate_schema_five_presenter_contract(
        run,
        presenter_mode=plan_snapshot.get(
            "presenter_mode", job.get("presenter_mode")
        ),
        person_asset_id=plan_snapshot.get("person_asset_id"),
    )
    if shot is None or int(run.get("schema_version") or 0) < 5:
        return asset
    references = (
        shot.get("reference_assets")
        if isinstance(shot.get("reference_assets"), list)
        else []
    )
    referenced_person_ids = {
        item.get("id")
        for item in DB.get("assets", [])
        if item.get("id") in references and item.get("kind") == "person"
    }
    roles = (
        shot.get("reference_roles")
        if isinstance(shot.get("reference_roles"), list)
        else []
    )
    expected_asset_id = run.get("person_asset_id")
    expected_mode = str(run.get("presenter_mode") or "none")
    if expected_mode in ("platform", "own") and "person" in roles:
        if referenced_person_ids != {expected_asset_id}:
            raise CreationRunStageError(
                "分镜人物素材与本次任务锁定内容不一致，已停止提交",
                409,
                code="presenter_contract_mismatch",
            )
    elif referenced_person_ids:
        raise CreationRunStageError(
            "分镜包含未锁定的人物素材，已停止提交",
            409,
            code="presenter_contract_mismatch",
        )
    return asset


def _scene_assets_for_store(store_id):
    return [
        asset for asset in DB.get("assets", [])
        if asset.get("store_id") == store_id
        and asset.get("kind") == "scene"
        and asset.get("status", "normal") == "normal"
    ]


def selected_scene_evidence_rule(scene):
    """Keep generated campaign pictures inside the merchant-selected space."""
    scene = scene if isinstance(scene, dict) else {}
    name = str(scene.get("name") or "已选择门店场景").strip()
    description = str(scene.get("description") or "").strip()
    evidence_text = "；".join(item for item in (name, description) if item)
    exterior_terms = ("门头", "外立面", "门外", "入口", "招牌", "外景")
    allows_exterior = any(term in evidence_text for term in exterior_terms)
    rule = (
        f"场景证据硬约束：用户本次只选择了“{name}”。"
        "整条视频只能发生在这张参考图能够证明的同一处空间，保持其布局、材质、"
        "色彩和陈设；不得切换或虚构参考图以外的房间、区域或建筑。"
    )
    if not allows_exterior:
        rule += (
            "这张图不是门头或外景，因此严禁生成门头、店铺外立面、街景、入口招牌"
            "或任何虚构店名文字。"
        )
    return rule


def creation_readiness_for(
    user,
    *,
    offer_id=None,
    platform=None,
    content_mode=None,
    target_duration=None,
    presenter_mode=None,
    presenter_profile_id=None,
    person_asset_id=None,
):
    """Return cheap, deterministic checks before a one-click run is created."""
    if not user or user.get("role") != "merchant":
        raise CreationRunStageError("仅商家可检查一键成片状态", 403)
    store = store_for(user["id"])
    checks = []

    def add(key, ready, message, *, blocking=True, action=None):
        checks.append({
            "key": key,
            "ready": bool(ready),
            "blocking": bool(blocking),
            "message": str(message),
            "action": action,
        })

    if not store:
        add("store", False, "请先建立门店资料", action="/store")
        return {
            "ready": False,
            "default_platform": "douyin",
            "default_offer_id": None,
            "default_presenter_profile_id": None,
            "recommended_template": "ai_micro_story",
            "recommended_content_mode": "ai_micro_story",
            "estimated_coin_cost": video_coin_cost_for_duration(20),
            "checks": checks,
        }
    store_ready = bool(
        str(store.get("name") or "").strip()
        and str(store.get("city") or "").strip()
    )
    add(
        "store",
        store_ready,
        "门店基础资料已就绪" if store_ready else "请补齐门店名称和所在城市",
        action=None if store_ready else "/store",
    )

    offers = [
        item for item in DB.get("store_offers", [])
        if item.get("store_id") == store["id"]
        and item.get("status", "active") == "active"
    ]
    selected_offer = None
    offer_was_requested = offer_id not in (None, "")
    if offer_was_requested:
        try:
            selected_offer_id = int(offer_id)
        except (TypeError, ValueError):
            selected_offer_id = 0
        selected_offer = next(
            (item for item in offers if item.get("id") == selected_offer_id),
            None,
        )
    if not selected_offer and not offer_was_requested and len(offers) == 1:
        selected_offer = offers[0]
    requested_platform = str(
        platform
        or store.get("default_platform")
        or ""
    ).strip().lower()
    if requested_platform not in STORE_OFFER_PLATFORMS:
        requested_platform = (
            (selected_offer.get("platforms") or ["douyin"])[0]
            if selected_offer else "douyin"
        )
    persisted_offer_ready = bool(
        selected_offer
        and requested_platform in (selected_offer.get("platforms") or [])
    )
    empty_offer_allowed = bool(
        not offers
        and not persisted_offer_ready
    )
    offer_ready = (
        persisted_offer_ready
        or empty_offer_allowed
    )
    add(
        "offer",
        offer_ready,
        (
            f"已选择团购：{selected_offer.get('name')}"
            if persisted_offer_ready else
            "未填写团购信息，将按常规引流生成，且不会编造价格、福利或使用规则"
            if empty_offer_allowed else
            "有多个团购项目，请选择本次主推项目"
            if len(offers) > 1 else
            "所选团购项目不存在或已停用"
            if offer_was_requested else
            "请确认团购项目"
        ),
        blocking=not empty_offer_allowed,
        action=None if offer_ready else "/store",
    )

    profile = default_presenter_profile(store["id"])
    default_presenter_ready = presenter_profile_ready(
        profile, store["id"],
    )
    requested_mode = str(content_mode or "").strip()
    if requested_mode == "auto":
        requested_mode = "boss_talk"
    if requested_mode not in ("boss_talk", "ai_micro_story"):
        requested_mode = ""
    scenes = _scene_assets_for_store(store["id"])
    recommended = requested_mode or (
        "boss_talk" if default_presenter_ready and scenes else "ai_micro_story"
    )
    scenes_blocking = recommended == "boss_talk"
    add(
        "scenes",
        bool(scenes),
        (
            f"有 {len(scenes)} 张可用门店场景"
            if scenes else
            "老板口播至少需要一张真实门店场景图"
            if scenes_blocking else
            "AI 轻剧情不要求门店图，可使用原创题材世界"
        ),
        blocking=scenes_blocking,
        action=None if scenes else "/assets?kind=scene&returnTo=/create",
    )

    selection = None
    presenter_error = ""
    selection_explicit = any(
        value not in (None, "")
        for value in (
            presenter_mode, presenter_profile_id, person_asset_id,
        )
    )
    if recommended == "ai_micro_story":
        presenter_ready = True
    else:
        try:
            selection = resolve_presenter_selection(
                store,
                presenter_mode=presenter_mode,
                presenter_profile_id=presenter_profile_id,
                person_asset_id=person_asset_id,
                explicit=selection_explicit,
            )
            profile = selection.get("profile")
            presenter_ready = (
                selection.get("mode") == "none"
                or bool(selection.get("asset"))
            )
        except CreationRunStageError as exc:
            presenter_ready = False
            presenter_error = str(exc)
    presenter_blocking = recommended == "boss_talk"
    add(
        "presenter",
        presenter_ready,
        (
            "本次使用门店场景与画外音，不需要人物素材"
            if presenter_ready and selection
            and selection.get("mode") == "none" else
            f"本次人物已就绪：{(selection.get('asset') or {}).get('name')}"
            if presenter_ready and selection and selection.get("asset") else
            "AI 轻剧情不要求老板本人出镜，可直接使用原创题材世界"
            if presenter_ready and recommended == "ai_micro_story" else
            presenter_error
            or "老板口播需要先配置已授权的老板人物"
            if presenter_blocking else
            "AI 轻剧情不要求老板本人出镜，可直接使用原创题材世界"
        ),
        blocking=presenter_blocking,
        action=(
            None if presenter_ready
            else "/assets?kind=person&returnTo=/create"
        ),
    )

    model_profile = model_profile_for_id()
    provider_name = str(model_profile.get("provider") or "local").strip().lower()
    provider_ready = (
        provider_name not in ("seedance", "volcengine", "ark")
        or bool(
            os.environ.get("VOLCENGINE_API_KEY", "").strip()
            or os.environ.get("ARK_API_KEY", "").strip()
        )
    )
    add(
        "video_provider",
        provider_ready,
        "视频生成服务已就绪" if provider_ready else "视频生成服务尚未配置",
    )
    try:
        requested_duration = int(target_duration or 0)
    except (TypeError, ValueError):
        requested_duration = 0
    estimated_duration = (
        requested_duration
        if requested_duration in (12, 15, 20, 30, 40)
        else 30 if recommended == "boss_talk" else 12
    )
    estimated_cost = video_coin_cost_for_duration(estimated_duration)
    balance_ready = int(user.get("coin_balance", 0)) >= estimated_cost
    add(
        "balance",
        balance_ready,
        (
            f"{BILLING_NAME}余额足够"
            if balance_ready else
            f"预计需要 {estimated_cost} {BILLING_NAME}，当前余额不足"
        ),
    )
    blocking_checks = [item for item in checks if item["blocking"]]
    return {
        "ready": all(item["ready"] for item in blocking_checks),
        "store_id": store["id"],
        "default_platform": requested_platform,
        "default_offer_id": (selected_offer or {}).get("id"),
        "default_presenter_profile_id": (profile or {}).get("id"),
        "recommended_template": recommended,
        "recommended_content_mode": recommended,
        "estimated_coin_cost": estimated_cost,
        "coin_balance": int(user.get("coin_balance", 0)),
        "checks": checks,
    }


def _creation_progress(status):
    mapping = {
        "created": (2, "任务已创建"),
        "validating": (6, "正在检查门店资料"),
        "parsing_brief": (12, "正在理解本次需求"),
        "generating_scripts": (25, "正在准备 3 个脚本方向"),
        "selecting_script": (38, "正在选择最适合成片的一条"),
        "scripts_ready": (40, "3 条脚本已准备好"),
        "awaiting_script_edit": (42, "脚本已选中，可修改口播和画面"),
        "resolving_assets": (48, "正在匹配门店素材"),
        "awaiting_materials": (50, "还需要补充门店素材"),
        "planning_video": (58, "正在按脚本拆分并编排视频画面"),
        "awaiting_confirmation": (60, "等待确认生成费用"),
        "submitting": (65, "正在提交视频任务"),
        "submitted": (70, "视频任务已提交"),
        "generating_media": (78, "正在生成视频画面"),
        "editing": (90, "正在自动剪辑"),
        "validating_output": (96, "正在检查成片"),
        "success": (100, "视频已完成"),
        "failed": (100, "本次生成未完成"),
        "cancelled": (100, "任务已取消"),
    }
    percent, label = mapping.get(status, (0, str(status or "")))
    visible_step = {
        "created": 1,
        "validating": 1,
        "parsing_brief": 1,
        "generating_scripts": 2,
        "selecting_script": 3,
        "scripts_ready": 3,
        "awaiting_script_edit": 3,
        "resolving_assets": 4,
        "awaiting_materials": 4,
        "planning_video": 4,
        "awaiting_confirmation": 5,
        "submitting": 5,
        "submitted": 5,
        "generating_media": 5,
        "editing": 6,
        "validating_output": 7,
        "success": 7,
    }.get(status, 1)
    return {
        "percent": percent,
        "label": label,
        "current_step": visible_step,
        "total_steps": 7,
    }


def update_creation_run(run, status, **values):
    run.update(values)
    run["status"] = status
    run["stage_progress"] = _creation_progress(status)
    run["updated_at"] = now()
    if status in ("success", "failed", "cancelled"):
        run["finished_at"] = run.get("finished_at") or now()
    return run


def _video_job_failure_for_user(job):
    """Map provider diagnostics to one actionable merchant-side failure."""

    if video_job_submission_is_ambiguous(job):
        return {
            "error_code": SEEDANCE_SUBMISSION_AMBIGUOUS_CODE,
            "message": SEEDANCE_SUBMISSION_AMBIGUOUS_MESSAGE,
            "retryable": False,
            "required_action": {
                "type": "await_provider_reconciliation",
                "message": "等待平台核对供应商任务，核对前不会再次提交",
            },
        }
    raw = str((job or {}).get("error_message") or "").strip()
    privacy_rejected = any(marker in raw for marker in (
        "InputImageSensitiveContentDetected.PrivacyInformation",
        "may contain real person",
        "PrivacyInformation",
    ))
    if privacy_rejected:
        return {
            "error_code": "reference_image_privacy_rejected",
            "message": (
                "参考图中可能包含人脸或个人信息，视频模型没有接收。"
                "请返回确认信息，只保留无人物的门店场景图；"
                "宝妈、技师和顾客会按脚本文字生成。"
            ),
            "retryable": False,
            "required_action": {
                "type": "edit_script_materials",
                "message": "返回确认信息并移除人物参考图后，再重新生成",
            },
        }
    return {
        "error_code": "video_job_failed",
        "message": raw or "视频生成失败",
        "retryable": True,
        "required_action": {
            "type": "retry_video",
            "job_id": (job or {}).get("id"),
            "message": (
                "视频点数已退回，确认后可以在当前页面重新尝试"
                if (job or {}).get("coin_refunded") else
                "可以在当前页面重新尝试"
            ),
        },
    }


def sync_creation_run_with_job(run):
    job = next(
        (
            item for item in DB.get("jobs", [])
            if item.get("id") == run.get("job_id")
            and item.get("user_id") == run.get("user_id")
        ),
        None,
    )
    if not job:
        return None
    job_status = str(job.get("status") or "")
    before = (
        run.get("status"),
        run.get("error_message"),
        run.get("finished_at"),
    )
    if job_status == "success":
        update_creation_run(
            run,
            "success",
            required_action=None,
            error_code=None,
            error_message=None,
            retryable_stage=None,
        )
    elif job_status == "cancelled":
        update_creation_run(
            run,
            "cancelled",
            required_action=None,
            error_code=None,
            error_message=None,
            retryable_stage=None,
        )
    elif job_status in ("failed", "submission_ambiguous"):
        failure = _video_job_failure_for_user(job)
        update_creation_run(
            run,
            "failed",
            error_code=failure["error_code"],
            error_message=failure["message"],
            retryable_stage=(
                "video_job" if failure["retryable"] else None
            ),
            required_action=failure["required_action"],
        )
    elif job_status == "composing":
        update_creation_run(run, "editing")
    elif is_active_video_job_status(job_status):
        update_creation_run(
            run,
            "generating_media" if job_status != "planning" else "submitted",
        )
    after = (
        run.get("status"),
        run.get("error_message"),
        run.get("finished_at"),
    )
    if after != before:
        save_db(DB)
    return job


def scripts_for_creation_run(run):
    record = next(
        (
            item for item in DB.get("ad_ideas", [])
            if item.get("id") == run.get("idea_record_id")
            and item.get("user_id") == run.get("user_id")
            and item.get("store_id") == run.get("store_id")
        ),
        None,
    )
    scripts = json.loads(json.dumps(
        ((record or {}).get("ideas_json") or {}).get("ideas") or [],
        ensure_ascii=False,
    ))
    selected_snapshot = run.get("selected_script_snapshot")
    selected_index = run.get("selected_script_index")
    if (
        isinstance(selected_snapshot, dict)
        and isinstance(selected_index, int)
        and 0 <= selected_index < len(scripts)
    ):
        scripts[selected_index] = json.loads(json.dumps(
            selected_snapshot, ensure_ascii=False,
        ))
    return scripts


def script_batch_for_creation_run(run):
    return next(
        (
            item for item in DB.get("ad_idea_batches", [])
            if item.get("id") == run.get("script_batch_id")
            and item.get("user_id") == run.get("user_id")
            and item.get("store_id") == run.get("store_id")
            and item.get("flow_type") == "local_campaign"
        ),
        None,
    )


def creation_script_batch_progress(run):
    """Return the stable script-slot shape consumed by CreationRun UI."""
    batch = script_batch_for_creation_run(run)
    if not batch:
        return None, []
    candidates = sorted(
        batch.get("candidates") or [],
        key=lambda item: (
            int(item.get("display_order") or 999),
            str(item.get("candidate_id") or ""),
        ),
    )
    retry_open = (
        batch.get("status") in ("awaiting_retry", "ready_fallback")
        and not batch.get("idea_record_id")
    )
    slots = []
    for candidate in candidates:
        status = str(candidate.get("status") or "queued")
        raw_failure = str(candidate.get("failure_message") or "")
        failure_message = (
            merchant_failure_message(
                candidate.get("failure_category"),
                raw_failure,
            )
            if status in ("failed", "ready_fallback") or raw_failure
            else None
        )
        slots.append(
            {
                "candidate_id": str(candidate.get("candidate_id") or ""),
                "route_id": candidate.get("route_id"),
                "direction_type": candidate.get("direction_type"),
                "visual_route_id": candidate.get("visual_route_id"),
                "visual_route_name": candidate.get("visual_route_name"),
                "cta_route_id": candidate.get("cta_route_id"),
                "cta_route_name": candidate.get("cta_route_name"),
                "display_order": candidate.get("display_order"),
                "status": status,
                "result": (
                    json.loads(json.dumps(
                        candidate.get("result"),
                        ensure_ascii=False,
                    ))
                    if isinstance(candidate.get("result"), dict)
                    and status == "ready_ai"
                    else None
                ),
                "failure_category": candidate.get("failure_category"),
                "failure_message": failure_message,
                "retryable": bool(
                    retry_open
                    and candidate.get("retryable")
                    and status in ("failed", "ready_fallback")
                ),
                "selectable": bool(
                    batch.get("status") != "selected"
                    and status == "ready_ai"
                    and isinstance(candidate.get("result"), dict)
                ),
            }
        )
    scope = batch.get("locked_scope") or {}
    expected_count = (
        MASSAGE_SCRIPT_CANDIDATE_COUNT
        if scope.get("script_pack_type") == MASSAGE_C_END_SCRIPT_PACK
        else 5
    )
    while len(slots) < expected_count:
        order = len(slots) + 1
        slots.append(
            {
                "candidate_id": f"batch-{batch.get('id')}-missing-{order}",
                "route_id": None,
                "direction_type": f"脚本方向 {order}",
                "visual_route_id": None,
                "visual_route_name": None,
                "cta_route_id": None,
                "cta_route_name": None,
                "display_order": order,
                "status": "failed",
                "result": None,
                "failure_category": "missing_candidate",
                "failure_message": "这条脚本没有成功建立，请重新生成整组",
                "retryable": False,
                "selectable": False,
            }
        )
    slots = slots[:expected_count]
    ready_count = sum(item["status"] == "ready_ai" for item in slots)
    completed_count = sum(
        item["status"] in ("ready_ai", "ready_fallback", "failed", "ignored")
        for item in slots
    )
    summary = {
        "id": batch.get("id"),
        "status": batch.get("status"),
        "candidate_count": expected_count,
        "completed_count": completed_count,
        "ready_count": ready_count,
        "all_ready": bool(
            ready_count == expected_count and batch.get("idea_record_id")
        ),
        "can_select": bool(
            ready_count > 0 and batch.get("status") != "selected"
        ),
        "selected_candidate_id": batch.get("selected_candidate_id"),
        "warning": batch.get("warning"),
    }
    return summary, slots


def script_snapshot_hash(script):
    """Return a stable hash for one frozen candidate payload."""
    if not isinstance(script, dict):
        raise ValueError("脚本快照格式无效")
    encoded = json.dumps(
        script,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def script_dialogue_segments(script):
    if not isinstance(script, dict):
        return []
    script_json = (
        script.get("script_json")
        if isinstance(script.get("script_json"), dict)
        else {}
    )
    delivery = (
        script_json.get("delivery_v2")
        if isinstance(script_json.get("delivery_v2"), dict)
        else script.get("delivery_v2")
        if isinstance(script.get("delivery_v2"), dict)
        else {}
    )
    segments = (
        script_json.get("dialogue_segments")
        or script.get("dialogue_segments")
        or delivery.get("dialogue_segments")
    )
    return json.loads(json.dumps(
        segments if isinstance(segments, list) else [],
        ensure_ascii=False,
    ))


def script_visual_brief(script):
    """Return one merchant-editable visual direction from a script snapshot."""
    if not isinstance(script, dict):
        return ""
    script_json = (
        script.get("script_json")
        if isinstance(script.get("script_json"), dict)
        else {}
    )

    def readable(value):
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, list):
            return "；".join(
                str(item).strip()
                for item in value
                if str(item or "").strip()
            )
        return ""

    for value in (
        script_json.get("source_visual_requirements"),
        script.get("visual_brief"),
        script.get("visual_hook"),
        script.get("world_setting"),
    ):
        result = readable(value)
        if result:
            return result[:600].rstrip()
    visuals = []
    for beat in script_json.get("visual_beats") or []:
        if not isinstance(beat, dict):
            continue
        visual = str(beat.get("visual") or "").strip()
        if visual and visual not in visuals:
            visuals.append(visual)
    return (
        "；".join(visuals)[:600].rstrip()
        or "以真实门店场景为主，画面随口播自然推进"
    )


def _creation_run_production_progress(job):
    """Expose only real, non-provider segment progress for one video job."""

    if not isinstance(job, dict):
        return None
    raw_segments = job.get("shot_jobs")
    raw_segments = raw_segments if isinstance(raw_segments, list) else []
    segments = []
    for fallback_index, shot in enumerate(raw_segments, 1):
        if not isinstance(shot, dict):
            continue
        try:
            index = int(shot.get("order") or fallback_index)
        except (TypeError, ValueError):
            index = fallback_index
        try:
            duration = int(shot.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0
        segments.append({
            "index": index,
            "duration_seconds": max(0, duration),
            "status": str(shot.get("status") or "queued"),
        })
    segments.sort(key=lambda item: item["index"])
    status = str(job.get("status") or "")
    generating_match = re.fullmatch(r"generating_shot_(\d+)", status)
    generating_segment = next(
        (
            item["index"] for item in segments
            if item["status"] == "generating"
        ),
        None,
    )
    current_segment = (
        int(generating_match.group(1))
        if generating_match else generating_segment
    )
    completed_segments = sum(
        1 for item in segments if item["status"] == "success"
    )
    if status == "success":
        phase = "completed"
        compose_status = "success"
    elif status == "cancelled":
        phase = "cancelled"
        compose_status = "cancelled"
    elif status == "composing":
        phase = "composing"
        compose_status = "generating"
    elif status in {"failed", "submission_ambiguous"}:
        phase = "failed"
        compose_status = (
            "failed"
            if job.get("failure_stage") == "composing"
            else "pending"
        )
    else:
        phase = "generating"
        compose_status = "pending"
    return {
        "phase": phase,
        "current_segment": current_segment,
        "total_segments": len(segments),
        "completed_segments": completed_segments,
        "segments": segments,
        "compose_status": compose_status,
    }


def public_creation_run_response(run, handler=None, include_scripts=False):
    if recover_creation_runs_for_script_batches(DB, now):
        save_db(DB)
    job = sync_creation_run_with_job(run) if run.get("job_id") else None
    safe_job = (
        handler.enrich_job(job)
        if handler is not None and job is not None
        else job
    )
    scripts = scripts_for_creation_run(run)
    store = store_by_id(run.get("store_id"))
    plan = next(
        (
            item for item in DB.get("video_plans", [])
            if item.get("user_id") == run.get("user_id")
            and (
                item.get("id") == run.get("video_plan_id")
                or item.get("creation_run_id") == run.get("id")
            )
            and item.get("status") != "invalidated"
        ),
        None,
    )
    assets = [
        item for item in DB.get("assets", [])
        if item.get("store_id") == run.get("store_id")
    ]
    history = build_creation_history(
        run,
        store=store,
        scripts=scripts,
        plan=plan,
        assets=assets,
        job=safe_job,
    )
    response = public_creation_run(
        run,
        job=safe_job,
        scripts=scripts if include_scripts else None,
    )
    selected_snapshot = run.get("selected_script_snapshot") or {}
    response["role_reference_specs"] = role_specs_for_dialogue(
        script_dialogue_segments(selected_snapshot)
    ) if selected_snapshot else []
    script_batch, script_slots = creation_script_batch_progress(run)
    response["script_batch"] = script_batch
    response["script_slots"] = script_slots
    original_segments = run.get("selected_script_original_dialogue_segments")
    if run.get("selected_script_id") and not original_segments:
        selected_snapshot = run.get("selected_script_snapshot") or {}
        original_segments = script_dialogue_segments(selected_snapshot)
        if not original_segments:
            selected_index = run.get("selected_script_original_index")
            if not isinstance(selected_index, int):
                selected_index = run.get("selected_script_index")
            if (
                isinstance(selected_index, int)
                and 0 <= selected_index < len(scripts)
            ):
                original_segments = script_dialogue_segments(
                    scripts[selected_index]
                )
    if (
        run.get("selected_script_id")
        and isinstance(original_segments, list)
    ):
        response["script_edit"] = {
            "state": (
                "confirmed"
                if run.get("script_edit_confirmed_at")
                else "draft"
            ),
            "candidate_id": run.get("selected_script_id"),
            "script_index": run.get(
                "selected_script_original_index",
                run.get("selected_script_index", 0),
            ),
            "source_hash": (
                run.get("selected_script_original_hash")
                or run.get("selected_script_hash")
            ),
            "original_dialogue_segments": json.loads(json.dumps(
                original_segments,
                ensure_ascii=False,
            )),
            "final_dialogue_segments": (
                script_dialogue_segments(
                    run.get("selected_script_snapshot") or {},
                )
                if run.get("script_edit_confirmed_at")
                else None
            ),
            "original_visual_brief": (
                str(run.get("selected_script_original_visual_brief") or "").strip()
                or script_visual_brief(run.get("selected_script_snapshot") or {})
            ),
            "final_visual_brief": (
                script_visual_brief(run.get("selected_script_snapshot") or {})
                if run.get("script_edit_confirmed_at")
                else None
            ),
        }
    response["stage_index"] = int(history["stage_index"])
    response["step_details"] = history["step_details"]
    response["production_progress"] = _creation_run_production_progress(job)
    cancelability = creation_run_cancelability(run, job)
    response["cancelability"] = cancelability
    # Flat aliases keep older list clients simple while the structured field
    # remains the single public contract for reason codes.
    response["can_cancel"] = bool(cancelability["can_cancel"])
    response["cancel_message"] = cancelability["message"]
    return response


_GROUP_BUY_COCREATE_MESSAGE_ACTIONS = frozenset({
    "auto", "discuss", "rewrite",
})
_GROUP_BUY_COCREATE_APPLY_SECTIONS = frozenset({
    "dialogue", "visual", "meta",
})
_GROUP_BUY_COCREATE_CLIENT_MESSAGE_ID_RE = re.compile(
    r"^[A-Za-z0-9_-]{8,96}$"
)


def _group_buy_cocreate_message_action(body):
    """Validate the public chat intent before it reaches the domain service."""

    raw = (
        body.get("action")
        if "action" in body
        else body.get("intent", "auto")
    )
    if not isinstance(raw, str):
        raise GroupBuyCocreateError(
            "message_action_invalid",
            "共创操作 action 必须是字符串",
            status=400,
        )
    action = raw.strip().lower()
    if action not in _GROUP_BUY_COCREATE_MESSAGE_ACTIONS:
        raise GroupBuyCocreateError(
            "message_action_invalid",
            "共创操作只支持自动判断、讨论或明确改稿",
            status=422,
        )
    return action


def _group_buy_cocreate_apply_sections(body):
    """Return a de-duplicated apply scope; ``None`` keeps legacy full apply."""

    if "sections" not in body or body.get("sections") is None:
        return None
    raw_sections = body.get("sections")
    if not isinstance(raw_sections, list):
        raise GroupBuyCocreateError(
            "apply_sections_invalid",
            "同步范围 sections 必须是数组",
            status=400,
        )
    if not raw_sections:
        # The domain treats an explicit empty list like an omitted scope so
        # older clients keep their full-apply behavior.
        return []
    sections = []
    for section in raw_sections:
        if not isinstance(section, str):
            raise GroupBuyCocreateError(
                "apply_sections_invalid",
                "每个同步范围都必须是字符串",
                status=400,
            )
        if section not in _GROUP_BUY_COCREATE_APPLY_SECTIONS:
            raise GroupBuyCocreateError(
                "apply_sections_invalid",
                "同步范围只支持 dialogue、visual 或 meta",
                status=400,
            )
        if section not in sections:
            sections.append(section)
    return sections


def _group_buy_cocreate_confirmation_message(body):
    if "confirmation_message" not in body:
        return None
    raw = body.get("confirmation_message")
    if not isinstance(raw, str):
        raise GroupBuyCocreateError(
            "confirmation_message_invalid",
            "确认消息必须是字符串",
            status=400,
        )
    value = raw.strip()
    if not value or len(value) > 40:
        raise GroupBuyCocreateError(
            "confirmation_message_invalid",
            "确认消息长度必须在 1 到 40 个字符之间",
            status=400,
        )
    return value


def _group_buy_cocreate_client_message_id(body):
    if "client_message_id" not in body:
        return None
    raw = body.get("client_message_id")
    if not isinstance(raw, str):
        raise GroupBuyCocreateError(
            "client_message_id_invalid",
            "客户端消息标识必须是字符串",
            status=400,
        )
    value = raw.strip()
    if not _GROUP_BUY_COCREATE_CLIENT_MESSAGE_ID_RE.fullmatch(value):
        raise GroupBuyCocreateError(
            "client_message_id_invalid",
            "客户端消息标识格式无效",
            status=400,
        )
    return value


def _group_buy_cocreate_path_revision(body, path_revision_id):
    """Keep the URL revision authoritative and reject ambiguous requests."""

    path_revision_id = int(path_revision_id)
    if "revision_id" not in body:
        return path_revision_id
    raw = body.get("revision_id")
    if isinstance(raw, bool):
        raise GroupBuyCocreateError(
            "revision_id_mismatch",
            "路径与请求中的 AI 新稿版本不一致",
            status=400,
        )
    try:
        body_revision_id = int(raw)
    except (TypeError, ValueError) as exc:
        raise GroupBuyCocreateError(
            "revision_id_mismatch",
            "路径与请求中的 AI 新稿版本不一致",
            status=400,
        ) from exc
    if body_revision_id <= 0 or body_revision_id != path_revision_id:
        raise GroupBuyCocreateError(
            "revision_id_mismatch",
            "路径与请求中的 AI 新稿版本不一致",
            status=400,
        )
    return path_revision_id


def _submit_group_buy_cocreate_chat_operation(callback):
    """Run a persisted chat operation without holding the HTTP request open."""

    def runner():
        try:
            callback()
        except Exception as exc:
            # Expected model failures are already persisted by the service.
            # This catch only prevents an unexpected worker exception from
            # printing a full provider payload or terminating the server.
            print("GROUP_BUY_COCREATE_WORKER_ERROR", type(exc).__name__)

    worker = threading.Thread(
        target=runner,
        daemon=True,
        name="group-buy-cocreate-chat",
    )
    worker.start()
    return worker


def create_group_buy_cocreate_service(*, persist=True):
    """Bind the persisted co-create aggregate to the process-wide JSON DB."""

    generator = build_group_buy_cocreate_generator(
        chat_json_fn=text_chat_json,
        fallback=deterministic_cocreate_generator,
    )
    return GroupBuyCocreateService(
        sessions=DB.setdefault("group_buy_cocreate_sessions", []),
        messages=DB.setdefault("group_buy_cocreate_messages", []),
        revisions=DB.setdefault("group_buy_cocreate_revisions", []),
        creation_runs=DB.setdefault("creation_runs", []),
        persist=(lambda _state: save_db(DB)) if persist else None,
        ai_generator=generator,
        lock=LOCK,
        now_fn=now,
        submit_fn=_submit_group_buy_cocreate_chat_operation,
        retry_delay_fn=(
            lambda completed_attempt: 1.0
            if int(completed_attempt or 0) <= 1
            else 3.0
        ),
    )


def _group_buy_director_coin_cost(plan):
    total_duration = int((plan or {}).get("total_duration_seconds") or 0)
    # P0 only exposes durations covered by the current catalog (15–40s).
    return video_coin_cost_for_duration(total_duration)


def create_group_buy_director_service(*, persist=True):
    """Bind the AI-director aggregate to the same durable process DB."""

    ai_planner = build_group_buy_director_planner(
        chat_json_fn=text_chat_json,
    )

    return GroupBuyDirectorService(
        plans=DB.setdefault("group_buy_director_plans", []),
        cost_fn=_group_buy_director_coin_cost,
        ai_planner=ai_planner,
        persist=(lambda _state: save_db(DB)) if persist else None,
        lock=LOCK,
        now_fn=now,
    )


def public_group_buy_cocreate_response(result, handler=None):
    """Add the live CreationRun stage without exposing private provider facts."""

    response = json.loads(json.dumps(result or {}, ensure_ascii=False))
    session = response.get("session") if isinstance(response.get("session"), dict) else {}
    session_id = int(session.get("id") or 0)
    session_owner_id = int(session.get("user_id") or 0)
    if not session_owner_id and session_id:
        session_owner_id = int(next(
            (
                item.get("user_id")
                for item in DB.get("group_buy_cocreate_sessions", [])
                if int(item.get("id") or 0) == session_id
            ),
            0,
        ) or 0)
    director_record = max(
        (
            item for item in DB.get("group_buy_director_plans", [])
            if int(item.get("session_id") or 0) == session_id
            and int(item.get("user_id") or 0) == session_owner_id
            and item.get("status") != "superseded"
        ),
        key=lambda item: int(item.get("id") or 0),
        default=None,
    )
    if director_record:
        public_plan = create_group_buy_director_service().get_plan(
            user_id=director_record.get("user_id"),
            plan_id=director_record.get("id"),
        )
        response["director_plan"] = public_plan["director_plan"]
        effective_roles, adapter_warnings = _cocreate_director_asset_adapter(
            public_plan["execution_plan"].get("required_asset_roles")
        )
        public_execution_plan = json.loads(json.dumps(
            public_plan["execution_plan"], ensure_ascii=False,
        ))
        public_execution_plan["effective_required_asset_roles"] = (
            effective_roles
        )
        public_execution_plan["adapter_warnings"] = adapter_warnings
        response["execution_plan"] = public_execution_plan
        response["director_adapter_warnings"] = adapter_warnings
        try:
            response["production_preparation"] = (
                _public_group_buy_production_preparation(
                    session_owner_id,
                    director_record,
                )
            )
        except (GroupBuyCocreateError, GroupBuyDirectorError, ValueError) as exc:
            response["production_preparation"] = {
                "status": "blocked",
                "script_revision_id": director_record.get(
                    "script_revision_id"
                ),
                "script_hash": director_record.get("script_hash"),
                "plan_id": director_record.get("id"),
                "plan_version": director_record.get("version"),
                "plan_hash": (
                    director_record.get("execution_plan") or {}
                ).get("plan_hash"),
                "material_requirements": {
                    "version": 1,
                    "requirements": [],
                    "voice": {
                        "required": False,
                        "candidates": [],
                    },
                },
                "selection": None,
                "material_arrangement": None,
                "quote": None,
                "disabled": True,
                "error_code": getattr(
                    exc, "code", "material_requirements_invalid"
                ),
                "error": str(exc),
            }
    else:
        response["director_plan"] = None
        response["execution_plan"] = None
        response["director_adapter_warnings"] = []
        response["production_preparation"] = None
    run_id = int(session.get("creation_run_id") or 0)
    if not run_id:
        handoff = response.get("handoff")
        if isinstance(handoff, dict):
            handoff["creation_run_id"] = None
        return response
    run = next(
        (
            item for item in DB.get("creation_runs", [])
            if item.get("id") == run_id
            and item.get("user_id") == session.get("user_id")
        ),
        None,
    )
    if not run:
        response["handoff"] = {
            "creation_run_id": run_id,
            "stage": "failed",
            "status": "failed",
            "progress": 0,
            "message": "关联的成片任务不存在，请联系平台处理",
            "error": "关联的成片任务不存在",
        }
        return response
    public_run = public_creation_run_response(run, handler, include_scripts=True)
    progress = public_run.get("stage_progress") or {}
    job = public_run.get("job") if isinstance(public_run.get("job"), dict) else {}
    result_url = str(
        job.get("final_video_url")
        or job.get("result_video_url")
        or job.get("result_url")
        or ""
    ).strip()
    response["creation_run"] = public_run
    response["handoff"] = {
        "creation_run_id": run_id,
        "stage": run.get("status"),
        "status": run.get("status"),
        "progress": int(progress.get("percent") or 0),
        "message": str(
            (run.get("required_action") or {}).get("message")
            or progress.get("label")
            or "成片任务正在准备"
        ),
        "missing_assets": list(
            (run.get("asset_plan_snapshot") or {}).get("missing_assets") or []
        ),
        "video_url": result_url or None,
        "error": str(run.get("error_message") or "") or None,
    }
    return response


def _creation_run_resume_path(run):
    required_path = str(
        ((run or {}).get("required_action") or {}).get("path") or ""
    ).strip()
    if required_path.startswith("/") and not required_path.startswith("//"):
        return required_path
    session_id = int((run or {}).get("group_buy_cocreate_session_id") or 0)
    if session_id:
        return f"/group-buy/ai/{session_id}"
    return "/create/production"


def _creation_run_active_details(run):
    run_id = int((run or {}).get("id") or 0)
    return {
        "active_run_id": run_id,
        "blocking_run": {
            "id": run_id,
            "store_id": (run or {}).get("store_id"),
            "status": str((run or {}).get("status") or ""),
            "task_path": f"/jobs?run={run_id}",
            "resume_path": _creation_run_resume_path(run),
        },
    }


def _group_buy_cocreate_context(user, store_id, offer_id):
    try:
        store_id = int(store_id or 0)
        offer_id = int(offer_id or 0)
    except (TypeError, ValueError) as exc:
        raise GroupBuyCocreateError(
            "confirmed_context_invalid",
            "门店或团购项目编号无效",
            status=400,
        ) from exc
    store = next(
        (
            item for item in DB.get("stores", [])
            if item.get("id") == store_id
            and item.get("user_id") == user.get("id")
        ),
        None,
    )
    offer = next(
        (
            item for item in DB.get("store_offers", [])
            if item.get("id") == offer_id
            and store
            and item.get("store_id") == store.get("id")
            and item.get("status", "active") == "active"
        ),
        None,
    )
    if not store or not offer:
        raise GroupBuyCocreateError(
            "confirmed_context_not_found",
            "门店或团购项目不存在、已停用或不属于当前账号",
            status=404,
        )
    return store, offer


def _group_buy_cocreate_confirmation(user, store, offer):
    return {
        "schema_version": 1,
        "kind": "group_buy_workspace_confirmation",
        "status": "confirmed",
        "domain": "group_buy_lead_generation",
        "user_id": user["id"],
        "store": json.loads(json.dumps(store, ensure_ascii=False)),
        "offer": json.loads(json.dumps(offer, ensure_ascii=False)),
        "preset_context": build_creation_run_preset_context(store, offer),
    }


def _cocreate_director_asset_adapter(required_roles):
    """Map director vocabulary onto the material roles this flow can honor."""

    supported = []
    warnings = []
    for raw_role in required_roles if isinstance(required_roles, list) else []:
        role = str(raw_role or "").strip().lower()
        if not role:
            continue
        if any(token in role for token in ("person", "character", "actor")):
            if "person" not in supported:
                supported.append("person")
            continue
        if "voice" in role or "audio" in role:
            if "voice" not in supported:
                supported.append("voice")
            continue
        if any(token in role for token in ("product", "equipment", "instrument")):
            if "product" not in supported:
                supported.append("product")
            continue
        if any(token in role for token in ("scene", "store", "interior", "detail", "room")):
            if "scene" not in supported:
                supported.append("scene")
            continue
        if role not in {"person", "voice", "scene", "product"}:
            warnings.append(f"导演素材位 {role} 已按真实门店场景处理")
            if "scene" not in supported:
                supported.append("scene")
    if not supported:
        supported.append("scene")
    return supported, warnings


def _cocreate_candidate(handoff, execution_plan):
    draft = handoff.get("script_draft") or {}
    raw_segments = draft.get("dialogue_segments") or []
    raw_visual_beats = draft.get("visual_beats") or []
    raw_plan_segments = (
        execution_plan.get("segments")
        if isinstance(execution_plan, dict) else None
    )
    if not isinstance(raw_plan_segments, list) or not 1 <= len(raw_plan_segments) <= 3:
        raise GroupBuyCocreateError(
            "director_plan_invalid",
            "AI 导演方案需要包含 1 至 3 个可生成片段",
        )
    try:
        total_duration = int(execution_plan.get("total_duration_seconds") or 0)
        durations = [int(row.get("duration_seconds") or 0) for row in raw_plan_segments]
    except (AttributeError, TypeError, ValueError) as exc:
        raise GroupBuyCocreateError(
            "director_plan_invalid",
            "AI 导演方案中的片段时长无效",
        ) from exc
    if (
        not 15 <= total_duration <= 40
        or int(draft.get("target_duration") or 0) != total_duration
        or any(duration < 4 or duration > 15 for duration in durations)
        or sum(durations) != total_duration
    ):
        raise GroupBuyCocreateError(
            "director_plan_invalid",
            "AI 导演方案的总时长或片段时长无效",
        )

    # The confirmed creative draft owns the semantic material needs.  A
    # director planner may add technical roles, but it must not silently drop
    # a confirmed person or voice requirement while deciding clip boundaries.
    draft_requirements = (
        draft.get("asset_requirements")
        if isinstance(draft.get("asset_requirements"), dict) else {}
    )
    combined_required_roles = []
    for role in [
        *(execution_plan.get("required_asset_roles") or []),
        *(draft_requirements.get("required_asset_roles") or []),
    ]:
        normalized_role = str(role or "").strip()
        if normalized_role and normalized_role not in combined_required_roles:
            combined_required_roles.append(normalized_role)
    adapted_assets, adapter_warnings = _cocreate_director_asset_adapter(
        combined_required_roles
    )
    person_required = "person" in adapted_assets
    voice_required = "voice" in adapted_assets
    image_asset_roles = [
        role for role in adapted_assets
        if role in {"person", "scene", "product"}
    ]
    segments = []
    for index, row in enumerate(raw_segments, 1):
        try:
            start = int(row.get("start"))
            end = int(row.get("end"))
        except (TypeError, ValueError) as exc:
            raise GroupBuyCocreateError(
                "confirmed_dialogue_timeline_invalid",
                "已确认口播缺少有效时间，请返回共创页重新确认",
            ) from exc
        if start < 0 or end <= start or end > total_duration:
            raise GroupBuyCocreateError(
                "confirmed_dialogue_timeline_invalid",
                "已确认口播时间超出成片范围，请返回共创页重新确认",
            )
        segments.append({
            "segment_id": str(row.get("segment_id") or f"line_{index}"),
            "speaker_role": "店长" if person_required else "门店画外音",
            "visibility": "on_screen" if person_required else "voice_over",
            "exact_text": str(row.get("exact_text") or "").strip(),
            "delivery": "自然、真诚、清楚，不夸大",
            "start": start,
            "end": end,
            "start_at_hint": start,
        })
    full_dialogue = "".join(row["exact_text"] for row in segments)
    planned_dialogue = "".join(
        str(row.get("dialogue") or "") for row in raw_plan_segments
    )
    if not full_dialogue or planned_dialogue != full_dialogue:
        raise GroupBuyCocreateError(
            "director_dialogue_conflict",
            "AI 导演方案没有完整保留已确认台词，请重新规划",
        )

    visual_brief = str(draft.get("visual_brief") or "").strip()
    if not isinstance(raw_visual_beats, list) or not raw_visual_beats:
        raise GroupBuyCocreateError(
            "confirmed_visual_timeline_invalid",
            "已确认脚本缺少画面分镜，请返回共创页重新确认",
        )
    beat_ids = [
        str(row.get("id") or f"visual-{index}")
        for index, row in enumerate(raw_visual_beats, 1)
        if isinstance(row, dict)
    ]

    requirements = []
    if person_required:
        requirements.append({
            "requirement_id": "brand_person",
            "label": "出镜店长人物",
            "purpose": "锁定店长身份，并在需要人物的画面中保持一致",
            "allowed_asset_kinds": ["person"],
            "count": 1,
            "required": True,
            "used_by_visual_beats": beat_ids,
            # Empty means every compatible same-store asset is selectable.
            "evidence_asset_ids": [],
        })
    if "scene" in adapted_assets:
        requirements.append({
            "requirement_id": "store_scene",
            "label": "真实门店场景",
            "purpose": "承接已确认脚本的门店与服务氛围",
            "allowed_asset_kinds": ["scene"],
            "count": 1,
            "required": True,
            "used_by_visual_beats": beat_ids,
            # Never let an old evidence id hide other valid same-store scenes.
            "evidence_asset_ids": [],
        })
    if "product" in adapted_assets:
        requirements.append({
            "requirement_id": "product_reference",
            "label": "真实产品或仪器",
            "purpose": "只在导演方案明确需要时承接真实产品或仪器外观",
            "allowed_asset_kinds": ["product"],
            "count": 1,
            "required": True,
            "used_by_visual_beats": beat_ids,
            "evidence_asset_ids": [],
        })

    beats = []
    previous_visual_end = 0
    for index, raw_beat in enumerate(raw_visual_beats, 1):
        if not isinstance(raw_beat, dict):
            raise GroupBuyCocreateError(
                "confirmed_visual_timeline_invalid",
                "已确认画面分镜格式无效，请返回共创页重新确认",
            )
        try:
            start = int(raw_beat.get("start"))
            end = int(raw_beat.get("end"))
        except (TypeError, ValueError) as exc:
            raise GroupBuyCocreateError(
                "confirmed_visual_timeline_invalid",
                "已确认画面分镜缺少有效时间，请返回共创页重新确认",
            ) from exc
        if start != previous_visual_end or end <= start or end > total_duration:
            raise GroupBuyCocreateError(
                "confirmed_visual_timeline_invalid",
                "已确认画面分镜没有连续覆盖整条成片",
            )
        beat_id = str(raw_beat.get("id") or f"visual-{index}")
        dialogue_ids = [
            row["segment_id"]
            for row in segments
            if row["start"] < end and row["end"] > start
        ]
        roles = [
            str(value)
            for value in raw_beat.get("reference_roles") or []
            if str(value or "").strip()
        ]
        beats.append({
            "id": beat_id,
            "beat_id": beat_id,
            "title": str(raw_beat.get("title") or f"画面 {index}"),
            "start": start,
            "end": end,
            "start_seconds": start,
            "end_seconds": end,
            "purpose": str(raw_beat.get("title") or f"画面 {index}"),
            "visual": str(raw_beat.get("visual") or "").strip(),
            "action": str(raw_beat.get("action") or "").strip(),
            "primary_action": str(raw_beat.get("action") or "").strip(),
            "camera": str(raw_beat.get("camera") or "").strip(),
            "reference_roles": roles,
            "dialogue_segment_ids": dialogue_ids,
            "sound_continuity": (
                "按已确认口播时间自然承接"
                if dialogue_ids else "自然环境声与停顿"
            ),
            "asset_requirement_ids": [
                item["requirement_id"] for item in requirements
            ],
        })
        previous_visual_end = end
    if previous_visual_end != total_duration:
        raise GroupBuyCocreateError(
            "confirmed_visual_timeline_invalid",
            "已确认画面分镜没有覆盖到成片结尾",
        )

    shots = []
    elapsed = 0
    for index, (row, duration) in enumerate(
        zip(raw_plan_segments, durations), 1
    ):
        try:
            shot_start = int(row.get("start_seconds", elapsed))
            shot_end = int(row.get("end_seconds", shot_start + duration))
        except (TypeError, ValueError) as exc:
            raise GroupBuyCocreateError(
                "director_plan_invalid",
                "AI 导演方案中的技术片段时间无效",
            ) from exc
        if shot_start != elapsed or shot_end - shot_start != duration:
            raise GroupBuyCocreateError(
                "director_plan_invalid",
                "AI 导演技术片段没有连续覆盖成片",
            )
        dialogue_ids = [
            segment["segment_id"]
            for segment in segments
            if segment["start"] < shot_end and segment["end"] > shot_start
        ]
        overlapping_beats = [
            beat for beat in beats
            if beat["start"] < shot_end and beat["end"] > shot_start
        ]
        visual = str(row.get("visual_intent") or visual_brief).strip()
        transition = str(row.get("transition") or "hard_cut").strip()
        reference_strategy = str(
            row.get("reference_strategy") or "locked_assets"
        ).strip()
        local_timeline_beats = [{
            **beat,
            "source_visual_beat_id": beat["id"],
            "start_seconds": max(beat["start"], shot_start) - shot_start,
            "end_seconds": min(beat["end"], shot_end) - shot_start,
        } for beat in overlapping_beats]
        shots.append({
            "order": index,
            "duration": duration,
            "dialogue": str(row.get("dialogue") or ""),
            "dialogue_segment_ids": dialogue_ids,
            "visual_beat_ids": [beat["id"] for beat in overlapping_beats],
            "speaker_roles": (
                ["店长" if person_required else "门店画外音"]
                if row.get("dialogue") else []
            ),
            "audio_delivery": "on_screen" if person_required else "voice_over",
            "person_reference_policy": (
                "brand_staff" if person_required else "no_people"
            ),
            "visual": visual,
            "shot_type": "真实门店环境中景与细节",
            "character_action": (
                "选定店长按已确认画面完成自然动作并逐字口播"
                if person_required else
                "无人物出镜，镜头自然展示真实空间与服务细节"
            ),
            "opening_frame": (
                overlapping_beats[0]["visual"] if overlapping_beats else visual
            ),
            "task_action": "完成一个连续画面动作，不生成字幕、贴纸或可读屏幕文字",
            "camera_plan": "稳定推进或单一细节切换",
            "performance_note": (
                "锁定本段口播逐字说一次，不增删、不重复"
                if row.get("dialogue") else "本段为已确认静音空档，不新增口播"
            ),
            "timeline_beats": local_timeline_beats,
            "required_assets": list(image_asset_roles),
            "reference_roles": list(image_asset_roles),
            "source_policy": "generated_with_references",
            "storyboard_stage": "director_confirmed",
            "transition": transition,
            "continuity_reference_strategy": reference_strategy,
        })
        elapsed = shot_end

    script_id = (
        f"group-buy-cocreate-{handoff['session_id']}-"
        f"r{handoff['script_revision']}"
    )
    frozen_execution_plan = json.loads(json.dumps(
        execution_plan, ensure_ascii=False,
    ))
    frozen_execution_plan.update({
        "generation_mode": "multi_clip",
        "video_goal": "project_ad",
        "creation_mode": "standard",
        "adapter_asset_roles": list(adapted_assets),
        "adapter_warnings": list(adapter_warnings),
    })
    script_json = {
        "schema_version": 3,
        "script_id": script_id,
        "duration": total_duration,
        "duration_seconds": total_duration,
        "duration_target": total_duration,
        "generation_mode": "multi_clip",
        "content_mode": "boss_talk",
        "creation_mode": "standard",
        "presenter_mode": "deferred" if person_required else "none",
        "full_dialogue": full_dialogue,
        "script_text": full_dialogue,
        "dialogue_segments": segments,
        "visual_beats": beats,
        "visual_beats_stage": "cocreate_confirmed_creative_timeline",
        "creative_timeline": {
            "schema_version": 2,
            "target_duration": total_duration,
            "dialogue_segments": json.loads(json.dumps(
                segments, ensure_ascii=False,
            )),
            "visual_beats": json.loads(json.dumps(
                beats, ensure_ascii=False,
            )),
        },
        "asset_requirements": {
            "requirements": requirements,
            "required_asset_roles": list(adapted_assets),
            "voice_required": voice_required,
            "selection_guidance": (
                "选择已授权店长、参考声音和真实门店场景；确认费用后才提交生成。"
                if person_required else
                "选择参考声音和真实门店场景；确认费用后才提交生成。"
            ),
        },
        "source_visual_requirements": visual_brief,
        "cta": segments[-1]["exact_text"] if segments else "",
        "fact_refs": ["group_buy_cocreate_confirmed_facts"],
        "risk_notes": list(adapter_warnings),
        "subtitle_cues": [],
        "execution_plan": frozen_execution_plan,
        "production": {"generation_mode": "multi_clip"},
        "shots": shots,
        "bgm": {"track_id": None, "mood": "不使用 BGM，仅保留已确认口播与自然环境声"},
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
    return {
        "candidate_id": script_id,
        "route_id": "group_buy_ai_cocreate",
        "direction_type": "团购引流 AI 共创确认单稿",
        "direction_instruction": "严格使用商家确认台词，并按已确认导演方案分段生成",
        "title": str(draft.get("title") or "团购引流脚本"),
        "first_hook": segments[0]["exact_text"] if segments else "",
        "core_selling_point": segments[1]["exact_text"] if len(segments) > 1 else full_dialogue,
        "why_this_works": "先确认完整脚本，再由 AI 决定总时长、片段和衔接",
        "target_audience": "正在比较到店服务的人",
        "duration_tier": total_duration,
        "duration_seconds": total_duration,
        "generation_mode": "multi_clip",
        "content_mode": "boss_talk",
        "presenter_mode": "deferred" if person_required else "none",
        "creation_mode": "standard",
        "required_assets": list(adapted_assets),
        "director_adapter_warnings": list(adapter_warnings),
        "full_dialogue": full_dialogue,
        "dialogue_segments": json.loads(json.dumps(segments, ensure_ascii=False)),
        "visual_brief": visual_brief,
        "visual_beats": json.loads(json.dumps(beats, ensure_ascii=False)),
        "creative_timeline": json.loads(json.dumps(
            script_json["creative_timeline"], ensure_ascii=False,
        )),
        "asset_requirements": json.loads(json.dumps(script_json["asset_requirements"], ensure_ascii=False)),
        "execution_plan": frozen_execution_plan,
        "script_json": script_json,
    }


def _group_buy_digest(value):
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _group_buy_director_handoff(record):
    """Rebuild the detached confirmed input kept by the director aggregate."""

    return {
        "source_type": "group_buy_workspace",
        "session_id": int(record.get("session_id") or 0),
        "user_id": int(record.get("user_id") or 0),
        "script_revision": int(record.get("script_revision") or 0),
        "script_revision_id": int(record.get("script_revision_id") or 0),
        "script_hash": record.get("script_hash"),
        "facts_digest": record.get("facts_digest"),
        "script_draft": json.loads(json.dumps(
            record.get("script_draft_snapshot") or {}, ensure_ascii=False,
        )),
        "locked_context": json.loads(json.dumps(
            record.get("locked_context_snapshot") or {}, ensure_ascii=False,
        )),
        "confirmed_at": record.get("created_at") or now(),
    }


def _group_buy_material_asset_plan(record):
    handoff = _group_buy_director_handoff(record)
    candidate = _cocreate_candidate(
        handoff,
        record.get("execution_plan") or {},
    )
    asset_plan = build_asset_plan(
        candidate.get("script_json") or {},
        selected_idea=candidate,
        video_goal="store_traffic",
        ad_kind="project",
        creation_mode="standard",
        presenter_preference=(
            "auto" if candidate.get("presenter_mode") == "deferred"
            else candidate.get("presenter_mode") or "none"
        ),
    )
    asset_plan = _creation_asset_plan_for_selection({
        "asset_plan": asset_plan,
        "script_json": candidate.get("script_json") or {},
        "presenter_mode": candidate.get("presenter_mode"),
    })
    # The confirmed creative draft owns these slots.  Old evidence ids are
    # never allowed to hide another compatible asset from the same store.
    for requirement in asset_plan.get("requirements") or []:
        if isinstance(requirement, dict):
            requirement["evidence_asset_ids"] = []
    return candidate, asset_plan


def _scene_roles_for_group_buy_requirement(requirement, candidate):
    beat_ids = set(requirement.get("used_by_visual_beats") or [])
    beats = (candidate.get("script_json") or {}).get("visual_beats") or []
    relevant = [
        item for item in beats
        if isinstance(item, dict)
        and (not beat_ids or item.get("id") in beat_ids)
    ]
    corpus = "；".join(
        str(value or "")
        for item in relevant
        for value in (
            item.get("title"), item.get("visual"), item.get("action")
        )
    ) + "；" + str(requirement.get("purpose") or "")
    if any(term in corpus for term in ("门头", "外立面", "街景", "店外", "招牌")):
        return ["storefront"]
    if any(term in corpus for term in ("前台", "接待台", "大厅")):
        return ["front_desk", "lounge", "other"]
    if any(term in corpus for term in ("休息区", "等候区", "休闲区")):
        return ["lounge", "front_desk", "other"]
    if any(term in corpus for term in (
        "护理", "项目房", "服务过程", "操作", "理疗床", "按摩床", "仪器",
    )):
        return [
            "service_room", "service_process", "equipment", "product", "other",
        ]
    # A generic interior requirement deliberately excludes storefront: a
    # facade cannot stand in for an interior scene unless the script says so.
    return [
        "front_desk", "lounge", "service_room", "service_process",
        "equipment", "product", "other",
    ]


def _person_disabled_code(message):
    text_value = str(message or "")
    if "授权" in text_value:
        return "person_consent_required"
    if "认证" in text_value:
        return "person_verification_required"
    if "火山素材" in text_value or "绑定" in text_value:
        return "person_provider_binding_required"
    return "person_unavailable"


def _group_buy_material_delivery(asset):
    """Check non-network scene readiness before quote/final can freeze it."""

    profile = model_profile_for_id()
    provider_name = str(profile.get("provider") or "local").lower()
    if provider_name not in {"seedance", "volcengine", "ark"}:
        local_path = local_upload_path(asset.get("url", ""), UPLOADS)
        ready = bool(
            str(asset.get("volcengine_asset_id") or "").strip()
            or (
                asset.get("storage_provider") == "tos"
                and asset.get("storage_status") == "ready"
                and str(asset.get("storage_key") or "").strip()
            )
            or str(asset.get("public_url") or "").startswith("https://")
            or (local_path and local_path.is_file())
        )
        return {
            "ready": ready,
            "message": (
                "素材可用于当前本地视频模型"
                if ready else "本地图片文件不存在或素材尚未准备好"
            ),
            "method": "local_profile",
        }
    provider = SeedanceVideoProvider(profile)
    return delivery_for_asset(
        asset,
        provider.asset_base_url,
        UPLOADS,
        live_check=False,
        timeout=4,
        resolve_reference=False,
    )


def _group_buy_material_candidates(user_id, store_id, candidate, asset_plan):
    image_requirements = []
    store = store_by_id(store_id) or {}
    for requirement in asset_plan.get("requirements") or []:
        if not isinstance(requirement, dict):
            continue
        allowed_kinds = list(requirement.get("allowed_asset_kinds") or [])
        allowed_scene_roles = (
            _scene_roles_for_group_buy_requirement(requirement, candidate)
            if "scene" in allowed_kinds else []
        )
        options = []
        for asset in DB.get("assets", []):
            if (
                asset.get("store_id") != store_id
                or asset.get("kind") not in allowed_kinds
            ):
                continue
            disabled = asset.get("status", "normal") != "normal"
            error_code = "material_asset_inactive" if disabled else None
            error = "素材已失效" if disabled else ""
            if not disabled and asset.get("kind") == "person":
                mode = "platform" if asset.get("is_platform_asset") else "own"
                try:
                    _validate_presenter_asset(store, asset, mode)
                except (CreationRunStageError, ValueError) as exc:
                    disabled = True
                    error_code = _person_disabled_code(exc)
                    error = str(exc)
            if not disabled and asset.get("kind") == "scene":
                delivery = _group_buy_material_delivery(asset)
                if not delivery.get("ready"):
                    disabled = True
                    error_code = "material_asset_unavailable"
                    error = str(
                        delivery.get("message") or "场景素材暂时不可用"
                    )
            compatibility = None
            compatibility_warning = ""
            if asset.get("kind") == "scene":
                compatibility = (
                    "recommended"
                    if str(asset.get("scene_role") or "other")
                    in allowed_scene_roles
                    else "manual_override"
                )
                if compatibility == "manual_override":
                    compatibility_warning = (
                        "场景标签与当前画面不完全匹配，仍可手动使用"
                    )
            options.append({
                "asset": public_asset(asset),
                "disabled": bool(disabled),
                "error_code": error_code,
                "error": error,
                "compatibility": compatibility,
                "compatibility_warning": compatibility_warning,
            })
        image_requirements.append({
            **json.loads(json.dumps(requirement, ensure_ascii=False)),
            "allowed_scene_roles": allowed_scene_roles,
            "candidates": options,
        })

    voice_required = "voice" in (
        (candidate.get("script_json") or {}).get("asset_requirements", {})
        .get("required_asset_roles", [])
    )
    voice_options = []
    for record in DB.get("voice_assets", []):
        if (
            record.get("user_id") != user_id
            or record.get("store_id") != store_id
        ):
            continue
        disabled = False
        error_code = None
        error = ""
        try:
            create_voice_asset_service().select_voice_asset(
                user_id=user_id,
                store_id=store_id,
                voice_asset_id=record.get("id"),
            )
        except VoiceAssetError as exc:
            disabled = True
            error_code = "voice_asset_unavailable"
            error = str(exc)
        voice_options.append({
            "asset": public_voice_asset(record),
            "disabled": disabled,
            "error_code": error_code,
            "error": error,
        })
    return {
        "version": 1,
        "requirements": image_requirements,
        "voice": {
            "requirement_id": "reference_voice",
            "label": "参考声音",
            "required": voice_required,
            "candidates": voice_options,
        },
    }


def _group_buy_material_arrangement(
    user_id,
    record,
    candidate,
    available,
    *,
    selection=None,
):
    """Align material recommendations to the confirmed technical segments."""

    selection = selection if isinstance(selection, dict) else {}
    requirements = available.get("requirements") or []
    person_options = []
    scene_options = []
    for requirement in requirements:
        if not isinstance(requirement, dict):
            continue
        kinds = requirement.get("allowed_asset_kinds") or []
        if "person" in kinds:
            person_options.extend(requirement.get("candidates") or [])
        if "scene" in kinds:
            scene_options.extend(requirement.get("candidates") or [])
    script_json = candidate.get("script_json") or {}
    required_roles = (
        (script_json.get("asset_requirements") or {}).get(
            "required_asset_roles"
        ) or []
    )
    adapted_roles = _cocreate_director_asset_adapter(required_roles)[0]
    return build_material_arrangement(
        plan_hash=(record.get("execution_plan") or {}).get("plan_hash") or "",
        execution_segments=(record.get("execution_plan") or {}).get(
            "segments"
        ) or [],
        visual_beats=script_json.get("visual_beats") or [],
        dialogue_segments=script_json.get("dialogue_segments") or [],
        person_required="person" in adapted_roles,
        voice_required="voice" in required_roles,
        scene_required="scene" in adapted_roles,
        person_options=person_options,
        voice_options=(available.get("voice") or {}).get("candidates") or [],
        scene_options=scene_options,
        selected_person_asset_id=selection.get("person_asset_id"),
        selected_voice_asset_id=selection.get("voice_asset_id"),
        selected_scene_assignments=selection.get(
            "segment_scene_assignments"
        ) or [],
    )


def _group_buy_material_error(code, message, *, field=None, details=None):
    payload = {"disabled": True}
    if field:
        payload["field"] = field
    if isinstance(details, dict):
        payload.update(details)
    raise GroupBuyCocreateError(
        code,
        message,
        status=409,
        details=payload,
    )


def _selected_material_asset_snapshot(asset):
    fields = (
        "id", "store_id", "kind", "name", "url", "public_url", "status",
        "scene_role",
        "consent_checked", "is_platform_asset", "asset_origin",
        "verification_request_id", "verified_bound_at", "volcengine_asset_id",
        "storage_provider", "storage_status", "storage_key", "storage_etag",
    )
    return {
        key: json.loads(json.dumps(asset.get(key), ensure_ascii=False))
        for key in fields if key in asset
    }


def _group_buy_scene_assignment_values(raw_assignment):
    """Normalize one explicit per-segment scene-reference decision.

    Older clients sent only a positive ``scene_asset_id``.  New clients may
    explicitly opt a segment out with either ``use_scene_reference=false`` or
    a present JSON-null ``scene_asset_id``.  Omitting the whole assignment is
    deliberately handled by the caller as an incomplete selection.
    """

    if not isinstance(raw_assignment, dict):
        raise ValueError("逐片段场景分配格式无效")
    try:
        segment_index = int(
            raw_assignment.get("segment_index")
            or raw_assignment.get("shot_order")
            or 0
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("逐片段场景分配格式无效") from exc
    has_scene_asset_id = "scene_asset_id" in raw_assignment
    raw_scene_asset_id = raw_assignment.get("scene_asset_id")
    if raw_scene_asset_id is None and has_scene_asset_id:
        scene_asset_id = None
    else:
        try:
            scene_asset_id = int(raw_scene_asset_id or 0) or None
        except (TypeError, ValueError) as exc:
            raise ValueError("逐片段场景分配格式无效") from exc
    if "use_scene_reference" in raw_assignment:
        use_scene_reference = raw_assignment.get("use_scene_reference")
        if not isinstance(use_scene_reference, bool):
            raise ValueError("逐片段场景分配格式无效")
    elif has_scene_asset_id:
        use_scene_reference = scene_asset_id is not None
    else:
        raise ValueError("逐片段场景分配格式无效")
    if (
        segment_index <= 0
        or (use_scene_reference and not scene_asset_id)
        or (not use_scene_reference and scene_asset_id is not None)
    ):
        raise ValueError("逐片段场景分配格式无效")
    return segment_index, use_scene_reference, scene_asset_id


def _compile_group_buy_material_selection(user, record, raw_selection):
    candidate, asset_plan = _group_buy_material_asset_plan(record)
    selection = raw_selection if isinstance(raw_selection, dict) else {}
    raw_bindings = selection.get("bindings")
    raw_bindings = list(raw_bindings) if isinstance(raw_bindings, list) else []
    person_requirement = next(
        (
            item for item in asset_plan.get("requirements") or []
            if "person" in (item.get("allowed_asset_kinds") or [])
        ),
        None,
    )
    scene_requirement = next(
        (
            item for item in asset_plan.get("requirements") or []
            if "scene" in (item.get("allowed_asset_kinds") or [])
        ),
        None,
    )
    try:
        person_asset_id = int(selection.get("person_asset_id") or 0) or None
    except (TypeError, ValueError):
        _group_buy_material_error(
            "person_asset_invalid", "人物素材标识无效", field="person_asset_id"
        )
    if person_requirement and person_asset_id:
        person_binding_ids = []
        for item in raw_bindings:
            if (
                not isinstance(item, dict)
                or str(item.get("requirement_id") or "")
                != str(person_requirement.get("requirement_id") or "")
            ):
                continue
            values = item.get("asset_ids")
            if not isinstance(values, list):
                values = [item.get("asset_id")]
            for value in values:
                try:
                    binding_id = int(value or 0)
                except (TypeError, ValueError):
                    continue
                if binding_id > 0:
                    person_binding_ids.append(binding_id)
        if any(
            binding_id != person_asset_id
            for binding_id in person_binding_ids
        ):
            _group_buy_material_error(
                "person_binding_conflict",
                "人物选择与人物素材位绑定不一致，请重新选择",
                field="person_asset_id",
                details={
                    "person_asset_id": person_asset_id,
                    "binding_asset_ids": person_binding_ids,
                },
            )
    if person_requirement and person_asset_id and not any(
        str(item.get("requirement_id") or "")
        == str(person_requirement.get("requirement_id") or "")
        for item in raw_bindings if isinstance(item, dict)
    ):
        raw_bindings.insert(0, {
            "requirement_id": person_requirement.get("requirement_id"),
            "asset_id": person_asset_id,
        })
    if person_requirement and not person_asset_id:
        bound_person = next(
            (
                item for item in raw_bindings
                if isinstance(item, dict)
                and item.get("requirement_id")
                == person_requirement.get("requirement_id")
            ),
            {},
        )
        try:
            person_asset_id = int(bound_person.get("asset_id") or 0) or None
        except (TypeError, ValueError):
            person_asset_id = None
    locked_store_id = int(
        (record.get("locked_context_snapshot") or {}).get("store", {}).get("id")
        or 0
    )

    plan_segments = [
        item for item in (record.get("execution_plan") or {}).get(
            "segments"
        ) or []
        if isinstance(item, dict)
    ]
    expected_segment_indices = {
        int(item.get("index") or index)
        for index, item in enumerate(plan_segments, 1)
    }
    raw_segment_assignments = selection.get("segment_scene_assignments")
    if raw_segment_assignments is None and scene_requirement:
        legacy_scene_id = None
        for binding in raw_bindings:
            if (
                not isinstance(binding, dict)
                or str(binding.get("requirement_id") or "")
                != str(scene_requirement.get("requirement_id") or "")
            ):
                continue
            values = binding.get("asset_ids")
            if not isinstance(values, list):
                values = [binding.get("asset_id")]
            for value in values:
                try:
                    legacy_scene_id = int(value or 0) or None
                except (TypeError, ValueError):
                    legacy_scene_id = None
                if legacy_scene_id:
                    break
            if legacy_scene_id:
                break
        if legacy_scene_id:
            raw_segment_assignments = [
                {
                    "segment_index": segment_index,
                    "use_scene_reference": True,
                    "scene_asset_id": legacy_scene_id,
                }
                for segment_index in sorted(expected_segment_indices)
            ]
    if raw_segment_assignments is None:
        raw_segment_assignments = []
    if not isinstance(raw_segment_assignments, list):
        _group_buy_material_error(
            "segment_scene_assignments_invalid",
            "逐片段场景分配格式无效",
            field="segment_scene_assignments",
        )
    segment_assignment_by_index = {}
    for raw_assignment in raw_segment_assignments:
        try:
            (
                segment_index,
                use_scene_reference,
                scene_asset_id,
            ) = _group_buy_scene_assignment_values(raw_assignment)
        except ValueError:
            _group_buy_material_error(
                "segment_scene_assignments_invalid",
                "逐片段场景分配必须明确选择场景图或不使用场景图",
                field="segment_scene_assignments",
            )
        if segment_index in segment_assignment_by_index:
            _group_buy_material_error(
                "segment_scene_assignment_duplicate",
                "同一个生成片段只能选择一张主场景图",
                field="segment_scene_assignments",
                details={"segment_index": segment_index},
            )
        segment_assignment_by_index[segment_index] = {
            "segment_index": segment_index,
            "use_scene_reference": use_scene_reference,
            "scene_asset_id": scene_asset_id,
        }
    if scene_requirement:
        unknown_segments = (
            set(segment_assignment_by_index) - expected_segment_indices
        )
        missing_segments = (
            expected_segment_indices - set(segment_assignment_by_index)
        )
        if unknown_segments or missing_segments:
            _group_buy_material_error(
                "segment_scene_assignments_incomplete",
                "请为每个生成片段各选择一张主场景图",
                field="segment_scene_assignments",
                details={
                    "missing_segment_indices": sorted(missing_segments),
                    "unknown_segment_indices": sorted(unknown_segments),
                },
            )
    elif segment_assignment_by_index:
        _group_buy_material_error(
            "segment_scene_assignments_unexpected",
            "当前脚本不需要门店场景图",
            field="segment_scene_assignments",
        )

    assets_by_id = {
        int(item.get("id") or 0): item
        for item in DB.get("assets", []) if isinstance(item, dict)
    }
    normalized_segment_assignments = []
    for segment_index in sorted(segment_assignment_by_index):
        normalized_assignment = segment_assignment_by_index[segment_index]
        scene_asset_id = normalized_assignment["scene_asset_id"]
        if not normalized_assignment["use_scene_reference"]:
            normalized_segment_assignments.append({
                "segment_index": segment_index,
                "use_scene_reference": False,
                "scene_asset_id": None,
            })
            continue
        scene_asset = assets_by_id.get(scene_asset_id)
        if (
            not scene_asset
            or int(scene_asset.get("store_id") or 0) != locked_store_id
        ):
            _group_buy_material_error(
                "material_asset_not_owned",
                "所选场景不属于当前门店",
                field="segment_scene_assignments",
                details={
                    "segment_index": segment_index,
                    "asset_id": scene_asset_id,
                },
            )
        if scene_asset.get("kind") != "scene":
            _group_buy_material_error(
                "segment_scene_asset_kind_invalid",
                "逐片段场景只能选择场景素材",
                field="segment_scene_assignments",
                details={
                    "segment_index": segment_index,
                    "asset_id": scene_asset_id,
                },
            )
        if scene_asset.get("status", "normal") != "normal":
            _group_buy_material_error(
                "material_asset_inactive",
                "所选场景已经失效，请重新选择",
                field="segment_scene_assignments",
                details={
                    "segment_index": segment_index,
                    "asset_id": scene_asset_id,
                },
            )
        if not any(str(scene_asset.get(field) or "").strip() for field in (
            "url", "public_url", "volcengine_asset_id", "storage_key",
        )):
            _group_buy_material_error(
                "material_asset_unavailable",
                "所选场景缺少可用图片，请重新上传",
                field="segment_scene_assignments",
                details={
                    "segment_index": segment_index,
                    "asset_id": scene_asset_id,
                },
            )
        delivery = _group_buy_material_delivery(scene_asset)
        if not delivery.get("ready"):
            _group_buy_material_error(
                "material_asset_unavailable",
                str(
                    delivery.get("message")
                    or "所选场景暂时无法用于生成"
                ),
                field="segment_scene_assignments",
                details={
                    "segment_index": segment_index,
                    "asset_id": scene_asset_id,
                },
            )
        normalized_segment_assignments.append({
            "segment_index": segment_index,
            "use_scene_reference": True,
            "scene_asset_id": scene_asset_id,
        })

    referenced_segment_assignments = [
        item for item in normalized_segment_assignments
        if item.get("use_scene_reference")
    ]
    if scene_requirement and normalized_segment_assignments:
        scene_requirement_id = str(
            scene_requirement.get("requirement_id") or ""
        )
        raw_bindings = [
            item for item in raw_bindings
            if not isinstance(item, dict)
            or str(item.get("requirement_id") or "")
            != scene_requirement_id
        ]
        # The legacy binding contract needs one representative scene.  The
        # complete per-provider-request mapping remains separate below so the
        # global reference-image limit never collapses or rejects it.
        if referenced_segment_assignments:
            raw_bindings.append({
                "requirement_id": scene_requirement_id,
                "asset_id": referenced_segment_assignments[0][
                    "scene_asset_id"
                ],
            })
    for raw_binding in raw_bindings:
        if not isinstance(raw_binding, dict):
            continue
        raw_ids = raw_binding.get("asset_ids")
        if raw_ids is None:
            raw_ids = [raw_binding.get("asset_id")]
        for raw_id in raw_ids if isinstance(raw_ids, list) else []:
            try:
                selected_id = int(raw_id or 0)
            except (TypeError, ValueError):
                continue
            if selected_id <= 0:
                continue
            selected_record = next(
                (
                    item for item in DB.get("assets", [])
                    if int(item.get("id") or 0) == selected_id
                ),
                None,
            )
            if not selected_record or int(
                selected_record.get("store_id") or 0
            ) != locked_store_id:
                _group_buy_material_error(
                    "material_asset_not_owned",
                    "所选素材不属于当前门店",
                    field="bindings",
                    details={"asset_id": selected_id},
                )
            if selected_record.get("status", "normal") != "normal":
                _group_buy_material_error(
                    "material_asset_inactive",
                    "所选素材已经失效，请重新选择",
                    field="bindings",
                    details={"asset_id": selected_id},
                )
    binding_asset_plan = json.loads(json.dumps(
        asset_plan, ensure_ascii=False,
    ))
    if scene_requirement:
        # Per-segment decisions are now authoritative for the scene slot.  The
        # legacy binding keeps one representative positive scene when there
        # is one, but an all-"no image" decision must not require a dummy
        # asset merely to satisfy the old global slot.
        scene_requirement_id = str(
            scene_requirement.get("requirement_id") or ""
        )
        for requirement in binding_asset_plan.get("requirements") or []:
            if (
                isinstance(requirement, dict)
                and str(requirement.get("requirement_id") or "")
                == scene_requirement_id
            ):
                requirement["required"] = False
                break
    try:
        normalized_bindings = normalize_asset_bindings(
            binding_asset_plan,
            {"confirmed": True, "bindings": raw_bindings},
            assets=DB.get("assets", []),
            store_id=locked_store_id,
            max_reference_images=model_profile_for_id().get(
                "max_reference_images", 1,
            ),
        )
    except ValueError as exc:
        _group_buy_material_error(
            "material_binding_invalid",
            str(exc),
            field="bindings",
        )

    store_id = int(
        (record.get("locked_context_snapshot") or {}).get("store", {}).get("id")
        or 0
    )
    store = store_by_id(store_id) or {}
    assets_by_id = {
        int(item.get("id") or 0): item
        for item in DB.get("assets", []) if isinstance(item, dict)
    }
    selected_assets = []
    selected_person = None
    requirements_by_id = {
        str(item.get("requirement_id") or ""): item
        for item in asset_plan.get("requirements") or []
        if isinstance(item, dict)
    }
    for binding in normalized_bindings.get("bindings") or []:
        asset = assets_by_id.get(int(binding.get("asset_id") or 0))
        if not asset or asset.get("store_id") != store_id:
            _group_buy_material_error(
                "material_asset_not_owned",
                "所选素材不属于当前门店或已失效",
                field="bindings",
            )
        requirement = requirements_by_id.get(
            str(binding.get("requirement_id") or ""), {}
        )
        if asset.get("kind") == "person":
            mode = "platform" if asset.get("is_platform_asset") else "own"
            try:
                _validate_presenter_asset(store, asset, mode)
            except (CreationRunStageError, ValueError) as exc:
                _group_buy_material_error(
                    _person_disabled_code(exc),
                    str(exc),
                    field="person_asset_id",
                )
            selected_person = asset
        selected_assets.append(_selected_material_asset_snapshot(asset))
    if person_requirement and not selected_person:
        _group_buy_material_error(
            "person_asset_required",
            "这版脚本需要选择一位可用的店长人物",
            field="person_asset_id",
        )

    voice_required = "voice" in (
        (candidate.get("script_json") or {}).get("asset_requirements", {})
        .get("required_asset_roles", [])
    )
    try:
        voice_asset_id = int(selection.get("voice_asset_id") or 0) or None
    except (TypeError, ValueError):
        _group_buy_material_error(
            "voice_asset_invalid", "声音素材标识无效", field="voice_asset_id"
        )
    if voice_required and not voice_asset_id:
        _group_buy_material_error(
            "voice_asset_required",
            "这版脚本需要选择一个已授权的参考声音",
            field="voice_asset_id",
        )
    voice_record = None
    if voice_asset_id:
        try:
            voice_record = create_voice_asset_service().select_voice_asset(
                user_id=user["id"],
                store_id=store_id,
                voice_asset_id=voice_asset_id,
            )
        except VoiceAssetError as exc:
            _group_buy_material_error(
                "voice_asset_unavailable",
                str(exc),
                field="voice_asset_id",
            )

    selected_asset_ids = {
        int(item.get("id") or 0) for item in selected_assets
        if isinstance(item, dict)
    }
    for assignment in normalized_segment_assignments:
        scene_asset = assets_by_id.get(
            int(assignment.get("scene_asset_id") or 0)
        )
        if (
            scene_asset
            and int(scene_asset.get("id") or 0) not in selected_asset_ids
        ):
            selected_assets.append(
                _selected_material_asset_snapshot(scene_asset)
            )
            selected_asset_ids.add(int(scene_asset.get("id") or 0))

    available_materials = _group_buy_material_candidates(
        user["id"], store_id, candidate, asset_plan,
    )
    arrangement = _group_buy_material_arrangement(
        user["id"],
        record,
        candidate,
        available_materials,
        selection={
            "person_asset_id": (selected_person or {}).get("id"),
            "voice_asset_id": voice_asset_id,
            "segment_scene_assignments": normalized_segment_assignments,
        },
    )
    arrangement_segments = {
        int(item.get("segment_index") or 0): item
        for item in arrangement.get("segments") or []
        if isinstance(item, dict)
    }
    compatibility_warnings = []
    for assignment in normalized_segment_assignments:
        segment_index = int(assignment.get("segment_index") or 0)
        if not assignment.get("use_scene_reference"):
            continue
        scene_asset = assets_by_id.get(
            int(assignment.get("scene_asset_id") or 0)
        ) or {}
        arrangement_segment = arrangement_segments.get(segment_index) or {}
        scene_contract = arrangement_segment.get("scene_assignment") or {}
        allowed_roles = scene_contract.get("allowed_scene_roles") or []
        scene_role = str(scene_asset.get("scene_role") or "other")
        if scene_role not in allowed_roles:
            compatibility_warnings.append({
                "code": "scene_role_mismatch",
                "segment_index": segment_index,
                "scene_asset_id": scene_asset.get("id"),
                "scene_role": scene_role,
                "allowed_scene_roles": list(allowed_roles),
                "message": (
                    "所选场景标签与本段画面不完全匹配，已按手动选择保留"
                ),
            })
        compatibility_warnings.extend(
            json.loads(json.dumps(
                arrangement_segment.get("conflicts") or [],
                ensure_ascii=False,
            ))
        )

    role_specs = role_specs_for_dialogue(
        candidate.get("dialogue_segments") or []
    )
    primary_role_id = str((role_specs[0] if role_specs else {}).get("role_id") or "staff")
    role_rows = [{
        "role_id": primary_role_id,
        "person_asset_id": (selected_person or {}).get("id"),
        "voice_reference": (
            {"voice_asset_id": voice_asset_id} if voice_asset_id else None
        ),
    }]
    try:
        role_reference_drafts = normalize_role_reference_drafts(
            {"version": 1, "roles": role_rows},
            role_specs=role_specs,
            allowed_person_asset_ids=[
                item.get("id") for item in [selected_person] if item
            ],
        )
    except ValueError as exc:
        _group_buy_material_error(
            "role_reference_invalid", str(exc), field="role_references"
        )

    material_selection = _material_selection_from_asset_bindings(
        asset_plan,
        normalized_bindings,
        shot_scene_assignments=[
            {
                "shot_order": item["segment_index"],
                "use_scene_reference": item["use_scene_reference"],
                "scene_asset_id": item["scene_asset_id"],
            }
            for item in normalized_segment_assignments
        ],
    )
    segment_assignments_hash = _group_buy_digest({
        "plan_hash": (record.get("execution_plan") or {}).get("plan_hash"),
        "segment_scene_assignments": normalized_segment_assignments,
    })
    voice_identity = (
        {
            key: json.loads(json.dumps(voice_record.get(key), ensure_ascii=False))
            for key in (
                "id", "user_id", "store_id", "name", "purpose", "mime_type",
                "size_bytes", "fingerprint", "consent_confirmed",
                "storage_status", "storage_key", "status",
            )
            if key in voice_record
        }
        if voice_record else None
    )
    selection_snapshot = {
        "version": 2,
        "person_asset_id": (selected_person or {}).get("id"),
        "voice_asset_id": voice_asset_id,
        "segment_scene_assignments": json.loads(json.dumps(
            normalized_segment_assignments, ensure_ascii=False,
        )),
        "segment_assignments_hash": segment_assignments_hash,
        "compatibility_warnings": compatibility_warnings,
        "asset_bindings": normalized_bindings,
        "material_selection": material_selection,
        "role_reference_drafts": role_reference_drafts,
        "selected_assets": selected_assets,
        "voice_asset": voice_identity,
    }
    selection_input = {
        "person_asset_id": (selected_person or {}).get("id"),
        "voice_asset_id": voice_asset_id,
        "bindings": [
            {
                "requirement_id": item.get("requirement_id"),
                "asset_id": item.get("asset_id"),
            }
            for item in normalized_bindings.get("bindings") or []
        ],
        "segment_scene_assignments": json.loads(json.dumps(
            normalized_segment_assignments, ensure_ascii=False,
        )),
    }
    return {
        "candidate": candidate,
        "asset_plan": asset_plan,
        "selection_input": selection_input,
        "selection_snapshot": selection_snapshot,
        "segment_scene_assignments": json.loads(json.dumps(
            normalized_segment_assignments, ensure_ascii=False,
        )),
        "segment_assignments_hash": segment_assignments_hash,
        "arrangement": arrangement,
        "arrangement_hash": arrangement.get("arrangement_hash"),
        "compatibility_warnings": compatibility_warnings,
        "selection_hash": _group_buy_digest(selection_snapshot),
    }


def _bind_group_buy_arrangement_to_selection(compiled, arrangement):
    """Bind the quote snapshot to the current deterministic/AI advice."""

    arrangement_hash = str(
        (arrangement or {}).get("arrangement_hash") or ""
    )
    compiled["arrangement"] = json.loads(json.dumps(
        arrangement or {}, ensure_ascii=False,
    ))
    compiled["arrangement_hash"] = arrangement_hash
    return compiled


def _public_group_buy_production_preparation(user_id, record):
    candidate, asset_plan = _group_buy_material_asset_plan(record)
    store_id = int(
        (record.get("locked_context_snapshot") or {}).get("store", {}).get("id")
        or 0
    )
    stored = record.get("production_preparation") or {}
    quote = stored.get("quote") if isinstance(stored.get("quote"), dict) else None
    quote_current = bool(
        quote
        and quote.get("script_hash") == record.get("script_hash")
        and int(quote.get("plan_version") or 0)
        == int(record.get("version") or 0)
        and quote.get("plan_hash")
        == (record.get("execution_plan") or {}).get("plan_hash")
    )
    draft_selection = stored.get("selection_public")
    has_draft_selection = isinstance(draft_selection, dict) and bool(
        draft_selection
    )
    selection_complete = bool(stored.get("selection_complete"))
    material_requirements = _group_buy_material_candidates(
        user_id, store_id, candidate, asset_plan,
    )
    material_arrangement = _group_buy_material_arrangement(
        user_id,
        record,
        candidate,
        material_requirements,
        selection=draft_selection,
    )
    stored_arrangement = record.get("material_arrangement")
    if (
        isinstance(stored_arrangement, dict)
        and stored_arrangement.get("plan_hash")
        == (record.get("execution_plan") or {}).get("plan_hash")
        and stored_arrangement.get("base_arrangement_hash")
        == material_arrangement.get("arrangement_hash")
        and isinstance(stored_arrangement.get("arrangement"), dict)
    ):
        ai_arrangement = json.loads(json.dumps(
            stored_arrangement["arrangement"], ensure_ascii=False,
        ))
        ai_arrangement["arrangement_hash"] = stored_arrangement.get(
            "arrangement_hash"
        )
        ai_arrangement["base_arrangement_hash"] = stored_arrangement.get(
            "base_arrangement_hash"
        )
        ai_arrangement["planner_source"] = stored_arrangement.get(
            "planner_source", "ai"
        )
        ai_arrangement["planner_warning"] = stored_arrangement.get(
            "planner_warning"
        )
        for role in ("person", "voice"):
            if isinstance(ai_arrangement.get(role), dict):
                ai_arrangement[role]["selected_asset_id"] = (
                    (material_arrangement.get(role) or {}).get(
                        "selected_asset_id"
                    )
                )
        live_segments = {
            int(item.get("segment_index") or 0): item
            for item in material_arrangement.get("segments") or []
            if isinstance(item, dict)
        }
        for segment in ai_arrangement.get("segments") or []:
            if not isinstance(segment, dict):
                continue
            live_segment = live_segments.get(
                int(segment.get("segment_index") or 0)
            ) or {}
            scene_assignment = segment.get("scene_assignment") or {}
            live_assignment = live_segment.get("scene_assignment") or {}
            scene_assignment["selected_asset_id"] = live_assignment.get(
                "selected_asset_id"
            )
            scene_assignment["use_scene_reference"] = live_assignment.get(
                "use_scene_reference"
            )
            if scene_assignment.get("compatibility") != (
                "mixed_scene_conflict"
            ):
                scene_assignment["compatibility"] = live_assignment.get(
                    "compatibility"
                )
            segment["scene_assignment"] = scene_assignment
        material_arrangement = ai_arrangement
    quote_current = bool(
        quote_current
        and quote.get("arrangement_hash")
        == material_arrangement.get("arrangement_hash")
    )
    return {
        "status": (
            "quoted" if quote_current else
            "awaiting_quote" if has_draft_selection and selection_complete else
            "awaiting_materials"
        ),
        "script_revision_id": record.get("script_revision_id"),
        "script_hash": record.get("script_hash"),
        "plan_id": record.get("id"),
        "plan_version": record.get("version"),
        "plan_hash": (record.get("execution_plan") or {}).get("plan_hash"),
        "material_requirements": material_requirements,
        "material_arrangement": material_arrangement,
        "selection": (
            json.loads(json.dumps(
                stored.get("selection_public") or {}, ensure_ascii=False,
            )) if quote_current or has_draft_selection else None
        ),
        "quote": (
            json.loads(json.dumps(quote, ensure_ascii=False))
            if quote_current else None
        ),
        "disabled": False,
        "error_code": None,
        "error": "",
    }


def _sanitize_reopened_material_selection(user, record, raw_selection):
    """Keep each still-compatible selection independently across a reopen."""

    if not isinstance(raw_selection, dict):
        return None, None
    candidate, asset_plan = _group_buy_material_asset_plan(record)
    store_id = int(
        (record.get("locked_context_snapshot") or {}).get("store", {}).get(
            "id"
        ) or 0
    )
    available = _group_buy_material_candidates(
        user["id"], store_id, candidate, asset_plan,
    )
    requirements = {
        str(item.get("requirement_id") or ""): item
        for item in available.get("requirements") or []
        if isinstance(item, dict)
    }
    option_maps = {
        requirement_id: {
            int((option.get("asset") or {}).get("id") or 0): option
            for option in requirement.get("candidates") or []
            if isinstance(option, dict)
        }
        for requirement_id, requirement in requirements.items()
    }
    person_requirement_id = next(
        (
            requirement_id
            for requirement_id, requirement in requirements.items()
            if "person" in (requirement.get("allowed_asset_kinds") or [])
        ),
        None,
    )
    cleared = []

    def clear(field, code, message, *, asset_id=None, requirement_id=None):
        cleared.append({
            "field": field,
            "requirement_id": requirement_id,
            "asset_id": asset_id,
            "error_code": code,
            "error": message,
        })

    def option_for(requirement_id, asset_id):
        return (option_maps.get(str(requirement_id or "")) or {}).get(
            int(asset_id or 0)
        )

    raw_bindings = (
        raw_selection.get("bindings")
        if isinstance(raw_selection.get("bindings"), list) else []
    )
    try:
        person_asset_id = int(
            raw_selection.get("person_asset_id") or 0
        ) or None
    except (TypeError, ValueError):
        person_asset_id = None
        clear(
            "person_asset_id", "person_asset_invalid",
            "人物素材标识无效，已取消这项选择",
        )
    if not person_asset_id and person_requirement_id:
        for binding in raw_bindings:
            if (
                isinstance(binding, dict)
                and str(binding.get("requirement_id") or "")
                == person_requirement_id
            ):
                try:
                    person_asset_id = int(binding.get("asset_id") or 0) or None
                except (TypeError, ValueError):
                    person_asset_id = None
                break

    retained_person_id = None
    retained_bindings = []
    if person_asset_id:
        person_option = option_for(person_requirement_id, person_asset_id)
        if person_option and not person_option.get("disabled"):
            retained_person_id = person_asset_id
            retained_bindings.append({
                "requirement_id": person_requirement_id,
                "asset_id": person_asset_id,
            })
        else:
            clear(
                "person_asset_id",
                (person_option or {}).get("error_code")
                or "person_unavailable",
                (person_option or {}).get("error")
                or "人物素材已失效，已取消这项选择",
                asset_id=person_asset_id,
                requirement_id=person_requirement_id,
            )

    seen_requirements = {person_requirement_id} if retained_person_id else set()
    for binding in raw_bindings:
        if not isinstance(binding, dict):
            continue
        requirement_id = str(binding.get("requirement_id") or "")
        if requirement_id == person_requirement_id:
            try:
                bound_person_id = int(binding.get("asset_id") or 0)
            except (TypeError, ValueError):
                bound_person_id = 0
            if (
                retained_person_id
                and bound_person_id
                and bound_person_id != retained_person_id
            ):
                clear(
                    "bindings", "person_binding_conflict",
                    "人物素材位与人物选择不一致，已取消冲突绑定",
                    asset_id=bound_person_id,
                    requirement_id=requirement_id,
                )
            continue
        if not requirement_id or requirement_id in seen_requirements:
            continue
        try:
            asset_id = int(binding.get("asset_id") or 0)
        except (TypeError, ValueError):
            asset_id = 0
        option = option_for(requirement_id, asset_id)
        if option and not option.get("disabled"):
            retained_bindings.append({
                "requirement_id": requirement_id,
                "asset_id": asset_id,
            })
            seen_requirements.add(requirement_id)
        else:
            clear(
                "bindings",
                (option or {}).get("error_code")
                or "material_asset_unavailable",
                (option or {}).get("error")
                or "素材已失效或不再适合当前分镜，已取消这项选择",
                asset_id=asset_id or None,
                requirement_id=requirement_id or None,
            )

    expected_segment_indices = {
        int(item.get("index") or index)
        for index, item in enumerate(
            (record.get("execution_plan") or {}).get("segments") or [], 1
        )
        if isinstance(item, dict)
    }
    retained_segment_assignments = []
    seen_segment_indices = set()
    raw_segment_assignments = (
        raw_selection.get("segment_scene_assignments")
        if isinstance(
            raw_selection.get("segment_scene_assignments"), list,
        ) else []
    )
    assets_by_id = {
        int(item.get("id") or 0): item
        for item in DB.get("assets", []) if isinstance(item, dict)
    }
    for assignment in raw_segment_assignments:
        try:
            (
                segment_index,
                use_scene_reference,
                scene_asset_id,
            ) = _group_buy_scene_assignment_values(assignment)
        except ValueError:
            clear(
                "segment_scene_assignments",
                "segment_scene_assignments_invalid",
                "逐片段场景格式无效，已取消这项选择",
            )
            continue
        if not use_scene_reference:
            if (
                segment_index in expected_segment_indices
                and segment_index not in seen_segment_indices
            ):
                retained_segment_assignments.append({
                    "segment_index": segment_index,
                    "use_scene_reference": False,
                    "scene_asset_id": None,
                })
                seen_segment_indices.add(segment_index)
                continue
            clear(
                "segment_scene_assignments",
                "segment_scene_assignment_invalid",
                f"片段 {segment_index or '-'} 的场景选择已失效，已取消这项选择",
                requirement_id=(
                    f"segment_{segment_index}" if segment_index else None
                ),
            )
            continue
        scene_asset = assets_by_id.get(scene_asset_id)
        delivery_ready = bool(
            scene_asset
            and _group_buy_material_delivery(scene_asset).get("ready")
        )
        valid = bool(
            segment_index in expected_segment_indices
            and segment_index not in seen_segment_indices
            and scene_asset
            and int(scene_asset.get("store_id") or 0) == store_id
            and scene_asset.get("kind") == "scene"
            and scene_asset.get("status", "normal") == "normal"
            and any(
                str(scene_asset.get(field) or "").strip()
                for field in (
                    "url", "public_url", "volcengine_asset_id",
                    "storage_key",
                )
            )
            and delivery_ready
        )
        if valid:
            retained_segment_assignments.append({
                "segment_index": segment_index,
                "use_scene_reference": True,
                "scene_asset_id": scene_asset_id,
            })
            seen_segment_indices.add(segment_index)
            continue
        clear(
            "segment_scene_assignments",
            "segment_scene_asset_unavailable",
            f"片段 {segment_index or '-'} 的场景已失效，已取消这项选择",
            asset_id=scene_asset_id or None,
            requirement_id=f"segment_{segment_index}" if segment_index else None,
        )

    try:
        voice_asset_id = int(
            raw_selection.get("voice_asset_id") or 0
        ) or None
    except (TypeError, ValueError):
        voice_asset_id = None
        clear(
            "voice_asset_id", "voice_asset_invalid",
            "声音素材标识无效，已取消这项选择",
        )
    retained_voice_id = None
    if voice_asset_id:
        voice_option = next(
            (
                item for item in (
                    (available.get("voice") or {}).get("candidates") or []
                )
                if int((item.get("asset") or {}).get("id") or 0)
                == voice_asset_id
            ),
            None,
        )
        if voice_option and not voice_option.get("disabled"):
            retained_voice_id = voice_asset_id
        else:
            clear(
                "voice_asset_id",
                (voice_option or {}).get("error_code")
                or "voice_asset_unavailable",
                (voice_option or {}).get("error")
                or "声音素材已失效，已取消这项选择",
                asset_id=voice_asset_id,
                requirement_id="reference_voice",
            )

    retained = None
    if (
        retained_person_id
        or retained_voice_id
        or retained_bindings
        or retained_segment_assignments
    ):
        retained = {
            "person_asset_id": retained_person_id,
            "voice_asset_id": retained_voice_id,
            "bindings": retained_bindings,
        }
        if (
            retained_segment_assignments
            or "segment_scene_assignments" in raw_selection
        ):
            retained["segment_scene_assignments"] = (
                retained_segment_assignments
            )
    reason = None
    if cleared:
        reason = {
            "error_code": (
                "material_selection_partially_reset"
                if retained else "material_selection_reset"
            ),
            "error": (
                "部分已选素材已失效，其余兼容选择已保留"
                if retained else "已选素材均已失效，请重新选择"
            ),
            "cleared_items": cleared,
        }
    return retained, reason


def _carry_reopened_selection_to_director(user, session, record):
    selection_input = session.get("reopened_material_selection")
    if not isinstance(selection_input, dict):
        return None
    previous_reason = (
        session.get("selection_reset_reason")
        if isinstance(session.get("selection_reset_reason"), dict) else None
    )
    retained, reason = _sanitize_reopened_material_selection(
        user, record, selection_input,
    )
    if not retained:
        session["reopened_material_selection"] = None
        session["selection_reset_reason"] = reason or previous_reason
        session["updated_at"] = now()
        return reason or previous_reason
    _, asset_plan = _group_buy_material_asset_plan(record)
    selection_complete = False
    compiled = None
    try:
        compiled = _compile_group_buy_material_selection(
            user, record, retained,
        )
        selection_complete = True
    except GroupBuyCocreateError:
        # A partial draft is expected after one invalid item is removed.  It
        # remains visible for the merchant to complete before requesting a
        # new quote.
        pass
    selection_hash = (
        compiled["selection_hash"] if compiled
        else _group_buy_digest(retained)
    )
    segment_scene_assignments = (
        compiled.get("segment_scene_assignments")
        if compiled else retained.get("segment_scene_assignments")
    ) or []
    segment_assignments_hash = (
        compiled.get("segment_assignments_hash")
        if compiled else _group_buy_digest({
            "plan_hash": (record.get("execution_plan") or {}).get(
                "plan_hash"
            ),
            "segment_scene_assignments": segment_scene_assignments,
        })
    )
    record["production_preparation"] = {
        "schema_version": 2,
        "selection_input": (
            compiled["selection_input"] if compiled else retained
        ),
        "selection_snapshot": (
            compiled["selection_snapshot"] if compiled else None
        ),
        "selection_public": {
            "person_asset_id": retained.get("person_asset_id"),
            "voice_asset_id": retained.get("voice_asset_id"),
            "bindings": retained.get("bindings") or [],
            "segment_scene_assignments": segment_scene_assignments,
            "segment_assignments_hash": segment_assignments_hash,
            "arrangement_hash": (
                compiled.get("arrangement_hash") if compiled else None
            ),
            "compatibility_warnings": (
                compiled.get("compatibility_warnings") if compiled else []
            ),
            "selection_hash": selection_hash,
        },
        "asset_plan_snapshot": (
            compiled["asset_plan"] if compiled else asset_plan
        ),
        "selection_complete": selection_complete,
        "quote": None,
    }
    session["reopened_material_selection"] = None
    session["selection_reset_reason"] = reason or previous_reason
    session["updated_at"] = now()
    record["updated_at"] = now()
    return reason or previous_reason


def _arrange_group_buy_production(user, record, body):
    """Persist one idempotent AI-or-rule material recommendation."""

    request_id = str(body.get("request_id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,96}", request_id):
        _group_buy_material_error(
            "request_id_invalid", "request_id 格式无效", field="request_id"
        )
    try:
        expected_version = int(body.get("expected_version"))
    except (TypeError, ValueError):
        _group_buy_material_error(
            "director_plan_version_required",
            "请携带当前导演方案版本",
            field="expected_version",
        )
    expected_plan_hash = str(
        body.get("expected_plan_hash") or ""
    ).strip()

    with LOCK:
        current_plan_hash = str(
            (record.get("execution_plan") or {}).get("plan_hash") or ""
        )
        if record.get("status") != "draft":
            _group_buy_material_error(
                "director_plan_state_conflict",
                "当前导演方案不能重新安排素材",
            )
        if expected_version != int(record.get("version") or 0):
            _group_buy_material_error(
                "director_plan_version_conflict",
                "导演方案版本已经变化，请刷新后重试",
                details={"current_version": record.get("version")},
            )
        if expected_plan_hash != current_plan_hash:
            _group_buy_material_error(
                "plan_hash_conflict",
                "导演方案内容已经变化，请刷新后重试",
            )
        # Never feed a previous AI result back as the system baseline.
        candidate, asset_plan = _group_buy_material_asset_plan(record)
        store_id = int(
            (record.get("locked_context_snapshot") or {}).get(
                "store", {}
            ).get("id") or 0
        )
        available = _group_buy_material_candidates(
            user["id"], store_id, candidate, asset_plan,
        )
        deterministic_arrangement = _group_buy_material_arrangement(
            user["id"],
            record,
            candidate,
            available,
            selection=(record.get("production_preparation") or {}).get(
                "selection_public"
            ),
        )
        base_arrangement = deterministic_arrangement
        input_hash = _group_buy_digest({
            "plan_id": record.get("id"),
            "plan_version": record.get("version"),
            "plan_hash": current_plan_hash,
            "base_arrangement_hash": base_arrangement.get(
                "arrangement_hash"
            ),
        })
        for operation in record.get(
            "production_arrangement_operations"
        ) or []:
            if operation.get("request_id") != request_id:
                continue
            if operation.get("input_hash") != input_hash:
                _group_buy_material_error(
                    "idempotency_conflict",
                    "request_id 已用于另一版素材安排",
                    field="request_id",
                )
            return {
                **_public_group_buy_production_preparation(
                    user["id"], record,
                ),
                "idempotent_replay": True,
            }
        captured_version = int(record.get("version") or 0)
        captured_plan_hash = current_plan_hash
        captured_base_hash = str(
            base_arrangement.get("arrangement_hash") or ""
        )
        scene_assets = [
            item for item in DB.get("assets", [])
            if isinstance(item, dict)
            and int(item.get("store_id") or 0) == store_id
            and item.get("kind") == "scene"
            and item.get("status", "normal") == "normal"
        ]

    planner_source = "deterministic"
    planner_warning = None
    arranged = json.loads(json.dumps(
        base_arrangement, ensure_ascii=False,
    ))
    try:
        planner = build_group_buy_material_arrangement_planner(
            chat_json_fn=text_chat_json,
        )
        if planner is None:
            planner_warning = "文本模型未配置，已按时间轴和素材标签安排"
        else:
            proposal = planner(material_arrangement_ai_payload(
                base_arrangement,
                scene_assets=scene_assets,
            ))
            arranged = apply_ai_material_arrangement(
                base_arrangement,
                proposal,
            )
            planner_source = "ai"
    except Exception:
        # The deterministic arrangement is already complete and executable;
        # a model outage must not block the material page or invent a result.
        planner_warning = "智能安排暂时繁忙，已按时间轴和素材标签完成安排"
        arranged = json.loads(json.dumps(
            base_arrangement, ensure_ascii=False,
        ))
    arranged["planner_source"] = planner_source
    arranged["planner_warning"] = planner_warning

    with LOCK:
        if (
            record.get("status") != "draft"
            or int(record.get("version") or 0) != captured_version
            or str((record.get("execution_plan") or {}).get(
                "plan_hash"
            ) or "") != captured_plan_hash
        ):
            _group_buy_material_error(
                "material_arrangement_plan_stale",
                "安排过程中导演方案已经变化，请重试",
            )
        candidate, asset_plan = _group_buy_material_asset_plan(record)
        live_available = _group_buy_material_candidates(
            user["id"], store_id, candidate, asset_plan,
        )
        live_base = _group_buy_material_arrangement(
            user["id"],
            record,
            candidate,
            live_available,
            selection=(record.get("production_preparation") or {}).get(
                "selection_public"
            ),
        )
        if live_base.get("arrangement_hash") != captured_base_hash:
            _group_buy_material_error(
                "material_arrangement_assets_stale",
                "安排过程中可用素材已经变化，请重试",
            )
        for operation in record.get(
            "production_arrangement_operations"
        ) or []:
            if operation.get("request_id") == request_id:
                if operation.get("input_hash") != input_hash:
                    _group_buy_material_error(
                        "idempotency_conflict",
                        "request_id 已用于另一版素材安排",
                        field="request_id",
                    )
                return {
                    **_public_group_buy_production_preparation(
                        user["id"], record,
                    ),
                    "idempotent_replay": True,
                }
        previous_arrangement = json.loads(json.dumps(
            record.get("material_arrangement"), ensure_ascii=False,
        )) if record.get("material_arrangement") is not None else None
        previous_operations = json.loads(json.dumps(
            record.get("production_arrangement_operations") or [],
            ensure_ascii=False,
        ))
        record["material_arrangement"] = {
            "schema_version": 1,
            "request_id": request_id,
            "input_hash": input_hash,
            "plan_hash": captured_plan_hash,
            "base_arrangement_hash": captured_base_hash,
            "arrangement_hash": arranged.get("arrangement_hash"),
            "planner_source": planner_source,
            "planner_warning": planner_warning,
            "arrangement": arranged,
            "created_at": now(),
        }
        record.setdefault("production_arrangement_operations", []).append({
            "request_id": request_id,
            "input_hash": input_hash,
            "arrangement_hash": arranged.get("arrangement_hash"),
            "planner_source": planner_source,
            "created_at": now(),
        })
        record["updated_at"] = now()
        try:
            save_db(DB)
        except Exception as exc:
            if previous_arrangement is None:
                record.pop("material_arrangement", None)
            else:
                record["material_arrangement"] = previous_arrangement
            record["production_arrangement_operations"] = (
                previous_operations
            )
            raise GroupBuyCocreateError(
                "material_arrangement_persistence_failed",
                "AI 素材安排保存失败，请重试",
                status=500,
            ) from exc
        return {
            **_public_group_buy_production_preparation(user["id"], record),
            "idempotent_replay": False,
        }


def _quote_group_buy_production(user, record, body):
    request_id = str(body.get("request_id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,96}", request_id):
        _group_buy_material_error(
            "request_id_invalid", "request_id 格式无效", field="request_id"
        )
    try:
        expected_version = int(body.get("expected_version"))
    except (TypeError, ValueError):
        _group_buy_material_error(
            "director_plan_version_required",
            "请携带当前导演方案版本",
            field="expected_version",
        )
    expected_plan_hash = str(body.get("expected_plan_hash") or "").strip()
    current_plan_hash = str(
        (record.get("execution_plan") or {}).get("plan_hash") or ""
    )
    if expected_version != int(record.get("version") or 0):
        _group_buy_material_error(
            "director_plan_version_conflict",
            "导演方案版本已经变化，请刷新后重新选择素材",
            details={"current_version": record.get("version")},
        )
    if expected_plan_hash != current_plan_hash:
        _group_buy_material_error(
            "plan_hash_conflict",
            "导演方案内容已经变化，请刷新后重新选择素材",
        )
    current_preparation = _public_group_buy_production_preparation(
        user["id"], record,
    )
    current_arrangement = current_preparation.get(
        "material_arrangement"
    ) or {}
    current_arrangement_hash = str(
        current_arrangement.get("arrangement_hash") or ""
    )
    expected_arrangement_hash = str(
        body.get("expected_arrangement_hash") or ""
    ).strip()
    if (
        expected_arrangement_hash
        and expected_arrangement_hash != current_arrangement_hash
    ):
        _group_buy_material_error(
            "material_arrangement_stale",
            "AI 素材安排已经变化，请刷新后重新确认",
            field="expected_arrangement_hash",
        )
    input_hash = _group_buy_digest({
        "plan_id": record.get("id"),
        "plan_version": record.get("version"),
        "plan_hash": current_plan_hash,
        "arrangement_hash": current_arrangement_hash,
        "material_selection": body.get("material_selection") or {},
    })
    for operation in record.get("production_quote_operations") or []:
        if operation.get("request_id") != request_id:
            continue
        if operation.get("input_hash") != input_hash:
            _group_buy_material_error(
                "idempotency_conflict",
                "request_id 已用于另一组素材选择",
                field="request_id",
            )
        return {
            **_public_group_buy_production_preparation(user["id"], record),
            "idempotent_replay": True,
        }

    compiled = _bind_group_buy_arrangement_to_selection(
        _compile_group_buy_material_selection(
            user,
            record,
            body.get("material_selection"),
        ),
        current_arrangement,
    )
    estimated_cost = int(
        (record.get("execution_plan") or {}).get("estimated_coin_cost") or 0
    )
    quote_core = {
        "script_revision_id": record.get("script_revision_id"),
        "script_hash": record.get("script_hash"),
        "plan_id": record.get("id"),
        "plan_version": record.get("version"),
        "plan_hash": current_plan_hash,
        "arrangement_hash": current_arrangement_hash,
        "segment_assignments_hash": compiled[
            "segment_assignments_hash"
        ],
        "selection_hash": compiled["selection_hash"],
        "estimated_coin_cost": estimated_cost,
    }
    quote = {
        **quote_core,
        "quote_hash": _group_buy_digest(quote_core),
        "quoted_at": now(),
    }
    previous_preparation = json.loads(json.dumps(
        record.get("production_preparation"), ensure_ascii=False,
    )) if record.get("production_preparation") is not None else None
    previous_operations = json.loads(json.dumps(
        record.get("production_quote_operations") or [], ensure_ascii=False,
    ))
    record["production_preparation"] = {
        "schema_version": 2,
        "selection_input": compiled["selection_input"],
        "selection_snapshot": compiled["selection_snapshot"],
        "selection_public": {
            "person_asset_id": compiled["selection_input"].get("person_asset_id"),
            "voice_asset_id": compiled["selection_input"].get("voice_asset_id"),
            "bindings": compiled["selection_input"].get("bindings") or [],
            "segment_scene_assignments": compiled["selection_input"].get(
                "segment_scene_assignments"
            ) or [],
            "segment_assignments_hash": compiled[
                "segment_assignments_hash"
            ],
            "arrangement_hash": current_arrangement_hash,
            "compatibility_warnings": compiled.get(
                "compatibility_warnings"
            ) or [],
            "selection_hash": compiled["selection_hash"],
        },
        "asset_plan_snapshot": compiled["asset_plan"],
        "selection_complete": True,
        "quote": quote,
    }
    record.setdefault("production_quote_operations", []).append({
        "request_id": request_id,
        "input_hash": input_hash,
        "quote_hash": quote["quote_hash"],
        "created_at": now(),
    })
    record["updated_at"] = now()
    try:
        save_db(DB)
    except Exception as exc:
        if previous_preparation is None:
            record.pop("production_preparation", None)
        else:
            record["production_preparation"] = previous_preparation
        record["production_quote_operations"] = previous_operations
        raise GroupBuyCocreateError(
            "production_quote_persistence_failed",
            "素材确认与费用保存失败，请重试",
            status=500,
        ) from exc
    return {
        **_public_group_buy_production_preparation(user["id"], record),
        "idempotent_replay": False,
    }


def _validated_group_buy_production_quote(user, record, body):
    preparation = record.get("production_preparation") or {}
    stored_quote = preparation.get("quote") or {}
    quote_hash = str(body.get("quote_hash") or "").strip()
    if not quote_hash:
        _group_buy_material_error(
            "material_selection_required",
            "请先选择人物、声音和场景并获取本次费用",
            field="quote_hash",
        )
    if quote_hash != stored_quote.get("quote_hash"):
        _group_buy_material_error(
            "material_quote_conflict",
            "素材或费用已经变化，请重新检查素材并获取费用",
            field="quote_hash",
        )
    current_plan_hash = (record.get("execution_plan") or {}).get("plan_hash")
    if (
        stored_quote.get("script_hash") != record.get("script_hash")
        or stored_quote.get("script_revision_id") != record.get("script_revision_id")
    ):
        _group_buy_material_error(
            "material_quote_script_stale",
            "脚本版本已经变化，请重新选择素材并确认费用",
        )
    if (
        stored_quote.get("plan_hash") != current_plan_hash
        or int(stored_quote.get("plan_version") or 0)
        != int(record.get("version") or 0)
    ):
        _group_buy_material_error(
            "material_quote_plan_stale",
            "分镜方案已经变化，请重新选择素材并确认费用",
        )
    current_arrangement = (
        _public_group_buy_production_preparation(user["id"], record).get(
            "material_arrangement"
        ) or {}
    )
    compiled = _bind_group_buy_arrangement_to_selection(
        _compile_group_buy_material_selection(
            user,
            record,
            preparation.get("selection_input"),
        ),
        current_arrangement,
    )
    if compiled["selection_hash"] != stored_quote.get("selection_hash"):
        _group_buy_material_error(
            "material_quote_assets_stale",
            "所选人物、声音或场景状态已经变化，请重新确认素材",
        )
    if stored_quote.get("arrangement_hash") != current_arrangement.get(
        "arrangement_hash"
    ):
        _group_buy_material_error(
            "material_arrangement_stale",
            "AI 素材安排已经变化，请重新检查逐段场景并获取费用",
        )
    if compiled["segment_assignments_hash"] != stored_quote.get(
        "segment_assignments_hash"
    ):
        _group_buy_material_error(
            "material_quote_segment_assignments_stale",
            "逐片段场景安排已经变化，请重新确认",
        )
    quote_core = {
        "script_revision_id": record.get("script_revision_id"),
        "script_hash": record.get("script_hash"),
        "plan_id": record.get("id"),
        "plan_version": stored_quote.get("plan_version"),
        "plan_hash": current_plan_hash,
        "arrangement_hash": current_arrangement.get("arrangement_hash"),
        "segment_assignments_hash": compiled[
            "segment_assignments_hash"
        ],
        "selection_hash": compiled["selection_hash"],
        "estimated_coin_cost": int(
            (record.get("execution_plan") or {}).get("estimated_coin_cost") or 0
        ),
    }
    if _group_buy_digest(quote_core) != quote_hash:
        _group_buy_material_error(
            "material_quote_cost_stale",
            "本次制作费用已经变化，请重新确认",
        )
    return {
        **compiled,
        "quote": json.loads(json.dumps(stored_quote, ensure_ascii=False)),
    }


def _create_group_buy_cocreate_run(
    user,
    handoff,
    service,
    director_plan,
    *,
    max_video_coin_cost,
    material_preparation,
):
    """Atomically attach one confirmed director plan to one CreationRun."""

    session_id = int(handoff.get("session_id") or 0)
    request_id = f"group-buy-cocreate-{session_id}"
    with LOCK:
        session = next(
            (
                item for item in DB.get("group_buy_cocreate_sessions", [])
                if item.get("id") == session_id
                and item.get("user_id") == user.get("id")
            ),
            None,
        )
        if not session:
            raise GroupBuyCocreateError(
                "session_not_found",
                "共创会话不存在或不属于当前账号",
                status=404,
            )
        if (
            not isinstance(director_plan, dict)
            or director_plan.get("status") != "confirmed"
            or int(director_plan.get("session_id") or 0) != session_id
            or director_plan.get("script_hash") != handoff.get("script_hash")
            or director_plan.get("facts_digest") != handoff.get("facts_digest")
        ):
            raise GroupBuyCocreateError(
                "director_plan_not_confirmed",
                "请先确认当前 AI 导演方案，再创建成片任务",
            )
        execution_plan = director_plan.get("execution_plan") or {}
        try:
            target_duration = int(
                execution_plan.get("total_duration_seconds") or 0
            )
            estimated_coin_cost = int(
                execution_plan.get("estimated_coin_cost") or 0
            )
            authorized_coin_cost = int(max_video_coin_cost or 0)
        except (TypeError, ValueError) as exc:
            raise GroupBuyCocreateError(
                "director_cost_invalid",
                "AI 导演方案的费用信息无效，请刷新后重试",
            ) from exc
        if authorized_coin_cost < estimated_coin_cost:
            raise GroupBuyCocreateError(
                "director_cost_not_authorized",
                f"请确认本次最多使用 {estimated_coin_cost} {BILLING_NAME}",
                details={
                    "estimated_coin_cost": estimated_coin_cost,
                    "authorized_coin_cost": authorized_coin_cost,
                },
            )
        if not isinstance(material_preparation, dict):
            raise GroupBuyCocreateError(
                "material_selection_required",
                "请先选择人物、声音和场景并确认费用",
            )
        selection_snapshot = material_preparation.get("selection_snapshot")
        asset_plan_snapshot = material_preparation.get("asset_plan")
        quote_snapshot = material_preparation.get("quote")
        if not all(isinstance(item, dict) for item in (
            selection_snapshot, asset_plan_snapshot, quote_snapshot,
        )):
            raise GroupBuyCocreateError(
                "material_selection_invalid",
                "素材确认快照无效，请重新选择素材",
            )
        existing = next(
            (
                item for item in DB.get("creation_runs", [])
                if item.get("user_id") == user.get("id")
                and (
                    item.get("group_buy_cocreate_session_id") == session_id
                    or item.get("request_id") == request_id
                )
            ),
            None,
        )
        if existing:
            if session.get("state") != "handed_off":
                service.mark_handed_off(
                    user_id=user["id"],
                    session_id=session_id,
                    request_id=f"attach-cocreate-{session_id}-{existing['id']}",
                    creation_run_id=existing["id"],
                    session_version=session["session_version"],
                )
            return existing, True
        active = active_creation_run_for(DB, user["id"])
        if active:
            raise GroupBuyCocreateError(
                "creation_run_active",
                "已有一项成片任务正在处理，请完成后再确认这条脚本",
                details=_creation_run_active_details(active),
            )
        store, offer = _group_buy_cocreate_context(
            user, handoff.get("store_id"), handoff.get("offer_id")
        )
        platform = str(
            (offer.get("platforms") or ["douyin"])[0] or "douyin"
        ).strip().lower()
        if platform not in STORE_OFFER_PLATFORMS:
            platform = "douyin"
        candidate = _cocreate_candidate(handoff, execution_plan)
        candidate_hash = script_snapshot_hash(candidate)
        created_at = now()
        presenter_snapshot = _presenter_snapshot(
            None, None, "none", "group_buy_cocreate_confirmed"
        )
        locked_snapshot = locked_facts_snapshot(
            store,
            offer,
            platform,
            presenter_snapshot=presenter_snapshot,
        )
        locked_snapshot["snapshot_meta"] = {
            "captured_at": created_at,
            "offer_selection_source": "group_buy_cocreate_confirmed",
            "offer_explicitly_selected": True,
            "offer_version": int(offer.get("version") or 1),
            "cocreate_facts_digest": handoff.get("facts_digest"),
            "cocreate_script_hash": handoff.get("script_hash"),
        }
        record = {
            "id": next_id(DB["ad_ideas"]),
            "batch_id": f"group-buy-cocreate-{session_id}",
            "user_id": user["id"],
            "store_id": store["id"],
            "creation_run_id": None,
            "video_goal": "store_traffic",
            "ad_kind": "project",
            "presenter_mode": "deferred",
            "presenter_preference": "auto",
            "creation_mode": "standard",
            "target_duration": target_duration,
            "content_mode": "boss_talk",
            "script_pack_type": None,
            "flow_type": "local_campaign",
            "offer_id": offer["id"],
            "platform": platform,
            "focuses": ["group_buy_cocreate_confirmed"],
            "object_name": str(offer.get("name") or "").strip(),
            "object_description": "",
            "person_asset_id": None,
            "scene_asset_id": None,
            "product_asset_id": None,
            "ideas_json": {
                "mode": "group_buy_cocreate_confirmed",
                "flow_type": "local_campaign",
                "content_mode": "boss_talk",
                "target_duration": target_duration,
                "script_count": 1,
                "platform": platform,
                "offer_id": offer["id"],
                "ideas": [candidate],
            },
            "selected_idea_index": 0,
            "planner_source": str(
                director_plan.get("planner_source")
                or "group_buy_director_confirmed"
            ),
            "planner_provider": "merchant_and_ai",
            "planner_model": "group-buy-director-v1",
            "prompt_version": "group-buy-director-v1",
            "elapsed_ms": 0,
            "planner_warning": director_plan.get("planner_warning"),
            "planner_result_type": "confirmed_execution_plan",
            "candidate_diagnostics": [{
                "candidate_id": candidate["candidate_id"],
                "route_id": candidate["route_id"],
                "display_order": 1,
                "result_source": "group_buy_cocreate_confirmed",
            }],
            "source": "group_buy_cocreate",
            "source_type": "group_buy_workspace",
            "group_buy_mode": "ai_co_create",
            "group_buy_cocreate_session_id": session_id,
            "group_buy_director_plan_id": director_plan.get("id"),
            "group_buy_director_plan_hash": execution_plan.get("plan_hash"),
            "group_buy_material_selection_hash": material_preparation.get(
                "selection_hash"
            ),
            "group_buy_material_quote_hash": quote_snapshot.get("quote_hash"),
            "status": "active",
            "used_count": 0,
            "request_id": request_id,
            "initial_batch_granted": False,
            "free_refresh_used": False,
            "billing_status": "included",
            "coin_cost": 0,
            "created_at": created_at,
            "updated_at": created_at,
        }
        run = {
            "id": next_id(DB["creation_runs"]),
            "schema_version": 7,
            "flow_type": "local_campaign_v03",
            "source_type": "group_buy_workspace",
            "group_buy_mode": "ai_co_create",
            "group_buy_cocreate_session_id": session_id,
            "group_buy_cocreate_revision_id": handoff.get("script_revision_id"),
            "group_buy_cocreate_script_hash": handoff.get("script_hash"),
            "group_buy_director_plan_id": director_plan.get("id"),
            "group_buy_director_plan_version": director_plan.get("version"),
            "group_buy_director_plan_hash": execution_plan.get("plan_hash"),
            "group_buy_execution_plan_snapshot": json.loads(json.dumps(
                execution_plan, ensure_ascii=False,
            )),
            "group_buy_preset_context": build_creation_run_preset_context(
                store, offer
            ),
            "request_id": request_id,
            "user_id": user["id"],
            "store_id": store["id"],
            "mode": "direct_video",
            "offer_id": offer["id"],
            "offer_version": int(offer.get("version") or 1),
            "script_pack_type": None,
            "generation_strategy": {
                "source": "group_buy_director_confirmed",
                "format_version": 2,
                "generation_mode": "multi_clip",
                "segment_count": int(
                    execution_plan.get("segment_count") or 0
                ),
            },
            "platform": platform,
            "model_profile_id": model_profile_for_id().get("id"),
            "presenter_profile_id": None,
            "presenter_mode": "none",
            "person_asset_id": None,
            "presenter_selection_source": "group_buy_cocreate_confirmed",
            "presenter_binding_deferred": True,
            "target_duration": target_duration,
            "creation_mode": "standard",
            "raw_instruction": str(candidate.get("title") or "")[:300],
            "store_brief": str(store.get("description") or "")[:500],
            "offer_brief": str(offer.get("source_text") or "")[:1000],
            "parsed_brief": {
                "platform": platform,
                "content_mode": "boss_talk",
                "execution_duration": target_duration,
                "requested_duration": target_duration,
            },
            "locked_facts_snapshot": locked_snapshot,
            "content_mode": "boss_talk",
            "template_id": "boss_talk",
            "status": "created",
            "stage_progress": _creation_progress("created"),
            "script_attempt": 1,
            "script_batch_id": None,
            "idea_record_id": record["id"],
            "selected_script_index": 0,
            "selected_script_original_index": 0,
            "selected_script_id": candidate["candidate_id"],
            "selected_script_hash": candidate_hash,
            "selected_script_original_hash": candidate_hash,
            "selected_script_snapshot": candidate,
            "selected_script_original_dialogue_segments": script_dialogue_segments(candidate),
            "selected_script_original_visual_brief": str(candidate.get("visual_brief") or ""),
            "script_edit_confirmed_at": created_at,
            "selection_score": None,
            "selection_reason": "商家已在团购 AI 共创工作台确认这版单稿",
            "selection_ranking": [],
            "selection_confirmed": True,
            "preview_id": None,
            "video_plan_id": None,
            "job_id": None,
            "edit_plan_version": None,
            "material_selection_snapshot": json.loads(json.dumps(
                selection_snapshot.get("material_selection") or {},
                ensure_ascii=False,
            )),
            "asset_plan_snapshot": json.loads(json.dumps(
                asset_plan_snapshot, ensure_ascii=False,
            )),
            "asset_bindings_snapshot": json.loads(json.dumps(
                selection_snapshot.get("asset_bindings") or {},
                ensure_ascii=False,
            )),
            "role_references_snapshot": None,
            "group_buy_material_snapshot": {
                "schema_version": 2,
                "quote_hash": quote_snapshot.get("quote_hash"),
                "selection_hash": material_preparation.get("selection_hash"),
                "arrangement_hash": material_preparation.get(
                    "arrangement_hash"
                ),
                "segment_assignments_hash": material_preparation.get(
                    "segment_assignments_hash"
                ),
                "segment_scene_assignments": json.loads(json.dumps(
                    material_preparation.get("segment_scene_assignments")
                    or [],
                    ensure_ascii=False,
                )),
                "compatibility_warnings": json.loads(json.dumps(
                    material_preparation.get("compatibility_warnings") or [],
                    ensure_ascii=False,
                )),
                "person_asset_id": selection_snapshot.get("person_asset_id"),
                "voice_asset_id": selection_snapshot.get("voice_asset_id"),
                "bindings": json.loads(json.dumps(
                    (selection_snapshot.get("asset_bindings") or {}).get(
                        "bindings"
                    ) or [],
                    ensure_ascii=False,
                )),
                "voice_fingerprint": (
                    selection_snapshot.get("voice_asset") or {}
                ).get("fingerprint"),
            },
            "source_policy_by_shot": [],
            "billing_authorization": {
                "max_script_coin_cost": 0,
                "max_video_coin_cost": authorized_coin_cost,
                "confirmed_at": created_at,
            },
            "coin_cost_snapshot": None,
            "director_estimated_coin_cost": estimated_coin_cost,
            "script_coin_cost_snapshot": 0,
            "required_action": None,
            "error_code": None,
            "error_message": None,
            "retryable_stage": None,
            "created_at": created_at,
            "updated_at": created_at,
            "finished_at": None,
        }
        created_voice_records = []
        created_voice_targets = []
        try:
            bind_creation_run_presenter(
                run,
                selection_snapshot.get("asset_bindings") or {},
            )
            (
                role_references_snapshot,
                created_voice_records,
                created_voice_targets,
            ) = _materialize_creation_role_references(
                run,
                user,
                selection_snapshot.get("role_reference_drafts") or {
                    "version": 1,
                    "roles": [],
                },
            )
            run["role_references_snapshot"] = role_references_snapshot
            material_selection = run.get("material_selection_snapshot") or {}
            run["scene_asset_id"] = material_selection.get("scene_asset_id")
            run["product_asset_id"] = material_selection.get("product_asset_id")
            record["presenter_mode"] = run.get("presenter_mode")
            record["presenter_preference"] = run.get("presenter_mode")
            record["person_asset_id"] = run.get("person_asset_id")
            record["scene_asset_id"] = run.get("scene_asset_id")
            record["product_asset_id"] = run.get("product_asset_id")
        except Exception:
            for voice_record in created_voice_records:
                if voice_record in DB.get("script_reference_audio", []):
                    DB["script_reference_audio"].remove(voice_record)
            for target in created_voice_targets:
                target.unlink(missing_ok=True)
            raise
        record["creation_run_id"] = run["id"]
        DB["ad_ideas"].append(record)
        DB["creation_runs"].append(run)
        try:
            service.mark_handed_off(
                user_id=user["id"],
                session_id=session_id,
                request_id=f"attach-cocreate-{session_id}-{run['id']}",
                creation_run_id=run["id"],
                session_version=session["session_version"],
            )
        except Exception:
            DB["creation_runs"].remove(run)
            DB["ad_ideas"].remove(record)
            for voice_record in created_voice_records:
                if voice_record in DB.get("script_reference_audio", []):
                    DB["script_reference_audio"].remove(voice_record)
            for target in created_voice_targets:
                target.unlink(missing_ok=True)
            raise
    return run, False


def _group_buy_director_record(user_id, session_id, plan_id):
    try:
        plan_id = int(plan_id or 0)
    except (TypeError, ValueError) as exc:
        raise GroupBuyDirectorError(
            "director_plan_id_invalid",
            "AI 导演方案标识无效",
            status=400,
        ) from exc
    record = next(
        (
            item for item in DB.get("group_buy_director_plans", [])
            if int(item.get("id") or 0) == plan_id
            and int(item.get("session_id") or 0) == int(session_id)
            and int(item.get("user_id") or 0) == int(user_id)
        ),
        None,
    )
    if not record:
        raise GroupBuyDirectorError(
            "director_plan_not_found",
            "AI 导演方案不存在或不属于当前会话",
            status=404,
        )
    return record


def _existing_group_buy_cocreate_run(user_id, session_id):
    return next(
        (
            item for item in DB.get("creation_runs", [])
            if int(item.get("user_id") or 0) == int(user_id)
            and int(item.get("group_buy_cocreate_session_id") or 0)
            == int(session_id)
        ),
        None,
    )


def debug_allowed(user):
    return user and user.get("role") in ("admin", "debugger")


def public_debug_run(run):
    return json.loads(json.dumps(run, ensure_ascii=False))


def add_debug_event(run, stage, input_data=None, output_data=None, source="", warning="", elapsed_ms=0):
    event = {
        "id": next_id(DB["debug_events"]),
        "debug_run_id": run["id"],
        "stage": stage,
        "input": input_data or {},
        "output": output_data or {},
        "source": source,
        "warning": warning or "",
        "elapsed_ms": int(elapsed_ms or 0),
        "created_at": now(),
    }
    DB["debug_events"].append(event)
    run["updated_at"] = now()
    return event


def debug_store_for(run):
    return next((s for s in DB["stores"] if s["id"] == int(run.get("store_id", 0))), None)


def debug_asset(asset_id, kind=None, store_id=None):
    try:
        aid = int(asset_id or 0)
    except (TypeError, ValueError):
        aid = 0
    asset = next((a for a in DB["assets"] if a["id"] == aid), None)
    if not asset:
        return None
    if kind and asset.get("kind") != kind:
        return None
    if store_id and asset.get("store_id") != store_id:
        return None
    return asset


def seedance_payload_preview(run, compilation):
    person = debug_asset(run.get("person_asset_id"), "person", run.get("store_id"))
    scene = debug_asset(run.get("scene_asset_id"), "scene", run.get("store_id"))
    product = debug_asset(run.get("product_asset_id"), "product", run.get("store_id"))
    provider = SeedanceVideoProvider(model_profile_for_id("seedance-2.0"))
    payloads = []
    for req in compilation.get("requests") or []:
        duration = int((req.get("input") or {}).get("parameters", {}).get("duration") or req.get("duration") or 10)
        content = [{
            "type": "text",
            "text": f"{req['input']['prompt']} --resolution 720p --duration {duration} --ratio 9:16 --generate_audio true",
        }]
        assets_by_role = {"唯一出镜人物": person, "门店环境": scene, "产品或仪器": product}
        for media_item in req.get("input", {}).get("media", []):
            asset = assets_by_role.get(media_item.get("role"))
            # Debug payloads are persisted in data/db.json.  Never put a TOS
            # pre-signed URL (temporary read credential) into that record.
            if asset and asset.get("storage_provider") == "tos":
                url = f"tos-private://{asset.get('storage_key', 'missing-key')} (提交时生成临时签名地址)"
            else:
                url = provider._asset_reference(asset)
            content.append({
                "type": "image_url",
                "image_url": {"url": url or f"未绑定素材：{(asset or {}).get('name', '缺少素材')}"},
                "role": "reference_image",
            })
        payloads.append({"shot_order": req.get("shot_order"), "payload": {"model": provider.model, "content": content}})
    return payloads


def add_coin_transaction(user_id, amount, reason, related_type="", related_id=None):
    tx = {
        "id": next_id(DB["coin_transactions"]),
        "user_id": user_id,
        "amount": int(amount),
        "reason": reason,
        "related_type": related_type,
        "related_id": related_id,
        "created_at": now(),
    }
    DB["coin_transactions"].append(tx)
    return tx


def spend_coins(user, amount, reason, related_type="", related_id=None):
    amount = int(amount)
    if int(user.get("coin_balance", 0)) < amount:
        raise ValueError(f"{BILLING_NAME}余额不足，请先充值")
    user["coin_balance"] = int(user.get("coin_balance", 0)) - amount
    return add_coin_transaction(user["id"], -amount, reason, related_type, related_id)


def recharge_coins(user, amount, reason="管理员充值", related_type="admin_adjust", related_id=None):
    amount = int(amount)
    if amount <= 0:
        raise ValueError(f"充值{BILLING_NAME}必须大于 0")
    user["coin_balance"] = int(user.get("coin_balance", 0)) + amount
    return add_coin_transaction(user["id"], amount, reason, related_type, related_id)


def refund_coins(user, amount, reason, related_type="", related_id=None):
    amount = int(amount)
    if amount <= 0:
        return None
    user["coin_balance"] = int(user.get("coin_balance", 0)) + amount
    return add_coin_transaction(user["id"], amount, reason, related_type, related_id)


def store_for(user_id):
    stores = [s for s in DB["stores"] if s["user_id"] == user_id]
    if not stores:
        return None
    user = next((u for u in DB["users"] if u["id"] == user_id), None)
    active_id = user.get("active_store_id") if user else None
    return next((s for s in stores if s["id"] == active_id), None) or stores[0]


def persist_group_buy_confirmation_plan(user, plan):
    """Persist one confirmed store/offer plan under the existing JSON lock."""
    if not isinstance(plan, dict) or plan.get("user_id") != user.get("id"):
        raise GroupBuyWorkspaceError(
            "persistence_plan_invalid",
            "待保存的团购资料不属于当前账号",
        )
    store_plan = plan.get("store") if isinstance(plan.get("store"), dict) else {}
    offer_plan = plan.get("offer") if isinstance(plan.get("offer"), dict) else {}
    created_store = None
    created_offer = None
    previous_active_store_id = user.get("active_store_id")

    with LOCK:
        try:
            if store_plan.get("action") == "reuse":
                requested_store_id = int(
                    (store_plan.get("values") or {}).get("id") or 0
                )
                store = next(
                    (
                        item for item in DB.get("stores", [])
                        if item.get("id") == requested_store_id
                        and item.get("user_id") == user["id"]
                    ),
                    None,
                )
                if not store:
                    raise GroupBuyWorkspaceError(
                        "store_not_found", "所选门店不存在或已失效"
                    )
            elif store_plan.get("action") == "create":
                values = store_plan.get("values") or {}
                name = str(values.get("name") or "").strip()
                try:
                    profile = normalized_store_profile(
                        values,
                        include_defaults=True,
                    )
                except ValueError as exc:
                    raise GroupBuyWorkspaceError(
                        "store_proposal_invalid", str(exc)
                    ) from exc
                owned_stores = [
                    item for item in DB.get("stores", [])
                    if item.get("user_id") == user["id"]
                ]
                city = str(values.get("city") or "").strip()
                if city:
                    existing, ambiguous = match_existing_store_identity(
                        name,
                        city,
                        owned_stores,
                    )
                else:
                    normalized_name = normalize_store_identity(name)
                    same_name_stores = [
                        item for item in owned_stores
                        if normalize_store_identity(item.get("name"))
                        == normalized_name
                    ]
                    existing = (
                        same_name_stores[0]
                        if len(same_name_stores) == 1 else None
                    )
                    ambiguous = len(same_name_stores) > 1
                if ambiguous:
                    raise GroupBuyWorkspaceError(
                        "ambiguous_store_match",
                        (
                            "已经存在多个同名门店，请先明确选择"
                            if not city else
                            "已经存在多个同名同城门店，请先明确选择"
                        ),
                    )
                if existing:
                    store = existing
                else:
                    store = {
                        "id": next_id(DB["stores"]),
                        "user_id": user["id"],
                        "name": name,
                        "industry": str(
                            values.get("industry") or "美业"
                        ).strip() or "美业",
                        "city": str(values.get("city") or "").strip(),
                        "main_project": str(
                            values.get("main_project") or ""
                        ).strip(),
                        "description": str(
                            values.get("description") or ""
                        ).strip(),
                        **profile,
                        "created_at": now(),
                    }
                    DB["stores"].append(store)
                    created_store = store
                    ensure_platform_assets_for_store(DB, store)
            else:
                raise GroupBuyWorkspaceError(
                    "persistence_plan_invalid", "门店保存计划无效"
                )

            if offer_plan.get("action") == "reuse":
                requested_offer_id = int(
                    (offer_plan.get("values") or {}).get("id") or 0
                )
                offer = next(
                    (
                        item for item in DB.get("store_offers", [])
                        if item.get("id") == requested_offer_id
                        and item.get("store_id") == store["id"]
                        and item.get("status", "active") == "active"
                    ),
                    None,
                )
                if not offer:
                    raise GroupBuyWorkspaceError(
                        "offer_not_found", "所选团购项目不存在或已失效"
                    )
            elif offer_plan.get("action") == "create":
                try:
                    offer_values = {
                        **(offer_plan.get("values") or {}),
                        # Reaching this callback means the merchant has seen
                        # the structured card and explicitly confirmed it.
                        # Reuse the existing offer validator while recording
                        # that confirmation instead of inventing a parallel
                        # persistence contract for the workspace.
                        "components_confirmed": True,
                    }
                    normalized = normalized_store_offer(
                        offer_values
                    )
                except ValueError as exc:
                    raise GroupBuyWorkspaceError(
                        "offer_proposal_invalid", str(exc)
                    ) from exc
                existing_offer = next(
                    (
                        item for item in DB.get("store_offers", [])
                        if item.get("store_id") == store["id"]
                        and item.get("status", "active") == "active"
                        and str(item.get("name") or "").strip().casefold()
                        == str(normalized.get("name") or "").strip().casefold()
                    ),
                    None,
                )
                if existing_offer:
                    offer = existing_offer
                else:
                    timestamp = now()
                    offer = {
                        "id": next_id(DB["store_offers"]),
                        "store_id": store["id"],
                        **normalized,
                        "version": 1,
                        "status": "active",
                        "created_at": timestamp,
                        "updated_at": timestamp,
                    }
                    DB["store_offers"].append(offer)
                    created_offer = offer
            else:
                raise GroupBuyWorkspaceError(
                    "persistence_plan_invalid", "团购项目保存计划无效"
                )

            user["active_store_id"] = store["id"]
            save_db(DB)
        except Exception:
            if created_offer in DB.get("store_offers", []):
                DB["store_offers"].remove(created_offer)
            if created_store in DB.get("stores", []):
                DB["stores"].remove(created_store)
                DB["assets"] = [
                    item for item in DB.get("assets", [])
                    if item.get("store_id") != created_store.get("id")
                ]
            if previous_active_store_id is None:
                user.pop("active_store_id", None)
            else:
                user["active_store_id"] = previous_active_store_id
            raise

    return {
        "store": json.loads(json.dumps(store, ensure_ascii=False)),
        "offer": json.loads(json.dumps(offer, ensure_ascii=False)),
    }


def _create_minimal_store_from_brief(user, store_brief):
    """Create the smallest recoverable store record for first-run creation."""
    store_brief = str(store_brief or "").strip()
    if not store_brief:
        raise CreationRunStageError("请先用一句话介绍门店")
    if len(store_brief) > 500:
        raise CreationRunStageError("门店介绍不能超过 500 个字")

    name_match = re.search(
        r"[\u4e00-\u9fffA-Za-z0-9]{2,24}(?:按摩店|推拿店|养生馆|理疗馆|SPA馆|会所|中心)",
        store_brief,
        re.IGNORECASE,
    )
    store_name = str(name_match.group(0) if name_match else "").strip()
    for prefix in ("我是", "我们是", "我是一家", "我们是一家", "一家", "一个", "这家", "我的"):
        if store_name.startswith(prefix):
            store_name = store_name[len(prefix):].strip()
    store_name = store_name or "我的按摩门店"
    city_match = re.search(
        r"(?:在|位于)([\u4e00-\u9fff]{2,8})(?:市|区|附近|开|做|经营)",
        store_brief,
    )
    city = str(city_match.group(1) if city_match else "").strip()

    with LOCK:
        existing = store_for(user["id"])
        if existing:
            return existing
        store = {
            "id": next_id(DB["stores"]),
            "user_id": user["id"],
            "name": store_name,
            "industry": "按摩推拿",
            "city": city,
            "description": store_brief,
            "main_project": "按摩推拿到店服务",
            "business_district": "",
            "address": "",
            "store_features": [],
            "professional_strengths": [],
            "environment_strengths": [],
            "target_customers": [],
            "default_cta": "",
            "forbidden_claims": [],
            "profile_incomplete": True,
            "onboarding_source": "creation_run_store_brief",
            "created_at": now(),
        }
        previous_active_id = user.get("active_store_id")
        asset_count = len(DB.get("assets", []))
        DB["stores"].append(store)
        user["active_store_id"] = store["id"]
        ensure_platform_assets_for_store(DB, store)
        try:
            save_db(DB)
        except Exception:
            DB["stores"].remove(store)
            del DB["assets"][asset_count:]
            if previous_active_id is None:
                user.pop("active_store_id", None)
            else:
                user["active_store_id"] = previous_active_id
            raise CreationRunStageError(
                "门店资料暂时无法保存，请稍后重试",
                status=500,
            )
    return store


def store_by_id(store_id):
    try:
        store_id = int(store_id or 0)
    except (TypeError, ValueError):
        return None
    return next((store for store in DB["stores"] if store["id"] == store_id), None)


def week_key():
    year, week, _ = datetime.now(timezone.utc).astimezone().isocalendar()
    return f"{year}-W{week:02d}"


def free_refresh_status(user):
    key = week_key()
    info = user.setdefault("weekly_free_idea_refresh", {})
    membership = user.get("membership") or {}
    member_plan = next((x for x in BILLING_MEMBERSHIPS if x["id"] == membership.get("plan_id")), None)
    free_limit = int((member_plan or BILLING_MEMBERSHIPS[0]).get("free_idea_refresh", 3))
    if info.get("week_key") != key:
        info.update({"week_key": key, "used_count": 0, "free_limit": free_limit})
    info["free_limit"] = free_limit
    info.setdefault("used_count", 0)
    remaining = max(0, int(info["free_limit"]) - int(info["used_count"]))
    return {"week_key": key, "used_count": int(info["used_count"]), "free_limit": int(info["free_limit"]), "remaining": remaining}


def public_idea_record(record):
    return json.loads(json.dumps(record, ensure_ascii=False))


def public_creative_chat(chat):
    if not chat:
        return None
    result = json.loads(json.dumps(chat, ensure_ascii=False))
    result.pop("user_id", None)
    result.pop("store_id", None)
    return result


def normalize_creative_module_ids(value):
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ValueError("创意板块必须是数组")
    module_ids = []
    for raw in value:
        module_id = str(raw or "").strip()
        if module_id and module_id not in module_ids:
            module_ids.append(module_id)
    if len(module_ids) > 3:
        raise ValueError("一条创意最多选择一个主板块和两个辅助板块")
    found = {item["id"] for item in modules_by_ids(module_ids)}
    missing = [module_id for module_id in module_ids if module_id not in found]
    if missing:
        raise ValueError("创意板块不存在或已下线：" + "、".join(missing[:3]))
    return module_ids


def creative_chat_for(user_id, store_id, chat_id):
    try:
        chat_id = int(chat_id or 0)
    except (TypeError, ValueError):
        return None
    return next((
        item for item in DB.get("creative_chats", [])
        if item.get("id") == chat_id
        and item.get("user_id") == user_id
        and item.get("store_id") == store_id
    ), None)


def apply_creative_chat_version(chat, version_id=None):
    """Make one saved Chat version authoritative for downstream generation."""
    versions = chat.get("versions") if isinstance(chat.get("versions"), list) else []
    if not versions:
        raise ValueError("创意共创还没有可应用的版本")
    try:
        requested_id = int(version_id or chat.get("pending_version_id") or versions[-1].get("id") or 0)
    except (TypeError, ValueError):
        raise ValueError("创意版本标识无效")
    target = next((item for item in versions if int(item.get("id") or 0) == requested_id), None)
    if not target or not isinstance(target.get("creative_card"), dict):
        raise ValueError("创意版本不存在")
    applied_at = now()
    for item in versions:
        if item.get("status") in ("applied", "pending") and item is not target:
            item["status"] = "saved"
    target["status"] = "applied"
    target["applied_at"] = applied_at
    chat["creative_card"] = json.loads(json.dumps(target["creative_card"], ensure_ascii=False))
    chat["applied_version_id"] = target["id"]
    chat["pending_card"] = None
    chat["pending_version_id"] = None
    chat["updated_at"] = applied_at
    return target


def sync_applied_creative_chat(chat):
    """Keep scoped idea state and already-linked idea records on the applied card."""
    state = idea_goal_state_for(
        chat["user_id"], chat["store_id"], chat.get("video_goal", "project_ad"),
        chat.get("ad_kind", "project"), True, chat.get("presenter_mode", "platform"),
        "creative", chat.get("target_duration", 30), chat.get("creative_module_ids", []),
        chat.get("presenter_preference"),
    )
    state.update({
        "creative_chat_id": chat["id"],
        "creative_module_ids": list(chat.get("creative_module_ids") or []),
        "creation_mode": "creative",
        "target_duration": normalize_target_duration(chat.get("target_duration", 30)),
        "updated_at": now(),
    })
    associated_record_ids = {
        int(item.get("id") or 0)
        for item in DB.get("ad_ideas", [])
        if item.get("user_id") == chat["user_id"]
        and item.get("store_id") == chat["store_id"]
        and item.get("creative_chat_id") == chat["id"]
    }
    if state.get("idea_record_id"):
        associated_record_ids.add(int(state["idea_record_id"]))
    for record in DB.get("ad_ideas", []):
        if int(record.get("id") or 0) not in associated_record_ids:
            continue
        if record.get("user_id") != chat["user_id"] or record.get("store_id") != chat["store_id"]:
            continue
        record["creative_chat_id"] = chat["id"]
        record["creative_chat_version_id"] = chat.get("applied_version_id")
        record["creative_card"] = json.loads(json.dumps(chat.get("creative_card") or {}, ensure_ascii=False))
        record["updated_at"] = now()
    return state


def normalized_ad_kind(video_goal, ad_kind=None):
    return str(ad_kind or "project").strip() if video_goal == "project_ad" else "project"


def normalize_presenter_preference(value=None, presenter_mode="platform"):
    preference = str(value or "").strip().lower()
    if not preference:
        mode = normalize_presenter_mode(presenter_mode)
        # A missing preference on the historical ``platform`` presenter mode
        # meant "let the product choose a suitable presenter", not "lock this
        # scope to platform-only people".  Keep that compatibility while still
        # allowing an explicit ``platform`` preference to form its own exact
        # state.
        if mode == "none":
            return "none"
        if mode == "own":
            return "own"
        return "auto"
    if preference not in ("auto", "platform", "own", "none"):
        raise ValueError("人物偏好只能选择智能匹配、平台人物、商家真人或无人出镜")
    return preference


def idea_goal_state_for(
    user_id,
    store_id,
    video_goal,
    ad_kind="project",
    create=False,
    presenter_mode="platform",
    creation_mode="standard",
    target_duration=30,
    creative_module_ids=None,
    presenter_preference=None,
):
    ad_kind = normalized_ad_kind(video_goal, ad_kind)
    presenter_mode = normalize_presenter_mode(presenter_mode)
    presenter_preference = normalize_presenter_preference(
        presenter_preference, presenter_mode,
    )
    creation_mode = normalize_creation_mode(creation_mode)
    target_duration = normalize_target_duration(target_duration)
    creative_module_ids = (
        [str(value) for value in (creative_module_ids or []) if str(value).strip()]
        if creation_mode == "creative" else []
    )
    state = next((x for x in DB["idea_goal_states"] if x["user_id"] == user_id and x["store_id"] == store_id and x["video_goal"] == video_goal and x.get("ad_kind", "project") == ad_kind and x.get("presenter_mode", "platform") == presenter_mode and normalize_presenter_preference(x.get("presenter_preference"), x.get("presenter_mode", "platform")) == presenter_preference and x.get("creation_mode") == creation_mode and int(x.get("target_duration") or 0) == target_duration and list(x.get("creative_module_ids") or []) == creative_module_ids), None)
    if not state and create:
        state = {
            "id": next_id(DB["idea_goal_states"]),
            "user_id": user_id,
            "store_id": store_id,
            "video_goal": video_goal,
            "ad_kind": ad_kind,
            "presenter_mode": presenter_mode,
            "presenter_preference": presenter_preference,
            "creation_mode": creation_mode,
            "target_duration": target_duration,
            "creative_module_ids": creative_module_ids,
            "creative_chat_id": None,
            "idea_record_id": None,
            "selected_idea_index": 0,
            "created_at": now(),
            "updated_at": now(),
        }
        DB["idea_goal_states"].append(state)
    return state


def initial_idea_batch_available(
    user_id,
    store_id,
    video_goal,
    ad_kind="project",
    creation_mode="standard",
    flow_type="legacy",
):
    """Grant one free starter batch per store and creative direction.

    Presenter mode is intentionally not part of the grant key so switching between
    platform and merchant presenters cannot create additional free batches.
    """
    ad_kind = normalized_ad_kind(video_goal, ad_kind)
    creation_mode = normalize_creation_mode(creation_mode)
    return not any(
        record.get("user_id") == user_id
        and record.get("store_id") == store_id
        and record.get("video_goal", "project_ad") == video_goal
        and normalized_ad_kind(video_goal, record.get("ad_kind")) == ad_kind
        and record.get("creation_mode", "standard") == creation_mode
        and (
            record.get("flow_type") == "local_campaign"
            if flow_type == "local_campaign"
            else record.get("flow_type") != "local_campaign"
        )
        for record in DB["ad_ideas"]
    )


def legacy_compatible_idea_record(
    user_id,
    store_id,
    video_goal,
    ad_kind="project",
    presenter_mode="platform",
    presenter_preference=None,
):
    """Return a read-only pre-versioned idea record for an otherwise empty scope.

    This is deliberately separate from ``idea_goal_state_for``.  Legacy
    records must never become an exact 20/30/40, standard/creative state,
    otherwise new scopes would cross-contaminate each other.
    """
    ad_kind = normalized_ad_kind(video_goal, ad_kind)
    presenter_mode = normalize_presenter_mode(presenter_mode)
    presenter_preference = normalize_presenter_preference(
        presenter_preference, presenter_mode,
    )
    matches = [
        record
        for record in DB.get("ad_ideas", [])
        if record.get("user_id") == user_id
        and record.get("store_id") == store_id
        and record.get("video_goal", "project_ad") == video_goal
        and normalized_ad_kind(video_goal, record.get("ad_kind")) == ad_kind
        and ("creation_mode" not in record or "target_duration" not in record)
        and record.get("status", "active") == "active"
    ]
    if presenter_preference == "auto":
        platform_matches = [
            record for record in matches
            if normalize_presenter_mode(
                record.get("presenter_mode", "platform")
            ) == "platform"
        ]
        if platform_matches:
            matches = platform_matches
    else:
        desired_mode = (
            presenter_preference
            if presenter_preference in ("platform", "own", "none")
            else presenter_mode
        )
        matches = [
            record for record in matches
            if normalize_presenter_mode(
                record.get("presenter_mode", "platform")
            ) == desired_mode
        ]
    return max(matches, key=lambda item: int(item.get("id") or 0), default=None)


def idea_record_for_request(user_id, store_id, request_id, flow_type=None):
    request_id = str(request_id or "").strip()
    if not request_id:
        return None
    return next((
        record for record in DB["ad_ideas"]
        if record.get("user_id") == user_id
        and record.get("store_id") == store_id
        and record.get("request_id") == request_id
        and (
            flow_type is None
            or (
                record.get("flow_type") == "local_campaign"
                if flow_type == "local_campaign"
                else record.get("flow_type") != "local_campaign"
            )
        )
    ), None)


def customized_idea_for_request(user_id, store_id, request_id):
    record = idea_record_for_request(user_id, store_id, request_id, "legacy")
    return record if record and record.get("source") == "customized" else None


def public_idea_goal_state(state):
    if not state:
        return None
    record = next((x for x in DB["ad_ideas"] if x["id"] == state.get("idea_record_id")), None)
    return {**json.loads(json.dumps(state, ensure_ascii=False)), "idea_record": public_idea_record(record) if record else None}


def public_idea_batch_with_record(batch):
    if not batch:
        return None
    with LOCK:
        idea_record = next(
            (
                item
                for item in DB.get("ad_ideas", [])
                if item.get("id") == batch.get("idea_record_id")
            ),
            None,
        )
        return public_idea_batch(batch, idea_record)


def batch_matches_route(batch, route_name):
    """Keep the retained advanced flow isolated from local campaign batches."""
    is_campaign = bool(batch and batch.get("flow_type") == "local_campaign")
    return is_campaign if route_name == "script-batches" else not is_campaign


class IdeaBatchRequestError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = int(status)


def idea_scope_key(
    user_id,
    store_id,
    video_goal,
    ad_kind,
    presenter_mode,
    creation_mode,
    target_duration,
    creative_module_ids,
    presenter_preference=None,
):
    return json.dumps(
        {
            "user_id": int(user_id),
            "store_id": int(store_id),
            "video_goal": str(video_goal),
            "ad_kind": normalized_ad_kind(video_goal, ad_kind),
            "presenter_mode": normalize_presenter_mode(presenter_mode),
            "presenter_preference": normalize_presenter_preference(
                presenter_preference, presenter_mode,
            ),
            "creation_mode": normalize_creation_mode(creation_mode),
            "target_duration": normalize_target_duration(target_duration),
            "creative_module_ids": list(creative_module_ids or []),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def idea_locked_scope_key(
    base_scope_key,
    *,
    object_name="",
    object_description="",
    person_asset_id=None,
    scene_asset_id=None,
    product_asset_id=None,
    creative_chat_id=None,
    creative_chat_version_id=None,
):
    """Extend the state scope with facts that must not cross batch boundaries."""
    return json.dumps(
        {
            "base_scope_key": base_scope_key,
            "object_name": str(object_name or "").strip(),
            "object_description": str(object_description or "").strip(),
            "person_asset_id": int(person_asset_id or 0) or None,
            "scene_asset_id": int(scene_asset_id or 0) or None,
            "product_asset_id": int(product_asset_id or 0) or None,
            "creative_chat_id": int(creative_chat_id or 0) or None,
            "creative_chat_version_id": int(creative_chat_version_id or 0) or None,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def idea_record_locked_scope_key(record):
    """Return the exact input scope represented by a saved idea record."""
    if not record:
        return None
    base_scope_key = idea_scope_key(
        record.get("user_id"),
        record.get("store_id"),
        record.get("video_goal", "project_ad"),
        record.get("ad_kind", "project"),
        record.get("presenter_mode", "platform"),
        record.get("creation_mode", "standard"),
        record.get("target_duration", 30),
        record.get("creative_module_ids", []),
        record.get("presenter_preference"),
    )
    return idea_locked_scope_key(
        base_scope_key,
        object_name=record.get("object_name", ""),
        object_description=record.get("object_description", ""),
        # Creative state is intentionally independent from concrete material
        # ids.  Older versioned records may still carry these snapshot fields,
        # but they must not prevent restoration after the material-flow
        # migration.
        person_asset_id=None,
        scene_asset_id=None,
        product_asset_id=None,
        creative_chat_id=record.get("creative_chat_id"),
        creative_chat_version_id=record.get("creative_chat_version_id"),
    )


def resolve_idea_batch_context(user, body, *, store_override=None):
    """Validate and lock the same idea inputs used by the existing flow."""
    if user.get("role") != "merchant":
        raise IdeaBatchRequestError("管理员不能创建商家广告", 403)
    store = store_override or store_for(user["id"])
    if not store or store.get("user_id") != user["id"]:
        raise IdeaBatchRequestError("请先完善门店资料")
    video_goal = str(body.get("video_goal", "project_ad")).strip()
    if video_goal not in ("ip_building", "project_ad", "store_traffic"):
        raise IdeaBatchRequestError("请选择有效的视频方向")
    ad_kind = normalized_ad_kind(video_goal, body.get("ad_kind", "project"))
    if ad_kind not in ("product", "project"):
        raise IdeaBatchRequestError("请选择产品广告或项目广告")
    request_id = str(body.get("request_id", "")).strip() or f"idea-batch-{secrets.token_hex(10)}"
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,96}", request_id):
        raise IdeaBatchRequestError("创意请求标识无效")
    object_name = str(body.get("object_name", "")).strip() or store.get("main_project", "")
    object_description = str(body.get("object_description", "")).strip()
    if video_goal == "project_ad" and not object_name:
        raise IdeaBatchRequestError("请先输入产品或项目名称")
    creation_mode = normalize_creation_mode(body.get("creation_mode", "standard"))
    try:
        raw_duration = int(body.get("target_duration", 30))
    except (TypeError, ValueError):
        raw_duration = 0
    if raw_duration not in (20, 30, 40):
        raise IdeaBatchRequestError("创意视频时长只能选择 20、30 或 40 秒")
    target_duration = normalize_target_duration(raw_duration)
    try:
        creative_module_ids = (
            normalize_creative_module_ids(body.get("creative_module_ids", []))
            if creation_mode == "creative"
            else []
        )
    except ValueError as exc:
        raise IdeaBatchRequestError(str(exc)) from exc
    try:
        creative_chat_id = int(body.get("creative_chat_id", 0) or 0) or None
    except (TypeError, ValueError) as exc:
        raise IdeaBatchRequestError("创意共创记录标识无效") from exc
    creative_chat = None
    creative_card = body.get("creative_card") if isinstance(body.get("creative_card"), dict) else None
    if creative_chat_id:
        if creation_mode != "creative":
            raise IdeaBatchRequestError("创意共创记录只能用于创意版")
        creative_chat = creative_chat_for(user["id"], store["id"], creative_chat_id)
        if not creative_chat:
            raise IdeaBatchRequestError("创意共创记录不存在", 404)
        creative_module_ids = list(creative_chat.get("creative_module_ids") or [])
        target_duration = normalize_target_duration(creative_chat.get("target_duration", 30))
        creative_card = creative_chat.get("creative_card") or creative_card
        video_goal = str(creative_chat.get("video_goal") or video_goal)
        ad_kind = normalized_ad_kind(video_goal, creative_chat.get("ad_kind") or ad_kind)
        locked_facts = creative_chat.get("locked_facts") or {}
        object_name = str(locked_facts.get("object_name") or creative_chat.get("object_name") or object_name)
        object_description = str(
            locked_facts.get("object_description")
            or creative_chat.get("object_description")
            or object_description
        )
    try:
        presenter_mode = normalize_presenter_mode(
            (creative_chat or {}).get("presenter_mode", body.get("presenter_mode")),
            body.get("person_asset_id"),
        )
    except ValueError as exc:
        raise IdeaBatchRequestError(str(exc)) from exc
    requested_presenter_preference = str(
        body.get("presenter_preference") or ""
    ).strip().lower()
    presenter_preference = requested_presenter_preference
    if not presenter_preference:
        presenter_preference = "none" if presenter_mode == "none" else "auto"
    if presenter_preference not in ("auto", "platform", "own", "none"):
        raise IdeaBatchRequestError("人物偏好只能选择智能匹配、平台人物、商家真人或无人出镜")
    if presenter_mode == "none":
        presenter_preference = "none"
    if creative_chat:
        chat_presenter_preference = normalize_presenter_preference(
            creative_chat.get("presenter_preference"),
            creative_chat.get("presenter_mode", presenter_mode),
        )
        if (
            requested_presenter_preference
            and presenter_preference != chat_presenter_preference
        ):
            raise IdeaBatchRequestError("创意共创记录与当前人物偏好不匹配", 409)
        presenter_preference = chat_presenter_preference
    if video_goal == "ip_building" and presenter_preference == "none":
        raise IdeaBatchRequestError("人物 IP 必须使用固定品牌人物，不能选择无人出镜")
    # Creative batches deliberately do not bind concrete material ids.  The
    # selected script will produce an asset_plan and the user confirms actual
    # assets immediately before video planning.
    person = None
    scene = None
    product = None
    initial_requested = bool(body.get("initial_batch"))
    request_flow_type = (
        "local_campaign"
        if body.get("flow_type") == "local_campaign"
        else "legacy"
    )
    initial_grant = (
        initial_requested
        and initial_idea_batch_available(
            user["id"],
            store["id"],
            video_goal,
            ad_kind,
            creation_mode,
            request_flow_type,
        )
    )
    if initial_requested and not initial_grant:
        raise IdeaBatchRequestError("这个方向的首次方案已经生成，请主动确认后再换一组", 409)
    cost = BILLING_COSTS["idea_refresh"]
    free_status = free_refresh_status(user)
    try:
        max_coin_cost = int(body.get("max_coin_cost", cost))
    except (TypeError, ValueError) as exc:
        raise IdeaBatchRequestError("创意刷新费用确认无效") from exc
    if max_coin_cost < 0:
        raise IdeaBatchRequestError("创意刷新费用确认无效")
    if initial_grant:
        billing_mode = "initial"
    elif free_status["remaining"] > 0:
        billing_mode = "weekly_free"
    else:
        billing_mode = "coins"
        if max_coin_cost < cost:
            raise IdeaBatchRequestError("免费刷新状态已经变化，请重新确认本次费用", 409)
        if int(user.get("coin_balance", 0)) < cost:
            raise IdeaBatchRequestError(f"本周免费刷新已用完，{BILLING_NAME}余额不足，请先充值")
    base_scope_key = idea_scope_key(
        user["id"],
        store["id"],
        video_goal,
        ad_kind,
        presenter_mode,
        creation_mode,
        target_duration,
        creative_module_ids,
        presenter_preference,
    )
    scope_key = idea_locked_scope_key(
        base_scope_key,
        object_name=object_name,
        object_description=object_description,
        person_asset_id=None,
        scene_asset_id=None,
        product_asset_id=None,
        creative_chat_id=creative_chat_id,
        creative_chat_version_id=(creative_chat or {}).get("applied_version_id"),
    )
    return {
        "request_id": request_id,
        "user_id": user["id"],
        "store_id": store["id"],
        "scope_key": scope_key,
        "base_scope_key": base_scope_key,
        "video_goal": video_goal,
        "ad_kind": ad_kind,
        "presenter_mode": presenter_mode,
        "presenter_preference": presenter_preference,
        "creation_mode": creation_mode,
        "target_duration": target_duration,
        "creative_module_ids": creative_module_ids,
        "creative_chat_id": creative_chat_id,
        "creative_chat_version_id": (creative_chat or {}).get("applied_version_id"),
        "creative_card": json.loads(json.dumps(creative_card, ensure_ascii=False)) if creative_card else None,
        "object_name": object_name,
        "object_description": object_description,
        "person": json.loads(json.dumps(person, ensure_ascii=False)) if person else None,
        "scene": json.loads(json.dumps(scene, ensure_ascii=False)) if scene else None,
        "product": json.loads(json.dumps(product, ensure_ascii=False)) if product else None,
        "store": json.loads(json.dumps(store, ensure_ascii=False)),
        "billing_authorization": {
            "status": "reserved",
            "mode": billing_mode,
            "idea_coin_cost": cost,
            "max_coin_cost": max_coin_cost,
            "week_key": free_status["week_key"],
            "initial_batch_requested": initial_requested,
            "initial_batch_granted": initial_grant,
            "reserved_at": now(),
        },
    }


def resolve_campaign_batch_context(user, body):
    """Lock one store offer into the existing persisted batch runtime."""
    if user.get("role") != "merchant":
        raise IdeaBatchRequestError("管理员不能创建商家广告", 403)
    store = store_for(user["id"])
    if not store:
        raise IdeaBatchRequestError("请先完善门店资料")
    try:
        creation_run_id = int(body.get("creation_run_id") or 0)
    except (TypeError, ValueError) as exc:
        raise IdeaBatchRequestError("一键成片任务标识无效") from exc
    creation_run = next(
        (
            item for item in DB.get("creation_runs", [])
            if creation_run_id
            and item.get("id") == creation_run_id
            and item.get("user_id") == user["id"]
        ),
        None,
    )
    if creation_run_id and not creation_run:
        raise IdeaBatchRequestError("一键成片任务不存在", 404)
    locked_presenter_profile = None
    batch_store = store
    if creation_run:
        run_store = store_by_id(creation_run.get("store_id"))
        if not run_store or run_store.get("user_id") != user["id"]:
            raise IdeaBatchRequestError("一键成片门店资料不存在", 404)
        batch_store = run_store
        store = run_store
        locked_snapshot = creation_run.get("locked_facts_snapshot") or {}
        locked_store = locked_snapshot.get("store")
        if isinstance(locked_store, dict):
            store = json.loads(json.dumps(locked_store, ensure_ascii=False))
        offer = locked_snapshot.get("offer")
        offer = (
            json.loads(json.dumps(offer, ensure_ascii=False))
            if isinstance(offer, dict) else {}
        )
        offer_id = creation_run.get("offer_id")
        locked_presenter = locked_snapshot.get("presenter") or {}
        locked_presenter_profile = safe_script_presenter_profile(
            locked_presenter.get("profile")
            or locked_snapshot.get("presenter_profile")
        )
    else:
        try:
            offer_id = int(body.get("offer_id") or 0)
        except (TypeError, ValueError) as exc:
            raise IdeaBatchRequestError("请选择有效的团购项目") from exc
        offer = next(
            (
                item for item in DB.get("store_offers", [])
                if item.get("id") == offer_id
                and item.get("store_id") == store["id"]
                and item.get("status", "active") == "active"
            ),
            None,
        )
        if not offer:
            raise IdeaBatchRequestError("团购项目不存在或已停用", 404)
    platform = str(
        body.get("platform")
        or (creation_run or {}).get("platform")
        or ""
    ).strip().lower()
    if platform not in STORE_OFFER_PLATFORMS:
        raise IdeaBatchRequestError("发布平台只能选择抖音或美团")
    if offer.get("id") and platform not in (offer.get("platforms") or []):
        raise IdeaBatchRequestError("这个团购项目没有启用所选发布平台")
    script_pack_type = str(
        (creation_run or {}).get("script_pack_type")
        or body.get("script_pack_type")
        or ""
    ).strip()
    if script_pack_type not in ("", MASSAGE_C_END_SCRIPT_PACK):
        raise IdeaBatchRequestError("脚本包版本无效")
    raw_focuses = body.get("focuses", [])
    if not isinstance(raw_focuses, list):
        raise IdeaBatchRequestError("本次重点格式无效")
    allowed_focuses = {
        "deal",
        "offer",
        "environment",
        "selling_points",
        "trust",
        "light_story",
    }
    focuses = []
    for raw in raw_focuses:
        value = str(raw or "").strip()
        if not value:
            continue
        if value not in allowed_focuses:
            raise IdeaBatchRequestError("本次重点包含无效选项")
        if value not in focuses:
            focuses.append(value)
    extra_instruction = str(body.get("extra_instruction") or "").strip()
    if len(extra_instruction) > 300:
        raise IdeaBatchRequestError("一句话补充不能超过 300 个字")
    content_mode = str(body.get("content_mode") or "").strip().lower()
    if content_mode not in ("", "boss_talk", "ai_micro_story"):
        raise IdeaBatchRequestError("视频类型只能选择老板口播或 AI 轻剧情")
    try:
        requested_duration = int(body.get("target_duration") or 0)
    except (TypeError, ValueError):
        requested_duration = 0
    if content_mode == "ai_micro_story":
        execution_duration = 15 if requested_duration == 15 else 12
        campaign_presenter_mode = "generated"
        campaign_presenter_preference = "auto"
        campaign_creation_mode = "creative"
    elif content_mode == "boss_talk":
        execution_duration = (
            15
            if script_pack_type == MASSAGE_C_END_SCRIPT_PACK
            else 20
        )
        if (
            script_pack_type == MASSAGE_C_END_SCRIPT_PACK
            and creation_run
            and creation_run.get("presenter_binding_deferred")
        ):
            campaign_presenter_mode = "deferred"
        else:
            campaign_presenter_mode = normalize_presenter_mode(
                body.get("presenter_mode")
                or (creation_run or {}).get("presenter_mode")
                or "none",
            )
        if campaign_presenter_mode not in (
            "none", "platform", "own", "deferred",
        ):
            raise IdeaBatchRequestError("门店种草仅支持画外音或已授权老板人物")
        campaign_presenter_preference = (
            "auto"
            if campaign_presenter_mode == "deferred"
            else campaign_presenter_mode
        )
        campaign_creation_mode = "standard"
    else:
        execution_duration = 20
        campaign_presenter_mode = "none"
        campaign_presenter_preference = "none"
        campaign_creation_mode = "standard"
    presenter_profile = {}
    if campaign_presenter_mode in ("platform", "own"):
        presenter_profile = (
            locked_presenter_profile
            or safe_script_presenter_profile(
                default_presenter_profile(store.get("id"))
            )
        )
    asset_evidence = [
        {
            "asset_id": item.get("id"),
            "kind": item.get("kind"),
            "name": str(item.get("name") or "").strip(),
            "description": str(item.get("description") or "").strip(),
            "scene_role": str(item.get("scene_role") or "").strip(),
            "is_platform_asset": bool(item.get("is_platform_asset")),
        }
        for item in DB.get("assets", [])
        if item.get("store_id") == store.get("id")
        and item.get("status", "normal") == "normal"
        and item.get("kind") in ("person", "scene", "product")
    ]

    campaign_body = dict(body)
    campaign_body.update({
        "video_goal": "store_traffic",
        "ad_kind": "project",
        # The shared billing/scope resolver predates native campaign durations
        # campaign templates and only accepts its historical duration tiers.
        # Keep the native creation namespace for correct free/paid accounting,
        # then restore the native execution duration below.
        "creation_mode": campaign_creation_mode,
        "target_duration": 20,
        "object_name": str(offer.get("name") or store.get("main_project") or "").strip(),
        "object_description": extra_instruction,
        # The shared legacy scope resolver does not know the scripts-first
        # "deferred" mode. Feed it a neutral no-person billing scope, then
        # restore the real generation mode in context.update below.
        "presenter_mode": (
            "none"
            if campaign_presenter_mode == "deferred"
            else campaign_presenter_mode
        ),
        "presenter_preference": (
            "none"
            if campaign_presenter_mode == "deferred"
            else campaign_presenter_preference
        ),
        "creative_module_ids": [],
        "flow_type": "local_campaign",
        # Script generation never silently spends points. A client that wants a
        # paid refresh must send an explicit positive ceiling after confirmation.
        "max_coin_cost": int(body.get("max_coin_cost", 0) or 0),
    })
    if "initial_batch" not in body:
        campaign_body["initial_batch"] = initial_idea_batch_available(
            user["id"], store["id"], "store_traffic", "project",
            campaign_creation_mode,
            "local_campaign",
        )
    context = resolve_idea_batch_context(
        user,
        campaign_body,
        store_override=batch_store,
    )
    campaign_suffix = "|".join((
        "local_campaign",
        str(offer_id or "no-offer"),
        platform,
        script_pack_type or "legacy-pack",
        str(creation_run_id or ""),
        content_mode or "legacy",
        str(execution_duration),
        campaign_presenter_mode,
        ",".join(focuses),
        extra_instruction,
    ))
    context.update({
        "flow_type": "local_campaign",
        "scope_key": f"{context['scope_key']}|{campaign_suffix}",
        "base_scope_key": f"{context['base_scope_key']}|local_campaign",
        "offer_id": offer_id,
        "creation_run_id": creation_run_id or None,
        "script_pack_type": script_pack_type or None,
        "platform": platform,
        "focuses": focuses,
        "extra_instruction": extra_instruction,
        "content_mode": content_mode or None,
        "presenter_mode": campaign_presenter_mode,
        "presenter_preference": campaign_presenter_preference,
        "presenter_profile": presenter_profile,
        "creation_mode": campaign_creation_mode,
        "target_duration": execution_duration,
        "offer": json.loads(json.dumps(offer, ensure_ascii=False)),
        "store": json.loads(json.dumps(store, ensure_ascii=False)),
        "asset_evidence": json.loads(json.dumps(
            asset_evidence, ensure_ascii=False,
        )),
        "script_count": (
            MASSAGE_SCRIPT_CANDIDATE_COUNT
            if script_pack_type == MASSAGE_C_END_SCRIPT_PACK
            else 5
        ),
        "campaign_brief": {
            "objective": "c_end_group_buy_conversion",
            "offer_id": offer_id,
            "script_pack_type": script_pack_type or None,
            "platform": platform,
            "focuses": focuses,
            "extra_instruction": extra_instruction,
            "content_mode": content_mode or None,
            "presenter_profile": presenter_profile,
            "target_duration": execution_duration,
            "script_count": (
                MASSAGE_SCRIPT_CANDIDATE_COUNT
                if script_pack_type == MASSAGE_C_END_SCRIPT_PACK
                else 5
            ),
            "asset_evidence_count": len(asset_evidence),
        },
    })
    return context


def campaign_candidate_specs(context):
    """Pair independent copy, visual, and conversion-ending routes."""
    copy_routes = campaign_script_routes(
        context.get("script_pack_type"),
        store=context.get("store"),
        offer=context.get("offer"),
        asset_evidence=context.get("asset_evidence"),
        selection_seed=context.get("request_id"),
    )
    if context.get("script_pack_type") != MASSAGE_C_END_SCRIPT_PACK:
        return tuple(copy_routes)
    visual_routes = select_massage_visual_routes(
        selection_seed=context.get("request_id") or "",
    )
    cta_routes = select_massage_cta_routes(
        selection_seed=context.get("request_id") or "",
    )
    if not len(copy_routes) == len(visual_routes) == len(cta_routes):
        raise ValueError("文案、视觉与结尾路线数量不一致")
    return tuple(
        {
            **copy_route,
            "visual_route_id": visual_route["visual_route_id"],
            "visual_route_name": visual_route["name"],
            "cta_route_id": cta_route["cta_route_id"],
            "cta_route_name": cta_route["name"],
        }
        for copy_route, visual_route, cta_route in zip(
            copy_routes, visual_routes, cta_routes,
        )
    )


def generate_batch_candidate(batch, candidate):
    scope = batch.get("locked_scope") or {}
    if batch.get("flow_type") == "local_campaign" or scope.get("flow_type") == "local_campaign":
        idea, source, warning = generate_campaign_script_candidate(
            store=scope.get("store") or {},
            offer=scope.get("offer") or {},
            platform=scope.get("platform", "douyin"),
            focuses=scope.get("focuses") or [],
            extra_instruction=scope.get("extra_instruction", ""),
            route_id=candidate.get("route_id"),
            presenter_mode=scope.get("presenter_mode", "none"),
            content_mode=scope.get("content_mode"),
            target_duration=scope.get("target_duration"),
            script_pack_type=scope.get("script_pack_type"),
            presenter_profile=scope.get("presenter_profile"),
            asset_evidence=scope.get("asset_evidence") or [],
            visual_route_id=candidate.get("visual_route_id"),
            cta_route_id=candidate.get("cta_route_id"),
        )
        idea["candidate_id"] = str(
            candidate.get("candidate_id") or ""
        ).strip()
        idea["display_order"] = candidate.get("display_order")
        for key in (
            "visual_route_id", "visual_route_name",
            "cta_route_id", "cta_route_name",
        ):
            if candidate.get(key) not in (None, ""):
                idea[key] = candidate[key]
        return {
            "idea": idea,
            "source": "fallback" if source == "fallback" else "ai",
            "warning": warning,
            "diagnostic": last_text_llm_call(),
        }
    idea, source, warning = generate_ad_idea_candidate(
        store=scope.get("store") or {},
        ad_kind=scope.get("ad_kind", "project"),
        object_name=scope.get("object_name", ""),
        route_id=candidate.get("route_id"),
        object_description=scope.get("object_description", ""),
        person=scope.get("person"),
        scene=scope.get("scene"),
        product=scope.get("product"),
        video_goal=scope.get("video_goal", "project_ad"),
        presenter_mode=scope.get("presenter_mode", "platform"),
        creation_mode=scope.get("creation_mode", "standard"),
        target_duration=scope.get("target_duration", 30),
        creative_module_ids=scope.get("creative_module_ids", []),
        creative_card=scope.get("creative_card"),
    )
    return {
        "idea": idea,
        "source": "fallback" if source == "fallback" else "ai",
        "warning": warning,
        "diagnostic": last_text_llm_call(),
    }


def _duplicate_candidate_ids(candidates, *, script_semantics=False):
    """Return only the later candidates that repeat an accepted event.

    Five independent model calls often keep the route labels different while
    converging on the same "项目名称 + 通用 CTA" script.  Exact-field equality
    cannot catch that.  Compare the actual event and locked dialogue while
    keeping the first valid candidate available to the merchant.
    """
    if not script_semantics:
        duplicate_ids = set()
        for field in ("creative_mechanism", "first_hook", "visual_hook"):
            seen = set()
            for candidate in candidates:
                value = re.sub(
                    r"\s+",
                    "",
                    str((candidate.get("result") or {}).get(field, "")),
                )
                if not value or value in seen:
                    if candidate.get("candidate_id"):
                        duplicate_ids.add(candidate["candidate_id"])
                    continue
                seen.add(value)
        return duplicate_ids

    def compact(value):
        return re.sub(
            r"[\s，。！？、；：,.!?;:'\"“”‘’（）()\[\]《》—…-]+",
            "",
            str(value or "").lower(),
        )

    def bigrams(value):
        value = compact(value)
        return {
            value[index:index + 2]
            for index in range(max(0, len(value) - 1))
        }

    def overlap(left, right):
        left_pairs = bigrams(left)
        right_pairs = bigrams(right)
        if not left_pairs or not right_pairs:
            return 0.0
        return len(left_pairs & right_pairs) / len(
            left_pairs | right_pairs
        )

    def result_text(result, fields):
        return "｜".join(
            compact(result.get(field))
            for field in fields
            if compact(result.get(field))
        )

    duplicate_ids = set()
    accepted = []
    event_fields = (
        "creative_event",
        "interaction_trigger",
        "emotional_turn",
        "creative_mechanism",
        "first_hook",
        "visual_hook",
        "why_this_works",
    )
    for candidate in candidates:
        result = (
            candidate.get("result")
            if isinstance(candidate.get("result"), dict)
            else {}
        )
        candidate_id = candidate.get("candidate_id")
        event_text = result_text(result, event_fields)
        script = (
            result.get("script_json")
            if isinstance(result.get("script_json"), dict)
            else {}
        )
        dialogue_text = compact(
            result.get("full_dialogue")
            or script.get("full_dialogue")
            or script.get("script_text")
        )
        hook_text = compact(result.get("first_hook"))
        if not event_text or not dialogue_text or not hook_text:
            if candidate_id:
                duplicate_ids.add(candidate_id)
            continue
        repeated = False
        for prior_event, prior_dialogue, prior_hook in accepted:
            event_ratio = SequenceMatcher(
                None, event_text, prior_event,
            ).ratio()
            dialogue_ratio = SequenceMatcher(
                None, dialogue_text, prior_dialogue,
            ).ratio()
            hook_ratio = SequenceMatcher(
                None, hook_text, prior_hook,
            ).ratio()
            if (
                event_ratio >= 0.78
                or overlap(event_text, prior_event) >= 0.68
                or (
                    dialogue_ratio >= 0.78
                    and hook_ratio >= 0.58
                )
            ):
                repeated = True
                break
        if repeated:
            if candidate_id:
                duplicate_ids.add(candidate_id)
            continue
        accepted.append((event_text, dialogue_text, hook_text))
    return duplicate_ids


def _duplicate_visual_candidate_ids(candidates):
    """Catch route labels that still collapse into the same visible sequence."""
    def compact(value):
        return re.sub(
            r"[\s，。！？、；：,.!?;:'\"“”‘’（）()\[\]《》—…-]+",
            "",
            str(value or "").lower(),
        )

    def beat_texts(candidate):
        result = (
            candidate.get("result")
            if isinstance(candidate.get("result"), dict) else {}
        )
        script = (
            result.get("script_json")
            if isinstance(result.get("script_json"), dict) else {}
        )
        if script.get("visual_design_source") != "model_same_call":
            return []
        beats = (
            script.get("visual_beats")
            if isinstance(script.get("visual_beats"), list) else []
        )
        if len(beats) != 3:
            return []
        return [
            compact("｜".join((
                str((beat or {}).get("visual") or ""),
                str((beat or {}).get("primary_action") or ""),
                str((beat or {}).get("camera") or ""),
            )))
            for beat in beats
            if isinstance(beat, dict)
        ]

    duplicate_ids = set()
    accepted = []
    for candidate in candidates:
        texts = beat_texts(candidate)
        candidate_id = str(candidate.get("candidate_id") or "").strip()
        if len(texts) != 3 or any(not text for text in texts):
            continue
        repeated = False
        for prior in accepted:
            ratios = [
                SequenceMatcher(None, text, prior[index]).ratio()
                for index, text in enumerate(texts)
            ]
            if (
                sum(ratios) / len(ratios) >= 0.84
                or (
                    ratios[0] >= 0.88
                    and ratios[1] >= 0.76
                    and ratios[2] >= 0.88
                )
            ):
                repeated = True
                break
        if repeated:
            if candidate_id:
                duplicate_ids.add(candidate_id)
            continue
        accepted.append(texts)
    return duplicate_ids


def release_idea_batch_authorization(batch, warning):
    """Close a non-retryable batch without consuming points or free refreshes."""
    scope = batch.get("locked_scope") or {}
    authorization = batch.get("billing_authorization") or {}
    batch.update(
        {
            "status": "failed",
            "billing_status": "released",
            "billing_authorization": {
                **authorization,
                "status": "released",
                "released_at": now(),
            },
            "warning": str(warning or "这组方案未能保存，本次没有扣费")[:220],
            "completed_at": now(),
            "updated_at": now(),
        }
    )
    if batch.get("flow_type") != "local_campaign":
        state = idea_goal_state_for(
            batch["user_id"],
            batch["store_id"],
            scope.get("video_goal", "project_ad"),
            scope.get("ad_kind", "project"),
            False,
            scope.get("presenter_mode", "platform"),
            scope.get("creation_mode", "standard"),
            scope.get("target_duration", 30),
            scope.get("creative_module_ids", []),
            scope.get("presenter_preference"),
        )
        if state and state.get("active_batch_id") == batch.get("id"):
            state["active_batch_id"] = None
            state["updated_at"] = now()
    save_db(DB)
    return {
        "status": "failed",
        "billing_status": "released",
        "warning": batch["warning"],
    }


def finalize_idea_batch(
    batch_id,
    keep_fallback=False,
    *,
    selected_candidate_id=None,
    selected_run_id=None,
    video_cost_ceiling=None,
):
    """Assemble the existing official record and settle the batch once."""
    with LOCK:
        batch = next(
            (item for item in DB.get("ad_idea_batches", []) if item.get("id") == int(batch_id)),
            None,
        )
        if not batch:
            raise ValueError("创意批次不存在")
        early_selection = bool(selected_candidate_id)
        if batch.get("idea_record_id"):
            return {
                "status": (
                    "selected"
                    if batch.get("status") == "selected"
                    else "ready_fallback"
                    if batch.get("billing_status") == "free_fallback"
                    else "ready_ai"
                ),
                "idea_record_id": batch["idea_record_id"],
                "billing_status": batch.get("billing_status"),
            }
        all_candidates = sorted(
            batch.get("candidates") or [],
            key=lambda item: (int(item.get("display_order") or 999), item.get("candidate_id", "")),
        )
        scope = batch.get("locked_scope") or {}
        is_campaign = (
            batch.get("flow_type") == "local_campaign"
            or scope.get("flow_type") == "local_campaign"
        )
        selected_candidate = None
        selected_run = None
        if early_selection:
            if not is_campaign:
                raise ValueError("只有团购脚本批次支持提前选择")
            selected_candidate = next(
                (
                    item for item in all_candidates
                    if str(item.get("candidate_id") or "")
                    == str(selected_candidate_id)
                ),
                None,
            )
            if (
                not selected_candidate
                or selected_candidate.get("status") != "ready_ai"
                or selected_candidate.get("result_source") != "ai"
                or not isinstance(selected_candidate.get("result"), dict)
            ):
                raise ValueError("这条脚本还没有由 AI 完整生成，暂时不能选择")
            selected_candidate["result"]["candidate_id"] = str(
                selected_candidate_id,
            )
            selected_run = next(
                (
                    item for item in DB.get("creation_runs", [])
                    if item.get("id") == int(selected_run_id or 0)
                    and item.get("user_id") == batch.get("user_id")
                    and item.get("store_id") == batch.get("store_id")
                    and item.get("script_batch_id") == batch.get("id")
                    and item.get("mode") == "scripts_first"
                    and not item.get("job_id")
                ),
                None,
            )
            if not selected_run:
                raise ValueError("这条脚本对应的创作任务已经失效")
            candidates = [selected_candidate]
        else:
            candidates = all_candidates
        expected_count = (
            MASSAGE_SCRIPT_CANDIDATE_COUNT
            if is_campaign
            and scope.get("script_pack_type") == MASSAGE_C_END_SCRIPT_PACK
            else 5 if is_campaign else 3
        )
        if not early_selection and (
            len(candidates) != expected_count
            or any(not isinstance(item.get("result"), dict) for item in candidates)
        ):
            raise ValueError(
                f"{expected_count}条完整脚本尚未全部完成"
                if is_campaign else "三条方案尚未全部完成"
            )
        if (
            not early_selection
            and not keep_fallback
            and any(item.get("status") != "ready_ai" for item in candidates)
        ):
            raise ValueError("本组包含备用草稿，请先选择保留备用或重试")
        duplicate_ids = (
            set()
            if early_selection or is_campaign
            else _duplicate_candidate_ids(
                candidates,
                script_semantics=is_campaign,
            )
        )
        if duplicate_ids:
            for candidate in candidates:
                if candidate.get("candidate_id") in duplicate_ids:
                    candidate.update(
                        {
                            "status": "failed",
                            "failure_category": "duplicate_candidate",
                            "failure_message": (
                                "本条的开场事件或锁定台词与已完成脚本"
                                "过于相似，请只重写这一条"
                            ),
                            "retryable": True,
                            "updated_at": now(),
                        }
                    )
            return {
                "status": "awaiting_retry",
                "warning": "有方案与已完成方向过于相似，请重试标记方案",
            }
        try:
            if is_campaign:
                campaign_ideas = [item["result"] for item in candidates]
                campaign_content_mode = str(
                    scope.get("content_mode") or ""
                ).strip()
                native_script_pack = (
                    scope.get("script_pack_type")
                    == MASSAGE_C_END_SCRIPT_PACK
                )
                visual_route_ids = [
                    str(idea.get("visual_route_id") or "").strip()
                    for idea in campaign_ideas
                ]
                if (
                    native_script_pack
                    and not early_selection
                    and any(visual_route_ids)
                    and (
                        not all(visual_route_ids)
                        or len(set(visual_route_ids))
                        != len(visual_route_ids)
                    )
                ):
                    raise ValueError("整组三条脚本没有保持独立视觉路线")
                cta_route_ids = [
                    str(idea.get("cta_route_id") or "").strip()
                    for idea in campaign_ideas
                ]
                if (
                    native_script_pack
                    and not early_selection
                    and any(cta_route_ids)
                    and (
                        not all(cta_route_ids)
                        or len(set(cta_route_ids)) != len(cta_route_ids)
                    )
                ):
                    raise ValueError("整组三条脚本没有保持独立结尾路线")
                visual_duplicate_ids = (
                    _duplicate_visual_candidate_ids(candidates)
                    if native_script_pack and not early_selection else set()
                )
                if visual_duplicate_ids:
                    for candidate in candidates:
                        if candidate.get("candidate_id") in visual_duplicate_ids:
                            candidate.update({
                                "status": "failed",
                                "failure_category": "duplicate_candidate",
                                "failure_message": (
                                    "本条虽然路线名称不同，但具体开场、动作推进和"
                                    "结尾与已完成脚本过于相似，请只重写这一条"
                                ),
                                "retryable": True,
                                "updated_at": now(),
                            })
                    return {
                        "status": "awaiting_retry",
                        "warning": (
                            "有方案的实际粗分镜过于相似；系统没有自动再次调用，"
                            "可按需单独重写标记方案"
                        ),
                    }
                expected_duration = int(scope.get("target_duration") or 30)
                for idea in campaign_ideas:
                    script_json = idea.get("script_json")
                    shots = (
                        script_json.get("shots")
                        if isinstance(script_json, dict)
                        and isinstance(script_json.get("shots"), list)
                        else []
                    )
                    try:
                        script_duration = int(
                            (script_json or {}).get("duration")
                            or (script_json or {}).get("duration_seconds")
                            or 0
                        )
                        shot_durations = [
                            int((shot or {}).get("duration") or 0)
                            for shot in shots
                        ]
                    except (TypeError, ValueError, AttributeError):
                        script_duration = 0
                        shot_durations = []
                    dialogue_segments = (
                        (script_json or {}).get("dialogue_segments")
                        if isinstance(
                            (script_json or {}).get("dialogue_segments"),
                            list,
                        ) else []
                    )
                    has_dialogue = bool(
                        str(
                            (script_json or {}).get("script_text")
                            or (script_json or {}).get("full_dialogue")
                            or ""
                        ).strip()
                        or any(
                            str((segment or {}).get("exact_text") or "").strip()
                            for segment in dialogue_segments
                            if isinstance(segment, dict)
                        )
                    )
                    if (
                        not isinstance(script_json, dict)
                        or script_duration <= 0
                        or not shots
                        or sum(shot_durations) != script_duration
                        or any(
                            duration < 4 or duration > 15
                            for duration in shot_durations
                        )
                        or not has_dialogue
                    ):
                        raise ValueError(
                            "完整脚本缺少口播，或视频片段无法执行"
                        )
                persisted_durations = {
                    int(
                        ((idea.get("script_json") or {}).get("duration"))
                        or ((idea.get("script_json") or {}).get(
                            "duration_seconds"
                        ))
                        or expected_duration
                    )
                    for idea in campaign_ideas
                    if isinstance(idea, dict)
                }
                if len(persisted_durations) == 1:
                    expected_duration = next(iter(persisted_durations))
                ideas_json = {
                    "mode": "campaign_script_generation",
                    "flow_type": "local_campaign",
                    "content_mode": campaign_content_mode or None,
                    "target_duration": expected_duration,
                    "script_count": len(campaign_ideas),
                    "selection_terminated_batch": early_selection,
                    "selected_candidate_id": (
                        str(selected_candidate_id)
                        if early_selection else None
                    ),
                    "original_candidate_count": (
                        len(all_candidates)
                        if early_selection else len(campaign_ideas)
                    ),
                    "script_pack_type": scope.get("script_pack_type"),
                    "platform": scope.get("platform"),
                    "offer_id": scope.get("offer_id"),
                    "ideas": campaign_ideas,
                }
            else:
                ideas_json = assemble_ad_idea_candidates(
                    [item["result"] for item in candidates],
                    scope.get("ad_kind", "project"),
                    scope.get("object_name", ""),
                    video_goal=scope.get("video_goal", "project_ad"),
                    presenter_mode=scope.get("presenter_mode", "platform"),
                    target_duration=scope.get("target_duration", 30),
                    creation_mode=scope.get("creation_mode", "standard"),
                    creative_module_ids=scope.get("creative_module_ids", []),
                    creative_card=scope.get("creative_card"),
                )
        except (TypeError, ValueError):
            candidate = candidates[-1]
            candidate.update(
                {
                    "status": "failed",
                    "failure_category": "batch_validation",
                    "failure_message": (
                        (
                            "本条脚本缺少可执行口播或视频片段，请重试此条"
                            if scope.get("script_pack_type")
                            == MASSAGE_C_END_SCRIPT_PACK else
                            "本条脚本缺少可执行口播或视频片段，请重试此条"
                        )
                        if is_campaign else "本条未通过整组差异校验，请重试此条"
                    ),
                    "retryable": True,
                    "updated_at": now(),
                }
            )
            return {
                "status": "awaiting_retry",
                "warning": (
                    "脚本内容不完整，请重试标记方案"
                    if is_campaign else "整组差异不足，请重试标记方案"
                ),
            }
        user = next((item for item in DB["users"] if item["id"] == batch["user_id"]), None)
        if not user or not user.get("enabled", True):
            return release_idea_batch_authorization(batch, "账号当前不可用，本次没有扣费")
        existing = idea_record_for_request(
            batch["user_id"],
            batch["store_id"],
            batch.get("request_id"),
            "local_campaign" if is_campaign else "legacy",
        )
        if existing:
            batch["idea_record_id"] = existing["id"]
            return {
                "status": "ready_fallback" if existing.get("billing_status") == "free_fallback" else "ready_ai",
                "idea_record_id": existing["id"],
                "billing_status": existing.get("billing_status"),
            }
        authorization = batch.get("billing_authorization") or {}
        billing_mode = authorization.get("mode")
        billable = not keep_fallback
        if billable and billing_mode == "initial" and not initial_idea_batch_available(
            batch["user_id"],
            batch["store_id"],
            scope.get("video_goal", "project_ad"),
            scope.get("ad_kind", "project"),
            scope.get("creation_mode", "standard"),
            "local_campaign" if is_campaign else "legacy",
        ):
            return release_idea_batch_authorization(batch, "首次方案状态已经变化，请重新发起；本次没有扣费")
        if billable and billing_mode == "weekly_free":
            free = free_refresh_status(user)
            if free["week_key"] != authorization.get("week_key") or free["remaining"] <= 0:
                return release_idea_batch_authorization(batch, "免费刷新状态已经变化，请重新发起；本次没有扣费")
        if billable and billing_mode == "coins":
            cost = int(authorization.get("idea_coin_cost") or BILLING_COSTS["idea_refresh"])
            if int(authorization.get("max_coin_cost") or 0) < cost:
                return release_idea_batch_authorization(batch, "创意刷新费用确认已经失效，本次没有扣费")
            if int(user.get("coin_balance", 0)) < cost:
                return release_idea_batch_authorization(batch, f"{BILLING_NAME}余额不足，本次没有扣费")
        llm = text_llm_config()
        sources = [item.get("result_source") for item in candidates]
        warnings = list(dict.fromkeys(
            item.get("failure_message")
            for item in candidates
            if item.get("failure_message")
        ))
        record = {
            "id": next_id(DB["ad_ideas"]),
            "batch_id": str(batch["id"]),
            "user_id": batch["user_id"],
            "store_id": batch["store_id"],
            "video_goal": scope.get("video_goal", "project_ad"),
            "ad_kind": scope.get("ad_kind", "project"),
            "presenter_mode": scope.get("presenter_mode", "platform"),
            "presenter_preference": scope.get("presenter_preference", "auto"),
            "creation_mode": scope.get("creation_mode", "standard"),
            "target_duration": scope.get("target_duration", 30),
            "content_mode": scope.get("content_mode") if is_campaign else None,
            "script_pack_type": scope.get("script_pack_type") if is_campaign else None,
            "creative_module_ids": list(scope.get("creative_module_ids") or []),
            "creative_chat_id": scope.get("creative_chat_id"),
            "creative_chat_version_id": scope.get("creative_chat_version_id"),
            "creative_card": scope.get("creative_card"),
            "flow_type": "local_campaign" if is_campaign else scope.get("flow_type"),
            "campaign_brief": (
                json.loads(json.dumps(scope.get("campaign_brief"), ensure_ascii=False))
                if is_campaign else None
            ),
            "offer_id": scope.get("offer_id") if is_campaign else None,
            "platform": scope.get("platform") if is_campaign else None,
            "focuses": list(scope.get("focuses") or []) if is_campaign else [],
            "object_name": scope.get("object_name", ""),
            "object_description": scope.get("object_description", ""),
            "person_asset_id": (scope.get("person") or {}).get("id"),
            "scene_asset_id": (scope.get("scene") or {}).get("id"),
            "product_asset_id": (scope.get("product") or {}).get("id"),
            "ideas_json": ideas_json,
            "selected_idea_index": 0,
            "selection_terminated_batch": early_selection,
            "selected_candidate_id": (
                str(selected_candidate_id)
                if early_selection else None
            ),
            "planner_source": "fallback" if keep_fallback else "volcengine",
            "planner_provider": llm["provider"],
            "planner_model": llm["model"],
            "prompt_version": (
                "massage-c-end-five-scripts/v3"
                if is_campaign
                and scope.get("script_pack_type") == MASSAGE_C_END_SCRIPT_PACK
                else "local-campaign-five-scripts/v1"
                if is_campaign else "store-ad-idea-light-batch/v1"
            ),
            "elapsed_ms": max([int(item.get("elapsed_ms") or 0) for item in candidates], default=0),
            "planner_warning": "；".join(warnings)[:300] or None,
            "planner_result_type": "fallback" if keep_fallback else "ai",
            "planner_failure_category": next(
                (item.get("failure_category") for item in candidates if item.get("failure_category")),
                None,
            ),
            "planner_retryable": False,
            "planner_request_id": ",".join(
                item.get("request_id", "") for item in candidates if item.get("request_id")
            )[:300],
            "planner_attempt_count": sum(int(item.get("provider_attempt_count") or 0) for item in candidates),
            "planner_elapsed_ms": max([int(item.get("elapsed_ms") or 0) for item in candidates], default=0),
            "planner_provider_request_id": ",".join(
                item.get("provider_request_id", "")
                for item in candidates
                if item.get("provider_request_id")
            )[:300],
            "candidate_diagnostics": [
                {
                    key: item.get(key)
                    for key in (
                        "candidate_id",
                        "route_id",
                        "direction_type",
                        "display_order",
                        "result_source",
                        "attempt_count",
                        "elapsed_ms",
                        "request_id",
                        "provider_request_id",
                        "input_tokens",
                        "output_tokens",
                        "total_tokens",
                        "failure_category",
                    )
                }
                for item in candidates
            ],
            "source": "generated",
            "status": "active",
            "used_count": 0,
            "request_id": batch.get("request_id"),
            "initial_batch_granted": bool(billable and billing_mode == "initial"),
            "free_refresh_used": bool(billable and billing_mode == "weekly_free"),
            "billing_status": (
                "free_fallback"
                if not billable
                else "free_initial"
                if billing_mode == "initial"
                else "charged"
            ),
            "created_at": now(),
        }
        user_snapshot = json.loads(json.dumps(user, ensure_ascii=False))
        transaction_count = len(DB["coin_transactions"])
        state_snapshot = json.loads(json.dumps(DB["idea_goal_states"], ensure_ascii=False))
        batch_snapshot = json.loads(json.dumps(batch, ensure_ascii=False))
        run_snapshot = (
            json.loads(json.dumps(selected_run, ensure_ascii=False))
            if selected_run is not None else None
        )
        if not billable or billing_mode in ("initial", "weekly_free"):
            record["coin_cost"] = 0
            if billable and billing_mode == "weekly_free":
                free_refresh_status(user)
                user["weekly_free_idea_refresh"]["used_count"] = (
                    int(user["weekly_free_idea_refresh"].get("used_count", 0)) + 1
                )
        else:
            cost = int(authorization.get("idea_coin_cost") or BILLING_COSTS["idea_refresh"])
            spend_coins(
                user,
                cost,
                "生成团购引流脚本" if is_campaign else "刷新广告创意",
                "ad_idea",
                record["id"],
            )
            record["coin_cost"] = cost
        DB["ad_ideas"].append(record)
        if not is_campaign:
            state = idea_goal_state_for(
                batch["user_id"],
                batch["store_id"],
                scope.get("video_goal", "project_ad"),
                scope.get("ad_kind", "project"),
                True,
                scope.get("presenter_mode", "platform"),
                scope.get("creation_mode", "standard"),
                scope.get("target_duration", 30),
                scope.get("creative_module_ids", []),
                scope.get("presenter_preference"),
            )
            state.update(
                {
                    "idea_record_id": record["id"],
                    "selected_idea_index": 0,
                    "creation_mode": scope.get("creation_mode", "standard"),
                    "target_duration": scope.get("target_duration", 30),
                    "creative_module_ids": list(scope.get("creative_module_ids") or []),
                    "creative_chat_id": scope.get("creative_chat_id"),
                    "active_batch_id": None,
                    "updated_at": now(),
                }
            )
        batch.update(
            {
                "idea_record_id": record["id"],
                "billing_status": record["billing_status"],
                "billing_authorization": {
                    **authorization,
                    "status": "released" if not billable else "settled",
                    "settled_at": now(),
                },
                "completed_at": now(),
                "updated_at": now(),
            }
        )
        if early_selection:
            stamp = now()
            for candidate in all_candidates:
                is_selected = candidate is selected_candidate
                candidate["selection_disposition"] = (
                    "selected" if is_selected else "ignored_after_selection"
                )
                candidate["retryable"] = False
                if (
                    not is_selected
                    and candidate.get("status")
                    not in ("ready_ai", "ready_fallback", "failed")
                ):
                    candidate.update(
                        {
                            "status": "ignored",
                            "failure_category": None,
                            "failure_message": None,
                            "completed_at": stamp,
                            "updated_at": stamp,
                        }
                    )
            selected_script = json.loads(json.dumps(
                selected_candidate["result"],
                ensure_ascii=False,
            ))
            selected_script_id = str(
                selected_script.get("candidate_id")
                or selected_candidate.get("candidate_id")
                or ""
            ).strip()
            selected_script["candidate_id"] = selected_script_id
            selected_run["idea_record_id"] = record["id"]
            selected_run["selected_script_index"] = 0
            selected_run["selected_script_original_index"] = max(
                0,
                int(selected_candidate.get("display_order") or 1) - 1,
            )
            selected_run["selected_script_id"] = selected_script_id
            selected_run["selected_script_hash"] = script_snapshot_hash(
                selected_script,
            )
            selected_run["selected_script_original_hash"] = (
                selected_run["selected_script_hash"]
            )
            selected_run[
                "selected_script_original_dialogue_segments"
            ] = script_dialogue_segments(selected_script)
            selected_run["selected_script_original_visual_brief"] = (
                script_visual_brief(selected_script)
            )
            selected_run["selected_script_snapshot"] = selected_script
            selected_run["selected_script_snapshot_at"] = stamp
            selected_run["selection_confirmed"] = False
            selected_run["selection_reason"] = "用户选择首条已完成脚本"
            if video_cost_ceiling is not None:
                authorization = selected_run.setdefault(
                    "billing_authorization",
                    {},
                )
                authorization["max_video_coin_cost"] = video_cost_ceiling
                authorization["video_confirmed_at"] = (
                    stamp if video_cost_ceiling > 0 else None
                )
            update_creation_run(
                selected_run,
                "awaiting_script_edit",
                required_action={
                    "type": "edit_script",
                    "candidate_id": selected_script_id,
                    "message": "可修改口播和画面想法，确认后再选择素材",
                },
                error_code=None,
                error_message=None,
                retryable_stage=None,
            )
            batch.update(
                {
                    "status": "selected",
                    "selected_candidate_id": selected_script_id,
                    "selection_mode": "early",
                    "selected_at": stamp,
                    "completed_at": stamp,
                    "updated_at": stamp,
                }
            )
        try:
            save_db(DB)
        except Exception:
            if record in DB["ad_ideas"]:
                DB["ad_ideas"].remove(record)
            user.clear()
            user.update(user_snapshot)
            del DB["coin_transactions"][transaction_count:]
            DB["idea_goal_states"] = state_snapshot
            batch.clear()
            batch.update(batch_snapshot)
            if selected_run is not None and run_snapshot is not None:
                selected_run.clear()
                selected_run.update(run_snapshot)
            raise ValueError("创意方案保存失败，本次没有扣点或消耗免费次数")
        return {
            "status": (
                "selected"
                if early_selection
                else "ready_fallback"
                if not billable
                else "ready_ai"
            ),
            "idea_record_id": record["id"],
            "billing_status": record["billing_status"],
        }


def public_order(order):
    clean = dict(order)
    return clean


def create_paid_order(user, order_type, item):
    order = {
        "id": next_id(DB["billing_orders"]),
        "order_no": f"LM{int(time.time())}{secrets.token_hex(3).upper()}",
        "user_id": user["id"],
        "type": order_type,
        "item_id": item["id"],
        "item_name": item["name"],
        "amount": int(item.get("price", 0) or 0),
        "points": int(item.get("points", item.get("monthly_points", 0)) or 0),
        "status": "pending",
        "pay_channel": "test",
        "created_at": now(),
        "paid_at": None,
    }
    DB["billing_orders"].append(order)
    return order


def mark_order_paid(order, operator_id=None):
    if order.get("status") == "paid":
        return order
    user = next((u for u in DB["users"] if u["id"] == order["user_id"]), None)
    if not user:
        raise ValueError("订单用户不存在")
    order["status"] = "paid"
    order["paid_at"] = now()
    if order["type"] == "package":
        recharge_coins(user, int(order["points"]), f"购买{order['item_name']}", "billing_order", order["id"])
    elif order["type"] == "membership":
        plan = membership_by_id(order["item_id"])
        if not plan:
            raise ValueError("会员档位不存在")
        user["membership"] = {
            "plan_id": plan["id"],
            "plan_name": plan["name"],
            "monthly_points": int(plan["monthly_points"]),
            "started_at": now(),
            "expires_at": None,
        }
        recharge_coins(user, int(plan["monthly_points"]), f"开通{plan['name']}会员", "membership_order", order["id"])
    order["operator_id"] = operator_id
    return order


class VideoProvider:
    name = "local-mock-v1"

    def generate_shot(self, job, shot):
        raise NotImplementedError


def shot_uses_exact_store_source(job, shot):
    """Prefer per-shot truth policy while keeping V0.2 records compatible."""
    source_policy = str(shot.get("source_policy") or "").strip()
    if source_policy:
        return source_policy == "exact_store_photo"
    return (
        job.get("scene_fidelity_mode")
        or (job.get("plan_json") or {}).get("scene_fidelity_mode")
    ) == "strict_real_source"


def sanitize_seedance_error(error, *, max_length=400):
    """Build the only Seedance error text allowed in logs, DB, or responses."""
    secret_values = tuple(
        value
        for value in (
            os.environ.get("VOLCENGINE_API_KEY", "").strip(),
            os.environ.get("ARK_API_KEY", "").strip(),
            os.environ.get("TOS_ACCESS_KEY", "").strip(),
            os.environ.get("TOS_SECRET_KEY", "").strip(),
        )
        if value
    )
    return sanitize_provider_error(
        error,
        secrets_to_hide=secret_values,
        fallback="视频生成服务请求失败",
        max_length=max_length,
    )


class LocalMockProvider(VideoProvider):
    def generate_shot(self, job, shot):
        order = int(shot["order"])
        output = VIDEOS / f"job-{job['id']}-shot-{order}.mp4"
        reference_ids = (
            shot.get("reference_assets")
            if isinstance(shot.get("reference_assets"), list)
            else []
        )
        referenced_assets = [
            asset for asset in DB["assets"]
            if asset.get("id") in reference_ids
        ]
        scene_reference = next(
            (asset for asset in referenced_assets if asset.get("kind") == "scene"),
            None,
        )
        person_reference = next(
            (asset for asset in referenced_assets if asset.get("kind") == "person"),
            None,
        )
        product_reference = next(
            (asset for asset in referenced_assets if asset.get("kind") == "product"),
            None,
        )
        has_explicit_reference_routing = isinstance(
            shot.get("reference_roles"), list,
        )
        if presenter_mode_for(job) == "none":
            asset_id = (
                (scene_reference or {}).get("id")
                or (product_reference or {}).get("id")
                or (
                    None if has_explicit_reference_routing
                    else job.get("scene_asset_id")
                    or job.get("product_asset_id")
                )
            )
        else:
            asset_id = (
                (person_reference or {}).get("id")
                or (scene_reference or {}).get("id")
                or (
                    None if has_explicit_reference_routing else
                    job.get("person_asset_id")
                    if order == 1 else job.get("scene_asset_id")
                )
            )
        asset = next((a for a in DB["assets"] if a["id"] == asset_id), None)
        image = ROOT / asset["url"].lstrip("/") if asset else None
        duration = int(shot.get("duration", 5))
        if image and image.exists():
            source = ["-loop", "1", "-i", str(image)]
            zoom = "min(zoom+0.0007,1.08)" if order == 1 else "if(lte(zoom,1.0),1.07,max(1.0,zoom-0.0005))"
            vf = f"scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,zoompan=z='{zoom}':d={duration * 30}:s=720x1280:fps=30,format=yuv420p"
        else:
            source = ["-f", "lavfi", "-i", f"color=c=0x20251f:s=720x1280:d={duration}"]
            vf = "format=yuv420p"
        cmd = ["ffmpeg", "-v", "error", "-y", *source, "-t", str(duration), "-vf", vf, "-r", "30", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output)]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45)
        return {
            "provider_job_id": f"local-{job['id']}-{order}-{int(time.time())}",
            "result_url": f"/data/videos/{output.name}",
            "result_path": str(output),
            "cost": 0,
        }


SEEDANCE_SUBMISSION_AMBIGUOUS_CODE = "seedance_submission_ambiguous"
SEEDANCE_SUBMISSION_AMBIGUOUS_MESSAGE = (
    "Seedance 提交响应未收到，供应商可能已受理；"
    "已停止自动重试，等待核对。"
)


def video_job_submission_is_ambiguous(job):
    """Return whether a provider submission must not be repeated automatically."""

    if not isinstance(job, dict):
        return False
    if (
        job.get("status") == "submission_ambiguous"
        or job.get("error_code") == SEEDANCE_SUBMISSION_AMBIGUOUS_CODE
    ):
        return True
    return any(
        isinstance(shot, dict)
        and (
            shot.get("status") == "submission_ambiguous"
            or shot.get("error_code") == SEEDANCE_SUBMISSION_AMBIGUOUS_CODE
        )
        for shot in job.get("shot_jobs", [])
    )


def seedance_submission_ambiguous_payload(job=None):
    return {
        "error": SEEDANCE_SUBMISSION_AMBIGUOUS_MESSAGE,
        "error_code": SEEDANCE_SUBMISSION_AMBIGUOUS_CODE,
        "retryable": False,
        "job_id": (job or {}).get("id"),
        "required_action": {
            "type": "await_provider_reconciliation",
            "message": "等待平台核对供应商任务，核对前不会再次提交",
        },
    }


class SeedanceTransientConnectionError(RuntimeError):
    """A safe-to-retry failure while reading an existing provider task."""


class SeedanceSubmissionAmbiguousError(RuntimeError):
    """A POST may have been accepted, but no provider task ID was received."""

    code = SEEDANCE_SUBMISSION_AMBIGUOUS_CODE
    retryable = False


class SeedanceVideoProvider(VideoProvider):
    """Volcengine Ark Seedance task API, kept intentionally small for V5."""

    name = "seedance-2.0"

    def __init__(self, profile=None):
        profile = dict(profile or {})
        self.profile = profile
        self.api_key = os.environ.get("VOLCENGINE_API_KEY", "").strip() or os.environ.get("ARK_API_KEY", "").strip()
        self.base_url = (os.environ.get("VOLCENGINE_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").strip().rstrip("/"))
        self.model = os.environ.get("SEEDANCE_VIDEO_MODEL", "").strip() or profile.get("model", "doubao-seedance-2-0-260128")
        self.poll_seconds = max(10, int(os.environ.get("SEEDANCE_POLL_SECONDS", profile.get("poll_interval_seconds", 20))))
        self.timeout_seconds = max(120, int(os.environ.get("SEEDANCE_TIMEOUT_SECONDS", profile.get("timeout_seconds", 1200))))
        self.asset_base_url = current_asset_base_url()

    def _json_request(self, url, payload=None, timeout=90, method=None):
        if not self.api_key:
            raise RuntimeError("未配置 VOLCENGINE_API_KEY，无法调用 Seedance")
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            url,
            data=data,
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method=method or ("POST" if data is not None else "GET"),
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8").strip()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            try:
                response_body = exc.read().decode("utf-8", "replace")
            finally:
                exc.close()
            detail = sanitize_seedance_error(response_body, max_length=500)
            raise RuntimeError(f"Seedance 接口请求失败（HTTP {exc.code}）：{detail}") from exc
        except (urllib.error.URLError, TimeoutError, ssl.SSLError, ConnectionError) as exc:
            reason = getattr(exc, "reason", exc)
            message = f"无法连接 Seedance 接口：{sanitize_seedance_error(reason)}"
            if data is None and (method is None or method == "GET"):
                raise SeedanceTransientConnectionError(message) from exc
            # A POST transport failure is not a normal failure: the supplier
            # may already have accepted a paid task even if its response was
            # lost.  Preserve that uncertainty so callers cannot refund and
            # then submit a duplicate task without reconciliation.
            raise SeedanceSubmissionAmbiguousError(
                f"{SEEDANCE_SUBMISSION_AMBIGUOUS_MESSAGE} {message}"
            ) from exc

    def _public_asset_url(self, asset):
        reference = reference_for_asset(asset, self.asset_base_url)
        return reference if str(reference or "").startswith("https://") else None

    def _asset_reference(self, asset):
        """Prefer Ark trusted assets; local paths are never sent to the cloud."""
        return reference_for_asset(asset, self.asset_base_url)

    def _prompt(self, job, shot):
        compiled_prompt = str(shot.get("prompt") or "").strip()
        if compiled_prompt and shot.get("prompt_compiler"):
            # Compiled prompts already contain the exact dialogue, timing and
            # negative rules. Appending them again creates contradictions.
            return compiled_prompt
        presenter_mode = presenter_mode_for(job)
        shot_person_strategy = str(shot.get("person_strategy") or "").strip()
        no_person = (
            shot_person_strategy == "no_people"
            or (not shot_person_strategy and presenter_mode == "none")
        )
        generated_character = (
            shot_person_strategy == "generated_character"
            or (not shot_person_strategy and presenter_mode == "generated")
        )
        uses_product = (
            shot.get("product_requirement") not in (None, "unused")
            or "product" in (shot.get("reference_roles") or [])
        )
        base = shot.get("prompt") or shot.get("visual") or (
            (
                "真实产品与门店展示短视频，无人物出镜，画面稳定。"
                if uses_product else
                "真实空间、象征物与光影叙事短视频，无人物出镜，画面稳定。"
            ) if no_person
            else "真实门店短视频，单人出镜，动作自然，画面稳定。"
        )
        dialogue = shot.get("dialogue", "")
        if no_person:
            subject_rule = (
                "只展示产品、仪器或门店环境。"
                if uses_product else
                "只展示空间、象征物、流程痕迹或光影变化，不得凭空添加产品或仪器。"
            )
            return (
                f"{base}\n"
                f"画外音内容：{dialogue}\n"
                f"{subject_rule}画面中不得出现人物、真人手部或身体，也不得出现人影或人体局部。"
                "不生成字幕、价格、二维码或水印，镜头动作简单清楚，画面连贯。"
            )
        if generated_character:
            return (
                f"{base}\n"
                f"口播内容：{dialogue}\n"
                "只保留一个 AI 生成的主要人物，不绑定任何真人身份；跨镜头尽量保持外貌、发型、服装和气质连续。"
                "不生成字幕、价格、二维码、水印或额外人物，动作简单清楚，画面连贯。"
            )
        return (
            f"{base}\n"
            f"口播内容：{dialogue}\n"
            "只保留一个主要人物，保持人物和门店参考图一致，不生成字幕、价格、二维码、水印或额外人物。"
            "动作简单清楚，画面连贯。"
        )

    def _download(self, url, target):
        temp = target.with_suffix(target.suffix + ".tmp")
        try:
            with urllib.request.urlopen(url, timeout=180) as response, temp.open("wb") as output:
                while chunk := response.read(1024 * 1024):
                    output.write(chunk)
            if temp.stat().st_size < 1024:
                raise RuntimeError("Seedance 返回的视频文件无效")
            temp.replace(target)
        finally:
            if temp.exists():
                temp.unlink()

    def _reference_audio(self, job):
        snapshot = (
            (job.get("plan_json") or {}).get("role_references_snapshot")
            or job.get("role_references_snapshot")
        )
        selected = selected_voice_reference(snapshot)
        if not selected:
            return None
        asset_type = selected.get("asset_type")
        records_key = (
            "voice_assets"
            if asset_type == "voice_asset"
            else "script_reference_audio"
        )
        record = next(
            (
                item for item in DB.get(records_key, [])
                if item.get("id") == selected["record_id"]
                and item.get("user_id") == job.get("user_id")
                and item.get("store_id") == job.get("store_id")
            ),
            None,
        )
        if not record:
            raise RuntimeError("参考声音已失效，请重新上传")
        try:
            delivery = (
                deliver_voice_asset(record)
                if asset_type == "voice_asset"
                else deliver_voice_reference(record, project_root=ROOT)
            )
        except VoiceReferenceDeliveryError as exc:
            raise RuntimeError(str(exc)) from exc
        return {**selected, **delivery}

    def _mark_reference_audio_submitted(self, job, delivery, task_id):
        if not delivery:
            return
        note = "已作为 Seedance 参考音频随本次唯一视频任务提交"
        with LOCK:
            records_key = (
                "voice_assets"
                if delivery.get("asset_type") == "voice_asset"
                else "script_reference_audio"
            )
            record = next(
                (
                    item for item in DB.get(records_key, [])
                    if item.get("id") == delivery.get("record_id")
                ),
                None,
            )
            if record:
                record.update({
                    "model_delivery": "seedance_reference_audio",
                    "delivery_note": note,
                    "provider_task_id": task_id,
                    "provider_submitted_at": now(),
                })
                if records_key == "script_reference_audio":
                    record["tos_object_key"] = delivery.get("object_key")
            snapshots = [
                (job.get("plan_json") or {}).get("role_references_snapshot"),
                job.get("role_references_snapshot"),
            ]
            run = next(
                (
                    item for item in DB.get("creation_runs", [])
                    if item.get("id") == job.get("creation_run_id")
                ),
                None,
            )
            if run:
                snapshots.append(run.get("role_references_snapshot"))
            for snapshot in snapshots:
                if not isinstance(snapshot, dict):
                    continue
                for role in snapshot.get("roles") or []:
                    voice = role.get("voice_reference") if isinstance(role, dict) else None
                    if (
                        isinstance(voice, dict)
                        and voice.get("id") == delivery.get("record_id")
                        and str(
                            voice.get("asset_type")
                            or "script_reference_audio"
                        ) == delivery.get("asset_type")
                    ):
                        voice["model_delivery"] = "seedance_reference_audio"
                        voice["delivery_note"] = note
            save_db(DB)

    def _apply_strict_scene_fidelity(self, job, shot, target, duration, scene):
        """Keep the selected store photo as the final pixels for campaign shots.

        Seedance is still used for native voice/audio.  For the local campaign
        flow we replace its drifting generated picture with a restrained
        push-in over the merchant's exact source image.
        """
        if not shot_uses_exact_store_source(job, shot) or not scene:
            return
        raw_url = str(scene.get("url") or "").strip()
        if not raw_url.startswith("/"):
            raise RuntimeError("真实门店场景缺少本地原图，无法执行保真成片")
        source_image = ROOT / raw_url.lstrip("/")
        if not source_image.is_file():
            raise RuntimeError("真实门店场景原图已失效，请重新确认素材")
        strict_target = target.with_name(target.stem + "-strict.mp4")
        frames = max(1, int(duration) * 30)
        zoom = "min(zoom+0.00045,1.045)"
        video_filter = (
            "scale=720:1280:force_original_aspect_ratio=increase,"
            "crop=720:1280,"
            f"zoompan=z='{zoom}':d={frames}:s=720x1280:fps=30,"
            "eq=brightness=0.015:contrast=1.035:saturation=1.035,"
            "vignette=PI/8,format=yuv420p"
        )
        command = [
            "ffmpeg", "-v", "error", "-y",
            "-loop", "1", "-i", str(source_image),
            "-i", str(target),
            "-t", str(duration),
            "-filter_complex", f"[0:v]{video_filter}[v]",
            "-map", "[v]",
            "-map", "1:a?",
            "-r", "30",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "160k",
            "-movflags", "+faststart",
            str(strict_target),
        ]
        try:
            subprocess.run(
                command,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=90,
            )
            if not strict_target.is_file() or strict_target.stat().st_size < 1024:
                raise RuntimeError("保真镜头输出文件无效")
            strict_target.replace(target)
        except (OSError, subprocess.SubprocessError) as exc:
            strict_target.unlink(missing_ok=True)
            raise RuntimeError(
                "真实门店场景保真处理失败，本镜已停止以避免输出错误门店画面"
            ) from exc

    def generate_shot(self, job, shot):
        duration = max(4, min(15, int(shot.get("duration", 5))))
        task_id = shot.get("provider_job_id")
        reference_audio = None
        # A resumed job skips the submission branch below, but the completed
        # video may still need the locked store scene during local fidelity
        # post-processing. Resolve it before branching so recovery never
        # depends on variables created only during first submission.
        reference_ids = (
            shot.get("reference_assets")
            if isinstance(shot.get("reference_assets"), list)
            else []
        )
        assets_by_id = {
            asset.get("id"): asset for asset in DB["assets"]
        }
        referenced_assets = [
            assets_by_id.get(asset_id) for asset_id in reference_ids
        ]
        scene = next(
            (
                asset for asset in referenced_assets
                if asset and asset.get("kind") == "scene"
            ),
            None,
        ) or next(
            (a for a in DB["assets"] if a["id"] == job.get("scene_asset_id")),
            None,
        )
        if not task_id:
            # Re-read live consent and the locked provider binding immediately
            # before creating a supplier task. Never swap in another person.
            validate_job_presenter_lock(job, shot)
            if any(
                not asset
                or asset.get("store_id") != job.get("store_id")
                for asset in referenced_assets
            ):
                raise RuntimeError(
                    "参考素材已失效或不属于当前门店，请重新确认素材。"
                )
            source_run = next(
                (
                    row for row in DB.get("creation_runs", [])
                    if row.get("id") == job.get("creation_run_id")
                ),
                None,
            )
            if (source_run or {}).get("source_type") == "script_import":
                blocked_reference = next(
                    (
                        asset for asset in referenced_assets
                        if asset and (
                            asset.get("kind") == "person"
                            or asset.get("reference_role")
                            == "generated_story_frame"
                            or asset.get("contains_generated_person") is True
                        )
                    ),
                    None,
                )
                if blocked_reference:
                    raise RuntimeError(
                        "这条脚本包含不能用于视频生成的人物参考图。"
                        "请返回确认信息，只保留无人物门店场景图；"
                        "宝妈、技师和顾客会按脚本文字生成。"
                    )
            person = next(
                (asset for asset in referenced_assets if asset.get("kind") == "person"),
                None,
            ) or next(
                (a for a in DB["assets"] if a["id"] == job.get("person_asset_id")),
                None,
            )
            product = next(
                (asset for asset in referenced_assets if asset.get("kind") == "product"),
                None,
            ) or next(
                (a for a in DB["assets"] if a["id"] == job.get("product_asset_id")),
                None,
            )
            roles = shot.get("reference_roles")
            if not isinstance(roles, list):
                roles = shot_reference_roles(
                    job.get("asset_plan") or (job.get("plan_json") or {}).get("asset_plan") or {},
                    shot.get("order"),
                )
            if not roles and "reference_roles" not in shot and not job.get("asset_plan"):
                # Records created before per-shot routing retain their original
                # global-reference behavior.
                roles = [
                    role for role, asset in (
                        ("person", person), ("scene", scene), ("product", product)
                    ) if asset
                ]
            reference_audio = self._reference_audio(job)
            prompt = self._prompt(job, shot)
            if reference_audio:
                prompt += (
                    "\n声音参考约束：参考音频只用于锁定主要画外音的音色、"
                    "语气和说话节奏；忽略参考音频中的原台词内容。"
                    "最终只能朗读本提示词中已经锁定的口播台词，不得复述、"
                    "拼接或改写参考音频里的句子。"
                )
            content = [{
                "type": "text",
                "text": f"{prompt} --resolution 720p --duration {duration} --ratio 9:16 --generate_audio true",
            }]
            strict_scene_fidelity = shot_uses_exact_store_source(job, shot)
            ordered_references = (
                shot.get("reference_binding_mode") == "ordered"
                or isinstance(shot.get("reference_map"), list)
            )
            if ordered_references:
                maximum = max(
                    1,
                    int(self.profile.get("max_reference_images") or 1),
                )
                if len(referenced_assets) > maximum:
                    raise RuntimeError(
                        f"当前模型最多支持 {maximum} 张参考图。"
                    )
                reference_pairs = [
                    (asset.get("kind"), asset)
                    for asset in referenced_assets
                ]
            else:
                reference_pairs = [
                    ("person", person),
                    ("scene", scene),
                    ("product", product),
                ]
            for asset_role, asset in reference_pairs:
                if not ordered_references and asset_role not in roles:
                    continue
                if asset_role == "scene" and strict_scene_fidelity:
                    # The final picture is rendered from the local merchant
                    # source after Seedance returns its voice/audio.
                    continue
                if not asset:
                    label = {
                        "person": "人物",
                        "scene": "场景",
                        "product": "产品",
                    }.get(asset_role, "素材")
                    raise RuntimeError(
                        f"{label}参考素材已失效，请重新确认素材后再生成。"
                    )
                url = self._asset_reference(asset)
                if not url:
                    label = {
                        "person": "人物",
                        "scene": "场景",
                        "product": "产品",
                    }.get(asset.get("kind"), "素材")
                    raise RuntimeError(
                        f"{label}参考图还未接入火山素材服务："
                        "请在素材管理中填写火山素材 ID，"
                        "或配置公网素材地址后再生成。"
                    )
                content.append({
                    "type": "image_url",
                    "image_url": {"url": url},
                    "role": "reference_image",
                })
            if reference_audio:
                content.append({
                    "type": "audio_url",
                    "audio_url": {"url": reference_audio["signed_url"]},
                    "role": "reference_audio",
                })
            payload = {"model": self.model, "content": content}
            response = self._json_request(f"{self.base_url}/contents/generations/tasks", payload)
            task_id = (response.get("id") or (response.get("task", {}) or {}).get("id") or
                       response.get("task_id") or (response.get("data", {}) or {}).get("id"))
            if not task_id:
                raise RuntimeError(f"Seedance 未返回任务 ID：{response}")
            self._mark_reference_audio_submitted(
                job, reference_audio, task_id,
            )
            with LOCK:
                shot["provider_job_id"] = task_id
                shot["provider_task_status"] = "queued"
                shot["provider_submitted_at"] = now()
                save_db(DB)

        deadline = time.time() + self.timeout_seconds
        result = None
        while time.time() < deadline:
            if job.get("cancel_requested"):
                raise RuntimeError("用户已取消视频生成")
            try:
                result = self._json_request(
                    f"{self.base_url}/contents/generations/tasks/{task_id}"
                )
            except SeedanceTransientConnectionError as exc:
                # Polling an existing task is idempotent.  A temporary TLS,
                # DNS or socket interruption must not discard task_id, refund
                # the job, or cause the retry button to submit a second video.
                with LOCK:
                    shot["provider_task_status"] = "network_retry"
                    shot["provider_last_checked_at"] = now()
                    shot["provider_poll_warning"] = sanitize_seedance_error(
                        exc, max_length=200,
                    )
                    save_db(DB)
                time.sleep(self.poll_seconds)
                continue
            status = str(result.get("status") or (result.get("task", {}) or {}).get("status") or "").lower()
            if status in ("succeeded", "success", "completed", "done"):
                break
            if status in ("failed", "error", "cancelled", "canceled", "expired"):
                raise RuntimeError(f"Seedance 视频生成失败：{result.get('error') or result.get('fail_reason') or status}")
            with LOCK:
                shot["provider_task_status"] = status or "running"
                shot["provider_last_checked_at"] = now()
                save_db(DB)
            time.sleep(self.poll_seconds)
        else:
            raise RuntimeError(f"Seedance 视频生成超时（任务 {task_id}）")

        content = result.get("content") or result.get("output") or result.get("data") or {}
        video_url = content.get("video_url") or content.get("url") or result.get("video_url")
        if not video_url:
            raise RuntimeError(f"Seedance 任务成功但未返回视频地址：{result}")
        target = VIDEOS / f"job-{job['id']}-shot-{shot['order']}.mp4"
        self._download(video_url, target)
        self._apply_strict_scene_fidelity(
            job, shot, target, duration, scene,
        )
        usage = result.get("usage") or {}
        return {
            "provider_job_id": task_id,
            "result_url": f"/data/videos/{target.name}",
            "result_path": str(target),
            "cost": float(usage.get("amount") or usage.get("cost") or 0),
            "usage": usage,
            "reference_audio_delivery": (
                {
                    "record_id": reference_audio.get("record_id"),
                    "role_id": reference_audio.get("role_id"),
                    "role_label": reference_audio.get("role_label"),
                    "mode": "seedance_reference_audio",
                }
                if reference_audio else None
            ),
        }


def seedance_reference_readiness(profile, person, scene=None, product=None, require_product=False, require_scene=False, verify_remote=False, require_person=True):
    """Check cloud-readable references before a user is charged for Seedance."""
    provider = SeedanceVideoProvider(profile)
    checks = []
    required_assets = []
    if person or require_person:
        required_assets.append((person, "人物参考图", require_person))
    required_assets.append((scene, "门店场景图", require_scene))
    if product or require_product:
        required_assets.append((product, "产品或仪器图", require_product))
    for asset, label, required in required_assets:
        if not asset:
            message = f"缺少{label}" if required else "未选择，将由模型生成环境"
            ready = not required
            delivery = {"method": "missing", "reference": None}
        else:
            delivery = delivery_for_asset(
                asset,
                provider.asset_base_url,
                UPLOADS,
                live_check=verify_remote,
                timeout=4,
            )
            message = delivery["message"]
            ready = bool(delivery["ready"])
        checks.append({
            "kind": asset.get("kind") if asset else "",
            "label": label,
            "asset_id": asset.get("id") if asset else None,
            "asset_name": asset.get("name") if asset else "",
            "ready": ready,
            "message": message,
            "delivery_method": delivery.get("method", ""),
        })
    if not provider.api_key:
        checks.append({
            "kind": "configuration",
            "label": "Seedance 配置",
            "asset_id": None,
            "asset_name": "",
            "ready": False,
            "message": "未配置 VOLCENGINE_API_KEY",
        })
    return {"ready": all(item["ready"] for item in checks), "checks": checks}


def build_provider(profile=None):
    profile = profile or {}
    provider = str(profile.get("provider") or os.environ.get("VIDEO_PROVIDER", "local")).strip().lower()
    if provider in ("seedance", "volcengine", "ark"):
        return SeedanceVideoProvider(profile)
    return LocalMockProvider()


def provider_for_job(job):
    return build_provider(job.get("model_profile_json") or {})


PROVIDER = build_provider()


def local_job_video_path(job):
    """Resolve a persisted local result URL without accepting path traversal."""
    raw_url = str((job or {}).get("result_video_url") or "").strip()
    parsed_url = urlparse(raw_url)
    if (
        parsed_url.scheme
        or parsed_url.netloc
        or parsed_url.query
        or parsed_url.fragment
        or not parsed_url.path.startswith("/data/videos/")
        or Path(parsed_url.path).name != parsed_url.path.removeprefix(
            "/data/videos/"
        )
    ):
        return None
    videos_root = VIDEOS.resolve()
    target = (VIDEOS / Path(parsed_url.path).name).resolve()
    try:
        target.relative_to(videos_root)
    except ValueError:
        return None
    return target if target.suffix.lower() == ".mp4" and target.is_file() else None


def create_job_cover(job_id, video_path):
    """Create one deterministic local cover and return its public URL."""
    target = VIDEOS / f"job-{int(job_id)}-cover.jpg"
    generate_video_cover(video_path, target)
    return f"/data/videos/{target.name}"


def backfill_success_job_covers():
    """Fill legacy successful jobs in the background; failures stay non-fatal."""
    with LOCK:
        candidates = [
            {
                "id": job.get("id"),
                "result_video_url": job.get("result_video_url"),
            }
            for job in DB.get("jobs", [])
            if (
                job.get("status") == "success"
                and job.get("result_video_url")
                and not str(job.get("cover_url") or "").strip()
            )
        ]
    for candidate in candidates:
        video_path = local_job_video_path(candidate)
        if not video_path:
            continue
        try:
            cover_url = create_job_cover(candidate["id"], video_path)
        except Exception as exc:
            print(
                f"[cover] job {candidate.get('id')} 封面回填失败："
                f"{str(exc)[:200]}",
                file=sys.stderr,
            )
            continue
        with LOCK:
            job = next(
                (
                    item for item in DB.get("jobs", [])
                    if item.get("id") == candidate["id"]
                ),
                None,
            )
            if (
                job
                and job.get("status") == "success"
                and not str(job.get("cover_url") or "").strip()
            ):
                job["cover_url"] = cover_url
                save_db(DB)


def process_debug_shot(run_id, result_id):
    result = None
    run = None
    try:
        with LOCK:
            run = next(r for r in DB["debug_runs"] if r["id"] == run_id)
            result = next(r for r in run.get("shot_results", []) if r["id"] == result_id)
            result.update({"status": "generating", "started_at": now(), "error": None})
            save_db(DB)
        profile = model_profile_for_id(run.get("model_profile_id"))
        debug_job = {
            "id": f"debug-{run_id}-{result_id}",
            "user_id": run.get("user_id"),
            "template_id": 0,
            "person_asset_id": run.get("person_asset_id"),
            "scene_asset_id": run.get("scene_asset_id"),
            "product_asset_id": run.get("product_asset_id") if result.get("use_product_reference") else None,
            "model_profile_json": profile,
        }
        generated = SeedanceVideoProvider(profile).generate_shot(debug_job, result)
        with LOCK:
            result.update({
                "status": "success",
                "provider_task_id": generated.get("provider_job_id"),
                "provider_job_id": generated.get("provider_job_id"),
                "result_url": generated.get("result_url"),
                "cost": generated.get("cost", 0),
                "usage": generated.get("usage") or {},
                "finished_at": now(),
            })
            run["updated_at"] = now()
            add_debug_event(run, "shot_generation_succeeded", {"shot_order": result.get("shot_order")}, result, "seedance", "")
            save_db(DB)
    except Exception as exc:
        safe_error = sanitize_seedance_error(exc, max_length=500)
        with LOCK:
            if run and result:
                result.update({"status": "failed", "error": safe_error, "finished_at": now()})
                run["updated_at"] = now()
                add_debug_event(
                    run,
                    "shot_generation_failed",
                    {"shot_order": result.get("shot_order")},
                    result,
                    "seedance",
                    safe_error[:300],
                )
                save_db(DB)


def generate_job_shot_once(job, shot):
    """Generate one shot with exactly one provider API call."""
    return provider_for_job(job).generate_shot(job, shot)


def process_job(job_id, only_shot=None):
    current_shot = None
    try:
        with LOCK:
            job = next(j for j in DB["jobs"] if j["id"] == job_id)
            # A previous POST may already have created a paid supplier task.
            # With no task ID there is nothing safe to poll, so every generic
            # recovery entry must leave this job untouched until reconciled.
            if video_job_submission_is_ambiguous(job):
                return
            # Cancellation is only accepted while every shot is still local
            # and queued.  Keep this guard inside the same lock used by the
            # cancellation endpoint so a worker that lost the race can never
            # revive a cancelled job or submit its first supplier request.
            if job.get("status") == "cancelled" or job.get("cancel_requested"):
                return
            job["status"] = "queued"
            job["error_message"] = None
            job["finished_at"] = None
            job["started_at"] = job.get("started_at") or now()
            save_db(DB)
        for shot in job.get("shot_jobs", []):
            if job.get("cancel_requested"):
                raise RuntimeError("用户已取消视频生成")
            if only_shot is not None and int(shot["order"]) != int(only_shot):
                continue
            if only_shot is None and shot.get("status") == "success":
                continue
            current_shot = shot
            validate_job_presenter_lock(job, shot)
            with LOCK:
                if (
                    job.get("status") == "cancelled"
                    or job.get("cancel_requested")
                ):
                    return
                shot.update({"status": "generating", "error": None, "started_at": now()})
                job["status"] = f"generating_shot_{shot['order']}"
                save_db(DB)
            result = generate_job_shot_once(job, shot)
            with LOCK:
                shot.update({
                    "provider_job_id": result.get("provider_job_id"),
                    "result_url": result.get("result_url"),
                    "cost": float(result.get("cost", 0)),
                    "usage_json": result.get("usage") or {},
                    "reference_audio_delivery": result.get(
                        "reference_audio_delivery"
                    ),
                    "status": "success",
                    "finished_at": now(),
                })
                save_db(DB)
        if not job.get("shot_jobs") or not all(s.get("status") == "success" for s in job["shot_jobs"]):
            raise RuntimeError("仍有分镜未生成成功")
        with LOCK:
            job["status"] = "composing"
            save_db(DB)
        paths = [ROOT / s["result_url"].lstrip("/") for s in sorted(job["shot_jobs"], key=lambda x: x["order"])]
        output = VIDEOS / f"job-{job['id']}.mp4"
        store = store_by_id(job.get("store_id")) or {}
        plan_snapshot = job.get("plan_json") or {}
        if (
            plan_snapshot.get("generation_mode") == "single_task"
            and len(paths) == 1
        ):
            shutil.copy2(paths[0], output)
            output_metadata = media_metadata(output)
            if (
                not output.is_file()
                or output.stat().st_size < 1024
                or output_metadata.get("duration", 0) <= 0
            ):
                raise RuntimeError("15秒视频文件检查失败")
            compose_meta = {
                "mode": "provider_passthrough",
                "source_count": 1,
                "subtitles_added": False,
                "bgm_added": False,
                "metadata": output_metadata,
            }
        else:
            compose_meta = compose_shots(
                paths,
                job["shot_jobs"],
                output,
                store.get("name", "本店"),
                edit_plan=plan_snapshot.get("edit_plan"),
            )
        cover_url = None
        try:
            cover_url = create_job_cover(job["id"], output)
        except Exception as exc:
            print(
                f"[cover] job {job.get('id')} 封面生成失败，成片仍保留成功："
                f"{str(exc)[:200]}",
                file=sys.stderr,
            )
        with LOCK:
            job["result_video_url"] = f"/data/videos/{output.name}"
            if cover_url:
                job["cover_url"] = cover_url
            job["cost_amount"] = round(sum(float(x.get("cost", 0)) for x in job["shot_jobs"]), 2)
            job["compose_metadata"] = compose_meta
            job["status"] = "success"
            job["finished_at"] = now()
            started = datetime.fromisoformat(job["started_at"])
            job["elapsed_seconds"] = round((datetime.now(timezone.utc).astimezone() - started).total_seconds(), 1)
            user = next(u for u in DB["users"] if u["id"] == job["user_id"])
            if not job.get("quota_charged"):
                user["quota_used"] += 1
                job["quota_charged"] = True
            save_db(DB)
    except Exception as exc:
        safe_error = sanitize_seedance_error(exc)
        submission_ambiguous = isinstance(
            exc, SeedanceSubmissionAmbiguousError,
        )
        with LOCK:
            job = next((j for j in DB["jobs"] if j["id"] == job_id), None)
            if job:
                if job.get("status") == "cancelled":
                    for shot in job.get("shot_jobs", []):
                        if shot.get("status") != "success":
                            shot["status"] = "cancelled"
                            shot["error"] = None
                            shot["finished_at"] = shot.get("finished_at") or now()
                    job["status"] = "cancelled"
                    job["error_message"] = None
                    job["finished_at"] = job.get("finished_at") or now()
                    run = next(
                        (
                            row for row in DB.get("creation_runs", [])
                            if row.get("id") == job.get("creation_run_id")
                        ),
                        None,
                    )
                    if run and run.get("status") != "cancelled":
                        run["cancel_reason"] = job.get("cancel_reason")
                        update_creation_run(run, "cancelled")
                    save_db(DB)
                    return
                if submission_ambiguous:
                    if current_shot and current_shot.get("status") != "success":
                        current_shot.update({
                            "status": "submission_ambiguous",
                            "error": SEEDANCE_SUBMISSION_AMBIGUOUS_MESSAGE,
                            "error_code": SEEDANCE_SUBMISSION_AMBIGUOUS_CODE,
                            "provider_task_status": "submission_ambiguous",
                            "retry_count": int(
                                current_shot.get("retry_count", 0)
                            ),
                            "finished_at": now(),
                        })
                    job.update({
                        "status": "submission_ambiguous",
                        "error_code": SEEDANCE_SUBMISSION_AMBIGUOUS_CODE,
                        "error_message": SEEDANCE_SUBMISSION_AMBIGUOUS_MESSAGE,
                        "retryable": False,
                        "failure_stage": (
                            f"shot_{current_shot['order']}"
                            if current_shot else "submitting"
                        ),
                        "submission_diagnostic": safe_error[:300],
                        "finished_at": now(),
                    })
                    save_db(DB)
                    return
                if current_shot and current_shot.get("status") != "success":
                    current_shot["status"] = "failed"
                    current_shot["error"] = safe_error[:300]
                    current_shot["retry_count"] = int(current_shot.get("retry_count", 0))
                successful_shots = [s for s in job.get("shot_jobs", []) if s.get("status") == "success"]
                if job.get("coin_charged") and not job.get("coin_refunded") and not successful_shots:
                    user = next((u for u in DB["users"] if u["id"] == job["user_id"]), None)
                    if user:
                        refund_coins(user, int(job.get("coin_cost", 0) or 0), "视频生成失败自动退回", "video_job_refund", job["id"])
                        job["coin_refunded"] = True
                        job["refund_reason"] = f"未成功生成任何镜头，已自动退回{BILLING_NAME}"
                job["status"] = "failed"
                job["error_message"] = f"视频生成失败：{safe_error[:160]}"
                job["failure_stage"] = f"shot_{current_shot['order']}" if current_shot and current_shot.get("status") != "success" else "composing"
                job["finished_at"] = now()
                save_db(DB)
    finally:
        # A script-import queue must advance even when its page is closed.
        # Keep this outside LOCK: synchronizing the batch may create and start
        # the next CreationRun, which performs its own locked persistence.
        try:
            sync_script_import_batch_for_job(job_id)
        except Exception as sync_exc:
            print(
                f"[script-import] job {job_id} 终态同步失败："
                f"{str(sync_exc)[:200]}",
                file=sys.stderr,
            )


def is_active_video_job_status(status):
    return status in {"planning", "pending", "queued", "running", "generating", "composing"} or bool(
        re.fullmatch(r"generating_shot_[1-9]\d*", str(status or ""))
    )


def _video_job_has_provider_work(job):
    """Return True once supplier work may have started or produced value."""

    status = str((job or {}).get("status") or "")
    if status in {
        "running", "generating", "composing", "success",
        "submission_ambiguous",
    } or re.fullmatch(r"generating_shot_[1-9]\d*", status):
        return True
    for shot in (job or {}).get("shot_jobs") or []:
        if not isinstance(shot, dict):
            continue
        if str(shot.get("provider_job_id") or "").strip():
            return True
        if str(shot.get("provider_submitted_at") or "").strip():
            return True
        if str(shot.get("provider_task_status") or "").strip() not in {
            "", "not_submitted",
        }:
            return True
        if str(shot.get("status") or "") in {
            "generating", "success", "submission_ambiguous",
        }:
            return True
    return False


def video_job_cancelability(job):
    """Describe whether local work can still be stopped truthfully.

    Seedance cancellation is intentionally not assumed.  A shot marked
    ``generating`` is treated as already submitted because its POST may be in
    flight even when no provider task ID has reached our database yet.
    """

    status = str((job or {}).get("status") or "")
    if status == "cancelled":
        return {
            "can_cancel": False,
            "code": "already_cancelled",
            "message": "任务已停止",
        }
    if video_job_submission_is_ambiguous(job):
        return {
            "can_cancel": False,
            "code": "provider_submission_ambiguous",
            "message": (
                "视频平台是否已经受理暂时无法确认；核对完成前不能停止或退款。"
            ),
        }
    if status == "success":
        return {
            "can_cancel": False,
            "code": "already_completed",
            "message": "视频已经生成完成，无需停止",
        }
    if status == "composing" or (
        (job or {}).get("failure_stage") == "composing"
        and all(
            shot.get("status") == "success"
            for shot in (job or {}).get("shot_jobs") or []
            if isinstance(shot, dict)
        )
    ):
        return {
            "can_cancel": False,
            "code": "already_composing",
            "message": "视频片段已经生成并进入合成，当前不能撤销",
        }
    if _video_job_has_provider_work(job):
        return {
            "can_cancel": False,
            "code": "provider_work_already_started",
            "message": (
                "视频已经提交到生成平台，当前无法保证停止；"
                "任务会继续处理，也不会自动退款。"
            ),
        }
    if status not in {"planning", "pending", "queued", "failed"}:
        return {
            "can_cancel": False,
            "code": "job_state_not_cancellable",
            "message": "任务当前阶段不能安全停止",
        }
    return {
        "can_cancel": True,
        "code": "before_provider_submission",
        "message": (
            "任务还没有提交到视频平台，可以停止"
            + (
                f"并退回本次{BILLING_NAME}"
                if (job or {}).get("coin_charged")
                and not (job or {}).get("coin_refunded")
                else ""
            )
        ),
    }


def creation_run_cancelability(run, job=None):
    status = str((run or {}).get("status") or "")
    if job is not None:
        return video_job_cancelability(job)
    if status == "cancelled":
        return {
            "can_cancel": False,
            "code": "already_cancelled",
            "message": "任务已停止",
        }
    if status == "success":
        return {
            "can_cancel": False,
            "code": "already_completed",
            "message": "任务已经完成，无需停止",
        }
    return {
        "can_cancel": True,
        "code": "before_video_submission",
        "message": "视频尚未提交到生成平台，可以停止当前任务",
    }


def cancel_unsubmitted_video_job(
    job_id, user_id, reason="用户取消视频生成",
):
    """Stop and refund only a Job proven not to have reached its provider."""

    reason = str(reason or "用户取消视频生成").strip()[:200]
    with LOCK:
        job = next(
            (
                item for item in DB.get("jobs", [])
                if item.get("id") == int(job_id)
                and item.get("user_id") == int(user_id)
            ),
            None,
        )
        if not job:
            raise CreationRunStageError(
                "视频任务不存在", status=404, code="video_job_missing",
            )
        cancelability = video_job_cancelability(job)
        if job.get("status") == "cancelled":
            return job, False
        if not cancelability["can_cancel"]:
            raise CreationRunStageError(
                cancelability["message"],
                status=409,
                code=cancelability["code"],
                payload={"cancelability": cancelability},
            )

        user = next(
            (
                item for item in DB.get("users", [])
                if item.get("id") == int(user_id)
            ),
            None,
        )
        run = next(
            (
                row for row in DB.get("creation_runs", [])
                if row.get("id") == job.get("creation_run_id")
                and row.get("user_id") == int(user_id)
            ),
            None,
        )
        job_snapshot = json.loads(json.dumps(job, ensure_ascii=False))
        run_snapshot = (
            json.loads(json.dumps(run, ensure_ascii=False)) if run else None
        )
        balance_before = int((user or {}).get("coin_balance", 0))
        transaction_count = len(DB.get("coin_transactions", []))
        refunded_now = False
        stamp = now()
        try:
            job.update({
                "status": "cancelled",
                "cancel_requested": True,
                "cancel_reason": reason,
                "cancel_requested_at": stamp,
                "cancelled_at": stamp,
                "cancellation_stage": "before_provider_submission",
                "error_message": None,
                "failure_stage": None,
                "finished_at": stamp,
            })
            for shot in job.get("shot_jobs", []):
                shot.update({
                    "status": "cancelled",
                    "error": None,
                    "finished_at": shot.get("finished_at") or stamp,
                })
            if job.get("coin_charged") and not job.get("coin_refunded"):
                if not user:
                    raise CreationRunStageError(
                        "商家账号不存在，无法安全停止任务",
                        status=409,
                        code="merchant_missing_for_refund",
                    )
                refund_coins(
                    user,
                    int(job.get("coin_cost", 0) or 0),
                    "供应商提交前取消视频生成退回",
                    "video_job_cancel_refund",
                    job["id"],
                )
                job["coin_refunded"] = True
                job["refund_reason"] = (
                    f"视频未提交生成平台，已退回{BILLING_NAME}"
                )
                refunded_now = True
            if run:
                run["required_action"] = None
                run["cancel_reason"] = reason
                run["cancelled_at"] = stamp
                update_creation_run(run, "cancelled")
            save_db(DB)
        except Exception:
            job.clear()
            job.update(job_snapshot)
            if run is not None and run_snapshot is not None:
                run.clear()
                run.update(run_snapshot)
            if user:
                user["coin_balance"] = balance_before
            del DB["coin_transactions"][transaction_count:]
            raise
        return job, refunded_now


def resume_incomplete_jobs():
    for job in list(DB.get("jobs", [])):
        retry_compose = job.get("status") == "failed" and job.get("shot_jobs") and all(s.get("status") == "success" for s in job["shot_jobs"])
        if is_active_video_job_status(job.get("status")) or retry_compose:
            threading.Thread(target=process_job, args=(job["id"],), daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    server_version = "LightMatrix/0.1"

    def log_message(self, fmt, *args):
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    def json_body(self):
        length = int(self.headers.get("Content-Length", 0))
        if length > 40 * 1024 * 1024:
            raise ValueError("请求内容不能超过 40MB")
        return json.loads(self.rfile.read(length) or b"{}")

    def send_json(self, data, status=200):
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def send_video_download(self, target, job_id, shot):
        duration = 0
        try:
            duration = max(0, int(round(float(shot.get("duration") or 0))))
        except (TypeError, ValueError):
            pass
        order = int(shot["order"])
        ascii_name = f"light-matrix-job-{job_id}-shot-{order:02d}-{duration}s.mp4"
        display_name = f"光影矩阵-任务{job_id}-片段{order:02d}-{duration}秒.mp4"
        size = target.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(size))
        self.send_header(
            "Content-Disposition",
            f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(display_name, safe='')}",
        )
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            with target.open("rb") as source:
                shutil.copyfileobj(source, self.wfile, length=1024 * 1024)
        except (BrokenPipeError, ConnectionResetError):
            # The browser may cancel a download after the headers are sent.
            return

    def send_audio_reference(self, target, record):
        size = target.stat().st_size
        self.send_response(200)
        self.send_header(
            "Content-Type",
            str(record.get("mime_type") or "application/octet-stream"),
        )
        self.send_header("Content-Length", str(size))
        self.send_header(
            "Content-Disposition",
            f"inline; filename*=UTF-8''{quote(str(record.get('name') or target.name), safe='')}",
        )
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Accept-Ranges", "none")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            with target.open("rb") as source:
                shutil.copyfileobj(source, self.wfile, length=256 * 1024)
        except (BrokenPipeError, ConnectionResetError):
            return

    def fail(self, message, status=400):
        self.send_json({"error": message}, status)

    def auth(self, role=None):
        if public_demo_mode_enabled():
            user = next((u for u in DB["users"] if u.get("id") == 1 and u.get("role") == "merchant"), None)
            return user if user and (not role or user["role"] == role) else None
        token = self.headers.get("Authorization", "").replace("Bearer ", "")
        uid = SESSIONS.get(token)
        user = next((u for u in DB["users"] if u["id"] == uid and u.get("enabled", True)), None)
        if not user or (role and user["role"] != role):
            return None
        return user

    def route(self):
        parsed = urlparse(self.path)
        return parsed.path, parse_qs(parsed.query)

    def do_GET(self):
        path, query = self.route()
        if path == "/api/health":
            live_asset_check = str(query.get("live", ["0"])[0]).lower() in ("1", "true", "yes")
            return self.send_json({
                "ok": True,
                "provider": PROVIDER.name,
                "app_version": APP_VERSION,
                "asset_proxy": bool(os.environ.get("VOLCENGINE_ASSET_BASE_URL", "").strip()),
                "asset_delivery": asset_delivery_health(live=live_asset_check),
                "trial_mode": trial_mode_enabled(),
            })
        if path == "/api/config":
            return self.send_json(public_app_config())
        if path.startswith("/api/"):
            return self.api_get(path, query)
        return self.serve_file(path)

    def do_POST(self):
        path, _ = self.route()
        try:
            body = self.json_body()
            return self.api_post(path, body)
        except ValueError as exc:
            return self.fail(str(exc), 413)
        except json.JSONDecodeError:
            return self.fail("请求格式不正确")
        except Exception as exc:
            print("ERROR", exc)
            return self.fail("服务器暂时开小差了", 500)

    def do_PUT(self):
        path, _ = self.route()
        try:
            return self.api_put(path, self.json_body())
        except Exception as exc:
            print("ERROR", exc)
            return self.fail("保存失败", 500)

    def do_DELETE(self):
        path, _ = self.route()
        user = self.auth()
        if not user:
            return self.fail("请先登录", 401)
        match = re.fullmatch(r"/api/voice-assets/(\d+)", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可删除自己的声音素材", 403)
            active = store_for(user["id"])
            if not active:
                return self.fail("请先选择有效门店")
            asset_id = int(match.group(1))
            with LOCK:
                record = next(
                    (
                        item for item in DB.get("voice_assets", [])
                        if item.get("id") == asset_id
                        and item.get("user_id") == user["id"]
                        and item.get("store_id") == active["id"]
                    ),
                    None,
                )
                snapshot = (
                    json.loads(json.dumps(record, ensure_ascii=False))
                    if record else None
                )
                try:
                    deleted = create_voice_asset_service().soft_delete_voice_asset(
                        user_id=user["id"],
                        store_id=active["id"],
                        voice_asset_id=asset_id,
                    )
                    save_db(DB)
                except VoiceAssetError as exc:
                    return self.fail(
                        str(exc),
                        404 if "不存在" in str(exc) else 400,
                    )
                except Exception:
                    if record is not None and snapshot is not None:
                        record.clear()
                        record.update(snapshot)
                    return self.fail("声音素材删除失败，请稍后重试", 500)
            cleanup_pending = False
            storage_key = str(deleted.get("storage_key") or "").strip()
            if storage_key:
                try:
                    create_voice_asset_storage().delete_object(storage_key)
                except Exception as exc:
                    cleanup_pending = True
                    remember_voice_asset_cleanup(
                        storage_key,
                        user_id=user["id"],
                        store_id=active["id"],
                        reason=str(exc),
                    )
                else:
                    metadata_save_error = None
                    with LOCK:
                        if record is not None:
                            record["storage_status"] = "deleted"
                            record["storage_deleted_at"] = now()
                            record["updated_at"] = now()
                            try:
                                save_db(DB)
                            except Exception as exc:
                                metadata_save_error = exc
                            deleted = json.loads(json.dumps(
                                record,
                                ensure_ascii=False,
                            ))
                    if metadata_save_error is not None:
                        remember_voice_asset_cleanup(
                            storage_key,
                            user_id=user["id"],
                            store_id=active["id"],
                            reason=(
                                "云端对象已删除，但元数据状态未保存："
                                + str(metadata_save_error)
                            ),
                        )
            return self.send_json({
                "ok": True,
                "cleanup_pending": cleanup_pending,
                "voice_asset": public_voice_asset(deleted),
            }, 202 if cleanup_pending else 200)
        match = re.fullmatch(r"/api/store-offers/(\d+)", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可归档自己的团购项目", 403)
            store = store_for(user["id"])
            offer = next(
                (
                    item for item in DB.get("store_offers", [])
                    if store
                    and item.get("id") == int(match.group(1))
                    and item.get("store_id") == store["id"]
                ),
                None,
            )
            if not offer:
                return self.fail("团购项目不存在", 404)
            if offer.get("status") == "archived":
                return self.send_json({"ok": True, "offer": offer, "idempotent_replay": True})
            with LOCK:
                old_offer = json.loads(json.dumps(offer, ensure_ascii=False))
                offer.update({
                    "status": "archived",
                    "archived_at": now(),
                    "updated_at": now(),
                })
                try:
                    save_db(DB)
                except Exception:
                    offer.clear()
                    offer.update(old_offer)
                    return self.fail("团购项目归档失败，请稍后重试", 500)
            return self.send_json({"ok": True, "offer": offer})
        match = re.match(r"/api/stores/(\d+)$", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("管理员不能删除门店", 403)
            sid = int(match.group(1))
            user_stores = [s for s in DB["stores"] if s["user_id"] == user["id"]]
            if len(user_stores) <= 1:
                return self.fail("至少需要保留一个门店")
            store = next((s for s in user_stores if s["id"] == sid), None)
            if not store:
                return self.fail("门店不存在", 404)
            with LOCK:
                store_assets = [a for a in DB["assets"] if a["store_id"] == sid]
                store_verifications = [x for x in DB["portrait_verifications"] if x.get("store_id") == sid]
                store_voice_assets = [
                    item for item in DB.get("voice_assets", [])
                    if item.get("store_id") == sid
                    and item.get("user_id") == user["id"]
                ]
                asset_state_snapshots = {
                    item["id"]: json.loads(json.dumps(item, ensure_ascii=False))
                    for item in store_assets
                }
                voice_state_snapshots = {
                    item["id"]: json.loads(json.dumps(item, ensure_ascii=False))
                    for item in store_voice_assets
                }
                for asset in store_assets:
                    asset["status"] = "delete_pending"
                    if asset.get("storage_provider") == "tos":
                        asset["storage_status"] = "delete_pending"
                    asset["storage_updated_at"] = now()
                for voice_asset in store_voice_assets:
                    voice_asset["status"] = "delete_pending"
                    if str(voice_asset.get("storage_key") or "").strip():
                        voice_asset["storage_status"] = "delete_pending"
                    voice_asset["updated_at"] = now()
                try:
                    save_db(DB)
                except OSError as exc:
                    for asset in store_assets:
                        snapshot = asset_state_snapshots.get(asset.get("id"))
                        if snapshot:
                            asset.clear()
                            asset.update(snapshot)
                    for voice_asset in store_voice_assets:
                        snapshot = voice_state_snapshots.get(
                            voice_asset.get("id")
                        )
                        if snapshot:
                            voice_asset.clear()
                            voice_asset.update(snapshot)
                    return self.fail(f"门店清理状态保存失败：{str(exc)[:100]}", 500)
            current_asset = None
            current_voice_asset = None
            try:
                for current_asset in store_assets:
                    cleanup_asset_storage(current_asset)
                voice_storage = create_voice_asset_storage()
                for current_voice_asset in store_voice_assets:
                    storage_key = str(
                        current_voice_asset.get("storage_key") or ""
                    ).strip()
                    if (
                        storage_key
                        and current_voice_asset.get("storage_status")
                        != "deleted"
                    ):
                        voice_storage.delete_object(storage_key)
                    current_voice_asset["status"] = "deleted"
                    current_voice_asset["storage_status"] = "deleted"
                    current_voice_asset["storage_deleted_at"] = now()
                    current_voice_asset["deleted_at"] = (
                        current_voice_asset.get("deleted_at") or now()
                    )
                    current_voice_asset["updated_at"] = now()
                for verification in store_verifications:
                    qr_path = str(verification.get("qr_image_url", ""))
                    if qr_path.startswith("/data/uploads/portrait-qr-"):
                        (ROOT / qr_path.lstrip("/")).unlink(missing_ok=True)
            except (OSError, AssetStorageError, TOSStorageError) as exc:
                if current_asset:
                    remember_delete_failure(current_asset, exc)
                if current_voice_asset:
                    remember_voice_asset_cleanup(
                        current_voice_asset.get("storage_key"),
                        user_id=user["id"],
                        store_id=sid,
                        reason=str(exc),
                    )
                return self.fail(f"门店素材尚未清理完成：{str(exc)[:200]}", 503)
            old_active_store_id = user.get("active_store_id")
            with LOCK:
                if store in DB["stores"]:
                    DB["stores"].remove(store)
                for asset in store_assets:
                    if asset in DB["assets"]:
                        DB["assets"].remove(asset)
                for verification in store_verifications:
                    if verification in DB["portrait_verifications"]:
                        DB["portrait_verifications"].remove(verification)
                for voice_asset in store_voice_assets:
                    if voice_asset in DB.get("voice_assets", []):
                        DB["voice_assets"].remove(voice_asset)
                remaining = next((s for s in DB["stores"] if s["user_id"] == user["id"]), None)
                user["active_store_id"] = remaining["id"] if remaining else None
                try:
                    save_db(DB)
                except OSError as exc:
                    if store not in DB["stores"]:
                        DB["stores"].append(store)
                    for asset in store_assets:
                        if asset not in DB["assets"]:
                            DB["assets"].append(asset)
                    for verification in store_verifications:
                        if verification not in DB["portrait_verifications"]:
                            DB["portrait_verifications"].append(verification)
                    for voice_asset in store_voice_assets:
                        if voice_asset not in DB.get("voice_assets", []):
                            DB["voice_assets"].append(voice_asset)
                    user["active_store_id"] = old_active_store_id
                    return self.fail(f"门店记录删除失败：{str(exc)[:100]}", 500)
            return self.send_json({"ok": True, "store": remaining})
        match = re.match(r"/api/assets/(\d+)$", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可删除自己的素材", 403)
            aid = int(match.group(1))
            store = store_for(user["id"])
            with LOCK:
                asset = next((a for a in DB["assets"] if a["id"] == aid and (user["role"] == "admin" or (store and a["store_id"] == store["id"]))), None)
                if not asset:
                    return self.fail("素材不存在", 404)
                related = [x for x in DB["portrait_verifications"] if x.get("person_asset_id") == aid]
                if asset.get("is_platform_asset"):
                    return self.fail("平台预置人物不能删除")
                asset["status"] = "delete_pending"
                if asset.get("storage_provider") == "tos":
                    asset["storage_status"] = "delete_pending"
                asset["storage_updated_at"] = now()
                try:
                    save_db(DB)
                except OSError as exc:
                    return self.fail(f"素材清理状态保存失败：{str(exc)[:100]}", 500)
            try:
                cleanup_asset_storage(asset)
                for verification in related:
                    qr_path = str(verification.get("qr_image_url", ""))
                    if qr_path.startswith("/data/uploads/portrait-qr-"):
                        (ROOT / qr_path.lstrip("/")).unlink(missing_ok=True)
            except (OSError, AssetStorageError) as exc:
                remember_delete_failure(asset, exc)
                return self.fail(f"素材尚未清理完成：{str(exc)[:200]}", 503)
            with LOCK:
                if asset in DB["assets"]:
                    DB["assets"].remove(asset)
                for verification in related:
                    if verification in DB["portrait_verifications"]:
                        DB["portrait_verifications"].remove(verification)
                try:
                    save_db(DB)
                except OSError as exc:
                    if asset not in DB["assets"]:
                        DB["assets"].append(asset)
                    for verification in related:
                        if verification not in DB["portrait_verifications"]:
                            DB["portrait_verifications"].append(verification)
                    return self.fail(f"素材记录删除失败：{str(exc)[:100]}", 500)
            return self.send_json({"ok": True})
        return self.fail("接口不存在", 404)

    def api_get(self, path, query):
        user = self.auth()
        if not user:
            return self.fail("登录已失效，请重新登录", 401)
        if path == "/api/me":
            return self.send_json({"user": public_user(user), "store": store_for(user["id"]), "billing": billing_config()})
        match = re.fullmatch(r"/api/script-reference-audio/(\d+)", path)
        if match:
            record = next(
                (
                    item for item in DB.get("script_reference_audio", [])
                    if item.get("id") == int(match.group(1))
                    and (
                        user.get("role") == "admin"
                        or item.get("user_id") == user.get("id")
                    )
                    and item.get("status", "normal") == "normal"
                ),
                None,
            )
            if not record:
                return self.fail("参考音频不存在", 404)
            audio_root = SCRIPT_REFERENCE_AUDIO.resolve()
            target = (ROOT / str(record.get("file_path") or "")).resolve()
            try:
                target.relative_to(audio_root)
            except ValueError:
                return self.fail("参考音频不存在", 404)
            if not target.is_file():
                return self.fail("参考音频文件不存在", 404)
            return self.send_audio_reference(target, record)
        if path == "/api/debug/bootstrap":
            if not debug_allowed(user):
                return self.fail("无权访问调试画布", 403)
            stores = DB["stores"] if user["role"] in ("admin", "debugger") else []
            store_id = int(query.get("store_id", [stores[0]["id"] if stores else 0])[0] or 0)
            active = next((s for s in stores if s["id"] == store_id), None) or (stores[0] if stores else None)
            assets = [a for a in DB["assets"] if active and a["store_id"] == active["id"]]
            runs = [r for r in DB["debug_runs"] if user["role"] == "admin" or r.get("user_id") == user["id"]]
            return self.send_json({
                "stores": stores,
                "active_store_id": active["id"] if active else None,
                "assets": list(reversed(assets)),
                "model_profiles": DB.get("model_profiles", []),
                "generation_versions": {
                    "legacy_idea_rules": "skills/store-ad-script-generator/SKILL.md",
                    "massage_script_contract": (
                        "services/massage_script_contract.json"
                    ),
                    "storyboard_prompt": (
                        "services/local_life_storyboard_service.py"
                    ),
                },
                "runs": [public_debug_run(r) for r in reversed(runs[-20:])],
            })
        match = re.match(r"/api/debug/runs/(\d+)$", path)
        if match:
            if not debug_allowed(user):
                return self.fail("无权访问调试画布", 403)
            run = next((r for r in DB["debug_runs"] if r["id"] == int(match.group(1)) and (user["role"] == "admin" or r.get("user_id") == user["id"])), None)
            if not run:
                return self.fail("调试记录不存在", 404)
            events = [e for e in DB["debug_events"] if e.get("debug_run_id") == run["id"]]
            return self.send_json({"run": public_debug_run(run), "events": events})
        if path == "/api/billing/config":
            return self.send_json(billing_config())
        if path == "/api/billing/orders":
            items = DB["billing_orders"] if user["role"] == "admin" else [x for x in DB["billing_orders"] if x["user_id"] == user["id"]]
            return self.send_json({"items": [public_order(x) for x in reversed(items[-100:])]})
        if path == "/api/stores":
            if user["role"] != "merchant":
                return self.fail("管理员没有门店资料", 403)
            active = store_for(user["id"])
            items = [s for s in DB["stores"] if s["user_id"] == user["id"]]
            return self.send_json({"items": items, "active_store_id": active["id"] if active else None})
        if path == "/api/voice-assets":
            if user["role"] != "merchant":
                return self.fail("仅商家可查看自己的声音素材", 403)
            active = store_for(user["id"])
            raw_store_id = query.get(
                "store_id",
                [(active or {}).get("id")],
            )[0]
            if raw_store_id in (None, ""):
                return self.fail("请先选择有效门店")
            try:
                items = create_voice_asset_service().list_voice_assets(
                    user_id=user["id"],
                    store_id=raw_store_id,
                )
            except VoiceAssetError as exc:
                return self.fail(str(exc), 404 if "不存在" in str(exc) else 400)
            return self.send_json({
                "items": [public_voice_asset(item) for item in items],
            })
        if path == "/api/group-buy/co-creation-sessions":
            if user["role"] != "merchant":
                return self.fail("仅商家可查看团购共创会话", 403)
            unfinished = str(
                query.get("unfinished", ["1"])[0] or "1"
            ).strip().lower()
            if unfinished not in {"1", "true"}:
                return self.fail("当前仅支持查看未完成共创", 400)
            linked_session_ids = {
                int(item.get("group_buy_cocreate_session_id") or 0)
                for item in DB.get("creation_runs", [])
                if int(item.get("user_id") or 0) == int(user.get("id") or 0)
                and int(item.get("group_buy_cocreate_session_id") or 0) > 0
            }
            try:
                return self.send_json(
                    create_group_buy_cocreate_service().list_unfinished_sessions(
                        user_id=user["id"],
                        limit=query.get("limit", [20])[0],
                        excluded_session_ids=linked_session_ids,
                    )
                )
            except GroupBuyCocreateError as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)(?:/(messages|revisions))?",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可查看团购共创会话", 403)
            session_id = int(match.group(1))
            resource = match.group(2)
            service = create_group_buy_cocreate_service()
            try:
                if resource == "messages":
                    has_forward_cursor = (
                        "after_id" in query or "cursor" in query
                    )
                    after_id = query.get(
                        "after_id", query.get("cursor", [0])
                    )[0]
                    before_id = query.get("before_id", [None])[0]
                    result = service.list_messages(
                        user_id=user["id"],
                        session_id=session_id,
                        after_id=after_id,
                        before_id=before_id,
                        limit=query.get("limit", [50])[0],
                        latest=(
                            not has_forward_cursor
                            and before_id in (None, "")
                        ),
                    )
                    result["items"] = result.get("messages", [])
                    return self.send_json(result)
                if resource == "revisions":
                    return self.send_json(service.list_revisions(
                        user_id=user["id"],
                        session_id=session_id,
                    ))
                result = service.get_session(
                    user_id=user["id"],
                    session_id=session_id,
                )
                return self.send_json(
                    public_group_buy_cocreate_response(result, self)
                )
            except GroupBuyCocreateError as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)/revisions/(\d+)",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可查看团购共创脚本版本", 403)
            try:
                return self.send_json(
                    create_group_buy_cocreate_service().get_revision(
                        user_id=user["id"],
                        session_id=int(match.group(1)),
                        revision_id=int(match.group(2)),
                    )
                )
            except GroupBuyCocreateError as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(r"/api/voice-assets/(\d+)/play", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可试听自己的声音素材", 403)
            active = store_for(user["id"])
            raw_store_id = query.get(
                "store_id", [(active or {}).get("id")]
            )[0]
            if raw_store_id in (None, ""):
                return self.fail("请先选择有效门店")
            try:
                storage = create_voice_asset_storage()
                item = create_voice_asset_service(
                    storage=storage,
                ).select_voice_asset(
                    user_id=user["id"],
                    # Optional store_id lets an older co-create session keep
                    # playing its own store's voice after the user switches
                    # the globally active store.  The service revalidates that
                    # the requested store and asset both belong to this user.
                    store_id=raw_store_id,
                    voice_asset_id=match.group(1),
                )
                signed_url = storage.sign_get_url(
                    item["storage_key"],
                    expires=15 * 60,
                )
            except VoiceAssetError as exc:
                return self.fail(str(exc), 404 if "不存在" in str(exc) else 409)
            except TOSStorageError as exc:
                return self.fail(f"声音暂时无法试听：{str(exc)[:180]}", 503)
            return self.send_json({
                "url": signed_url,
                "expires_in": 15 * 60,
            })
        if path == "/api/presenter-profile":
            if user["role"] != "merchant":
                return self.fail("仅商家可查看老板人设", 403)
            store = store_for(user["id"])
            if not store:
                return self.fail("请先完善门店资料")
            return self.send_json({
                "profile": public_presenter_profile(
                    default_presenter_profile(store["id"])
                )
            })
        if path == "/api/template-gallery":
            if user["role"] != "merchant":
                return self.fail("仅商家可查看模板广场", 403)
            try:
                items = official_template_gallery()
            except TemplateRecipeError as exc:
                return self.fail(str(exc), 500)
            return self.send_json({"items": items})
        if path == "/api/creation-readiness":
            try:
                readiness = creation_readiness_for(
                    user,
                    offer_id=query.get("offer_id", [None])[0],
                    platform=query.get("platform", [None])[0],
                    content_mode=query.get("content_mode", [None])[0],
                    target_duration=query.get("target_duration", [None])[0],
                    presenter_mode=query.get("presenter_mode", [None])[0],
                    presenter_profile_id=query.get(
                        "presenter_profile_id", [None],
                    )[0],
                    person_asset_id=query.get(
                        "person_asset_id", [None],
                    )[0],
                )
            except CreationRunStageError as exc:
                return self.fail(str(exc), exc.status)
            return self.send_json(readiness)
        if path == "/api/script-imports":
            if user["role"] != "merchant":
                return self.fail("仅商家可查看脚本任务", 403)
            items = [
                item for item in DB.get("script_import_batches", [])
                if item.get("user_id") == user["id"]
            ]
            for batch in items:
                sync_script_import_batch(batch, user)
            return self.send_json({
                "items": [
                    public_script_import_batch(item)
                    for item in reversed(items[-20:])
                ],
            })
        match = re.fullmatch(r"/api/script-imports/(\d+)", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可查看脚本任务", 403)
            batch = next(
                (
                    item for item in DB.get("script_import_batches", [])
                    if item.get("id") == int(match.group(1))
                    and item.get("user_id") == user["id"]
                ),
                None,
            )
            if not batch:
                return self.fail("脚本任务不存在", 404)
            sync_script_import_batch(batch, user)
            return self.send_json({
                "batch": public_script_import_batch(batch),
            })
        if path == "/api/creation-runs":
            if user["role"] != "merchant":
                return self.fail("仅商家可查看一键成片任务", 403)
            scope_all = str(
                query.get("scope", [""])[0] or ""
            ).strip().lower() == "all"
            store = None if scope_all else store_for(user["id"])
            if not scope_all and not store:
                return self.fail("请先完善门店资料")
            request_id = str(query.get("request_id", [""])[0] or "").strip()
            active_only = str(query.get("active", ["0"])[0]).strip().lower() in (
                "1", "true", "yes",
            )
            items = [
                run for run in DB.get("creation_runs", [])
                if run.get("user_id") == user["id"]
                and (scope_all or run.get("store_id") == store["id"])
                and (not request_id or run.get("request_id") == request_id)
                and (
                    not active_only
                    or run.get("status") in CREATION_RUN_ACTIVE_STATUSES
                )
            ]
            public_items = []
            for run in reversed(items):
                public_run = public_creation_run_response(run, self)
                # Serialization synchronizes a linked Job and may turn an
                # apparently active run terminal. Do not leak that stale item
                # into an active-only response for one extra polling cycle.
                if (
                    active_only
                    and public_run.get("status")
                    not in CREATION_RUN_ACTIVE_STATUSES
                ):
                    continue
                public_items.append(public_run)
            active_run = active_creation_run_for(
                DB,
                user["id"],
                None if scope_all else store["id"],
            )
            return self.send_json({
                "items": public_items,
                "active_run": (
                    public_creation_run_response(active_run, self)
                    if active_run else None
                ),
            })
        match = re.fullmatch(r"/api/creation-runs/(\d+)(/scripts)?", path)
        if match:
            run = next(
                (
                    item for item in DB.get("creation_runs", [])
                    if item.get("id") == int(match.group(1))
                    and item.get("user_id") == user["id"]
                ),
                None,
            )
            if not run:
                return self.fail("一键成片任务不存在", 404)
            return self.send_json(
                public_creation_run_response(
                    run,
                    self,
                    include_scripts=bool(match.group(2)),
                )
            )
        if path == "/api/store-offers":
            if user["role"] != "merchant":
                return self.fail("仅商家可查看自己的团购项目", 403)
            store = store_for(user["id"])
            if not store:
                return self.fail("请先完善门店资料")
            status = str(query.get("status", ["active"])[0] or "active").strip().lower()
            if status not in (*STORE_OFFER_STATUSES, "all"):
                return self.fail("团购项目状态只能选择 active、archived 或 all")
            items = [
                item for item in DB.get("store_offers", [])
                if item.get("store_id") == store["id"]
                and (status == "all" or item.get("status", "active") == status)
            ]
            return self.send_json({"items": list(reversed(items))})
        match = re.fullmatch(r"/api/store-offers/(\d+)", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可查看自己的团购项目", 403)
            store = store_for(user["id"])
            offer = next(
                (
                    item for item in DB.get("store_offers", [])
                    if store
                    and item.get("id") == int(match.group(1))
                    and item.get("store_id") == store["id"]
                ),
                None,
            )
            return self.send_json(offer) if offer else self.fail("团购项目不存在", 404)
        if path == "/api/assets":
            if user["role"] != "merchant":
                return self.fail("仅商家可查看自己的素材", 403)
            raw_store_id = query.get("store_id", [""])[0]
            if raw_store_id not in (None, ""):
                try:
                    requested_store_id = int(raw_store_id)
                except (TypeError, ValueError):
                    return self.fail("门店编号无效")
                store = next(
                    (
                        item for item in DB.get("stores", [])
                        if item.get("id") == requested_store_id
                        and item.get("user_id") == user["id"]
                    ),
                    None,
                )
                if not store:
                    return self.fail("门店不存在", 404)
            else:
                store = store_for(user["id"])
            items = [a for a in DB["assets"] if store and a["store_id"] == store["id"]]
            # Keep page navigation responsive: listing assets must not wait for one
            # remote request per image. Uploads and video submission retain their
            # strict checks, including the live preflight before any charge.
            return self.send_json({"items": [public_asset(a, live_check=False) for a in reversed(items)]})
        if path == "/api/portrait-verifications":
            if user["role"] != "merchant":
                return self.fail("仅商家可查看自己的真人认证申请", 403)
            raw_store_id = query.get("store_id", [""])[0]
            if raw_store_id not in (None, ""):
                try:
                    requested_store_id = int(raw_store_id)
                except (TypeError, ValueError):
                    return self.fail("门店编号无效")
                store = next(
                    (
                        item for item in DB.get("stores", [])
                        if item.get("id") == requested_store_id
                        and item.get("user_id") == user["id"]
                    ),
                    None,
                )
                if not store:
                    return self.fail("门店不存在", 404)
            else:
                store = store_for(user["id"])
            items = [
                x for x in DB["portrait_verifications"]
                if store and x.get("user_id") == user["id"] and x.get("store_id") == store["id"]
            ]
            return self.send_json({"items": [public_portrait_verification(x) for x in reversed(items)]})
        if path == "/api/templates":
            industry = query.get("industry", [None])[0]
            items = [t for t in DB["templates"] if (user["role"] == "admin" or t["status"] == "active") and (not industry or t["industry"] == industry)]
            return self.send_json({"items": items})
        if path == "/api/creative-modules":
            category_id = query.get("category", query.get("category_id", [""]))[0]
            search = query.get("search", query.get("q", [""]))[0]
            return self.send_json(query_creative_modules(category_id, search))
        match = re.match(r"/api/creative-chats/(\d+)$", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可查看创意共创记录", 403)
            store = store_for(user["id"])
            chat = creative_chat_for(user["id"], (store or {}).get("id"), match.group(1))
            if not chat:
                return self.fail("创意共创记录不存在", 404)
            return self.send_json({"chat": public_creative_chat(chat)})
        if path == "/api/video-plans":
            items = DB["video_plans"] if user["role"] == "admin" else [p for p in DB["video_plans"] if p["user_id"] == user["id"]]
            return self.send_json({"items": [public_video_plan(p) for p in reversed(items)]})
        if path == "/api/coin-transactions":
            items = [x for x in DB["coin_transactions"] if x["user_id"] == user["id"]]
            return self.send_json({"items": list(reversed(items[-30:]))})
        if path == "/api/ad-ideas":
            store = store_for(user["id"])
            items = [
                x for x in DB["ad_ideas"]
                if x.get("flow_type") != "local_campaign"
                and (
                    user["role"] == "admin"
                    or (
                        store
                        and x["user_id"] == user["id"]
                        and x.get("store_id") == store["id"]
                    )
                )
            ]
            return self.send_json({
                "items": [public_idea_record(x) for x in reversed(items)],
                "free_refresh": free_refresh_status(user),
            })
        match = re.match(r"/api/(ad-idea-batches|script-batches)/(\d+)$", path)
        if match:
            batch = next(
                (
                    item
                    for item in DB.get("ad_idea_batches", [])
                    if item.get("id") == int(match.group(2))
                    and (user["role"] == "admin" or item.get("user_id") == user["id"])
                ),
                None,
            )
            if not batch_matches_route(batch, match.group(1)):
                return self.fail(
                    "脚本批次不存在"
                    if match.group(1) == "script-batches" else "创意批次不存在",
                    404,
                )
            return self.send_json(
                {
                    "batch": public_idea_batch_with_record(batch),
                    "free_refresh": free_refresh_status(user),
                }
            )
        if path == "/api/ad-scripts":
            if user["role"] != "merchant":
                return self.fail("仅商家可查询脚本记录")
            store = store_for(user["id"])
            if not store:
                return self.fail("请先完善门店资料")
            idea_id_q = int(query.get("idea_record_id", [0])[0] or 0)
            idea_index_q = int(query.get("idea_index", [0])[0] or 0)
            if idea_id_q:
                rec = next(
                    (x for x in DB["ad_scripts"]
                     if x["user_id"] == user["id"] and x["store_id"] == store["id"]
                     and x["idea_record_id"] == idea_id_q and x["idea_index"] == idea_index_q),
                    None
                )
                return self.send_json({"script": public_ad_script(rec) if rec else None})
            items = [x for x in DB["ad_scripts"] if x["user_id"] == user["id"] and x["store_id"] == store["id"]]
            return self.send_json({"items": [public_ad_script(x) for x in reversed(items)]})
        if path == "/api/ad-idea-state":
            if user["role"] != "merchant":
                return self.fail("管理员没有商家创意状态", 403)
            store = store_for(user["id"])
            if not store:
                return self.fail("请先完善门店资料")
            video_goal = str(query.get("video_goal", ["project_ad"])[0]).strip()
            if video_goal not in ("ip_building", "project_ad", "store_traffic"):
                return self.fail("请选择有效的视频方向")
            ad_kind = normalized_ad_kind(video_goal, query.get("ad_kind", ["project"])[0])
            try:
                presenter_mode = normalize_presenter_mode(query.get("presenter_mode", ["platform"])[0])
                presenter_preference = normalize_presenter_preference(
                    query.get("presenter_preference", [None])[0], presenter_mode,
                )
            except ValueError as exc:
                return self.fail(str(exc))
            creation_mode = normalize_creation_mode(query.get("creation_mode", ["standard"])[0])
            target_duration = normalize_target_duration(query.get("target_duration", [30])[0])
            creative_module_ids = [
                value.strip() for value in str(query.get("creative_module_ids", [""])[0]).split(",")
                if value.strip()
            ] if creation_mode == "creative" else []
            state = idea_goal_state_for(
                user["id"], store["id"], video_goal, ad_kind, False, presenter_mode,
                creation_mode, target_duration, creative_module_ids,
                presenter_preference,
            )
            base_scope_key = idea_scope_key(
                user["id"], store["id"], video_goal, ad_kind, presenter_mode,
                creation_mode, target_duration, creative_module_ids,
                presenter_preference,
            )
            locked_query_keys = (
                "object_name",
                "object_description",
                "creative_chat_id",
                "creative_chat_version_id",
            )
            locked_scope_key = None
            if any(key in query for key in locked_query_keys):
                try:
                    locked_scope_key = idea_locked_scope_key(
                        base_scope_key,
                        object_name=query.get("object_name", [""])[0],
                        object_description=query.get("object_description", [""])[0],
                        person_asset_id=None,
                        scene_asset_id=None,
                        product_asset_id=None,
                        creative_chat_id=query.get("creative_chat_id", [None])[0],
                        creative_chat_version_id=query.get("creative_chat_version_id", [None])[0],
                    )
                except (TypeError, ValueError):
                    return self.fail("创意范围参数无效")
                active_batch = active_batch_for(
                    DB, user["id"], store_id=store["id"], scope_key=locked_scope_key,
                )
            else:
                active_batch = active_batch_for(
                    DB, user["id"], store_id=store["id"], base_scope_key=base_scope_key,
                )
            public_state = public_idea_goal_state(state)
            if public_state is not None and locked_scope_key is not None:
                state_record = next(
                    (
                        item for item in DB["ad_ideas"]
                        if item.get("id") == state.get("idea_record_id")
                    ),
                    None,
                )
                if (
                    state_record is not None
                    and idea_record_locked_scope_key(state_record) != locked_scope_key
                ):
                    public_state.update({
                        "idea_record_id": None,
                        "idea_record": None,
                        "selected_idea_index": 0,
                    })
            if public_state is not None:
                public_state["active_batch_id"] = (active_batch or {}).get("id")
            legacy_record = (
                legacy_compatible_idea_record(
                    user["id"], store["id"], video_goal, ad_kind, presenter_mode,
                    presenter_preference,
                )
                if public_state is None or public_state.get("idea_record") is None
                else None
            )
            return self.send_json({
                "state": public_state,
                "active_batch_id": (active_batch or {}).get("id"),
                "legacy_compatible": bool(legacy_record),
                "legacy_compatible_record": (
                    public_idea_record(legacy_record) if legacy_record else None
                ),
                "free_refresh": free_refresh_status(user),
                "initial_batch_available": initial_idea_batch_available(
                    user["id"], store["id"], video_goal, ad_kind, creation_mode,
                ),
                "idea_refresh_cost": BILLING_COSTS["idea_refresh"],
            })
        if path == "/api/video-jobs":
            items = DB["jobs"] if user["role"] == "admin" else [j for j in DB["jobs"] if j["user_id"] == user["id"]]
            return self.send_json({"items": [self.enrich_job(j) for j in reversed(items)]})
        match = re.fullmatch(r"/api/video-jobs/(\d+)/shots/([1-9]\d*)/download", path)
        if match:
            job_id, shot_order = int(match.group(1)), int(match.group(2))
            job = next(
                (
                    item for item in DB["jobs"]
                    if item["id"] == job_id
                    and (user["role"] == "admin" or item["user_id"] == user["id"])
                ),
                None,
            )
            if not job:
                return self.fail("任务或片段不存在", 404)
            shot = next(
                (
                    item for item in job.get("shot_jobs", [])
                    if int(item.get("order") or 0) == shot_order
                ),
                None,
            )
            if not shot:
                return self.fail("任务或片段不存在", 404)
            if shot.get("status") != "success":
                return self.fail("片段尚不可下载", 409)
            raw_url = str(shot.get("result_url") or "").strip()
            parsed_url = urlparse(raw_url)
            expected_name = f"job-{job_id}-shot-{shot_order}.mp4"
            if (
                parsed_url.scheme
                or parsed_url.netloc
                or parsed_url.query
                or parsed_url.fragment
                or parsed_url.path != f"/data/videos/{expected_name}"
            ):
                return self.fail("片段文件不存在", 404)
            videos_root = VIDEOS.resolve()
            target = (VIDEOS / expected_name).resolve()
            try:
                target.relative_to(videos_root)
            except ValueError:
                return self.fail("片段文件不存在", 404)
            if target.suffix.lower() != ".mp4" or not target.is_file():
                return self.fail("片段文件不存在", 404)
            return self.send_video_download(target, job_id, shot)
        match = re.match(r"/api/video-jobs/(\d+)$", path)
        if match:
            job = next((j for j in DB["jobs"] if j["id"] == int(match.group(1)) and (user["role"] == "admin" or j["user_id"] == user["id"])), None)
            return self.send_json(self.enrich_job(job)) if job else self.fail("任务不存在", 404)
        if path == "/api/admin/benchmarks" and user["role"] == "admin":
            return self.send_json({"items": [self.enrich_benchmark(x) for x in reversed(DB["benchmarks"])]})
        if path == "/api/admin/users" and user["role"] == "admin":
            return self.send_json({"items": [{**public_user(u), "store": store_for(u["id"])} for u in reversed(DB["users"])]})
        if path == "/api/admin/portrait-verifications" and user["role"] == "admin":
            items = [public_portrait_verification(x, include_internal=True) for x in reversed(DB["portrait_verifications"])]
            return self.send_json({"items": items})
        if path == "/api/admin/billing-orders" and user["role"] == "admin":
            users = {u["id"]: u for u in DB["users"]}
            items = []
            for order in reversed(DB["billing_orders"]):
                owner = users.get(order["user_id"], {})
                items.append({**public_order(order), "account": owner.get("account", ""), "store": store_for(order["user_id"])})
            return self.send_json({"items": items})
        if path == "/api/admin/stats" and user["role"] == "admin":
            jobs = DB["jobs"]
            success = [j for j in jobs if j["status"] == "success"]
            failed = [j for j in jobs if j["status"] == "failed"]
            paid_orders = [o for o in DB["billing_orders"] if o.get("status") == "paid"]
            revenue_total = sum(int(o.get("amount", 0)) for o in paid_orders)
            provider_cost = sum(float(j.get("cost_amount", 0)) for j in success)
            return self.send_json({"jobs_total": len(jobs), "jobs_success": len(success), "jobs_failed": len(failed), "success_rate": round(len(success) / len(jobs) * 100) if jobs else 0, "cost_total": round(provider_cost, 2), "revenue_total": revenue_total, "contribution_profit": round(revenue_total * 0.994 - provider_cost, 2), "avg_elapsed": round(sum(float(j.get("elapsed_seconds", 0)) for j in success) / len(success), 1) if success else 0})
        return self.fail("接口不存在", 404)

    def api_post(self, path, body):
        if path == "/api/auth/login":
            user = next((u for u in DB["users"] if u["account"] == str(body.get("account", "")).strip() and u.get("enabled", True)), None)
            if not user or not verify_password(str(body.get("password", "")), user["password_hash"]):
                return self.fail("账号或密码不正确", 401)
            if trial_mode_enabled() and user.get("role") == "debugger":
                return self.fail("现场试用模式已关闭调试账号登录", 403)
            token = secrets.token_urlsafe(32)
            SESSIONS[token] = user["id"]
            return self.send_json({"token": token, "user": public_user(user)})
        user = self.auth()
        if not user:
            return self.fail("请先登录", 401)
        if path in (
            "/api/store/offer-brief/organize",
            "/api/store-offers/organize",
        ):
            if user["role"] != "merchant":
                return self.fail("仅商家可整理团购信息", 403)
            try:
                draft = organize_offer_draft(
                    body.get("text", body.get("offer_brief", ""))
                )
            except ValueError as exc:
                return self.fail(str(exc))
            return self.send_json(draft)
        if path == "/api/group-buy/co-creation-sessions":
            if user["role"] != "merchant":
                return self.fail("仅商家可创建团购共创会话", 403)
            try:
                store, offer = _group_buy_cocreate_context(
                    user, body.get("store_id"), body.get("offer_id")
                )
                result = create_group_buy_cocreate_service().create_session(
                    user_id=user["id"],
                    confirmation=_group_buy_cocreate_confirmation(
                        user, store, offer
                    ),
                    request_id=body.get("request_id"),
                    expected_offer_version=body.get(
                        "expected_offer_version"
                    ),
                    expected_facts_digest=body.get("expected_facts_digest"),
                    initial_instruction=body.get(
                        "initial_message", body.get("initial_instruction", "")
                    ),
                )
                return self.send_json(
                    public_group_buy_cocreate_response(result, self), 201
                )
            except GroupBuyCocreateError as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)/messages", path
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可使用团购共创会话", 403)
            try:
                result = create_group_buy_cocreate_service().enqueue_message(
                    user_id=user["id"],
                    session_id=int(match.group(1)),
                    request_id=body.get("request_id"),
                    content=body.get("content"),
                    base_revision=body.get("base_revision"),
                    session_version=body.get("session_version"),
                    action=_group_buy_cocreate_message_action(body),
                    client_message_id=(
                        _group_buy_cocreate_client_message_id(body)
                    ),
                )
                return self.send_json(
                    public_group_buy_cocreate_response(result, self),
                    202,
                )
            except GroupBuyCocreateError as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)"
            r"/chat-operations/([A-Za-z0-9_-]{8,96})/cancel",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可停止团购共创请求", 403)
            try:
                result = create_group_buy_cocreate_service().cancel_chat_operation(
                    user_id=user["id"],
                    session_id=int(match.group(1)),
                    request_id=match.group(2),
                )
                return self.send_json(
                    public_group_buy_cocreate_response(result, self)
                )
            except GroupBuyCocreateError as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)"
            r"/chat-operations/([A-Za-z0-9_-]{8,96})/retry",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可重试团购共创请求", 403)
            try:
                result = create_group_buy_cocreate_service().retry_chat_operation(
                    user_id=user["id"],
                    session_id=int(match.group(1)),
                    source_request_id=match.group(2),
                    request_id=body.get("request_id"),
                )
                return self.send_json(
                    public_group_buy_cocreate_response(result, self),
                    202,
                )
            except GroupBuyCocreateError as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)/revisions/(\d+)/apply",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可应用团购共创建议", 403)
            try:
                result = create_group_buy_cocreate_service().apply_proposal(
                    user_id=user["id"],
                    session_id=int(match.group(1)),
                    request_id=body.get("request_id"),
                    revision_id=body.get("revision_id", match.group(2)),
                    base_revision=body.get("base_revision"),
                    session_version=body.get("session_version"),
                    sections=_group_buy_cocreate_apply_sections(body),
                    confirmation_message=(
                        _group_buy_cocreate_confirmation_message(body)
                    ),
                    client_message_id=(
                        _group_buy_cocreate_client_message_id(body)
                    ),
                )
                return self.send_json(
                    public_group_buy_cocreate_response(result, self)
                )
            except GroupBuyCocreateError as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)"
            r"/revisions/(\d+)/discard",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可放弃团购共创 AI 新稿", 403)
            try:
                revision_id = _group_buy_cocreate_path_revision(
                    body, match.group(2)
                )
                result = (
                    create_group_buy_cocreate_service()
                    .discard_pending_proposal(
                        user_id=user["id"],
                        session_id=int(match.group(1)),
                        request_id=body.get("request_id"),
                        revision_id=revision_id,
                        base_revision=body.get("base_revision"),
                        session_version=body.get("session_version"),
                        expected_pending_hash=body.get(
                            "expected_pending_hash"
                        ),
                    )
                )
                return self.send_json(
                    public_group_buy_cocreate_response(result, self)
                )
            except GroupBuyCocreateError as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)/confirm-script",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可确认团购共创脚本", 403)
            service = create_group_buy_cocreate_service()
            session_id = int(match.group(1))
            try:
                aggregate = service.get_session(
                    user_id=user["id"], session_id=session_id
                )
                session = aggregate["session"]
                if session.get("state") == "handed_off":
                    return self.send_json(
                        public_group_buy_cocreate_response(
                            aggregate, self
                        ),
                        202,
                    )
                store, offer = _group_buy_cocreate_context(
                    user, session.get("store_id"), session.get("offer_id")
                )
                confirmed = service.confirm_for_handoff(
                    user_id=user["id"],
                    session_id=session_id,
                    request_id=body.get("request_id"),
                    revision=body.get("revision"),
                    draft_hash=body.get("draft_hash"),
                    session_version=body.get("session_version"),
                    current_store=store,
                    current_offer=offer,
                )
                planned = create_group_buy_director_service().create_plan(
                    user_id=user["id"],
                    request_id=(
                        f"director-create-{session_id}-"
                        f"e{confirmed['handoff'].get('confirmation_epoch', 1)}-"
                        f"r{confirmed['handoff'].get('script_revision')}"
                    ),
                    handoff=confirmed["handoff"],
                )
                with LOCK:
                    director_record = _group_buy_director_record(
                        user["id"],
                        session_id,
                        planned["director_plan"]["id"],
                    )
                    live_session_record = next(
                        (
                            item for item in DB.get(
                                "group_buy_cocreate_sessions", []
                            )
                            if item.get("id") == session_id
                            and item.get("user_id") == user["id"]
                        ),
                        None,
                    )
                    if live_session_record:
                        _carry_reopened_selection_to_director(
                            user, live_session_record, director_record,
                        )
                        save_db(DB)
                live = service.get_session(
                    user_id=user["id"], session_id=session_id
                )
                response = public_group_buy_cocreate_response(live, self)
                response["idempotent_replay"] = bool(
                    confirmed.get("idempotent_replay")
                    or planned.get("idempotent_replay")
                )
            except (GroupBuyCocreateError, GroupBuyDirectorError) as exc:
                return self.send_json(exc.as_dict(), exc.status)
            return self.send_json(response, 202)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)/director-plan/replan",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可调整团购 AI 导演方案", 403)
            session_id = int(match.group(1))
            try:
                cocreate = create_group_buy_cocreate_service()
                aggregate = cocreate.get_session(
                    user_id=user["id"], session_id=session_id
                )
                if aggregate["session"].get("state") not in {
                    "handoff_ready", "handed_off",
                }:
                    raise GroupBuyDirectorError(
                        "confirmed_handoff_required",
                        "请先确认脚本再调整 AI 导演方案",
                        status=400,
                    )
                record = _group_buy_director_record(
                    user["id"], session_id, body.get("plan_id")
                )
                result = create_group_buy_director_service().replan_plan(
                    user_id=user["id"],
                    plan_id=record["id"],
                    request_id=body.get("request_id"),
                    expected_version=body.get("expected_version"),
                    expected_plan_hash=body.get("expected_plan_hash"),
                    instruction=body.get("instruction"),
                )
                live = cocreate.get_session(
                    user_id=user["id"], session_id=session_id
                )
                snapshot = public_group_buy_cocreate_response(live, self)
                return self.send_json({
                    **result,
                    **snapshot,
                    # Keep the nested snapshot for older API consumers while
                    # exposing it at the response root for the current client.
                    "snapshot": snapshot,
                })
            except (GroupBuyCocreateError, GroupBuyDirectorError) as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)/production/reopen",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可返回修改团购脚本", 403)
            session_id = int(match.group(1))
            try:
                with LOCK:
                    if _existing_group_buy_cocreate_run(
                        user["id"], session_id
                    ):
                        raise GroupBuyCocreateError(
                            "creation_run_already_created",
                            "成片任务已经创建，不能返回修改这版脚本",
                        )
                    cocreate = create_group_buy_cocreate_service(
                        persist=False
                    )
                    aggregate = cocreate.get_session(
                        user_id=user["id"], session_id=session_id
                    )
                    if aggregate["session"].get("state") == "active":
                        replayed = cocreate.reopen_for_editing(
                            user_id=user["id"],
                            session_id=session_id,
                            request_id=body.get("request_id"),
                            session_version=body.get("session_version"),
                        )
                        return self.send_json({
                            **public_group_buy_cocreate_response(
                                replayed, self
                            ),
                            "retained_material_selection": replayed.get(
                                "retained_material_selection"
                            ),
                            "selection_reset_reason": replayed.get(
                                "selection_reset_reason"
                            ),
                            "idempotent_replay": replayed.get(
                                "idempotent_replay", False
                            ),
                        })
                    director_record = max(
                        (
                            item for item in DB.get(
                                "group_buy_director_plans", []
                            )
                            if int(item.get("session_id") or 0) == session_id
                            and int(item.get("user_id") or 0) == user["id"]
                            and item.get("status") != "superseded"
                        ),
                        key=lambda item: int(item.get("id") or 0),
                        default=None,
                    )
                    retained_selection = None
                    reset_reason = None
                    if director_record:
                        retained_selection = (
                            (director_record.get("production_preparation") or {})
                            .get("selection_input")
                        )
                        if isinstance(retained_selection, dict):
                            (
                                retained_selection,
                                reset_reason,
                            ) = _sanitize_reopened_material_selection(
                                user, director_record, retained_selection,
                            )
                    session_record = next(
                        item for item in DB.get(
                            "group_buy_cocreate_sessions", []
                        )
                        if item.get("id") == session_id
                        and item.get("user_id") == user["id"]
                    )
                    session_before = json.loads(json.dumps(
                        session_record, ensure_ascii=False,
                    ))
                    director_before = (
                        json.loads(json.dumps(
                            director_record, ensure_ascii=False,
                        )) if director_record else None
                    )
                    reopened = cocreate.reopen_for_editing(
                        user_id=user["id"],
                        session_id=session_id,
                        request_id=body.get("request_id"),
                        session_version=body.get("session_version"),
                        retained_material_selection=retained_selection,
                        selection_reset_reason=reset_reason,
                    )
                    if director_record:
                        director_record["status"] = "superseded"
                        director_record["superseded_at"] = now()
                        director_record["superseded_reason"] = (
                            "script_reopened_for_editing"
                        )
                        director_record["updated_at"] = now()
                    try:
                        save_db(DB)
                    except Exception as exc:
                        session_record.clear()
                        session_record.update(session_before)
                        if director_record and director_before:
                            director_record.clear()
                            director_record.update(director_before)
                        raise GroupBuyCocreateError(
                            "reopen_persistence_failed",
                            "返回修改脚本失败，请重试",
                            status=500,
                        ) from exc
                    live = cocreate.get_session(
                        user_id=user["id"], session_id=session_id
                    )
                    response = public_group_buy_cocreate_response(live, self)
                    response.update({
                        "retained_material_selection": reopened.get(
                            "retained_material_selection"
                        ),
                        "selection_reset_reason": reopened.get(
                            "selection_reset_reason"
                        ),
                        "idempotent_replay": reopened.get(
                            "idempotent_replay", False
                        ),
                    })
                return self.send_json(response)
            except (GroupBuyCocreateError, GroupBuyDirectorError) as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)/production/arrange",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可安排团购视频素材", 403)
            session_id = int(match.group(1))
            try:
                cocreate = create_group_buy_cocreate_service()
                aggregate = cocreate.get_session(
                    user_id=user["id"], session_id=session_id
                )
                if not isinstance(aggregate.get("handoff"), dict):
                    raise GroupBuyCocreateError(
                        "confirmed_handoff_required",
                        "请先确认脚本再安排制作素材",
                        status=400,
                    )
                record = _group_buy_director_record(
                    user["id"], session_id, body.get("plan_id")
                )
                result = _arrange_group_buy_production(
                    user, record, body,
                )
                return self.send_json(result)
            except (GroupBuyCocreateError, GroupBuyDirectorError) as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)/production/quote",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可确认团购视频素材", 403)
            session_id = int(match.group(1))
            try:
                with LOCK:
                    cocreate = create_group_buy_cocreate_service()
                    aggregate = cocreate.get_session(
                        user_id=user["id"], session_id=session_id
                    )
                    if not isinstance(aggregate.get("handoff"), dict):
                        raise GroupBuyCocreateError(
                            "confirmed_handoff_required",
                            "请先确认脚本再选择制作素材",
                            status=400,
                        )
                    record = _group_buy_director_record(
                        user["id"], session_id, body.get("plan_id")
                    )
                    if record.get("status") != "draft":
                        raise GroupBuyCocreateError(
                            "director_plan_state_conflict",
                            "当前导演方案不能重新选择素材",
                        )
                    result = _quote_group_buy_production(
                        user, record, body,
                    )
                return self.send_json(result)
            except (GroupBuyCocreateError, GroupBuyDirectorError) as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)/director-plan/confirm",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可确认团购 AI 导演方案", 403)
            session_id = int(match.group(1))
            run = None
            replay = False
            try:
                raw_ceiling = body.get("max_video_coin_cost")
                if isinstance(raw_ceiling, bool):
                    raise ValueError("invalid boolean ceiling")
                max_video_coin_cost = int(raw_ceiling)
                if max_video_coin_cost < 0:
                    raise ValueError("negative ceiling")
            except (TypeError, ValueError):
                return self.send_json({
                    "error_code": "director_cost_authorization_required",
                    "error": "请确认本次视频制作费用",
                }, 400)
            try:
                with LOCK:
                    cocreate = create_group_buy_cocreate_service()
                    aggregate = cocreate.get_session(
                        user_id=user["id"], session_id=session_id
                    )
                    handoff = aggregate.get("handoff")
                    if not isinstance(handoff, dict):
                        raise GroupBuyDirectorError(
                            "confirmed_handoff_required",
                            "请先确认脚本再确认 AI 导演方案",
                            status=400,
                        )
                    record = _group_buy_director_record(
                        user["id"], session_id, body.get("plan_id")
                    )
                    estimated_cost = int(
                        (record.get("execution_plan") or {}).get(
                            "estimated_coin_cost"
                        ) or 0
                    )
                    if max_video_coin_cost < estimated_cost:
                        raise GroupBuyDirectorError(
                            "director_cost_not_authorized",
                            f"请确认本次最多使用 {estimated_cost} {BILLING_NAME}",
                            details={
                                "estimated_coin_cost": estimated_cost,
                                "authorized_coin_cost": max_video_coin_cost,
                            },
                        )
                    existing_run = _existing_group_buy_cocreate_run(
                        user["id"], session_id
                    )
                    if existing_run:
                        frozen_material = (
                            existing_run.get("group_buy_material_snapshot")
                            or {}
                        )
                        if (
                            int(existing_run.get(
                                "group_buy_director_plan_id"
                            ) or 0) != int(record.get("id") or 0)
                            or existing_run.get(
                                "group_buy_director_plan_hash"
                            ) != (record.get("execution_plan") or {}).get(
                                "plan_hash"
                            )
                            or str(body.get("quote_hash") or "").strip()
                            != str(frozen_material.get("quote_hash") or "")
                        ):
                            raise GroupBuyDirectorError(
                                "creation_run_already_created",
                                "这次共创已经按另一份素材或方案创建成片任务",
                                details={
                                    "creation_run_id": existing_run.get("id"),
                                },
                            )
                        # A completed atomic confirm is replayed from the
                        # frozen run.  Live assets may have changed since then,
                        # but they must not invalidate or mutate that run.
                        confirmed_plan = (
                            create_group_buy_director_service(
                                persist=False
                            ).get_plan(
                                user_id=user["id"], plan_id=record["id"]
                            )
                        )
                        run = existing_run
                        replay = True
                    else:
                        current_balance = int(user.get("coin_balance") or 0)
                        if current_balance < estimated_cost:
                            raise GroupBuyDirectorError(
                                "insufficient_balance",
                                f"{BILLING_NAME}余额不足，请先充值",
                                details={
                                    "required_coin_cost": estimated_cost,
                                    "current_balance": current_balance,
                                },
                            )
                        material_preparation = (
                            _validated_group_buy_production_quote(
                                user, record, body,
                            )
                        )
                        blocking_run = active_creation_run_for(
                            DB, user["id"]
                        )
                        if blocking_run:
                            raise GroupBuyDirectorError(
                                "creation_run_active",
                                "已有一项成片任务正在处理，请先查看或完成该任务",
                                details=_creation_run_active_details(
                                    blocking_run
                                ),
                            )

                        # The enclosing transaction is persisted by the
                        # co-create handoff after the run is appended, so the
                        # plan cannot be durably confirmed without its run.
                        director_service = (
                            create_group_buy_director_service(persist=False)
                        )
                        plan_before = json.loads(json.dumps(
                            record, ensure_ascii=False,
                        ))
                        was_confirmed = record.get("status") == "confirmed"
                        try:
                            confirmed_plan = director_service.confirm_plan(
                                user_id=user["id"],
                                plan_id=record["id"],
                                request_id=body.get("request_id"),
                                expected_version=body.get(
                                    "expected_version"
                                ),
                                expected_plan_hash=body.get(
                                    "expected_plan_hash"
                                ),
                            )
                            run, replay = _create_group_buy_cocreate_run(
                                user,
                                handoff,
                                cocreate,
                                confirmed_plan["director_plan"],
                                max_video_coin_cost=max_video_coin_cost,
                                material_preparation=material_preparation,
                            )
                        except Exception:
                            if (
                                not was_confirmed
                                and not _existing_group_buy_cocreate_run(
                                    user["id"], session_id
                                )
                            ):
                                record.clear()
                                record.update(plan_before)
                                try:
                                    save_db(DB)
                                except Exception:
                                    pass
                            raise

                    live = cocreate.get_session(
                        user_id=user["id"], session_id=session_id
                    )
                    snapshot = public_group_buy_cocreate_response(live, self)
                    response = {
                        **confirmed_plan,
                        **snapshot,
                        # Keep the nested snapshot for older API consumers while
                        # exposing it at the response root for the current client.
                        "snapshot": snapshot,
                        "idempotent_replay": bool(
                            confirmed_plan.get("idempotent_replay") or replay
                        ),
                    }
            except (GroupBuyCocreateError, GroupBuyDirectorError) as exc:
                return self.send_json(exc.as_dict(), exc.status)
            try:
                if run and run.get("status") == "created":
                    start_creation_run(
                        run["id"],
                        advance=process_creation_run,
                        runtime_scope_key=RUNTIME_SCOPE_TOKEN,
                    )
            except Exception:
                # The persisted run is recoverable at startup and by retry.
                pass
            return self.send_json(response, 202)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)/cancel", path
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可取消团购共创会话", 403)
            service = create_group_buy_cocreate_service()
            try:
                session_version = body.get("session_version")
                if session_version in (None, ""):
                    raise GroupBuyCocreateError(
                        "version_required",
                        "请携带当前会话版本",
                        status=400,
                    )
                result = service.cancel_session(
                    user_id=user["id"],
                    session_id=int(match.group(1)),
                    request_id=body.get("request_id"),
                    session_version=session_version,
                )
                return self.send_json(
                    public_group_buy_cocreate_response(result, self)
                )
            except GroupBuyCocreateError as exc:
                return self.send_json(exc.as_dict(), exc.status)
        if path == "/api/voice-assets":
            if user["role"] != "merchant":
                return self.fail("仅商家可上传自己的声音素材", 403)
            active = store_for(user["id"])
            raw_store_id = body.get("store_id", (active or {}).get("id"))
            storage = None
            item = None
            try:
                storage = create_voice_asset_storage()
                # Upload before taking the global JSON database lock. The
                # temporary library lets the final ID be allocated atomically
                # only after private TOS has confirmed the object.
                temporary_db = {
                    "stores": DB.get("stores", []),
                    "voice_assets": [],
                }
                item = VoiceAssetService(
                    temporary_db,
                    storage=storage,
                ).upload_voice_asset(
                    user_id=user["id"],
                    store_id=raw_store_id,
                    name=body.get("name"),
                    audio_data=body.get("audio_data", body.get("data_url")),
                    consent_confirmed=body.get("consent_confirmed") is True,
                )
            except VoiceAssetError as exc:
                if getattr(exc, "cleanup_key", None):
                    remember_voice_asset_cleanup(
                        exc.cleanup_key,
                        user_id=user["id"],
                        store_id=raw_store_id,
                        reason=str(exc),
                    )
                return self.fail(str(exc), 503 if "TOS" in str(exc) or "上传失败" in str(exc) else 400)

            duplicate = None
            save_error = None
            ownership_error = None
            normalized_store_id = int(item["store_id"])
            with LOCK:
                live_store = next(
                    (
                        record for record in DB.get("stores", [])
                        if record.get("id") == normalized_store_id
                        and record.get("user_id") == user["id"]
                    ),
                    None,
                )
                if not live_store:
                    ownership_error = "声音上传期间门店已被删除或变更，本次不会保存"
                else:
                    duplicate = next(
                        (
                            record for record in DB.get("voice_assets", [])
                            if record.get("user_id") == user["id"]
                            and record.get("store_id") == normalized_store_id
                            and record.get("fingerprint") == item.get("fingerprint")
                            and record.get("purpose") == "voice_style"
                            and record.get("status", "active") == "active"
                        ),
                        None,
                    )
                if live_store and not duplicate:
                    item["id"] = next_id(DB["voice_assets"])
                    DB["voice_assets"].append(item)
                    try:
                        save_db(DB)
                    except Exception as exc:
                        DB["voice_assets"].remove(item)
                        save_error = exc
            if duplicate or save_error or ownership_error:
                try:
                    storage.delete_object(item["storage_key"])
                except Exception as cleanup_error:
                    remember_voice_asset_cleanup(
                        item["storage_key"],
                        user_id=user["id"],
                        store_id=normalized_store_id,
                        reason=str(cleanup_error),
                    )
            if ownership_error:
                return self.fail(ownership_error, 409)
            if save_error:
                return self.fail(
                    f"声音素材记录保存失败：{str(save_error)[:120]}",
                    500,
                )
            if duplicate:
                response = public_voice_asset(duplicate)
                response["reused_existing"] = True
                return self.send_json(response)
            return self.send_json(public_voice_asset(item), 201)
        if path == "/api/group-buy/organize":
            if user["role"] != "merchant":
                return self.fail("仅商家可整理团购引流资料", 403)
            owned_stores = [
                item for item in DB.get("stores", [])
                if item.get("user_id") == user["id"]
            ]
            owned_store_ids = {item.get("id") for item in owned_stores}
            owned_offers = [
                item for item in DB.get("store_offers", [])
                if item.get("store_id") in owned_store_ids
            ]
            store_input = body.get("store_input", body.get("store"))
            offer_input = body.get("offer_input", body.get("offer"))
            if store_input is None and body.get("store_id") not in (None, ""):
                store_input = {"id": body.get("store_id")}
            if offer_input is None and body.get("offer_id") not in (None, ""):
                offer_input = {"id": body.get("offer_id")}
            organizer = None
            if text_llm_config().get("api_key") and any(
                isinstance(value, str) and value.strip()
                for value in (store_input, offer_input)
            ):
                organizer = lambda payload: organize_group_buy_inputs_with_ai(
                    payload,
                    chat_json=text_chat_json,
                )
            try:
                recognition = recognize_group_buy_workspace(
                    user["id"],
                    store_input,
                    offer_input,
                    stores=owned_stores,
                    offers=owned_offers,
                    organizer=organizer,
                )
            except GroupBuyWorkspaceError as exc:
                # AI classification is an enhancement, not a write boundary.
                # If it is unavailable or rejects its own response, the same
                # request still receives the deterministic, editable proposal.
                if organizer and exc.code in {
                    "organizer_failed",
                    "organizer_invalid_response",
                }:
                    try:
                        recognition = recognize_group_buy_workspace(
                            user["id"],
                            store_input,
                            offer_input,
                            stores=owned_stores,
                            offers=owned_offers,
                        )
                        recognition["organization_warning"] = (
                            "AI 暂未完成整理，已按原文形成安全资料卡，可继续修改并确认"
                        )
                    except GroupBuyWorkspaceError as fallback_exc:
                        return self.send_json(fallback_exc.as_dict(), 409)
                else:
                    return self.send_json(exc.as_dict(), 409)
            return self.send_json({"recognition": recognition})
        if path == "/api/group-buy/confirm":
            if user["role"] != "merchant":
                return self.fail("仅商家可确认团购引流资料", 403)
            try:
                confirmation = confirm_group_buy_workspace(
                    body.get("recognition"),
                    user_id=user["id"],
                    stores=DB.get("stores", []),
                    offers=DB.get("store_offers", []),
                    acknowledge_possible_duplicates=(
                        body.get("acknowledge_possible_duplicates") is True
                    ),
                    persist=lambda plan: persist_group_buy_confirmation_plan(
                        user,
                        plan,
                    ),
                )
            except GroupBuyWorkspaceError as exc:
                return self.send_json(exc.as_dict(), 409)
            except Exception:
                return self.fail("门店与团购资料保存失败，请稍后重试", 500)
            return self.send_json({
                "confirmation": confirmation,
                "store": confirmation["store"],
                "offer": confirmation["offer"],
                "preset_context": confirmation["preset_context"],
            })
        if path == "/api/group-buy/preset/validate":
            if user["role"] != "merchant":
                return self.fail("仅商家可准备团购引流模板", 403)
            try:
                store_id = int(body.get("store_id") or 0)
                offer_id = int(body.get("offer_id") or 0)
            except (TypeError, ValueError):
                return self.fail("门店或团购项目编号无效")
            store = next(
                (
                    item for item in DB.get("stores", [])
                    if item.get("id") == store_id
                    and item.get("user_id") == user["id"]
                ),
                None,
            )
            offer = next(
                (
                    item for item in DB.get("store_offers", [])
                    if item.get("id") == offer_id
                    and store
                    and item.get("store_id") == store["id"]
                    and item.get("status", "active") == "active"
                ),
                None,
            )
            if not store or not offer:
                return self.fail("门店或团购项目不存在或已失效", 404)
            try:
                create_voice_asset_service().select_voice_asset(
                    user_id=user["id"],
                    store_id=store["id"],
                    voice_asset_id=body.get("voice_asset_id"),
                )
                resolve_group_buy_quick_presenter_selection(
                    store,
                    body.get("person_asset_id"),
                )
                preset_context = build_massage_quick_template_preset_context(
                    store,
                    offer,
                    user_id=user["id"],
                    assets=[
                        item for item in DB.get("assets", [])
                        if item.get("store_id") == store["id"]
                    ],
                    voice_assets=DB.get("voice_assets", []),
                    person_asset_id=body.get("person_asset_id"),
                    service_room_asset_id=body.get(
                        "service_room_asset_id",
                        body.get("room_asset_id"),
                    ),
                    voice_asset_id=body.get("voice_asset_id"),
                )
            except VoiceAssetError as exc:
                return self.fail(str(exc), 409)
            except GroupBuyWorkspaceError as exc:
                return self.send_json(exc.as_dict(), 409)
            return self.send_json({
                "ready": True,
                "preset_context": preset_context,
            })
        if path == "/api/store-information/organize":
            if user["role"] != "merchant":
                return self.fail("仅商家可整理门店资料", 403)
            raw_store_id = body.get("store_id")
            if raw_store_id not in (None, ""):
                try:
                    requested_store_id = int(raw_store_id)
                except (TypeError, ValueError):
                    return self.fail("门店编号无效")
                if not next(
                    (
                        item for item in DB.get("stores", [])
                        if item.get("id") == requested_store_id
                        and item.get("user_id") == user["id"]
                    ),
                    None,
                ):
                    return self.fail("门店不存在", 404)
            try:
                result = organize_store_information(body.get("text", ""))
            except ValueError as exc:
                return self.fail(str(exc))
            return self.send_json(result)
        if path == "/api/script-imports/analyze":
            if user["role"] != "merchant":
                return self.fail("仅商家可识别脚本整包", 403)
            request_id = str(body.get("request_id") or "").strip()
            if request_id and not re.fullmatch(
                r"[A-Za-z0-9_-]{8,96}", request_id,
            ):
                return self.fail("request_id 格式无效")
            if request_id:
                replay = next(
                    (
                        item for item in DB.get("script_import_batches", [])
                        if item.get("user_id") == user["id"]
                        and item.get("request_id") == request_id
                    ),
                    None,
                )
                if replay:
                    return self.send_json({
                        "batch": public_script_import_batch(replay),
                        "idempotent_replay": True,
                    })
            source_text = body.get("text", body.get("source_text", ""))
            existing_stores = [
                item for item in DB.get("stores", [])
                if item.get("user_id") == user["id"]
            ]
            try:
                analysis = analyze_script_packet(
                    source_text,
                    existing_stores=existing_stores,
                )
            except ValueError as exc:
                return self.fail(str(exc))
            created_at = now()
            batch = {
                "id": None,
                "schema_version": 1,
                "request_id": request_id or None,
                "user_id": user["id"],
                "status": "review",
                "source_text": analysis["source_text"],
                "store_groups": analysis["store_groups"],
                "warnings": analysis["warnings"],
                "unclassified": analysis["unclassified"],
                "selected_script_ids": [],
                "items": [],
                "required_action": {
                    "type": "confirm_information",
                    "message": "请确认门店、项目、脚本和素材信息",
                },
                "created_at": created_at,
                "updated_at": created_at,
                "finished_at": None,
            }
            with LOCK:
                if request_id:
                    replay = next(
                        (
                            item for item in DB.get(
                                "script_import_batches", [],
                            )
                            if item.get("user_id") == user["id"]
                            and item.get("request_id") == request_id
                        ),
                        None,
                    )
                    if replay:
                        return self.send_json({
                            "batch": public_script_import_batch(replay),
                            "idempotent_replay": True,
                        })
                batch["id"] = next_id(DB["script_import_batches"])
                DB["script_import_batches"].append(batch)
                try:
                    save_db(DB)
                except Exception:
                    DB["script_import_batches"].remove(batch)
                    return self.fail("脚本识别结果保存失败，请稍后重试", 500)
            return self.send_json({
                "batch": public_script_import_batch(batch),
            }, 201)
        match = re.fullmatch(r"/api/script-imports/(\d+)/reopen", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可重新确认脚本", 403)
            original = next(
                (
                    item for item in DB.get("script_import_batches", [])
                    if item.get("id") == int(match.group(1))
                    and item.get("user_id") == user["id"]
                ),
                None,
            )
            if not original:
                return self.fail("脚本任务不存在", 404)
            sync_script_import_batch(original, user)
            if original.get("status") not in {
                "success", "completed_with_errors", "failed", "cancelled",
            }:
                return self.fail("这批脚本还在处理中，不能返回修改", 409)
            reopened_groups = json.loads(json.dumps(
                original.get("store_groups") or [], ensure_ascii=False,
            ))
            # Returning to review must never silently confirm an old asset.
            # Keep saved photos in the store library, but require the merchant
            # to explicitly choose the real scene for this new generation.
            for group in reopened_groups:
                for script in group.get("scripts") or []:
                    script["reference_person_asset_id"] = None
                    script["reference_store_asset_id"] = None
                    script["uploaded_reference_images"] = []
                    script["uploaded_reference_audio"] = None
                    script["visual_reference_plan"] = (
                        build_visual_reference_plan(script)
                    )
            try:
                reopened_groups = normalize_reviewed_store_groups(
                    reopened_groups,
                )
            except ValueError as exc:
                return self.fail(str(exc), 409)
            created_at = now()
            reopened = {
                "id": None,
                "schema_version": 2,
                "request_id": f"reopen-{original['id']}-{secrets.token_hex(6)}",
                "reopened_from_batch_id": original["id"],
                "user_id": user["id"],
                "status": "review",
                "source_text": original.get("source_text") or "",
                "store_groups": reopened_groups,
                "warnings": [
                    "旧任务素材已解除选择；请重新选择一张无人物门店场景图"
                ],
                "unclassified": list(original.get("unclassified") or []),
                "selected_script_ids": [],
                "items": [],
                "required_action": {
                    "type": "confirm_information",
                    "message": "请重新确认脚本和真实场景图",
                },
                "created_at": created_at,
                "updated_at": created_at,
                "finished_at": None,
            }
            with LOCK:
                reopened["id"] = next_id(DB["script_import_batches"])
                DB["script_import_batches"].append(reopened)
                try:
                    save_db(DB)
                except Exception:
                    DB["script_import_batches"].remove(reopened)
                    return self.fail("重新确认任务保存失败，请稍后重试", 500)
            return self.send_json({
                "batch": public_script_import_batch(reopened),
            }, 201)
        match = re.fullmatch(
            r"/api/script-imports/(\d+)/reference-images/generate",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可生成脚本参考画面", 403)
            with LOCK:
                batch = next(
                    (
                        item for item in DB.get("script_import_batches", [])
                        if item.get("id") == int(match.group(1))
                        and item.get("user_id") == user["id"]
                    ),
                    None,
                )
                if not batch:
                    return self.fail("脚本任务不存在", 404)
                if batch.get("status") != "review":
                    return self.fail("这批脚本已经开始生成，不能再补参考画面", 409)
            try:
                response = generate_script_reference_image(batch, user, body)
            except ScriptImportReviewError as exc:
                return self.fail(str(exc), 409)
            except ScriptReferenceImageError as exc:
                return self.fail(str(exc), 502)
            except ValueError as exc:
                return self.fail(str(exc))
            except OSError:
                return self.fail("AI 参考画面保存失败，请稍后重试", 500)
            return self.send_json(response, 201)
        match = re.fullmatch(r"/api/script-imports/(\d+)/preview", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可预览脚本执行稿", 403)
            batch = next(
                (
                    item for item in DB.get("script_import_batches", [])
                    if item.get("id") == int(match.group(1))
                    and item.get("user_id") == user["id"]
                ),
                None,
            )
            if not batch:
                return self.fail("脚本任务不存在", 404)
            if batch.get("status") != "review":
                return self.fail("这批脚本已经开始生成，不能再改执行稿", 409)
            try:
                reviewed_groups = normalize_reviewed_store_groups(
                    body.get("store_groups"),
                )
                script_id = str(body.get("script_id") or "").strip()
                selected_review = next(
                    (
                        (group, script)
                        for group in reviewed_groups
                        for script in group.get("scripts") or []
                        if script.get("temp_id") == script_id
                    ),
                    None,
                )
                has_generated_story_frame = False
                if selected_review:
                    _validate_script_reference_inputs(
                        batch,
                        user,
                        selected_review[0],
                        selected_review[1],
                        check_required=False,
                    )
                selected_ids, selected_scripts = validate_selected_scripts(
                    reviewed_groups,
                    [script_id],
                )
                group, script = selected_scripts[selected_ids[0]]
                has_generated_story_frame = (
                    _validate_script_reference_inputs(
                        batch,
                        user,
                        group,
                        script,
                    )
                )
                candidate, offer_draft, selected_offer_temp_id = (
                    _build_script_import_review_candidate(
                        user,
                        group,
                        script,
                        has_generated_story_frame=(
                            has_generated_story_frame
                        ),
                    )
                )
                script_json = candidate.get("script_json") or {}
                try:
                    execution_preflight = preflight_local_life_script(
                        script_json,
                    )
                except (TypeError, ValueError) as exc:
                    raise ScriptImportReviewError(
                        "15秒执行稿无法生成，请先调整口播台词",
                        details=[{
                            "script_id": script_id,
                            "title": script.get("title") or "未命名脚本",
                            "missing_fields": [
                                "口播台词（15秒内无法自动拆镜）"
                            ],
                            "reason": str(exc)[:300],
                        }],
                    ) from exc
                return self.send_json({
                    "preview": {
                        "script_id": script_id,
                        "title": candidate.get("title"),
                        "declared_duration_seconds": candidate.get(
                            "declared_duration_seconds"
                        ),
                        "execution_duration_seconds": 15,
                        "style_direction": candidate.get("style_direction"),
                        "adaptation_note": candidate.get("adaptation_note"),
                        "dialogue_segments": script_json.get(
                            "dialogue_segments"
                        ) or [],
                        "visual_beats": script_json.get("visual_beats") or [],
                        "execution_preflight": execution_preflight,
                        "offer": ({
                            "temp_id": selected_offer_temp_id,
                            "name": offer_draft.get("name"),
                            "price": offer_draft.get("price"),
                            "total_duration": offer_draft.get(
                                "total_duration"
                            ),
                        } if offer_draft else None),
                    },
                })
            except ScriptImportReviewError as exc:
                return self.send_json({
                    "error": str(exc),
                    "missing_scripts": exc.details,
                }, 409)
            except ValueError as exc:
                return self.fail(str(exc))
        match = re.fullmatch(r"/api/script-imports/(\d+)/start", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可启动脚本成片", 403)
            batch = next(
                (
                    item for item in DB.get("script_import_batches", [])
                    if item.get("id") == int(match.group(1))
                    and item.get("user_id") == user["id"]
                ),
                None,
            )
            if not batch:
                return self.fail("脚本任务不存在", 404)
            if batch.get("status") == "preparing":
                return self.send_json({
                    "error": "这批脚本正在确认并准备成片，请不要重复提交",
                }, 409)
            if batch.get("status") != "review":
                sync_script_import_batch(batch, user)
                return self.send_json({
                    "batch": public_script_import_batch(batch),
                    "idempotent_replay": True,
                })
            try:
                reviewed_groups = normalize_reviewed_store_groups(
                    body.get("store_groups"),
                )
                shared_audio_value = body.get("shared_reference_audio")
                shared_reference_audio = (
                    normalize_uploaded_reference_audio_draft(
                        shared_audio_value,
                    )
                )
                if shared_audio_value and not shared_reference_audio:
                    raise ValueError("统一参考音频格式无效，请重新上传")
                requested_script_ids = {
                    str(item or "").strip()
                    for item in (
                        body.get("selected_script_ids")
                        if isinstance(body.get("selected_script_ids"), list)
                        else []
                    )
                    if str(item or "").strip()
                }
                for selected_group in reviewed_groups:
                    for selected_script in selected_group.get("scripts") or []:
                        if selected_script.get("temp_id") in requested_script_ids:
                            _validate_script_reference_inputs(
                                batch,
                                user,
                                selected_group,
                                selected_script,
                                check_required=False,
                            )
                selected_ids, selected_scripts = validate_selected_scripts(
                    reviewed_groups,
                    body.get("selected_script_ids"),
                    shared_reference_audio=shared_reference_audio,
                )
                estimated_total_coin_cost = (
                    len(selected_ids) * video_coin_cost_for_duration(15)
                )
                if int(user.get("coin_balance") or 0) < estimated_total_coin_cost:
                    return self.send_json({
                        "error": (
                            f"本批 {len(selected_ids)} 条视频预计需要 "
                            f"{estimated_total_coin_cost} {BILLING_NAME}，"
                            f"当前余额为 {int(user.get('coin_balance') or 0)}"
                        ),
                        "error_code": "insufficient_batch_balance",
                        "required_coin_cost": estimated_total_coin_cost,
                        "current_balance": int(user.get("coin_balance") or 0),
                    }, 409)
                generated_story_frames = {}
                for script_id in selected_ids:
                    selected_group, selected_script = selected_scripts[
                        script_id
                    ]
                    generated_story_frames[script_id] = (
                        _validate_script_reference_inputs(
                            batch,
                            user,
                            selected_group,
                            selected_script,
                        )
                    )
                if shared_reference_audio:
                    for script_id in selected_ids:
                        _, selected_script = selected_scripts[script_id]
                        if not selected_script.get("uploaded_reference_audio"):
                            selected_script["uploaded_reference_audio"] = dict(
                                shared_reference_audio,
                            )
                for script_id in selected_ids:
                    selected_group, selected_script = selected_scripts[
                        script_id
                    ]
                    try:
                        candidate, _, _ = (
                            _build_script_import_review_candidate(
                                user,
                                selected_group,
                                selected_script,
                                has_generated_story_frame=(
                                    generated_story_frames.get(script_id)
                                    is True
                                ),
                            )
                        )
                        preflight_local_life_script(
                            candidate.get("script_json") or {},
                        )
                    except (TypeError, ValueError) as exc:
                        raise ScriptImportReviewError(
                            "确认生成前检查未通过，请先调整脚本",
                            details=[{
                                "script_id": script_id,
                                "title": (
                                    selected_script.get("title")
                                    or "未命名脚本"
                                ),
                                "missing_fields": [
                                    "口播台词（15秒内无法自动拆镜）"
                                ],
                                "reason": str(exc)[:300],
                            }],
                        ) from exc
                with LOCK:
                    if batch.get("status") != "review":
                        raise ScriptImportReviewError(
                            "这批脚本已经开始处理，请刷新后查看进度"
                        )
                    batch.update({
                        "status": "preparing",
                        "required_action": {
                            "type": "preparing",
                            "message": "正在保存确认信息并准备成片",
                        },
                        "updated_at": now(),
                    })
                    save_db(DB)
            except ScriptImportReviewError as exc:
                return self.send_json({
                    "error": str(exc),
                    "missing_scripts": exc.details,
                }, 409)
            except ValueError as exc:
                return self.fail(str(exc))
            except Exception:
                with LOCK:
                    if batch.get("status") == "preparing":
                        batch.update({
                            "status": "review",
                            "required_action": {
                                "type": "confirm_information",
                                "message": "确认信息保存失败，请重试",
                            },
                            "updated_at": now(),
                        })
                return self.fail("确认信息保存失败，请稍后重试", 500)
            try:
                prepare_script_import_batch(
                    batch,
                    user,
                    reviewed_groups,
                    selected_ids,
                    selected_scripts,
                    shared_reference_audio=shared_reference_audio,
                )
            except ScriptImportReviewError as exc:
                with LOCK:
                    if batch.get("status") == "preparing":
                        batch.update({
                            "status": "review",
                            "required_action": {
                                "type": "confirm_information",
                                "message": "请补充缺失信息后重新确认",
                            },
                            "updated_at": now(),
                        })
                        save_db(DB)
                return self.send_json({
                    "error": str(exc),
                    "missing_scripts": exc.details,
                }, 409)
            except CreationRunStageError as exc:
                with LOCK:
                    if batch.get("status") == "preparing":
                        batch.update({
                            "status": "review",
                            "required_action": {
                                "type": "confirm_information",
                                "message": "准备成片失败，请检查信息后重试",
                            },
                            "updated_at": now(),
                        })
                        save_db(DB)
                return self.fail(str(exc), exc.status)
            except ValueError as exc:
                with LOCK:
                    if batch.get("status") == "preparing":
                        batch.update({
                            "status": "review",
                            "required_action": {
                                "type": "confirm_information",
                                "message": "准备成片失败，请检查信息后重试",
                            },
                            "updated_at": now(),
                        })
                        save_db(DB)
                return self.fail(str(exc))
            except Exception:
                with LOCK:
                    if batch.get("status") == "preparing":
                        batch.update({
                            "status": "review",
                            "required_action": {
                                "type": "confirm_information",
                                "message": "准备成片失败，请重试",
                            },
                            "updated_at": now(),
                        })
                        save_db(DB)
                return self.fail("准备成片失败，请稍后重试", 500)
            sync_script_import_batch(batch, user)
            return self.send_json({
                "batch": public_script_import_batch(batch),
            }, 202)
        if path == "/api/creative-reference/analyze":
            if user["role"] != "merchant":
                return self.fail("仅商家可分析创意参考", 403)
            store = store_for(user["id"])
            if not store:
                return self.fail("请先保存门店资料", 409)
            try:
                offer_id = int(body.get("offer_id") or 0)
            except (TypeError, ValueError):
                return self.fail("团购项目编号无效")
            offer = None
            if offer_id:
                offer = next(
                    (
                        item for item in DB.get("store_offers", [])
                        if item.get("id") == offer_id
                        and item.get("store_id") == store["id"]
                        and item.get("status", "active") == "active"
                    ),
                    None,
                )
                if not offer:
                    return self.fail("团购项目不存在或已停用", 404)
            try:
                result = analyze_creative_reference(
                    body.get("text"),
                    store=store,
                    offer=offer,
                )
            except CreativeReferenceError as exc:
                return self.fail(str(exc), exc.status)
            return self.send_json({"analysis": result})
        if path == "/api/creation-runs":
            if user["role"] != "merchant":
                return self.fail("仅商家可创建一键成片任务", 403)
            request_id = str(body.get("request_id") or "").strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]{8,96}", request_id):
                return self.fail("request_id 格式无效")
            replay = next(
                (
                    item for item in DB.get("creation_runs", [])
                    if item.get("user_id") == user["id"]
                    and item.get("request_id") == request_id
                ),
                None,
            )
            if replay:
                return self.send_json({
                    **public_creation_run_response(replay, self),
                    "idempotent_replay": True,
                })
            source_type = str(body.get("source_type") or "").strip()
            is_template_gallery = source_type == "template_gallery"
            is_group_buy_workspace = source_type == "group_buy_workspace"
            if source_type and not (
                is_template_gallery or is_group_buy_workspace
            ):
                return self.fail("不支持的创作来源")
            group_buy_mode = str(
                body.get("group_buy_mode") or ""
            ).strip().lower().replace("-", "_")
            if group_buy_mode == "ai_cocreate":
                group_buy_mode = "ai_co_create"
            if is_group_buy_workspace:
                if group_buy_mode not in (
                    "ai_co_create",
                    "massage_template",
                ):
                    return self.fail("请选择有效的团购引流制作方式")
            elif group_buy_mode:
                return self.fail(
                    "团购引流制作方式必须与 source_type=group_buy_workspace 同时提交"
                )
            gallery_template_id = str(
                body.get("gallery_template_id") or ""
            ).strip()
            gallery_template_version_id = str(
                body.get("gallery_template_version_id") or ""
            ).strip()
            template_recipe = None
            template_inputs = body.get("template_inputs")
            if is_template_gallery:
                try:
                    template_recipe = load_official_template_version(
                        gallery_template_id,
                        gallery_template_version_id,
                    )
                except TemplateRecipeError as exc:
                    return self.fail(str(exc), 404)
                if any(
                    key in body
                    for key in (
                        "project_selling_point",
                        "project_name",
                        "cta_text",
                        "confirmed_template_variables",
                    )
                ):
                    return self.fail(
                        "模板文案只能通过 template_inputs 明确确认"
                    )
                if template_inputs is not None and not isinstance(
                    template_inputs, dict,
                ):
                    return self.fail("template_inputs 必须是对象")
            elif any(
                value not in (None, "", {})
                for value in (
                    gallery_template_id,
                    gallery_template_version_id,
                    template_inputs,
                )
            ):
                return self.fail("模板参数必须与 source_type=template_gallery 同时提交")
            raw_instruction = str(body.get("raw_instruction") or "").strip()
            if is_group_buy_workspace and group_buy_mode == "massage_template":
                raw_instruction = (
                    "为已确认的按摩推拿团购生成约15秒店长口播脚本。"
                    "只使用已确认的门店和团购事实，画面以店长本人和真实护理室为主，"
                    "不使用门头、外景、招牌或屏幕文字，不夸大效果，结尾自然引导预约。"
                )
            elif (
                is_group_buy_workspace
                and group_buy_mode == "ai_co_create"
                and not raw_instruction
            ):
                raw_instruction = (
                    "请基于已确认的门店和团购事实先给出一版约15秒引流脚本，"
                    "后续我会继续和 AI 讨论修改。"
                )
            store_brief_was_provided = (
                "store_brief" in body or "store_intro" in body
            )
            offer_brief_was_provided = (
                "offer_brief" in body or "group_buy_text" in body
            )
            provided_store_brief = str(
                body.get("store_brief")
                if "store_brief" in body
                else body.get("store_intro", "")
            ).strip()
            provided_offer_brief = str(
                body.get("offer_brief")
                if "offer_brief" in body
                else body.get("group_buy_text", "")
            ).strip()
            if len(provided_store_brief) > 500:
                return self.fail("门店位置与到店补充不能超过 500 个字")
            if len(provided_offer_brief) > SCRIPT_PROFILE_MAX_OFFER_BRIEF:
                return self.fail(
                    f"团购信息不能超过 {SCRIPT_PROFILE_MAX_OFFER_BRIEF} 个字"
                )
            store = store_for(user["id"])
            if not store:
                if is_template_gallery:
                    return self.fail("使用模板前请先完善门店资料", 409)
                try:
                    store = _create_minimal_store_from_brief(
                        user,
                        provided_store_brief or raw_instruction,
                    )
                except CreationRunStageError as exc:
                    return self.fail(str(exc), exc.status)
            if is_group_buy_workspace:
                try:
                    requested_group_store_id = int(
                        body.get("group_buy_store_id") or store["id"]
                    )
                except (TypeError, ValueError):
                    return self.fail("团购引流门店编号无效")
                if requested_group_store_id != store["id"]:
                    return self.fail(
                        "当前门店已经变化，请返回团购引流工作台重新确认",
                        409,
                    )
            store_brief = (
                provided_store_brief
                if store_brief_was_provided
                else str(store.get("script_brief") or "").strip()
                or str(store.get("description") or "").strip()
                or "；".join(
                    item for item in (
                        f"门店：{str(store.get('name') or '').strip()}"
                        if store.get("name") else "",
                        f"所在城市：{str(store.get('city') or '').strip()}"
                        if store.get("city") else "",
                        f"主营：{str(store.get('main_project') or '').strip()}"
                        if store.get("main_project") else "",
                    )
                    if item
                )
            )
            offer_brief = (
                provided_offer_brief
                if offer_brief_was_provided
                else ""
            )
            mode = str(body.get("mode") or "direct_video").strip()
            if mode not in ("direct_video", "scripts_first"):
                return self.fail("创建模式只能选择一键成片或先看脚本")
            if is_template_gallery and mode != "scripts_first":
                return self.fail("模板广场必须使用 scripts_first 模式", 409)
            if is_group_buy_workspace and mode != "scripts_first":
                return self.fail(
                    "团购引流工作台当前必须先确认脚本再生成视频",
                    409,
                )
            if mode == "scripts_first":
                store_brief = location_only_store_brief(store_brief)
            try:
                max_video_coin_cost = int(
                    body.get("max_video_coin_cost", body.get("max_coin_cost", 0))
                    or 0
                )
                max_script_coin_cost = int(
                    body.get("max_script_coin_cost", 0) or 0
                )
            except (TypeError, ValueError):
                return self.fail("费用确认上限格式无效")
            if max_video_coin_cost < 0 or max_script_coin_cost < 0:
                return self.fail("费用确认上限不能小于 0")
            offers = [
                item for item in DB.get("store_offers", [])
                if item.get("store_id") == store["id"]
                and item.get("status", "active") == "active"
            ]
            try:
                offer_id = int(body.get("offer_id") or 0)
            except (TypeError, ValueError):
                offer_id = 0
            explicitly_selected_offer = bool(offer_id)
            if (
                is_template_gallery or is_group_buy_workspace
            ) and not explicitly_selected_offer:
                return self.fail("本次创作必须显式选择有效团购项目", 409)
            offer = next(
                (item for item in offers if item.get("id") == offer_id),
                None,
            )
            if explicitly_selected_offer and not offer:
                return self.fail("团购项目不存在或已停用", 404)
            if is_group_buy_workspace:
                try:
                    expected_group_offer_version = int(
                        body.get("group_buy_offer_version") or 0
                    )
                except (TypeError, ValueError):
                    expected_group_offer_version = 0
                if expected_group_offer_version <= 0:
                    return self.fail(
                        "团购资料版本缺失，请返回团购引流工作台重新确认",
                        409,
                    )
                if int((offer or {}).get("version") or 1) != expected_group_offer_version:
                    return self.fail(
                        "团购资料在确认后发生了修改，请重新确认",
                        409,
                    )
            use_new_brief_contract = bool(
                mode == "scripts_first"
            )
            if use_new_brief_contract and provided_offer_brief:
                return self.fail(
                    "请先把本次团购保存为独立项目，再选择该项目生成脚本"
                )
            offer_selection_source = (
                "merchant_selected" if explicitly_selected_offer else "none"
            )
            if (
                use_new_brief_contract
                and not explicitly_selected_offer
                and len(offers) == 1
            ):
                offer = offers[0]
                offer_selection_source = "single_active_offer"
            elif (
                use_new_brief_contract
                and not explicitly_selected_offer
                and len(offers) > 1
            ):
                return self.fail(
                    "当前有多个团购项目，请选择本次主推项目",
                    409,
                )
            store_snapshot_source = json.loads(json.dumps(
                store, ensure_ascii=False,
            ))
            if use_new_brief_contract:
                store_snapshot_source.update({
                    "description": store_brief,
                })
            store_snapshot_source.update({
                "source_text": store_brief,
                "natural_language_intro": store_brief,
                "fact_source": (
                    "merchant_store_brief"
                    if store_brief else "store_identity_only"
                ),
            })
            if not offer and not use_new_brief_contract:
                default_offer_id = int(store.get("default_offer_id") or 0)
                offer = next(
                    (item for item in offers if item.get("id") == default_offer_id),
                    None,
                ) or (offers[0] if offers else None)
                if offer:
                    offer_selection_source = "legacy_default_offer"
            platform = str(
                body.get("platform")
                or store.get("default_platform")
                or ""
            ).strip().lower()
            if platform not in STORE_OFFER_PLATFORMS:
                platform = (
                    (offer.get("platforms") or ["douyin"])[0]
                    if offer else "douyin"
                )
            if offer and platform not in (offer.get("platforms") or []):
                if explicitly_selected_offer or use_new_brief_contract:
                    return self.fail("当前团购没有启用所选平台")
                offer = None
            if offer:
                offer = json.loads(json.dumps(offer, ensure_ascii=False))
                if offer_brief_was_provided and provided_offer_brief:
                    offer["source_text"] = provided_offer_brief
                    offer["fact_source"] = "merchant_offer_brief"
            else:
                offer = {
                    "id": None,
                    "store_id": store["id"],
                    # A display placeholder is not a current offer fact.  Keep
                    # it neutral so stale prices or durations in old
                    # main_project text cannot leak into compatibility fields.
                    "name": "门店到店服务",
                    "platforms": [platform],
                    "source_text": offer_brief,
                    "fact_source": (
                        "merchant_offer_brief"
                        if offer_brief else "not_provided"
                    ),
                }
            group_buy_preset_context = None
            if is_group_buy_workspace:
                try:
                    if group_buy_mode == "massage_template":
                        # The voice service adds private-storage readiness to
                        # the template domain's ownership/consent checks.
                        create_voice_asset_service().select_voice_asset(
                            user_id=user["id"],
                            store_id=store["id"],
                            voice_asset_id=body.get("voice_asset_id"),
                        )
                        group_buy_preset_context = (
                            build_massage_quick_template_preset_context(
                                store,
                                offer,
                                user_id=user["id"],
                                assets=[
                                    item for item in DB.get("assets", [])
                                    if item.get("store_id") == store["id"]
                                ],
                                voice_assets=DB.get("voice_assets", []),
                                person_asset_id=body.get("person_asset_id"),
                                service_room_asset_id=body.get(
                                    "service_room_asset_id",
                                    body.get("room_asset_id"),
                                ),
                                voice_asset_id=body.get("voice_asset_id"),
                            )
                        )
                    else:
                        group_buy_preset_context = (
                            build_creation_run_preset_context(store, offer)
                        )
                except VoiceAssetError as exc:
                    return self.fail(str(exc), 409)
                except GroupBuyWorkspaceError as exc:
                    return self.send_json(exc.as_dict(), 409)
            requested_content_mode = str(
                body.get("content_mode") or ""
            ).strip().lower()
            if requested_content_mode == "auto":
                requested_content_mode = "boss_talk"
            if requested_content_mode and requested_content_mode not in (
                "boss_talk", "ai_micro_story",
            ):
                return self.fail("视频类型只能选择老板口播或 AI 轻剧情")
            if (
                is_template_gallery
                and requested_content_mode not in ("", "boss_talk")
            ):
                return self.fail("当前官方模板固定使用 boss_talk 内容合同", 409)
            if (
                is_group_buy_workspace
                and group_buy_mode == "massage_template"
                and requested_content_mode not in ("", "boss_talk")
            ):
                return self.fail("按摩推拿自动模板固定使用店长口播", 409)
            effective_content_mode = requested_content_mode or "boss_talk"
            presenter_fields_explicit = any(
                key in body for key in (
                    "presenter_mode",
                    "presenter_profile_id",
                    "person_asset_id",
                )
            )
            requested_presenter_mode = str(
                body.get("presenter_mode") or ""
            ).strip().lower()
            presenter_binding_deferred = False
            if is_template_gallery:
                if (
                    requested_presenter_mode not in ("", "none")
                    or body.get("presenter_profile_id") not in (None, "")
                    or body.get("person_asset_id") not in (None, "")
                ):
                    return self.fail("当前官方模板固定为无人出镜", 409)
                presenter_selection = resolve_presenter_selection(
                    store,
                    presenter_mode="none",
                    explicit=True,
                )
            elif effective_content_mode == "ai_micro_story":
                if (
                    requested_presenter_mode not in ("", "none", "generated")
                    or body.get("presenter_profile_id") not in (None, "")
                    or body.get("person_asset_id") not in (None, "")
                ):
                    return self.fail("AI 轻剧情不能绑定真人或平台人物", 409)
                presenter_selection = {
                    "mode": "generated",
                    "profile": None,
                    "asset": None,
                    "selection_source": "generated",
                    "snapshot": _presenter_snapshot(
                        None, None, "generated", "generated",
                    ),
                }
            elif (
                is_group_buy_workspace
                and group_buy_mode == "massage_template"
            ):
                if requested_presenter_mode not in ("", "own", "platform"):
                    return self.fail("按摩推拿自动模板只能使用可用人物素材", 409)
                if body.get("presenter_profile_id") not in (None, ""):
                    return self.fail("自动模板会直接使用已选人物图片，无需另选人设", 409)
                try:
                    presenter_selection = (
                        resolve_group_buy_quick_presenter_selection(
                            store,
                            body.get("person_asset_id"),
                        )
                    )
                    if (
                        requested_presenter_mode
                        and requested_presenter_mode
                        != presenter_selection["mode"]
                    ):
                        raise CreationRunStageError(
                            "人物类型与出镜方式不一致",
                            409,
                        )
                except CreationRunStageError as exc:
                    return self.fail(str(exc), exc.status)
            else:
                presenter_binding_deferred = not presenter_fields_explicit
                if presenter_binding_deferred:
                    presenter_selection = deferred_presenter_selection(store)
                else:
                    try:
                        presenter_selection = resolve_presenter_selection(
                            store,
                            presenter_mode=requested_presenter_mode,
                            presenter_profile_id=body.get("presenter_profile_id"),
                            person_asset_id=body.get("person_asset_id"),
                            explicit=True,
                        )
                    except CreationRunStageError as exc:
                        return self.fail(str(exc), exc.status)
            profile = presenter_selection["profile"]
            requested_model_profile_id = str(
                body.get("model_profile_id") or ""
            ).strip()
            if requested_model_profile_id and not any(
                item.get("id") == requested_model_profile_id
                for item in DB.get("model_profiles", [])
            ):
                return self.fail("视频生成档位不存在")
            model_profile = model_profile_for_id(requested_model_profile_id or None)
            if model_profile.get("availability") == "coming_soon":
                return self.fail("这个生成档位暂未开放")
            try:
                parse_instruction = raw_instruction
                if use_new_brief_contract and len(parse_instruction) > 500:
                    # The full store/offer facts are carried separately and
                    # locked below.  Only the routing hint needs the parser's
                    # compact 500-character window.
                    parse_instruction = parse_instruction[:500]
                parsed_brief = parse_creation_brief(
                    parse_instruction,
                    platform=platform,
                    offer=offer,
                    store=store_snapshot_source,
                    presenter_profile=profile,
                    requested_content_mode=effective_content_mode,
                )
            except BriefParseError as exc:
                return self.fail(str(exc))
            if (
                effective_content_mode == "boss_talk"
                and not presenter_binding_deferred
                and not presenter_fields_explicit
                and (parsed_brief or {}).get("presenter_mode_hint") == "none"
            ):
                presenter_selection = resolve_presenter_selection(
                    store,
                    presenter_mode="none",
                    explicit=False,
                )
                profile = None
            locked_snapshot = locked_facts_snapshot(
                store_snapshot_source,
                offer,
                platform,
                profile,
                presenter_selection["snapshot"],
            )
            locked_snapshot["snapshot_meta"] = {
                "captured_at": now(),
                "store_profile_updated_at": store.get("updated_at"),
                "store_profile_saved_at": store.get(
                    "script_profile_saved_at"
                ),
                "offer_source": str(
                    offer.get("fact_source") or "not_provided"
                ),
                "offer_explicitly_selected": explicitly_selected_offer,
                "offer_selection_source": offer_selection_source,
                "offer_version": (
                    int(offer.get("version") or 1)
                    if offer.get("id") else None
                ),
                "offer_brief_explicitly_provided": offer_brief_was_provided,
            }
            template_compilation = None
            template_input_sources = None
            if is_template_gallery:
                try:
                    derived_template_inputs = (
                        derive_store_atmosphere_offer_variables(
                            locked_snapshot,
                            template_inputs=template_inputs or {},
                        )
                    )
                    template_input_sources = derived_template_inputs[
                        "variable_sources"
                    ]
                    template_compilation = compile_template_recipe(
                        template_recipe,
                        derived_template_inputs["confirmed_variables"],
                    )
                    locked_template_dialogue = str(
                        template_compilation["script_json"].get(
                            "full_dialogue"
                        ) or ""
                    )
                    unsafe_template_term = next(
                        (
                            term for term in SENSITIVE_WORDS
                            if term in locked_template_dialogue
                        ),
                        None,
                    )
                    if unsafe_template_term:
                        raise TemplateRecipeError(
                            "模板确认文案包含高风险承诺，请修改后重试"
                        )
                except TemplateRecipeError as exc:
                    return self.fail(str(exc), 409)
            execution_duration = int(
                (parsed_brief or {}).get("execution_duration")
                or (15 if effective_content_mode == "ai_micro_story"
                    and "15秒" in raw_instruction.replace(" ", "")
                    else 12 if effective_content_mode == "ai_micro_story"
                    else 15)
            )
            if mode == "scripts_first":
                # The formal local-campaign path stays inside one Seedance
                # request.  Shorter copy and fewer visual states reduce
                # identity drift, unsupported spaces and model-burned text.
                execution_duration = 15
            presenter_asset = presenter_selection["asset"]
            execution_presenter_mode = presenter_selection["mode"]
            active = active_creation_run_for(DB, user["id"])
            if active and active.get("job_id"):
                with LOCK:
                    sync_creation_run_with_job(active)
                active = active_creation_run_for(DB, user["id"])
            if active:
                return self.send_json({
                    "error": "已有一项一键成片任务正在处理",
                    "active_run_id": active["id"],
                    "run": public_creation_run_response(active, self),
                }, 409)
            created_at = now()
            run = {
                "id": None,
                "schema_version": 7,
                "flow_type": "local_campaign_v03",
                "request_id": request_id,
                "user_id": user["id"],
                "store_id": store["id"],
                "mode": mode,
                "offer_id": offer.get("id"),
                "offer_version": (
                    int(offer.get("version") or 1)
                    if offer.get("id") else None
                ),
                "script_pack_type": (
                    "template_recipe_v2"
                    if is_template_gallery else MASSAGE_C_END_SCRIPT_PACK
                    if mode == "scripts_first" else None
                ),
                "generation_strategy": (
                    {
                        "source": "template_recipe",
                        "format_version": 2,
                        "gallery_template_version_id": (
                            gallery_template_version_id
                        ),
                    }
                    if is_template_gallery else massage_script_strategy_metadata()
                    if mode == "scripts_first" else None
                ),
                "platform": platform,
                "model_profile_id": model_profile.get("id"),
                "presenter_profile_id": (profile or {}).get("id"),
                "presenter_mode": execution_presenter_mode,
                "person_asset_id": (presenter_asset or {}).get("id"),
                "presenter_selection_source": presenter_selection[
                    "selection_source"
                ],
                "presenter_binding_deferred": (
                    presenter_binding_deferred
                ),
                "target_duration": execution_duration,
                "creation_mode": (
                    "creative"
                    if effective_content_mode == "ai_micro_story"
                    else "standard"
                ),
                "raw_instruction": raw_instruction,
                "store_brief": store_brief,
                "offer_brief": offer_brief,
                "parsed_brief": parsed_brief,
                "locked_facts_snapshot": locked_snapshot,
                "content_mode": (
                    (parsed_brief or {}).get("content_mode")
                    or effective_content_mode
                ),
                "template_id": (
                    (parsed_brief or {}).get("requested_template")
                    or effective_content_mode
                ),
                "status": (
                    "scripts_ready" if is_template_gallery else "created"
                ),
                "stage_progress": (
                    {
                        "percent": 40,
                        "label": "1 条模板脚本已准备好",
                        "current_step": 3,
                        "total_steps": 7,
                    }
                    if is_template_gallery else _creation_progress("created")
                ),
                "script_attempt": 1,
                "script_batch_id": None,
                "idea_record_id": None,
                "selected_script_index": None,
                "selected_script_id": None,
                "selected_script_hash": None,
                "selected_script_snapshot": None,
                "selection_score": None,
                "selection_reason": None,
                "selection_ranking": [],
                "selection_confirmed": mode == "direct_video",
                "preview_id": None,
                "video_plan_id": None,
                "job_id": None,
                "edit_plan_version": None,
                "material_selection_snapshot": None,
                "asset_plan_snapshot": None,
                "asset_bindings_snapshot": None,
                "role_references_snapshot": None,
                "source_policy_by_shot": [],
                "billing_authorization": {
                    "max_script_coin_cost": max_script_coin_cost,
                    "max_video_coin_cost": max_video_coin_cost,
                    "confirmed_at": created_at if max_video_coin_cost > 0 else None,
                },
                "coin_cost_snapshot": None,
                "script_coin_cost_snapshot": (
                    0 if is_template_gallery else None
                ),
                "required_action": (
                    {
                        "type": "select_script",
                        "recommended_script_index": 0,
                        "message": "模板单稿已准备好，请确认后继续",
                    }
                    if is_template_gallery else None
                ),
                "error_code": None,
                "error_message": None,
                "retryable_stage": None,
                "created_at": created_at,
                "updated_at": created_at,
                "finished_at": None,
            }
            if is_group_buy_workspace:
                run.update({
                    "source_type": "group_buy_workspace",
                    "group_buy_mode": group_buy_mode,
                    "group_buy_preset_context": json.loads(json.dumps(
                        group_buy_preset_context,
                        ensure_ascii=False,
                    )),
                })
            template_idea_record = None
            if is_template_gallery:
                run.update({
                    "source_type": "template_gallery",
                    "gallery_template_id": gallery_template_id,
                    "gallery_template_version_id": (
                        gallery_template_version_id
                    ),
                    "gallery_template_ref": json.loads(json.dumps(
                        template_compilation["gallery_template_ref"],
                        ensure_ascii=False,
                    )),
                    "gallery_template_version_ref": json.loads(json.dumps(
                        template_compilation[
                            "gallery_template_version_ref"
                        ],
                        ensure_ascii=False,
                    )),
                    "template_spec_snapshot": json.loads(json.dumps(
                        template_compilation["template_spec_snapshot"],
                        ensure_ascii=False,
                    )),
                    "template_input_snapshot": json.loads(json.dumps(
                        template_compilation["template_input_snapshot"],
                        ensure_ascii=False,
                    )),
                    "template_execution_snapshot": json.loads(json.dumps(
                        template_compilation[
                            "template_execution_snapshot"
                        ],
                        ensure_ascii=False,
                    )),
                    "template_spec_sha256": template_compilation[
                        "template_spec_sha256"
                    ],
                    "template_input_sha256": template_compilation[
                        "template_input_sha256"
                    ],
                    "template_execution_sha256": template_compilation[
                        "template_execution_sha256"
                    ],
                    "template_input_sources": json.loads(json.dumps(
                        template_input_sources,
                        ensure_ascii=False,
                    )),
                })
                template_candidate = json.loads(json.dumps(
                    template_compilation["candidate"],
                    ensure_ascii=False,
                ))
                template_idea_record = {
                    "id": None,
                    "batch_id": (
                        f"template-{gallery_template_version_id}-"
                        f"{request_id}"
                    ),
                    "user_id": user["id"],
                    "store_id": store["id"],
                    "creation_run_id": None,
                    "video_goal": "store_traffic",
                    "ad_kind": "project",
                    "presenter_mode": "none",
                    "presenter_preference": "none",
                    "creation_mode": "standard",
                    "target_duration": 15,
                    "content_mode": "boss_talk",
                    "script_pack_type": "template_recipe_v2",
                    "flow_type": "local_campaign",
                    "offer_id": offer.get("id"),
                    "platform": platform,
                    "focuses": ["template_gallery"],
                    "object_name": str(offer.get("name") or "").strip(),
                    "object_description": "",
                    "person_asset_id": None,
                    "scene_asset_id": None,
                    "product_asset_id": None,
                    "ideas_json": {"ideas": [template_candidate]},
                    "selected_idea_index": 0,
                    "planner_source": "template_recipe",
                    "planner_provider": "local",
                    "planner_model": "template-recipe-v2",
                    "prompt_version": gallery_template_version_id,
                    "elapsed_ms": 0,
                    "planner_warning": None,
                    "planner_result_type": "template",
                    "planner_failure_category": None,
                    "planner_retryable": False,
                    "planner_request_id": "",
                    "planner_attempt_count": 0,
                    "planner_elapsed_ms": 0,
                    "planner_provider_request_id": "",
                    "candidate_diagnostics": [{
                        "candidate_id": template_candidate.get(
                            "candidate_id"
                        ),
                        "route_id": template_candidate.get("route_id"),
                        "display_order": 1,
                        "result_source": "template_recipe",
                    }],
                    "source": "template_gallery",
                    "source_type": "template_gallery",
                    "gallery_template_id": gallery_template_id,
                    "gallery_template_version_id": (
                        gallery_template_version_id
                    ),
                    "template_spec_sha256": template_compilation[
                        "template_spec_sha256"
                    ],
                    "status": "active",
                    "used_count": 0,
                    "request_id": request_id,
                    "initial_batch_granted": False,
                    "free_refresh_used": False,
                    "billing_status": "included",
                    "coin_cost": 0,
                    "created_at": created_at,
                    "updated_at": created_at,
                }
            with LOCK:
                replay = next(
                    (
                        item for item in DB.get("creation_runs", [])
                        if item.get("user_id") == user["id"]
                        and item.get("request_id") == request_id
                    ),
                    None,
                )
                if replay:
                    return self.send_json({
                        **public_creation_run_response(replay, self),
                        "idempotent_replay": True,
                    })
                active = active_creation_run_for(DB, user["id"])
                if active:
                    return self.send_json({
                        "error": "已有一项一键成片任务正在处理",
                        "active_run_id": active["id"],
                    }, 409)
                run["id"] = next_id(DB["creation_runs"])
                if template_idea_record is not None:
                    template_idea_record["id"] = next_id(DB["ad_ideas"])
                    template_idea_record["creation_run_id"] = run["id"]
                    run["idea_record_id"] = template_idea_record["id"]
                    DB["ad_ideas"].append(template_idea_record)
                DB["creation_runs"].append(run)
                try:
                    save_db(DB)
                except Exception:
                    DB["creation_runs"].remove(run)
                    if (
                        template_idea_record is not None
                        and template_idea_record in DB["ad_ideas"]
                    ):
                        DB["ad_ideas"].remove(template_idea_record)
                    return self.fail("一键成片任务保存失败，请稍后重试", 500)
            if run["status"] == "created":
                start_creation_run(
                    run["id"],
                    advance=process_creation_run,
                    runtime_scope_key=RUNTIME_SCOPE_TOKEN,
                )
            return self.send_json(public_creation_run_response(run, self), 202)
        match = re.fullmatch(
            r"/api/creation-runs/(\d+)/(select-script|edit-script|rewrite-segment|rewrite-script|confirm-script|resume|retry|cancel)",
            path,
        )
        if match:
            run = next(
                (
                    item for item in DB.get("creation_runs", [])
                    if item.get("id") == int(match.group(1))
                    and item.get("user_id") == user["id"]
                ),
                None,
            )
            if not run:
                return self.fail("一键成片任务不存在", 404)
            action = match.group(2)
            if action == "edit-script":
                if run.get("mode") != "scripts_first":
                    return self.fail("当前任务不支持返回修改脚本", 409)
                if run.get("job_id"):
                    return self.fail("视频任务已经提交，不能再修改脚本", 409)
                if run.get("status") != "failed":
                    return self.fail("当前阶段不需要返回修改脚本", 409)
                selected_snapshot = run.get("selected_script_snapshot")
                selected_script_id = str(
                    run.get("selected_script_id") or ""
                ).strip()
                if not selected_script_id or not isinstance(
                    selected_snapshot, dict
                ):
                    return self.fail("当前没有可继续修改的已选脚本", 409)
                current_segments = script_dialogue_segments(
                    selected_snapshot
                )
                current_visual_brief = script_visual_brief(
                    selected_snapshot
                )
                if not current_segments or not current_visual_brief:
                    return self.fail("当前脚本内容不完整，无法继续修改", 409)
                current_hash = script_snapshot_hash(selected_snapshot)
                with LOCK:
                    run["selected_script_hash"] = current_hash
                    run["selected_script_original_hash"] = current_hash
                    run[
                        "selected_script_original_dialogue_segments"
                    ] = json.loads(json.dumps(
                        current_segments,
                        ensure_ascii=False,
                    ))
                    run["selected_script_original_visual_brief"] = (
                        current_visual_brief
                    )
                    run["script_edit_confirmed_at"] = None
                    run["selection_confirmed"] = False
                    run["video_plan_id"] = None
                    run["storyboard_version"] = None
                    run["source_policy_by_shot"] = []
                    for old_plan in DB.get("video_plans", []):
                        if (
                            old_plan.get("creation_run_id") == run["id"]
                            and old_plan.get("user_id") == run["user_id"]
                            and old_plan.get("status")
                            not in ("submitted", "invalidated")
                        ):
                            old_plan["status"] = "invalidated"
                            old_plan["invalidated_at"] = now()
                    update_creation_run(
                        run,
                        "awaiting_script_edit",
                        required_action={
                            "type": "edit_script",
                            "candidate_id": selected_script_id,
                            "message": (
                                "已保留当前台词、画面想法和素材选择，"
                                "修改确认后再重新拆分镜"
                            ),
                        },
                        error_code=None,
                        error_message=None,
                        retryable_stage=None,
                        finished_at=None,
                    )
                    save_db(DB)
                return self.send_json(
                    public_creation_run_response(run, self),
                )
            if action == "select-script":
                if run.get("mode") != "scripts_first":
                    return self.fail("一键成片模式已由系统自动选优", 409)
                if run.get("job_id"):
                    return self.fail("当前阶段不能更换脚本", 409)
                requested_script_id = str(
                    body.get("script_id")
                    or body.get("candidate_id")
                    or ""
                ).strip()
                if (
                    run.get("status") == "awaiting_script_edit"
                    and run.get("selected_script_id") == requested_script_id
                ):
                    return self.send_json(
                        public_creation_run_response(run, self),
                    )
                recoverable_selection_failure = (
                    run.get("status") == "failed"
                    and run.get("retryable_stage") == "selecting_script"
                    and bool(run.get("idea_record_id"))
                    and not run.get("selected_script_id")
                )
                can_reselect_draft = (
                    run.get("status") == "awaiting_script_edit"
                    and not run.get("selection_confirmed")
                    and bool(run.get("selected_script_id"))
                )
                if run.get("status") not in (
                    "generating_scripts",
                    "selecting_script",
                    "scripts_ready",
                ) and not (
                    recoverable_selection_failure or can_reselect_draft
                ):
                    return self.fail("当前阶段不能更换脚本", 409)
                if (
                    int(run.get("schema_version") or 0) >= 7
                    and not requested_script_id
                ):
                    return self.fail("请选择带有稳定标识的脚本", 409)
                try:
                    requested_index = int(body.get("script_index"))
                except (TypeError, ValueError):
                    requested_index = None
                video_cost_ceiling = None
                if (
                    "max_video_coin_cost" in body
                    or "max_coin_cost" in body
                ):
                    try:
                        video_cost_ceiling = int(
                            body.get(
                                "max_video_coin_cost",
                                body.get("max_coin_cost", 0),
                            ) or 0
                        )
                    except (TypeError, ValueError):
                        return self.fail("视频费用确认上限格式无效")
                    if video_cost_ceiling < 0:
                        return self.fail("视频费用确认上限不能小于 0")
                script_batch = script_batch_for_creation_run(run)
                if (
                    script_batch
                    and not script_batch.get("idea_record_id")
                ):
                    candidate = next(
                        (
                            item
                            for item in script_batch.get("candidates", [])
                            if str(item.get("candidate_id") or "")
                            == requested_script_id
                        ),
                        None,
                    )
                    if not candidate:
                        return self.fail(
                            "选中的脚本标识已经失效，请重新选择",
                            409,
                        )
                    original_index = max(
                        0,
                        int(candidate.get("display_order") or 1) - 1,
                    )
                    if (
                        requested_index is not None
                        and requested_index != original_index
                    ):
                        return self.fail(
                            "脚本顺序已经变化，请重新确认所选脚本",
                            409,
                        )
                    if (
                        candidate.get("status") != "ready_ai"
                        or candidate.get("result_source") != "ai"
                        or not isinstance(candidate.get("result"), dict)
                    ):
                        return self.fail(
                            "这条脚本还没有由 AI 完整生成，暂时不能选择",
                            409,
                        )
                    try:
                        outcome = finalize_idea_batch(
                            script_batch["id"],
                            False,
                            selected_candidate_id=requested_script_id,
                            selected_run_id=run["id"],
                            video_cost_ceiling=video_cost_ceiling,
                        )
                    except (TypeError, ValueError) as exc:
                        return self.fail(str(exc), 409)
                    if outcome.get("status") == "selected":
                        return self.send_json(
                            public_creation_run_response(run, self),
                        )
                    # The normal five-script finalizer may have won this race.
                    # In that case continue below against its official record.
                if (
                    run.get("status") != "scripts_ready"
                    and not recoverable_selection_failure
                    and not can_reselect_draft
                ):
                    return self.fail(
                        "脚本批次状态已经变化，请刷新后重新选择",
                        409,
                    )
                scripts = scripts_for_creation_run(run)
                selected_index = requested_index
                if requested_script_id:
                    matched_index = next(
                        (
                            index
                            for index, script in enumerate(scripts)
                            if requested_script_id in (
                                {
                                    str(
                                        script.get("candidate_id") or ""
                                    ).strip()
                                }
                                if int(run.get("schema_version") or 0) >= 7
                                else {
                                    str(
                                        script.get("candidate_id") or ""
                                    ).strip(),
                                    str(
                                        script.get("script_id") or ""
                                    ).strip(),
                                    str(
                                        (
                                            script.get("script_json") or {}
                                        ).get("script_id")
                                        or ""
                                    ).strip(),
                                }
                            )
                        ),
                        None,
                    )
                    if matched_index is None:
                        return self.fail(
                            "选中的脚本标识已经失效，请重新选择",
                            409,
                        )
                    if (
                        requested_index is not None
                        and requested_index != matched_index
                    ):
                        return self.fail(
                            "脚本顺序已经变化，请重新确认所选脚本",
                            409,
                        )
                    selected_index = matched_index
                elif int(run.get("schema_version") or 0) >= 7:
                    return self.fail("请选择带有稳定标识的脚本", 409)
                if (
                    selected_index is None
                    or selected_index < 0
                    or selected_index >= len(scripts)
                ):
                    return self.fail("请选择有效脚本")
                selected_script = json.loads(json.dumps(
                    scripts[selected_index], ensure_ascii=False,
                ))
                selected_script_id = str(
                    selected_script.get("candidate_id")
                    or (
                        (
                            selected_script.get("script_json") or {}
                        ).get("script_id")
                        if int(run.get("schema_version") or 0) < 7
                        else ""
                    )
                    or (
                        selected_script.get("script_id")
                        if int(run.get("schema_version") or 0) < 7
                        else ""
                    )
                    or ""
                ).strip()
                if not selected_script_id:
                    return self.fail(
                        "选中的脚本缺少稳定标识，请重新生成",
                        409,
                    )
                selected_hash = script_snapshot_hash(selected_script)
                with LOCK:
                    run["selected_script_index"] = selected_index
                    run["selected_script_original_index"] = selected_index
                    run["selected_script_id"] = selected_script_id
                    run["selected_script_hash"] = selected_hash
                    run["selected_script_original_hash"] = selected_hash
                    run[
                        "selected_script_original_dialogue_segments"
                    ] = script_dialogue_segments(selected_script)
                    run["selected_script_original_visual_brief"] = (
                        script_visual_brief(selected_script)
                    )
                    run["selected_script_snapshot"] = selected_script
                    run["selected_script_snapshot_at"] = now()
                    run["selection_confirmed"] = False
                    run["selection_reason"] = "用户在候选脚本中手动选择"
                    if video_cost_ceiling is not None:
                        authorization = run.setdefault(
                            "billing_authorization", {},
                        )
                        authorization[
                            "max_video_coin_cost"
                        ] = video_cost_ceiling
                        authorization["video_confirmed_at"] = (
                            now() if video_cost_ceiling > 0 else None
                        )
                    update_creation_run(
                        run,
                        "awaiting_script_edit",
                        required_action={
                            "type": "edit_script",
                            "candidate_id": selected_script_id,
                            "message": "可修改口播和画面想法，确认后再选择素材",
                        },
                        error_code=None,
                        error_message=None,
                        retryable_stage=None,
                    )
                    save_db(DB)
                return self.send_json(
                    public_creation_run_response(run, self),
                )
            elif action == "rewrite-segment":
                if run.get("source_type") == "template_gallery":
                    return self.fail(
                        "官方模板脚本已锁定，不支持局部改写",
                        409,
                    )
                if run.get("mode") != "scripts_first":
                    return self.fail("当前任务不支持局部修改", 409)
                if run.get("job_id"):
                    return self.fail("视频任务已经提交，不能再修改脚本", 409)
                if run.get("status") != "awaiting_script_edit":
                    return self.fail("请先选择一条完整脚本", 409)
                requested_candidate_id = str(
                    body.get("candidate_id") or body.get("script_id") or ""
                ).strip()
                requested_source_hash = str(
                    body.get("source_hash") or ""
                ).strip()
                if requested_candidate_id != str(
                    run.get("selected_script_id") or ""
                ).strip():
                    return self.fail("脚本选择已经变化，请刷新后再试", 409)
                if requested_source_hash != str(
                    run.get("selected_script_original_hash")
                    or run.get("selected_script_hash")
                    or ""
                ).strip():
                    return self.fail("脚本原稿已经变化，请刷新后再试", 409)
                target_kind = str(
                    body.get("target_kind") or "dialogue"
                ).strip().lower()
                if target_kind not in {"dialogue", "visual"}:
                    return self.fail("局部修改目标无效")
                segment_id = str(body.get("segment_id") or "").strip()
                original_segments = (
                    run.get("selected_script_original_dialogue_segments")
                    if isinstance(
                        run.get("selected_script_original_dialogue_segments"),
                        list,
                    )
                    else []
                )
                if target_kind == "dialogue":
                    if not any(
                        str(item.get("segment_id") or "").strip() == segment_id
                        for item in original_segments
                        if isinstance(item, dict)
                    ):
                        return self.fail("选中的台词段已经失效，请重新选中", 409)
                elif segment_id != "visual_brief":
                    return self.fail("选中的画面想法已经失效，请重新选中", 409)
                segment_text = str(body.get("segment_text") or "").strip()
                selected_text = str(body.get("selected_text") or "").strip()
                instruction = str(body.get("instruction") or "").strip()
                if len(segment_text) > 600:
                    return self.fail(
                        "当前画面想法过长，请先手动精简"
                        if target_kind == "visual" else
                        "当前台词段过长，请先手动精简"
                    )
                script_batch = script_batch_for_creation_run(run)
                locked_scope = json.loads(json.dumps(
                    (script_batch or {}).get("locked_scope") or {},
                    ensure_ascii=False,
                ))
                try:
                    result = rewrite_script_segment(
                        selected_text=selected_text,
                        instruction=instruction,
                        segment_text=segment_text,
                        content_kind=target_kind,
                        locked_context={
                            "store": (locked_scope.get("store") or {}),
                            "offer": (locked_scope.get("offer") or {}),
                            "confirmed_store_facts": (
                                locked_scope.get("confirmed_store_facts") or []
                            ),
                        },
                    )
                except ScriptSegmentRewriteError as exc:
                    return self.fail(str(exc), exc.status)
                return self.send_json(result)
            elif action == "rewrite-script":
                if run.get("source_type") == "template_gallery":
                    return self.fail(
                        "官方模板脚本已锁定，不支持整体改写",
                        409,
                    )
                if run.get("mode") != "scripts_first":
                    return self.fail("当前任务不支持整体修改", 409)
                if run.get("job_id"):
                    return self.fail("视频任务已经提交，不能再修改脚本", 409)
                if run.get("status") != "awaiting_script_edit":
                    return self.fail("请先选择一条完整脚本", 409)
                requested_candidate_id = str(
                    body.get("candidate_id") or body.get("script_id") or ""
                ).strip()
                requested_source_hash = str(
                    body.get("source_hash") or ""
                ).strip()
                if requested_candidate_id != str(
                    run.get("selected_script_id") or ""
                ).strip():
                    return self.fail("脚本选择已经变化，请刷新后再试", 409)
                if requested_source_hash != str(
                    run.get("selected_script_original_hash")
                    or run.get("selected_script_hash")
                    or ""
                ).strip():
                    return self.fail("脚本原稿已经变化，请刷新后再试", 409)

                original_segments = (
                    run.get("selected_script_original_dialogue_segments")
                    if isinstance(
                        run.get("selected_script_original_dialogue_segments"),
                        list,
                    )
                    else []
                )
                current_segments = (
                    body.get("segments")
                    if isinstance(body.get("segments"), list)
                    else []
                )
                original_ids = [
                    str(item.get("segment_id") or "").strip()
                    for item in original_segments
                    if isinstance(item, dict)
                ]
                current_ids = [
                    str(
                        (item or {}).get("segment_id")
                        or (item or {}).get("segmentId")
                        or ""
                    ).strip()
                    for item in current_segments
                    if isinstance(item, dict)
                ]
                if not original_ids or current_ids != original_ids:
                    return self.fail(
                        "当前草稿段落已经变化，请刷新后再试",
                        409,
                    )

                visual_brief = str(body.get("visual_brief") or "").strip()
                if len(visual_brief) > 600:
                    return self.fail("当前画面想法过长，请先手动精简")
                script_batch = script_batch_for_creation_run(run)
                locked_scope = json.loads(json.dumps(
                    (script_batch or {}).get("locked_scope") or {},
                    ensure_ascii=False,
                ))
                try:
                    target_duration = int(
                        locked_scope.get("execution_duration_seconds")
                        or locked_scope.get("target_duration")
                        or 15
                    )
                except (TypeError, ValueError):
                    target_duration = 15
                try:
                    result = collaborate_script_rewrite(
                        action=body.get("rewrite_action") or body.get("mode"),
                        instruction=body.get("instruction"),
                        current_segments=current_segments,
                        visual_brief=visual_brief,
                        history=body.get("history"),
                        target_duration=target_duration,
                        locked_context={
                            "store": (locked_scope.get("store") or {}),
                            "offer": (locked_scope.get("offer") or {}),
                            "confirmed_store_facts": (
                                locked_scope.get("confirmed_store_facts") or []
                            ),
                        },
                    )
                except ScriptFullRewriteError as exc:
                    return self.fail(str(exc), exc.status)
                return self.send_json(result)
            elif action == "confirm-script":
                if run.get("mode") != "scripts_first":
                    return self.fail("当前任务不需要确认脚本", 409)
                if run.get("job_id"):
                    return self.fail("视频任务已经提交，不能再修改脚本", 409)
                if run.get("status") != "awaiting_script_edit":
                    return self.fail("当前阶段不能确认或修改脚本", 409)
                original_candidate = run.get("selected_script_snapshot")
                if not isinstance(original_candidate, dict):
                    return self.fail("所选脚本快照已失效，请重新生成", 409)
                original_hash = run.get("selected_script_hash")
                requested_candidate_id = str(
                    body.get("candidate_id") or body.get("script_id") or ""
                ).strip()
                requested_source_hash = str(
                    body.get("source_hash") or ""
                ).strip()
                if requested_candidate_id != str(
                    run.get("selected_script_id") or ""
                ).strip():
                    return self.fail(
                        "脚本选择已经变化，请刷新后重新确认",
                        409,
                    )
                if requested_source_hash != str(
                    run.get("selected_script_original_hash")
                    or original_hash
                    or ""
                ).strip():
                    return self.fail(
                        "脚本原稿已经变化，请刷新后重新确认",
                        409,
                    )
                script_batch = script_batch_for_creation_run(run)
                locked_scope = (
                    json.loads(json.dumps(
                        (script_batch or {}).get("locked_scope") or {},
                        ensure_ascii=False,
                    ))
                )
                dialogue_updates = body.get("dialogue_segments")
                if dialogue_updates is None:
                    # Temporary compatibility for callers built against the
                    # endpoint skeleton before the public field was named.
                    dialogue_updates = body.get("dialogue_updates")
                if not isinstance(dialogue_updates, list):
                    return self.fail("台词修改内容格式无效")
                visual_brief = str(
                    body.get("visual_brief")
                    if body.get("visual_brief") is not None
                    else run.get("selected_script_original_visual_brief")
                    or script_visual_brief(original_candidate)
                ).strip()
                if len(visual_brief) < 4:
                    return self.fail("请用一句话说明想要的画面")
                if len(visual_brief) > 600:
                    return self.fail("画面想法太长，请精简到 600 个字以内")
                if run.get("source_type") == "template_gallery":
                    original_segments = script_dialogue_segments(
                        original_candidate
                    )
                    submitted_segments = []
                    for item in dialogue_updates:
                        if not isinstance(item, dict):
                            return self.fail("台词修改内容格式无效")
                        segment_id = item.get("segment_id")
                        exact_text = item.get("exact_text")
                        if not isinstance(segment_id, str) or not isinstance(
                            exact_text, str
                        ):
                            return self.fail("台词修改内容格式无效")
                        submitted_segments.append({
                            "segment_id": segment_id,
                            "exact_text": exact_text,
                        })
                    original_locked_segments = [
                        {
                            "segment_id": item.get("segment_id"),
                            "exact_text": item.get("exact_text"),
                        }
                        for item in original_segments
                        if isinstance(item, dict)
                    ]
                    if submitted_segments != original_locked_segments:
                        return self.fail(
                            "官方模板台词已锁定，只能原样确认",
                            409,
                        )
                    original_visual_brief = str(
                        run.get("selected_script_original_visual_brief")
                        or script_visual_brief(original_candidate)
                    ).strip()
                    if visual_brief != original_visual_brief:
                        return self.fail(
                            "官方模板画面结构已锁定，只能原样确认",
                            409,
                        )
                    dialogue_updates = json.loads(json.dumps(
                        original_segments,
                        ensure_ascii=False,
                    ))
                    visual_brief = original_visual_brief
                    revised_candidate = json.loads(json.dumps(
                        original_candidate,
                        ensure_ascii=False,
                    ))
                else:
                    try:
                        from services.ad_script_generator_service import (
                            revise_campaign_script_dialogue,
                        )
                        revised_candidate = revise_campaign_script_dialogue(
                            original_candidate=json.loads(json.dumps(
                                original_candidate,
                                ensure_ascii=False,
                            )),
                            dialogue_updates=json.loads(json.dumps(
                                dialogue_updates,
                                ensure_ascii=False,
                            )),
                            locked_scope=locked_scope,
                            visual_brief=visual_brief,
                        )
                    except ImportError:
                        return self.fail(
                            "脚本修改服务尚未就绪，请稍后重试",
                            503,
                        )
                    except (TypeError, ValueError) as exc:
                        return self.fail(str(exc), 400)
                if not isinstance(revised_candidate, dict):
                    return self.fail("脚本修改服务没有返回完整脚本", 502)
                selected_script_id = str(
                    run.get("selected_script_id") or ""
                ).strip()
                revised_script_id = str(
                    revised_candidate.get("candidate_id")
                    or selected_script_id
                ).strip()
                if revised_script_id != selected_script_id:
                    return self.fail(
                        "脚本修改结果改变了稳定标识，请重新尝试",
                        409,
                    )
                revised_candidate["candidate_id"] = selected_script_id
                revised_hash = script_snapshot_hash(revised_candidate)
                with LOCK:
                    if (
                        run.get("status") != "awaiting_script_edit"
                        or run.get("selected_script_hash") != original_hash
                    ):
                        return self.fail(
                            "脚本已经发生变化，请刷新后重新确认",
                            409,
                        )
                    record = next(
                        (
                            item for item in DB.get("ad_ideas", [])
                            if item.get("id") == run.get("idea_record_id")
                            and item.get("user_id") == run.get("user_id")
                            and item.get("store_id") == run.get("store_id")
                        ),
                        None,
                    )
                    ideas = (
                        ((record or {}).get("ideas_json") or {}).get("ideas")
                    )
                    selected_index = run.get("selected_script_index")
                    if (
                        not isinstance(ideas, list)
                        or not isinstance(selected_index, int)
                        or selected_index < 0
                        or selected_index >= len(ideas)
                    ):
                        return self.fail(
                            "正式脚本记录已失效，请重新生成",
                            409,
                        )
                    run_snapshot = json.loads(json.dumps(
                        run,
                        ensure_ascii=False,
                    ))
                    record_snapshot = json.loads(json.dumps(
                        record,
                        ensure_ascii=False,
                    ))
                    existing_preview = next(
                        (
                            item for item in DB.get("ad_previews", [])
                            if item.get("creation_run_id") == run["id"]
                            and item.get("user_id") == run["user_id"]
                        ),
                        None,
                    )
                    preview_snapshot = (
                        json.loads(json.dumps(
                            existing_preview,
                            ensure_ascii=False,
                        ))
                        if existing_preview else None
                    )
                    ideas[selected_index] = json.loads(json.dumps(
                        revised_candidate,
                        ensure_ascii=False,
                    ))
                    record["selected_idea_index"] = selected_index
                    record["updated_at"] = now()
                    run["selected_script_snapshot"] = json.loads(json.dumps(
                        revised_candidate,
                        ensure_ascii=False,
                    ))
                    run["selected_script_hash"] = revised_hash
                    run["script_dialogue_segments"] = json.loads(json.dumps(
                        dialogue_updates,
                        ensure_ascii=False,
                    ))
                    run["script_visual_brief"] = visual_brief
                    run["script_edit_confirmed_at"] = now()
                    run["selection_confirmed"] = True
                    if existing_preview is not None:
                        existing_preview["script_json"] = json.loads(
                            json.dumps(
                                revised_candidate.get("script_json") or {},
                                ensure_ascii=False,
                            )
                        )
                        existing_preview["status"] = "draft"
                        existing_preview["plan_id"] = None
                        existing_preview["updated_at"] = now()
                    update_creation_run(
                        run,
                        "resolving_assets",
                        required_action=None,
                        error_code=None,
                        error_message=None,
                        retryable_stage=None,
                    )
                    try:
                        save_db(DB)
                    except Exception:
                        run.clear()
                        run.update(run_snapshot)
                        record.clear()
                        record.update(record_snapshot)
                        if (
                            existing_preview is not None
                            and preview_snapshot is not None
                        ):
                            existing_preview.clear()
                            existing_preview.update(preview_snapshot)
                        return self.fail(
                            "脚本修改结果保存失败，请重试",
                            500,
                        )
            elif action == "cancel":
                if run.get("status") == "cancelled":
                    response = public_creation_run_response(run, self)
                    return self.send_json({
                        **response,
                        "idempotent_replay": True,
                        "message": "任务已停止",
                        "cancellation": {
                            "status": "cancelled",
                            "message": "任务已停止",
                            "coin_refunded": bool(
                                (response.get("job") or {}).get(
                                    "coin_refunded"
                                )
                            ),
                        },
                    })
                if run.get("job_id"):
                    try:
                        cancelled_job, refunded_now = cancel_unsubmitted_video_job(
                            run["job_id"],
                            user["id"],
                            body.get("reason") or "用户取消当前视频制作",
                        )
                    except CreationRunStageError as exc:
                        return self.send_json({
                            "error": str(exc),
                            "error_code": exc.code,
                            **exc.payload,
                        }, exc.status)
                    try:
                        sync_script_import_batch_for_job(
                            cancelled_job["id"]
                        )
                    except Exception as sync_exc:
                        print(
                            "[script-import] 取消任务后推进队列失败："
                            f"{str(sync_exc)[:200]}",
                            file=sys.stderr,
                        )
                    response = public_creation_run_response(run, self)
                    return self.send_json({
                        **response,
                        "cancelled_job_id": cancelled_job.get("id"),
                        "coin_refunded": bool(
                            cancelled_job.get("coin_refunded")
                        ),
                        "message": "任务已停止",
                        "cancellation": {
                            "status": "cancelled",
                            "message": (
                                f"任务已停止，本次{BILLING_NAME}已退回"
                                if refunded_now else "任务已停止"
                            ),
                            "coin_refunded": bool(
                                cancelled_job.get("coin_refunded")
                            ),
                        },
                    })
                if run.get("status") == "success":
                    cancelability = creation_run_cancelability(run)
                    return self.send_json({
                        "error": cancelability["message"],
                        "error_code": cancelability["code"],
                        "cancelability": cancelability,
                    }, 409)
                script_batch = script_batch_for_creation_run(run)
                if (
                    script_batch
                    and not script_batch.get("idea_record_id")
                    and script_batch.get("status")
                    in (
                        "queued",
                        "generating",
                        "validating",
                        "awaiting_retry",
                        "ready_fallback",
                    )
                ):
                    cancel_idea_batch(
                        script_batch["id"],
                        db=DB,
                        lock=LOCK,
                        persist=save_db,
                        now=now,
                        reason="用户取消本组脚本并准备重新生成",
                    )
                with LOCK:
                    # The coordinator treats this terminal state as a
                    # cooperative stop signal.  `_persist_creation_run` never
                    # permits an older worker to revive it afterward.
                    run["cancel_requested"] = True
                    run["cancel_requested_at"] = now()
                    run["required_action"] = None
                    run["cancel_reason"] = str(
                        body.get("reason") or "用户放弃当前创作要求"
                    ).strip()[:200]
                    run["cancelled_at"] = now()
                    update_creation_run(run, "cancelled")
                    save_db(DB)
                response = public_creation_run_response(run, self)
                return self.send_json({
                    **response,
                    "message": "任务已停止",
                    "cancellation": {
                        "status": "cancelled",
                        "message": "任务已停止，尚未提交视频平台",
                        "coin_refunded": False,
                    },
                })
            elif action == "resume":
                if run.get("status") == "awaiting_confirmation":
                    required_action = run.get("required_action") or {}
                    confirmation_stage = required_action.get("stage", "video")
                    ceiling_field = (
                        "max_script_coin_cost"
                        if confirmation_stage == "script"
                        else "max_video_coin_cost"
                    )
                    try:
                        ceiling = int(
                            body.get(
                                ceiling_field,
                                body.get("max_coin_cost", 0),
                            ) or 0
                        )
                    except (TypeError, ValueError):
                        return self.fail("费用确认上限格式无效")
                    required = int(
                        run.get(
                            "script_coin_cost_snapshot"
                            if confirmation_stage == "script"
                            else "coin_cost_snapshot"
                        ) or 0
                    )
                    if ceiling < required:
                        return self.fail(
                            (
                                f"本次脚本预计需要 {required} {BILLING_NAME}"
                                if confirmation_stage == "script"
                                else f"本次视频预计需要 {required} {BILLING_NAME}"
                            ),
                            409,
                        )
                    with LOCK:
                        run.setdefault("billing_authorization", {})[
                            ceiling_field
                        ] = ceiling
                        run["billing_authorization"]["confirmed_at"] = now()
                        run["required_action"] = None
                        update_creation_run(
                            run,
                            "generating_scripts"
                            if confirmation_stage == "script"
                            else "submitting",
                        )
                        save_db(DB)
                elif run.get("status") == "awaiting_materials":
                    if not run.get("locked_facts_snapshot"):
                        return self.fail("请重新创建任务以锁定最新团购资料", 409)
                    asset_plan_snapshot = (
                        run.get("asset_plan_snapshot")
                        if isinstance(
                            run.get("asset_plan_snapshot"), dict,
                        )
                        else {}
                    )
                    raw_bindings = body.get("asset_bindings")
                    if isinstance(raw_bindings, list):
                        raw_bindings = {
                            "confirmed": True,
                            "bindings": raw_bindings,
                        }
                    elif isinstance(raw_bindings, dict):
                        raw_bindings = {
                            **raw_bindings,
                            "confirmed": raw_bindings.get(
                                "confirmed", True,
                            ),
                        }
                    expected_run_revision = str(
                        body.get("run_revision")
                        or run.get("updated_at")
                        or ""
                    ).strip()
                    try:
                        selected_profile = model_profile_for_id(
                            run.get("model_profile_id")
                        )
                        normalized_bindings = normalize_asset_bindings(
                            asset_plan_snapshot,
                            raw_bindings,
                            assets=DB.get("assets", []),
                            store_id=run.get("store_id"),
                            max_reference_images=selected_profile.get(
                                "max_reference_images", 1,
                            ),
                        )
                        single_task = (
                            asset_plan_snapshot.get("generation_mode")
                            == "single_task"
                        )
                        material_selection = (
                            None if single_task else
                            _material_selection_from_asset_bindings(
                                asset_plan_snapshot,
                                normalized_bindings,
                            )
                        )
                        prepared_role_references = (
                            _prepare_creation_role_references(
                                run,
                                body.get("role_references"),
                                normalized_bindings,
                            )
                        )
                        with LOCK:
                            if (
                                run.get("status") != "awaiting_materials"
                                or str(run.get("updated_at") or "").strip()
                                != expected_run_revision
                            ):
                                return self.fail(
                                    "素材确认状态已经变化，请刷新页面后查看最新进度",
                                    409,
                                )
                            run_snapshot = json.loads(json.dumps(
                                run, ensure_ascii=False,
                            ))
                            created_voice_records = []
                            created_voice_targets = []
                            try:
                                (
                                    role_references_snapshot,
                                    created_voice_records,
                                    created_voice_targets,
                                ) = _materialize_creation_role_references(
                                    run,
                                    user,
                                    prepared_role_references,
                                )
                                bind_creation_run_presenter(
                                    run,
                                    normalized_bindings,
                                )
                                run["asset_bindings_snapshot"] = (
                                    json.loads(json.dumps(
                                        normalized_bindings,
                                        ensure_ascii=False,
                                    ))
                                )
                                run["role_references_snapshot"] = (
                                    role_references_snapshot
                                )
                                if material_selection is not None:
                                    run["material_selection_snapshot"] = (
                                        json.loads(json.dumps(
                                            material_selection,
                                            ensure_ascii=False,
                                        ))
                                    )
                                run["required_action"] = None
                                update_creation_run(run, "resolving_assets")
                                save_db(DB)
                            except Exception:
                                run.clear()
                                run.update(run_snapshot)
                                for record in created_voice_records:
                                    if record in DB.get(
                                        "script_reference_audio", []
                                    ):
                                        DB["script_reference_audio"].remove(
                                            record
                                        )
                                for target in created_voice_targets:
                                    target.unlink(missing_ok=True)
                                raise
                    except (
                        CreationRunStageError,
                        VoiceAssetError,
                        OSError,
                        TypeError,
                        ValueError,
                    ) as exc:
                        status = (
                            exc.status
                            if isinstance(exc, CreationRunStageError)
                            else 500 if isinstance(exc, OSError) else 400
                        )
                        return self.fail(str(exc), status)
                else:
                    return self.fail("当前任务不需要继续确认", 409)
            else:
                if run.get("job_id"):
                    if run.get("error_code") == "reference_image_privacy_rejected":
                        return self.send_json({
                            "error": (
                                "原参考图包含人物或个人信息，不能原样重试。"
                                "请返回确认信息，只保留无人物门店场景图。"
                            ),
                            "error_code": "reference_image_privacy_rejected",
                            "required_action": {
                                "type": "edit_script_materials",
                                "message": "返回确认信息并移除人物参考图",
                            },
                        }, 409)
                    with LOCK:
                        job = next(
                            (
                                item for item in DB.get("jobs", [])
                                if item.get("id") == run.get("job_id")
                                and item.get("user_id") == user["id"]
                            ),
                            None,
                        )
                        if not job:
                            return self.fail("视频任务已失效，不能重试", 409)
                        if video_job_submission_is_ambiguous(job):
                            return self.send_json(
                                seedance_submission_ambiguous_payload(job),
                                409,
                            )
                        failed_shots = [
                            shot for shot in job.get("shot_jobs", [])
                            if shot.get("status") == "failed"
                        ]
                        composition_retry = bool(
                            job.get("failure_stage") == "composing"
                            and job.get("shot_jobs")
                            and all(
                                shot.get("status") == "success"
                                for shot in job.get("shot_jobs", [])
                            )
                        )
                        if not failed_shots and not composition_retry:
                            return self.fail(
                                "视频已经在处理，或当前没有可恢复步骤", 409,
                            )
                        if any(
                            shot.get("status") == "generating"
                            for shot in job.get("shot_jobs", [])
                        ):
                            return self.fail("这条视频正在重新生成，请稍候", 409)
                        if (
                            job.get("coin_refunded")
                            and not body.get("confirm_recharge")
                        ):
                            return self.send_json({
                                "error": (
                                    f"这条视频已退回{BILLING_NAME}，"
                                    "请确认重新扣点后再尝试"
                                ),
                                "error_code": "retry_recharge_required",
                                "coin_cost": int(job.get("coin_cost") or 0),
                                "required_action": {
                                    "type": "confirm_retry_charge",
                                    "message": "确认重新扣点并生成失败镜头",
                                },
                            }, 409)
                        job_snapshot = json.loads(json.dumps(
                            job, ensure_ascii=False,
                        ))
                        run_snapshot = json.loads(json.dumps(
                            run, ensure_ascii=False,
                        ))
                        balance_before = int(user.get("coin_balance", 0))
                        transaction_count = len(DB["coin_transactions"])
                        if job.get("coin_refunded"):
                            try:
                                spend_coins(
                                    user,
                                    int(job.get("coin_cost") or 0),
                                    "退款任务确认重试",
                                    "video_job_retry",
                                    job["id"],
                                )
                            except ValueError as exc:
                                return self.fail(str(exc), 409)
                            job["coin_refunded"] = False
                            job["refund_reason"] = None
                        try:
                            validate_job_presenter_lock(job)
                            for shot in failed_shots:
                                validate_job_presenter_lock(job, shot)
                                shot["status"] = "queued"
                                shot["error"] = None
                                shot["provider_job_id"] = None
                                shot["retry_count"] = int(
                                    shot.get("retry_count") or 0
                                ) + 1
                            job.update({
                                "status": "queued",
                                "error_message": None,
                                "failure_stage": None,
                                "finished_at": None,
                            })
                            update_creation_run(
                                run,
                                "submitted",
                                error_code=None,
                                error_message=None,
                                retryable_stage=None,
                                required_action=None,
                                finished_at=None,
                            )
                            _reopen_script_import_batch_for_run(run)
                            save_db(DB)
                        except Exception:
                            job.clear()
                            job.update(job_snapshot)
                            run.clear()
                            run.update(run_snapshot)
                            user["coin_balance"] = balance_before
                            del DB["coin_transactions"][transaction_count:]
                            return self.fail(
                                "重试状态保存失败，请稍后再试", 500,
                            )
                    threading.Thread(
                        target=process_job,
                        args=(job["id"],),
                        daemon=True,
                    ).start()
                    return self.send_json(
                        public_creation_run_response(run, self), 202,
                    )
                if run.get("status") != "failed":
                    return self.fail("当前任务不需要重试", 409)
                stale_script_batch = (
                    script_batch_for_creation_run(run)
                    if not run.get("idea_record_id")
                    else None
                )
                if (
                    stale_script_batch
                    and stale_script_batch.get("status")
                    in (
                        "queued",
                        "generating",
                        "validating",
                        "awaiting_retry",
                        "ready_fallback",
                    )
                ):
                    cancel_idea_batch(
                        stale_script_batch["id"],
                        db=DB,
                        lock=LOCK,
                        persist=save_db,
                        now=now,
                        reason="用户重新生成整组脚本",
                    )
                with LOCK:
                    failed_stage = str(run.get("retryable_stage") or "")
                    if run.get("idea_record_id"):
                        next_status = (
                            "selecting_script"
                            if run.get("selected_script_index") is None
                            else "resolving_assets"
                        )
                    else:
                        run["script_attempt"] = int(
                            run.get("script_attempt") or 1
                        ) + 1
                        run["script_batch_id"] = None
                        next_status = "generating_scripts"
                    run["error_code"] = None
                    run["error_message"] = None
                    run["retryable_stage"] = None
                    run["required_action"] = None
                    run["finished_at"] = None
                    if failed_stage == "planning_video":
                        run["planning_auto_retry_count"] = 0
                        run["planning_diagnostic"] = None
                    update_creation_run(run, next_status)
                    _reopen_script_import_batch_for_run(run)
                    save_db(DB)
            start_creation_run(
                run["id"],
                advance=process_creation_run,
                runtime_scope_key=RUNTIME_SCOPE_TOKEN,
            )
            return self.send_json(public_creation_run_response(run, self), 202)
        if path == "/api/script-batches":
            raw_request_id = str(body.get("request_id", "")).strip()
            active_store = store_for(user["id"])
            replay = (
                batch_for_request(DB, user["id"], active_store["id"], raw_request_id)
                if active_store and raw_request_id
                else None
            )
            if replay:
                if replay.get("flow_type") != "local_campaign":
                    return self.fail("这个请求标识已被其他创作任务使用", 409)
                return self.send_json({
                    "batch": public_idea_batch_with_record(replay),
                    "free_refresh": free_refresh_status(user),
                    "idempotent_replay": True,
                })
            try:
                context = resolve_campaign_batch_context(user, body)
            except (IdeaBatchRequestError, TypeError, ValueError) as exc:
                status = exc.status if isinstance(exc, IdeaBatchRequestError) else 400
                return self.fail(str(exc), status)
            replay = batch_for_request(
                DB, user["id"], context["store_id"], context["request_id"],
            )
            if replay:
                if replay.get("flow_type") != "local_campaign":
                    return self.fail("这个请求标识已被其他创作任务使用", 409)
                return self.send_json({
                    "batch": public_idea_batch_with_record(replay),
                    "free_refresh": free_refresh_status(user),
                    "idempotent_replay": True,
                })
            with LOCK:
                replay = batch_for_request(
                    DB, user["id"], context["store_id"], context["request_id"],
                )
                if replay:
                    if replay.get("flow_type") != "local_campaign":
                        return self.fail("这个请求标识已被其他创作任务使用", 409)
                    return self.send_json({
                        "batch": public_idea_batch_with_record(replay),
                        "free_refresh": free_refresh_status(user),
                        "idempotent_replay": True,
                    })
                active = active_batch_for(DB, user["id"])
                if active:
                    if active.get("flow_type") != "local_campaign":
                        return self.send_json(
                            {
                                "error": "已有一项高级创作任务正在处理，请先回到高级创作完成或等待结束",
                                "active_flow": "legacy",
                            },
                            409,
                        )
                    return self.send_json({
                        "error": "已有一组脚本正在生成或等待处理",
                        "active_batch_id": active["id"],
                        "batch": public_idea_batch_with_record(active),
                    }, 409)
                batch_id = next_id(DB["ad_idea_batches"])
                created_at = now()
                locked_scope = {
                    key: value
                    for key, value in context.items()
                    if key not in (
                        "request_id",
                        "user_id",
                        "store_id",
                        "scope_key",
                        "base_scope_key",
                        "billing_authorization",
                    )
                }
                batch = {
                    "id": batch_id,
                    "flow_type": "local_campaign",
                    "request_id": context["request_id"],
                    "user_id": user["id"],
                    "store_id": context["store_id"],
                    "scope_key": context["scope_key"],
                    "base_scope_key": context["base_scope_key"],
                    "video_goal": context["video_goal"],
                    "ad_kind": context["ad_kind"],
                    "presenter_mode": context["presenter_mode"],
                    "presenter_preference": context["presenter_preference"],
                    "creation_mode": context["creation_mode"],
                    "target_duration": context["target_duration"],
                    "content_mode": context.get("content_mode"),
                    "offer_id": context["offer_id"],
                    "creation_run_id": context.get("creation_run_id"),
                    "script_pack_type": context.get("script_pack_type"),
                    "platform": context["platform"],
                    "focuses": list(context["focuses"]),
                    "creative_module_ids": [],
                    "creative_chat_id": None,
                    "status": "queued",
                    "candidates": [
                        {
                            "candidate_id": f"script-{index}-{secrets.token_hex(4)}",
                            "route_id": route["route_id"],
                            "direction_type": route["direction_type"],
                            "visual_route_id": route.get(
                                "visual_route_id"
                            ),
                            "visual_route_name": route.get(
                                "visual_route_name"
                            ),
                            "cta_route_id": route.get("cta_route_id"),
                            "cta_route_name": route.get("cta_route_name"),
                            "display_order": (
                                index
                                if context.get("script_pack_type")
                                == MASSAGE_C_END_SCRIPT_PACK
                                else None
                            ),
                            "status": "queued",
                            "result": None,
                            "result_source": None,
                            "failure_category": None,
                            "failure_message": None,
                            "retryable": False,
                            "attempt_count": 0,
                            "elapsed_ms": None,
                            "request_id": "",
                            "provider_request_id": "",
                            "input_tokens": 0,
                            "output_tokens": 0,
                            "total_tokens": 0,
                            "created_at": created_at,
                            "updated_at": created_at,
                        }
                        for index, route in enumerate(
                            campaign_candidate_specs(context), 1,
                        )
                    ],
                    "idea_record_id": None,
                    "billing_status": "reserved",
                    "billing_authorization": context["billing_authorization"],
                    "locked_scope": locked_scope,
                    "warning": None,
                    "created_at": created_at,
                    "updated_at": created_at,
                    "completed_at": None,
                }
                DB["ad_idea_batches"].append(batch)
                try:
                    save_db(DB)
                except Exception:
                    DB["ad_idea_batches"].remove(batch)
                    return self.fail(
                        "脚本批次创建失败，本次没有扣点或消耗免费次数",
                        500,
                    )
            start_idea_batch(
                batch["id"],
                db=DB,
                lock=LOCK,
                persist=save_db,
                generate_candidate=generate_batch_candidate,
                finalize_batch=finalize_idea_batch,
                now=now,
                max_workers=configured_batch_concurrency(
                    text_llm_config().get("max_concurrency", 2)
                ),
                runtime_scope_key=RUNTIME_SCOPE_TOKEN,
            )
            return self.send_json({
                "batch": public_idea_batch_with_record(batch),
                "free_refresh": free_refresh_status(user),
            }, 202)
        if path == "/api/ad-idea-batches":
            raw_request_id = str(body.get("request_id", "")).strip()
            active_store = store_for(user["id"])
            replay = (
                batch_for_request(DB, user["id"], active_store["id"], raw_request_id)
                if active_store and raw_request_id
                else None
            )
            if replay:
                if replay.get("flow_type") == "local_campaign":
                    return self.fail("这个请求标识已被其他创作任务使用", 409)
                return self.send_json(
                    {
                        "batch": public_idea_batch_with_record(replay),
                        "free_refresh": free_refresh_status(user),
                        "idempotent_replay": True,
                    }
                )
            try:
                context = resolve_idea_batch_context(user, body)
            except IdeaBatchRequestError as exc:
                return self.fail(str(exc), exc.status)
            replay = batch_for_request(
                DB, user["id"], context["store_id"], context["request_id"],
            )
            if replay:
                if replay.get("flow_type") == "local_campaign":
                    return self.fail("这个请求标识已被其他创作任务使用", 409)
                return self.send_json(
                    {
                        "batch": public_idea_batch_with_record(replay),
                        "free_refresh": free_refresh_status(user),
                        "idempotent_replay": True,
                    }
                )
            with LOCK:
                replay = batch_for_request(
                    DB, user["id"], context["store_id"], context["request_id"],
                )
                if replay:
                    if replay.get("flow_type") == "local_campaign":
                        return self.fail("这个请求标识已被其他创作任务使用", 409)
                    return self.send_json(
                        {
                            "batch": public_idea_batch_with_record(replay),
                            "free_refresh": free_refresh_status(user),
                            "idempotent_replay": True,
                        }
                    )
                active = active_batch_for(DB, user["id"])
                if active:
                    if active.get("flow_type") == "local_campaign":
                        return self.send_json(
                            {
                                "error": "已有一组团购脚本正在处理，请先回到团购创建页完成或等待结束",
                                "active_flow": "local_campaign",
                            },
                            409,
                        )
                    return self.send_json(
                        {
                            "error": "已有一组创意方案正在生成或等待处理",
                            "active_batch_id": active["id"],
                            "batch": public_idea_batch_with_record(active),
                        },
                        409,
                    )
                batch_id = next_id(DB["ad_idea_batches"])
                created_at = now()
                locked_scope = {
                    key: value
                    for key, value in context.items()
                    if key
                    not in (
                        "request_id",
                        "user_id",
                        "store_id",
                        "scope_key",
                        "base_scope_key",
                        "billing_authorization",
                    )
                }
                batch = {
                    "id": batch_id,
                    "request_id": context["request_id"],
                    "user_id": user["id"],
                    "store_id": context["store_id"],
                    "scope_key": context["scope_key"],
                    "base_scope_key": context["base_scope_key"],
                    "video_goal": context["video_goal"],
                    "ad_kind": context["ad_kind"],
                    "presenter_mode": context["presenter_mode"],
                    "presenter_preference": context.get("presenter_preference", "auto"),
                    "creation_mode": context["creation_mode"],
                    "target_duration": context["target_duration"],
                    "creative_module_ids": list(context["creative_module_ids"]),
                    "creative_chat_id": context["creative_chat_id"],
                    "status": "queued",
                    "candidates": [
                        {
                            "candidate_id": f"candidate-{index}-{secrets.token_hex(4)}",
                            "route_id": route["route_id"],
                            "direction_type": route["direction_type"],
                            "display_order": None,
                            "status": "queued",
                            "result": None,
                            "result_source": None,
                            "failure_category": None,
                            "failure_message": None,
                            "retryable": False,
                            "attempt_count": 0,
                            "elapsed_ms": None,
                            "request_id": "",
                            "provider_request_id": "",
                            "input_tokens": 0,
                            "output_tokens": 0,
                            "total_tokens": 0,
                            "created_at": created_at,
                            "updated_at": created_at,
                        }
                        for index, route in enumerate(IDEA_CANDIDATE_ROUTES, 1)
                    ],
                    "idea_record_id": None,
                    "billing_status": "reserved",
                    "billing_authorization": context["billing_authorization"],
                    "locked_scope": locked_scope,
                    "warning": None,
                    "created_at": created_at,
                    "updated_at": created_at,
                    "completed_at": None,
                }
                DB["ad_idea_batches"].append(batch)
                state = idea_goal_state_for(
                    user["id"],
                    context["store_id"],
                    context["video_goal"],
                    context["ad_kind"],
                    True,
                    context["presenter_mode"],
                    context["creation_mode"],
                    context["target_duration"],
                    context["creative_module_ids"],
                    context.get("presenter_preference"),
                )
                state.update(
                    {
                        "active_batch_id": batch["id"],
                        "creative_chat_id": context["creative_chat_id"],
                        "updated_at": now(),
                    }
                )
                try:
                    save_db(DB)
                except Exception:
                    DB["ad_idea_batches"].remove(batch)
                    state["active_batch_id"] = None
                    return self.fail("创意批次创建失败，本次没有扣点或消耗免费次数", 500)
            start_idea_batch(
                batch["id"],
                db=DB,
                lock=LOCK,
                persist=save_db,
                generate_candidate=generate_batch_candidate,
                finalize_batch=finalize_idea_batch,
                now=now,
                max_workers=configured_batch_concurrency(
                    text_llm_config().get("max_concurrency", 2)
                ),
                runtime_scope_key=RUNTIME_SCOPE_TOKEN,
            )
            return self.send_json(
                {
                    "batch": public_idea_batch_with_record(batch),
                    "free_refresh": free_refresh_status(user),
                },
                202,
            )
        match = re.match(
            r"/api/(ad-idea-batches|script-batches)/(\d+)/candidates/([A-Za-z0-9_-]+)/retry$",
            path,
        )
        if match:
            batch = next(
                (
                    item
                    for item in DB.get("ad_idea_batches", [])
                    if item.get("id") == int(match.group(2))
                    and item.get("user_id") == user["id"]
                ),
                None,
            )
            if not batch_matches_route(batch, match.group(1)):
                return self.fail(
                    "脚本批次不存在"
                    if match.group(1) == "script-batches" else "创意批次不存在",
                    404,
                )
            if batch.get("idea_record_id"):
                return self.fail("这组方案已经保存，不能再重试内部候选", 409)
            candidate = next(
                (
                    item
                    for item in batch.get("candidates", [])
                    if item.get("candidate_id") == match.group(3)
                ),
                None,
            )
            if not candidate:
                return self.fail("创意候选不存在", 404)
            if candidate.get("status") not in ("failed", "ready_fallback"):
                return self.fail("只有失败或备用方案可以单独重试", 409)
            started = retry_idea_batch_candidate(
                batch["id"],
                candidate["candidate_id"],
                db=DB,
                lock=LOCK,
                persist=save_db,
                generate_candidate=generate_batch_candidate,
                finalize_batch=finalize_idea_batch,
                now=now,
                runtime_scope_key=RUNTIME_SCOPE_TOKEN,
            )
            if not started:
                return self.fail("这条方案已经在重试", 409)
            linked_run = next(
                (
                    item for item in DB.get("creation_runs", [])
                    if item.get("user_id") == user["id"]
                    and (
                        item.get("id") == batch.get("creation_run_id")
                        or item.get("script_batch_id") == batch.get("id")
                    )
                ),
                None,
            )
            if (
                linked_run
                and not linked_run.get("job_id")
                and not linked_run.get("idea_record_id")
                and linked_run.get("status") != "cancelled"
            ):
                with LOCK:
                    update_creation_run(
                        linked_run,
                        "generating_scripts",
                        error_code=None,
                        error_message=None,
                        retryable_stage=None,
                        finished_at=None,
                        required_action=None,
                    )
                    batch["creation_run_id"] = linked_run["id"]
                    save_db(DB)
                start_creation_run(
                    linked_run["id"],
                    advance=process_creation_run,
                    runtime_scope_key=RUNTIME_SCOPE_TOKEN,
                )
            return self.send_json(
                {
                    "batch": public_idea_batch_with_record(batch),
                    "run": (
                        public_creation_run_response(linked_run, self)
                        if linked_run else None
                    ),
                },
                202,
            )
        match = re.match(
            r"/api/(ad-idea-batches|script-batches)/(\d+)/keep-fallback$",
            path,
        )
        if match:
            batch = next(
                (
                    item
                    for item in DB.get("ad_idea_batches", [])
                    if item.get("id") == int(match.group(2))
                    and item.get("user_id") == user["id"]
                ),
                None,
            )
            if not batch_matches_route(batch, match.group(1)):
                return self.fail(
                    "脚本批次不存在"
                    if match.group(1) == "script-batches" else "创意批次不存在",
                    404,
                )
            if batch.get("idea_record_id"):
                record = next(
                    (
                        item
                        for item in DB.get("ad_ideas", [])
                        if item.get("id") == batch.get("idea_record_id")
                    ),
                    None,
                )
                return self.send_json(
                    {
                        "batch": public_idea_batch_with_record(batch),
                        "idea_record": public_idea_record(record) if record else None,
                        "idempotent_replay": True,
                    }
                )
            if batch.get("status") != "ready_fallback":
                return self.fail("当前批次没有可保留的备用草稿", 409)
            try:
                outcome = finalize_idea_batch(batch["id"], True)
            except ValueError as exc:
                return self.fail(str(exc), 409)
            if not outcome.get("idea_record_id"):
                with LOCK:
                    batch.update(
                        {
                            "status": outcome.get("status", "awaiting_retry"),
                            "warning": outcome.get("warning"),
                            "updated_at": now(),
                        }
                    )
                    save_db(DB)
                return self.send_json(
                    {
                        "error": outcome.get("warning") or "整组方案仍需处理",
                        "batch": public_idea_batch_with_record(batch),
                    },
                    409,
                )
            with LOCK:
                batch.update(
                    {
                        "status": "ready_fallback",
                        "idea_record_id": outcome.get("idea_record_id"),
                        "billing_status": outcome.get("billing_status", "free_fallback"),
                        "completed_at": now(),
                        "updated_at": now(),
                    }
                )
                save_db(DB)
            record = next(
                (
                    item
                    for item in DB["ad_ideas"]
                    if item.get("id") == batch.get("idea_record_id")
                ),
                None,
            )
            state = None
            if batch.get("flow_type") != "local_campaign":
                state = idea_goal_state_for(
                    batch["user_id"],
                    batch["store_id"],
                    (batch.get("locked_scope") or {}).get("video_goal", "project_ad"),
                    (batch.get("locked_scope") or {}).get("ad_kind", "project"),
                    False,
                    (batch.get("locked_scope") or {}).get("presenter_mode", "platform"),
                    (batch.get("locked_scope") or {}).get("creation_mode", "standard"),
                    (batch.get("locked_scope") or {}).get("target_duration", 30),
                    (batch.get("locked_scope") or {}).get("creative_module_ids", []),
                    (batch.get("locked_scope") or {}).get("presenter_preference"),
                )
            return self.send_json(
                {
                    "batch": public_idea_batch_with_record(batch),
                    "idea_record": public_idea_record(record) if record else None,
                    "state": public_idea_goal_state(state),
                    "free_refresh": free_refresh_status(user),
                },
                201,
            )
        if path == "/api/creative-chats":
            if user["role"] != "merchant":
                return self.fail("仅商家可创建创意共创", 403)
            store = store_for(user["id"])
            if not store:
                return self.fail("请先完善门店资料")
            video_goal = str(body.get("video_goal", "project_ad")).strip()
            if video_goal not in ("ip_building", "project_ad", "store_traffic"):
                return self.fail("请选择有效的视频方向")
            ad_kind = normalized_ad_kind(video_goal, body.get("ad_kind", "project"))
            if ad_kind not in ("product", "project"):
                return self.fail("请选择产品广告或项目广告")
            try:
                presenter_mode = normalize_presenter_mode(body.get("presenter_mode", "platform"))
                presenter_preference = normalize_presenter_preference(
                    body.get("presenter_preference"), presenter_mode,
                )
            except ValueError as exc:
                return self.fail(str(exc))
            if video_goal == "ip_building" and presenter_preference == "none":
                return self.fail("人物 IP 必须使用固定品牌人物，不能选择无人出镜")
            try:
                module_ids = normalize_creative_module_ids(
                    body.get("creative_module_ids", body.get("module_ids", []))
                )
                target_duration = normalize_target_duration(body.get("target_duration", 30))
            except ValueError as exc:
                return self.fail(str(exc))
            if body.get("target_duration") not in (None, ""):
                try:
                    requested_duration = int(body.get("target_duration"))
                except (TypeError, ValueError):
                    requested_duration = 0
                if requested_duration not in (20, 30, 40):
                    return self.fail("创意视频时长只能选择 20、30 或 40 秒")
            object_name = str(body.get("object_name") or store.get("main_project") or "到店体验").strip()[:160]
            object_description = str(body.get("object_description", "")).strip()[:2000]
            seed_card = body.get("creative_card") if isinstance(body.get("creative_card"), dict) else None
            card = default_creative_card(store, module_ids, target_duration, object_name, seed_card)
            created = now()
            module_titles = [item.get("title", "") for item in modules_by_ids(module_ids)]
            welcome = (
                f"我们先围绕“{' × '.join(module_titles) if module_titles else '开放式创意'}”共创一条"
                f" {target_duration} 秒方案。你可以先告诉我：想保留什么、想改什么，或者直接说“再野一点”。"
            )
            chat = {
                "id": next_id(DB["creative_chats"]),
                "user_id": user["id"],
                "store_id": store["id"],
                "creation_mode": "creative",
                "video_goal": video_goal,
                "ad_kind": ad_kind,
                "presenter_mode": presenter_mode,
                "presenter_preference": presenter_preference,
                "target_duration": target_duration,
                "creative_module_ids": module_ids,
                "object_name": object_name,
                "object_description": object_description,
                "locked_facts": {
                    "store_name": str(store.get("name", "")).strip(),
                    "industry": str(store.get("industry", "")).strip(),
                    "main_project": str(store.get("main_project", "")).strip(),
                    "object_name": object_name,
                    "object_description": object_description,
                    "presenter_preference": presenter_preference,
                },
                "messages": [{"id": 1, "role": "assistant", "content": welcome, "source": "local", "created_at": created}],
                "versions": [{
                    "id": 1,
                    "creative_card": card,
                    "source": "initial",
                    "status": "applied",
                    "created_at": created,
                    "applied_at": created,
                }],
                "creative_card": card,
                "applied_version_id": 1,
                "pending_card": None,
                "pending_version_id": None,
                "phase": "ideation",
                "status": "active",
                "created_at": created,
                "updated_at": created,
            }
            with LOCK:
                chat["id"] = next_id(DB["creative_chats"])
                DB["creative_chats"].append(chat)
                state = idea_goal_state_for(
                    user["id"], store["id"], video_goal, ad_kind, True, presenter_mode,
                    "creative", target_duration, module_ids,
                    presenter_preference,
                )
                state.update({
                    "creative_chat_id": chat["id"],
                    "creative_module_ids": module_ids,
                    "creation_mode": "creative",
                    "target_duration": target_duration,
                    "updated_at": now(),
                })
                save_db(DB)
            return self.send_json({
                "chat": public_creative_chat(chat),
                "state": public_idea_goal_state(state),
                "creative_card": chat.get("creative_card"),
                "pending_card": chat.get("pending_card"),
                "version": json.loads(json.dumps(chat["versions"][0], ensure_ascii=False)),
                "billing": {"coin_cost": 0, "reason": "creative_chat_free"},
            }, 201)
        match = re.match(r"/api/creative-chats/(\d+)/messages$", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可使用创意共创", 403)
            store = store_for(user["id"])
            chat = creative_chat_for(user["id"], (store or {}).get("id"), match.group(1))
            if not chat:
                return self.fail("创意共创记录不存在", 404)
            content = str(body.get("content") or body.get("message") or "").strip()
            if not content:
                return self.fail("请先写下你想怎么调整创意")
            if len(content) > 4000:
                return self.fail("单条共创消息不能超过 4000 字")
            created = now()
            with LOCK:
                user_message = {
                    "id": max([item.get("id", 0) for item in chat.get("messages", [])], default=0) + 1,
                    "role": "user",
                    "content": content,
                    "created_at": created,
                }
                chat.setdefault("messages", []).append(user_message)
                chat["updated_at"] = created
                save_db(DB)
            reply, card, source, warning = generate_chat_turn(store or {}, chat, content)
            with LOCK:
                # Ownership and active-store isolation are rechecked after the
                # external model call so a store switch cannot attach the reply
                # to another merchant context.
                current_store = store_for(user["id"])
                current = creative_chat_for(user["id"], (current_store or {}).get("id"), chat["id"])
                if not current:
                    return self.fail("当前门店已经切换，请重新打开创意共创", 409)
                assistant_message = {
                    "id": max([item.get("id", 0) for item in current.get("messages", [])], default=0) + 1,
                    "role": "assistant",
                    "content": reply,
                    "source": source,
                    "warning": warning or "",
                    "created_at": now(),
                }
                current.setdefault("messages", []).append(assistant_message)
                for saved_version in current.get("versions", []):
                    if saved_version.get("status") == "pending":
                        saved_version["status"] = "saved"
                version = {
                    "id": max([item.get("id", 0) for item in current.get("versions", [])], default=0) + 1,
                    "creative_card": card,
                    "source": source,
                    "status": "pending",
                    "based_on_message_id": user_message["id"],
                    "created_at": now(),
                }
                current.setdefault("versions", []).append(version)
                current["pending_card"] = card
                current["pending_version_id"] = version["id"]
                current["updated_at"] = now()
                save_db(DB)
            return self.send_json({
                "chat": public_creative_chat(current),
                "assistant_message": assistant_message,
                "creative_card": current.get("creative_card"),
                "pending_card": current.get("pending_card"),
                "version": version,
                "billing": {"coin_cost": 0, "reason": "creative_chat_free"},
            })
        match = re.match(r"/api/creative-chats/(\d+)/apply$", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可应用创意版本", 403)
            store = store_for(user["id"])
            chat = creative_chat_for(user["id"], (store or {}).get("id"), match.group(1))
            if not chat:
                return self.fail("创意共创记录不存在", 404)
            with LOCK:
                try:
                    version = apply_creative_chat_version(chat, body.get("version_id"))
                except ValueError as exc:
                    return self.fail(str(exc), 404 if "不存在" in str(exc) else 400)
                state = sync_applied_creative_chat(chat)
                save_db(DB)
            return self.send_json({
                "chat": public_creative_chat(chat),
                "state": public_idea_goal_state(state),
                "creative_card": chat.get("creative_card"),
                "pending_card": chat.get("pending_card"),
                "version": json.loads(json.dumps(version, ensure_ascii=False)),
                "billing": {"coin_cost": 0, "reason": "creative_chat_free"},
            })
        match = re.match(r"/api/creative-chats/(\d+)/versions/(\d+)/restore$", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可恢复创意版本", 403)
            store = store_for(user["id"])
            chat = creative_chat_for(user["id"], (store or {}).get("id"), match.group(1))
            if not chat:
                return self.fail("创意共创记录不存在", 404)
            with LOCK:
                try:
                    version = apply_creative_chat_version(chat, match.group(2))
                except ValueError as exc:
                    return self.fail(str(exc), 404 if "不存在" in str(exc) else 400)
                state = sync_applied_creative_chat(chat)
                save_db(DB)
            return self.send_json({
                "chat": public_creative_chat(chat),
                "state": public_idea_goal_state(state),
                "creative_card": chat.get("creative_card"),
                "pending_card": chat.get("pending_card"),
                "version": json.loads(json.dumps(version, ensure_ascii=False)),
                "billing": {"coin_cost": 0, "reason": "creative_chat_free"},
            })
        if path == "/api/admin/text-model/diagnose":
            if user["role"] != "admin":
                return self.fail("仅管理员可运行文本模型诊断", 403)
            result = diagnose_text_model()
            safe_result = {
                key: result.get(key)
                for key in (
                    "status", "request_id", "attempt_id", "attempt_count", "provider",
                    "base_url", "model", "timeout_seconds", "max_attempts", "elapsed_ms",
                    "http_status", "provider_request_id", "error_category", "retryable", "sample_valid",
                )
                if key in result
            }
            with LOCK:
                entry = {
                    "id": next_id(DB["text_model_diagnostics"]),
                    "user_id": user["id"],
                    **safe_result,
                    "created_at": now(),
                }
                DB["text_model_diagnostics"].append(entry)
                del DB["text_model_diagnostics"][:-50]
                save_db(DB)
            return self.send_json({"diagnostic": entry})
        if path == "/api/portrait-verifications":
            if user["role"] != "merchant":
                return self.fail("仅商家可提交真人认证申请", 403)
            raw_store_id = body.get("store_id")
            if raw_store_id not in (None, ""):
                try:
                    requested_store_id = int(raw_store_id)
                except (TypeError, ValueError):
                    return self.fail("门店编号无效")
                store = next(
                    (
                        item for item in DB.get("stores", [])
                        if item.get("id") == requested_store_id
                        and item.get("user_id") == user["id"]
                    ),
                    None,
                )
            else:
                store = store_for(user["id"])
            if not store:
                return self.fail("请先选择有效门店")
            person_asset_id = int(body.get("person_asset_id", 0) or 0)
            asset = next((
                a for a in DB["assets"]
                if a.get("id") == person_asset_id and a.get("store_id") == store["id"] and a.get("kind") == "person"
            ), None)
            if not asset:
                return self.fail("请选择当前门店的有效人物素材")
            if asset.get("is_platform_asset"):
                return self.fail("平台预置人物不需要申请真人认证")
            if asset.get("volcengine_asset_id"):
                return self.fail("这个人物已经绑定火山素材，可以直接使用")
            if not body.get("consent_confirmed"):
                return self.fail("请确认由出镜本人扫码，并已取得人物素材使用授权")
            created = now()
            with LOCK:
                # Re-check and allocate the id under the same lock so a double
                # click or request retry cannot create duplicate active cases.
                asset = next((
                    a for a in DB["assets"]
                    if a.get("id") == person_asset_id and a.get("store_id") == store["id"] and a.get("kind") == "person"
                ), None)
                if not asset:
                    return self.fail("人物素材已失效，请刷新页面", 409)
                active = next((
                    x for x in DB["portrait_verifications"]
                    if x.get("person_asset_id") == asset["id"] and x.get("status") in ("pending", "qr_ready", "submitted")
                ), None)
                if active:
                    return self.fail("这个人物已有进行中的认证申请")
                item = {
                    "id": next_id(DB["portrait_verifications"]),
                    "user_id": user["id"],
                    "store_id": store["id"],
                    "person_asset_id": asset["id"],
                    "subject_name": str(body.get("subject_name", "")).strip() or asset.get("name", "未命名人物"),
                    "merchant_note": str(body.get("merchant_note", "")).strip()[:500],
                    "operator_note": "",
                    "status": "pending",
                    "verification_url": "",
                    "qr_image_url": "",
                    "consent_confirmed": True,
                    "consent_confirmed_at": created,
                    "created_at": created,
                    "updated_at": created,
                }
                DB["portrait_verifications"].append(item)
                try:
                    save_db(DB)
                except Exception:
                    # The request is not real until it is durable.  Roll back
                    # the in-memory append so a retry is not blocked by a
                    # ghost "active" verification after a disk failure.
                    if item in DB["portrait_verifications"]:
                        DB["portrait_verifications"].remove(item)
                    return self.fail("认证申请保存失败，请稍后重试", 500)
            return self.send_json(public_portrait_verification(item), 201)
        match = re.match(r"/api/portrait-verifications/(\d+)/submitted$", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可确认本人已扫码", 403)
            with LOCK:
                item = next((
                    x for x in DB["portrait_verifications"]
                    if x.get("id") == int(match.group(1)) and x.get("user_id") == user["id"]
                ), None)
                if not item:
                    return self.fail("认证申请不存在", 404)
                if item.get("status") != "qr_ready":
                    return self.fail("管理员还未准备好认证二维码")
                item["status"] = "submitted"
                item["merchant_submitted_at"] = now()
                item["updated_at"] = now()
                save_db(DB)
            return self.send_json(public_portrait_verification(item))
        if path == "/api/debug/runs":
            if not debug_allowed(user):
                return self.fail("无权访问调试画布", 403)
            store = next((s for s in DB["stores"] if s["id"] == int(body.get("store_id", 0) or 0)), None)
            if not store:
                return self.fail("请选择调试门店")
            person = debug_asset(body.get("person_asset_id"), "person", store["id"])
            scene = debug_asset(body.get("scene_asset_id"), "scene", store["id"])
            product = debug_asset(body.get("product_asset_id"), "product", store["id"])
            run = {
                "id": next_id(DB["debug_runs"]),
                "user_id": user["id"],
                "store_id": store["id"],
                "title": str(body.get("title") or f"{store.get('name', '门店')} 调试 {now()}").strip(),
                "model_profile_id": str(body.get("model_profile_id") or "seedance-2.0"),
                "person_asset_id": person["id"] if person else None,
                "scene_asset_id": scene["id"] if scene else None,
                "product_asset_id": product["id"] if product else None,
                "object_name": str(body.get("object_name") or store.get("main_project") or "").strip(),
                "object_description": str(body.get("object_description") or "").strip(),
                "generation_versions": {
                    "legacy_idea_rules": "skills/store-ad-script-generator/SKILL.md",
                    "massage_script_contract": (
                        "services/massage_script_contract.json"
                    ),
                    "storyboard_prompt": (
                        "services/local_life_storyboard_service.py"
                    ),
                },
                "input_snapshot": {"store": store, "person": person, "scene": scene, "product": product},
                "idea_outputs": {},
                "selected_idea": None,
                "script_json": None,
                "prompt_compilation": {},
                "api_payloads": [],
                "shot_results": [],
                "labels": [],
                "created_at": now(),
                "updated_at": now(),
            }
            with LOCK:
                DB["debug_runs"].append(run)
                add_debug_event(run, "run_created", body, run)
                save_db(DB)
            return self.send_json({"run": public_debug_run(run)}, 201)
        match = re.match(r"/api/debug/runs/(\d+)/(ideas|script|compile|payload|shot)$", path)
        if match:
            if not debug_allowed(user):
                return self.fail("无权访问调试画布", 403)
            run = next((r for r in DB["debug_runs"] if r["id"] == int(match.group(1)) and (user["role"] == "admin" or r.get("user_id") == user["id"])), None)
            if not run:
                return self.fail("调试记录不存在", 404)
            action = match.group(2)
            store = debug_store_for(run)
            person = debug_asset(run.get("person_asset_id"), "person", run.get("store_id"))
            scene = debug_asset(run.get("scene_asset_id"), "scene", run.get("store_id"))
            product = debug_asset(run.get("product_asset_id"), "product", run.get("store_id"))
            if not store:
                return self.fail("调试门店不存在")
            started = time.time()
            if action == "ideas":
                outputs = {}
                goals = ("ip_building", "project_ad", "store_traffic")

                def build_goal_ideas(goal):
                    ideas_json, source, warning = generate_ad_ideas(
                        store,
                        "project",
                        run.get("object_name") or store.get("main_project") or "到店体验",
                        run.get("object_description") or "",
                        person,
                        scene,
                        product,
                        goal,
                    )
                    return goal, ideas_json, source, warning

                with ThreadPoolExecutor(max_workers=len(goals)) as executor:
                    for goal, ideas_json, source, warning in executor.map(build_goal_ideas, goals):
                        outputs[goal] = {"ideas_json": ideas_json, "planner_source": source, "planner_warning": warning}
                with LOCK:
                    run["idea_outputs"] = outputs
                    add_debug_event(run, "idea_generation", {"goals": list(outputs)}, outputs, "mixed", "", (time.time() - started) * 1000)
                    save_db(DB)
                return self.send_json({"run": public_debug_run(run)})
            if action == "script":
                video_goal = str(body.get("video_goal") or "project_ad")
                idea_index = int(body.get("idea_index", 0) or 0)
                goal_pack = (run.get("idea_outputs") or {}).get(video_goal) or {}
                ideas = ((goal_pack.get("ideas_json") or {}).get("ideas") or [])
                if not ideas:
                    return self.fail("请先生成这个方向的方案")
                selected_idea = ideas[min(max(idea_index, 0), len(ideas) - 1)]
                template_id = selected_idea.get("recommended_template") or body.get("ad_template_id") or "refuse_to_sell"
                script_json, source, warning = generate_ad_script(
                    store,
                    person,
                    scene,
                    str(body.get("creative_brief") or run.get("object_description") or "").strip(),
                    template_id,
                    video_goal,
                    product,
                    selected_idea,
                )
                needs_product = "product" in (selected_idea.get("required_assets") or [])
                seedance_compilation = compile_seedance20_ad(script_json, bool(scene), bool(product and needs_product))
                payloads = seedance_payload_preview(run, seedance_compilation)
                with LOCK:
                    run["selected_idea"] = {"video_goal": video_goal, "idea_index": idea_index, "idea": selected_idea}
                    run["script_json"] = script_json
                    run["prompt_compilation"] = {"seedance-2.0": seedance_compilation}
                    run["api_payloads"] = payloads
                    add_debug_event(run, "script_generation", {"video_goal": video_goal, "idea_index": idea_index}, {
                        "script_json": script_json,
                        "asset_plan": asset_plan,
                        "seedance_compilation": seedance_compilation,
                        "api_payloads": payloads,
                    }, source, warning, (time.time() - started) * 1000)
                    save_db(DB)
                return self.send_json({"run": public_debug_run(run)})
            if action == "compile":
                script_json = run.get("script_json")
                if not script_json:
                    return self.fail("请先生成脚本")
                selected_debug_idea = ((run.get("selected_idea") or {}).get("idea") or {})
                needs_product = "product" in (selected_debug_idea.get("required_assets") or [])
                seedance_compilation = compile_seedance20_ad(script_json, bool(scene), bool(product and needs_product))
                payloads = seedance_payload_preview(run, seedance_compilation)
                with LOCK:
                    run["prompt_compilation"] = {"seedance-2.0": seedance_compilation}
                    run["api_payloads"] = payloads
                    add_debug_event(run, "prompt_compile", {}, run["prompt_compilation"], "local", "", (time.time() - started) * 1000)
                    save_db(DB)
                return self.send_json({"run": public_debug_run(run)})
            if action == "payload":
                compilation = (run.get("prompt_compilation") or {}).get("seedance-2.0")
                if not compilation:
                    return self.fail("请先编译 Seedance 提示词")
                payloads = seedance_payload_preview(run, compilation)
                with LOCK:
                    run["api_payloads"] = payloads
                    add_debug_event(run, "api_payload_preview", {}, payloads, "local", "", (time.time() - started) * 1000)
                    save_db(DB)
                return self.send_json({"run": public_debug_run(run)})
            if action == "shot":
                shot_order = int(body.get("shot_order", 1) or 1)
                payload = next((p for p in run.get("api_payloads") or [] if int(p.get("shot_order") or 0) == shot_order), None)
                if not payload:
                    return self.fail("请先生成该镜头的 API payload")
                compilation = (run.get("prompt_compilation") or {}).get("seedance-2.0") or {}
                request_item = next((item for item in compilation.get("requests", []) if int(item.get("shot_order") or 0) == shot_order), None)
                source_shot = next((item for item in (run.get("script_json") or {}).get("shots", []) if int(item.get("order") or 0) == shot_order), None)
                if not request_item or not source_shot:
                    return self.fail("这个镜头的脚本或提示词不存在，请重新编译")
                profile = model_profile_for_id(run.get("model_profile_id"))
                needs_product = any(item.get("role") == "产品或仪器" for item in request_item.get("input", {}).get("media", []))
                readiness = seedance_reference_readiness(
                    profile,
                    person,
                    scene,
                    product if needs_product else None,
                    needs_product,
                    require_scene=bool(run.get("scene_asset_id")),
                    verify_remote=True,
                )
                if not readiness["ready"]:
                    missing = "；".join(item["label"] + item["message"] for item in readiness["checks"] if not item["ready"])
                    return self.fail(f"暂时无法生成调试镜头：{missing}")
                with LOCK:
                    # Re-read the mutable run while holding the lock.  Two tabs
                    # submitting the same shot must share the active result,
                    # otherwise both requests would call the real provider.
                    run = next((
                        item for item in DB["debug_runs"]
                        if item["id"] == int(match.group(1))
                        and (user["role"] == "admin" or item.get("user_id") == user["id"])
                    ), None)
                    if not run:
                        return self.fail("调试记录不存在", 404)
                    active_result = next((
                        item for item in run.get("shot_results", [])
                        if int(item.get("shot_order") or 0) == shot_order
                        and item.get("status") in ("queued", "generating")
                    ), None)
                    if active_result:
                        return self.send_json({
                            "run": public_debug_run(run),
                            "result": active_result,
                            "idempotent_replay": True,
                        })
                    result = {
                        "id": next_id(run.get("shot_results") or []),
                        "shot_order": shot_order,
                        "order": shot_order,
                        "duration": int(request_item.get("duration") or source_shot.get("duration") or 10),
                        "dialogue": source_shot.get("dialogue", ""),
                        "prompt": request_item.get("input", {}).get("prompt", ""),
                        "negative_prompt": request_item.get("input", {}).get("negative_prompt", ""),
                        "use_product_reference": needs_product,
                        "status": "queued",
                        "provider_task_id": None,
                        "result_url": "",
                        "note": "已提交 Seedance 单镜头调试任务；调试账号不扣商家光影点。",
                        "created_at": now(),
                    }
                    run.setdefault("shot_results", []).append(result)
                    run["updated_at"] = now()
                    submitted_event = add_debug_event(run, "shot_generation_submitted", {"shot_order": shot_order}, result, "seedance", "", (time.time() - started) * 1000)
                    try:
                        save_db(DB)
                    except Exception:
                        run["shot_results"].remove(result)
                        if submitted_event in DB["debug_events"]:
                            DB["debug_events"].remove(submitted_event)
                        return self.fail("调试镜头保存失败，请稍后重试", 500)
                try:
                    threading.Thread(target=process_debug_shot, args=(run["id"], result["id"]), daemon=True).start()
                except Exception as exc:
                    with LOCK:
                        result.update({"status": "failed", "error": f"后台任务启动失败：{str(exc)[:160]}", "finished_at": now()})
                        run["updated_at"] = now()
                        add_debug_event(run, "shot_generation_failed", {"shot_order": shot_order}, result, "local", result["error"])
                        save_db(DB)
                    return self.fail("调试镜头后台任务启动失败，请稍后重试", 500)
                return self.send_json({"run": public_debug_run(run), "result": result})
        if path == "/api/billing/orders":
            if user["role"] != "merchant":
                return self.fail("管理员不能购买商家套餐")
            if trial_mode_enabled():
                return self.fail("现场试用期间不能自助充值，请联系平台管理员分配试用点数", 403)
            order_type = str(body.get("type", "package")).strip()
            if order_type == "package":
                item = package_by_id(body.get("item_id"))
            elif order_type == "membership":
                item = membership_by_id(body.get("item_id"))
            else:
                item = None
            if not item or int(item.get("price", 0) or 0) <= 0:
                return self.fail("请选择有效的充值包或会员")
            test_paid = body.get("test_paid") is True
            if test_paid and not test_payments_enabled():
                return self.fail("模拟支付没有开启，请提交订单后等待管理员确认到账", 403)
            with LOCK:
                user_snapshot = json.loads(json.dumps(user, ensure_ascii=False))
                transaction_count = len(DB["coin_transactions"])
                order = create_paid_order(user, order_type, item)
                order["pay_channel"] = "test" if test_paid else "manual"
                if test_paid:
                    mark_order_paid(order)
                try:
                    save_db(DB)
                except Exception:
                    if order in DB["billing_orders"]:
                        DB["billing_orders"].remove(order)
                    user.clear()
                    user.update(user_snapshot)
                    del DB["coin_transactions"][transaction_count:]
                    return self.fail("订单保存失败，请稍后重试", 500)
            return self.send_json({"order": public_order(order), "user": public_user(user)}, 201)
        match = re.match(r"/api/admin/billing-orders/(\d+)/mark-paid$", path)
        if match and user["role"] == "admin":
            order = next((x for x in DB["billing_orders"] if x["id"] == int(match.group(1))), None)
            if not order:
                return self.fail("订单不存在", 404)
            with LOCK:
                owner = next((item for item in DB["users"] if item["id"] == order["user_id"]), None)
                order_snapshot = json.loads(json.dumps(order, ensure_ascii=False))
                owner_snapshot = json.loads(json.dumps(owner, ensure_ascii=False)) if owner else None
                transaction_count = len(DB["coin_transactions"])
                try:
                    mark_order_paid(order, user["id"])
                except ValueError as exc:
                    return self.fail(str(exc))
                try:
                    save_db(DB)
                except Exception:
                    order.clear()
                    order.update(order_snapshot)
                    if owner and owner_snapshot:
                        owner.clear()
                        owner.update(owner_snapshot)
                    del DB["coin_transactions"][transaction_count:]
                    return self.fail("订单到账状态保存失败，请稍后重试", 500)
            return self.send_json(public_order(order))
        if path == "/api/stores":
            if user["role"] != "merchant":
                return self.fail("管理员不能创建门店", 403)
            name = str(body.get("name", "")).strip() or "新门店"
            try:
                profile = normalized_store_profile(body, include_defaults=True)
            except ValueError as exc:
                return self.fail(str(exc))
            with LOCK:
                existing, ambiguous = match_existing_store_identity(
                    name,
                    body.get("city"),
                    [
                        item for item in DB["stores"]
                        if item.get("user_id") == user["id"]
                    ],
                )
                if ambiguous:
                    return self.fail(
                        "已经存在多个同名同城门店，请先删除重复门店",
                        409,
                    )
                if existing:
                    previous_active_store_id = user.get("active_store_id")
                    user["active_store_id"] = existing["id"]
                    try:
                        save_db(DB)
                    except Exception:
                        if previous_active_store_id is None:
                            user.pop("active_store_id", None)
                        else:
                            user["active_store_id"] = previous_active_store_id
                        return self.fail("门店切换失败，请稍后重试", 500)
                    return self.send_json({
                        **existing,
                        "reused_existing": True,
                    })
                store = {
                    "id": next_id(DB["stores"]),
                    "user_id": user["id"],
                    "name": name,
                    "industry": str(body.get("industry", "美业")).strip() or "美业",
                    "city": str(body.get("city", "")).strip(),
                    "main_project": str(body.get("main_project", "")).strip(),
                    "description": str(body.get("description", "")).strip(),
                    **profile,
                    "created_at": now(),
                }
                DB["stores"].append(store)
                user["active_store_id"] = store["id"]
                ensure_platform_assets_for_store(DB, store)
                save_db(DB)
            return self.send_json(store, 201)
        if path == "/api/store-offers":
            if user["role"] != "merchant":
                return self.fail("仅商家可创建团购项目", 403)
            store = store_for(user["id"])
            if not store:
                return self.fail("请先完善门店资料")
            try:
                normalized = normalized_store_offer(body)
            except ValueError as exc:
                return self.fail(str(exc))
            created_at = now()
            offer = {
                "id": next_id(DB["store_offers"]),
                "store_id": store["id"],
                **normalized,
                "version": 1,
                "status": "active",
                "created_at": created_at,
                "updated_at": created_at,
            }
            with LOCK:
                offer["id"] = next_id(DB["store_offers"])
                DB["store_offers"].append(offer)
                try:
                    save_db(DB)
                except Exception:
                    DB["store_offers"].remove(offer)
                    return self.fail("团购项目保存失败，请稍后重试", 500)
            return self.send_json(offer, 201)
        match = re.match(r"/api/stores/(\d+)/switch$", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("管理员不能切换门店", 403)
            store = next((s for s in DB["stores"] if s["id"] == int(match.group(1)) and s["user_id"] == user["id"]), None)
            if not store:
                return self.fail("门店不存在", 404)
            with LOCK:
                user["active_store_id"] = store["id"]
                save_db(DB)
            return self.send_json({"store": store})
        if path == "/api/ad-script-previews":
            if user["role"] != "merchant":
                return self.fail("管理员不能创建商家广告")
            store = store_for(user["id"])
            if not store:
                return self.fail("请先完善门店资料")
            try:
                creation_run_id = int(body.get("creation_run_id") or 0) or None
            except (TypeError, ValueError):
                return self.fail("一键成片任务标识无效")
            try:
                idea_id = int(body.get("idea_id") or 0)
            except (TypeError, ValueError):
                return self.fail("广告想法标识无效")
            owner_run = None
            if creation_run_id:
                owner_run = next(
                    (
                        item for item in DB.get("creation_runs", [])
                        if item.get("id") == creation_run_id
                        and item.get("user_id") == user["id"]
                    ),
                    None,
                )
                if not owner_run:
                    return self.fail("一键成片任务不存在", 404)
                run_store = store_by_id(owner_run.get("store_id"))
                if not run_store or run_store.get("user_id") != user["id"]:
                    return self.fail("一键成片门店资料不存在", 404)
                store = run_store
                expected_idea_id = int(
                    owner_run.get("idea_record_id") or 0
                )
                if not expected_idea_id or idea_id != expected_idea_id:
                    return self.fail(
                        "广告想法与一键成片任务不匹配",
                        409,
                    )
                if owner_run.get("selection_confirmed") is not True:
                    return self.fail(
                        "请先在一键成片流程中确认脚本",
                        409,
                    )
                existing_preview = next(
                    (
                        item for item in DB.get("ad_previews", [])
                        if item.get("creation_run_id") == creation_run_id
                        and item.get("user_id") == user["id"]
                    ),
                    None,
                )
                if existing_preview:
                    if (
                        int(existing_preview.get("creation_run_id") or 0)
                        != creation_run_id
                        or int(existing_preview.get("idea_id") or 0)
                        != expected_idea_id
                    ):
                        return self.fail(
                            "脚本预览与一键成片任务不匹配",
                            409,
                        )
                    if owner_run.get("status") not in {
                        "resolving_assets", "awaiting_materials",
                        "planning_video", "awaiting_confirmation",
                        "submitting", "submitted", "success", "failed",
                    }:
                        return self.fail(
                            "当前一键成片阶段不能读取脚本预览",
                            409,
                        )
                    try:
                        validate_schema_five_presenter_contract(
                            owner_run,
                            presenter_mode=existing_preview.get(
                                "presenter_mode"
                            ),
                            person_asset_id=existing_preview.get(
                                "person_asset_id"
                            ),
                        )
                    except CreationRunStageError as exc:
                        return self.fail(str(exc), exc.status)
                    return self.send_json({
                        **public_ad_preview(existing_preview),
                        "idempotent_replay": True,
                    })
                if owner_run.get("status") != "resolving_assets":
                    return self.fail(
                        "当前一键成片阶段不能创建脚本预览",
                        409,
                    )
            store_input = {
                "name": str(
                    body.get("store_name") or store.get("name") or ""
                ).strip(),
                "industry": str(
                    body.get("industry") or store.get("industry") or ""
                ).strip(),
                "city": str(
                    body.get("city") or store.get("city") or ""
                ).strip(),
                "main_project": str(
                    body.get("main_offer")
                    or store.get("main_project")
                    or ""
                ).strip(),
            }
            if (
                owner_run
                and owner_run.get("source_type") == "script_import"
                and not store_input["main_project"]
            ):
                # A confirmed imported script may be a store-introduction
                # video with no offer.  The generic preview route still needs
                # an internal object label, but it must not turn into an
                # invented project, price, duration, or customer promise.
                store_input["main_project"] = (
                    store_input["industry"] or "门店到店服务"
                )
            if not store_input["name"] or not store_input["industry"] or not store_input["main_project"]:
                return self.fail("请填写门店名称、行业和主推项目")
            try:
                presenter_mode = normalize_presenter_mode(body.get("presenter_mode"), body.get("person_asset_id"))
            except ValueError as exc:
                return self.fail(str(exc))
            material_binding_deferred = not any(
                body.get(key) for key in (
                    "person_asset_id", "scene_asset_id", "product_asset_id",
                )
            )
            presenter_preference = str(
                body.get("presenter_preference") or ""
            ).strip().lower()
            if not presenter_preference:
                presenter_preference = (
                    "none" if presenter_mode == "none"
                    else presenter_mode if not material_binding_deferred
                    else "auto"
                )
            if presenter_preference not in ("auto", "platform", "own", "none"):
                return self.fail("人物偏好只能选择智能匹配、平台人物、商家真人或无人出镜")
            person = next((a for a in DB["assets"] if a["id"] == int(body.get("person_asset_id", 0) or 0) and a["store_id"] == store["id"] and a["kind"] == "person"), None)
            scene = next((a for a in DB["assets"] if a["id"] == int(body.get("scene_asset_id", 0) or 0) and a["store_id"] == store["id"] and a["kind"] == "scene"), None)
            product = next((a for a in DB["assets"] if a["id"] == int(body.get("product_asset_id", 0) or 0) and a["store_id"] == store["id"] and a["kind"] == "product"), None)
            if owner_run and int(owner_run.get("schema_version") or 0) >= 5:
                try:
                    person = validate_schema_five_presenter_contract(
                        owner_run,
                        presenter_mode=presenter_mode,
                        person_asset_id=body.get("person_asset_id"),
                    )
                except CreationRunStageError as exc:
                    return self.fail(str(exc), exc.status)
                presenter_mode = owner_run.get("presenter_mode") or "none"
                presenter_preference = (
                    presenter_mode
                    if presenter_mode in ("platform", "own", "none")
                    else "auto"
                )
                # CreationRun locks the person now, while scene/product binding
                # still happens in the following planning step.
                material_binding_deferred = True
            selected_idea = None
            idea_record = None
            needs_product = False
            needs_scene = False
            creation_mode = normalize_creation_mode(body.get("creation_mode", "standard"))
            target_duration = normalize_target_duration(body.get("target_duration", 30))
            creative_module_ids = []
            creative_card = None
            effective_video_goal = str(body.get("video_goal", "project_ad")).strip() or "project_ad"
            effective_ad_kind = normalized_ad_kind(effective_video_goal, body.get("ad_kind", "project"))
            effective_object_name = str(body.get("object_name") or body.get("main_offer") or store_input["main_project"]).strip()
            try:
                creative_chat_id = int(body.get("creative_chat_id", 0) or 0) or None
            except (TypeError, ValueError):
                return self.fail("创意共创记录标识无效")
            if idea_id:
                idea_record = next((x for x in DB["ad_ideas"] if x["id"] == idea_id and x["user_id"] == user["id"] and x.get("store_id") == store["id"]), None)
                if not idea_record:
                    return self.fail("广告想法不存在，请重新生成")
                linked_creation_run_id = int(
                    idea_record.get("creation_run_id") or 0
                )
                is_template_gallery_idea = bool(
                    idea_record.get("source_type") == "template_gallery"
                    or (owner_run or {}).get("source_type")
                    == "template_gallery"
                )
                protected_idea = bool(
                    is_template_gallery_idea or linked_creation_run_id
                )
                if protected_idea:
                    if (
                        not owner_run
                        or not creation_run_id
                        or linked_creation_run_id != creation_run_id
                        or int(owner_run.get("idea_record_id") or 0)
                        != idea_record["id"]
                        or owner_run.get("user_id") != idea_record.get(
                            "user_id"
                        )
                        or owner_run.get("store_id") != idea_record.get(
                            "store_id"
                        )
                    ):
                        return self.fail(
                            "广告想法必须通过关联的一键成片任务继续",
                            409,
                        )
                    if not isinstance(self, _InternalWorkflowHandler):
                        return self.fail(
                            "一键成片脚本预览只能由任务协调器创建",
                            409,
                        )
                record_goal = str(idea_record.get("video_goal", "project_ad")).strip() or "project_ad"
                record_kind = normalized_ad_kind(record_goal, idea_record.get("ad_kind"))
                record_object_name = str(idea_record.get("object_name") or store_input["main_project"]).strip()
                is_legacy_idea_record = (
                    "creation_mode" not in idea_record
                    or "target_duration" not in idea_record
                )
                try:
                    deferred_record_mode = bool(
                        owner_run
                        and idea_record.get("flow_type") == "local_campaign"
                        and str(
                            idea_record.get("presenter_mode") or ""
                        ).strip().lower() == "deferred"
                    )
                    if deferred_record_mode:
                        record_presenter_mode = str(
                            owner_run.get("presenter_mode") or "none"
                        ).strip().lower()
                    else:
                        record_presenter_mode = presenter_mode_for(
                            idea_record
                        )
                    record_presenter_preference = (
                        record_presenter_mode
                        if deferred_record_mode
                        else (
                            str(
                                idea_record.get(
                                    "presenter_preference"
                                ) or ""
                            ).strip().lower()
                            or (
                                "auto"
                                if (
                                    record_presenter_mode == "platform"
                                    and "creation_mode" in idea_record
                                    and "target_duration" in idea_record
                                )
                                else normalize_presenter_preference(
                                    None,
                                    record_presenter_mode,
                                )
                            )
                        )
                    )
                except ValueError as exc:
                    return self.fail(str(exc))
                if (
                    body.get("presenter_preference") not in (None, "")
                    and presenter_preference != record_presenter_preference
                ):
                    if (
                        is_legacy_idea_record
                        and presenter_preference == "auto"
                    ):
                        presenter_mode = record_presenter_mode
                        presenter_preference = record_presenter_preference
                    else:
                        return self.fail("广告想法与当前人物偏好不匹配", 409)
                if (
                    body.get("presenter_mode") in (None, "")
                    or (
                        is_legacy_idea_record
                        and str(body.get("presenter_preference") or "").strip().lower()
                        == "auto"
                    )
                ):
                    presenter_mode = record_presenter_mode
                if body.get("presenter_preference") in (None, ""):
                    presenter_preference = record_presenter_preference
                effective_video_goal = record_goal
                effective_ad_kind = record_kind
                effective_object_name = record_object_name
                store_input["main_project"] = record_object_name
                ideas = idea_record.get("ideas_json", {}).get("ideas", [])
                idea_index = int(body.get("idea_index", idea_record.get("selected_idea_index", 0)) or 0)
                if not ideas:
                    return self.fail("广告想法为空，请重新生成")
                if protected_idea and idea_index != int(
                    owner_run.get("selected_script_index")
                    if owner_run.get("selected_script_index") is not None
                    else -1
                ):
                    return self.fail(
                        "广告脚本与一键成片任务已确认选择不匹配",
                        409,
                    )
                idea_index = min(max(idea_index, 0), len(ideas) - 1)
                selected_idea = ideas[idea_index]
                frozen_script = (
                    owner_run.get("selected_script_snapshot")
                    if owner_run and isinstance(
                        owner_run.get("selected_script_snapshot"), dict,
                    )
                    else None
                )
                if is_template_gallery_idea and (
                    not frozen_script
                    or not str(
                        owner_run.get("selected_script_id") or ""
                    ).strip()
                    or not str(
                        owner_run.get("selected_script_hash") or ""
                    ).strip()
                ):
                    return self.fail(
                        "一键成片已确认脚本快照不完整",
                        409,
                    )
                if frozen_script:
                    expected_hash = str(
                        owner_run.get("selected_script_hash") or ""
                    ).strip()
                    if (
                        not expected_hash
                        or script_snapshot_hash(frozen_script)
                        != expected_hash
                    ):
                        return self.fail(
                            "选中的脚本快照校验失败，请重新生成",
                            409,
                        )
                    selected_idea = json.loads(json.dumps(
                        frozen_script, ensure_ascii=False,
                    ))
                creation_mode = normalize_creation_mode(idea_record.get("creation_mode", selected_idea.get("creation_mode", "standard")))
                target_duration = int(selected_idea.get("duration_tier") or idea_record.get("target_duration") or 30)
                creative_module_ids = list(idea_record.get("creative_module_ids") or selected_idea.get("creative_module_ids") or [])
                creative_chat_id = creative_chat_id or idea_record.get("creative_chat_id")
                creative_card = idea_record.get("creative_card") or selected_idea.get("creative_card")
                if creative_chat_id:
                    if creation_mode != "creative":
                        return self.fail("创意共创记录只能用于创意版", 409)
                    creative_chat = creative_chat_for(user["id"], store["id"], creative_chat_id)
                    if not creative_chat:
                        return self.fail("创意共创记录不存在", 404)
                    chat_modules = list(creative_chat.get("creative_module_ids") or [])
                    chat_duration = normalize_target_duration(creative_chat.get("target_duration", 30))
                    chat_goal = str(creative_chat.get("video_goal") or "project_ad").strip()
                    chat_kind = normalized_ad_kind(chat_goal, creative_chat.get("ad_kind"))
                    try:
                        chat_presenter_mode = normalize_presenter_mode(creative_chat.get("presenter_mode"))
                        chat_presenter_preference = normalize_presenter_preference(
                            creative_chat.get("presenter_preference"),
                            chat_presenter_mode,
                        )
                    except ValueError as exc:
                        return self.fail(str(exc), 409)
                    locked_facts = creative_chat.get("locked_facts") if isinstance(creative_chat.get("locked_facts"), dict) else {}
                    chat_object_name = str(
                        locked_facts.get("object_name") or creative_chat.get("object_name") or ""
                    ).strip()
                    request_object_name = str(body.get("object_name") or body.get("main_offer") or "").strip()
                    request_goal = str(body.get("video_goal") or "").strip()
                    request_kind = (
                        normalized_ad_kind(request_goal or record_goal, body.get("ad_kind"))
                        if body.get("ad_kind") not in (None, "") else record_kind
                    )
                    context_mismatch = (
                        chat_modules != creative_module_ids
                        or chat_duration != normalize_target_duration(target_duration)
                        or chat_goal != record_goal
                        or chat_kind != record_kind
                        or chat_presenter_mode != record_presenter_mode
                        or chat_presenter_preference != record_presenter_preference
                        or presenter_mode != chat_presenter_mode
                        or presenter_preference != chat_presenter_preference
                        or not chat_object_name
                        or chat_object_name != record_object_name
                        or (request_object_name and request_object_name != chat_object_name)
                        or (request_goal and request_goal != chat_goal)
                        or request_kind != chat_kind
                    )
                    if context_mismatch:
                        return self.fail("创意共创上下文已经变化，请重新打开当前方案", 409)
                    effective_video_goal = chat_goal
                    effective_ad_kind = chat_kind
                    effective_object_name = chat_object_name
                    presenter_mode = chat_presenter_mode
                    store_input.update({
                        "name": str(locked_facts.get("store_name") or store.get("name") or store_input["name"]).strip(),
                        "industry": str(locked_facts.get("industry") or store.get("industry") or store_input["industry"]).strip(),
                        "main_project": chat_object_name,
                    })
                    creative_card = creative_chat.get("creative_card") or creative_card
                    if isinstance(creative_card, dict):
                        selected_idea = dict(selected_idea)
                        selected_idea.update({
                            "title": creative_card.get("title") or selected_idea.get("title"),
                            "first_hook": creative_card.get("opening_hook") or selected_idea.get("first_hook"),
                            "visual_hook": creative_card.get("opening_hook") or selected_idea.get("visual_hook"),
                            "world_setting": creative_card.get("world_setting") or selected_idea.get("world_setting"),
                            "customer_tension": creative_card.get("conflict") or selected_idea.get("customer_tension"),
                            "product_role": creative_card.get("product_role") or selected_idea.get("product_role"),
                            "creative_card": creative_card,
                            "creative_module_ids": creative_module_ids,
                            "creation_mode": "creative",
                        })
                required_assets = selected_idea.get("required_assets") if isinstance(selected_idea.get("required_assets"), list) else []
                needs_product = "product" in required_assets
                needs_scene = "scene" in required_assets
                if needs_product and not product and not material_binding_deferred:
                    return self.fail("这个创意需要产品、仪器或道具素材")
                idea_record["selected_idea_index"] = idea_index
                idea_record["last_selected_at"] = now()
                if not is_legacy_idea_record:
                    state = idea_goal_state_for(
                        user["id"], store["id"], record_goal, record_kind, True, presenter_mode,
                        creation_mode, normalize_target_duration(target_duration), creative_module_ids,
                        idea_record.get("presenter_preference", presenter_preference),
                    )
                    state.update({
                        "idea_record_id": idea_record["id"],
                        "selected_idea_index": idea_index,
                        "creation_mode": creation_mode,
                        "target_duration": target_duration,
                        "creative_module_ids": creative_module_ids,
                        "creative_chat_id": creative_chat_id,
                        "updated_at": now(),
                    })
                body["ad_template_id"] = selected_idea.get("recommended_template") or body.get("ad_template_id")
                body["creative_brief"] = (
                    f"已选广告想法：{selected_idea.get('title', '')}。"
                    f"顾客矛盾：{selected_idea.get('customer_tension', '')}。"
                    f"核心宣传点：{selected_idea.get('core_selling_point', '')}。"
                    f"安全表达：{selected_idea.get('safe_expression', '')}。"
                    f"创意机制：{selected_idea.get('creative_mechanism', '')}。"
                    f"广告世界观：{selected_idea.get('world_setting', '')}。"
                    f"第一秒画面：{selected_idea.get('visual_hook', '')}。"
                    f"产品/项目角色：{selected_idea.get('product_role', '')}。"
                    f"前两秒钩子：{selected_idea.get('first_hook', '')}。"
                    f"用户补充：{str(body.get('creative_brief', '')).strip()}"
                )
            if effective_video_goal == "ip_building" and presenter_preference == "none":
                return self.fail("人物 IP 必须使用固定品牌人物，不能选择无人出镜")
            if presenter_mode == "none":
                person = None
                # The historical direct endpoint represented "no presenter"
                # as a product-only video.  A selected idea can now describe a
                # pure space/symbol narrative, so preserve the old mandatory
                # product rule only when no idea exists to declare real roles.
                if not idea_id:
                    needs_product = True
                if needs_product and not product and (
                    not material_binding_deferred or not idea_id
                ):
                    return self.fail("无人物出镜必须选择产品或仪器素材")
            elif not person and not material_binding_deferred:
                return self.fail("请选择有效的人物素材")
            semantic_person = person or (
                {
                    "name": "待确认品牌人物",
                    "description": "脚本阶段仅使用人物角色占位，生成前由用户确认具体人物",
                }
                if presenter_mode != "none" else None
            )
            semantic_scene = scene or (
                {
                    "name": "待确认场景策略",
                    "description": "脚本阶段判断使用真实门店、创意世界或摄影棚背景",
                }
                if not idea_id or needs_scene else None
            )
            semantic_product = product or (
                {
                    "name": effective_object_name,
                    "description": "脚本阶段仅使用产品角色占位，生成前由用户确认实物参考",
                }
                if needs_product else None
            )
            selected_campaign_script = (
                (selected_idea or {}).get("script_json")
                if (
                    isinstance(selected_idea, dict)
                    and (idea_record or {}).get("flow_type") == "local_campaign"
                )
                else None
            )
            if isinstance(selected_campaign_script, dict):
                script_json = json.loads(json.dumps(
                    selected_campaign_script, ensure_ascii=False,
                ))
                if (
                    script_json.get("presenter_mode") == "deferred"
                    and presenter_mode in ("platform", "own", "none")
                ):
                    # Resolve only the internal script-stage placeholder. The
                    # dialogue, beats and material requirements stay frozen.
                    script_json["presenter_mode"] = presenter_mode
                source = (
                    "fallback"
                    if (idea_record or {}).get("planner_result_type") == "fallback"
                    else "campaign_batch"
                )
                warning = (idea_record or {}).get("planner_warning")
            else:
                script_json, source, warning = generate_ad_script(
                    store_input,
                    semantic_person,
                    semantic_scene,
                    str(body.get("creative_brief", "")).strip(),
                    str(body.get("ad_template_id", "refuse_to_sell")).strip(),
                    effective_video_goal,
                    semantic_product,
                    selected_idea,
                    presenter_mode,
                )
            asset_plan = build_asset_plan(
                script_json,
                selected_idea=selected_idea,
                video_goal=effective_video_goal,
                ad_kind=effective_ad_kind,
                creation_mode=creation_mode,
                presenter_preference=presenter_preference,
            )
            if (
                owner_run
                and int(owner_run.get("schema_version") or 0) >= 5
                and owner_run.get("presenter_mode") == "none"
            ):
                presenter_mode = "none"
                presenter_preference = "none"
                person = None
                asset_plan["person"] = {
                    "level": "unused",
                    "requirement": "unused",
                    "strategy": "no_people",
                    "reason": "本次 CreationRun 已锁定不出镜，仅使用门店场景与画外音。",
                    "strategy_locked": True,
                }
                rows = asset_plan.get("per_shot_requirements") or []
                for row in rows:
                    roles = [
                        role for role in row.get("required_roles", [])
                        if role != "person"
                    ]
                    row["required_roles"] = roles
                    row["reference_roles"] = list(roles)
                    row["person_strategy"] = "no_people"
                    row["reason"] = "本镜不使用人物参考，仅按锁定的真实门店场景执行。"
                asset_plan["shots"] = json.loads(json.dumps(
                    rows, ensure_ascii=False,
                ))
                asset_plan["shot_asset_roles"] = [
                    {
                        "shot_order": row.get("shot_order"),
                        "use_person_reference": False,
                        "use_scene_reference": "scene" in row.get(
                            "required_roles", []
                        ),
                        "use_product_reference": "product" in row.get(
                            "required_roles", []
                        ),
                        "source_policy": row.get("source_policy"),
                        "reason": "本次任务已锁定不出镜。",
                    }
                    for row in rows
                ]
            if not material_binding_deferred and product and needs_product:
                # Compatibility for the pre-confirmation API: callers that
                # already supplied a concrete product expected that reference
                # to survive into a no-presenter plan even when an older script
                # omitted ``required_assets``.  Infer the affected shots from
                # their actual content instead of attaching the product to
                # every shot unconditionally.
                asset_plan["product"].update({
                    "level": "required",
                    "requirement": "required",
                    "reason": "旧调用已明确选择产品素材，含产品内容的镜头继续使用该参考。",
                })
                product_terms = (
                    "产品", "仪器", "商品", "包装", "瓶身", "膏体",
                    "精华", "面膜", "护理项目", "道具",
                )
                role_rows = asset_plan.get("per_shot_requirements") or []
                for index, row in enumerate(role_rows):
                    source_shot = (
                        (script_json.get("shots") or [])[index]
                        if index < len(script_json.get("shots") or [])
                        else {}
                    )
                    declared = source_shot.get("required_assets")
                    declared = declared if isinstance(declared, list) else []
                    shot_text = json.dumps(source_shot, ensure_ascii=False)
                    uses_product = (
                        "product" in declared
                        or any(term in shot_text for term in product_terms)
                    )
                    if uses_product:
                        roles = list(row.get("required_roles") or [])
                        if "product" not in roles:
                            roles.append("product")
                        row["required_roles"] = roles
                        row["reference_roles"] = list(roles)
                        row["product_requirement"] = "required"
                asset_plan["shots"] = json.loads(json.dumps(
                    role_rows, ensure_ascii=False,
                ))
                asset_plan["shot_asset_roles"] = [
                    {
                        "shot_order": row.get("shot_order"),
                        "use_person_reference": "person" in row.get("required_roles", []),
                        "use_scene_reference": "scene" in row.get("required_roles", []),
                        "use_product_reference": "product" in row.get("required_roles", []),
                        "reason": "仅发送本镜脚本明确需要的参考素材。",
                    }
                    for row in role_rows
                ]
            if not material_binding_deferred and not scene:
                asset_plan["scene"].update({
                    "strategy": "studio",
                    "level": "unused",
                    "requirement": "unused",
                    "reason": "旧调用未绑定场景素材，本次使用模型生成的简洁背景。",
                })
                for row in asset_plan.get("per_shot_requirements") or []:
                    if row.get("scene_strategy") == "store_reference":
                        row["scene_strategy"] = "studio"
                    row["required_roles"] = [
                        role for role in row.get("required_roles", []) if role != "scene"
                    ]
                    row["reference_roles"] = list(row["required_roles"])
                asset_plan["shots"] = json.loads(json.dumps(
                    asset_plan.get("per_shot_requirements") or [], ensure_ascii=False,
                ))
            person_strategy = asset_plan["person"]["strategy"]
            if person_strategy == "generated_character":
                recommended_presenter_mode = "generated"
            elif person_strategy == "no_people":
                recommended_presenter_mode = "none"
            else:
                recommended_presenter_mode = (
                    presenter_mode if presenter_mode in ("platform", "own") else "platform"
                )
            include_store_scene = asset_plan["scene"]["strategy"] == "store_reference"
            # "Recommended" is an optional material choice, not permission to
            # rewrite the script as a product video before the user confirms
            # an actual product.  Required products stay in the preview;
            # optional ones are applied only when selected in /video-plans.
            include_product_reference = (
                asset_plan["product"]["requirement"] == "required"
            )
            script_json = apply_presenter_mode_to_script(
                script_json,
                recommended_presenter_mode,
                include_scene=include_store_scene,
                include_product=include_product_reference,
            )
            llm_call = (
                {}
                if isinstance(selected_campaign_script, dict)
                else last_text_llm_call()
            )
            single_task_preview = (
                asset_plan.get("generation_mode") == "single_task"
            )
            compilation = (
                {
                    "adapter": "local-life-storyboard/pending",
                    "model_profile": "pending_material_selection",
                    "validation": {
                        "status": "pending",
                        "errors": [],
                        "warnings": [
                            "选择真实素材后才生成最终分镜和视频提示词"
                        ],
                    },
                    "requests": [],
                    "postprocess_plan": [],
                }
                if single_task_preview else
                compile_seedance20_ad_by_shot(
                    script_json,
                    asset_plan,
                    person_strategy=person_strategy,
                    product_available=include_product_reference,
                )
            )
            if compilation["validation"]["errors"]:
                return self.fail("提示词编译失败：" + "；".join(compilation["validation"]["errors"]))
            llm = text_llm_config()
            preview = {
                "id": next_id(DB["ad_previews"]),
                "creation_run_id": creation_run_id,
                "user_id": user["id"],
                "store_id": store["id"],
                "presenter_mode": recommended_presenter_mode,
                "presenter_preference": presenter_preference,
                "video_goal": effective_video_goal,
                "ad_kind": effective_ad_kind,
                "object_name": effective_object_name,
                "flow_type": (idea_record or {}).get("flow_type"),
                "campaign_brief": json.loads(json.dumps(
                    (idea_record or {}).get("campaign_brief"), ensure_ascii=False,
                )) if (idea_record or {}).get("campaign_brief") else None,
                "creation_mode": creation_mode,
                "target_duration": target_duration,
                "creative_module_ids": creative_module_ids,
                "creative_chat_id": creative_chat_id,
                "creative_card": creative_card or (selected_idea or {}).get("creative_card"),
                "person_asset_id": person["id"] if person else None,
                "scene_asset_id": scene["id"] if scene else None,
                "product_asset_id": product["id"] if product and needs_product else None,
                "asset_plan": asset_plan,
                "material_binding_deferred": material_binding_deferred,
                "script_json": script_json,
                "prompt_compilation": compilation,
                "prompt_version": (
                    "local-life-storyboard/pending"
                    if single_task_preview else
                    "seedance20-store-ad-prompt/v1"
                ),
                "planner_source": source,
                "planner_provider": llm["provider"],
                "planner_model": llm["model"],
                "planner_warning": warning,
                "planner_result_type": "ai" if source != "fallback" else "fallback",
                "planner_failure_category": llm_call.get("error_category"),
                "planner_retryable": bool(llm_call.get("retryable")),
                "planner_request_id": llm_call.get("request_id", ""),
                "planner_attempt_count": llm_call.get("attempt_count", 0),
                "planner_elapsed_ms": llm_call.get("elapsed_ms"),
                "planner_provider_request_id": llm_call.get("provider_request_id", ""),
                "idea_id": idea_id or None,
                "estimated_cost": None,
                "generation_input_snapshot": {
                    "store": dict(store_input),
                    "video_goal": effective_video_goal,
                    "ad_kind": effective_ad_kind,
                    "object_name": effective_object_name,
                    "idea_id": idea_id or None,
                    "idea_index": int(body.get("idea_index", 0) or 0),
                    "presenter_mode": recommended_presenter_mode,
                    "presenter_preference": presenter_preference,
                    "creation_mode": creation_mode,
                    "target_duration": target_duration,
                    "creative_module_ids": creative_module_ids,
                    "creative_chat_id": creative_chat_id,
                    "creative_card": creative_card or (selected_idea or {}).get("creative_card"),
                    "person_asset_id": person["id"] if person else None,
                    "scene_asset_id": scene["id"] if scene else None,
                    "product_asset_id": product["id"] if product and needs_product else None,
                    "asset_plan_version": asset_plan["version"],
                },
                "duration_tier": int(script_json.get("duration") or (selected_idea or {}).get("duration_tier") or target_duration),
                "video_coin_cost": video_coin_cost_for_duration(script_json.get("duration") or (selected_idea or {}).get("duration_tier") or target_duration),
                "status": "draft",
                "created_at": now(),
            }
            with LOCK:
                if idea_id:
                    idea_record["used_count"] = int(idea_record.get("used_count", 0)) + 1
                    if creation_mode == "creative" and creative_chat_id:
                        idea_record["creative_chat_id"] = creative_chat_id
                        idea_record["creative_card"] = creative_card
                DB["ad_previews"].append(preview)
                # Persist script record keyed by (idea_id, idea_index)
                script_key_id = idea_id or None
                script_key_index = int(body.get("idea_index", 0) or 0)
                existing_script = next(
                    (x for x in DB["ad_scripts"]
                     if x["user_id"] == user["id"] and x["store_id"] == store["id"]
                     and x["idea_record_id"] == script_key_id and x["idea_index"] == script_key_index),
                    None
                )
                if existing_script:
                    existing_script.update({
                        "preview_id": preview["id"],
                        "script_json": script_json,
                        "asset_plan": asset_plan,
                        "prompt_compilation": compilation,
                        "prompt_version": "seedance20-store-ad-prompt/v1",
                        "planner_source": source,
                        "planner_result_type": preview["planner_result_type"],
                        "planner_failure_category": preview["planner_failure_category"],
                        "planner_request_id": preview["planner_request_id"],
                        "planner_elapsed_ms": preview["planner_elapsed_ms"],
                        "estimated_cost": preview["estimated_cost"],
                        "duration_tier": preview["duration_tier"],
                        "video_goal": effective_video_goal,
                        "presenter_mode": recommended_presenter_mode,
                        "presenter_preference": presenter_preference,
                        "creation_mode": creation_mode,
                        "target_duration": target_duration,
                        "creative_module_ids": creative_module_ids,
                        "creative_chat_id": creative_chat_id,
                        "creative_card": creative_card,
                        "video_coin_cost": preview["video_coin_cost"],
                        "status": "ready",
                        "updated_at": now(),
                    })
                else:
                    script_rec = {
                        "id": next_id(DB["ad_scripts"]),
                        "user_id": user["id"],
                        "store_id": store["id"],
                        "idea_record_id": script_key_id,
                        "idea_index": script_key_index,
                        "preview_id": preview["id"],
                        "script_json": script_json,
                        "asset_plan": asset_plan,
                        "prompt_compilation": compilation,
                        "prompt_version": "seedance20-store-ad-prompt/v1",
                        "planner_source": source,
                        "planner_result_type": preview["planner_result_type"],
                        "planner_failure_category": preview["planner_failure_category"],
                        "planner_request_id": preview["planner_request_id"],
                        "planner_elapsed_ms": preview["planner_elapsed_ms"],
                        "estimated_cost": preview["estimated_cost"],
                        "duration_tier": preview["duration_tier"],
                        "video_goal": effective_video_goal,
                        "presenter_mode": recommended_presenter_mode,
                        "presenter_preference": presenter_preference,
                        "creation_mode": creation_mode,
                        "target_duration": target_duration,
                        "creative_module_ids": creative_module_ids,
                        "creative_chat_id": creative_chat_id,
                        "creative_card": creative_card,
                        "video_coin_cost": preview["video_coin_cost"],
                        "status": "ready",
                        "created_at": now(),
                        "updated_at": now(),
                    }
                    DB["ad_scripts"].append(script_rec)
                save_db(DB)
            return self.send_json(public_ad_preview(preview), 201)
        if path == "/api/ad-ideas":
            if user["role"] != "merchant":
                return self.fail("管理员不能创建商家广告")
            store = store_for(user["id"])
            if not store:
                return self.fail("请先完善门店资料")
            active_batch = active_batch_for(DB, user["id"])
            if active_batch:
                return self.send_json(
                    {
                        "error": "已有一组创意方案正在生成或等待处理",
                        "active_batch_id": active_batch["id"],
                    },
                    409,
                )
            video_goal = str(body.get("video_goal", "project_ad")).strip()
            if video_goal not in ("ip_building", "project_ad", "store_traffic"):
                return self.fail("请选择有效的视频方向")
            ad_kind = str(body.get("ad_kind", "project")).strip()
            if ad_kind not in ("product", "project"):
                return self.fail("请选择产品广告或项目广告")
            request_id = str(body.get("request_id", "")).strip()
            if request_id and not re.fullmatch(r"[A-Za-z0-9_-]{8,96}", request_id):
                return self.fail("创意请求标识无效")
            initial_batch_requested = bool(body.get("initial_batch"))
            object_name = str(body.get("object_name", "")).strip() or store.get("main_project", "")
            object_description = str(body.get("object_description", "")).strip()
            if video_goal == "project_ad" and not object_name:
                return self.fail("请先输入产品或项目名称")
            creation_mode = normalize_creation_mode(body.get("creation_mode", "standard"))
            try:
                raw_duration = int(body.get("target_duration", 30))
            except (TypeError, ValueError):
                return self.fail("创意视频时长只能选择 20、30 或 40 秒")
            if raw_duration not in (20, 30, 40):
                return self.fail("创意视频时长只能选择 20、30 或 40 秒")
            target_duration = normalize_target_duration(raw_duration)
            try:
                creative_module_ids = normalize_creative_module_ids(body.get("creative_module_ids", [])) if creation_mode == "creative" else []
            except ValueError as exc:
                return self.fail(str(exc))
            try:
                creative_chat_id = int(body.get("creative_chat_id", 0) or 0) or None
            except (TypeError, ValueError):
                return self.fail("创意共创记录标识无效")
            creative_chat = None
            creative_card = body.get("creative_card") if isinstance(body.get("creative_card"), dict) else None
            if creative_chat_id:
                if creation_mode != "creative":
                    return self.fail("创意共创记录只能用于创意版")
                creative_chat = creative_chat_for(user["id"], store["id"], creative_chat_id)
                if not creative_chat:
                    return self.fail("创意共创记录不存在", 404)
                # Chat is the authoritative context.  Never combine a card
                # discussed under one module set with a new set from the form.
                creative_module_ids = list(creative_chat.get("creative_module_ids") or [])
                target_duration = normalize_target_duration(creative_chat.get("target_duration", 30))
                creative_card = creative_chat.get("creative_card") or creative_card
                video_goal = str(creative_chat.get("video_goal") or video_goal)
                ad_kind = normalized_ad_kind(video_goal, creative_chat.get("ad_kind") or ad_kind)
                object_name = str((creative_chat.get("locked_facts") or {}).get("object_name") or creative_chat.get("object_name") or object_name)
                object_description = str((creative_chat.get("locked_facts") or {}).get("object_description") or creative_chat.get("object_description") or object_description)
            try:
                presenter_mode = normalize_presenter_mode(body.get("presenter_mode"), body.get("person_asset_id"))
            except ValueError as exc:
                return self.fail(str(exc))
            if creative_chat:
                presenter_mode = normalize_presenter_mode(creative_chat.get("presenter_mode", presenter_mode))
            requested_presenter_preference = str(
                body.get("presenter_preference") or ""
            ).strip().lower()
            presenter_preference = requested_presenter_preference
            if not presenter_preference:
                presenter_preference = "none" if presenter_mode == "none" else "auto"
            if presenter_preference not in ("auto", "platform", "own", "none"):
                return self.fail("人物偏好只能选择智能匹配、平台人物、商家真人或无人出镜")
            if presenter_mode == "none":
                presenter_preference = "none"
            if creative_chat:
                chat_presenter_preference = normalize_presenter_preference(
                    creative_chat.get("presenter_preference"), presenter_mode,
                )
                if (
                    requested_presenter_preference
                    and presenter_preference != chat_presenter_preference
                ):
                    return self.fail("创意共创记录与当前人物偏好不匹配", 409)
                presenter_preference = chat_presenter_preference
            if video_goal == "ip_building" and presenter_preference == "none":
                return self.fail("人物 IP 必须使用固定品牌人物，不能选择无人出镜")
            replay_record = idea_record_for_request(
                user["id"], store["id"], request_id, "legacy",
            )
            if replay_record:
                replay_state = idea_goal_state_for(
                    user["id"], store["id"], replay_record.get("video_goal", video_goal),
                    replay_record.get("ad_kind", ad_kind), False,
                    replay_record.get("presenter_mode", presenter_mode),
                    replay_record.get("creation_mode", "standard"),
                    replay_record.get("target_duration", 30),
                    replay_record.get("creative_module_ids", []),
                    replay_record.get("presenter_preference"),
                )
                return self.send_json({
                    **public_idea_record(replay_record),
                    "state": public_idea_goal_state(replay_state),
                    "free_refresh": free_refresh_status(user),
                    "idempotent_replay": True,
                })
            initial_batch_grant = (
                initial_batch_requested
                and initial_idea_batch_available(user["id"], store["id"], video_goal, ad_kind, creation_mode)
            )
            if initial_batch_requested and not initial_batch_grant:
                existing_state = idea_goal_state_for(
                    user["id"], store["id"], video_goal, ad_kind, False, presenter_mode,
                    creation_mode, target_duration, creative_module_ids,
                    presenter_preference,
                )
                if existing_state and existing_state.get("idea_record_id"):
                    existing_record = next((
                        item for item in DB["ad_ideas"]
                        if item.get("id") == existing_state.get("idea_record_id")
                    ), None)
                    if existing_record:
                        return self.send_json({
                            **public_idea_record(existing_record),
                            "state": public_idea_goal_state(existing_state),
                            "free_refresh": free_refresh_status(user),
                            "idempotent_replay": True,
                        })
                return self.fail("这个方向的首次方案已经生成，请主动确认后再换一组", 409)
            # Concrete assets are selected only after the chosen idea becomes a
            # script.  Keep semantic placeholders here so the creative record
            # remains reusable when a same-class asset is swapped later.
            person = None
            scene = None
            product = None
            idea_coin_cost = BILLING_COSTS["idea_refresh"]
            free_status = free_refresh_status(user)
            use_free_refresh = free_status["remaining"] > 0
            try:
                max_coin_cost = int(body.get("max_coin_cost", idea_coin_cost))
            except (TypeError, ValueError):
                return self.fail("创意刷新费用确认无效")
            if max_coin_cost < 0:
                return self.fail("创意刷新费用确认无效")
            if not initial_batch_grant and not use_free_refresh and max_coin_cost < idea_coin_cost:
                return self.fail("免费刷新状态已经变化，请重新确认本次费用", 409)
            if not initial_batch_grant and not use_free_refresh and int(user.get("coin_balance", 0)) < idea_coin_cost:
                return self.fail(f"本周免费刷新已用完，{BILLING_NAME}余额不足，请先充值")
            started = time.time()
            try:
                ideas_json, source, warning = generate_ad_ideas(
                    store,
                    ad_kind,
                    object_name,
                    object_description,
                    person,
                    scene,
                    product,
                    video_goal,
                    presenter_mode,
                    creation_mode,
                    target_duration,
                    creative_module_ids,
                    creative_card,
                )
            except Exception as exc:
                return self.fail(str(exc)[:220])
            elapsed_ms = int((time.time() - started) * 1000)
            llm_call = last_text_llm_call()
            billable = source != "fallback"
            llm = text_llm_config()
            record = {
                "id": next_id(DB["ad_ideas"]),
                "batch_id": secrets.token_hex(6),
                "user_id": user["id"],
                "store_id": store["id"],
                "video_goal": video_goal,
                "ad_kind": ad_kind,
                "presenter_mode": presenter_mode,
                "presenter_preference": presenter_preference,
                "creation_mode": creation_mode,
                "target_duration": target_duration,
                "creative_module_ids": creative_module_ids,
                "creative_chat_id": creative_chat_id,
                "creative_chat_version_id": (creative_chat or {}).get("applied_version_id"),
                "creative_card": creative_card,
                "object_name": object_name,
                "object_description": object_description,
                "person_asset_id": None,
                "scene_asset_id": None,
                "product_asset_id": None,
                "ideas_json": ideas_json,
                "selected_idea_index": 0,
                "planner_source": source,
                "planner_provider": llm["provider"],
                "planner_model": llm["model"],
                "prompt_version": "store-ad-idea-runtime/v6",
                "elapsed_ms": elapsed_ms,
                "planner_warning": warning,
                "planner_result_type": "ai" if source != "fallback" else "fallback",
                "planner_failure_category": llm_call.get("error_category"),
                "planner_retryable": bool(llm_call.get("retryable")),
                "planner_request_id": llm_call.get("request_id", ""),
                "planner_attempt_count": llm_call.get("attempt_count", 0),
                "planner_elapsed_ms": llm_call.get("elapsed_ms"),
                "planner_provider_request_id": llm_call.get("provider_request_id", ""),
                "source": "generated",
                "status": "active",
                "used_count": 0,
                "request_id": request_id or None,
                "initial_batch_granted": bool(billable and initial_batch_grant),
                "free_refresh_used": bool(billable and not initial_batch_grant and use_free_refresh),
                "billing_status": (
                    "free_fallback" if not billable
                    else "free_initial" if initial_batch_grant
                    else "charged"
                ),
                "created_at": now(),
            }
            with LOCK:
                replay_record = idea_record_for_request(
                    user["id"], store["id"], request_id, "legacy",
                )
                if replay_record:
                    replay_state = idea_goal_state_for(
                        user["id"], store["id"], replay_record.get("video_goal", video_goal),
                        replay_record.get("ad_kind", ad_kind), False,
                        replay_record.get("presenter_mode", presenter_mode),
                        replay_record.get("creation_mode", "standard"),
                        replay_record.get("target_duration", 30),
                        replay_record.get("creative_module_ids", []),
                        replay_record.get("presenter_preference"),
                    )
                    return self.send_json({
                        **public_idea_record(replay_record),
                        "state": public_idea_goal_state(replay_state),
                        "free_refresh": free_refresh_status(user),
                        "idempotent_replay": True,
                    })
                if initial_batch_requested and not initial_idea_batch_available(
                    user["id"], store["id"], video_goal, ad_kind, creation_mode,
                ):
                    existing_state = idea_goal_state_for(
                        user["id"], store["id"], video_goal, ad_kind, False, presenter_mode,
                        creation_mode, target_duration, creative_module_ids,
                        presenter_preference,
                    )
                    if existing_state and existing_state.get("idea_record_id"):
                        existing_record = next((
                            item for item in DB["ad_ideas"]
                            if item.get("id") == existing_state.get("idea_record_id")
                        ), None)
                        if existing_record:
                            return self.send_json({
                                **public_idea_record(existing_record),
                                "state": public_idea_goal_state(existing_state),
                                "free_refresh": free_refresh_status(user),
                                "idempotent_replay": True,
                            })
                    return self.fail("这个方向的首次方案已经生成，请主动确认后再换一组", 409)
                if billable and not initial_batch_grant:
                    use_free_refresh = free_refresh_status(user)["remaining"] > 0
                    if not use_free_refresh and max_coin_cost < idea_coin_cost:
                        return self.fail("免费刷新状态已经变化，请重新确认本次费用", 409)
                record["id"] = next_id(DB["ad_ideas"])
                user_snapshot = json.loads(json.dumps(user, ensure_ascii=False))
                transaction_count = len(DB["coin_transactions"])
                state_snapshot = json.loads(json.dumps(DB["idea_goal_states"], ensure_ascii=False))
                if not billable or initial_batch_grant:
                    record["coin_cost"] = 0
                elif use_free_refresh:
                    free_refresh_status(user)
                    user["weekly_free_idea_refresh"]["used_count"] = int(user["weekly_free_idea_refresh"].get("used_count", 0)) + 1
                    record["coin_cost"] = 0
                else:
                    try:
                        spend_coins(user, idea_coin_cost, "刷新广告创意", "ad_idea", record["id"])
                    except ValueError as exc:
                        return self.fail(str(exc))
                    record["coin_cost"] = idea_coin_cost
                DB["ad_ideas"].append(record)
                state = idea_goal_state_for(
                    user["id"], store["id"], video_goal, ad_kind, True, presenter_mode,
                    creation_mode, target_duration, creative_module_ids,
                    presenter_preference,
                )
                state.update({
                    "idea_record_id": record["id"],
                    "selected_idea_index": 0,
                    "creation_mode": creation_mode,
                    "target_duration": target_duration,
                    "creative_module_ids": creative_module_ids,
                    "creative_chat_id": creative_chat_id,
                    "updated_at": now(),
                })
                try:
                    save_db(DB)
                except Exception:
                    if record in DB["ad_ideas"]:
                        DB["ad_ideas"].remove(record)
                    user.clear()
                    user.update(user_snapshot)
                    del DB["coin_transactions"][transaction_count:]
                    DB["idea_goal_states"] = state_snapshot
                    return self.fail("创意方案保存失败，本次没有扣点或消耗免费次数，请稍后重试", 500)
            return self.send_json({**public_idea_record(record), "state": public_idea_goal_state(state), "free_refresh": free_refresh_status(user)}, 201)
        match = re.match(r"/api/ad-ideas/(\d+)/customize$", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("管理员不能定制商家创意")
            active_store = store_for(user["id"])
            source_record = next((
                x for x in DB["ad_ideas"]
                if active_store and x["id"] == int(match.group(1))
                and x["user_id"] == user["id"] and x.get("store_id") == active_store["id"]
            ), None)
            if not source_record:
                return self.fail("创意记录不存在", 404)
            if source_record.get("flow_type") == "local_campaign":
                return self.fail("团购完整脚本不支持旧版深度定制，请回到团购创建页重新生成", 409)
            ideas = source_record.get("ideas_json", {}).get("ideas", [])
            idea_index = int(body.get("idea_index", source_record.get("selected_idea_index", 0)) or 0)
            if not ideas:
                return self.fail("创意记录为空")
            idea_index = min(max(idea_index, 0), len(ideas) - 1)
            custom_request = str(body.get("custom_request", "")).strip()
            if not custom_request:
                return self.fail("请先写下你想怎么优化这个创意")
            request_id = str(body.get("request_id", "")).strip()
            if request_id and not re.fullmatch(r"[A-Za-z0-9_-]{8,96}", request_id):
                return self.fail("定制请求标识无效")
            replay_record = customized_idea_for_request(
                user["id"], source_record["store_id"], request_id,
            )
            if replay_record:
                return self.send_json({**public_idea_record(replay_record), "idempotent_replay": True})
            customization_cost = BILLING_COSTS["idea_customization"]
            try:
                max_coin_cost = int(body.get("max_coin_cost", customization_cost))
            except (TypeError, ValueError):
                return self.fail("定制费用确认无效")
            if max_coin_cost < customization_cost:
                return self.fail("定制费用已经变化，请重新确认", 409)
            if int(user.get("coin_balance", 0)) < customization_cost:
                return self.fail(f"{BILLING_NAME}余额不足，请先充值")
            store = store_by_id(source_record.get("store_id"))
            person = next((a for a in DB["assets"] if a["id"] == source_record.get("person_asset_id")), None)
            scene = next((a for a in DB["assets"] if a["id"] == source_record.get("scene_asset_id")), None)
            product = next((a for a in DB["assets"] if a["id"] == source_record.get("product_asset_id")), None)
            try:
                custom_idea, source, warning = customize_ad_idea(
                    store or {}, ideas[idea_index], custom_request, person, scene, product,
                    presenter_mode_for(source_record),
                )
            except Exception as exc:
                return self.fail(str(exc)[:220])
            record = {
                "id": next_id(DB["ad_ideas"]),
                "batch_id": secrets.token_hex(6),
                "user_id": user["id"],
                "store_id": source_record["store_id"],
                "video_goal": source_record.get("video_goal", "project_ad"),
                "ad_kind": source_record.get("ad_kind", "project"),
                "presenter_mode": presenter_mode_for(source_record),
                "presenter_preference": normalize_presenter_preference(
                    source_record.get("presenter_preference"),
                    presenter_mode_for(source_record),
                ),
                "creation_mode": source_record.get("creation_mode", "standard"),
                "target_duration": source_record.get("target_duration", custom_idea.get("duration_tier", 30)),
                "creative_module_ids": list(source_record.get("creative_module_ids") or []),
                "creative_chat_id": source_record.get("creative_chat_id"),
                "creative_chat_version_id": source_record.get("creative_chat_version_id"),
                "creative_card": source_record.get("creative_card"),
                "object_name": source_record.get("object_name", ""),
                "object_description": source_record.get("object_description", ""),
                "person_asset_id": source_record.get("person_asset_id"),
                "scene_asset_id": source_record.get("scene_asset_id"),
                "product_asset_id": source_record.get("product_asset_id"),
                "ideas_json": {
                    "mode": "idea_customization",
                    "video_goal": source_record.get("video_goal", "project_ad"),
                    "ad_kind": source_record.get("ad_kind", "project"),
                    "object_name": source_record.get("object_name", ""),
                    "ideas": [custom_idea],
                },
                "selected_idea_index": 0,
                "planner_source": source,
                "planner_warning": warning,
                "source": "customized",
                "parent_idea_id": source_record["id"],
                "parent_idea_index": idea_index,
                "custom_request": custom_request,
                "request_id": request_id or None,
                "status": "active",
                "used_count": 0,
                "coin_cost": customization_cost,
                "created_at": now(),
            }
            if "creation_mode" not in source_record or "target_duration" not in source_record:
                # A customization derived from the legacy mixed 10/20/30
                # catalogue stays in that historical namespace.  It must not
                # silently become a new standard-30 state.
                for key in (
                    "creation_mode", "target_duration", "creative_module_ids",
                    "creative_chat_id", "creative_card",
                ):
                    record.pop(key, None)
            custom_log = {
                "id": next_id(DB["idea_customizations"]),
                "user_id": user["id"],
                "source_idea_record_id": source_record["id"],
                "source_idea_index": idea_index,
                "custom_request": custom_request,
                "request_id": request_id or None,
                "cost": customization_cost,
                "result_idea_record_id": record["id"],
                "created_at": now(),
            }
            with LOCK:
                replay_record = customized_idea_for_request(
                    user["id"], source_record["store_id"], request_id,
                )
                if replay_record:
                    return self.send_json({**public_idea_record(replay_record), "idempotent_replay": True})
                record["id"] = next_id(DB["ad_ideas"])
                custom_log["id"] = next_id(DB["idea_customizations"])
                custom_log["result_idea_record_id"] = record["id"]
                balance_before = int(user.get("coin_balance", 0))
                transaction_count = len(DB["coin_transactions"])
                try:
                    spend_coins(user, customization_cost, "深度定制创意", "idea_customization", record["id"])
                except ValueError as exc:
                    return self.fail(str(exc))
                DB["ad_ideas"].append(record)
                DB["idea_customizations"].append(custom_log)
                try:
                    save_db(DB)
                except Exception:
                    if record in DB["ad_ideas"]:
                        DB["ad_ideas"].remove(record)
                    if custom_log in DB["idea_customizations"]:
                        DB["idea_customizations"].remove(custom_log)
                    user["coin_balance"] = balance_before
                    del DB["coin_transactions"][transaction_count:]
                    return self.fail("定制结果保存失败，本次没有扣点，请稍后重试", 500)
            return self.send_json(public_idea_record(record), 201)
        if path == "/api/admin/benchmarks" and user["role"] == "admin":
            data_url = str(body.get("video_data", ""))
            match = re.match(r"data:video/(mp4|quicktime|x-m4v);base64,(.+)", data_url, re.S)
            if not match:
                return self.fail("仅支持 MP4 或 MOV 对标视频")
            raw = base64.b64decode(match.group(2), validate=True)
            if len(raw) > 25 * 1024 * 1024:
                return self.fail("对标视频不能超过 25MB")
            ext = "mov" if match.group(1) == "quicktime" else "mp4"
            bid = next_id(DB["benchmarks"])
            filename = f"benchmark-{bid}-{secrets.token_hex(4)}.{ext}"
            target = BENCHMARKS / filename
            target.write_bytes(raw)
            try:
                metadata = media_metadata(target)
            except Exception:
                target.unlink(missing_ok=True)
                return self.fail("视频无法读取，请检查文件是否完整")
            item = {
                "id": bid,
                "file_path": str(target.relative_to(ROOT)),
                "original_name": str(body.get("original_name", "")).strip(),
                "title": str(body.get("title", "")).strip() or filename,
                "industry": str(body.get("industry", "美业")),
                "operator_notes": str(body.get("operator_notes", "")).strip(),
                "duration": metadata["duration"],
                "transcript": "",
                "analysis_status": "uploaded",
                "analysis_json": None,
                "created_at": now(),
            }
            with LOCK:
                DB["benchmarks"].append(item)
                save_db(DB)
            return self.send_json(self.enrich_benchmark(item), 201)
        match = re.match(r"/api/admin/benchmarks/(\d+)/analyze$", path)
        if match and user["role"] == "admin":
            benchmark = next((x for x in DB["benchmarks"] if x["id"] == int(match.group(1))), None)
            if not benchmark:
                return self.fail("对标视频不存在", 404)
            benchmark["analysis_status"] = "analyzing"
            save_db(DB)
            try:
                video_path = ROOT / benchmark["file_path"]
                frames_dir = BENCHMARKS / f"benchmark-{benchmark['id']}-frames"
                analysis = benchmark_analysis(benchmark, video_path, frames_dir)
                benchmark["analysis_json"] = analysis
                benchmark["transcript"] = analysis.get("transcript", "")
                benchmark["analysis_status"] = "ready"
                benchmark["analyzed_at"] = now()
                save_db(DB)
                return self.send_json(self.enrich_benchmark(benchmark))
            except Exception as exc:
                benchmark["analysis_status"] = "failed"
                benchmark["analysis_error"] = str(exc)[:300]
                save_db(DB)
                return self.fail(f"分析失败：{str(exc)[:160]}")
        match = re.match(r"/api/admin/benchmarks/(\d+)/save-template$", path)
        if match and user["role"] == "admin":
            benchmark = next((x for x in DB["benchmarks"] if x["id"] == int(match.group(1))), None)
            if not benchmark or not benchmark.get("analysis_json"):
                return self.fail("请先完成视频分析")
            template = template_from_analysis(benchmark, benchmark["analysis_json"], next_id(DB["templates"]), now())
            template["title"] = str(body.get("title", template["title"])).strip() or template["title"]
            template["status"] = str(body.get("status", "draft"))
            with LOCK:
                DB["templates"].append(template)
                benchmark["saved_template_id"] = template["id"]
                save_db(DB)
            return self.send_json(template, 201)
        asset_upload_match = re.match(r"^/api/assets/(person|scene|product)$", path)
        if asset_upload_match:
            if user["role"] != "merchant":
                return self.fail("仅商家可上传门店素材", 403)
            kind = asset_upload_match.group(1)
            if kind == "person" and not body.get("consent_checked"):
                return self.fail("请先确认人物素材使用授权")
            try:
                raw, ext = decode_image_data(body.get("image_data", ""))
            except ValueError as exc:
                return self.fail(str(exc))
            raw_store_id = body.get("store_id")
            if raw_store_id not in (None, ""):
                try:
                    requested_store_id = int(raw_store_id)
                except (TypeError, ValueError):
                    return self.fail("门店编号无效")
                store = next(
                    (
                        item for item in DB.get("stores", [])
                        if item.get("id") == requested_store_id
                        and item.get("user_id") == user["id"]
                    ),
                    None,
                )
            else:
                store = store_for(user["id"])
            if not store:
                return self.fail("请先选择有效门店")
            storage_service = create_asset_storage_service()
            storage_provider = storage_service.mode
            if kind in ("scene", "product") and storage_provider not in ("tos", "local_tunnel"):
                return self.fail(f"素材存储模式 {storage_provider} 配置不正确，请联系项目管理员", 503)
            filename = f"{int(time.time())}-{secrets.token_hex(4)}.{ext}"
            target = UPLOADS / filename
            default_name = {"person": "未命名人物", "scene": "未命名场景", "product": "未命名产品"}.get(kind, "未命名素材")
            scene_role = str(body.get("scene_role") or "other").strip()
            if kind == "scene" and scene_role not in STORE_SCENE_ROLES:
                return self.fail("请选择有效的门店场景类型")
            asset = {"id": None, "store_id": store["id"], "kind": kind, "name": str(body.get("name", "")).strip() or default_name, "url": f"/data/uploads/{filename}", "description": str(body.get("description", "")).strip(), "consent_checked": bool(body.get("consent_checked")), "volcengine_asset_id": "", "status": "normal", "created_at": now()}
            if kind == "scene":
                asset["scene_role"] = scene_role
            try:
                target.write_bytes(raw)
            except OSError as exc:
                return self.fail(f"本地图片保存失败：{str(exc)[:100]}", 500)
            storage_metadata = None
            if kind in ("scene", "product") and storage_provider == "tos":
                try:
                    storage_metadata = storage_service.upload_public_image(
                        raw,
                        store_id=store["id"],
                        kind=kind,
                        extension=ext,
                    )
                except AssetStorageError as exc:
                    cleanup_key = getattr(exc, "cleanup_key", None)
                    if cleanup_key:
                        asset["storage_key"] = cleanup_key
                        persist_pending_asset_cleanup(asset, exc)
                        return self.fail("图片云端校验失败，且自动清理尚未完成；系统已记录待清理素材，不会用于视频生成", 503)
                    target.unlink(missing_ok=True)
                    return self.fail(f"图片未上传成功：{str(exc)[:240]}", 503)
            if storage_metadata:
                asset.update(storage_metadata)
                asset["storage_uploaded_at"] = now()
            save_error = None
            with LOCK:
                try:
                    asset["id"] = next_id(DB["assets"])
                    DB["assets"].append(asset)
                    save_db(DB)
                except Exception as exc:
                    if asset in DB["assets"]:
                        DB["assets"].remove(asset)
                    save_error = exc
            if save_error:
                if storage_metadata:
                    try:
                        storage_service.delete_asset(asset)
                    except AssetStorageError as cleanup_error:
                        persist_pending_asset_cleanup(
                            asset,
                            f"素材记录保存失败；云端回滚删除失败：{cleanup_error}",
                        )
                        return self.fail("素材记录保存失败，且云端自动清理尚未完成；系统已记录待清理素材", 500)
                target.unlink(missing_ok=True)
                return self.fail(f"素材记录保存失败：{str(save_error)[:120]}", 500)
            live_check = kind in ("scene", "product") and storage_provider == "local_tunnel"
            return self.send_json(public_asset(asset, live_check=live_check), 201)
        if path == "/api/video-plans":
            if user["role"] != "merchant":
                return self.fail("管理员不能创建商家计划")
            owner_run = None
            try:
                creation_run_id = int(body.get("creation_run_id") or 0) or None
            except (TypeError, ValueError):
                return self.fail("一键成片任务标识无效")
            try:
                preview_id = int(body.get("preview_id") or 0)
            except (TypeError, ValueError):
                return self.fail("广告脚本预览标识无效")
            if creation_run_id:
                owner_run = next(
                    (
                        item for item in DB.get("creation_runs", [])
                        if item.get("id") == creation_run_id
                        and item.get("user_id") == user["id"]
                    ),
                    None,
                )
                if not owner_run:
                    return self.fail("一键成片任务不存在", 404)
                expected_preview_id = int(
                    owner_run.get("preview_id") or 0
                )
                if not expected_preview_id or preview_id != expected_preview_id:
                    return self.fail(
                        "脚本预览与一键成片任务不匹配",
                        409,
                    )
                if owner_run.get("selection_confirmed") is not True:
                    return self.fail(
                        "请先在一键成片流程中确认脚本",
                        409,
                    )
                existing_creation_plan = next(
                    (
                        item for item in DB.get("video_plans", [])
                        if item.get("creation_run_id") == creation_run_id
                        and item.get("user_id") == user["id"]
                        and item.get("status") != "invalidated"
                    ),
                    None,
                )
                if existing_creation_plan:
                    if (
                        int(existing_creation_plan.get(
                            "creation_run_id"
                        ) or 0) != creation_run_id
                        or int(existing_creation_plan.get(
                            "ad_preview_id"
                        ) or 0) != preview_id
                    ):
                        return self.fail(
                            "视频计划与一键成片任务不匹配",
                            409,
                        )
                    if owner_run.get("status") not in {
                        "planning_video", "awaiting_confirmation",
                        "submitting", "submitted", "success", "failed",
                    }:
                        return self.fail(
                            "当前一键成片阶段不能读取视频计划",
                            409,
                        )
                    try:
                        validate_schema_five_presenter_contract(
                            owner_run,
                            presenter_mode=existing_creation_plan.get(
                                "presenter_mode"
                            ),
                            person_asset_id=existing_creation_plan.get(
                                "person_asset_id"
                            ),
                        )
                    except CreationRunStageError as exc:
                        return self.fail(str(exc), exc.status)
                    return self.send_json({
                        **public_video_plan(existing_creation_plan),
                        "idempotent_replay": True,
                    })
                if owner_run.get("status") != "planning_video":
                    return self.fail(
                        "当前一键成片阶段不能创建视频计划",
                        409,
                    )
            if preview_id:
                preview = next((p for p in DB["ad_previews"] if p["id"] == preview_id and p["user_id"] == user["id"]), None)
                if not preview:
                    return self.fail("广告脚本预览不存在，请重新生成")
                linked_creation_run_id = int(
                    preview.get("creation_run_id") or 0
                )
                if linked_creation_run_id and (
                    not owner_run
                    or not creation_run_id
                    or linked_creation_run_id != creation_run_id
                    or int(owner_run.get("preview_id") or 0)
                    != preview["id"]
                    or int(preview.get("idea_id") or 0)
                    != int(owner_run.get("idea_record_id") or 0)
                    or preview.get("store_id") != owner_run.get("store_id")
                ):
                    return self.fail(
                        "脚本预览必须通过关联的一键成片任务继续",
                        409,
                    )
                if linked_creation_run_id and not isinstance(
                    self, _InternalWorkflowHandler
                ):
                    return self.fail(
                        "一键成片视频计划只能由任务协调器创建",
                        409,
                    )
                if preview.get("status") not in ("draft", "planned"):
                    return self.fail("这份广告脚本已经进入视频生成流程")
                existing_preview_plans = [
                    plan for plan in DB["video_plans"]
                    if plan.get("ad_preview_id") == preview["id"]
                    and plan.get("user_id") == user["id"]
                    and plan.get("status") != "invalidated"
                ]
                if any(
                    plan.get("status") == "submitted"
                    or any(job.get("plan_id") == plan.get("id") for job in DB["jobs"])
                    for plan in existing_preview_plans
                ):
                    return self.fail("这份脚本已经提交视频生成，不能再更换素材")
                store = store_by_id(preview.get("store_id"))
                if not store:
                    return self.fail("门店资料已失效，请刷新页面")
                asset_plan = preview.get("asset_plan")
                if not isinstance(asset_plan, dict):
                    asset_plan = build_asset_plan(
                        preview.get("script_json") or {},
                        video_goal=preview.get("video_goal", "project_ad"),
                        ad_kind=preview.get("ad_kind", "project"),
                        creation_mode=preview.get("creation_mode", "standard"),
                        presenter_preference=preview.get("presenter_mode", "platform"),
                    )
                    asset_plan["legacy_rule"] = True
                if (
                    asset_plan.get("generation_mode")
                    == "single_task"
                ):
                    raw_bindings = body.get("asset_bindings")
                    if isinstance(raw_bindings, list):
                        raw_bindings = {
                            "confirmed": True,
                            "bindings": raw_bindings,
                        }
                    elif isinstance(raw_bindings, dict):
                        raw_bindings = {
                            **raw_bindings,
                            "confirmed": raw_bindings.get(
                                "confirmed", True,
                            ),
                        }
                    profile = model_profile_for_id(
                        body.get("model_profile_id")
                    )
                    try:
                        asset_bindings = normalize_asset_bindings(
                            asset_plan,
                            raw_bindings,
                            assets=DB.get("assets", []),
                            store_id=store["id"],
                            max_reference_images=profile.get(
                                "max_reference_images", 1,
                            ),
                        )
                    except (TypeError, ValueError) as exc:
                        return self.fail(str(exc))
                    if owner_run:
                        locked_bindings = owner_run.get(
                            "asset_bindings_snapshot"
                        )
                        if (
                            locked_bindings
                            and locked_bindings != asset_bindings
                        ):
                            return self.fail(
                                "素材选择与本次任务已确认内容不一致",
                                409,
                            )
                    bound_assets = [
                        asset
                        for binding in asset_bindings["bindings"]
                        for asset in DB.get("assets", [])
                        if asset.get("id") == binding.get("asset_id")
                        and asset.get("store_id") == store["id"]
                    ]
                    person = next(
                        (
                            asset for asset in bound_assets
                            if asset.get("kind") == "person"
                        ),
                        None,
                    )
                    planned_person_strategy = str(
                        ((asset_plan.get("person") or {}).get("strategy"))
                        if isinstance(asset_plan.get("person"), dict)
                        else ""
                    ).strip()
                    presenter_mode = (
                        "platform"
                        if person and person.get("is_platform_asset")
                        else "own" if person else "none"
                    )
                    if (
                        not person
                        and planned_person_strategy == "generated_character"
                    ):
                        presenter_mode = "generated"
                    if owner_run:
                        try:
                            validate_schema_five_presenter_contract(
                                owner_run,
                                presenter_mode=presenter_mode,
                                person_asset_id=(
                                    person or {}
                                ).get("id"),
                            )
                        except CreationRunStageError as exc:
                            return self.fail(str(exc), exc.status)
                    script_json = json.loads(json.dumps(
                        preview.get("script_json") or {},
                        ensure_ascii=False,
                    ))
                    try:
                        storyboard = generate_local_life_storyboard(
                            script_json,
                            asset_plan,
                            asset_bindings,
                            bound_assets,
                            profile,
                        )
                        compilation = compile_local_life_seedance_video(
                            script_json,
                            asset_plan,
                            asset_bindings,
                            profile,
                            storyboard=storyboard,
                            bound_assets=bound_assets,
                        )
                        if owner_run and owner_run.get(
                            "role_references_snapshot"
                        ):
                            compilation["role_references"] = json.loads(
                                json.dumps(
                                    owner_run["role_references_snapshot"],
                                    ensure_ascii=False,
                                )
                            )
                    except StoryboardGenerationError as exc:
                        diagnostic = {
                            key: value
                            for key, value in dict(
                                getattr(exc, "diagnostic", {}) or {}
                            ).items()
                            if key in {
                                "provider", "model", "request_id",
                                "provider_request_id", "elapsed_ms",
                                "error_category", "attempt_count",
                                "retryable", "http_status",
                                "fallback_used", "validation_errors",
                            }
                        }
                        failure_text = (
                            "分镜服务在90秒内没有返回结果，本次已经停止；"
                            "视频尚未提交，也没有产生视频费用。可以从这里重试。"
                            if diagnostic.get("error_category") == "timeout"
                            else
                            "分镜服务本次没有返回可执行结果；视频尚未提交，"
                            "也没有产生视频费用。可以从这里重试。"
                        )
                        return self.send_json({
                            "error": failure_text,
                            "error_code": "storyboard_generation_failed",
                            "retryable": True,
                            "diagnostic": diagnostic,
                        }, 409)
                    except (TypeError, ValueError) as exc:
                        return self.send_json({
                            "error": f"所选素材无法编排成可执行分镜：{exc}",
                            "error_code": "storyboard_input_invalid",
                            "retryable": False,
                        }, 409)
                    template = next(
                        (
                            item for item in DB.get("templates", [])
                            if item.get("status") == "active"
                            and item.get("industry")
                            == store.get("industry")
                        ),
                        None,
                    ) or next(
                        (
                            item for item in DB.get("templates", [])
                            if item.get("status") == "active"
                        ),
                        None,
                    )
                    if not template:
                        return self.fail(
                            "基础视频模板已失效，请刷新页面"
                        )
                    try:
                        plan = build_local_life_single_task_plan(
                            plan_id=next_id(DB["video_plans"]),
                            user_id=user["id"],
                            store=store,
                            template=template,
                            script_json=script_json,
                            asset_plan=asset_plan,
                            asset_bindings=asset_bindings,
                            assets=bound_assets,
                            model_profile=profile,
                            compilation=compilation,
                            timestamp=now(),
                            creation_run_id=creation_run_id,
                            preview_id=preview["id"],
                            planner_source=preview.get(
                                "planner_source", "campaign_batch",
                            ),
                            planner_warning=preview.get(
                                "planner_warning"
                            ),
                            storyboard=storyboard,
                        )
                        if owner_run and owner_run.get(
                            "role_references_snapshot"
                        ):
                            plan["role_references_snapshot"] = json.loads(
                                json.dumps(
                                    owner_run["role_references_snapshot"],
                                    ensure_ascii=False,
                                )
                            )
                    except (TypeError, ValueError) as exc:
                        return self.fail(str(exc), 409)
                    provider = (
                        SeedanceVideoProvider(profile)
                        if profile.get("provider") == "seedance"
                        else None
                    )
                    reference_readiness = (
                        delivery_for_asset_bindings(
                            asset_bindings,
                            DB.get("assets", []),
                            store_id=store["id"],
                            asset_base_url=(
                                provider.asset_base_url
                                if provider else ""
                            ),
                            uploads_dir=UPLOADS,
                            live_check=False,
                            timeout=4,
                        )
                        if provider else
                        {"ready": True, "checks": []}
                    )
                    if provider and not provider.api_key:
                        reference_readiness["checks"].append({
                            "kind": "configuration",
                            "label": "Seedance 配置",
                            "asset_id": None,
                            "asset_name": "",
                            "ready": False,
                            "message": "未配置 VOLCENGINE_API_KEY",
                        })
                        reference_readiness["ready"] = False
                    plan["generation_readiness"] = reference_readiness
                    plan["coin_cost"] = int(
                        preview.get("video_coin_cost")
                        or video_coin_cost_for_duration(15)
                    )
                    with LOCK:
                        if any(
                            old_plan.get("status") == "submitted"
                            or any(
                                job.get("plan_id")
                                == old_plan.get("id")
                                for job in DB["jobs"]
                            )
                            for old_plan in DB["video_plans"]
                            if old_plan.get("ad_preview_id")
                            == preview["id"]
                            and old_plan.get("user_id") == user["id"]
                        ):
                            return self.fail(
                                "这份脚本已经提交视频生成，不能再更换素材",
                                409,
                            )
                        invalidated = []
                        for old_plan in DB["video_plans"]:
                            if (
                                old_plan.get("ad_preview_id")
                                == preview["id"]
                                and old_plan.get("user_id")
                                == user["id"]
                                and old_plan.get("status")
                                not in ("submitted", "invalidated")
                            ):
                                invalidated.append(
                                    (old_plan, old_plan.get("status"))
                                )
                                old_plan["status"] = "invalidated"
                                old_plan["invalidated_at"] = now()
                        DB["video_plans"].append(plan)
                        preview_snapshot = {
                            "status": preview.get("status"),
                            "plan_id": preview.get("plan_id"),
                            "asset_bindings": json.loads(json.dumps(
                                preview.get("asset_bindings"),
                                ensure_ascii=False,
                            )),
                            "had_asset_bindings": (
                                "asset_bindings" in preview
                            ),
                        }
                        preview["status"] = "planned"
                        preview["plan_id"] = plan["id"]
                        preview["asset_bindings"] = json.loads(
                            json.dumps(
                                asset_bindings,
                                ensure_ascii=False,
                            )
                        )
                        try:
                            save_db(DB)
                        except Exception:
                            DB["video_plans"].remove(plan)
                            for old_plan, old_status in invalidated:
                                old_plan["status"] = old_status
                                old_plan.pop("invalidated_at", None)
                            preview["status"] = (
                                preview_snapshot["status"]
                            )
                            if preview_snapshot["plan_id"] is None:
                                preview.pop("plan_id", None)
                            else:
                                preview["plan_id"] = (
                                    preview_snapshot["plan_id"]
                                )
                            if preview_snapshot[
                                "had_asset_bindings"
                            ]:
                                preview["asset_bindings"] = (
                                    preview_snapshot[
                                        "asset_bindings"
                                    ]
                                )
                            else:
                                preview.pop("asset_bindings", None)
                            return self.fail(
                                "视频计划保存失败，请稍后重试",
                                500,
                            )
                    return self.send_json(
                        public_video_plan(plan), 201,
                    )
                material_selection = body.get("material_selection")
                if preview.get("material_binding_deferred") is True:
                    try:
                        material_selection = normalize_material_selection(
                            asset_plan, material_selection,
                        )
                    except ValueError as exc:
                        return self.fail(str(exc))
                elif material_selection is not None:
                    try:
                        material_selection = normalize_material_selection(
                            asset_plan, material_selection,
                        )
                    except ValueError as exc:
                        return self.fail(str(exc))
                else:
                    # Compatibility path for previews persisted before material
                    # confirmation existed.  New deferred previews never enter
                    # this branch.
                    legacy_mode = presenter_mode_for(preview)
                    material_selection = {
                        "confirmed": True,
                        "person_strategy": (
                            "no_people" if legacy_mode == "none"
                            else "generated_character" if legacy_mode == "generated"
                            else "brand_person"
                        ),
                        "person_asset_id": preview.get("person_asset_id"),
                        "scene_strategy": (
                            "store_reference" if preview.get("scene_asset_id") else "studio"
                        ),
                        "scene_asset_id": preview.get("scene_asset_id"),
                        "product_asset_id": preview.get("product_asset_id"),
                        "legacy_snapshot": True,
                    }
                person_strategy = material_selection["person_strategy"]
                scene_strategy = material_selection["scene_strategy"]
                selected_person = None
                if person_strategy == "generated_character":
                    presenter_mode = "generated"
                elif person_strategy == "no_people":
                    presenter_mode = "none"
                else:
                    selected_person = next(
                        (
                            asset for asset in DB["assets"]
                            if asset.get("id") == material_selection.get("person_asset_id")
                            and asset.get("store_id") == store["id"]
                            and asset.get("kind") == "person"
                        ),
                        None,
                    )
                    presenter_mode = (
                        "platform" if (selected_person or {}).get("is_platform_asset") else "own"
                    )
                if owner_run and int(owner_run.get("schema_version") or 0) >= 5:
                    try:
                        selected_person = validate_schema_five_presenter_contract(
                            owner_run,
                            presenter_mode=presenter_mode,
                            person_asset_id=material_selection.get(
                                "person_asset_id"
                            ),
                        )
                    except CreationRunStageError as exc:
                        return self.fail(str(exc), exc.status)
                locked_preference = str(
                    preview.get("presenter_preference")
                    or (preview.get("generation_input_snapshot") or {}).get("presenter_preference")
                    or ""
                ).strip().lower()
                if locked_preference == "none" and person_strategy != "no_people":
                    return self.fail("这份脚本锁定为无人物出镜，请重新生成脚本")
                if locked_preference == "platform" and (
                    person_strategy != "brand_person"
                    or not (selected_person or {}).get("is_platform_asset")
                ):
                    return self.fail("这份脚本锁定为平台人物，请选择平台人物素材")
                if locked_preference == "own" and (
                    person_strategy != "brand_person"
                    or (selected_person or {}).get("is_platform_asset")
                ):
                    return self.fail("这份脚本锁定为商家真人，请选择已上传的商家人物")
                person = next(
                    (
                        asset for asset in DB["assets"]
                        if asset.get("id") == material_selection.get("person_asset_id")
                        and asset.get("store_id") == store["id"]
                        and asset.get("kind") == "person"
                    ),
                    None,
                )
                scene = next(
                    (
                        asset for asset in DB["assets"]
                        if asset.get("id") == material_selection.get("scene_asset_id")
                        and asset.get("store_id") == store["id"]
                        and asset.get("kind") == "scene"
                    ),
                    None,
                )
                scene_assets_by_shot = {}
                scene_decisions_by_shot = {}
                for assignment in material_selection.get("shot_scene_assignments") or []:
                    shot_order = int(assignment.get("shot_order") or 0)
                    use_scene_reference = assignment.get(
                        "use_scene_reference"
                    )
                    if not isinstance(use_scene_reference, bool):
                        use_scene_reference = bool(
                            int(assignment.get("scene_asset_id") or 0)
                        )
                    scene_asset_id = (
                        int(assignment.get("scene_asset_id") or 0)
                        if use_scene_reference else None
                    )
                    scene_decisions_by_shot[shot_order] = {
                        "use_scene_reference": use_scene_reference,
                        "scene_asset_id": scene_asset_id,
                    }
                    if not use_scene_reference:
                        continue
                    assigned_scene = next(
                        (
                            asset for asset in DB["assets"]
                            if asset.get("id") == scene_asset_id
                            and asset.get("store_id") == store["id"]
                            and asset.get("kind") == "scene"
                        ),
                        None,
                    )
                    if not assigned_scene:
                        return self.fail(
                            f"镜头 {shot_order} 的场景素材不存在或不属于当前门店"
                        )
                    scene_assets_by_shot[shot_order] = assigned_scene
                if scene_assets_by_shot and not scene:
                    scene = scene_assets_by_shot[min(scene_assets_by_shot)]

                def selected_scene_for_shot(shot_order):
                    decision = scene_decisions_by_shot.get(int(shot_order or 0))
                    if decision is not None:
                        if not decision.get("use_scene_reference"):
                            return None
                        return scene_assets_by_shot.get(int(shot_order or 0))
                    return scene
                product = next(
                    (
                        asset for asset in DB["assets"]
                        if asset.get("id") == material_selection.get("product_asset_id")
                        and asset.get("store_id") == store["id"]
                        and asset.get("kind") == "product"
                    ),
                    None,
                )
                if person_strategy == "brand_person" and not person:
                    return self.fail("人物素材不存在或不属于当前门店")
                if (
                    scene_strategy == "store_reference"
                    and not scene
                    and any(
                        decision.get("use_scene_reference")
                        for decision in scene_decisions_by_shot.values()
                    )
                ):
                    return self.fail("场景素材不存在或不属于当前门店")
                if material_selection.get("product_asset_id") and not product:
                    return self.fail("产品素材不存在或不属于当前门店")
                shot_rows = asset_plan.get("per_shot_requirements") or []
                actual_role_rows = []
                scene_override_to_store = (
                    scene_strategy == "store_reference"
                    and (asset_plan.get("scene") or {}).get("strategy") != "store_reference"
                )
                for row in shot_rows:
                    shot_order = int(
                        row.get("shot_order") or row.get("order") or 0
                    )
                    scene_decision = scene_decisions_by_shot.get(shot_order)
                    scene_reference_disabled = bool(
                        scene_decision is not None
                        and not scene_decision.get("use_scene_reference")
                    )
                    roles = []
                    planned_person_strategy = str(
                        row.get("person_strategy") or "no_people"
                    ).strip()
                    effective_person_strategy = planned_person_strategy
                    if (
                        planned_person_strategy == "brand_person"
                        and person_strategy == "brand_person"
                    ):
                        roles.append("person")
                    elif planned_person_strategy == "brand_person":
                        effective_person_strategy = "no_people"
                    if (
                        not scene_reference_disabled
                        and
                        scene_strategy == "store_reference"
                        and (
                            row.get("scene_strategy") == "store_reference"
                            or (
                                scene_override_to_store
                                and row.get("scene_strategy") != "none"
                            )
                        )
                    ):
                        roles.append("scene")
                    if row.get("product_requirement") != "unused" and product:
                        roles.append("product")
                    actual_role_rows.append({
                        **row,
                        "person_strategy": effective_person_strategy,
                        "scene_strategy": (
                            "none"
                            if scene_reference_disabled else
                            row.get("scene_strategy", "none")
                            if scene_strategy == (asset_plan.get("scene") or {}).get("strategy")
                            else scene_strategy
                            if row.get("scene_strategy") != "none"
                            else "none"
                        ),
                        "product_requirement": (
                            row.get("product_requirement", "unused")
                            if product else "unused"
                        ),
                        "required_roles": roles,
                        "reference_roles": list(roles),
                        "source_policy": (
                            "generated_world"
                            if scene_reference_disabled
                            else row.get("source_policy")
                        ),
                    })
                effective_asset_plan = json.loads(json.dumps(asset_plan, ensure_ascii=False))
                effective_asset_plan["per_shot_requirements"] = actual_role_rows
                effective_asset_plan["shots"] = json.loads(json.dumps(actual_role_rows, ensure_ascii=False))
                script_json = json.loads(json.dumps(preview["script_json"], ensure_ascii=False))
                script_json = apply_presenter_mode_to_script(
                    script_json,
                    presenter_mode,
                    include_scene=bool(scene),
                    include_product=bool(product),
                )
                compilation = compile_seedance20_ad_by_shot(
                    script_json,
                    effective_asset_plan,
                    person_strategy=person_strategy,
                    product_available=bool(product),
                )
                for request_index, request in enumerate(
                    compilation.get("requests") or []
                ):
                    if request_index >= len(script_json.get("shots") or []):
                        break
                    source_shot = script_json["shots"][request_index]
                    assigned_scene = selected_scene_for_shot(
                        int(source_shot.get("order") or request_index + 1)
                    )
                    request_input = request.get("input") or {}
                    if assigned_scene and "scene" in (
                        actual_role_rows[request_index].get("required_roles")
                        if request_index < len(actual_role_rows) else []
                    ):
                        evidence_rule = selected_scene_evidence_rule(
                            assigned_scene
                        )
                        request_input["prompt"] = (
                            str(request_input.get("prompt") or "").rstrip()
                            + "\n" + evidence_rule
                        )
                        request_input["negative_prompt"] = (
                            str(request_input.get("negative_prompt") or "").rstrip(
                                "， "
                            )
                            + "，参考图外的房间，虚构门头，虚构外立面，虚构招牌"
                        )
                if compilation["validation"]["errors"] or not compilation["requests"]:
                    return self.fail("这份脚本当前无法生成，请重新生成脚本")
                template = next((t for t in DB["templates"] if t.get("status") == "active" and t.get("industry") == store.get("industry")), None)
                template = template or next((t for t in DB["templates"] if t.get("status") == "active"), None)
                if (
                    not template
                    or (person_strategy == "brand_person" and not person)
                    or (
                        (asset_plan.get("product") or {}).get("level") == "required"
                        and not product
                    )
                ):
                    return self.fail("门店、素材或基础模板已失效，请刷新页面")
                profile = model_profile_for_id(body.get("model_profile_id"))
                role_union = {role for row in actual_role_rows for role in row.get("required_roles", [])}
                strict_scene_fidelity = preview.get("flow_type") == "local_campaign"
                reference_readiness = seedance_reference_readiness(
                    profile,
                    person,
                    None if strict_scene_fidelity else scene,
                    product,
                    require_product="product" in role_union,
                    require_scene="scene" in role_union and not strict_scene_fidelity,
                    require_person="person" in role_union,
                ) if profile.get("provider") == "seedance" else {"ready": True, "checks": []}
                if profile.get("provider") == "seedance":
                    known_scene_ids = {
                        item.get("asset_id")
                        for item in reference_readiness.get("checks", [])
                        if item.get("kind") == "scene"
                    }
                    provider = SeedanceVideoProvider(profile)
                    for assigned_scene in scene_assets_by_shot.values():
                        if assigned_scene.get("id") in known_scene_ids:
                            continue
                        if strict_scene_fidelity:
                            scene_url = str(assigned_scene.get("url") or "")
                            local_scene = (
                                ROOT / scene_url.lstrip("/")
                                if scene_url.startswith("/") else None
                            )
                            delivery = {
                                "ready": bool(local_scene and local_scene.is_file()),
                                "message": (
                                    "真实原图可用于保真成片"
                                    if local_scene and local_scene.is_file()
                                    else "真实门店原图已失效"
                                ),
                                "method": "local_fidelity_source",
                            }
                        else:
                            delivery = delivery_for_asset(
                                assigned_scene,
                                provider.asset_base_url,
                                UPLOADS,
                                live_check=False,
                                timeout=4,
                            )
                        reference_readiness["checks"].append({
                            "kind": "scene",
                            "label": "逐镜头门店场景图",
                            "asset_id": assigned_scene.get("id"),
                            "asset_name": assigned_scene.get("name", ""),
                            "ready": bool(delivery.get("ready")),
                            "message": delivery.get("message", ""),
                            "delivery_method": delivery.get("method", ""),
                        })
                    reference_readiness["ready"] = all(
                        item.get("ready")
                        for item in reference_readiness.get("checks", [])
                    )
                source_shots = script_json["shots"]
                generated_content = {
                    "title": (script_json.get("creative") or {}).get("title") or "创意门店广告",
                    "script_text": script_json.get("script_text", ""),
                    # V5: 传入视频方向，用于选择镜头 Profile
                    "video_goal": (script_json.get("execution_plan") or {}).get("video_goal") or preview.get("video_goal") or "project_ad",
                    "shots": [
                        {
                            "duration": int(source_shot.get("duration") or 5),
                            "dialogue": source_shot.get("dialogue", ""),
                            "shot_type": source_shot.get("shot_type", "中景"),
                            "character_action": source_shot.get("character_action", "自然表演"),
                            # V5: 完整字段链路，不再丢失 visual 和新分镜字段
                            "visual": source_shot.get("visual") or source_shot.get("visual_prompt") or "真实门店微型剧情",
                            "task_action": source_shot.get("task_action") or source_shot.get("character_action") or "自然讲解",
                            "opening_frame": source_shot.get("opening_frame", ""),
                            "scene_role": source_shot.get("scene_role", ""),
                            "camera_plan": source_shot.get("camera_plan") or source_shot.get("shot_type") or "中景",
                            "performance_note": source_shot.get("performance_note", ""),
                            "storyboard_stage": source_shot.get("storyboard_stage", ""),
                            "transition": source_shot.get("transition", ""),
                            "continuity_reference_strategy": source_shot.get(
                                "continuity_reference_strategy", ""
                            ),
                            "source_policy": source_shot.get("source_policy", ""),
                        }
                        for source_shot in source_shots
                    ],
                }
                plan = build_video_plan(
                    template, store, person, scene, generated_content,
                    next_id(DB["video_plans"]), user["id"], now(), profile,
                    target_duration=int(script_json.get("duration") or 10),
                    planner_source=preview.get("planner_source", "volcengine"),
                    planner_warning=preview.get("planner_warning"),
                    product=product,
                    presenter_mode=presenter_mode,
                    require_product_for_no_people=(
                        (asset_plan.get("product") or {}).get("level") == "required"
                    ),
                )
                for index, request in enumerate(compilation["requests"]):
                    if index >= len(plan["shots"]):
                        break
                    source_shot = source_shots[index]
                    role_row = (
                        actual_role_rows[index]
                        if index < len(actual_role_rows)
                        else {"required_roles": [], "reference_roles": []}
                    )
                    reference_ids = [
                        asset_id
                        for role, asset_id in (
                            ("person", (person or {}).get("id")),
                            (
                                "scene",
                                (selected_scene_for_shot(
                                    int(source_shot.get("order") or index + 1)
                                ) or {}).get("id"),
                            ),
                            ("product", (product or {}).get("id")),
                        )
                        if role in role_row.get("required_roles", []) and asset_id
                    ]
                    director_confirmed = (
                        source_shot.get("storyboard_stage")
                        == "director_confirmed"
                    )
                    scene_reference_disabled = bool(
                        scene_decisions_by_shot.get(
                            int(source_shot.get("order") or index + 1),
                            {},
                        ).get("use_scene_reference") is False
                    )
                    plan["shots"][index].update({
                        "prompt": (
                            plan["shots"][index]["prompt"]
                            if director_confirmed
                            and not scene_reference_disabled
                            else request["input"]["prompt"]
                        ),
                        "negative_prompt": request["input"]["negative_prompt"],
                        "prompt_compiler": (
                            "group-buy-director-seedance-2.0"
                            if director_confirmed else "seedance-2.0"
                        ),
                        "voice_role": source_shot.get("voice_role", ""),
                        "visual": source_shot.get("visual", ""),
                        "reference_roles": list(role_row.get("required_roles", [])),
                        "reference_assets": reference_ids,
                        "person_strategy": role_row.get("person_strategy", person_strategy),
                        "scene_strategy": role_row.get("scene_strategy", scene_strategy),
                        "product_requirement": role_row.get("product_requirement", "unused"),
                        "source_policy": (
                            role_row.get("source_policy")
                            or source_shot.get("source_intent")
                        ),
                    })
                plan["creative_json"] = script_json
                plan["creation_run_id"] = creation_run_id
                plan["asset_plan"] = effective_asset_plan
                plan["scene_asset_ids"] = sorted({
                    item.get("id")
                    for item in scene_assets_by_shot.values()
                    if item.get("id")
                }) or ([scene["id"]] if scene else [])
                plan["scene_fidelity_mode"] = (
                    "strict_real_source"
                    if strict_scene_fidelity
                    else "generative_reference"
                )
                plan["material_selection"] = json.loads(
                    json.dumps(material_selection, ensure_ascii=False)
                )
                plan["prompt_compilation"] = compilation
                plan["prompt_version"] = preview.get("prompt_version", "seedance20-store-ad-prompt/v1")
                plan["ad_preview_id"] = preview["id"]
                plan["generation_readiness"] = reference_readiness
                plan["coin_cost"] = int(preview.get("video_coin_cost") or video_coin_cost_for_duration(plan.get("target_duration")))
                if owner_run and int(owner_run.get("schema_version") or 0) >= 5:
                    try:
                        validate_schema_five_presenter_contract(
                            owner_run,
                            presenter_mode=plan.get("presenter_mode"),
                            person_asset_id=plan.get("person_asset_id"),
                        )
                    except CreationRunStageError as exc:
                        return self.fail(str(exc), exc.status)
                with LOCK:
                    if any(
                        old_plan.get("status") == "submitted"
                        or any(
                            job.get("plan_id") == old_plan.get("id")
                            for job in DB["jobs"]
                        )
                        for old_plan in DB["video_plans"]
                        if old_plan.get("ad_preview_id") == preview["id"]
                        and old_plan.get("user_id") == user["id"]
                    ):
                        return self.fail("这份脚本已经提交视频生成，不能再更换素材", 409)
                    invalidated = []
                    preview_snapshot = {
                        "status": preview.get("status"),
                        "plan_id": preview.get("plan_id"),
                        "material_selection": json.loads(json.dumps(
                            preview.get("material_selection"), ensure_ascii=False,
                        )),
                        "had_material_selection": "material_selection" in preview,
                    }
                    for old_plan in DB["video_plans"]:
                        if (
                            old_plan.get("ad_preview_id") == preview["id"]
                            and old_plan.get("user_id") == user["id"]
                            and old_plan.get("status") not in ("submitted", "invalidated")
                        ):
                            invalidated.append((old_plan, old_plan.get("status")))
                            old_plan["status"] = "invalidated"
                            old_plan["invalidated_at"] = now()
                    DB["video_plans"].append(plan)
                    preview["status"] = "planned"
                    preview["plan_id"] = plan["id"]
                    preview["material_selection"] = json.loads(
                        json.dumps(material_selection, ensure_ascii=False)
                    )
                    try:
                        save_db(DB)
                    except Exception:
                        DB["video_plans"].remove(plan)
                        for old_plan, old_status in invalidated:
                            old_plan["status"] = old_status
                            old_plan.pop("invalidated_at", None)
                        preview["status"] = preview_snapshot["status"]
                        if preview_snapshot["plan_id"] is None:
                            preview.pop("plan_id", None)
                        else:
                            preview["plan_id"] = preview_snapshot["plan_id"]
                        if preview_snapshot["had_material_selection"]:
                            preview["material_selection"] = preview_snapshot["material_selection"]
                        else:
                            preview.pop("material_selection", None)
                        return self.fail("视频计划保存失败，请稍后重试", 500)
                return self.send_json(public_video_plan(plan), 201)
            script = str(body.get("script_text", "")).strip()
            hit = next((w for w in SENSITIVE_WORDS if w in script), None)
            if hit:
                return self.fail(f"文案包含高风险表述“{hit}”，请修改后再试")
            store = store_for(user["id"])
            template = next((t for t in DB["templates"] if t["id"] == int(body.get("template_id", 0)) and t["status"] == "active"), None)
            try:
                presenter_mode = normalize_presenter_mode(body.get("presenter_mode"), body.get("person_asset_id"))
            except ValueError as exc:
                return self.fail(str(exc))
            person = next((a for a in DB["assets"] if a["id"] == int(body.get("person_asset_id", 0) or 0) and store and a["store_id"] == store["id"] and a["kind"] == "person"), None)
            scene = next((a for a in DB["assets"] if a["id"] == int(body.get("scene_asset_id", 0) or 0) and store and a["store_id"] == store["id"] and a["kind"] == "scene"), None)
            product = next((a for a in DB["assets"] if a["id"] == int(body.get("product_asset_id", 0) or 0) and store and a["store_id"] == store["id"] and a["kind"] == "product"), None)
            if not store or not template:
                return self.fail("请选择有效的模板")
            if presenter_mode == "none":
                person = None
                if not product:
                    return self.fail("无人物出镜必须选择产品或仪器素材")
            elif not person or not scene:
                return self.fail("请选择有效的人物和场景素材")
            profile = model_profile_for_id(body.get("model_profile_id"))
            try:
                target_duration = int(body.get("target_duration", 30))
            except (TypeError, ValueError):
                return self.fail("视频时长只能选择 20、30 或 40 秒")
            if target_duration not in (20, 30, 40):
                return self.fail("视频时长只能选择 20、30 或 40 秒")
            generated_content, planner_source, planner_warning = generate_script_content(
                template, store, script or template["script_text"], target_duration
            )
            plan = build_video_plan(
                template, store, person, scene, generated_content,
                next_id(DB["video_plans"]), user["id"], now(), profile,
                target_duration=target_duration,
                planner_source=planner_source,
                planner_warning=planner_warning,
                product=product,
                presenter_mode=presenter_mode,
            )
            plan["coin_cost"] = video_coin_cost_for_duration(plan.get("target_duration"))
            with LOCK:
                DB["video_plans"].append(plan)
                save_db(DB)
            return self.send_json(public_video_plan(plan), 201)
        if path == "/api/video-jobs":
            if user["role"] != "merchant":
                return self.fail("管理员不能创建商家任务")
            plan = next((p for p in DB["video_plans"] if p["id"] == int(body.get("plan_id", 0)) and p["user_id"] == user["id"]), None)
            if not plan:
                return self.fail("请先生成并确认分镜计划")
            try:
                requested_creation_run_id = int(
                    body.get("creation_run_id") or 0
                ) or None
            except (TypeError, ValueError):
                return self.fail("一键成片任务标识无效")
            owner_run = None
            if plan.get("creation_run_id"):
                if requested_creation_run_id != int(
                    plan.get("creation_run_id") or 0
                ):
                    return self.fail(
                        "视频计划必须通过关联的一键成片任务提交",
                        409,
                    )
                owner_run = next(
                    (
                        item for item in DB.get("creation_runs", [])
                        if item.get("id") == plan.get("creation_run_id")
                        and item.get("user_id") == user["id"]
                        and item.get("store_id") == plan.get("store_id")
                    ),
                    None,
                )
                if not owner_run:
                    return self.fail("一键成片任务已失效，不能提交视频", 409)
                if owner_run.get("selection_confirmed") is not True:
                    return self.fail(
                        "请先在一键成片流程中确认脚本",
                        409,
                    )
                if int(owner_run.get("video_plan_id") or 0) != plan["id"]:
                    return self.fail(
                        "视频计划与一键成片任务不匹配",
                        409,
                    )
                if plan.get("status") == "submitted":
                    if owner_run.get("status") not in {
                        "submitting", "submitted", "success", "failed",
                    }:
                        return self.fail(
                            "当前一键成片阶段不能读取视频任务",
                            409,
                        )
                elif owner_run.get("status") != "submitting":
                    return self.fail(
                        "当前一键成片阶段不能提交视频任务",
                        409,
                    )
                plan_coin_cost = int(
                    plan.get("coin_cost")
                    if plan.get("coin_cost") is not None
                    else video_coin_cost_for_duration(
                        plan.get("target_duration", 10)
                    )
                )
                try:
                    locked_coin_cost = int(owner_run.get(
                        "coin_cost_snapshot"
                    ))
                except (TypeError, ValueError):
                    locked_coin_cost = -1
                authorized_coin_cost = int(
                    (owner_run.get("billing_authorization") or {}).get(
                        "max_video_coin_cost", 0
                    ) or 0
                )
                if (
                    locked_coin_cost != plan_coin_cost
                    or authorized_coin_cost < plan_coin_cost
                ):
                    return self.fail(
                        "视频费用尚未通过一键成片任务确认",
                        409,
                    )
                if (
                    plan.get("status") != "submitted"
                    and not isinstance(self, _InternalWorkflowHandler)
                ):
                    return self.fail(
                        "一键成片视频任务只能由任务协调器提交",
                        409,
                    )
                try:
                    validate_schema_five_presenter_contract(
                        owner_run,
                        presenter_mode=plan.get("presenter_mode"),
                        person_asset_id=plan.get("person_asset_id"),
                    )
                except CreationRunStageError as exc:
                    return self.fail(str(exc), exc.status)
            elif requested_creation_run_id:
                return self.fail(
                    "视频计划不属于该一键成片任务",
                    409,
                )
            if plan.get("status") == "invalidated":
                return self.fail("这份计划已被新的素材选择替换，请使用最新计划", 409)
            if plan.get("status") == "submitted":
                existing_job = next((
                    item for item in DB["jobs"]
                    if item.get("plan_id") == plan["id"] and item.get("user_id") == user["id"]
                ), None)
                if existing_job:
                    try:
                        validate_job_presenter_lock(existing_job)
                        for existing_shot in existing_job.get(
                            "shot_jobs", []
                        ):
                            validate_job_presenter_lock(
                                existing_job, existing_shot,
                            )
                    except CreationRunStageError as exc:
                        return self.fail(str(exc), exc.status)
                    return self.send_json({**self.enrich_job(existing_job), "idempotent_replay": True})
                return self.fail("这份计划已经提交过")
            selected_profile = model_profile_for_id(body.get("model_profile_id"))
            if selected_profile.get("availability") == "coming_soon":
                return self.fail("这个生成档位暂未开放")
            try:
                presenter_mode = presenter_mode_for(plan)
            except ValueError as exc:
                return self.fail(str(exc))
            product_level = (plan.get("asset_plan") or {}).get("product", {}).get("level")
            require_no_people_product = (
                product_level == "required"
                if product_level in ("required", "recommended", "unused")
                else False
            )
            if require_no_people_product and not plan.get("product_asset_id"):
                return self.fail("无人物出镜必须选择产品或仪器素材")
            if presenter_mode in ("platform", "own") and not plan.get("person_asset_id"):
                return self.fail("人物素材已失效，请重新选择")
            if (
                selected_profile.get("provider") == "seedance"
                and plan.get("generation_mode") == "single_task"
            ):
                asset_bindings = plan.get("asset_bindings") or {}
                provider = SeedanceVideoProvider(selected_profile)
                reference_readiness = delivery_for_asset_bindings(
                    asset_bindings,
                    DB.get("assets", []),
                    store_id=plan.get("store_id"),
                    asset_base_url=provider.asset_base_url,
                    uploads_dir=UPLOADS,
                    live_check=True,
                    timeout=4,
                )
                if not provider.api_key:
                    reference_readiness["checks"].append({
                        "kind": "configuration",
                        "label": "Seedance 配置",
                        "asset_id": None,
                        "asset_name": "",
                        "ready": False,
                        "message": "未配置 VOLCENGINE_API_KEY",
                    })
                    reference_readiness["ready"] = False
                plan["generation_readiness"] = reference_readiness
                if not reference_readiness["ready"]:
                    missing = "；".join(
                        f"{item['label']}：{item['message']}"
                        for item in reference_readiness["checks"]
                        if not item.get("ready")
                    )
                    return self.fail(
                        f"暂时无法提交视频：{missing}"
                    )
            if (
                selected_profile.get("provider") == "seedance"
                and plan.get("generation_mode") != "single_task"
            ):
                person = next((a for a in DB["assets"] if a["id"] == plan.get("person_asset_id")), None)
                scene = next((a for a in DB["assets"] if a["id"] == plan.get("scene_asset_id")), None)
                product = next((a for a in DB["assets"] if a["id"] == plan.get("product_asset_id")), None)
                role_union = {
                    role
                    for shot in plan.get("shots", [])
                    for role in (
                        shot.get("reference_roles")
                        if isinstance(shot.get("reference_roles"), list)
                        else []
                    )
                }
                has_per_shot_routing = any(
                    "reference_roles" in shot for shot in plan.get("shots", [])
                )
                scene_policy_shots = [
                    shot for shot in plan.get("shots", [])
                    if "scene" in (
                        shot.get("reference_roles")
                        if isinstance(shot.get("reference_roles"), list)
                        else []
                    )
                ]
                strict_scene_fidelity = (
                    plan.get("scene_fidelity_mode") == "strict_real_source"
                    or (
                        plan.get("scene_fidelity_mode") == "per_shot"
                        and bool(scene_policy_shots)
                        and all(
                            shot.get("source_policy") == "exact_store_photo"
                            for shot in scene_policy_shots
                        )
                    )
                )
                reference_readiness = seedance_reference_readiness(
                    selected_profile,
                    person,
                    None if strict_scene_fidelity else scene,
                    product,
                    (
                        "product" in role_union
                        if has_per_shot_routing
                        else bool(presenter_mode == "none" or plan.get("product_asset_id"))
                    ),
                    require_scene=(
                        "scene" in role_union
                        if has_per_shot_routing
                        else bool(plan.get("scene_asset_id"))
                    ) and not strict_scene_fidelity,
                    verify_remote=True,
                    require_person=(
                        "person" in role_union
                        if has_per_shot_routing
                        else presenter_mode in ("platform", "own")
                    ),
                )
                referenced_scene_ids = {
                    asset_id
                    for shot in plan.get("shots", [])
                    for asset_id in (
                        shot.get("reference_assets")
                        if isinstance(shot.get("reference_assets"), list)
                        else []
                    )
                    if any(
                        asset.get("id") == asset_id
                        and asset.get("kind") == "scene"
                        for asset in DB["assets"]
                    )
                }
                checked_scene_ids = {
                    item.get("asset_id")
                    for item in reference_readiness.get("checks", [])
                    if item.get("kind") == "scene"
                }
                provider = SeedanceVideoProvider(selected_profile)
                for scene_id in sorted(referenced_scene_ids - checked_scene_ids):
                    assigned_scene = next(
                        (
                            asset for asset in DB["assets"]
                            if asset.get("id") == scene_id
                            and asset.get("store_id") == plan.get("store_id")
                            and asset.get("kind") == "scene"
                        ),
                        None,
                    )
                    if strict_scene_fidelity and assigned_scene:
                        scene_url = str(assigned_scene.get("url") or "")
                        local_scene = (
                            ROOT / scene_url.lstrip("/")
                            if scene_url.startswith("/") else None
                        )
                        delivery = {
                            "ready": bool(local_scene and local_scene.is_file()),
                            "message": (
                                "真实原图可用于保真成片"
                                if local_scene and local_scene.is_file()
                                else "真实门店原图已失效"
                            ),
                            "method": "local_fidelity_source",
                        }
                    else:
                        delivery = (
                            delivery_for_asset(
                                assigned_scene,
                                provider.asset_base_url,
                                UPLOADS,
                                live_check=True,
                                timeout=4,
                            )
                            if assigned_scene else {
                                "ready": False,
                                "message": "素材已失效",
                                "method": "missing",
                            }
                        )
                    reference_readiness["checks"].append({
                        "kind": "scene",
                        "label": "逐镜头门店场景图",
                        "asset_id": scene_id,
                        "asset_name": (assigned_scene or {}).get("name", ""),
                        "ready": bool(delivery.get("ready")),
                        "message": delivery.get("message", ""),
                        "delivery_method": delivery.get("method", ""),
                    })
                reference_readiness["ready"] = all(
                    item.get("ready")
                    for item in reference_readiness.get("checks", [])
                )
                plan["generation_readiness"] = reference_readiness
                if not reference_readiness["ready"]:
                    missing = "；".join(item["label"] + item["message"] for item in reference_readiness["checks"] if not item["ready"])
                    return self.fail(f"暂时无法提交视频：{missing}")
            plan["model_profile_json"] = selected_profile
            video_coin_cost = int(plan["coin_cost"]) if "coin_cost" in plan else video_coin_cost_for_duration(plan.get("target_duration", 10))
            if int(user.get("coin_balance", 0)) < video_coin_cost:
                return self.fail(f"{BILLING_NAME}余额不足，请先充值")
            created = now()
            shot_jobs = []
            for shot in plan["shots"]:
                shot_jobs.append({
                    **json.loads(json.dumps(shot, ensure_ascii=False)),
                    "status": "queued",
                    "provider_job_id": None,
                    "result_url": None,
                    "cost": 0,
                    "error": None,
                    "retry_count": 0,
                })
            job = {
                "id": next_id(DB["jobs"]),
                "user_id": user["id"],
                "store_id": plan["store_id"],
                "template_id": plan["template_id"],
                "template_version": plan["template_version"],
                "plan_id": plan["id"],
                "creation_run_id": plan.get("creation_run_id"),
                "plan_json": json.loads(json.dumps(plan, ensure_ascii=False)),
                "model_profile_json": plan["model_profile_json"],
                "model_profile_id": plan["model_profile_json"].get("id"),
                "presenter_mode": presenter_mode,
                "person_asset_id": plan.get("person_asset_id"),
                "scene_asset_id": plan.get("scene_asset_id"),
                "scene_asset_ids": list(plan.get("scene_asset_ids") or []),
                "scene_fidelity_mode": plan.get(
                    "scene_fidelity_mode", "generative_reference"
                ),
                "product_asset_id": plan.get("product_asset_id"),
                "asset_plan": json.loads(json.dumps(plan.get("asset_plan") or {}, ensure_ascii=False)),
                "material_selection": json.loads(json.dumps(plan.get("material_selection") or {}, ensure_ascii=False)),
                "asset_bindings": json.loads(json.dumps(
                    plan.get("asset_bindings") or {},
                    ensure_ascii=False,
                )),
                "quality_tier": "standard",
                "title": plan.get("title"),
                "script_text": plan["script_text"],
                "duration_seconds": plan["target_duration"],
                "aspect_ratio": plan["aspect_ratio"],
                "shot_jobs": shot_jobs,
                "status": "planning",
                "provider": plan.get("model_profile_json", {}).get("provider") or PROVIDER.name,
                "model": plan.get("model_profile_json", {}).get("model"),
                "result_video_url": None,
                "cost_amount": 0,
                "estimated_cost": plan.get("estimated_cost", 0),
                "failure_stage": None,
                "error_message": None,
                "created_at": created,
                "finished_at": None,
                "quota_charged": False,
                "coin_cost": video_coin_cost,
                "coin_charged": True,
            }
            try:
                validate_job_presenter_lock(job)
                for shot in job["shot_jobs"]:
                    validate_job_presenter_lock(job, shot)
            except CreationRunStageError as exc:
                return self.fail(str(exc), exc.status)
            with LOCK:
                # Submission, charging, and the plan state change form one
                # transaction.  Re-check them under the same lock so two tabs
                # cannot create duplicate jobs or charge twice.
                locked_plan = next((
                    item for item in DB["video_plans"]
                    if item["id"] == plan["id"] and item["user_id"] == user["id"]
                ), None)
                existing_job = next((
                    item for item in DB["jobs"]
                    if item.get("plan_id") == plan["id"] and item.get("user_id") == user["id"]
                ), None)
                if existing_job:
                    return self.send_json({**self.enrich_job(existing_job), "idempotent_replay": True})
                if not locked_plan or locked_plan.get("status") in ("submitted", "invalidated"):
                    return self.fail("这份计划已经提交过", 409)
                try:
                    validate_job_presenter_lock(job)
                    for shot in job["shot_jobs"]:
                        validate_job_presenter_lock(job, shot)
                except CreationRunStageError as exc:
                    return self.fail(str(exc), exc.status)
                job["id"] = next_id(DB["jobs"])
                balance_before = int(user.get("coin_balance", 0))
                transaction_count = len(DB["coin_transactions"])
                plan_status_before = locked_plan.get("status")
                had_plan_job_id = "job_id" in locked_plan
                plan_job_id_before = locked_plan.get("job_id")
                try:
                    spend_coins(user, video_coin_cost, "生成视频", "video_job", job["id"])
                except ValueError as exc:
                    return self.fail(str(exc))
                DB["jobs"].append(job)
                locked_plan["status"] = "submitted"
                locked_plan["job_id"] = job["id"]
                try:
                    save_db(DB)
                except Exception:
                    if job in DB["jobs"]:
                        DB["jobs"].remove(job)
                    user["coin_balance"] = balance_before
                    del DB["coin_transactions"][transaction_count:]
                    locked_plan["status"] = plan_status_before
                    if had_plan_job_id:
                        locked_plan["job_id"] = plan_job_id_before
                    else:
                        locked_plan.pop("job_id", None)
                    return self.fail("任务保存失败，本次没有扣点，请稍后重试", 500)
            try:
                threading.Thread(target=process_job, args=(job["id"],), daemon=True).start()
            except Exception as exc:
                with LOCK:
                    merchant = next((item for item in DB["users"] if item["id"] == job["user_id"]), None)
                    if merchant and job.get("coin_charged") and not job.get("coin_refunded"):
                        refund_coins(merchant, int(job.get("coin_cost", 0) or 0), "任务启动失败自动退回", "video_job_refund", job["id"])
                        job["coin_refunded"] = True
                        job["refund_reason"] = f"任务未能启动，已自动退回{BILLING_NAME}"
                    job["status"] = "failed"
                    job["error_message"] = f"后台任务启动失败：{str(exc)[:160]}"
                    job["finished_at"] = now()
                    save_db(DB)
                return self.fail("视频任务后台启动失败，本次点数已经退回", 500)
            return self.send_json(self.enrich_job(job), 201)
        if path == "/api/admin/users" and user["role"] == "admin":
            account = str(body.get("account", "")).strip()
            password = str(body.get("password", "")).strip()
            if not re.match(r"^[A-Za-z0-9_]{4,24}$", account):
                return self.fail("账号需为 4–24 位字母、数字或下划线")
            if len(password) < 8:
                return self.fail("初始密码至少需要 8 位")
            if any(u["account"] == account for u in DB["users"]):
                return self.fail("账号已存在")
            with LOCK:
                uid = next_id(DB["users"])
                initial_coins = int(body.get("coin_balance", 22000) or 22000)
                new_user = {"id": uid, "account": account, "password_hash": password_hash(password), "role": "merchant", "quota_total": int(body.get("quota_total", 10)), "quota_used": 0, "coin_balance": initial_coins, "enabled": True, "created_at": now()}
                DB["users"].append(new_user)
                add_coin_transaction(uid, initial_coins, "初始赠送", "admin_adjust", user["id"])
                store = {"id": next_id(DB["stores"]), "user_id": uid, "name": str(body.get("store_name", "新测试门店")), "industry": body.get("industry", "美业"), "city": "", "description": "", "main_project": "", "created_at": now()}
                DB["stores"].append(store)
                new_user["active_store_id"] = store["id"]
                ensure_platform_assets_for_store(DB, store)
                save_db(DB)
            return self.send_json(public_user(new_user), 201)
        match = re.match(r"/api/admin/users/(\d+)/recharge$", path)
        if match and user["role"] == "admin":
            target = next((u for u in DB["users"] if u["id"] == int(match.group(1)) and u["role"] == "merchant"), None)
            if not target:
                return self.fail("商家账号不存在", 404)
            with LOCK:
                try:
                    recharge_coins(target, int(body.get("amount", 0) or 0), "管理员充值", "admin_adjust", user["id"])
                except ValueError as exc:
                    return self.fail(str(exc))
                save_db(DB)
            return self.send_json(public_user(target))
        if path == "/api/admin/templates" and user["role"] == "admin":
            with LOCK:
                item = {"id": next_id(DB["templates"]), "title": str(body.get("title", "新模板")), "industry": body.get("industry", "美业"), "video_type": body.get("video_type", "口播"), "script_text": str(body.get("script_text", "")), "prompt_template": str(body.get("prompt_template", "")), "risk_level": body.get("risk_level", "normal"), "status": "active", "created_at": now()}
                DB["templates"].append(item)
                save_db(DB)
            return self.send_json(item, 201)
        match = re.match(r"/api/admin/video-jobs/(\d+)/retry$", path)
        if match and user["role"] == "admin":
            with LOCK:
                job = next((j for j in DB["jobs"] if j["id"] == int(match.group(1))), None)
                if not job:
                    return self.fail("任务不存在", 404)
                if video_job_submission_is_ambiguous(job):
                    return self.send_json(
                        seedance_submission_ambiguous_payload(job), 409,
                    )
                if job.get("coin_refunded"):
                    return self.fail("这个任务已经全额退款，请让商家重新确认扣点后再生成", 409)
                failed_shots = [shot for shot in job.get("shot_jobs", []) if shot.get("status") == "failed"]
                composition_retry = bool(
                    job.get("failure_stage") == "composing"
                    and job.get("shot_jobs")
                    and all(
                        shot.get("status") == "success"
                        for shot in job.get("shot_jobs", [])
                    )
                )
                if not failed_shots and not composition_retry:
                    return self.fail("任务已经在处理或没有可恢复步骤", 409)
                if any(
                    shot.get("status") == "generating"
                    for shot in job.get("shot_jobs", [])
                ):
                    return self.fail("任务已有片段正在生成", 409)
                try:
                    validate_job_presenter_lock(job)
                    for failed_shot in failed_shots:
                        validate_job_presenter_lock(job, failed_shot)
                except CreationRunStageError as exc:
                    return self.fail(str(exc), exc.status)
                for shot in failed_shots:
                    shot["status"] = "queued"
                    shot["provider_job_id"] = None
                    shot["retry_count"] = int(shot.get("retry_count", 0)) + 1
                job.update({
                    "status": "queued",
                    "error_message": None,
                    "failure_stage": None,
                    "finished_at": None,
                })
                save_db(DB)
            threading.Thread(target=process_job, args=(job["id"],), daemon=True).start()
            return self.send_json(self.enrich_job(job))
        match = re.match(r"/api/video-jobs/(\d+)/shots/(\d+)/retry$", path)
        if match:
            with LOCK:
                job = next((j for j in DB["jobs"] if j["id"] == int(match.group(1)) and (user["role"] == "admin" or j["user_id"] == user["id"])), None)
                if not job:
                    return self.fail("任务不存在", 404)
                shot = next((s for s in job.get("shot_jobs", []) if int(s["order"]) == int(match.group(2))), None)
                if video_job_submission_is_ambiguous(job):
                    return self.send_json(
                        seedance_submission_ambiguous_payload(job), 409,
                    )
                if not shot or shot.get("status") != "failed":
                    return self.fail("这个镜头已经在处理或当前不能重试", 409)
                failed_shots = [
                    item for item in job.get("shot_jobs", [])
                    if item.get("status") == "failed"
                ]
                try:
                    validate_job_presenter_lock(job)
                    for failed_shot in failed_shots:
                        validate_job_presenter_lock(job, failed_shot)
                except CreationRunStageError as exc:
                    return self.fail(str(exc), exc.status)
                if any(
                    item.get("status") == "generating"
                    for item in job.get("shot_jobs", [])
                ):
                    return self.fail("同一任务已有镜头正在重试，请等待完成后再操作", 409)
                merchant = next((item for item in DB["users"] if item["id"] == job["user_id"]), None)
                if job.get("coin_refunded") and not body.get("confirm_recharge"):
                    return self.fail(f"这个任务已经退回{BILLING_NAME}，请确认重新扣点后再重试", 409)
                job_snapshot = json.loads(json.dumps(job, ensure_ascii=False))
                balance_before = int((merchant or {}).get("coin_balance", 0))
                transaction_count = len(DB["coin_transactions"])
                if job.get("coin_refunded"):
                    if not merchant:
                        return self.fail("商家账号不存在，无法重新扣点", 409)
                    try:
                        spend_coins(
                            merchant,
                            int(job.get("coin_cost", 0) or 0),
                            "退款任务确认重试",
                            "video_job_retry",
                            job["id"],
                        )
                    except ValueError as exc:
                        return self.fail(str(exc))
                    job["coin_refunded"] = False
                    job["refund_reason"] = None
                for failed_shot in failed_shots:
                    failed_shot["status"] = "queued"
                    failed_shot["error"] = None
                    failed_shot["provider_job_id"] = None
                    failed_shot["retry_count"] = int(
                        failed_shot.get("retry_count", 0)
                    ) + 1
                job.update({
                    "status": "queued",
                    "error_message": None,
                    "failure_stage": None,
                    "finished_at": None,
                })
                try:
                    save_db(DB)
                except Exception:
                    job.clear()
                    job.update(job_snapshot)
                    if merchant:
                        merchant["coin_balance"] = balance_before
                    del DB["coin_transactions"][transaction_count:]
                    return self.fail("重试状态保存失败，请稍后再试", 500)
            threading.Thread(target=process_job, args=(job["id"],), daemon=True).start()
            return self.send_json(self.enrich_job(job))
        return self.fail("接口不存在", 404)

    def api_put(self, path, body):
        user = self.auth()
        if not user:
            return self.fail("请先登录", 401)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)"
            r"/revisions/(\d+)/draft",
            path,
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可修改团购共创 AI 新稿", 403)
            try:
                revision_id = _group_buy_cocreate_path_revision(
                    body, match.group(2)
                )
                draft = body.get("draft")
                if not isinstance(draft, dict):
                    raise GroupBuyCocreateError(
                        "script_draft_invalid",
                        "请提交完整的 AI 新稿 draft",
                        status=400,
                    )
                result = create_group_buy_cocreate_service().save_pending_draft(
                    user_id=user["id"],
                    session_id=int(match.group(1)),
                    request_id=body.get("request_id"),
                    revision_id=revision_id,
                    draft=draft,
                    base_revision=body.get("base_revision"),
                    session_version=body.get("session_version"),
                    expected_pending_hash=body.get(
                        "expected_pending_hash"
                    ),
                )
                return self.send_json(
                    public_group_buy_cocreate_response(result, self)
                )
            except GroupBuyCocreateError as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(
            r"/api/group-buy/co-creation-sessions/(\d+)/draft", path
        )
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可修改团购共创脚本", 403)
            draft = body.get("draft")
            if not isinstance(draft, dict):
                draft = {
                    "schema_version": body.get("schema_version", 2),
                    "title": body.get("title"),
                    "target_duration": body.get(
                        "target_duration",
                        body.get(
                            "target_duration_seconds",
                            body.get("total_duration"),
                        ),
                    ),
                    "dialogue_segments": body.get("dialogue_segments"),
                    "visual_brief": body.get("visual_brief"),
                    "visual_beats": body.get("visual_beats", []),
                    "asset_requirements": body.get(
                        "asset_requirements", {}
                    ),
                }
            try:
                result = create_group_buy_cocreate_service().save_manual_draft(
                    user_id=user["id"],
                    session_id=int(match.group(1)),
                    request_id=body.get("request_id"),
                    draft=draft,
                    base_revision=body.get("base_revision"),
                    session_version=body.get("session_version"),
                )
                return self.send_json(
                    public_group_buy_cocreate_response(result, self)
                )
            except GroupBuyCocreateError as exc:
                return self.send_json(exc.as_dict(), exc.status)
        match = re.fullmatch(r"/api/voice-assets/(\d+)", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可修改自己的声音素材", 403)
            active = store_for(user["id"])
            if not active:
                return self.fail("请先选择有效门店")
            asset_id = int(match.group(1))
            with LOCK:
                record = next(
                    (
                        item for item in DB.get("voice_assets", [])
                        if item.get("id") == asset_id
                        and item.get("user_id") == user["id"]
                        and item.get("store_id") == active["id"]
                    ),
                    None,
                )
                snapshot = (
                    json.loads(json.dumps(record, ensure_ascii=False))
                    if record else None
                )
                try:
                    updated = create_voice_asset_service().rename_voice_asset(
                        user_id=user["id"],
                        store_id=active["id"],
                        voice_asset_id=asset_id,
                        name=body.get("name"),
                    )
                    save_db(DB)
                except VoiceAssetError as exc:
                    return self.fail(
                        str(exc),
                        404 if "不存在" in str(exc) else 400,
                    )
                except Exception:
                    if record is not None and snapshot is not None:
                        record.clear()
                        record.update(snapshot)
                    return self.fail("声音素材保存失败，请稍后重试", 500)
            return self.send_json(public_voice_asset(updated))
        if path == "/api/presenter-profile":
            if user["role"] != "merchant":
                return self.fail("仅商家可维护老板人设", 403)
            store = store_for(user["id"])
            if not store:
                return self.fail("请先完善门店资料")
            existing_profile = default_presenter_profile(store["id"])
            normalized_input = {
                **(
                    json.loads(json.dumps(existing_profile, ensure_ascii=False))
                    if existing_profile else {}
                ),
                **body,
            }
            try:
                normalized = normalize_presenter_profile_input(
                    normalized_input, store,
                )
            except CreationRunStageError as exc:
                return self.fail(str(exc), exc.status)
            except ValueError as exc:
                return self.fail(str(exc))
            with LOCK:
                profile = existing_profile
                if profile:
                    snapshot = json.loads(json.dumps(profile, ensure_ascii=False))
                    profile.update(normalized)
                    profile["updated_at"] = now()
                else:
                    profile = {
                        "id": next_id(DB["presenter_profiles"]),
                        "store_id": store["id"],
                        **normalized,
                        "created_at": now(),
                        "updated_at": now(),
                    }
                    DB["presenter_profiles"].append(profile)
                    snapshot = None
                try:
                    save_db(DB)
                except Exception:
                    if snapshot is None:
                        DB["presenter_profiles"].remove(profile)
                    else:
                        profile.clear()
                        profile.update(snapshot)
                    return self.fail("老板人设保存失败，请稍后重试", 500)
            return self.send_json({
                "profile": public_presenter_profile(profile)
            })
        match = re.fullmatch(r"/api/store-offers/(\d+)", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可修改自己的团购项目", 403)
            store = store_for(user["id"])
            offer = next(
                (
                    item for item in DB.get("store_offers", [])
                    if store
                    and item.get("id") == int(match.group(1))
                    and item.get("store_id") == store["id"]
                ),
                None,
            )
            if not offer:
                return self.fail("团购项目不存在", 404)
            if offer.get("status") != "active":
                return self.fail("已归档的团购项目不能修改", 409)
            try:
                normalized = normalized_store_offer(body, existing=offer)
            except ValueError as exc:
                return self.fail(str(exc))
            with LOCK:
                old_offer = json.loads(json.dumps(offer, ensure_ascii=False))
                next_version = int(offer.get("version") or 1) + 1
                offer.clear()
                offer.update(normalized)
                offer["version"] = next_version
                offer["updated_at"] = now()
                try:
                    save_db(DB)
                except Exception:
                    offer.clear()
                    offer.update(old_offer)
                    return self.fail("团购项目保存失败，请稍后重试", 500)
            return self.send_json(offer)
        match = re.match(r"/api/admin/portrait-verifications/(\d+)$", path)
        if match:
            if user["role"] != "admin":
                return self.fail("仅管理员可处理真人认证申请", 403)
            verification_id = int(match.group(1))
            requested_status = str(body.get("status", "")).strip() if "status" in body else None
            if requested_status is not None and requested_status not in PORTRAIT_VERIFICATION_STATUSES:
                return self.fail("请选择有效的认证状态")
            requested_verification_url = str(body.get("verification_url", "") or "").strip() if "verification_url" in body else None
            if requested_verification_url and not requested_verification_url.startswith("https://"):
                return self.fail("认证链接必须以 https:// 开头")
            qr_image_data = body.get("qr_image_data")
            raw = None
            ext = ""
            if qr_image_data:
                try:
                    raw, ext = decode_image_data(qr_image_data, 3 * 1024 * 1024)
                except ValueError as exc:
                    return self.fail(str(exc))
            asset_id = ""
            if body.get("volcengine_asset_id"):
                try:
                    asset_id = normalize_volcengine_asset_id(body.get("volcengine_asset_id"))
                except ValueError as exc:
                    return self.fail(str(exc))
            new_qr_path = None
            if raw is not None:
                filename = f"portrait-qr-{verification_id}-{secrets.token_hex(4)}.{ext}"
                new_qr_path = UPLOADS / filename
                try:
                    new_qr_path.write_bytes(raw)
                except OSError as exc:
                    return self.fail(f"二维码图片保存失败：{str(exc)[:120]}", 500)
            with LOCK:
                # Re-read every mutable value under the same lock used for the
                # transition and save.  A slower concurrent admin request must
                # not roll a newly completed verification backward or delete
                # the QR file installed by the winning request.
                item = next((x for x in DB["portrait_verifications"] if x.get("id") == verification_id), None)
                if not item:
                    if new_qr_path:
                        new_qr_path.unlink(missing_ok=True)
                    return self.fail("认证申请不存在", 404)
                asset = next((a for a in DB["assets"] if a.get("id") == item.get("person_asset_id")), None)
                if not asset:
                    if new_qr_path:
                        new_qr_path.unlink(missing_ok=True)
                    return self.fail("关联人物素材已被删除", 409)
                current_status = str(item.get("status") or "pending")
                status = requested_status or current_status
                if status not in PORTRAIT_VERIFICATION_TRANSITIONS.get(current_status, {current_status}):
                    if new_qr_path:
                        new_qr_path.unlink(missing_ok=True)
                    return self.fail("认证状态不能跳过必要步骤或回退；请按二维码准备、平台接收、完成绑定的顺序处理")
                verification_url = requested_verification_url
                if verification_url is None:
                    verification_url = str(item.get("verification_url", "") or "").strip()
                old_qr_url = str(item.get("qr_image_url", "") or "")
                new_qr_url = f"/data/uploads/{new_qr_path.name}" if new_qr_path else old_qr_url
                if status in ("qr_ready", "submitted", "completed") and not (new_qr_url or verification_url):
                    if new_qr_path:
                        new_qr_path.unlink(missing_ok=True)
                    return self.fail("请先上传火山邀请二维码或填写认证链接")
                existing_asset_id = str(item.get("volcengine_asset_id") or asset.get("volcengine_asset_id") or "")
                if status == "completed":
                    if current_status == "completed":
                        if asset_id and asset_id != existing_asset_id:
                            if new_qr_path:
                                new_qr_path.unlink(missing_ok=True)
                            return self.fail("已完成的真人素材不能改绑其他 Asset ID", 409)
                        asset_id = existing_asset_id
                    elif not asset_id:
                        if new_qr_path:
                            new_qr_path.unlink(missing_ok=True)
                        return self.fail("请填写火山素材详情中的 Asset ID")
                elif asset_id:
                    if new_qr_path:
                        new_qr_path.unlink(missing_ok=True)
                    return self.fail("只有完成认证时才能绑定 Asset ID")
                old_item = dict(item)
                old_asset = dict(asset)
                item["status"] = status
                item["verification_url"] = verification_url
                item["qr_image_url"] = new_qr_url
                item["operator_note"] = str(body.get("operator_note", item.get("operator_note", "")) or "").strip()[:500]
                item["updated_at"] = now()
                if status == "qr_ready":
                    item["qr_ready_at"] = now()
                elif status == "completed":
                    item["volcengine_asset_id"] = asset_id
                    item["completed_at"] = now()
                    asset["volcengine_asset_id"] = asset_id
                    asset["verification_request_id"] = item["id"]
                    asset["verified_bound_at"] = now()
                elif status == "rejected":
                    item["rejected_at"] = now()
                try:
                    save_db(DB)
                except Exception as exc:
                    item.clear()
                    item.update(old_item)
                    asset.clear()
                    asset.update(old_asset)
                    if new_qr_path:
                        new_qr_path.unlink(missing_ok=True)
                    return self.fail(f"认证进度保存失败：{str(exc)[:120]}", 500)
            if new_qr_path and old_qr_url.startswith("/data/uploads/portrait-qr-"):
                (ROOT / old_qr_url.lstrip("/")).unlink(missing_ok=True)
            return self.send_json(public_portrait_verification(item, include_internal=True))
        match = re.match(r"/api/assets/(\d+)$", path)
        if match:
            if user["role"] != "merchant":
                return self.fail("仅商家可修改自己的素材", 403)
            store = store_for(user["id"])
            asset = next((a for a in DB["assets"] if a["id"] == int(match.group(1)) and store and a["store_id"] == store["id"]), None)
            if not asset:
                return self.fail("素材不存在", 404)
            if asset.get("is_platform_asset"):
                return self.fail("平台虚拟人物不能修改")
            if "volcengine_asset_id" in body or "public_url" in body:
                return self.fail("云端素材由系统自动上传和绑定，商家无需填写素材编号或公网地址", 403)
            for key in ("name", "description"):
                if key in body:
                    asset[key] = str(body[key]).strip()
            if "scene_role" in body and asset.get("kind") == "scene":
                scene_role = str(body.get("scene_role") or "").strip()
                if scene_role not in STORE_SCENE_ROLES:
                    return self.fail("请选择有效的门店场景类型")
                asset["scene_role"] = scene_role
            if "consent_checked" in body and asset.get("kind") == "person":
                asset["consent_checked"] = bool(body["consent_checked"])
                if asset["consent_checked"]:
                    asset["trusted_consent_at"] = now()
            save_db(DB)
            return self.send_json(public_asset(asset, live_check=asset.get("kind") in ("scene", "product")))
        if path == "/api/store":
            if user["role"] != "merchant":
                return self.fail("仅商家可修改门店资料", 403)
            try:
                profile_updates = normalized_store_profile(body)
            except ValueError as exc:
                return self.fail(str(exc))
            simple_profile_requested = any(
                key in body
                for key in (
                    "script_brief",
                    "store_brief",
                    "offer_brief",
                    "group_buy_text",
                    "script_profile_saved",
                )
            )
            simple_profile = None
            if simple_profile_requested:
                try:
                    simple_profile = normalized_script_profile(body)
                except ValueError as exc:
                    return self.fail(str(exc))
            with LOCK:
                store = store_for(user["id"])
                created_store = store is None
                old_store = (
                    json.loads(json.dumps(store, ensure_ascii=False))
                    if store else None
                )
                previous_active_id = user.get("active_store_id")
                asset_count = len(DB.get("assets", []))
                if not store:
                    store = {
                        "id": next_id(DB["stores"]),
                        "user_id": user["id"],
                        "name": "",
                        "industry": "按摩推拿" if simple_profile else "美业",
                        "city": "",
                        "description": "",
                        "main_project": "",
                        "business_district": "",
                        "address": "",
                        "store_features": [],
                        "professional_strengths": [],
                        "environment_strengths": [],
                        "target_customers": [],
                        "default_cta": "",
                        "forbidden_claims": [],
                        "created_at": now(),
                    }
                    DB["stores"].append(store)
                    user["active_store_id"] = store["id"]
                    ensure_platform_assets_for_store(DB, store)
                for key in (
                    "name", "industry", "city", "description", "main_project",
                ):
                    if key in body:
                        store[key] = str(body[key]).strip()
                store.update(profile_updates)
                if simple_profile:
                    simple_updates = {
                        "name": simple_profile["name"],
                        "city": simple_profile["city"],
                        "description": simple_profile["script_brief"],
                        "script_brief": simple_profile["script_brief"],
                        "script_profile_saved": True,
                        "profile_incomplete": False,
                        "onboarding_source": "script_factory_profile",
                        "script_profile_saved_at": now(),
                    }
                    if "offer_brief" in body or "group_buy_text" in body:
                        simple_updates["offer_brief"] = simple_profile["offer_brief"]
                    store.update(simple_updates)
                    if not str(store.get("industry") or "").strip():
                        store["industry"] = "按摩推拿"
                store["updated_at"] = now()
                try:
                    save_db(DB)
                except Exception:
                    if created_store:
                        if store in DB["stores"]:
                            DB["stores"].remove(store)
                        del DB["assets"][asset_count:]
                    elif old_store is not None:
                        store.clear()
                        store.update(old_store)
                    if previous_active_id is None:
                        user.pop("active_store_id", None)
                    else:
                        user["active_store_id"] = previous_active_id
                    return self.fail("门店资料保存失败，请稍后重试", 500)
            return self.send_json(store)
        if path == "/api/ad-idea-state":
            if user["role"] != "merchant":
                return self.fail("管理员不能保存商家创意状态")
            store = store_for(user["id"])
            if not store:
                return self.fail("请先完善门店资料")
            video_goal = str(body.get("video_goal", "project_ad")).strip()
            if video_goal not in ("ip_building", "project_ad", "store_traffic"):
                return self.fail("请选择有效的视频方向")
            ad_kind = normalized_ad_kind(video_goal, body.get("ad_kind"))
            record = next((x for x in DB["ad_ideas"] if x["id"] == int(body.get("idea_record_id", 0) or 0) and x["user_id"] == user["id"] and x["store_id"] == store["id"]), None)
            if not record:
                return self.fail("创意记录不存在", 404)
            is_legacy_record = (
                "creation_mode" not in record
                or "target_duration" not in record
            )
            requested_presenter_preference = str(
                body.get("presenter_preference") or ""
            ).strip().lower()
            try:
                presenter_mode = normalize_presenter_mode(body.get("presenter_mode") or record.get("presenter_mode"))
                presenter_preference = normalize_presenter_preference(
                    body.get("presenter_preference") or record.get("presenter_preference"),
                    presenter_mode,
                )
                record_presenter_preference = normalize_presenter_preference(
                    record.get("presenter_preference"), record.get("presenter_mode", "platform"),
                )
            except ValueError as exc:
                return self.fail(str(exc))
            if (
                is_legacy_record
                and requested_presenter_preference in ("", "auto")
            ):
                presenter_mode = presenter_mode_for(record)
                presenter_preference = record_presenter_preference
            if record.get("video_goal", "project_ad") != video_goal or normalized_ad_kind(video_goal, record.get("ad_kind")) != ad_kind:
                return self.fail("创意记录与当前广告方向不匹配", 409)
            if presenter_mode_for(record) != presenter_mode:
                return self.fail("创意记录与当前出镜方式不匹配", 409)
            creation_mode = normalize_creation_mode(record.get("creation_mode", "standard"))
            target_duration = normalize_target_duration(record.get("target_duration", 30))
            ideas = record.get("ideas_json", {}).get("ideas", [])
            index = min(max(int(body.get("selected_idea_index", 0) or 0), 0), max(0, len(ideas) - 1))
            if not is_legacy_record and presenter_preference != record_presenter_preference:
                return self.fail("创意记录与当前人物偏好不匹配", 409)
            if is_legacy_record:
                with LOCK:
                    record["selected_idea_index"] = index
                    record["last_selected_at"] = now()
                    legacy_state = next((
                        item for item in DB["idea_goal_states"]
                        if item.get("user_id") == user["id"]
                        and item.get("store_id") == store["id"]
                        and item.get("idea_record_id") == record["id"]
                        and "creation_mode" not in item
                    ), None)
                    if legacy_state:
                        legacy_state.update({"selected_idea_index": index, "updated_at": now()})
                    save_db(DB)
                return self.send_json(
                    public_idea_goal_state(legacy_state)
                    if legacy_state else {
                        "legacy": True,
                        "idea_record_id": record["id"],
                        "selected_idea_index": index,
                    }
                )
            with LOCK:
                record["selected_idea_index"] = index
                record["last_selected_at"] = now()
                state = idea_goal_state_for(
                    user["id"], store["id"], video_goal, ad_kind, True, presenter_mode,
                    creation_mode, target_duration, record.get("creative_module_ids", []),
                    record_presenter_preference,
                )
                state.update({
                    "idea_record_id": record["id"],
                    "selected_idea_index": index,
                    "creation_mode": creation_mode,
                    "target_duration": target_duration,
                    "creative_module_ids": list(record.get("creative_module_ids") or []),
                    "creative_chat_id": record.get("creative_chat_id"),
                    "updated_at": now(),
                })
                save_db(DB)
            return self.send_json(public_idea_goal_state(state))
        match = re.match(r"/api/admin/benchmarks/(\d+)/analysis$", path)
        if match and user["role"] == "admin":
            item = next((x for x in DB["benchmarks"] if x["id"] == int(match.group(1))), None)
            if not item:
                return self.fail("对标视频不存在", 404)
            analysis = body.get("analysis_json")
            if not isinstance(analysis, dict) or not isinstance(analysis.get("shots"), list) or len(analysis["shots"]) != 2:
                return self.fail("分析结果必须包含两个分镜")
            item["analysis_json"] = analysis
            item["transcript"] = str(body.get("transcript", analysis.get("transcript", "")))
            item["analysis_status"] = "ready"
            item["updated_at"] = now()
            save_db(DB)
            return self.send_json(self.enrich_benchmark(item))
        match = re.match(r"/api/admin/templates/(\d+)$", path)
        if match and user["role"] == "admin":
            item = next((t for t in DB["templates"] if t["id"] == int(match.group(1))), None)
            if not item:
                return self.fail("模板不存在", 404)
            for key in ("title", "industry", "video_type", "script_text", "prompt_template", "risk_level", "status", "template_json"):
                if key in body:
                    item[key] = body[key]
            item["updated_at"] = now()
            save_db(DB)
            return self.send_json(item)
        match = re.match(r"/api/admin/users/(\d+)$", path)
        if match and user["role"] == "admin":
            item = next((u for u in DB["users"] if u["id"] == int(match.group(1))), None)
            if not item:
                return self.fail("账号不存在", 404)
            for key in ("quota_total", "enabled"):
                if key in body:
                    item[key] = body[key]
            save_db(DB)
            return self.send_json(public_user(item))
        return self.fail("接口不存在", 404)

    def enrich_job(self, job):
        if not job:
            return None
        template = next((t for t in DB["templates"] if t["id"] == job["template_id"]), {})
        person = next((a for a in DB["assets"] if a["id"] == job.get("person_asset_id")), {})
        scene = next((a for a in DB["assets"] if a["id"] == job.get("scene_asset_id")), {})
        product = next((a for a in DB["assets"] if a["id"] == job.get("product_asset_id")), {})
        user = next((u for u in DB["users"] if u["id"] == job["user_id"]), {})
        presenter_mode = presenter_mode_for(job)
        cover_url = (
            str(job.get("cover_url") or "").strip()
            or scene.get("url")
            or product.get("url")
        )
        return _redact_prompt_fields({
            **json.loads(json.dumps(job, ensure_ascii=False)),
            "presenter_mode": presenter_mode,
            "template_title": job.get("title") or template.get("title", "模板已删除"),
            "person_name": (
                "无人出镜" if presenter_mode == "none"
                else "AI 剧情人物" if presenter_mode == "generated"
                else person.get("name", "—")
            ),
            "scene_name": scene.get("name", "—"),
            "product_name": product.get("name", "—"),
            "cover_url": cover_url,
            "account": user.get("account", "—"),
            "store_name": (store_by_id(job.get("store_id")) or {}).get("name", "—"),
        })

    def enrich_benchmark(self, item):
        result = json.loads(json.dumps(item, ensure_ascii=False))
        analysis = result.get("analysis_json")
        if analysis and analysis.get("keyframes"):
            frame_dir = BENCHMARKS / f"benchmark-{item['id']}-frames"
            urls = []
            for name in analysis["keyframes"]:
                frame = frame_dir / Path(name).name
                if frame.exists():
                    urls.append(f"data:image/jpeg;base64,{base64.b64encode(frame.read_bytes()).decode('ascii')}")
            analysis["keyframe_urls"] = urls
        return result

    def serve_file(self, path):
        if path == "/":
            self.send_response(302)
            self.send_header("Location", "/react/")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        # Merchant shot filenames are predictable.  They must only be read
        # through the authenticated download route above.  Debug-run filenames
        # have a different, non-numeric shape and keep their existing preview.
        if re.fullmatch(r"/data/videos/job-\d+-shot-\d+\.mp4", path):
            return self.send_error(404, "Not found")
        target = resolve_static_file(path, PUBLIC, UPLOADS, VIDEOS)
        if not target:
            return self.send_error(404, "Not found")
        content = target.read_bytes()
        mime = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", cache_control(path, target))
        self.end_headers()
        self.wfile.write(content)


class _InternalWorkflowHandler(Handler):
    """Call the existing API workflow in-process without a loopback HTTP hop."""

    def __init__(self, user):
        self._workflow_user = user

    def auth(self, role=None):
        user = next(
            (
                item for item in DB.get("users", [])
                if item.get("id") == self._workflow_user.get("id")
                and item.get("enabled", True)
            ),
            None,
        )
        if not user or (role and user.get("role") != role):
            return None
        return user

    def send_json(self, data, status=200):
        if int(status) >= 400:
            payload = data if isinstance(data, dict) else {}
            raise CreationRunStageError(
                payload.get("error") or "内部创作步骤未完成",
                status=status,
                code=(
                    payload.get("error_code")
                    or "creation_stage_failed"
                ),
                payload=payload,
            )
        return data

    def fail(self, message, status=400):
        raise CreationRunStageError(message, status=status)


def _script_import_offer_body(draft):
    components = []
    for index, item in enumerate(draft.get("components") or [], 1):
        if not isinstance(item, dict) or not str(item.get("name") or "").strip():
            continue
        components.append({
            "component_id": f"component_{index}",
            "name": str(item.get("name") or "").strip(),
            "duration_text": str(
                item.get("duration_text") or item.get("duration") or ""
            ).strip(),
            "source_text": str(item.get("source_text") or "").strip(),
        })
    name = str(draft.get("name") or "").strip()
    if not name:
        name = " + ".join(
            item["name"] for item in components if item.get("name")
        )
    return {
        "name": name,
        "source_text": str(draft.get("source_text") or "").strip(),
        "original_price": "",
        "deal_price": str(draft.get("price") or "").strip(),
        "service_duration": str(draft.get("total_duration") or "").strip(),
        "confirmed_total_duration": str(
            draft.get("total_duration") or ""
        ).strip(),
        "usage_limits": "",
        "validity_text": "",
        "default_cta": "",
        "service_items": [item["name"] for item in components],
        "benefits": [],
        "target_customers": [],
        "selling_points": [],
        "platforms": ["douyin", "meituan"],
        "components": components,
        "components_confirmed": True,
        "confirm_single_project": True,
    }


def _build_script_import_review_candidate(
    user,
    group,
    script,
    *,
    has_generated_story_frame=False,
):
    """Build the same frozen 15-second candidate for preview and start."""

    selected_offer_temp_id = str(
        script.get("selected_offer_temp_id") or ""
    )
    offer_draft = next(
        (
            item for item in group.get("offers") or []
            if item.get("temp_id") == selected_offer_temp_id
        ),
        None,
    )
    offer = (
        normalized_store_offer(_script_import_offer_body(offer_draft))
        if offer_draft else None
    )
    store = {
        "id": group.get("matched_store_id"),
        "user_id": user["id"],
        "name": group.get("name"),
        "city": group.get("city"),
        "industry": group.get("industry"),
        "description": "；".join(
            str(item.get("value") or "").strip()
            for item in group.get("store_facts") or []
            if isinstance(item, dict)
            and str(item.get("value") or "").strip()
        )[:1000],
        "information_items": group.get("store_facts") or [],
    }
    script_for_candidate = json.loads(json.dumps(
        script,
        ensure_ascii=False,
    ))
    script_for_candidate.pop("uploaded_reference_images", None)
    script_for_candidate.pop("uploaded_reference_audio", None)
    from services.imported_script_candidate_service import (
        build_imported_script_candidate,
    )
    visual_reference_plan = build_visual_reference_plan(script)
    candidate = build_imported_script_candidate(
        script_for_candidate,
        store,
        offer=offer,
        presenter_mode=(
            "generated"
            if visual_reference_plan.get("has_visible_people") else
            "none"
        ),
        visual_reference_plan=visual_reference_plan,
        has_generated_story_frame=has_generated_story_frame,
    )
    return candidate, offer_draft, selected_offer_temp_id


def _script_import_offer_signature(offer):
    return json.dumps(
        {
            "name": str(offer.get("name") or "").strip().casefold(),
            "deal_price": str(offer.get("deal_price") or "").strip(),
            "duration": str(
                offer.get("confirmed_total_duration")
                or offer.get("service_duration")
                or ""
            ).strip(),
            "components": [
                (
                    str(item.get("name") or "").strip().casefold(),
                    str(item.get("duration_text") or "").strip(),
                )
                for item in offer.get("components") or []
                if isinstance(item, dict)
            ],
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def _script_import_store_for_group(user, group, *, batch_id=None):
    matched_store_id = group.get("matched_store_id")
    store = next(
        (
            item for item in DB.get("stores", [])
            if matched_store_id
            and item.get("id") == matched_store_id
            and item.get("user_id") == user["id"]
        ),
        None,
    )
    if matched_store_id and not store:
        raise ValueError("匹配的门店已失效，请重新选择")
    if not store:
        store, ambiguous_match = match_existing_store_identity(
            group.get("name"),
            group.get("city"),
            [
                item for item in DB.get("stores", [])
                if item.get("user_id") == user["id"]
            ],
        )
        if ambiguous_match:
            raise ValueError(
                "已经存在多个同名同城门店，请先删除重复门店后再保存"
            )
    if not store and batch_id:
        normalized_group_name = re.sub(
            r"\s+", "", str(group.get("name") or "").casefold(),
        )
        normalized_group_city = re.sub(
            r"\s+", "", str(group.get("city") or "").casefold(),
        )
        batch_matches = [
            item for item in DB.get("stores", [])
            if item.get("user_id") == user["id"]
            and item.get("script_import_batch_id") == batch_id
            and re.sub(
                r"\s+", "", str(item.get("name") or "").casefold(),
            ) == normalized_group_name
            and re.sub(
                r"\s+", "", str(item.get("city") or "").casefold(),
            ) == normalized_group_city
        ]
        if len(batch_matches) > 1:
            raise ValueError("这批脚本留下了重复门店，请联系管理员处理")
        if batch_matches:
            store = batch_matches[0]
    if store:
        normalized_group_name = re.sub(
            r"\s+", "", str(group.get("name") or "").casefold(),
        )
        normalized_group_city = re.sub(
            r"\s+", "", str(group.get("city") or "").casefold(),
        )
        normalized_store_name = re.sub(
            r"\s+", "", str(store.get("name") or "").casefold(),
        )
        normalized_store_city = re.sub(
            r"\s+", "", str(store.get("city") or "").casefold(),
        )
        if (
            normalized_group_name != normalized_store_name
            or normalized_group_city != normalized_store_city
        ):
            raise ValueError(
                "门店名称或城市已修改，请重新确认保存到哪家门店"
            )

    merged_information = list(
        (store or {}).get("information_items") or []
    )
    existing_keys = {
        (
            str(item.get("label") or "").strip().casefold(),
            str(item.get("value") or "").strip().casefold(),
        )
        for item in merged_information
        if isinstance(item, dict)
    }
    for fact in group.get("store_facts") or []:
        if not isinstance(fact, dict):
            continue
        key = (
            str(fact.get("label") or "").strip().casefold(),
            str(fact.get("value") or "").strip().casefold(),
        )
        if not all(key) or key in existing_keys:
            continue
        existing_keys.add(key)
        merged_information.append({**fact, "confirmed": True})
    merged_information = normalize_store_information_items(
        merged_information,
        strict=True,
    )

    if store:
        store.update({
            "name": group["name"],
            "city": group["city"],
            "industry": group["industry"],
            "information_items": merged_information,
            "updated_at": now(),
        })
        return store, False

    profile = normalized_store_profile(
        {"information_items": merged_information},
        include_defaults=True,
    )
    store = {
        "id": next_id(DB["stores"]),
        "user_id": user["id"],
        "name": group["name"],
        "industry": group["industry"],
        "city": group["city"],
        "description": "；".join(
            item["value"] for item in merged_information[:8]
        )[:1000],
        "main_project": "",
        **profile,
        "created_at": now(),
        "updated_at": now(),
        "onboarding_source": "script_import",
        "script_import_batch_id": batch_id,
    }
    DB["stores"].append(store)
    ensure_platform_assets_for_store(DB, store)
    return store, True


def _script_import_offer_for_group(store, draft):
    offer_body = _script_import_offer_body(draft)
    normalized = normalized_store_offer(offer_body)
    signature = _script_import_offer_signature(normalized)
    exact = next(
        (
            item for item in DB.get("store_offers", [])
            if item.get("store_id") == store["id"]
            and item.get("status", "active") == "active"
            and _script_import_offer_signature(item) == signature
        ),
        None,
    )
    if exact:
        return exact, False
    created_at = now()
    offer = {
        "id": next_id(DB["store_offers"]),
        "store_id": store["id"],
        **normalized,
        "version": 1,
        "status": "active",
        "fact_source": "confirmed_script_import",
        "created_at": created_at,
        "updated_at": created_at,
    }
    DB["store_offers"].append(offer)
    return offer, True


def _script_import_choose_offer(script, offers_by_temp_id):
    if not offers_by_temp_id:
        return None
    selected_temp_id = str(
        script.get("selected_offer_temp_id") or ""
    ).strip()
    offer = offers_by_temp_id.get(selected_temp_id)
    if offer:
        return offer
    raise ScriptImportReviewError(
        "选中的脚本还有信息需要补充",
        details=[{
            "script_id": script.get("temp_id"),
            "title": script.get("title") or "未命名脚本",
            "missing_fields": ["推广项目"],
        }],
    )


def _script_import_reference_asset(user, store_id, asset_id, kind):
    try:
        asset_id = int(asset_id or 0)
    except (TypeError, ValueError):
        asset_id = 0
    if asset_id <= 0:
        return None
    store = next(
        (
            item for item in DB.get("stores", [])
            if item.get("id") == int(store_id or 0)
            and item.get("user_id") == user["id"]
        ),
        None,
    )
    if not store:
        raise ScriptImportReviewError("所选门店已失效，请重新选择")
    asset = next(
        (
            item for item in DB.get("assets", [])
            if item.get("id") == asset_id
            and item.get("store_id") == store["id"]
            and item.get("kind") == kind
            and item.get("status", "normal") == "normal"
        ),
        None,
    )
    if not asset:
        label = "人物" if kind == "person" else "门店场景"
        raise ScriptImportReviewError(f"所选{label}素材已失效，请重新选择")
    return asset


def _script_reference_image_input_for_asset(asset):
    """Return a validated Base64 image, or an existing HTTPS source."""
    if not asset:
        return ""
    candidate = local_upload_path(asset.get("url", ""), UPLOADS)
    if not candidate:
        path = urlparse(str(asset.get("url") or "")).path
        if path.startswith("/platform-assets/") and path.count("/") == 2:
            public_root = PUBLIC.resolve()
            maybe = (PUBLIC / path.lstrip("/")).resolve()
            try:
                maybe.relative_to(public_root)
            except ValueError:
                maybe = None
            if maybe and maybe.is_file():
                candidate = maybe
    if candidate and candidate.is_file():
        raw = candidate.read_bytes()
        extension = validate_image_bytes(raw)
        mime = "image/jpeg" if extension == "jpg" else f"image/{extension}"
        return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
    reference = reference_for_asset(asset, current_asset_base_url())
    return reference if str(reference or "").startswith("https://") else ""


def _script_reference_image_input_for_upload(upload):
    raw, extension = decode_image_data(upload.get("data_url", ""), max_bytes=4 * 1024 * 1024)
    mime = "image/jpeg" if extension == "jpg" else f"image/{extension}"
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def _script_reference_image_file(record):
    relative = str((record or {}).get("file_path") or "").strip()
    if not relative:
        return None
    root = SCRIPT_REFERENCE_IMAGES.resolve()
    candidate = (ROOT / relative).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _public_generated_script_image(record, raw=None):
    if raw is None:
        target = _script_reference_image_file(record)
        if not target:
            raise ScriptReferenceImageError("之前生成的参考画面已失效，请重新生成")
        raw = target.read_bytes()
    extension = validate_image_bytes(raw)
    mime = "image/jpeg" if extension == "jpg" else f"image/{extension}"
    return {
        "id": record.get("image_id"),
        "name": record.get("name") or "AI 生成的脚本人物画面",
        "kind": "scene",
        "data_url": f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}",
        "consent_checked": False,
        "asset_origin": "ai_generated",
        "reference_role": "generated_story_frame",
        "contains_generated_person": bool(record.get("contains_generated_person")),
        "generated_from_person_asset_id": record.get("person_asset_id"),
        "generated_from_store_asset_id": record.get("store_asset_id"),
        "prompt_summary": record.get("prompt_summary"),
    }


def _script_reference_image_digest(upload):
    raw, _ = decode_image_data(
        (upload or {}).get("data_url", ""),
        max_bytes=8 * 1024 * 1024,
    )
    return hashlib.sha256(raw).hexdigest()


def _script_reference_generation_digest(record):
    digest = str((record or {}).get("content_sha256") or "").strip().lower()
    if re.fullmatch(r"[0-9a-f]{64}", digest):
        return digest
    target = _script_reference_image_file(record)
    if not target:
        return ""
    raw = target.read_bytes()
    validate_image_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _script_reference_request_fingerprint(
    *,
    prompt,
    script_id,
    group_id,
    person_asset_id=None,
    store_asset_id=None,
    store_upload_sha256="",
):
    payload = {
        "prompt": str(prompt or ""),
        "script_id": str(script_id or ""),
        "group_id": str(group_id or ""),
        "person_asset_id": int(person_asset_id or 0) or None,
        "store_asset_id": int(store_asset_id or 0) or None,
        "store_upload_sha256": str(store_upload_sha256 or ""),
    }
    return hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _validate_script_reference_inputs(
    batch,
    user,
    group,
    script,
    *,
    check_required=True,
):
    """Canonicalise generated frames and keep them separate from real evidence."""
    script_id = str((script or {}).get("temp_id") or "").strip()
    uploads = (
        script.get("uploaded_reference_images")
        if isinstance((script or {}).get("uploaded_reference_images"), list)
        else []
    )
    with LOCK:
        generations = [
            dict(item)
            for item in (batch or {}).get("reference_image_generations", [])
            if isinstance(item, dict) and item.get("status") == "success"
        ]

    records_by_id = {
        str(item.get("image_id") or ""): item
        for item in generations
        if str(item.get("image_id") or "")
    }
    records_by_digest = {}
    for record in generations:
        digest = _script_reference_generation_digest(record)
        if digest:
            records_by_digest[digest] = record

    upload_digests = {}
    if generations or any(
        item.get("asset_origin") == "ai_generated"
        or item.get("reference_role") == "generated_story_frame"
        for item in uploads
        if isinstance(item, dict)
    ):
        for upload in uploads:
            if isinstance(upload, dict):
                upload_digests[id(upload)] = _script_reference_image_digest(upload)

    generated_records = []
    real_store_digests = set()
    for upload in uploads:
        if not isinstance(upload, dict):
            continue
        digest = upload_digests.get(id(upload), "")
        claimed_generated = (
            upload.get("asset_origin") == "ai_generated"
            or upload.get("reference_role") == "generated_story_frame"
        )
        hidden_match = records_by_digest.get(digest)
        if claimed_generated:
            record = records_by_id.get(str(upload.get("id") or ""))
            if (
                not record
                or record.get("script_id") != script_id
                or _script_reference_generation_digest(record) != digest
            ):
                raise ScriptImportReviewError(
                    "AI 脚本人物参考画面已失效，请重新生成"
                )
            upload.update({
                "asset_origin": "ai_generated",
                "reference_role": "generated_story_frame",
                "contains_generated_person": bool(
                    record.get("contains_generated_person")
                ),
                "generated_from_person_asset_id": record.get(
                    "person_asset_id"
                ),
                "generated_from_store_asset_id": record.get(
                    "store_asset_id"
                ),
                "prompt_summary": record.get("prompt_summary"),
            })
            generated_records.append(record)
        else:
            if hidden_match:
                raise ScriptImportReviewError(
                    "AI 剧情图不能改成真实门店图，请保留系统生成标记"
                )
            upload["asset_origin"] = "merchant_upload"
            if upload.get("kind") == "scene":
                real_store_digests.add(digest)

    expected_person_id = int(script.get("reference_person_asset_id") or 0) or None
    expected_store_id = int(script.get("reference_store_asset_id") or 0) or None
    for record in generated_records:
        if (int(record.get("person_asset_id") or 0) or None) != expected_person_id:
            raise ScriptImportReviewError(
                "AI 参考画面绑定的人物已变化，请重新生成"
            )
        if (int(record.get("store_asset_id") or 0) or None) != expected_store_id:
            raise ScriptImportReviewError(
                "AI 参考画面绑定的门店场景已变化，请重新生成"
            )
        store_upload_sha256 = str(
            record.get("store_upload_sha256") or ""
        ).strip().lower()
        if store_upload_sha256 and store_upload_sha256 not in real_store_digests:
            raise ScriptImportReviewError(
                "AI 参考画面绑定的门店实拍图已变化，请重新生成"
            )

    plan = build_visual_reference_plan(script)
    if plan.get("needs_reference_person"):
        person_asset = _script_import_reference_asset(
            user,
            group.get("matched_store_id"),
            script.get("reference_person_asset_id"),
            "person",
        )
        if not person_asset and check_required:
            raise ScriptImportReviewError(
                "这条脚本需要同一人物反复出镜，请先选择一位可用人物"
            )
        usability = (
            presenter_asset_usability(person_asset)
            if person_asset else {}
        )
        if person_asset and not usability.get("presenter_usable"):
            raise ScriptImportReviewError(
                usability.get("presenter_unavailable_reason")
                or "所选人物还不能用于生成"
            )

    if plan.get("needs_reference_store"):
        store_asset = _script_import_reference_asset(
            user,
            group.get("matched_store_id"),
            script.get("reference_store_asset_id"),
            "scene",
        )
        if store_asset and store_asset.get("asset_origin") == "ai_generated":
            raise ScriptImportReviewError("真实门店参考不能使用 AI 生成图片")
        has_real_store_upload = any(
            item.get("kind") == "scene"
            and item.get("asset_origin") != "ai_generated"
            and item.get("reference_role") != "generated_story_frame"
            for item in uploads
            if isinstance(item, dict)
        )
        if check_required and not store_asset and not has_real_store_upload:
            raise ScriptImportReviewError(
                "脚本需要真实门店环境，请先选择或上传一张门店实拍图"
            )

    return bool(generated_records)


def generate_script_reference_image(batch, user, body):
    """Generate one idempotent, script-scoped review image."""
    request_id = str(body.get("request_id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,96}", request_id):
        raise ValueError("request_id 格式无效")
    reviewed_groups = normalize_reviewed_store_groups(body.get("store_groups"))
    script_id = str(body.get("script_id") or "").strip()
    selected = next(
        (
            (group, script)
            for group in reviewed_groups
            for script in group.get("scripts") or []
            if script.get("temp_id") == script_id
        ),
        None,
    )
    if not selected:
        raise ValueError("脚本已失效，请重新识别")
    group, script = selected
    # Reject a previously generated frame that was relabelled as a merchant
    # store photo before a new (potentially billable) provider call is made.
    _validate_script_reference_inputs(
        batch,
        user,
        group,
        script,
        check_required=False,
    )
    plan = build_visual_reference_plan(script)
    if not plan.get("needs_generated_story_frame"):
        raise ValueError("这条脚本没有需要 AI 补充的人物画面")

    with SCRIPT_IMPORT_SYNC_LOCK:
        with LOCK:
            live_batch = next(
                (
                    item for item in DB.get("script_import_batches", [])
                    if item.get("id") == batch.get("id")
                    and item.get("user_id") == user["id"]
                ),
                None,
            )
            if not live_batch:
                raise ScriptImportReviewError("脚本任务不存在")
            if live_batch.get("status") != "review":
                raise ScriptImportReviewError(
                    "这批脚本已经开始生成，不能再补参考画面"
                )
            batch = live_batch
            matched_store_id = group.get("matched_store_id")
            store_record = next(
                (
                    item for item in DB.get("stores", [])
                    if item.get("id") == int(matched_store_id or 0)
                    and item.get("user_id") == user["id"]
                ),
                None,
            )
            if matched_store_id and not store_record:
                raise ScriptImportReviewError("所选门店已失效，请重新选择")

            person_asset = None
            if plan.get("needs_reference_person"):
                person_asset = _script_import_reference_asset(
                    user,
                    matched_store_id,
                    script.get("reference_person_asset_id"),
                    "person",
                )
                if not person_asset:
                    raise ScriptImportReviewError(
                        "这条脚本需要同一人物反复出镜，请先选择一位可用人物"
                    )
                usability = presenter_asset_usability(person_asset)
                if not usability.get("presenter_usable"):
                    raise ScriptImportReviewError(
                        usability.get("presenter_unavailable_reason")
                        or "所选人物还不能用于生成"
                    )

            store_asset = None
            store_upload = None
            if plan.get("needs_reference_store"):
                store_asset = _script_import_reference_asset(
                    user,
                    matched_store_id,
                    script.get("reference_store_asset_id"),
                    "scene",
                )
                if store_asset and store_asset.get("asset_origin") == "ai_generated":
                    raise ScriptImportReviewError(
                        "真实门店参考不能使用 AI 生成图片"
                    )
                if not store_asset:
                    store_upload = next(
                        (
                            item for item in script.get("uploaded_reference_images") or []
                            if item.get("kind") == "scene"
                            and item.get("asset_origin") != "ai_generated"
                            and item.get("reference_role") != "generated_story_frame"
                        ),
                        None,
                    )
                if not store_asset and not store_upload:
                    raise ScriptImportReviewError(
                        "脚本需要真实门店环境，请先选择或上传一张门店实拍图"
                    )

        reference_images = []
        if person_asset:
            person_input = _script_reference_image_input_for_asset(person_asset)
            if not person_input:
                raise ScriptImportReviewError("所选人物原图暂时无法读取，请更换人物")
            reference_images.append(person_input)
        if store_asset:
            store_input = _script_reference_image_input_for_asset(store_asset)
            if not store_input:
                raise ScriptImportReviewError("所选门店原图暂时无法读取，请更换场景")
            reference_images.append(store_input)
        elif store_upload:
            reference_images.append(
                _script_reference_image_input_for_upload(store_upload)
            )

        store_upload_sha256 = (
            _script_reference_image_digest(store_upload)
            if store_upload else ""
        )
        store = {
            "name": group.get("name"),
            "city": group.get("city"),
            "industry": group.get("industry"),
        }
        prompt = build_reference_image_prompt(
            script,
            store,
            plan=plan,
            has_person_reference=bool(person_asset),
            has_store_reference=bool(store_asset or store_upload),
        )
        request_fingerprint = _script_reference_request_fingerprint(
            prompt=prompt,
            script_id=script_id,
            group_id=group.get("temp_id"),
            person_asset_id=(person_asset or {}).get("id"),
            store_asset_id=(store_asset or {}).get("id"),
            store_upload_sha256=store_upload_sha256,
        )
        with LOCK:
            if batch.get("status") != "review":
                raise ScriptImportReviewError(
                    "这批脚本已经开始生成，不能再补参考画面"
                )
            generations = batch.setdefault("reference_image_generations", [])
            replay = next(
                (
                    item for item in generations
                    if item.get("request_id") == request_id
                ),
                None,
            )
            if replay:
                replay_fingerprint = str(
                    replay.get("request_fingerprint") or ""
                )
                if replay_fingerprint and replay_fingerprint != request_fingerprint:
                    raise ValueError("request_id 已用于不同的参考画面请求")
                if replay.get("script_id") != script_id:
                    raise ValueError("request_id 已用于不同的参考画面请求")
                if replay.get("status") == "success":
                    return {
                        "image": _public_generated_script_image(replay),
                        "visual_reference_plan": plan,
                        "idempotent_replay": True,
                    }
                if replay.get("status") == "generating":
                    raise ScriptImportReviewError(
                        "这张参考画面正在生成，请不要重复点击"
                    )
                raise ScriptImportReviewError(
                    replay.get("error")
                    or "上次生成没有完成，请点击重试创建新任务"
                )

            record_id = next_id(generations)
            record = {
                "id": record_id,
                "request_id": request_id,
                "request_fingerprint": request_fingerprint,
                "image_id": f"ai_{batch['id']}_{record_id}",
                "name": plan.get("generated_frame_title") or "AI 生成的脚本人物画面",
                "script_id": script_id,
                "status": "generating",
                "prompt": prompt,
                "prompt_summary": "系统已根据脚本画面、风格和已选参考图自动编写",
                "contains_generated_person": bool(plan.get("has_visible_people")),
                "person_asset_id": (person_asset or {}).get("id"),
                "store_asset_id": (store_asset or {}).get("id"),
                "store_upload_sha256": store_upload_sha256,
                "created_at": now(),
                "updated_at": now(),
            }
            generations.append(record)
            try:
                save_db(DB)
            except Exception:
                generations.remove(record)
                raise

    target = None
    try:
        generated = ArkImageGenerationProvider().generate(
            prompt,
            reference_images=reference_images,
        )
        raw = generated["raw"]
        if len(raw) > 8 * 1024 * 1024:
            raise ScriptReferenceImageError("AI 参考画面不能超过 8MB")
        extension = validate_image_bytes(raw, generated.get("extension"))
        filename = (
            f"script-image-{batch['id']}-{secrets.token_hex(8)}."
            f"{extension}"
        )
        target = SCRIPT_REFERENCE_IMAGES / filename
        temporary = target.with_suffix(target.suffix + ".tmp")
        try:
            temporary.write_bytes(raw)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        with LOCK:
            if batch.get("status") != "review":
                target.unlink(missing_ok=True)
                raise ScriptImportReviewError(
                    "脚本状态已变化，本次参考画面未绑定，请重新确认"
                )
            previous = dict(record)
            record.update({
                "status": "success",
                "file_path": str(target.relative_to(ROOT)),
                "model": generated.get("model"),
                "content_sha256": hashlib.sha256(raw).hexdigest(),
                "extension": extension,
                "updated_at": now(),
            })
            try:
                save_db(DB)
            except Exception:
                record.clear()
                record.update(previous)
                target.unlink(missing_ok=True)
                raise
        return {
            "image": _public_generated_script_image(record, raw),
            "visual_reference_plan": plan,
            "idempotent_replay": False,
        }
    except Exception as exc:
        if target and record.get("status") != "success":
            target.unlink(missing_ok=True)
        safe_error = sanitize_provider_error(
            exc,
            secrets_to_hide=(
                os.environ.get("VOLCENGINE_IMAGE_API_KEY", "").strip(),
                os.environ.get("VOLCENGINE_API_KEY", "").strip(),
            ),
            fallback="AI 参考画面生成失败",
            max_length=300,
        )
        with LOCK:
            if record.get("status") == "generating":
                record.update({
                    "status": "failed",
                    "error": safe_error,
                    "updated_at": now(),
                })
                try:
                    save_db(DB)
                except Exception:
                    # The original generation/storage error remains the useful
                    # failure; the generated file has already been removed.
                    pass
        if isinstance(exc, (ValueError, ScriptImportReviewError, ScriptReferenceImageError)):
            raise
        raise ScriptReferenceImageError(safe_error) from exc


def _script_import_upload_assets(batch, user, group, script, store):
    adapter = _InternalWorkflowHandler(user)
    assets = []
    for upload in script.get("uploaded_reference_images") or []:
        if (
            upload.get("kind") == "person"
            or upload.get("reference_role") == "generated_story_frame"
            or upload.get("contains_generated_person") is True
        ):
            raise ScriptImportReviewError(
                "人物只根据脚本文字生成，请删除人物图或 AI 人物参考图，"
                "只保留无人物门店场景图"
            )
        fingerprint = hashlib.sha256(
            str(upload.get("data_url") or "").encode("utf-8")
        ).hexdigest()
        asset = next(
            (
                item for item in DB.get("assets", [])
                if item.get("store_id") == store["id"]
                and item.get("script_import_fingerprint") == fingerprint
            ),
            None,
        )
        if not asset:
            kind = str(upload.get("kind") or "scene").strip().lower()
            response = adapter.api_post(
                f"/api/assets/{kind}",
                {
                    "store_id": store["id"],
                    "image_data": upload.get("data_url"),
                    "name": upload.get("name") or script.get("title"),
                    "description": (
                        f"脚本“{script.get('title') or '未命名脚本'}”的参考图片"
                    ),
                    "scene_role": "other",
                    "consent_checked": bool(upload.get("consent_checked")),
                },
            )
            asset_id = int((response or {}).get("id") or 0)
            asset = next(
                (
                    item for item in DB.get("assets", [])
                    if item.get("id") == asset_id
                    and item.get("store_id") == store["id"]
                ),
                None,
            )
            if not asset:
                raise CreationRunStageError(
                    "参考图片没有成功保存，请重新添加",
                    status=500,
                )
        with LOCK:
            asset["script_import_fingerprint"] = fingerprint
            asset["script_import_batch_id"] = batch["id"]
            asset["script_import_script_id"] = script["temp_id"]
            asset["asset_origin"] = (
                "ai_generated"
                if upload.get("asset_origin") == "ai_generated"
                else asset.get("asset_origin") or "merchant_upload"
            )
            reference_role = str(upload.get("reference_role") or "").strip()
            if not reference_role:
                reference_role = (
                    "store_scene" if asset.get("kind") == "scene"
                    else "project_detail" if asset.get("kind") == "product"
                    else ""
                )
            asset["reference_role"] = reference_role
            asset["contains_generated_person"] = bool(
                upload.get("contains_generated_person")
            )
            asset["generated_from_person_asset_id"] = (
                upload.get("generated_from_person_asset_id")
            )
            asset["generated_from_store_asset_id"] = (
                upload.get("generated_from_store_asset_id")
            )
            save_db(DB)
        assets.append(asset)
    for field, kind in (("reference_store_asset_id", "scene"),):
        asset = _script_import_reference_asset(
            user,
            store["id"],
            script.get(field),
            kind,
        )
        if not asset:
            continue
        if kind == "scene" and asset.get("asset_origin") == "ai_generated":
            raise ScriptImportReviewError("真实门店参考不能使用 AI 生成图片")
        if kind == "scene" and asset.get("contains_generated_person") is True:
            raise ScriptImportReviewError("门店场景图里不能包含 AI 生成人物")
        if not any(item.get("id") == asset.get("id") for item in assets):
            assets.append(asset)
    return assets


def _public_script_reference_audio(record):
    if not record:
        return None
    return {
        "id": record.get("id"),
        "name": record.get("name"),
        "purpose": record.get("purpose"),
        "mime_type": record.get("mime_type"),
        "size_bytes": record.get("size_bytes"),
        "consent_confirmed": record.get("consent_confirmed") is True,
        "consent_version": record.get("consent_version"),
        "consent_confirmed_at": record.get("consent_confirmed_at"),
        "playback_url": f"/api/script-reference-audio/{record.get('id')}",
        "model_delivery": record.get(
            "model_delivery", "creative_reference_only"
        ),
        "delivery_note": record.get("delivery_note") or (
            "当前视频模型不接收参考音频文件；本段音频仅作为本次创作参考保存"
        ),
    }


def _prepare_creation_role_references(run, raw_value, asset_bindings):
    specs = role_specs_for_dialogue(script_dialogue_segments(
        run.get("selected_script_snapshot") or {}
    ))
    allowed_person_asset_ids = [
        item.get("asset_id")
        for item in (asset_bindings or {}).get("bindings") or []
        if item.get("kind") == "person"
    ]
    prepared = normalize_role_reference_drafts(
        raw_value,
        role_specs=specs,
        allowed_person_asset_ids=allowed_person_asset_ids,
    )
    if (
        run.get("source_type") == "group_buy_workspace"
        and run.get("group_buy_mode") == "massage_template"
    ):
        preset = (run.get("group_buy_preset_context") or {}).get(
            "template_preset"
        ) or {}
        preset_bindings = {
            item.get("slot_id"): item
            for item in preset.get("asset_bindings") or []
            if isinstance(item, dict)
        }
        voice_asset_id = int(
            (preset_bindings.get("reference_voice") or {}).get(
                "voice_asset_id"
            ) or 0
        )
        person_asset_id = int(
            (preset_bindings.get("presenter_person") or {}).get("asset_id")
            or 0
        )
        if not voice_asset_id or not person_asset_id:
            raise ValueError("按摩推拿模板绑定的店长素材已失效")
        if person_asset_id not in allowed_person_asset_ids:
            raise ValueError("请使用团购引流工作台已确认的店长图片")
        roles = prepared.get("roles") or []
        primary = next(
            (item for item in roles if item.get("role_id") == "staff"),
            roles[0] if roles else None,
        )
        if primary is None:
            raise ValueError("当前脚本缺少可绑定的店长角色")
        primary.update({
            "person_asset_id": person_asset_id,
            "person_mode": "reference",
            "voice_mode": "reference",
            "voice_reference": {"voice_asset_id": voice_asset_id},
        })
    return prepared


def _materialize_creation_role_references(run, user, prepared):
    """Persist prepared audio while the caller holds LOCK.

    Returns the safe task snapshot plus records and files for caller rollback.
    """
    snapshot = {"version": 1, "roles": []}
    created_records = []
    created_targets = []
    try:
        for role in prepared.get("roles") or []:
            safe_role = {
                key: json.loads(json.dumps(value, ensure_ascii=False))
                for key, value in role.items()
                if key != "voice_reference"
            }
            voice = role.get("voice_reference")
            if not voice:
                safe_role["voice_reference"] = None
                snapshot["roles"].append(safe_role)
                continue
            if voice.get("voice_asset_id"):
                record = create_voice_asset_service().select_voice_asset(
                    user_id=user["id"],
                    store_id=run["store_id"],
                    voice_asset_id=voice["voice_asset_id"],
                )
                safe_role["voice_reference"] = {
                    "id": record["id"],
                    "asset_type": "voice_asset",
                    "name": record["name"],
                    "mime_type": record["mime_type"],
                    "size_bytes": record["size_bytes"],
                    "fingerprint": record.get("fingerprint"),
                    "playback_url": (
                        f"/api/voice-assets/{record['id']}/play"
                    ),
                    "model_delivery": "pending_seedance_reference_audio",
                    "delivery_note": (
                        "已从当前门店声音素材绑定；生成时会随唯一一次"
                        "视频任务作为参考音频提交"
                    ),
                }
                snapshot["roles"].append(safe_role)
                continue
            if voice.get("existing_id"):
                record = next(
                    (
                        item for item in DB.get("script_reference_audio", [])
                        if item.get("id") == voice["existing_id"]
                        and item.get("user_id") == user["id"]
                        and item.get("creation_run_id") == run["id"]
                        and item.get("role_id") == role["role_id"]
                        and item.get("status", "normal") == "normal"
                    ),
                    None,
                )
                if not record:
                    raise ValueError("已保存的角色声音已失效，请重新上传")
                if record.get("consent_confirmed") is not True:
                    raise ValueError(
                        "已保存的角色声音缺少有效授权，请重新上传"
                    )
                safe_role["voice_reference"] = (
                    _public_script_reference_audio(record)
                )
                snapshot["roles"].append(safe_role)
                continue
            raw = voice.get("raw")
            if not isinstance(raw, bytes) or not raw:
                raise ValueError("参考音频内容无法读取")
            filename = (
                f"creation-role-{run['id']}-{role['role_id']}-"
                f"{secrets.token_hex(8)}.{voice['extension']}"
            )
            target = SCRIPT_REFERENCE_AUDIO / filename
            target.write_bytes(raw)
            created_targets.append(target)
            record = {
                "id": next_id(DB["script_reference_audio"]),
                "user_id": user["id"],
                "store_id": run["store_id"],
                "creation_run_id": run["id"],
                "role_id": role["role_id"],
                "role_label": role["role_label"],
                "name": voice["name"],
                "purpose": "voice_style",
                "mime_type": voice["mime_type"],
                "extension": voice["extension"],
                "size_bytes": voice["size_bytes"],
                "fingerprint": hashlib.sha256(raw).hexdigest(),
                "consent_confirmed": True,
                "consent_version": voice.get(
                    "consent_version", "voice-reference-consent-v1"
                ),
                "consent_confirmed_at": now(),
                "file_path": f"data/script-reference-audio/{filename}",
                "model_delivery": "pending_seedance_reference_audio",
                "delivery_note": (
                    "已与本次创作角色绑定；生成时会随唯一一次视频任务"
                    "作为参考音频提交"
                ),
                "status": "normal",
                "created_at": now(),
            }
            DB["script_reference_audio"].append(record)
            created_records.append(record)
            safe_role["voice_reference"] = _public_script_reference_audio(
                record
            )
            snapshot["roles"].append(safe_role)
    except Exception:
        for record in created_records:
            if record in DB.get("script_reference_audio", []):
                DB["script_reference_audio"].remove(record)
        for target in created_targets:
            target.unlink(missing_ok=True)
        raise
    return snapshot, created_records, created_targets


def _script_import_save_audio(batch, user, script, store):
    uploaded = script.get("uploaded_reference_audio")
    if not uploaded:
        return None
    normalized = normalize_reference_audio(uploaded)
    if not normalized:
        return None
    raw = normalized.pop("raw")
    fingerprint = hashlib.sha256(raw).hexdigest()
    existing = next(
        (
            item for item in DB.get("script_reference_audio", [])
            if item.get("user_id") == user["id"]
            and item.get("store_id") == store["id"]
            and item.get("fingerprint") == fingerprint
            and item.get("purpose") == normalized["purpose"]
        ),
        None,
    )
    if existing:
        return existing
    filename = (
        f"script-audio-{batch['id']}-{secrets.token_hex(8)}."
        f"{normalized['extension']}"
    )
    target = SCRIPT_REFERENCE_AUDIO / filename
    try:
        target.write_bytes(raw)
    except OSError as exc:
        raise CreationRunStageError(
            f"参考音频保存失败：{str(exc)[:100]}",
            status=500,
        ) from exc
    record = {
        "id": next_id(DB["script_reference_audio"]),
        "user_id": user["id"],
        "store_id": store["id"],
        "script_import_batch_id": batch["id"],
        "script_import_script_id": script["temp_id"],
        "name": normalized["name"],
        "purpose": normalized["purpose"],
        "mime_type": normalized["mime_type"],
        "extension": normalized["extension"],
        "size_bytes": normalized["size_bytes"],
        "fingerprint": fingerprint,
        "file_path": f"data/script-reference-audio/{filename}",
        "model_delivery": "creative_reference_only",
        "status": "normal",
        "created_at": now(),
    }
    with LOCK:
        DB["script_reference_audio"].append(record)
        try:
            save_db(DB)
        except Exception:
            DB["script_reference_audio"].remove(record)
            target.unlink(missing_ok=True)
            raise
    return record


def _script_import_asset_bindings(
    candidate,
    store_id,
    uploaded_assets,
    *,
    script=None,
):
    script_json = candidate.get("script_json") or {}
    asset_plan = build_asset_plan(
        script_json,
        selected_idea=candidate,
        video_goal="store_traffic",
        ad_kind="project",
        creation_mode="standard",
        presenter_preference="none",
    )
    requirements = asset_plan.get("requirements") or []
    store_assets = [
        item for item in DB.get("assets", [])
        if item.get("store_id") == store_id
        and item.get("status", "normal") == "normal"
    ]
    bindings = []
    used_asset_ids = set()
    script = script if isinstance(script, dict) else {}
    for requirement in requirements:
        requirement_id = str(requirement.get("requirement_id") or "").strip()
        kinds = requirement.get("allowed_asset_kinds") or []
        kind = str(kinds[0] if kinds else "").strip()
        pool = [
            item for item in uploaded_assets
            if item.get("kind") == kind
            and item.get("id") not in used_asset_ids
        ]
        if requirement_id == "store_scene":
            selected_id = int(script.get("reference_store_asset_id") or 0)
            candidates = [
                item for item in pool
                if item.get("id") == selected_id
            ] if selected_id else []
            if not candidates:
                candidates = [
                    item for item in pool
                    if item.get("asset_origin") != "ai_generated"
                    and item.get("reference_role") != "generated_story_frame"
                    and item.get("contains_generated_person") is not True
                ]
            if not candidates:
                candidates = [
                    item for item in store_assets
                    if item.get("kind") == "scene"
                    and item.get("asset_origin") != "ai_generated"
                    and item.get("reference_role") != "generated_story_frame"
                    and item.get("contains_generated_person") is not True
                    and item.get("id") not in used_asset_ids
                ]
        elif requirement_id == "generated_story_frame":
            candidates = [
                item for item in pool
                if item.get("asset_origin") == "ai_generated"
                and item.get("reference_role") == "generated_story_frame"
                and item.get("contains_generated_person") is True
            ]
        elif requirement_id == "character_reference":
            selected_id = int(script.get("reference_person_asset_id") or 0)
            candidates = [
                item for item in pool
                if item.get("id") == selected_id
            ] if selected_id else []
        elif requirement_id == "project_detail":
            candidates = [
                item for item in pool
                if item.get("reference_role") in (None, "", "project_detail")
                and item.get("asset_origin") != "ai_generated"
                and item.get("contains_generated_person") is not True
            ]
            if not candidates:
                candidates = [
                    item for item in store_assets
                    if item.get("kind") == "product"
                    and item.get("asset_origin") != "ai_generated"
                    and item.get("contains_generated_person") is not True
                    and item.get("id") not in used_asset_ids
                ]
        else:
            candidates = pool
        if not candidates:
            raise ScriptImportReviewError(
                "选中的脚本还有信息需要补充",
                details=[{
                    "script_id": candidate.get("imported_script_id"),
                    "title": candidate.get("title") or "未命名脚本",
                    "missing_fields": [
                        "门店场景参考图" if kind == "scene"
                        else "项目或产品参考图" if kind == "product"
                        else "可用出镜人物",
                    ],
                }],
            )
        bindings.append({
            "requirement_id": requirement_id,
            "kind": kind,
            "asset_id": candidates[0]["id"],
        })
        used_asset_ids.add(candidates[0]["id"])
    return normalize_asset_bindings(
        asset_plan,
        {"confirmed": True, "bindings": bindings},
        assets=DB.get("assets", []),
        store_id=store_id,
        max_reference_images=model_profile_for_id().get(
            "max_reference_images", 1,
        ),
    )


def _preflight_script_import_candidate(candidate, store_id, bindings):
    """Prove confirmed copy and materials are executable before step three."""

    script_json = (
        candidate.get("script_json")
        if isinstance(candidate, dict)
        and isinstance(candidate.get("script_json"), dict)
        else {}
    )
    asset_plan = build_asset_plan(
        script_json,
        selected_idea=candidate,
        video_goal="store_traffic",
        ad_kind="project",
        creation_mode="standard",
        presenter_preference="none",
    )
    bound_asset_ids = {
        int(item.get("asset_id") or 0)
        for item in (bindings.get("bindings") or [])
        if isinstance(item, dict) and int(item.get("asset_id") or 0) > 0
    }
    bound_assets = [
        item for item in DB.get("assets", [])
        if item.get("store_id") == store_id
        and int(item.get("id") or 0) in bound_asset_ids
    ]
    return preflight_local_life_execution(
        script_json,
        asset_plan,
        bindings,
        bound_assets,
        model_profile_for_id(),
    )


def _prepare_script_import_batch_impl(
    batch,
    user,
    reviewed_groups,
    selected_ids,
    selected_scripts,
    *,
    shared_reference_audio=None,
):
    """Persist confirmed facts and freeze every selected video input."""
    from services.imported_script_candidate_service import (
        build_imported_script_candidate,
    )

    selected_id_set = set(selected_ids)
    selected_reviewed_groups = []
    for group in reviewed_groups:
        selected_group_scripts = [
            script for script in group.get("scripts") or []
            if script.get("temp_id") in selected_id_set
        ]
        if not selected_group_scripts:
            continue
        group["scripts"] = selected_group_scripts
        selected_reviewed_groups.append(group)
    reviewed_groups = selected_reviewed_groups

    for script_id in selected_ids:
        selected_group, selected_script = selected_scripts[script_id]
        _validate_script_reference_inputs(
            batch,
            user,
            selected_group,
            selected_script,
        )

    original_stores = json.loads(json.dumps(DB.get("stores", []), ensure_ascii=False))
    original_offers = json.loads(json.dumps(DB.get("store_offers", []), ensure_ascii=False))
    original_assets = json.loads(json.dumps(DB.get("assets", []), ensure_ascii=False))
    group_states = {}
    try:
        with LOCK:
            for group in reviewed_groups:
                store, _ = _script_import_store_for_group(
                    user,
                    group,
                    batch_id=batch.get("id"),
                )
                offers_by_temp_id = {}
                for draft in group.get("offers") or []:
                    offer, _ = _script_import_offer_for_group(store, draft)
                    offers_by_temp_id[draft["temp_id"]] = offer
                    draft["offer_id"] = offer["id"]
                offers = list(offers_by_temp_id.values())
                if not store.get("main_project") and offers:
                    store["main_project"] = str(offers[0].get("name") or "")
                group["store_id"] = store["id"]
                group["matched_store_id"] = store["id"]
                group_states[group["temp_id"]] = (
                    store,
                    offers_by_temp_id,
                )
            save_db(DB)
    except Exception:
        with LOCK:
            DB["stores"][:] = original_stores
            DB["store_offers"][:] = original_offers
            DB["assets"][:] = original_assets
            save_db(DB)
        raise

    items = []
    shared_reference_audio_metadata = None
    for item_index, script_id in enumerate(selected_ids, 1):
        group, script = selected_scripts[script_id]
        store, offers_by_temp_id = group_states[group["temp_id"]]
        offer = _script_import_choose_offer(
            script,
            offers_by_temp_id,
        )
        uploaded_assets = _script_import_upload_assets(
            batch, user, group, script, store,
        )
        reference_audio = _script_import_save_audio(
            batch, user, script, store,
        )
        if (
            shared_reference_audio
            and script.get("uploaded_reference_audio", {}).get("data_url")
            == shared_reference_audio.get("data_url")
            and reference_audio
            and shared_reference_audio_metadata is None
        ):
            shared_reference_audio_metadata = _public_script_reference_audio(
                reference_audio,
            )
        visual_reference_plan = build_visual_reference_plan(script)
        has_generated_story_frame = any(
            upload.get("asset_origin") == "ai_generated"
            and upload.get("reference_role") == "generated_story_frame"
            for upload in script.get("uploaded_reference_images") or []
        )
        presenter_mode = (
            "generated"
            if visual_reference_plan.get("has_visible_people")
            else "none"
        )
        script_for_candidate = json.loads(json.dumps(
            script,
            ensure_ascii=False,
        ))
        script_for_candidate.pop("uploaded_reference_images", None)
        script_for_candidate.pop("uploaded_reference_audio", None)
        candidate = build_imported_script_candidate(
            script_for_candidate,
            store,
            offer=offer,
            presenter_mode=presenter_mode,
            visual_reference_plan=visual_reference_plan,
            has_generated_story_frame=has_generated_story_frame,
        )
        candidate["candidate_id"] = f"imported-{batch['id']}-{item_index}"
        candidate["imported_script_id"] = script_id
        bindings = _script_import_asset_bindings(
            candidate,
            store["id"],
            uploaded_assets,
            script=script,
        )
        try:
            execution_preflight = _preflight_script_import_candidate(
                candidate,
                store["id"],
                bindings,
            )
        except (TypeError, ValueError) as exc:
            reason = str(exc)[:300]
            copy_problem = bool(re.search(
                r"15秒|口播|台词|dialogue|duration",
                reason,
                re.IGNORECASE,
            ))
            raise ScriptImportReviewError(
                "确认生成前检查未通过，请修改后再提交",
                details=[{
                    "script_id": script_id,
                    "title": script.get("title") or "未命名脚本",
                    "missing_fields": [
                        "口播台词（15秒内无法自动拆镜）"
                        if copy_problem else
                        "参考素材（执行检查未通过）"
                    ],
                    "reason": reason,
                }],
            ) from exc
        candidate["execution_preflight"] = execution_preflight
        saved_reference_images = []
        for upload in script.get("uploaded_reference_images") or []:
            fingerprint = hashlib.sha256(
                str(upload.get("data_url") or "").encode("utf-8")
            ).hexdigest()
            asset = next(
                (
                    item for item in uploaded_assets
                    if item.get("script_import_fingerprint") == fingerprint
                ),
                None,
            )
            saved_reference_images.append({
                "id": upload.get("id"),
                "name": upload.get("name"),
                "kind": upload.get("kind"),
                "consent_checked": bool(upload.get("consent_checked")),
                "asset_origin": upload.get("asset_origin"),
                "reference_role": upload.get("reference_role"),
                "contains_generated_person": bool(
                    upload.get("contains_generated_person")
                ),
                "asset_id": (asset or {}).get("id"),
            })
        script["uploaded_reference_images"] = saved_reference_images
        script["uploaded_reference_audio"] = (
            _public_script_reference_audio(reference_audio)
        )
        items.append({
            "id": item_index,
            "script_id": script_id,
            "temp_script_id": script_id,
            "title": script.get("title") or f"脚本 {item_index}",
            "store_id": store["id"],
            "store_name": store.get("name"),
            "offer_id": (offer or {}).get("id"),
            "offer_name": (offer or {}).get("name"),
            "declared_duration_seconds": script.get(
                "declared_duration_seconds"
            ),
            "execution_duration_seconds": 15,
            "estimated_coin_cost": video_coin_cost_for_duration(15),
            "adaptation_note": candidate.get("adaptation_note"),
            "candidate_snapshot": candidate,
            "execution_preflight": execution_preflight,
            "asset_bindings_snapshot": bindings,
            "uploaded_asset_ids": [item["id"] for item in uploaded_assets],
            "reference_audio": _public_script_reference_audio(reference_audio),
            "status": "queued",
            "progress": 0,
            "creation_run_id": None,
            "job_id": None,
            "result_video_url": "",
            "work_url": "",
            "error": "",
            "created_at": now(),
            "updated_at": now(),
        })

    with LOCK:
        if batch.get("status") not in ("review", "preparing"):
            return batch
        batch.update({
            "store_groups": reviewed_groups,
            "selected_script_ids": list(selected_ids),
            "shared_reference_audio": shared_reference_audio_metadata,
            "items": items,
            "estimated_total_coin_cost": (
                len(items) * video_coin_cost_for_duration(15)
            ),
            "status": "queued",
            "required_action": None,
            "started_at": now(),
            "updated_at": now(),
        })
        save_db(DB)
    return batch


def prepare_script_import_batch(
    batch,
    user,
    reviewed_groups,
    selected_ids,
    selected_scripts,
    *,
    shared_reference_audio=None,
):
    """Prepare a batch atomically enough to make a failed retry safe.

    The provider upload adapter may write files before the execution draft is
    fully frozen.  Keep database snapshots and remove newly-created local
    files if any later selected script fails, so a retry does not inherit a
    half-saved store, offer, asset, or reference-audio record.
    """
    tracked_keys = (
        "stores",
        "store_offers",
        "assets",
        "script_reference_audio",
    )
    snapshots = {
        key: json.loads(json.dumps(DB.get(key, []), ensure_ascii=False))
        for key in tracked_keys
    }
    original_asset_ids = {
        item.get("id") for item in snapshots["assets"]
        if isinstance(item, dict)
    }
    original_audio_ids = {
        item.get("id") for item in snapshots["script_reference_audio"]
        if isinstance(item, dict)
    }
    try:
        return _prepare_script_import_batch_impl(
            batch,
            user,
            reviewed_groups,
            selected_ids,
            selected_scripts,
            shared_reference_audio=shared_reference_audio,
        )
    except Exception:
        new_assets = [
            item for item in DB.get("assets", [])
            if isinstance(item, dict)
            and item.get("id") not in original_asset_ids
        ]
        new_audio = [
            item for item in DB.get("script_reference_audio", [])
            if isinstance(item, dict)
            and item.get("id") not in original_audio_ids
        ]
        asset_cleanup_failures = []
        for asset in new_assets:
            if asset.get("is_platform_asset"):
                continue
            try:
                cleanup_asset_storage(asset)
            except (AssetStorageError, OSError) as cleanup_error:
                asset_cleanup_failures.append((asset, cleanup_error))
        audio_root = SCRIPT_REFERENCE_AUDIO.resolve()
        for record in new_audio:
            try:
                target = (ROOT / str(record.get("file_path") or "")).resolve()
                target.relative_to(audio_root)
                target.unlink(missing_ok=True)
            except (OSError, ValueError):
                pass
        with LOCK:
            for key, snapshot in snapshots.items():
                DB.setdefault(key, [])[:] = snapshot
            try:
                save_db(DB)
            except Exception:
                pass
        for asset, cleanup_error in asset_cleanup_failures:
            persist_pending_asset_cleanup(
                asset,
                f"脚本批次回滚时云端素材清理失败：{cleanup_error}",
            )
        raise


def _script_import_blocking_active_run(user_id):
    """Return the newest run that must keep this user's video queue serial.

    Preparing, choosing, or optionally editing an intelligent-creation script
    has not entered the video pipeline.  Keeping it in the active-run model
    must not prevent an already confirmed imported script from becoming a
    video.  Scan every active run instead of checking only the newest one so a
    newer script-only run cannot hide an older video job that is still live.
    """
    jobs = {
        item.get("id"): item
        for item in DB.get("jobs", [])
        if item.get("user_id") == user_id
    }
    blocking = []
    for run in DB.get("creation_runs", []):
        if (
            run.get("user_id") != user_id
            or run.get("status") not in CREATION_RUN_ACTIVE_STATUSES
        ):
            continue
        job_id = run.get("job_id")
        job = jobs.get(job_id) if job_id else None
        if job and str(job.get("status") or "") in {"success", "failed"}:
            continue
        required_action_type = str(
            (run.get("required_action") or {}).get("type") or ""
        )
        script_only_status = str(run.get("status") or "") in {
            "created",
            "validating",
            "parsing_brief",
            "generating_scripts",
            "selecting_script",
            "scripts_ready",
            "awaiting_script_edit",
        }
        optional_script_work = (
            not job_id
            and run.get("source_type") != "script_import"
            and (
                (
                    run.get("mode") == "scripts_first"
                    and script_only_status
                )
                or required_action_type == "retry_script_candidates"
            )
        )
        if optional_script_work:
            continue
        blocking.append(run)
    return max(
        blocking,
        key=lambda item: int(item.get("id") or 0),
        default=None,
    )


def _create_script_import_run(batch, item, user):
    candidate = item.get("candidate_snapshot") or {}
    store = store_by_id(item.get("store_id"))
    offer = next(
        (
            row for row in DB.get("store_offers", [])
            if row.get("id") == item.get("offer_id")
            and row.get("store_id") == item.get("store_id")
        ),
        None,
    ) or {}
    if not store or store.get("user_id") != user["id"]:
        raise CreationRunStageError("脚本绑定的门店已失效", status=409)
    binding_rows = (
        (item.get("asset_bindings_snapshot") or {}).get("bindings")
        if isinstance(item.get("asset_bindings_snapshot"), dict)
        else []
    ) or []
    person_binding = next(
        (row for row in binding_rows if row.get("kind") == "person"),
        None,
    )
    person_asset = next(
        (
            asset for asset in DB.get("assets", [])
            if person_binding
            and asset.get("id") == person_binding.get("asset_id")
            and asset.get("store_id") == store["id"]
            and asset.get("kind") == "person"
        ),
        None,
    )
    if person_asset:
        execution_presenter_mode = (
            "platform" if person_asset.get("is_platform_asset") else "own"
        )
        _validate_presenter_asset(
            store,
            person_asset,
            execution_presenter_mode,
        )
        presenter_selection = {
            "mode": execution_presenter_mode,
            "profile": None,
            "asset": person_asset,
            "selection_source": "script_import_character_reference",
            "snapshot": _presenter_snapshot(
                None,
                person_asset,
                execution_presenter_mode,
                "script_import_character_reference",
            ),
        }
    elif (
        ((candidate.get("script_json") or {}).get("presenter_mode"))
        == "generated"
    ):
        execution_presenter_mode = "generated"
        presenter_selection = {
            "mode": "generated",
            "profile": None,
            "asset": None,
            "selection_source": "script_import_generated_character",
            "snapshot": _presenter_snapshot(
                None,
                None,
                "generated",
                "script_import_generated_character",
            ),
        }
    else:
        execution_presenter_mode = "none"
        presenter_selection = resolve_presenter_selection(
            store,
            presenter_mode="none",
            explicit=True,
        )
    created_at = now()
    record = {
        "id": next_id(DB["ad_ideas"]),
        "batch_id": f"script-import-{batch['id']}",
        "user_id": user["id"],
        "store_id": store["id"],
        "video_goal": "store_traffic",
        "ad_kind": "project",
        "presenter_mode": execution_presenter_mode,
        "presenter_preference": (
            execution_presenter_mode
            if execution_presenter_mode in ("platform", "own", "none")
            else "auto"
        ),
        "creation_mode": "standard",
        "target_duration": 15,
        "content_mode": "boss_talk",
        "script_pack_type": MASSAGE_C_END_SCRIPT_PACK,
        "flow_type": "local_campaign",
        "offer_id": offer.get("id"),
        "platform": "douyin",
        "focuses": ["imported_script"],
        "ideas_json": {
            "mode": "confirmed_script_import",
            "flow_type": "local_campaign",
            "content_mode": "boss_talk",
            "target_duration": 15,
            "script_count": 1,
            "script_pack_type": MASSAGE_C_END_SCRIPT_PACK,
            "platform": "douyin",
            "offer_id": offer.get("id"),
            "ideas": [candidate],
        },
        "selected_idea_index": 0,
        "planner_source": "merchant_confirmed_import",
        "planner_result_type": "merchant_confirmed_import",
        "created_at": created_at,
    }
    snapshot = locked_facts_snapshot(
        store,
        offer,
        "douyin",
        presenter_snapshot=presenter_selection["snapshot"],
    )
    candidate_hash = script_snapshot_hash(candidate)
    run = {
        "id": next_id(DB["creation_runs"]),
        "schema_version": 7,
        "flow_type": "local_campaign_v03",
        "source_type": "script_import",
        "script_import_batch_id": batch["id"],
        "script_import_item_id": item["id"],
        "request_id": f"script-import-{batch['id']}-{item['id']}",
        "user_id": user["id"],
        "store_id": store["id"],
        "mode": "direct_video",
        "offer_id": offer.get("id"),
        "offer_version": int(offer.get("version") or 1) if offer else None,
        "script_pack_type": MASSAGE_C_END_SCRIPT_PACK,
        "generation_strategy": massage_script_strategy_metadata(),
        "platform": "douyin",
        "model_profile_id": model_profile_for_id().get("id"),
        "presenter_profile_id": None,
        "presenter_mode": execution_presenter_mode,
        "person_asset_id": (person_asset or {}).get("id"),
        "presenter_selection_source": presenter_selection["selection_source"],
        "presenter_binding_deferred": False,
        "target_duration": 15,
        "creation_mode": "standard",
        "raw_instruction": str(candidate.get("adaptation_note") or "")[:300],
        "store_brief": str(store.get("description") or "")[:500],
        "offer_brief": str(offer.get("source_text") or "")[:1000],
        "parsed_brief": {
            "platform": "douyin",
            "content_mode": "boss_talk",
            "execution_duration": 15,
            "requested_duration": item.get("declared_duration_seconds"),
        },
        "locked_facts_snapshot": snapshot,
        "content_mode": "boss_talk",
        "template_id": "boss_talk",
        "status": "created",
        "stage_progress": _creation_progress("created"),
        "script_attempt": 1,
        "script_batch_id": None,
        "idea_record_id": record["id"],
        "selected_script_index": 0,
        "selected_script_original_index": 0,
        "selected_script_id": candidate.get("candidate_id"),
        "selected_script_hash": candidate_hash,
        "selected_script_original_hash": candidate_hash,
        "selected_script_snapshot": candidate,
        "selected_script_original_dialogue_segments": script_dialogue_segments(
            candidate
        ),
        "script_edit_confirmed_at": created_at,
        "selection_score": None,
        "selection_reason": "商家已确认导入脚本",
        "selection_ranking": [],
        "selection_confirmed": True,
        "preview_id": None,
        "video_plan_id": None,
        "job_id": None,
        "edit_plan_version": None,
        "material_selection_snapshot": None,
        "asset_plan_snapshot": None,
        "asset_bindings_snapshot": item.get("asset_bindings_snapshot"),
        "role_references_snapshot": None,
        "source_policy_by_shot": [],
        "reference_audio_snapshot": item.get("reference_audio"),
        "billing_authorization": {
            "max_script_coin_cost": 0,
            "max_video_coin_cost": video_coin_cost_for_duration(15),
            "confirmed_at": created_at,
        },
        "coin_cost_snapshot": None,
        "script_coin_cost_snapshot": 0,
        "required_action": None,
        "error_code": None,
        "error_message": None,
        "retryable_stage": None,
        "created_at": created_at,
        "updated_at": created_at,
        "finished_at": None,
    }
    with LOCK:
        active = _script_import_blocking_active_run(user["id"])
        if active:
            return None
        replay = next(
            (
                row for row in DB.get("creation_runs", [])
                if row.get("request_id") == run["request_id"]
                and row.get("user_id") == user["id"]
            ),
            None,
        )
        if replay:
            item["creation_run_id"] = replay["id"]
            return replay
        DB["ad_ideas"].append(record)
        DB["creation_runs"].append(run)
        item.update({
            "creation_run_id": run["id"],
            "status": "created",
            "progress": 1,
            "updated_at": now(),
        })
        batch["status"] = "running"
        batch["updated_at"] = now()
        try:
            save_db(DB)
        except Exception:
            DB["creation_runs"].remove(run)
            DB["ad_ideas"].remove(record)
            item.update({
                "creation_run_id": None,
                "status": "queued",
                "progress": 0,
            })
            raise
    start_creation_run(
        run["id"],
        advance=process_creation_run,
        runtime_scope_key=RUNTIME_SCOPE_TOKEN,
    )
    return run


def _reopen_script_import_batch_for_run(run):
    """Reopen a terminal import batch when its failed run is retried.

    The caller owns ``LOCK`` and persists the transaction together with the
    CreationRun update.  Without this reset, callbacks skip the terminal batch
    and the webpage can keep showing an old failure after the video succeeds.
    """

    if run.get("source_type") != "script_import":
        return None
    batch = next(
        (
            item for item in DB.get("script_import_batches", [])
            if item.get("id") == run.get("script_import_batch_id")
            and item.get("user_id") == run.get("user_id")
        ),
        None,
    )
    if not batch:
        return None
    target = next(
        (
            item for item in batch.get("items") or []
            if item.get("id") == run.get("script_import_item_id")
            or item.get("creation_run_id") == run.get("id")
        ),
        None,
    )
    if target:
        target.update({
            "status": str(run.get("status") or "resolving_assets"),
            "progress": int(
                (run.get("stage_progress") or {}).get("percent") or 0
            ),
            "job_id": run.get("job_id"),
            "result_video_url": "",
            "work_url": "",
            "error": "",
            "required_action": None,
            "updated_at": now(),
        })
    batch.update({
        "status": "running",
        "required_action": None,
        "finished_at": None,
        "updated_at": now(),
    })
    return batch


def sync_script_import_batch(batch, user):
    """Serialize every poll, job callback, and startup recovery for a batch."""
    with SCRIPT_IMPORT_SYNC_LOCK:
        return _sync_script_import_batch(batch, user)


def _sync_script_import_batch(batch, user):
    """Mirror one active CreationRun and start the next queued script."""
    if batch.get("status") in ("review", "preparing"):
        return batch
    changed = False
    terminal = {"success", "failed", "cancelled"}
    waiting = {
        "scripts_ready", "awaiting_script_edit", "awaiting_materials",
        "awaiting_confirmation",
    }
    for item in batch.get("items") or []:
        run_id = item.get("creation_run_id")
        if not run_id:
            continue
        run = next(
            (
                row for row in DB.get("creation_runs", [])
                if row.get("id") == run_id
                and row.get("user_id") == user["id"]
            ),
            None,
        )
        if not run:
            item.update({
                "status": "failed",
                "progress": 100,
                "error": "对应的成片任务已失效",
                "updated_at": now(),
            })
            changed = True
            continue
        if run.get("job_id"):
            sync_creation_run_with_job(run)
        status = str(run.get("status") or "created")
        progress = int((run.get("stage_progress") or {}).get("percent") or 0)
        job = next(
            (
                row for row in DB.get("jobs", [])
                if row.get("id") == run.get("job_id")
                and row.get("user_id") == user["id"]
            ),
            None,
        )
        values = {
            "status": status,
            "progress": progress,
            "job_id": run.get("job_id"),
            "result_video_url": str((job or {}).get("result_video_url") or ""),
            "work_url": (
                f"/jobs?play={run.get('job_id')}"
                if status == "success"
                and run.get("job_id")
                and (job or {}).get("result_video_url")
                else ""
            ),
            "error": str(run.get("error_message") or ""),
            "error_code": str(run.get("error_code") or ""),
            # Retry is optional recovery, not a user confirmation gate.  Only
            # mirror actions from genuine waiting states into the batch UI.
            "required_action": (
                run.get("required_action")
                if status in waiting else None
            ),
        }
        if any(item.get(key) != value for key, value in values.items()):
            item.update({**values, "updated_at": now()})
            changed = True

    items = batch.get("items") or []
    if items and all(str(item.get("status")) in terminal for item in items):
        next_status = (
            "success"
            if all(item.get("status") == "success" for item in items)
            else "completed_with_errors"
        )
        if batch.get("status") != next_status or batch.get("required_action"):
            batch["status"] = next_status
            batch["required_action"] = None
            batch["finished_at"] = batch.get("finished_at") or now()
            batch["updated_at"] = now()
            changed = True
    elif any(str(item.get("status")) in waiting for item in items):
        blocked_item = next(
            item for item in items if str(item.get("status")) in waiting
        )
        required_action = {
            "type": "open_creation_run",
            "creation_run_id": blocked_item.get("creation_run_id"),
            "message": "当前视频还需要确认信息，处理后会继续下一条",
        }
        if (
            batch.get("status") != "needs_action"
            or batch.get("required_action") != required_action
        ):
            batch["status"] = "needs_action"
            batch["required_action"] = required_action
            batch["updated_at"] = now()
            changed = True
    else:
        active = _script_import_blocking_active_run(user["id"])
        if not active:
            queued = next(
                (
                    item for item in items
                    if item.get("status") == "queued"
                    and not item.get("creation_run_id")
                ),
                None,
            )
            if queued:
                _create_script_import_run(batch, queued, user)
                changed = True
        elif active.get("script_import_batch_id") != batch.get("id"):
            required_action = {
                "type": "wait_for_current_creation",
                "creation_run_id": active.get("id"),
                "message": "当前视频完成后会自动开始这批脚本",
            }
            if (
                batch.get("status") != "queued"
                or batch.get("required_action") != required_action
            ):
                batch["status"] = "queued"
                batch["required_action"] = required_action
                batch["updated_at"] = now()
                changed = True
        else:
            if batch.get("status") != "running" or batch.get("required_action"):
                batch["status"] = "running"
                batch["required_action"] = None
                batch["updated_at"] = now()
                changed = True

    if changed:
        with LOCK:
            save_db(DB)
    return batch


def _sync_script_import_queue_after_planning_failure(run_id):
    """Advance confirmed import queues after a no-job planning failure.

    Job callbacks normally release the serialized import queue.  A storyboard
    failure happens before a Job exists, so there is no callback to mirror the
    failed item or start the next selected script.  Run the same batch sync
    explicitly, with the direct batch first, and then give older waiting
    batches a chance to start.

    ``SCRIPT_IMPORT_SYNC_LOCK`` is deliberately acquired before ``LOCK`` to
    keep the same lock order as every other import-batch mutation.  The helper
    is idempotent: a queued item receives a CreationRun ID transactionally, so
    a repeated notification cannot submit the same selection twice.
    """

    try:
        run_id = int(run_id)
    except (TypeError, ValueError):
        return None
    with SCRIPT_IMPORT_SYNC_LOCK:
        with LOCK:
            run = next(
                (
                    item for item in DB.get("creation_runs", [])
                    if item.get("id") == run_id
                ),
                None,
            )
            if (
                not run
                or run.get("source_type") != "script_import"
                or str(run.get("status") or "") != "failed"
                or run.get("job_id")
                or str(run.get("retryable_stage") or "")
                != "planning_video"
            ):
                return None
            user = next(
                (
                    item for item in DB.get("users", [])
                    if item.get("id") == run.get("user_id")
                    and item.get("enabled", True)
                ),
                None,
            )
            if not user:
                return None
            direct_batch_id = run.get("script_import_batch_id")
            excluded_statuses = {
                "review", "preparing", "success", "completed_with_errors",
                "failed", "cancelled",
            }
            batches = [
                item for item in DB.get("script_import_batches", [])
                if item.get("user_id") == user.get("id")
                and item.get("items")
                and (
                    item.get("id") == direct_batch_id
                    or item.get("status") not in excluded_statuses
                )
            ]
        batches.sort(key=lambda item: (
            item.get("id") != direct_batch_id,
            int(item.get("id") or 0),
        ))
        result = None
        for batch in batches:
            synced = _sync_script_import_batch(batch, user)
            if result is None or batch.get("id") == direct_batch_id:
                result = synced
        return result


def sync_script_import_batch_for_job(job_id):
    """Release and advance this user's import queues after any terminal job."""
    with LOCK:
        job = next(
            (
                item for item in DB.get("jobs", [])
                if item.get("id") == int(job_id)
            ),
            None,
        )
        if not job or str(job.get("status") or "") not in {
            "success", "failed", "cancelled",
        }:
            return None
        related_runs = [
            item for item in DB.get("creation_runs", [])
            if item.get("job_id") == job.get("id")
            and item.get("user_id") == job.get("user_id")
        ]
        direct_batch_id = next(
            (
                item.get("script_import_batch_id")
                for item in related_runs
                if item.get("script_import_batch_id")
            ),
            None,
        )
        user = next(
            (
                item for item in DB.get("users", [])
                if item.get("id") == job.get("user_id")
                and item.get("enabled", True)
            ),
            None,
        )
        batches = [
            item for item in DB.get("script_import_batches", [])
            if item.get("user_id") == job.get("user_id")
            and item.get("status") not in {
                "review", "preparing", "success", "completed_with_errors",
                "failed", "cancelled",
            }
            and item.get("items")
        ]
    if not user:
        return None
    for run in related_runs:
        if not run.get("script_import_batch_id"):
            continue
        sync_creation_run_with_job(run)
    batches.sort(key=lambda item: (
        item.get("id") != direct_batch_id,
        int(item.get("id") or 0),
    ))
    result = None
    for batch in batches:
        synced = sync_script_import_batch(batch, user)
        if result is None or batch.get("id") == direct_batch_id:
            result = synced
    return result


def resume_incomplete_script_import_batches():
    """Recover confirmed import queues without requiring a browser poll."""
    terminal = {"success", "completed_with_errors", "failed", "cancelled"}
    with LOCK:
        recovered_preparing = False
        for item in DB.get("script_import_batches", []):
            if item.get("status") != "preparing":
                continue
            item.update({
                "status": "review",
                "required_action": {
                    "type": "confirm_information",
                    "message": "上次准备过程被中断，请确认后重新提交",
                },
                "updated_at": now(),
            })
            recovered_preparing = True
        if recovered_preparing:
            save_db(DB)
        batches = [
            item for item in DB.get("script_import_batches", [])
            if item.get("status") not in terminal
            and item.get("status") not in ("review", "preparing")
            and item.get("items")
        ]
        users = {
            item.get("id"): item
            for item in DB.get("users", [])
            if item.get("enabled", True)
        }
    recovered = 0
    for batch in sorted(batches, key=lambda item: int(item.get("id") or 0)):
        user = users.get(batch.get("user_id"))
        if not user:
            continue
        try:
            sync_script_import_batch(batch, user)
            recovered += 1
        except Exception as exc:
            print(
                f"[script-import] batch {batch.get('id')} 启动恢复失败："
                f"{str(exc)[:200]}",
                file=sys.stderr,
            )
    return recovered


def _creation_run_by_id(run_id):
    return next(
        (
            item for item in DB.get("creation_runs", [])
            if item.get("id") == int(run_id)
        ),
        None,
    )


def _creation_run_cancelled(run):
    return bool(
        (run or {}).get("status") == "cancelled"
        or (run or {}).get("cancel_requested")
    )


def _persist_creation_run(run, status=None, **values):
    with LOCK:
        if (
            run.get("status") == "cancelled"
            and status not in (None, "cancelled")
        ):
            # An older coordinator may finish an AI/planning call after the
            # merchant has cancelled.  Cancellation is terminal: never let
            # that stale result revive the run.
            return run
        if status:
            update_creation_run(run, status, **values)
        else:
            run.update(values)
            run["updated_at"] = now()
        save_db(DB)
    return run


def _creation_offer(run):
    snapshot = run.get("locked_facts_snapshot") or {}
    offer_snapshot = snapshot.get("offer")
    if isinstance(offer_snapshot, dict) and offer_snapshot:
        return offer_snapshot
    return next(
        (
            item for item in DB.get("store_offers", [])
            if item.get("id") == run.get("offer_id")
            and item.get("store_id") == run.get("store_id")
        ),
        None,
    )


def _creation_script_cost(user, run):
    if initial_idea_batch_available(
        user["id"],
        run["store_id"],
        "store_traffic",
        "project",
        run.get("creation_mode") or "standard",
        "local_campaign",
    ):
        return 0
    if free_refresh_status(user).get("remaining", 0) > 0:
        return 0
    return int(BILLING_COSTS["idea_refresh"])


def _wait_for_creation_script_batch(batch_id, timeout_seconds=600):
    deadline = time.monotonic() + max(1, int(timeout_seconds))
    while time.monotonic() < deadline:
        with LOCK:
            batch = next(
                (
                    item for item in DB.get("ad_idea_batches", [])
                    if item.get("id") == int(batch_id)
                ),
                None,
            )
            status = str((batch or {}).get("status") or "")
        if not batch:
            raise CreationRunStageError(
                "脚本批次已失效，请重试",
                status=409,
                code="script_batch_missing",
            )
        if status not in ("queued", "generating", "validating"):
            return batch
        time.sleep(0.08)
    raise CreationRunStageError(
        "脚本生成仍在处理中，请稍后重试",
        status=504,
        code="script_batch_timeout",
    )


def _ensure_creation_scripts(run, user, adapter):
    if run.get("idea_record_id"):
        return next(
            (
                item for item in DB.get("ad_ideas", [])
                if item.get("id") == run.get("idea_record_id")
                and item.get("user_id") == user["id"]
            ),
            None,
        )

    batch = next(
        (
            item for item in DB.get("ad_idea_batches", [])
            if item.get("id") == run.get("script_batch_id")
            and item.get("user_id") == user["id"]
        ),
        None,
    )
    if not batch:
        if run.get("status") == "cancelled":
            return None
        script_cost = _creation_script_cost(user, run)
        max_script_cost = int(
            (run.get("billing_authorization") or {}).get(
                "max_script_coin_cost", 0,
            ) or 0
        )
        if max_script_cost < script_cost:
            _persist_creation_run(
                run,
                "awaiting_confirmation",
                script_coin_cost_snapshot=script_cost,
                required_action={
                    "type": "confirm_cost",
                    "stage": "script",
                    "coin_cost": script_cost,
                    "message": (
                        f"生成新一组脚本需要 {script_cost} {BILLING_NAME}，"
                        "确认后继续"
                    ),
                },
            )
            return None

        parsed = run.get("parsed_brief") or {}
        focuses = ["offer", "selling_points", "environment", "trust"]
        if run.get("content_mode") == "ai_micro_story":
            focuses.append("light_story")
        batch_response = adapter.api_post(
            "/api/script-batches",
            {
                "request_id": (
                    f"creation_{run['id']}_scripts_"
                    f"{int(run.get('script_attempt') or 1)}"
                ),
                "creation_run_id": run["id"],
                "offer_id": run.get("offer_id"),
                "script_pack_type": run.get("script_pack_type"),
                "platform": run.get("platform") or parsed.get("platform"),
                "focuses": focuses,
                "extra_instruction": str(
                    run.get("raw_instruction") or ""
                ).strip()[:300],
                "content_mode": run.get("content_mode"),
                "target_duration": int(
                    run.get("target_duration")
                    or (12 if run.get("content_mode") == "ai_micro_story"
                        else 30)
                ),
                "presenter_mode": run.get("presenter_mode"),
                "max_coin_cost": max_script_cost,
            },
        )
        batch_id = int((batch_response.get("batch") or {}).get("id") or 0)
        if not batch_id:
            raise CreationRunStageError(
                "脚本批次创建失败，请重试",
                status=500,
                code="script_batch_create_failed",
            )
        if run.get("status") == "cancelled":
            cancel_idea_batch(
                batch_id,
                db=DB,
                lock=LOCK,
                persist=save_db,
                now=now,
                reason="用户已取消本组脚本",
            )
            return None
        with LOCK:
            batch = next(
                (
                    item for item in DB.get("ad_idea_batches", [])
                    if item.get("id") == batch_id
                ),
                None,
            )
            if batch:
                batch["creation_run_id"] = run["id"]
            run["script_batch_id"] = batch_id
            run["script_coin_cost_snapshot"] = script_cost
            run["updated_at"] = now()
            save_db(DB)

    batch = _wait_for_creation_script_batch(batch["id"])
    if batch.get("status") == "ready_fallback":
        if run.get("script_pack_type") == MASSAGE_C_END_SCRIPT_PACK:
            with LOCK:
                for candidate in batch.get("candidates", []):
                    if candidate.get("status") != "ready_fallback":
                        continue
                    candidate.update(
                        {
                            "status": "failed",
                            "result": None,
                            "result_source": None,
                            "failure_category": "fallback_rejected",
                            "failure_message": (
                                "AI 没有完整写出这条脚本"
                            ),
                            "retryable": True,
                            "updated_at": now(),
                        }
                    )
                batch.update(
                    {
                        "status": "awaiting_retry",
                        "warning": (
                            "有脚本没有完整生成；已完成脚本可直接选择，"
                            "失败方向可按需重新生成"
                        ),
                        "updated_at": now(),
                    }
                )
                save_db(DB)
        if run.get("script_pack_type") != MASSAGE_C_END_SCRIPT_PACK:
            adapter.api_post(
                f"/api/script-batches/{batch['id']}/keep-fallback",
                {},
            )
            batch = _wait_for_creation_script_batch(batch["id"], 5)
    if batch.get("status") == "awaiting_retry":
        ready_candidates = [
            candidate for candidate in batch.get("candidates", [])
            if candidate.get("status") == "ready_ai"
            and candidate.get("result_source") == "ai"
            and isinstance(candidate.get("result"), dict)
        ]
        has_selectable_script = bool(ready_candidates)
        _persist_creation_run(
            run,
            (
                "scripts_ready"
                if has_selectable_script
                else "generating_scripts"
            ),
            error_code=None,
            error_message=None,
            retryable_stage=None,
            required_action=(
                {
                    "type": "select_script",
                    "recommended_script_index": max(
                        0,
                        int(
                            ready_candidates[0].get("display_order") or 1
                        ) - 1,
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
                    "message": (
                        "本批暂时没有可用脚本，可重新生成失败项或换一批"
                    ),
                }
            ),
        )
        return None
    if batch.get("status") == "failed":
        raise CreationRunStageError(
            batch.get("warning") or "脚本生成失败，本次未产生额外扣费",
            status=409,
            code="script_batch_failed",
        )
    idea_record_id = int(batch.get("idea_record_id") or 0)
    if not idea_record_id:
        raise CreationRunStageError(
            "候选脚本尚未完整保存，请重试",
            status=409,
            code="scripts_not_ready",
        )
    record = next(
        (
            item for item in DB.get("ad_ideas", [])
            if item.get("id") == idea_record_id
            and item.get("user_id") == user["id"]
            and item.get("store_id") == run.get("store_id")
        ),
        None,
    )
    if not record:
        raise CreationRunStageError(
            "脚本记录已失效，请重试",
            status=409,
            code="script_record_missing",
        )
    with LOCK:
        record["creation_run_id"] = run["id"]
        run["idea_record_id"] = record["id"]
        run["updated_at"] = now()
        save_db(DB)
    return record


def _select_creation_script(run, record):
    ideas = ((record.get("ideas_json") or {}).get("ideas") or [])
    if not ideas:
        raise CreationRunStageError(
            "脚本记录为空，请重新生成",
            status=409,
            code="empty_script_record",
        )
    batch = next(
        (
            item for item in DB.get("ad_idea_batches", [])
            if item.get("id") == run.get("script_batch_id")
        ),
        None,
    )
    candidates = sorted(
        (batch or {}).get("candidates") or [],
        key=lambda item: (
            int(item.get("display_order") or 999),
            str(item.get("candidate_id") or ""),
        ),
    )
    if len(candidates) != len(ideas):
        candidates = [
            {
                "candidate_id": f"saved-script-{index + 1}",
                "route_id": idea.get("route_id"),
                "result": idea,
            }
            for index, idea in enumerate(ideas)
        ]
    offer = _creation_offer(run) or {}
    if int(run.get("schema_version") or 0) >= 5:
        presenter_available = bool(
            run.get("presenter_mode") in ("platform", "own")
            and locked_presenter_asset_for_run(run)
        )
    else:
        profile = default_presenter_profile(run["store_id"])
        presenter_available = presenter_profile_ready(
            profile, run["store_id"],
        )
    selection = select_best_script(
        candidates,
        offer=offer,
        content_mode=run.get("content_mode") or "ai_micro_story",
        scene_count=len(_scene_assets_for_store(run["store_id"])),
        presenter_available=presenter_available,
    )
    selected_index = (
        int(run["selected_script_index"])
        if run.get("selected_script_index") is not None
        else int(selection["selected_index"])
    )
    if selected_index < 0 or selected_index >= len(ideas):
        raise CreationRunStageError(
            "选中的脚本已经失效，请重新选择",
            status=409,
            code="selected_script_missing",
        )
    with LOCK:
        run["selected_script_index"] = selected_index
        run["selection_score"] = selection["score"]
        if not run.get("selection_reason"):
            run["selection_reason"] = selection["reason"]
        run["selection_ranking"] = selection["ranking"]
        run["updated_at"] = now()
        save_db(DB)
    return selected_index


_VISIBLE_REFERENCE_PERSON_RE = re.compile(
    r"店员|店长|老板|技师|推拿师|按摩师|理疗师|护理师|美容师|产康师|"
    r"服务人员|工作人员|顾问|顾客|客人|客户|用户|女生|女性|男生|男性|"
    r"宝妈|妈妈|上班族|真人|人像|人物动作|手部操作|双手操作"
)


def _visual_text_requests_reference_person(value):
    text = str(value or "").strip()
    for phrase in (
        "全程无人出镜", "无人出镜", "无人物出镜", "不出现人物",
        "不要人物", "纯空镜", "只有空镜",
    ):
        text = text.replace(phrase, "")
    return bool(_VISIBLE_REFERENCE_PERSON_RE.search(text))


def _script_reference_person_beat_ids(script):
    """Return authored visual beats that visibly require a human."""
    script = script if isinstance(script, dict) else {}
    beat_ids = []
    for index, beat in enumerate(script.get("visual_beats") or [], 1):
        if not isinstance(beat, dict):
            continue
        visual_text = "；".join(
            str(beat.get(field) or "")
            for field in (
                "visual", "primary_action", "purpose", "description",
            )
        )
        if _visual_text_requests_reference_person(visual_text):
            beat_ids.append(
                str(beat.get("beat_id") or f"beat_{index}").strip()
            )
    if beat_ids:
        return beat_ids
    source_text = "；".join([
        str(script.get("source_visual_requirements") or ""),
        *[str(item or "") for item in script.get("people_plan") or []],
    ])
    if _visual_text_requests_reference_person(source_text):
        return [
            str(beat.get("beat_id") or f"beat_{index}").strip()
            for index, beat in enumerate(
                script.get("visual_beats") or [], 1,
            )
            if isinstance(beat, dict)
        ] or ["all"]
    return []


def _ensure_creation_preview(run, record, selected_index, adapter):
    selected_candidate = (
        run.get("selected_script_snapshot")
        if isinstance(run.get("selected_script_snapshot"), dict)
        else (
            ((record.get("ideas_json") or {}).get("ideas") or [])[
                selected_index
            ]
            if (
                isinstance((record.get("ideas_json") or {}).get("ideas"), list)
                and 0 <= selected_index
                < len((record.get("ideas_json") or {}).get("ideas") or [])
            )
            else {}
        )
    )
    selected_script = (
        selected_candidate.get("script_json")
        if isinstance(selected_candidate, dict)
        and isinstance(selected_candidate.get("script_json"), dict)
        else {}
    )
    selected_requirements = (
        (selected_script.get("asset_requirements") or {}).get(
            "requirements"
        )
        if isinstance(selected_script.get("asset_requirements"), dict)
        else []
    )
    script_requires_person = bool(
        _script_reference_person_beat_ids(selected_script)
    ) or any(
        isinstance(requirement, dict)
        and requirement.get("required") is not False
        and "person" in (
            requirement.get("allowed_asset_kinds")
            if isinstance(
                requirement.get("allowed_asset_kinds"), list,
            )
            else []
        )
        for requirement in selected_requirements or []
    )
    if (
        run.get("presenter_binding_deferred")
        and not script_requires_person
    ):
        with LOCK:
            bind_creation_run_presenter(
                run,
                {"confirmed": True, "bindings": []},
            )
            run["updated_at"] = now()
            save_db(DB)
    preview = next(
        (
            item for item in DB.get("ad_previews", [])
            if item.get("creation_run_id") == run["id"]
            and item.get("user_id") == run["user_id"]
        ),
        None,
    )
    if not preview:
        snapshot = run.get("locked_facts_snapshot") or {}
        store_snapshot = snapshot.get("store") or {}
        offer_snapshot = snapshot.get("offer") or {}
        response = adapter.api_post(
            "/api/ad-script-previews",
            {
                "creation_run_id": run["id"],
                "store_name": store_snapshot.get("name"),
                "industry": store_snapshot.get("industry"),
                "city": store_snapshot.get("city"),
                "main_offer": offer_snapshot.get("name"),
                "video_goal": "store_traffic",
                "presenter_mode": run.get("presenter_mode"),
                "presenter_preference": (
                    run.get("presenter_mode")
                    if run.get("presenter_mode") in (
                        "platform", "own", "none",
                    )
                    else "auto"
                ),
                "person_asset_id": (
                    run.get("person_asset_id")
                    if int(run.get("schema_version") or 0) >= 5
                    else None
                ),
                "idea_id": record["id"],
                "idea_index": selected_index,
                "creation_mode": run.get("creation_mode") or "standard",
                "target_duration": int(
                    run.get("target_duration") or 15
                ),
            },
        )
        preview = next(
            (
                item for item in DB.get("ad_previews", [])
                if item.get("id") == response.get("id")
                and item.get("user_id") == run["user_id"]
            ),
            None,
        )
    if not preview:
        raise CreationRunStageError(
            "脚本预览未能保存，请重试",
            status=500,
            code="preview_missing",
        )
    validate_schema_five_presenter_contract(
        run,
        presenter_mode=preview.get("presenter_mode"),
        person_asset_id=preview.get("person_asset_id"),
    )
    with LOCK:
        run["preview_id"] = preview["id"]
        run["updated_at"] = now()
        save_db(DB)
    return preview


def _creation_asset_plan_for_selection(preview):
    """Expose script-authored material slots for every generation mode."""
    preview = preview if isinstance(preview, dict) else {}
    plan = json.loads(json.dumps(
        preview.get("asset_plan") or {},
        ensure_ascii=False,
    ))
    script = (
        preview.get("script_json")
        if isinstance(preview.get("script_json"), dict)
        else {}
    )
    raw_asset_plan = (
        script.get("asset_requirements")
        if isinstance(script.get("asset_requirements"), dict)
        else {}
    )
    raw_requirements = (
        raw_asset_plan.get("requirements")
        if isinstance(raw_asset_plan.get("requirements"), list)
        else []
    )
    requirements = []
    for index, raw in enumerate(raw_requirements, 1):
        if not isinstance(raw, dict):
            continue
        allowed = [
            str(kind or "").strip().lower()
            for kind in raw.get("allowed_asset_kinds") or []
            if str(kind or "").strip().lower()
            in {"person", "scene", "product"}
        ]
        allowed = list(dict.fromkeys(allowed))
        if not allowed:
            continue
        requirements.append({
            "requirement_id": (
                str(raw.get("requirement_id") or "").strip()
                or f"reference_{index}"
            ),
            "label": (
                str(raw.get("label") or "").strip()
                or f"参考素材 {index}"
            ),
            "purpose": str(raw.get("purpose") or "").strip(),
            "allowed_asset_kinds": allowed,
            "count": max(1, int(raw.get("count") or 1)),
            "required": raw.get("required") is not False,
            "used_by_visual_beats": [
                str(item or "").strip()
                for item in raw.get("used_by_visual_beats") or []
                if str(item or "").strip()
            ],
            "evidence_asset_ids": [
                int(item)
                for item in raw.get("evidence_asset_ids") or []
                if str(item or "").isdigit() and int(item) > 0
            ],
        })

    # Presenter choice is the authoritative identity contract.  In
    # particular, a no-presenter CreationRun must not gain a real-person
    # material slot merely because a negated visual sentence contains words
    # such as "真人" or "人物".
    person_reference_autofill_forbidden = str(
        preview.get("presenter_mode")
        or script.get("presenter_mode")
        or ""
    ).strip().lower() == "none"
    person_beat_ids = (
        [] if person_reference_autofill_forbidden
        else _script_reference_person_beat_ids(script)
    )
    person_requirement = next(
        (
            requirement for requirement in requirements
            if "person" in requirement.get("allowed_asset_kinds", [])
            and requirement.get("required") is not False
        ),
        None,
    )
    if person_beat_ids and not person_requirement:
        person_requirement = {
            "requirement_id": "reference_person",
            "label": "出镜店员或店长",
            "purpose": (
                "用于保持本条视频唯一主要出镜人物的脸型、发型、服装和气质一致；"
                "同一画面中只出现一次"
            ),
            "allowed_asset_kinds": ["person"],
            "count": 1,
            "required": True,
            "used_by_visual_beats": person_beat_ids,
            "evidence_asset_ids": [],
        }
        requirements.insert(0, person_requirement)

    # Compatibility for older previews that did not persist dynamic slots.
    if not requirements:
        legacy_roles = (
            ("person", "参考人物", plan.get("person") or {}),
            ("scene", "真实门店场景", plan.get("scene") or {}),
            ("product", "产品或仪器", plan.get("product") or {}),
        )
        for kind, label, detail in legacy_roles:
            if detail.get("requirement") != "required":
                continue
            requirements.append({
                "requirement_id": f"{kind}_reference",
                "label": label,
                "purpose": str(detail.get("reason") or "").strip(),
                "allowed_asset_kinds": [kind],
                "count": 1,
                "required": True,
                "used_by_visual_beats": [],
                "evidence_asset_ids": [],
            })

    dialogue_role_specs = role_specs_for_dialogue(
        script.get("dialogue_segments") or []
    )
    visible_dialogue_roles = [
        item for item in dialogue_role_specs
        if item.get("visible_on_screen")
    ]
    existing_person_capacity = sum(
        max(1, int(item.get("count") or 1))
        for item in requirements
        if "person" in item.get("allowed_asset_kinds", [])
    )
    if len(visible_dialogue_roles) > existing_person_capacity:
        secondary_role = visible_dialogue_roles[existing_person_capacity]
        if existing_person_capacity < 2:
            secondary_segments = set(
                secondary_role.get("dialogue_segment_ids") or []
            )
            secondary_beats = [
                str(beat.get("beat_id") or "").strip()
                for beat in script.get("visual_beats") or []
                if isinstance(beat, dict)
                and secondary_segments.intersection(
                    str(item or "").strip()
                    for item in beat.get("dialogue_segment_ids") or []
                )
                and str(beat.get("beat_id") or "").strip()
            ]
            requirements.append({
                "requirement_id": "reference_character_2",
                "label": f"{secondary_role['role_label']}人物参考（选填）",
                "purpose": (
                    "如果希望第二个说话角色保持指定脸部，可选择"
                    "一张已授权人物照；不选则由 AI 生成独立虚构角色"
                ),
                "allowed_asset_kinds": ["person"],
                "count": 1,
                "required": False,
                "used_by_visual_beats": secondary_beats,
                "evidence_asset_ids": [],
            })

    if person_requirement:
        plan["person"] = {
            "level": "required",
            "requirement": "required",
            "strategy": "brand_person",
            "reason": (
                "脚本画面包含店员、技师或顾客动作，需要选择一位真实人物保持形象一致。"
            ),
            "strategy_locked": False,
        }
        script_shots = [
            shot for shot in script.get("shots") or []
            if isinstance(shot, dict)
        ]
        rows = plan.get("per_shot_requirements") or []
        enriched_rows = []
        for index, raw_row in enumerate(rows):
            row = dict(raw_row) if isinstance(raw_row, dict) else {}
            shot = script_shots[index] if index < len(script_shots) else {}
            person_policy = str(
                shot.get("person_reference_policy") or ""
            ).strip()
            shot_text = "；".join(
                str(shot.get(field) or "")
                for field in (
                    "visual", "opening_frame", "character_action",
                    "task_action",
                )
            )
            shot_needs_person = (
                _visual_text_requests_reference_person(shot_text)
                if shot else True
            )
            if person_policy == "anonymous_customer":
                roles = [
                    role for role in (row.get("required_roles") or [])
                    if role != "person"
                ]
                row["required_roles"] = roles
                row["reference_roles"] = list(roles)
                row["person_strategy"] = "generated_character"
                row["source_policy"] = "generated_with_references"
                row["reason"] = (
                    "本镜使用不露脸的匿名顾客承接痛点，不发送店员参考图。"
                )
            elif person_policy == "brand_staff":
                roles = list(dict.fromkeys([
                    *(row.get("required_roles") or []), "person",
                ]))
                row["required_roles"] = roles
                row["reference_roles"] = list(roles)
                row["person_strategy"] = "brand_person"
                row["source_policy"] = "generated_with_references"
                row["reason"] = (
                    "本镜使用选定店员与门店场景；参考人物只扮演服务人员。"
                )
            elif person_policy == "no_people":
                roles = [
                    role for role in (row.get("required_roles") or [])
                    if role != "person"
                ]
                row["required_roles"] = roles
                row["reference_roles"] = list(roles)
                row["person_strategy"] = "no_people"
            elif shot_needs_person:
                roles = list(dict.fromkeys([
                    *(row.get("required_roles") or []), "person",
                ]))
                row["required_roles"] = roles
                row["reference_roles"] = list(roles)
                row["person_strategy"] = "brand_person"
                row["source_policy"] = "generated_with_references"
                row["reason"] = (
                    "本镜使用选定人物与门店场景，保持人物身份和真实空间一致。"
                )
            enriched_rows.append(row)
        if not enriched_rows and script_shots:
            for index, shot in enumerate(script_shots, 1):
                if not _visual_text_requests_reference_person(
                    "；".join(
                        str(shot.get(field) or "")
                        for field in (
                            "visual", "opening_frame", "character_action",
                            "task_action",
                        )
                    )
                ):
                    continue
                enriched_rows.append({
                    "shot_order": int(shot.get("order") or index),
                    "required_roles": ["person"],
                    "reference_roles": ["person"],
                    "person_strategy": "brand_person",
                    "scene_strategy": "none",
                    "product_requirement": "unused",
                    "source_policy": "generated_with_references",
                    "reason": "本镜需要选定人物保持身份一致。",
                })
        plan["per_shot_requirements"] = enriched_rows
        plan["shots"] = json.loads(json.dumps(
            enriched_rows,
            ensure_ascii=False,
        ))
        role_rows = plan.get("shot_asset_roles") or []
        for index, role_row in enumerate(role_rows):
            if not isinstance(role_row, dict):
                continue
            if index >= len(enriched_rows):
                continue
            uses_person_reference = "person" in enriched_rows[index].get(
                "required_roles", []
            )
            role_row["use_person_reference"] = uses_person_reference
            if uses_person_reference:
                role_row["source_policy"] = "generated_with_references"
                role_row["reason"] = (
                    "本镜使用选定店员，店员只扮演服务人员，禁止更换身份或复制人物。"
                )
            elif enriched_rows[index].get(
                "person_strategy"
            ) == "generated_character":
                role_row["reason"] = (
                    "本镜使用不露脸的匿名顾客，不发送店员参考图。"
                )

    product_requirement = next(
        (
            requirement for requirement in requirements
            if "product" in requirement.get("allowed_asset_kinds", [])
            and requirement.get("required") is not False
        ),
        None,
    )
    if product_requirement:
        plan["product"] = {
            "level": "required",
            "requirement": "required",
            "reason": product_requirement.get("purpose")
            or "导演方案需要真实产品或仪器外观参考。",
        }
        script_shots = [
            shot for shot in script.get("shots") or []
            if isinstance(shot, dict)
        ]
        rows = plan.get("per_shot_requirements") or []
        if not rows:
            rows = [
                {
                    "shot_order": int(shot.get("order") or index),
                    "required_roles": [],
                    "reference_roles": [],
                    "person_strategy": "no_people",
                    "scene_strategy": "store_reference",
                    "product_requirement": "unused",
                    "source_policy": "generated_with_references",
                }
                for index, shot in enumerate(script_shots, 1)
            ]
        for index, raw_row in enumerate(rows):
            if not isinstance(raw_row, dict):
                continue
            shot = script_shots[index] if index < len(script_shots) else {}
            if "product" not in (shot.get("required_assets") or []):
                continue
            roles = list(dict.fromkeys([
                *(raw_row.get("required_roles") or []), "product",
            ]))
            raw_row["required_roles"] = roles
            raw_row["reference_roles"] = list(roles)
            raw_row["product_requirement"] = "required"
        plan["per_shot_requirements"] = rows
        plan["shots"] = json.loads(json.dumps(rows, ensure_ascii=False))
        for index, role_row in enumerate(plan.get("shot_asset_roles") or []):
            if not isinstance(role_row, dict) or index >= len(rows):
                continue
            role_row["use_product_reference"] = "product" in (
                rows[index].get("required_roles") or []
            )

    generation_mode = str(
        plan.get("generation_mode")
        or (script.get("production") or {}).get("generation_mode")
        or (script.get("execution_plan") or {}).get("generation_mode")
        or script.get("generation_mode")
        or "multi_clip"
    ).strip()
    plan["generation_mode"] = generation_mode
    plan["requirements"] = requirements
    plan["selection_guidance"] = (
        (
            "先选择一位出镜店员或店长，再选择真实门店场景；"
            "确认后才会提交视频生成"
            if person_requirement else ""
        )
        or str(raw_asset_plan.get("selection_guidance") or "").strip()
        or "逐项确认这条脚本要使用的真实参考图；确认后才会提交生成"
    )
    return plan


def _material_selection_from_asset_bindings(
    asset_plan,
    bindings,
    *,
    shot_scene_assignments=None,
):
    """Convert validated dynamic slots into the legacy multi-clip contract."""
    by_kind = {"person": [], "scene": [], "product": []}
    for binding in (bindings or {}).get("bindings") or []:
        kind = str(binding.get("kind") or "").strip()
        asset_id = int(binding.get("asset_id") or 0)
        if kind in by_kind and asset_id > 0:
            by_kind[kind].append(asset_id)

    person_strategy = str(
        (asset_plan.get("person") or {}).get("strategy") or "no_people"
    ).strip()
    scene_strategy = str(
        (asset_plan.get("scene") or {}).get("strategy") or "none"
    ).strip()
    person_asset_id = (
        by_kind["person"][0]
        if person_strategy == "brand_person" and by_kind["person"]
        else None
    )
    scene_asset_id = (
        by_kind["scene"][0]
        if scene_strategy == "store_reference" and by_kind["scene"]
        else None
    )
    required_scene_orders = [
        int(row.get("shot_order") or row.get("order") or 0)
        for row in asset_plan.get("per_shot_requirements") or []
        if isinstance(row, dict)
        and "scene" in (
            row.get("required_roles") or row.get("reference_roles") or []
        )
        and int(row.get("shot_order") or row.get("order") or 0) > 0
    ]
    if shot_scene_assignments is None:
        normalized_shot_scene_assignments = [
            {
                "shot_order": shot_order,
                "scene_asset_id": scene_asset_id,
            }
            for shot_order in required_scene_orders
            if scene_asset_id
        ]
    else:
        normalized_shot_scene_assignments = json.loads(json.dumps(
            shot_scene_assignments, ensure_ascii=False,
        ))
    return normalize_material_selection(asset_plan, {
        "confirmed": True,
        "person_strategy": person_strategy,
        "person_asset_id": person_asset_id,
        "scene_strategy": scene_strategy,
        "scene_asset_id": scene_asset_id,
        "shot_scene_assignments": normalized_shot_scene_assignments,
        "product_asset_id": (
            by_kind["product"][0] if by_kind["product"] else None
        ),
    })


def _ensure_creation_plan(run, preview, selection_contract, adapter):
    plan = next(
        (
            item for item in DB.get("video_plans", [])
            if item.get("creation_run_id") == run["id"]
            and item.get("user_id") == run["user_id"]
            and item.get("status") != "invalidated"
        ),
        None,
    )
    if not plan:
        single_task = (
            (preview.get("asset_plan") or {}).get("generation_mode")
            == "single_task"
        )
        selection_key = (
            "asset_bindings" if single_task else "material_selection"
        )
        response = adapter.api_post(
            "/api/video-plans",
            {
                "creation_run_id": run["id"],
                "preview_id": preview["id"],
                selection_key: selection_contract,
                "model_profile_id": run.get("model_profile_id"),
            },
        )
        plan = next(
            (
                item for item in DB.get("video_plans", [])
                if item.get("id") == response.get("id")
                and item.get("user_id") == run["user_id"]
            ),
            None,
        )
    if not plan:
        raise CreationRunStageError(
            "视频计划未能保存，请重试",
            status=500,
            code="video_plan_missing",
        )
    validate_schema_five_presenter_contract(
        run,
        presenter_mode=plan.get("presenter_mode"),
        person_asset_id=plan.get("person_asset_id"),
    )

    source_policies = []
    asset_rows = (
        (plan.get("asset_plan") or {}).get("per_shot_requirements")
        or (plan.get("asset_plan") or {}).get("shots")
        or []
    )
    for index, shot in enumerate(plan.get("shots") or [], 1):
        shot_order = int(shot.get("order") or index)
        asset_row = next(
            (
                item for item in asset_rows
                if int(item.get("shot_order") or item.get("order") or 0)
                == shot_order
            ),
            {},
        )
        roles = (
            shot.get("reference_roles")
            if isinstance(shot.get("reference_roles"), list)
            else []
        )
        source_policy = (
            shot.get("source_policy")
            or asset_row.get("source_policy")
            or (
                "exact_store_photo"
                if "scene" in roles else "generated_world"
            )
        )
        shot["source_policy"] = source_policy
        source_policies.append({
            "shot_order": shot_order,
            "source_policy": source_policy,
        })
    # P0 uses the existing local-campaign planner, but fidelity is now a
    # per-shot contract. Exit condition: each native content-mode planner
    # declares its own source policy while building the shot.
    plan["scene_fidelity_mode"] = "per_shot"
    single_task = plan.get("generation_mode") == "single_task"
    if single_task:
        plan["postprocess_mode"] = "provider_passthrough"
        plan["edit_plan"] = None
        plan["edit_plan_version"] = None
    else:
        script_json = preview.get("script_json") or {}
        script_postprocess = (
            dict(script_json.get("postprocess"))
            if isinstance(script_json.get("postprocess"), dict)
            else {}
        )
        # CreationRun has no controlled local BGM library/resolver yet.  Keep
        # the requested mood for future selection, but never hand an unresolved
        # track ID to the composer.
        script_postprocess["bgm_track_id"] = None
        plan["edit_plan"] = build_edit_plan(
            plan.get("shots") or [],
            script_postprocess,
            script_json.get("offer_snapshot"),
        )
        plan["edit_plan_version"] = plan["edit_plan"].get("version")
    plan["creation_run_id"] = run["id"]
    with LOCK:
        run["video_plan_id"] = plan["id"]
        run["edit_plan_version"] = plan["edit_plan_version"]
        run["storyboard_version"] = plan.get("storyboard_version")
        run["source_policy_by_shot"] = source_policies
        snapshot_key = (
            "asset_bindings_snapshot"
            if single_task else "material_selection_snapshot"
        )
        run[snapshot_key] = json.loads(json.dumps(
            selection_contract, ensure_ascii=False,
        ))
        run["updated_at"] = now()
        save_db(DB)
    return plan


def prepare_group_buy_quick_materials(run, user, asset_plan):
    """Reuse the three bindings confirmed before a quick-template run."""
    validate_massage_quick_template_visual_semantics(
        run.get("selected_script_snapshot"),
        asset_plan,
    )
    preset = (run.get("group_buy_preset_context") or {}).get(
        "template_preset"
    ) or {}
    preset_bindings = {
        item.get("slot_id"): item
        for item in preset.get("asset_bindings") or []
        if isinstance(item, dict)
    }
    person_asset_id = int(
        (preset_bindings.get("presenter_person") or {}).get("asset_id") or 0
    )
    room_asset_id = int(
        (preset_bindings.get("service_room") or {}).get("asset_id") or 0
    )
    voice_asset_id = int(
        (preset_bindings.get("reference_voice") or {}).get(
            "voice_asset_id"
        ) or 0
    )
    store = store_by_id(run.get("store_id"))
    if not store:
        raise ValueError("团购引流工作台绑定的门店已失效")
    presenter_selection = resolve_group_buy_quick_presenter_selection(
        store,
        person_asset_id,
    )
    locked_presenter = locked_presenter_asset_for_run(run)
    if (
        presenter_selection["mode"] != run.get("presenter_mode")
        or not locked_presenter
        or locked_presenter.get("id") != person_asset_id
    ):
        raise CreationRunStageError(
            "自动模板人物与创建时锁定内容不一致，请重新创建任务",
            409,
            code="presenter_contract_mismatch",
        )
    validate_massage_quick_template_assets(
        user_id=user["id"],
        store=store,
        assets=DB.get("assets", []),
        voice_assets=DB.get("voice_assets", []),
        person_asset_id=person_asset_id,
        service_room_asset_id=room_asset_id,
        voice_asset_id=voice_asset_id,
    )
    create_voice_asset_service().select_voice_asset(
        user_id=user["id"],
        store_id=store["id"],
        voice_asset_id=voice_asset_id,
    )

    used_kinds = set()
    raw_bindings = []
    for requirement in asset_plan.get("requirements") or []:
        if not isinstance(requirement, dict):
            continue
        allowed = set(requirement.get("allowed_asset_kinds") or [])
        required = requirement.get("required") is not False
        count = max(1, int(requirement.get("count") or 1))
        asset_id = None
        kind = None
        if "person" in allowed and "person" not in used_kinds:
            asset_id = person_asset_id
            kind = "person"
        elif "scene" in allowed and "scene" not in used_kinds:
            asset_id = room_asset_id
            kind = "scene"
        if required and (not asset_id or count != 1):
            raise ValueError(
                "当前脚本产生了自动模板之外的素材需求，请返回 AI 共创处理"
            )
        if asset_id:
            used_kinds.add(kind)
            raw_bindings.append({
                "requirement_id": requirement.get("requirement_id"),
                "asset_id": asset_id,
            })
    if not {"person", "scene"}.issubset(used_kinds):
        raise ValueError("自动模板脚本没有正确使用店长和护理室素材")

    normalized_bindings = normalize_asset_bindings(
        asset_plan,
        {"confirmed": True, "bindings": raw_bindings},
        assets=DB.get("assets", []),
        store_id=run.get("store_id"),
        max_reference_images=model_profile_for_id(
            run.get("model_profile_id")
        ).get("max_reference_images", 1),
    )
    single_task = asset_plan.get("generation_mode") == "single_task"
    selection_contract = (
        normalized_bindings
        if single_task else
        _material_selection_from_asset_bindings(
            asset_plan,
            normalized_bindings,
        )
    )
    prepared_roles = _prepare_creation_role_references(
        run,
        {"version": 1, "roles": []},
        normalized_bindings,
    )
    role_snapshot, created_records, created_targets = (
        _materialize_creation_role_references(run, user, prepared_roles)
    )
    if created_records or created_targets:
        raise RuntimeError("声音素材复用不应创建临时音频副本")
    return normalized_bindings, selection_contract, role_snapshot


def process_creation_run(run_id):
    """Advance one persisted creation run through the existing official chain."""
    run = _creation_run_by_id(run_id)
    if not run:
        return
    user = next(
        (
            item for item in DB.get("users", [])
            if item.get("id") == run.get("user_id")
            and item.get("enabled", True)
        ),
        None,
    )
    if not user:
        _persist_creation_run(
            run,
            "failed",
            error_code="account_unavailable",
            error_message="商家账号当前不可用",
            retryable_stage=None,
        )
        return
    adapter = _InternalWorkflowHandler(user)
    try:
        if run.get("job_id"):
            with LOCK:
                sync_creation_run_with_job(run)
            return
        if _creation_run_cancelled(run) or run.get("status") in (
            "success", "cancelled", "scripts_ready", "awaiting_script_edit",
            "awaiting_materials", "awaiting_confirmation",
        ):
            return
        person_asset = None
        cocreate_return_path = (
            f"/group-buy/ai/{run.get('group_buy_cocreate_session_id')}"
            if run.get("source_type") == "group_buy_workspace"
            and run.get("group_buy_mode") == "ai_co_create"
            and run.get("group_buy_cocreate_session_id")
            else "/create"
        )
        if (
            run.get("content_mode") == "boss_talk"
            and run.get("presenter_mode") in ("own", "platform")
        ):
            try:
                person_asset = locked_presenter_asset_for_run(run)
            except CreationRunStageError as exc:
                _persist_creation_run(
                    run,
                    "awaiting_materials",
                    error_code=exc.code,
                    error_message=str(exc),
                    retryable_stage=None,
                    required_action={
                        "type": "configure_presenter",
                        "message": str(exc),
                        "path": (
                            "/assets?kind=person&returnTo="
                            + cocreate_return_path
                        ),
                    },
                )
                return
            if not person_asset:
                _persist_creation_run(
                    run,
                    "awaiting_materials",
                    required_action={
                        "type": "configure_presenter",
                        "message": "所选人物已失效，请重新创建任务",
                        "path": (
                            "/assets?kind=person&returnTo="
                            + cocreate_return_path
                        ),
                    },
                )
                return
        confirmed_cocreate = bool(
            run.get("source_type") == "group_buy_workspace"
            and run.get("group_buy_mode") == "ai_co_create"
            and run.get("group_buy_cocreate_session_id")
            and run.get("selection_confirmed") is True
            and run.get("selected_script_snapshot")
            and run.get("idea_record_id")
        )
        if confirmed_cocreate:
            if script_snapshot_hash(run["selected_script_snapshot"]) != str(
                run.get("selected_script_hash") or ""
            ):
                raise CreationRunStageError(
                    "共创确认脚本快照校验失败，请重新确认",
                    status=409,
                    code="cocreate_script_snapshot_invalid",
                )
            record = _ensure_creation_scripts(run, user, adapter)
            if not record:
                raise CreationRunStageError(
                    "共创确认脚本记录已失效",
                    status=409,
                    code="cocreate_script_record_missing",
                )
            selected_index = int(run.get("selected_script_index") or 0)
        else:
            _persist_creation_run(
                run,
                "generating_scripts",
                error_code=None,
                error_message=None,
                retryable_stage=None,
                required_action=None,
            )
            if _creation_run_cancelled(run):
                return
            record = _ensure_creation_scripts(run, user, adapter)
            if not record:
                return
            if _creation_run_cancelled(run):
                return
            # A merchant may select the first ready candidate while this
            # coordinator is blocked waiting for the rest of the batch.  The
            # selection transaction moves the run to this waiting state; do not
            # let the older coordinator continue into materials afterward.
            with LOCK:
                if (
                    _creation_run_cancelled(run)
                    or run.get("status") == "awaiting_script_edit"
                ):
                    return
                update_creation_run(run, "selecting_script")
                save_db(DB)
            selected_index = _select_creation_script(run, record)
            if _creation_run_cancelled(run):
                return
            if (
                run.get("mode") == "scripts_first"
                and not run.get("selection_confirmed")
            ):
                _persist_creation_run(
                    run,
                    "scripts_ready",
                    required_action={
                        "type": "select_script",
                        "recommended_script_index": selected_index,
                        "message": "3 条脚本已准备好，请选择一条继续成片",
                    },
                )
                return

        _persist_creation_run(run, "resolving_assets", required_action=None)
        if _creation_run_cancelled(run):
            return
        preview = _ensure_creation_preview(
            run, record, selected_index, adapter,
        )
        if _creation_run_cancelled(run):
            return
        asset_plan = _creation_asset_plan_for_selection(preview)
        single_task = asset_plan.get("generation_mode") == "single_task"
        with LOCK:
            if _creation_run_cancelled(run):
                return
            run["asset_plan_snapshot"] = json.loads(json.dumps(
                asset_plan,
                ensure_ascii=False,
            ))
            preview["asset_plan"] = json.loads(json.dumps(
                asset_plan,
                ensure_ascii=False,
            ))
            run["updated_at"] = now()
            save_db(DB)
        quick_template_run = (
            run.get("source_type") == "group_buy_workspace"
            and run.get("group_buy_mode") == "massage_template"
        )
        if quick_template_run:
            try:
                (
                    quick_bindings,
                    selection_contract,
                    quick_role_references,
                ) = prepare_group_buy_quick_materials(
                    run,
                    user,
                    asset_plan,
                )
                with LOCK:
                    run["asset_bindings_snapshot"] = json.loads(json.dumps(
                        quick_bindings,
                        ensure_ascii=False,
                    ))
                    run["role_references_snapshot"] = json.loads(json.dumps(
                        quick_role_references,
                        ensure_ascii=False,
                    ))
                    if not single_task:
                        run["material_selection_snapshot"] = json.loads(
                            json.dumps(
                                selection_contract,
                                ensure_ascii=False,
                            )
                        )
                    bind_creation_run_presenter(run, quick_bindings)
                    run["updated_at"] = now()
                    save_db(DB)
            except (
                CreationRunStageError,
                GroupBuyWorkspaceError,
                VoiceAssetError,
                TypeError,
                ValueError,
            ) as exc:
                _persist_creation_run(
                    run,
                    "awaiting_materials",
                    error_code=(
                        exc.code
                        if isinstance(exc, (
                            CreationRunStageError,
                            GroupBuyWorkspaceError,
                        ))
                        else "group_buy_quick_materials_invalid"
                    ),
                    error_message=str(exc),
                    retryable_stage=None,
                    required_action={
                        "type": "review_group_buy_template",
                        "message": str(exc),
                        "path": "/group-buy",
                    },
                )
                return
        elif run.get("content_mode") == "ai_micro_story":
            selection_contract = {
                "confirmed": True,
                "person_strategy": "generated_character",
                "person_asset_id": None,
                "scene_strategy": "generated_world",
                "scene_asset_id": None,
                "shot_scene_assignments": [],
                "product_asset_id": None,
            }
        else:
            selection_contract = (
                run.get("asset_bindings_snapshot")
                if single_task else
                run.get("material_selection_snapshot")
            )
        if _creation_run_cancelled(run):
            return
        if not selection_contract:
            materials_path = (
                f"/group-buy/ai/{run.get('group_buy_cocreate_session_id')}"
                if confirmed_cocreate
                else "/create/production"
            )
            _persist_creation_run(
                run,
                "awaiting_materials",
                error_code=None,
                error_message=None,
                retryable_stage=None,
                required_action={
                    "type": "select_materials",
                    "message": (
                        "请先逐项选择并确认这条脚本要使用的参考图；"
                        "确认前不会提交视频生成"
                    ),
                    "path": materials_path,
                },
            )
            return

        _persist_creation_run(run, "planning_video")
        if _creation_run_cancelled(run):
            return
        while True:
            try:
                plan = _ensure_creation_plan(
                    run, preview, selection_contract, adapter,
                )
                break
            except CreationRunStageError as exc:
                auto_retry_count = int(
                    run.get("planning_auto_retry_count") or 0
                )
                if (
                    run.get("source_type") == "script_import"
                    and exc.code == "storyboard_generation_failed"
                    and auto_retry_count < 1
                ):
                    _persist_creation_run(
                        run,
                        "planning_video",
                        planning_auto_retry_count=auto_retry_count + 1,
                        error_code=None,
                        error_message=None,
                        retryable_stage=None,
                        required_action=None,
                    )
                    continue
                raise
        if _creation_run_cancelled(run):
            return
        coin_cost = int(
            plan.get("coin_cost")
            if plan.get("coin_cost") is not None
            else video_coin_cost_for_duration(plan.get("target_duration"))
        )
        max_video_cost = int(
            (run.get("billing_authorization") or {}).get(
                "max_video_coin_cost", 0,
            ) or 0
        )
        if max_video_cost < coin_cost:
            _persist_creation_run(
                run,
                "awaiting_confirmation",
                coin_cost_snapshot=coin_cost,
                required_action={
                    "type": "confirm_cost",
                    "stage": "video",
                    "coin_cost": coin_cost,
                    "message": (
                        f"生成视频需要 {coin_cost} {BILLING_NAME}，确认后继续"
                    ),
                },
            )
            return
        if int(user.get("coin_balance", 0)) < coin_cost:
            _persist_creation_run(
                run,
                "failed",
                coin_cost_snapshot=coin_cost,
                error_code="insufficient_balance",
                error_message=f"{BILLING_NAME}余额不足，请先充值",
                retryable_stage="submit_video",
                required_action={
                    "type": "recharge",
                    "message": f"{BILLING_NAME}余额不足，请先充值",
                    "path": "/billing",
                },
            )
            return

        _persist_creation_run(
            run,
            "submitting",
            coin_cost_snapshot=coin_cost,
            required_action=None,
        )
        if _creation_run_cancelled(run):
            return
        # The last cancellation gate and Job creation share LOCK.  Either the
        # cancel endpoint wins and no charged Job is created, or Job creation
        # wins and cancellation evaluates that concrete Job before any worker
        # can submit a supplier request.
        with LOCK:
            if _creation_run_cancelled(run):
                return
            existing_job = next(
                (
                    item for item in DB.get("jobs", [])
                    if item.get("plan_id") == plan["id"]
                    and item.get("user_id") == user["id"]
                ),
                None,
            )
            job_response = (
                existing_job
                if existing_job else
                adapter.api_post(
                    "/api/video-jobs",
                    {
                        "plan_id": plan["id"],
                        "model_profile_id": run.get("model_profile_id"),
                        "creation_run_id": run["id"],
                    },
                )
            )
            job_id = int((job_response or {}).get("id") or 0)
            if not job_id:
                raise CreationRunStageError(
                    "视频任务未能提交，请重试",
                    status=500,
                    code="video_job_missing",
                )
            _persist_creation_run(
                run,
                "submitted",
                job_id=job_id,
                error_code=None,
                error_message=None,
                retryable_stage=None,
            )
    except (CreationRunStageError, ScriptSelectionError, ValueError) as exc:
        live = _creation_run_by_id(run_id)
        if not live or live.get("status") in (
            "success", "cancelled", "scripts_ready",
            "awaiting_materials", "awaiting_confirmation",
        ):
            return
        internal_planning_failure = (
            live.get("source_type") == "script_import"
            and str(live.get("status") or "") == "planning_video"
            and getattr(exc, "code", None)
            in {
                "storyboard_generation_failed",
                "storyboard_input_invalid",
            }
        )
        failure_payload = (
            getattr(exc, "payload", {})
            if isinstance(getattr(exc, "payload", {}), dict)
            else {}
        )
        planning_diagnostic = (
            failure_payload.get("diagnostic")
            if getattr(exc, "code", None)
            == "storyboard_generation_failed"
            and isinstance(failure_payload.get("diagnostic"), dict)
            else None
        )
        _persist_creation_run(
            live,
            "failed",
            error_code=getattr(exc, "code", None) or "creation_stage_failed",
            error_message=str(exc)[:300],
            retryable_stage=str(live.get("status") or "creation"),
            required_action=(
                None
                if internal_planning_failure else
                {
                    "type": "retry",
                    "message": "可以从失败步骤继续重试",
                }
            ),
            planning_diagnostic=planning_diagnostic,
        )
        if internal_planning_failure:
            try:
                _sync_script_import_queue_after_planning_failure(live["id"])
            except Exception as sync_exc:
                print(
                    f"[script-import] run {live.get('id')} "
                    "分镜失败后推进队列失败："
                    f"{str(sync_exc)[:200]}",
                    file=sys.stderr,
                )
    except Exception as exc:
        live = _creation_run_by_id(run_id)
        if live:
            internal_planning_failure = (
                live.get("source_type") == "script_import"
                and str(live.get("status") or "") == "planning_video"
            )
            _persist_creation_run(
                live,
                "failed",
                error_code="internal_creation_error",
                error_message="一键成片暂时未完成，请重试",
                internal_error=str(exc)[:300],
                retryable_stage=str(live.get("status") or "creation"),
                required_action=(
                    None
                    if internal_planning_failure else
                    {
                        "type": "retry",
                        "message": "可以从失败步骤继续重试",
                    }
                ),
            )
            if internal_planning_failure:
                try:
                    _sync_script_import_queue_after_planning_failure(
                        live["id"],
                    )
                except Exception as sync_exc:
                    print(
                        f"[script-import] run {live.get('id')} "
                        "分镜异常后推进队列失败："
                        f"{str(sync_exc)[:200]}",
                        file=sys.stderr,
                    )


def resume_incomplete_creation_runs():
    """Recover persisted coordinators after jobs and batches are loaded."""
    for run in list(DB.get("creation_runs", [])):
        if run.get("job_id"):
            with LOCK:
                sync_creation_run_with_job(run)
            continue
        if run.get("status") in CREATION_RUN_RUNNING_STATUSES:
            start_creation_run(
                run["id"],
                advance=process_creation_run,
                runtime_scope_key=RUNTIME_SCOPE_TOKEN,
            )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8787"))
    print(f"\n  光影矩阵 AI 短视频 MVP → http://127.0.0.1:{port}\n")
    threading.Thread(
        target=backfill_success_job_covers,
        name="job-cover-backfill",
        daemon=True,
    ).start()
    resume_incomplete_jobs()
    resume_incomplete_creation_runs()
    resume_incomplete_script_import_batches()
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
