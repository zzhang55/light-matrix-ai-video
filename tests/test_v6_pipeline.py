import base64
import io
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from tests._server_test_runtime import reset_server_state, server
from services.asset_storage_service import AssetStorageError, AssetStorageService
from services.static_files import resolve_static_file
from services.ad_script_generator_service import (
    CAMPAIGN_SCRIPT_ROUTES,
    NO_PERSON_VISIBLE_IDEA_FIELDS,
    NO_PERSON_VISUAL_TERMS,
    _duration_profile,
    _fallback,
    _fallback_creative_ideas,
    _fallback_ideas,
    _validate_ideas,
    customize_ad_idea,
    generate_ad_script,
    generate_campaign_script_candidate,
)
from services.legacy_script_planner import _fallback_content


PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z3F8AAAAASUVORK5CYII="
)


class FakeServerTOSStorage:
    def __init__(self):
        self.uploaded = []
        self.deleted = []
        self.fail_upload = False
        self.fail_delete = False
        self.fail_delete_keys = set()

    def upload_bytes(self, raw, object_key, content_type):
        if self.fail_upload:
            raise AssetStorageError("模拟 TOS 上传失败")
        self.uploaded.append((object_key, bytes(raw), content_type))
        return {
            "key": object_key,
            "size": len(raw),
            "content_type": content_type,
            "etag": "fake-etag",
        }

    def delete_object(self, object_key):
        if self.fail_delete or object_key in self.fail_delete_keys:
            raise AssetStorageError("模拟 TOS 删除失败")
        self.deleted.append(object_key)
        return True


def fake_asset_storage_service(fake):
    return AssetStorageService(tos_storage_factory=lambda: fake)


class V6PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.base_url = f"http://127.0.0.1:{cls.httpd.server_port}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        reset_server_state()
        self.original_generate_ideas = server.generate_ad_ideas
        self.original_diagnose_text_model = server.diagnose_text_model

    def tearDown(self):
        server.generate_ad_ideas = self.original_generate_ideas
        server.diagnose_text_model = self.original_diagnose_text_model

    def request(self, path, method="GET", body=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))

    def login(self):
        return self.request("/api/auth/login", "POST", {"account": "meili001", "password": "123456"})["token"]

    def login_admin(self):
        return self.request("/api/auth/login", "POST", {"account": "admin", "password": "admin123"})["token"]

    def test_react_is_the_only_frontend_and_spa_fallback_is_served(self):
        for path in (
            "/",
            "/react/",
            "/react/dashboard",
            "/react/templates/use",
            "/react/templates/scripts",
            "/react/templates/production",
        ):
            with urllib.request.urlopen(self.base_url + path, timeout=5) as response:
                html = response.read().decode("utf-8")
                self.assertEqual(response.geturl().split(self.base_url)[-1], "/react/" if path == "/" else path)
            self.assertIn('<div id="root"></div>', html)
            self.assertIn("光影矩阵", html)
        self.assertFalse((server.PUBLIC / "app.js").exists())
        self.assertFalse((server.PUBLIC / "index.html").exists())

    def test_extracted_security_helpers_hide_prompts_and_verify_passwords(self):
        stored = server.password_hash("secret-pass")
        self.assertTrue(server.verify_password("secret-pass", stored))
        self.assertFalse(server.verify_password("wrong", stored))
        public = server._redact_prompt_fields({"prompt": "secret", "nested": [{"negative_prompt": "secret", "safe": 1}]})
        self.assertEqual(public, {"nested": [{"safe": 1}]})

    def test_static_resolver_does_not_escape_public_or_data_roots(self):
        self.assertIsNone(resolve_static_file("/../server.py", server.PUBLIC, server.UPLOADS, server.VIDEOS))
        self.assertIsNone(resolve_static_file("/data/uploads/../db.json", server.PUBLIC, server.UPLOADS, server.VIDEOS))
        self.assertEqual(
            resolve_static_file("/react/unknown-route", server.PUBLIC, server.UPLOADS, server.VIDEOS),
            server.PUBLIC / "react" / "index.html",
        )
        self.assertIsNone(resolve_static_file("/react/assets/missing.js", server.PUBLIC, server.UPLOADS, server.VIDEOS))

    def test_missing_react_asset_is_not_returned_as_cached_html(self):
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(self.base_url + "/react/assets/missing.js", timeout=5)
        self.assertEqual(raised.exception.code, 404)
        raised.exception.close()

    def test_double_click_launcher_checks_the_react_entry(self):
        launcher = (server.ROOT / "OPEN.command").read_text("utf-8")
        self.assertIn('http://127.0.0.1:${port}/react/', launcher)
        self.assertNotIn('curl -fsS --max-time 1 "http://127.0.0.1:${port}/"', launcher)

    def test_admin_text_model_diagnostic_is_saved_without_secrets(self):
        server.diagnose_text_model = lambda: {
            "status": "healthy", "request_id": "local-trace", "attempt_id": "local-trace-1",
            "attempt_count": 1, "provider": "volcengine", "base_url": "https://example.test/api/v3",
            "model": "test-model", "timeout_seconds": 10, "max_attempts": 1,
            "elapsed_ms": 12, "http_status": 200, "provider_request_id": "provider-trace",
            "error_category": None, "retryable": False, "sample_valid": True,
        }
        response = self.request("/api/admin/text-model/diagnose", "POST", {}, self.login_admin())

        diagnostic = response["diagnostic"]
        self.assertEqual(diagnostic["status"], "healthy")
        self.assertEqual(diagnostic["request_id"], "local-trace")
        self.assertNotIn("api_key", diagnostic)
        self.assertEqual(len(server.DB["text_model_diagnostics"]), 1)

    def test_new_merchant_store_has_platform_presenters_without_restart(self):
        token = self.login()
        store = self.request("/api/stores", "POST", {
            "name": "现场新门店",
            "industry": "美业",
        }, token)

        items = self.request("/api/assets", token=token)["items"]
        presenters = [item for item in items if item.get("is_platform_asset")]
        self.assertEqual(len(presenters), len(server.PLATFORM_PEOPLE))
        self.assertEqual({item["store_id"] for item in presenters}, {store["id"]})
        self.assertEqual(
            {item["name"] for item in presenters},
            {person["name"] for person in server.PLATFORM_PEOPLE},
        )
        self.assertEqual(len({item["id"] for item in presenters}), len(server.PLATFORM_PEOPLE))

        # The shared startup/live helper is idempotent.
        self.assertFalse(server.ensure_platform_assets_for_store(server.DB, store))
        self.assertEqual(
            len([item for item in server.DB["assets"] if item.get("store_id") == store["id"]]),
            len(server.PLATFORM_PEOPLE),
        )

    def test_duplicate_store_create_reuses_existing_same_name_and_city(self):
        token = self.login()
        first = self.request("/api/stores", "POST", {
            "name": "宝妈部落",
            "city": "武汉",
            "industry": "产后康复",
        }, token)
        store_count = len([
            item for item in server.DB["stores"]
            if item.get("user_id") == first["user_id"]
        ])
        asset_count = len([
            item for item in server.DB["assets"]
            if item.get("store_id") == first["id"]
        ])

        replay = self.request("/api/stores", "POST", {
            "name": " 宝妈 部落 ",
            "city": "武 汉",
            "industry": "按摩推拿",
        }, token)

        self.assertEqual(replay["id"], first["id"])
        self.assertTrue(replay["reused_existing"])
        self.assertEqual(len([
            item for item in server.DB["stores"]
            if item.get("user_id") == first["user_id"]
        ]), store_count)
        self.assertEqual(len([
            item for item in server.DB["assets"]
            if item.get("store_id") == first["id"]
        ]), asset_count)
        merchant = next(
            item for item in server.DB["users"]
            if item.get("id") == first["user_id"]
        )
        self.assertEqual(merchant["active_store_id"], first["id"])

    def test_store_profile_accepts_long_term_campaign_facts(self):
        token = self.login()
        saved = self.request("/api/store", "PUT", {
            "business_district": "光谷软件园",
            "address": "关山大道 88 号",
            "store_features": ["临地铁", "独立项目房", "临地铁", ""],
            "professional_strengths": ["10 年手法经验"],
            "environment_strengths": ["安静整洁"],
            "target_customers": ["久坐上班族"],
            "default_cta": "点击团购先囤再约",
            "forbidden_claims": ["治愈肩颈"],
        }, token)
        self.assertEqual(saved["business_district"], "光谷软件园")
        self.assertEqual(saved["store_features"], ["临地铁", "独立项目房"])
        self.assertEqual(saved["forbidden_claims"], ["治愈肩颈"])

        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.request("/api/store", "PUT", {
                "target_customers": "久坐上班族",
            }, token)
        self.assertEqual(raised.exception.code, 400)
        raised.exception.close()

    def test_store_offer_crud_is_scoped_and_archive_is_idempotent(self):
        token = self.login()
        offer = self.request("/api/store-offers", "POST", {
            "name": "肩颈舒缓套餐",
            "platforms": ["douyin", "meituan"],
            "original_price": "298.00",
            "deal_price": "99.00",
            "service_items": ["肩颈放松 60 分钟"],
            "service_duration": "60 分钟",
            "benefits": ["赠热敷 10 分钟"],
            "target_customers": ["久坐上班族"],
            "selling_points": ["手法流程清晰"],
            "usage_limits": "需提前预约",
            "validity_text": "以团购页为准",
            "default_cta": "点击团购先囤再约",
        }, token)
        self.assertEqual(offer["deal_price"], "99.00")
        self.assertEqual(
            self.request("/api/store-offers", token=token)["items"][0]["id"],
            offer["id"],
        )

        second_store = self.request("/api/stores", "POST", {
            "name": "第二门店",
            "industry": "养生馆",
        }, token)
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.request(f"/api/store-offers/{offer['id']}", token=token)
        self.assertEqual(raised.exception.code, 404)
        raised.exception.close()

        self.request("/api/stores/1/switch", "POST", {}, token)
        archived = self.request(
            f"/api/store-offers/{offer['id']}", "DELETE", token=token,
        )
        replay = self.request(
            f"/api/store-offers/{offer['id']}", "DELETE", token=token,
        )
        self.assertEqual(archived["offer"]["status"], "archived")
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(self.request("/api/store-offers", token=token)["items"], [])
        self.assertEqual(
            self.request("/api/store-offers?status=archived", token=token)["items"][0]["id"],
            offer["id"],
        )
        self.assertNotEqual(second_store["id"], 1)

    def test_offer_organize_parses_components_without_inferred_total(self):
        token = self.login()
        samples = (
            (
                "60分钟全身传统推拿➕20分钟草本热敷",
                (("全身传统推拿", "60分钟"), ("草本热敷", "20分钟")),
            ),
            (
                "10分钟精油经络开穴，20分钟手工三伏专用艾灸",
                (("精油经络开穴", "10分钟"), ("手工三伏专用艾灸", "20分钟")),
            ),
        )
        for source_text, expected in samples:
            with self.subTest(source_text=source_text), patch.object(
                server,
                "text_chat_json",
                side_effect=ValueError("force deterministic parser"),
            ):
                organized = self.request(
                    "/api/store-offers/organize",
                    "POST",
                    {"text": source_text},
                    token,
                )
            self.assertEqual(organized["source_text"], source_text)
            self.assertEqual(
                tuple(
                    (item["name"], item["duration_text"])
                    for item in organized["components"]
                ),
                expected,
            )
            self.assertEqual(organized["service_duration"], "")
            self.assertEqual(organized["confirmed_total_duration"], "")
            self.assertNotIn("80分钟", json.dumps(organized, ensure_ascii=False))
        self.assertEqual(server.DB["store_offers"], [])

    def test_structured_offer_confirmation_preserves_source_and_versions(self):
        token = self.login()
        source_text = "60分钟全身传统推拿➕20分钟草本热敷"
        with patch.object(
            server,
            "text_chat_json",
            side_effect=ValueError("force deterministic parser"),
        ):
            draft = self.request(
                "/api/store-offers/organize",
                "POST",
                {"text": source_text},
                token,
            )
        payload = {
            **draft,
            "components_confirmed": True,
            "platforms": ["douyin", "meituan"],
        }
        created = self.request(
            "/api/store-offers",
            "POST",
            payload,
            token,
        )
        self.assertEqual(created["version"], 1)
        self.assertEqual(created["source_text"], source_text)
        self.assertEqual(len(created["components"]), 2)
        self.assertEqual(created["service_duration"], "")

        updated_source = "60分钟全身传统推拿➕20分钟草本热敷➕10分钟肩颈放松"
        payload.update({
            "source_text": updated_source,
            "components": [
                *created["components"],
                {
                    "component_id": "component_3",
                    "name": "肩颈放松",
                    "duration_text": "10分钟",
                    "source_text": "10分钟肩颈放松",
                },
            ],
            "version": 99,
        })
        updated = self.request(
            f"/api/store-offers/{created['id']}",
            "PUT",
            payload,
            token,
        )
        self.assertEqual(updated["id"], created["id"])
        self.assertEqual(updated["version"], 2)
        self.assertEqual(updated["source_text"], updated_source)
        self.assertEqual(len(updated["components"]), 3)
        self.assertEqual(updated["service_duration"], "")

    def test_offer_with_multiple_package_markers_must_be_split(self):
        token = self.login()
        source_text = "套餐一：60分钟传统推拿；套餐二：20分钟艾灸"
        with patch.object(
            server,
            "text_chat_json",
            side_effect=ValueError("force deterministic parser"),
        ):
            draft = self.request(
                "/api/store-offers/organize",
                "POST",
                {"text": source_text},
                token,
            )
        self.assertTrue(draft["requires_split_confirmation"])
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.request(
                "/api/store-offers",
                "POST",
                {
                    **draft,
                    "components_confirmed": True,
                    "platforms": ["douyin", "meituan"],
                },
                token,
            )
        self.assertEqual(raised.exception.code, 400)
        raised.exception.close()
        self.assertEqual(server.DB["store_offers"], [])

    def test_campaign_fallback_generates_five_fact_locked_full_scripts(self):
        store = {
            "name": "光谷舒缓馆",
            "industry": "养生馆",
            "city": "武汉",
            "business_district": "光谷软件园",
            "main_project": "肩颈舒缓",
            "environment_strengths": ["独立安静项目房"],
            "professional_strengths": ["服务流程清楚"],
            "target_customers": ["久坐上班族"],
            "default_cta": "点开视频下方团购链接看详情",
        }
        offer = {
            "id": 8,
            "name": "肩颈舒缓 60 分钟",
            "platforms": ["douyin"],
            "original_price": "298.00",
            "deal_price": "99.00",
            "service_items": ["肩颈舒缓"],
            "service_duration": "60 分钟",
            "benefits": ["赠热敷 10 分钟"],
            "target_customers": ["久坐上班族"],
            "selling_points": ["流程清楚"],
            "default_cta": "点开视频下方团购链接看详情",
        }
        candidates = []
        with patch(
            "services.ad_script_generator_service.llm_config",
            return_value={"api_key": ""},
        ):
            for route in CAMPAIGN_SCRIPT_ROUTES:
                candidate, source, warning = generate_campaign_script_candidate(
                    store,
                    offer,
                    "douyin",
                    ["deal", "environment", "trust"],
                    "吸引光谷附近上班族",
                    route["route_id"],
                )
                self.assertEqual(source, "fallback")
                self.assertIn("本地团购引流脚本", warning)
                script = candidate["script_json"]
                self.assertEqual(script["duration"], 20)
                self.assertEqual(
                    [shot["duration"] for shot in script["shots"]],
                    [7, 7, 6],
                )
                self.assertIn("99.00元", script["shots"][1]["dialogue"])
                self.assertIn("团购", script["shots"][2]["dialogue"])
                self.assertNotIn("抖音", script["shots"][2]["dialogue"])
                self.assertNotIn("美团", script["shots"][2]["dialogue"])
                self.assertNotIn("视频下方", script["shots"][2]["dialogue"])
                self.assertEqual(script["offer_snapshot"]["deal_price"], "99.00")
                candidates.append(candidate)
        self.assertEqual(len(candidates), 5)
        self.assertEqual(
            {item["route_id"] for item in candidates},
            {route["route_id"] for route in CAMPAIGN_SCRIPT_ROUTES},
        )
        self.assertEqual(len({item["title"] for item in candidates}), 5)

    def test_script_batch_generates_five_full_scripts_and_preview_skips_second_llm(self):
        token = self.login()
        self.request("/api/store", "PUT", {
            "name": "光谷舒缓馆",
            "industry": "养生馆",
            "city": "武汉",
            "business_district": "光谷软件园",
            "main_project": "肩颈舒缓",
            "environment_strengths": ["独立安静项目房"],
            "professional_strengths": ["服务流程清楚"],
            "target_customers": ["久坐上班族"],
            "default_cta": "点开视频下方团购链接看详情",
            "store_features": [],
            "forbidden_claims": [],
        }, token)
        offer = self.request("/api/store-offers", "POST", {
            "name": "肩颈舒缓 60 分钟",
            "platforms": ["douyin"],
            "original_price": "298.00",
            "deal_price": "99.00",
            "service_items": ["肩颈舒缓"],
            "service_duration": "60 分钟",
            "benefits": ["赠热敷 10 分钟"],
            "target_customers": ["久坐上班族"],
            "selling_points": ["流程清楚"],
            "usage_limits": "需提前预约",
            "validity_text": "以团购页为准",
            "default_cta": "点开视频下方团购链接看详情",
        }, token)

        def fallback_candidate(*args, **kwargs):
            with patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": ""},
            ):
                return generate_campaign_script_candidate(*args, **kwargs)

        with patch.object(
            server,
            "generate_campaign_script_candidate",
            side_effect=fallback_candidate,
        ):
            goal_states_before = json.loads(json.dumps(
                server.DB["idea_goal_states"], ensure_ascii=False,
            ))
            started = self.request("/api/script-batches", "POST", {
                "request_id": "campaign_script_batch_001",
                "offer_id": offer["id"],
                "platform": "douyin",
                "focuses": ["deal", "environment", "trust"],
                "extra_instruction": "吸引光谷附近上班族",
                "initial_batch": True,
                "max_coin_cost": 0,
            }, token)
            self.assertEqual(started["batch"]["candidate_count"], 5)
            wrong_alias = urllib.request.Request(
                self.base_url + f"/api/ad-idea-batches/{started['batch']['id']}",
                headers={"Authorization": f"Bearer {token}"},
                method="GET",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(wrong_alias, timeout=5)
            self.assertEqual(raised.exception.code, 404)
            raised.exception.close()
            cross_replay = urllib.request.Request(
                self.base_url + "/api/ad-idea-batches",
                data=json.dumps({
                    "request_id": "campaign_script_batch_001",
                }).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(cross_replay, timeout=5)
            self.assertEqual(raised.exception.code, 409)
            raised.exception.close()
            for _ in range(80):
                progress = self.request(
                    f"/api/script-batches/{started['batch']['id']}",
                    token=token,
                )
                if progress["batch"]["status"] not in (
                    "queued", "generating", "validating",
                ):
                    break
                time.sleep(0.02)
            else:
                self.fail("五脚本批次没有在测试时限内完成")

        self.assertEqual(progress["batch"]["status"], "ready_fallback")
        kept = self.request(
            f"/api/script-batches/{started['batch']['id']}/keep-fallback",
            "POST",
            {},
            token,
        )
        record = kept["idea_record"]
        self.assertEqual(
            server.DB["idea_goal_states"],
            goal_states_before,
            "团购脚本批次不能覆盖旧高级创作的选中状态",
        )
        legacy_library = self.request("/api/ad-ideas", token=token)["items"]
        self.assertNotIn(record["id"], [item["id"] for item in legacy_library])
        self.assertEqual(record["flow_type"], "local_campaign")
        self.assertEqual(record["target_duration"], 20)
        self.assertEqual(len(record["ideas_json"]["ideas"]), 5)
        self.assertTrue(all(
            len(item["script_json"]["shots"]) == 3
            for item in record["ideas_json"]["ideas"]
        ))

        replay = self.request("/api/script-batches", "POST", {
            "request_id": "campaign_script_batch_001",
            "offer_id": offer["id"],
            "platform": "douyin",
        }, token)
        self.assertTrue(replay["idempotent_replay"])
        with patch.object(
            server,
            "generate_ad_script",
            side_effect=AssertionError("完整脚本不应再次调用文本模型"),
        ):
            preview = self.request("/api/ad-script-previews", "POST", {
                "store_name": "光谷舒缓馆",
                "industry": "养生馆",
                "city": "武汉",
                "main_offer": offer["name"],
                "video_goal": "store_traffic",
                "presenter_mode": "none",
                "presenter_preference": "none",
                "idea_id": record["id"],
                "idea_index": 0,
                "creation_mode": "standard",
                "target_duration": 20,
            }, token)
        self.assertEqual(preview["flow_type"], "local_campaign")
        self.assertEqual(preview["script_json"]["duration"], 20)
        self.assertEqual(len(preview["script_json"]["shots"]), 3)
        for asset_id, name in ((501, "门头"), (502, "前台"), (503, "项目房")):
            server.DB["assets"].append({
                "id": asset_id,
                "store_id": 1,
                "kind": "scene",
                "name": name,
                "url": f"/data/uploads/campaign-{asset_id}.png",
                "description": name,
                "status": "normal",
                "created_at": server.now(),
            })
        plan = self.request("/api/video-plans", "POST", {
            "preview_id": preview["id"],
            "material_selection": {
                "confirmed": True,
                "person_strategy": "no_people",
                "scene_strategy": "store_reference",
                "scene_asset_id": 501,
                "shot_scene_assignments": [
                    {"shot_order": 1, "scene_asset_id": 501},
                    {"shot_order": 2, "scene_asset_id": 502},
                    {"shot_order": 3, "scene_asset_id": 503},
                ],
            },
        }, token)
        self.assertEqual(plan["scene_fidelity_mode"], "strict_real_source")
        self.assertEqual(plan["scene_asset_ids"], [501, 502, 503])
        self.assertEqual(
            [
                next(
                    asset_id for asset_id in shot["reference_assets"]
                    if asset_id in (501, 502, 503)
                )
                for shot in plan["shots"]
            ],
            [501, 502, 503],
        )

    def test_campaign_and_legacy_initial_script_grants_are_isolated(self):
        server.DB["ad_ideas"].append({
            "id": 901,
            "user_id": 1,
            "store_id": 1,
            "video_goal": "store_traffic",
            "ad_kind": "project",
            "creation_mode": "standard",
            "flow_type": None,
        })
        self.assertFalse(server.initial_idea_batch_available(
            1, 1, "store_traffic", "project", "standard",
        ))
        self.assertTrue(server.initial_idea_batch_available(
            1, 1, "store_traffic", "project", "standard", "local_campaign",
        ))
        server.DB["ad_ideas"].append({
            "id": 902,
            "user_id": 1,
            "store_id": 1,
            "video_goal": "store_traffic",
            "ad_kind": "project",
            "creation_mode": "standard",
            "flow_type": "local_campaign",
        })
        self.assertFalse(server.initial_idea_batch_available(
            1, 1, "store_traffic", "project", "standard", "local_campaign",
        ))

    def test_admin_created_trial_account_has_platform_presenters_on_first_login(self):
        admin_token = self.login_admin()
        created_user = self.request("/api/admin/users", "POST", {
            "account": "trial002",
            "password": "123456",
            "store_name": "新商家试用店",
            "industry": "美业",
            "coin_balance": 22000,
            "quota_total": 10,
        }, admin_token)
        merchant_token = self.request("/api/auth/login", "POST", {
            "account": "trial002",
            "password": "123456",
        })["token"]

        stores = self.request("/api/stores", token=merchant_token)
        items = self.request("/api/assets", token=merchant_token)["items"]
        presenters = [item for item in items if item.get("is_platform_asset")]
        self.assertEqual(stores["active_store_id"], created_user["active_store_id"])
        self.assertEqual(len(presenters), len(server.PLATFORM_PEOPLE))
        self.assertTrue(all(item["store_id"] == stores["active_store_id"] for item in presenters))

    def test_existing_job_keeps_its_store_identity_after_active_store_switch(self):
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        original_store = next(store for store in server.DB["stores"] if store["id"] == 1)
        second_store = {
            "id": 88,
            "user_id": merchant["id"],
            "name": "第二家门店",
            "industry": "美业",
            "main_project": "头皮养护",
            "created_at": server.now(),
        }
        server.DB["stores"].append(second_store)
        merchant["active_store_id"] = second_store["id"]
        job = {
            "id": 89,
            "user_id": merchant["id"],
            "store_id": original_store["id"],
            "template_id": 1,
            "status": "failed",
            "shot_jobs": [],
            "created_at": server.now(),
        }
        server.DB["jobs"].append(job)

        detail = self.request(f"/api/video-jobs/{job['id']}", token=self.login())

        self.assertEqual(detail["store_name"], original_store["name"])

    def test_debugger_cannot_create_store_or_upload_merchant_assets(self):
        token = self.request(
            "/api/auth/login",
            "POST",
            {"account": "debug", "password": "debug123"},
        )["token"]
        for path, body in (
            ("/api/store", {"name": "不应创建"}),
            ("/api/assets/scene", {"image_data": "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode("ascii")}),
        ):
            request = urllib.request.Request(
                self.base_url + path,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
                method="PUT" if path == "/api/store" else "POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 403)
            raised.exception.close()

    def test_asset_list_skips_remote_preflight(self):
        with tempfile.TemporaryDirectory() as upload_dir, \
             patch.object(server, "UPLOADS", Path(upload_dir)), \
             patch.dict(os.environ, {
                 "ASSET_STORAGE_PROVIDER": "local_tunnel",
                 "VOLCENGINE_ASSET_BASE_URL": "https://assets.example.test",
             }, clear=False), \
             patch("services.asset_delivery.preflight_reference") as preflight:
            (Path(upload_dir) / "scene-list.png").write_bytes(PNG_BYTES)
            scene = {
                "id": 91001,
                "store_id": 1,
                "kind": "scene",
                "name": "列表测试场景",
                "url": "/data/uploads/scene-list.png",
                "volcengine_asset_id": "",
                "status": "normal",
            }
            server.DB["assets"].append(scene)

            items = self.request("/api/assets", token=self.login())["items"]

        listed = next(item for item in items if item["id"] == scene["id"])
        preflight.assert_not_called()
        self.assertTrue(listed["delivery"]["ready"])
        self.assertEqual(listed["delivery"]["method"], "local_tunnel")
        self.assertNotIn("reference", listed["delivery"])

    def test_project_and_product_states_are_isolated(self):
        server.generate_ad_ideas = lambda store, ad_kind, object_name, *args: (
            _fallback_ideas(store, "project_ad", ad_kind, object_name), "fallback", "test fallback"
        )
        token = self.login()
        project = self.request("/api/ad-ideas", "POST", {
            "video_goal": "project_ad", "ad_kind": "project", "object_name": "补水护理",
        }, token)
        product = self.request("/api/ad-ideas", "POST", {
            "video_goal": "project_ad", "ad_kind": "product", "object_name": "补水精华",
        }, token)

        project_state = self.request("/api/ad-idea-state?video_goal=project_ad&ad_kind=project", token=token)
        product_state = self.request("/api/ad-idea-state?video_goal=project_ad&ad_kind=product", token=token)
        self.assertEqual(project_state["state"]["idea_record"]["id"], project["id"])
        self.assertEqual(product_state["state"]["idea_record"]["id"], product["id"])

    def test_creative_modules_chat_are_searchable_free_and_tenant_isolated(self):
        token = self.login()
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        starting_balance = merchant["coin_balance"]
        modules = self.request(
            "/api/creative-modules?category=reference_dna&search=%E5%90%8D%E7%94%BB",
            token=token,
        )
        self.assertEqual(self.request("/api/creative-modules", token=token)["total"], 150)
        self.assertTrue(any(item["id"] == "dna-painting-awakens" for item in modules["items"]))

        created_chat = self.request("/api/creative-chats", "POST", {
            "creative_module_ids": ["dna-painting-awakens"],
            "target_duration": 40,
            "object_name": "补水护理",
            "object_description": "先判断，再安排",
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
        }, token)
        chat = created_chat["chat"]
        self.assertEqual(chat["phase"], "ideation")
        self.assertEqual(chat["locked_facts"]["object_name"], "补水护理")
        self.assertIsNone(created_chat["state"]["idea_record_id"])
        self.assertEqual(created_chat["state"]["creative_chat_id"], chat["id"])
        restored_before_idea = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project&creation_mode=creative"
            "&target_duration=40&creative_module_ids=dna-painting-awakens",
            token=token,
        )["state"]
        self.assertEqual(restored_before_idea["creative_chat_id"], chat["id"])

        def fake_turn(store, current, content):
            card = dict(current["creative_card"])
            card["tone"] = "高级、克制、结尾回收画框"
            return "已保留名画苏醒，并把结尾收回画框。", card, "fallback", "test"

        with patch.object(server, "generate_chat_turn", side_effect=fake_turn):
            turn = self.request(f"/api/creative-chats/{chat['id']}/messages", "POST", {
                "content": "结尾更高级",
            }, token)
        fetched = self.request(f"/api/creative-chats/{chat['id']}", token=token)["chat"]
        self.assertEqual(turn["billing"]["coin_cost"], 0)
        self.assertEqual(len(fetched["versions"]), 2)
        self.assertNotEqual(fetched["creative_card"]["tone"], "高级、克制、结尾回收画框")
        self.assertEqual(fetched["pending_card"]["tone"], "高级、克制、结尾回收画框")
        self.assertEqual(fetched["applied_version_id"], 1)
        self.assertEqual(fetched["pending_version_id"], 2)
        applied = self.request(f"/api/creative-chats/{chat['id']}/apply", "POST", {}, token)
        self.assertEqual(applied["creative_card"]["tone"], "高级、克制、结尾回收画框")
        self.assertIsNone(applied["pending_card"])
        self.assertEqual(applied["version"]["status"], "applied")
        restored = self.request(
            f"/api/creative-chats/{chat['id']}/versions/1/restore", "POST", {}, token,
        )
        self.assertEqual(restored["chat"]["applied_version_id"], 1)
        self.assertIsNone(restored["chat"]["pending_version_id"])
        self.assertEqual(
            [item["status"] for item in restored["chat"]["versions"]],
            ["applied", "saved"],
        )
        self.assertEqual(merchant["coin_balance"], starting_balance)
        self.assertEqual(server.DB["coin_transactions"], [])

        second_user_id = max(user["id"] for user in server.DB["users"]) + 1
        server.DB["users"].append({
            "id": second_user_id,
            "account": "merchant-two",
            "password_hash": server.password_hash("merchant-two-pass"),
            "role": "merchant",
            "coin_balance": 1000,
            "quota_total": 1,
            "quota_used": 0,
            "enabled": True,
            "created_at": server.now(),
        })
        server.DB["stores"].append({
            "id": 99,
            "user_id": second_user_id,
            "name": "另一家店",
            "industry": "零售",
            "main_project": "另一件产品",
            "created_at": server.now(),
        })
        other_token = self.request("/api/auth/login", "POST", {
            "account": "merchant-two", "password": "merchant-two-pass",
        })["token"]
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.request(f"/api/creative-chats/{chat['id']}", token=other_token)
        self.assertEqual(raised.exception.code, 404)
        raised.exception.close()

        second_store = self.request("/api/stores", "POST", {"name": "当前账号第二门店"}, token)
        self.request(f"/api/stores/{second_store['id']}/switch", "POST", {}, token)
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.request(f"/api/creative-chats/{chat['id']}", token=token)
        self.assertEqual(raised.exception.code, 404)
        raised.exception.close()

    def test_creative_chat_is_authoritative_for_module_duration_and_state_scope(self):
        token = self.login()
        chat = self.request("/api/creative-chats", "POST", {
            "creative_module_ids": ["dna-painting-awakens"],
            "target_duration": 40,
            "object_name": "补水护理",
        }, token)["chat"]

        def fake_generate(store, ad_kind, object_name, object_description, person, scene, product,
                          video_goal, presenter_mode, creation_mode, target_duration,
                          creative_module_ids, creative_card):
            return (
                _fallback_creative_ideas(
                    store, video_goal, ad_kind, object_name, object_description, product,
                    presenter_mode, target_duration, creative_module_ids, creative_card,
                ),
                "fallback",
                "test fallback",
            )

        server.generate_ad_ideas = fake_generate
        record = self.request("/api/ad-ideas", "POST", {
            "creation_mode": "creative",
            "target_duration": 20,
            "creative_module_ids": ["genre-war-rescue"],
            "creative_chat_id": chat["id"],
            "object_name": "不应覆盖锁定事实",
        }, token)
        self.assertEqual(record["target_duration"], 40)
        self.assertEqual(record["creative_module_ids"], ["dna-painting-awakens"])
        self.assertEqual(record["object_name"], "补水护理")
        self.assertEqual({item["duration_tier"] for item in record["ideas_json"]["ideas"]}, {40})

        state = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project&creation_mode=creative"
            "&target_duration=40&creative_module_ids=dna-painting-awakens",
            token=token,
        )["state"]
        wrong_modules = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project&creation_mode=creative"
            "&target_duration=40&creative_module_ids=genre-war-rescue",
            token=token,
        )["state"]
        self.assertEqual(state["idea_record"]["id"], record["id"])
        self.assertIsNone(wrong_modules)

    def test_latest_chat_card_overrides_selected_idea_in_script_preview(self):
        token = self.login()

        def fake_generate(store, ad_kind, object_name, object_description, person, scene, product,
                          video_goal, presenter_mode, creation_mode, target_duration,
                          creative_module_ids, creative_card):
            return (
                _fallback_creative_ideas(
                    store, video_goal, ad_kind, object_name, object_description, product,
                    presenter_mode, target_duration, creative_module_ids, creative_card,
                ),
                "fallback",
                "test fallback",
            )

        server.generate_ad_ideas = fake_generate
        idea = self.request("/api/ad-ideas", "POST", {
            "creation_mode": "creative",
            "target_duration": 40,
            "creative_module_ids": ["dna-painting-awakens"],
            "object_name": "补水护理",
        }, token)
        chat = self.request("/api/creative-chats", "POST", {
            "creation_mode": "creative",
            "target_duration": 40,
            "creative_module_ids": ["dna-painting-awakens"],
            "object_name": "补水护理",
        }, token)["chat"]
        latest_card = dict(chat["creative_card"])
        latest_card.update({
            "title": "画框里的最后证词",
            "world_setting": "午夜美术馆的黑白审讯室",
            "opening_hook": "画框第一秒裂开一道白光",
            "conflict": "画中角色拒绝接受普通口播",
            "escalation": "证词连续翻转两次",
            "product_role": "补水护理是修复画面的唯一证物",
            "ending": "裂开的画框复原并留下品牌色",
        })
        with patch.object(server, "generate_chat_turn", return_value=(
            "已更新为午夜美术馆版本。", latest_card, "fallback", "test",
        )):
            self.request(f"/api/creative-chats/{chat['id']}/messages", "POST", {
                "content": "改成午夜美术馆，并让画框复原",
            }, token)
        self.request(f"/api/creative-chats/{chat['id']}/apply", "POST", {}, token)

        server.DB["assets"].extend([
            {"id": 1001, "store_id": 1, "kind": "person", "name": "主理人", "description": "稳定人物参考", "status": "normal"},
            {"id": 1002, "store_id": 1, "kind": "scene", "name": "门店", "description": "真实空间", "status": "normal"},
        ])
        selected_seen = {}
        goal_seen = []

        def fake_script(store, person, scene, creative_brief, template_id, video_goal,
                        product, selected_idea, presenter_mode):
            selected_seen.update(selected_idea)
            goal_seen.append(video_goal)
            return _fallback(
                store, person, scene, creative_brief, template_id, video_goal,
                product, selected_idea,
            ), "fallback", "test"

        with patch.object(server, "generate_ad_script", side_effect=fake_script):
            with self.assertRaises(urllib.error.HTTPError) as raised:
                self.request("/api/ad-script-previews", "POST", {
                    "idea_id": idea["id"],
                    "idea_index": 0,
                    "creative_chat_id": chat["id"],
                    "person_asset_id": 1001,
                    "scene_asset_id": 1002,
                    "video_goal": "project_ad",
                    "main_offer": "另一个同模块产品",
                }, token)
            self.assertEqual(raised.exception.code, 409)
            raised.exception.close()
            preview = self.request("/api/ad-script-previews", "POST", {
                "idea_id": idea["id"],
                "idea_index": 0,
                "creative_chat_id": chat["id"],
                "person_asset_id": 1001,
                "scene_asset_id": 1002,
                "video_goal": "project_ad",
            }, token)
        self.assertEqual(selected_seen["world_setting"], latest_card["world_setting"])
        self.assertEqual(goal_seen, ["project_ad"])
        self.assertEqual(selected_seen["visual_hook"], latest_card["opening_hook"])
        self.assertEqual(selected_seen["customer_tension"], latest_card["conflict"])
        self.assertEqual(selected_seen["product_role"], latest_card["product_role"])
        self.assertEqual(preview["creative_chat_id"], chat["id"])
        self.assertEqual(preview["creative_card"]["ending"], latest_card["ending"])
        self.assertEqual(preview["script_json"]["creative"]["world_setting"], latest_card["world_setting"])
        persisted = next(item for item in server.DB["ad_ideas"] if item["id"] == idea["id"])
        self.assertEqual(persisted["creative_chat_id"], chat["id"])
        self.assertEqual(persisted["creative_card"]["title"], latest_card["title"])

    def test_legacy_mixed_duration_state_does_not_match_new_standard_thirty_scope(self):
        token = self.login()
        legacy_record = {
            "id": 8801,
            "user_id": 2,
            "store_id": 1,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "ideas_json": {"ideas": [
                {"duration_tier": 10}, {"duration_tier": 20}, {"duration_tier": 30},
            ]},
            "selected_idea_index": 0,
            "created_at": server.now(),
        }
        server.DB["ad_ideas"].append(legacy_record)
        server.DB["idea_goal_states"].append({
            "id": 8801,
            "user_id": 2,
            "store_id": 1,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "idea_record_id": legacy_record["id"],
            "selected_idea_index": 0,
            "created_at": server.now(),
            "updated_at": server.now(),
        })
        state = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project&creation_mode=standard"
            "&target_duration=30",
            token=token,
        )
        self.assertIsNone(state["state"])
        before_count = len(server.DB["idea_goal_states"])
        result = self.request("/api/ad-idea-state", "PUT", {
            "video_goal": "project_ad",
            "ad_kind": "project",
            "idea_record_id": legacy_record["id"],
            "selected_idea_index": 2,
        }, token)
        self.assertEqual(result["idea_record_id"], legacy_record["id"])
        self.assertEqual(len(server.DB["idea_goal_states"]), before_count)
        self.assertNotIn("creation_mode", server.DB["idea_goal_states"][0])

    def test_forty_second_creative_and_legacy_ten_share_the_existing_plan_chain(self):
        store = {"id": 1, "name": "测试门店", "industry": "美业", "main_project": "补水护理"}
        person = {"id": 1, "name": "主理人", "description": "稳定人物参考"}
        scene = {"id": 2, "name": "门店", "description": "门店空间"}
        ideas = _fallback_creative_ideas(
            store, "project_ad", "project", "补水护理", target_duration=40,
            creative_module_ids=["dna-painting-awakens"],
        )
        with patch(
            "services.ad_script_generator_service.llm_config",
            return_value={"api_key": ""},
        ):
            script, _, _ = generate_ad_script(store, person, scene, selected_idea=ideas["ideas"][0])
        self.assertEqual(_duration_profile(40), (40, [8, 8, 8, 8, 8]))
        self.assertEqual(len(script["shots"]), 5)
        self.assertEqual(sum(item["duration"] for item in script["shots"]), 40)
        world = ideas["ideas"][0]["world_setting"]
        self.assertTrue(all(world in (item["opening_frame"] + item["visual"] + item["scene_role"]) for item in script["shots"]))
        compilation = server.compile_seedance20_ad(script, include_scene=True, include_person=True)
        self.assertEqual(len(compilation["requests"]), 5)
        self.assertIn("D 创意宇宙题材短片", compilation["requests"][0]["input"]["prompt"])
        plan = server.build_video_plan(
            {"id": 1}, store, person, scene,
            {"title": "创意", "script_text": script["script_text"], "shots": script["shots"]},
            1, 2, server.now(), {"id": "local", "provider": "local"}, target_duration=40,
        )
        self.assertEqual(plan["target_duration"], 40)
        self.assertEqual(len(plan["shots"]), 5)

        legacy_idea = {"duration_tier": 10, "title": "旧方案", "first_hook": "旧钩子"}
        legacy_script = _fallback(store, person, scene, "", selected_idea=legacy_idea)
        legacy_plan = server.build_video_plan(
            {"id": 1}, store, person, scene,
            {"title": "旧方案", "script_text": legacy_script["script_text"], "shots": legacy_script["shots"]},
            2, 2, server.now(), {"id": "local", "provider": "local"}, target_duration=10,
        )
        self.assertEqual(_duration_profile(10), (10, [10]))
        self.assertEqual(legacy_plan["target_duration"], 10)
        self.assertEqual(len(legacy_plan["shots"]), 1)

    def test_script_planner_fallback_uses_three_and_five_shots(self):
        template = {"script_text": "", "title": "测试模板"}
        store = {"name": "测试门店", "main_project": "补水护理"}
        for duration, expected_count in ((20, 3), (40, 5)):
            with self.subTest(duration=duration):
                content = _fallback_content(template, store, "", duration)
                self.assertEqual(len(content["shots"]), expected_count)
                self.assertTrue(all(item["dialogue"] for item in content["shots"]))

    def test_new_direct_video_plan_rejects_legacy_ten_seconds(self):
        server.DB["assets"].extend([
            {"id": 1801, "store_id": 1, "kind": "person", "name": "主理人", "status": "normal"},
            {"id": 1802, "store_id": 1, "kind": "scene", "name": "门店", "status": "normal"},
        ])
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.request("/api/video-plans", "POST", {
                "template_id": 1,
                "person_asset_id": 1801,
                "scene_asset_id": 1802,
                "presenter_mode": "platform",
                "target_duration": 10,
                "script_text": "旧十秒入口不应再创建新计划",
            }, self.login())
        self.assertEqual(raised.exception.code, 400)
        error = json.loads(raised.exception.read().decode("utf-8"))["error"]
        raised.exception.close()
        self.assertIn("20、30 或 40", error)

    def test_fallback_idea_is_free_and_does_not_use_weekly_refresh(self):
        server.generate_ad_ideas = lambda store, ad_kind, object_name, *args: (
            _fallback_ideas(store, "project_ad", ad_kind, object_name), "fallback", "test fallback"
        )
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        starting_balance = merchant["coin_balance"]
        token = self.login()
        record = self.request("/api/ad-ideas", "POST", {
            "video_goal": "project_ad", "ad_kind": "project", "object_name": "补水护理",
        }, token)

        self.assertEqual(record["billing_status"], "free_fallback")
        self.assertEqual(record["coin_cost"], 0)
        self.assertEqual(merchant["coin_balance"], starting_balance)
        self.assertEqual(merchant.get("weekly_free_idea_refresh", {}).get("used_count", 0), 0)

    def test_initial_idea_batch_is_free_cached_and_idempotent(self):
        server.generate_ad_ideas = lambda store, ad_kind, object_name, *args: (
            _fallback_ideas(store, "project_ad", ad_kind, object_name), "volcengine", ""
        )
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        starting_balance = merchant["coin_balance"]
        token = self.login()

        before = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project&presenter_mode=platform",
            token=token,
        )
        self.assertTrue(before["initial_batch_available"])
        record = self.request("/api/ad-ideas", "POST", {
            "request_id": "initialproject01",
            "initial_batch": True,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "object_name": "补水护理",
        }, token)

        self.assertEqual(record["billing_status"], "free_initial")
        self.assertTrue(record["initial_batch_granted"])
        self.assertEqual(record["coin_cost"], 0)
        self.assertEqual(merchant["coin_balance"], starting_balance)
        self.assertEqual(merchant.get("weekly_free_idea_refresh", {}).get("used_count", 0), 0)
        self.assertEqual(len(server.DB["ad_ideas"]), 1)

        replay = self.request("/api/ad-ideas", "POST", {
            "request_id": "initialproject01",
            "initial_batch": True,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "object_name": "不会重复生成",
        }, token)
        self.assertEqual(replay["id"], record["id"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len(server.DB["ad_ideas"]), 1)

        after = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project&presenter_mode=platform",
            token=token,
        )
        own_mode = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project&presenter_mode=own",
            token=token,
        )
        self.assertFalse(after["initial_batch_available"])
        self.assertFalse(own_mode["initial_batch_available"])
        self.assertEqual(after["state"]["idea_record"]["id"], record["id"])

    def test_manual_idea_refresh_uses_one_free_refresh_and_replay_does_not_charge_again(self):
        server.generate_ad_ideas = lambda store, ad_kind, object_name, *args: (
            _fallback_ideas(store, "project_ad", ad_kind, object_name), "volcengine", ""
        )
        token = self.login()
        self.request("/api/ad-ideas", "POST", {
            "request_id": "initialproject02",
            "initial_batch": True,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "object_name": "补水护理",
        }, token)
        refreshed = self.request("/api/ad-ideas", "POST", {
            "request_id": "refreshproject01",
            "video_goal": "project_ad",
            "ad_kind": "project",
            "object_name": "补水护理",
        }, token)
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")

        self.assertTrue(refreshed["free_refresh_used"])
        self.assertEqual(merchant["weekly_free_idea_refresh"]["used_count"], 1)
        self.assertEqual(len(server.DB["ad_ideas"]), 2)

        replay = self.request("/api/ad-ideas", "POST", {
            "request_id": "refreshproject01",
            "video_goal": "project_ad",
            "ad_kind": "project",
            "object_name": "补水护理",
        }, token)
        self.assertEqual(replay["id"], refreshed["id"])
        self.assertEqual(merchant["weekly_free_idea_refresh"]["used_count"], 1)
        self.assertEqual(len(server.DB["ad_ideas"]), 2)

    def test_stale_free_refresh_confirmation_never_turns_into_a_coin_charge(self):
        calls = []

        def fake_generate(store, ad_kind, object_name, *args):
            calls.append(object_name)
            return _fallback_ideas(store, "project_ad", ad_kind, object_name), "volcengine", ""

        server.generate_ad_ideas = fake_generate
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        free = server.free_refresh_status(merchant)
        merchant["weekly_free_idea_refresh"]["used_count"] = free["free_limit"]
        starting_balance = merchant["coin_balance"]
        token = self.login()

        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.request("/api/ad-ideas", "POST", {
                "request_id": "stalefreecheck01",
                "max_coin_cost": 0,
                "video_goal": "project_ad",
                "ad_kind": "project",
                "object_name": "补水护理",
            }, token)

        self.assertEqual(raised.exception.code, 409)
        raised.exception.close()
        self.assertEqual(calls, [])
        self.assertEqual(merchant["coin_balance"], starting_balance)
        self.assertEqual(server.DB["ad_ideas"], [])

    def test_idea_customization_is_idempotent_and_rolls_back_on_save_failure(self):
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        source = {
            "id": 801,
            "user_id": merchant["id"],
            "store_id": 1,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "ideas_json": {"ideas": [{"title": "原方案", "duration_tier": 10}]},
            "selected_idea_index": 0,
            "source": "generated",
            "created_at": server.now(),
        }
        server.DB["ad_ideas"].append(source)
        token = self.login()
        cost = server.BILLING_COSTS["idea_customization"]
        starting_balance = merchant["coin_balance"]
        customized = {"title": "定制方案", "duration_tier": 10, "required_assets": ["person"]}
        body = {
            "request_id": "customizeonce01",
            "max_coin_cost": cost,
            "idea_index": 0,
            "custom_request": "开头更直接",
        }

        with patch.object(server, "customize_ad_idea", return_value=(customized, "volcengine", "")):
            created = self.request(f"/api/ad-ideas/{source['id']}/customize", "POST", body, token)
            replay = self.request(f"/api/ad-ideas/{source['id']}/customize", "POST", body, token)

        self.assertEqual(replay["id"], created["id"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(merchant["coin_balance"], starting_balance - cost)
        self.assertEqual(len(server.DB["idea_customizations"]), 1)

        balance_before_failure = merchant["coin_balance"]
        failed_body = {**body, "request_id": "customizefail01", "custom_request": "换一种表达"}
        with patch.object(server, "customize_ad_idea", return_value=(customized, "volcengine", "")), \
             patch.object(server, "save_db", side_effect=OSError("disk unavailable")), \
             self.assertRaises(urllib.error.HTTPError) as raised:
            self.request(f"/api/ad-ideas/{source['id']}/customize", "POST", failed_body, token)

        self.assertEqual(raised.exception.code, 500)
        raised.exception.close()
        self.assertEqual(merchant["coin_balance"], balance_before_failure)
        self.assertFalse(any(item.get("request_id") == "customizefail01" for item in server.DB["ad_ideas"]))
        self.assertFalse(any(item.get("request_id") == "customizefail01" for item in server.DB["idea_customizations"]))

    def test_customization_preserves_explicit_presenter_preference_for_preview(self):
        source = {
            "id": 802,
            "user_id": 2,
            "store_id": 1,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "presenter_preference": "platform",
            "creation_mode": "standard",
            "target_duration": 20,
            "creative_module_ids": [],
            "object_name": "补水护理",
            "ideas_json": {"ideas": [{
                "title": "原方案",
                "duration_tier": 20,
                "required_assets": ["person"],
            }]},
            "selected_idea_index": 0,
            "status": "active",
            "created_at": server.now(),
        }
        server.DB["ad_ideas"].append(source)
        token = self.login()
        customized = {
            "title": "定制方案",
            "duration_tier": 20,
            "required_assets": ["person"],
        }
        with patch.object(
            server, "customize_ad_idea",
            return_value=(customized, "volcengine", ""),
        ):
            record = self.request(f"/api/ad-ideas/{source['id']}/customize", "POST", {
                "request_id": "explicitplatform01",
                "max_coin_cost": server.BILLING_COSTS["idea_customization"],
                "idea_index": 0,
                "custom_request": "表达更直接",
            }, token)
        self.assertEqual(record["presenter_preference"], "platform")
        script = {
            "execution_plan": {"video_goal": "project_ad"},
            "duration": 20,
            "script_text": "先判断，再选择。",
            "creative": {"title": "定制方案"},
            "shots": [{
                "order": 1,
                "duration": 20,
                "dialogue": "先判断，再选择。",
                "visual": "人物近景表达观点",
                "required_assets": ["person"],
            }],
        }
        with patch.object(server, "generate_ad_script", return_value=(script, "fallback", None)):
            preview = self.request("/api/ad-script-previews", "POST", {
                "idea_id": record["id"],
                "idea_index": 0,
                "presenter_mode": "platform",
                "presenter_preference": "platform",
            }, token)
        self.assertEqual(preview["presenter_preference"], "platform")

    def test_public_script_exposes_linked_generation_status(self):
        script = {
            "id": 803,
            "user_id": 2,
            "store_id": 1,
            "preview_id": 804,
            "status": "ready",
            "script_json": {"shots": []},
        }
        server.DB["ad_previews"].append({
            "id": 804,
            "user_id": 2,
            "store_id": 1,
            "status": "planned",
            "plan_id": 805,
        })
        server.DB["video_plans"].append({
            "id": 805,
            "user_id": 2,
            "ad_preview_id": 804,
            "status": "submitted",
        })
        server.DB["jobs"].append({
            "id": 806,
            "user_id": 2,
            "plan_id": 805,
            "status": "generating_shot_1",
        })
        public = server.public_ad_script(script)
        self.assertEqual(public["preview_status"], "planned")
        self.assertEqual(public["plan_id"], 805)
        self.assertEqual(public["plan_status"], "submitted")
        self.assertEqual(public["job_id"], 806)
        self.assertEqual(public["job_status"], "generating_shot_1")
        self.assertEqual(public["generation_status"], "generating_shot_1")

    def test_product_ideas_and_seedance_payload_require_product_reference(self):
        ideas = _fallback_ideas({"main_project": "补水护理"}, "project_ad", "product", "补水精华")["ideas"]
        self.assertTrue(all("product" in idea["required_assets"] for idea in ideas))
        self.assertEqual(len({idea["creative_mechanism"] for idea in ideas}), 3)

        script = {
            "execution_plan": {"video_goal": "project_ad"},
            "shots": [{"duration": 10, "dialogue": "先判断，再选择。", "opening_frame": "人物拿起产品", "task_action": "展示产品"}],
        }
        compilation = server.compile_seedance20_ad(script, include_scene=False, include_product=True)
        media = compilation["requests"][0]["input"]["media"]
        self.assertEqual([item["role"] for item in media], ["唯一出镜人物", "产品或仪器"])
        self.assertIn("产品广告中让参考产品自然出现", compilation["requests"][0]["input"]["prompt"])
        self.assertIn("同一画面中只能出现", compilation["requests"][0]["input"]["prompt"])
        self.assertIn("复制人", compilation["requests"][0]["input"]["negative_prompt"])
        self.assertIn("镜像重复", compilation["requests"][0]["input"]["negative_prompt"])

    def test_no_person_fallback_ideas_never_require_or_describe_a_visible_person(self):
        ideas = _fallback_ideas(
            {"main_project": "补水护理"},
            "project_ad",
            "product",
            "补水精华",
            product={"name": "补水精华"},
            presenter_mode="none",
        )["ideas"]
        banned = ("人物", "店长", "顾客", "手持", "拿起", "真人", "手部", "人脸")

        self.assertEqual(len(ideas), 3)
        for idea in ideas:
            self.assertEqual(idea["required_assets"], ["product"])
            searchable = " ".join(str(idea.get(key, "")) for key in (
                "title", "first_hook", "visual_hook", "creative_mechanism", "world_setting",
            ))
            self.assertFalse(any(term in searchable for term in banned), searchable)

    def test_no_person_idea_rejects_hidden_human_visuals_but_allows_safety_notes(self):
        base_ideas = []
        for index, duration in enumerate((10, 20, 30), start=1):
            base_ideas.append({
                "duration_tier": duration,
                "title": f"产品创意 {index}",
                "customer_tension": "产品细节不够直观",
                "core_selling_point": "突出包装与质地",
                "creative_mechanism": f"产品机制 {index}",
                "first_hook": f"第一秒以第 {index} 种方式推近产品",
                "visual_hook": f"第 {index} 种构图快速显出产品细节",
                "product_role": "产品是唯一视觉主体",
                "suggested_structure": "包装全景 → 产品细节 → 咨询收口",
                "risk_notes": ["禁止人物出镜，禁止真人手部"],
            })

        validated = _validate_ideas(
            {"ideas": base_ideas},
            "product",
            "补水精华",
            presenter_mode="none",
        )
        self.assertEqual(len(validated["ideas"]), 3)

        duplicate_hooks = [dict(item) for item in base_ideas]
        duplicate_hooks[1]["first_hook"] = duplicate_hooks[0]["first_hook"]
        duplicate_hooks[1]["visual_hook"] = duplicate_hooks[0]["visual_hook"]
        with self.assertRaisesRegex(ValueError, "第一画面过于相似"):
            _validate_ideas(
                {"ideas": duplicate_hooks},
                "product",
                "补水精华",
                presenter_mode="none",
            )

        for field, phrase in (
            ("customer_tension", "镜中倒影让画面更有故事感"),
            ("product_role", "一双手涂抹产品质地"),
            ("suggested_structure", "包装全景 → 人物背影 → 产品近景"),
        ):
            contaminated = [dict(item) for item in base_ideas]
            contaminated[0][field] = phrase
            with self.subTest(field=field, phrase=phrase), self.assertRaises(ValueError):
                _validate_ideas(
                    {"ideas": contaminated},
                    "product",
                    "补水精华",
                    presenter_mode="none",
                )

    def test_no_person_customization_rejects_reflections_and_hands(self):
        source_idea = _fallback_ideas(
            {"main_project": "补水护理"},
            "project_ad",
            "product",
            "补水精华",
            product={"name": "补水精华"},
            presenter_mode="none",
        )["ideas"][0]

        for request_text in ("加入镜中倒影", "增加一双手涂抹产品"):
            with self.subTest(request_text=request_text), self.assertRaises(ValueError):
                customize_ad_idea(
                    {"name": "沐光美肌"},
                    source_idea,
                    request_text,
                    product={"name": "补水精华"},
                    presenter_mode="none",
                )

    def test_no_person_fallback_script_has_product_only_visual_direction(self):
        with patch.dict(os.environ, {"TEXT_LLM_API_KEY": ""}, clear=False):
            script, source, _warning = generate_ad_script(
                {"name": "沐光美肌", "industry": "美业", "main_project": "补水护理"},
                None,
                {"name": "护理室", "description": "干净护理空间"},
                product={"name": "补水精华"},
                presenter_mode="none",
            )

        self.assertEqual(source, "fallback")
        self.assertEqual(script["presenter_mode"], "none")
        banned = ("人物", "店长", "店员", "顾客", "真人", "人脸", "手部", "手持", "拿起")
        visual_fields = [
            *script["creative"].values(),
            *script["execution_plan"].values(),
            *(
                value
                for shot in script["shots"]
                for key, value in shot.items()
                if key in {"visual", "character_action", "opening_frame", "task_action", "scene_role", "performance_note"}
            ),
        ]
        searchable = " ".join(str(value) for value in visual_fields)
        self.assertFalse(any(term in searchable for term in banned), searchable)
        self.assertTrue(all("person" not in shot["required_assets"] for shot in script["shots"]))
        self.assertTrue(all("product" in shot["required_assets"] for shot in script["shots"]))

    def test_no_person_creative_fallback_keeps_module_world_and_seedance_d_mode(self):
        store = {"name": "沐光美肌", "industry": "美业", "main_project": "补水精华"}
        product = {"id": 1901, "name": "补水精华", "description": "蓝色玻璃瓶"}
        ideas = _fallback_creative_ideas(
            store,
            "project_ad",
            "product",
            "补水精华",
            product=product,
            presenter_mode="none",
            target_duration=40,
            creative_module_ids=["dna-painting-awakens"],
        )
        candidates = ideas["ideas"]
        self.assertEqual({item["creation_mode"] for item in candidates}, {"creative"})
        self.assertEqual({tuple(item["creative_module_ids"]) for item in candidates}, {("dna-painting-awakens",)})
        self.assertEqual(len({item["first_hook"] for item in candidates}), 3)
        self.assertEqual(len({item["visual_hook"] for item in candidates}), 3)
        self.assertTrue(all(item["required_assets"] == ["product"] for item in candidates))
        for idea in candidates:
            visible = " ".join(str(idea.get(key, "")) for key in NO_PERSON_VISIBLE_IDEA_FIELDS)
            self.assertFalse(any(term in visible for term in NO_PERSON_VISUAL_TERMS), visible)

        with patch(
            "services.ad_script_generator_service.llm_config",
            return_value={"api_key": ""},
        ):
            script, source, _warning = generate_ad_script(
                store,
                None,
                None,
                product=product,
                selected_idea=candidates[0],
                presenter_mode="none",
            )
        self.assertEqual(source, "fallback")
        self.assertEqual(script["execution_plan"]["creation_mode"], "creative")
        self.assertEqual(script["creative"]["world_setting"], candidates[0]["world_setting"])
        self.assertEqual(len(script["shots"]), 5)
        script = server.apply_presenter_mode_to_script(
            script, "none", include_scene=False, include_product=True,
        )
        compilation = server.compile_seedance20_ad(
            script, include_scene=False, include_product=True, include_person=False,
        )
        self.assertEqual({item["mode"] for item in compilation["requests"]}, {"D 创意宇宙题材短片"})
        self.assertIn(candidates[0]["world_setting"], compilation["requests"][0]["input"]["prompt"])

    def test_no_person_compilation_uses_only_existing_scene_and_product_media(self):
        script = {
            "execution_plan": {"video_goal": "project_ad"},
            "shots": [{
                "duration": 10,
                "dialogue": "补水护理也要先看真实需求。",
                "opening_frame": "产品置于护理台中央",
                "task_action": "镜头推近产品包装",
                "scene_role": "门店空间证明真实服务环境",
            }],
        }
        compilation = server.compile_seedance20_ad(
            script,
            include_scene=True,
            include_product=True,
            include_person=False,
        )

        request_item = compilation["requests"][0]["input"]
        self.assertEqual([item["role"] for item in request_item["media"]], ["门店环境", "产品或仪器"])
        self.assertEqual([item["index"] for item in request_item["media"]], [1, 2])
        self.assertIn("画面中不得出现人物、真人手部或身体", request_item["prompt"])
        self.assertNotIn("唯一清晰出镜人物", request_item["prompt"])

    def test_no_person_preview_plan_job_and_detail_share_the_existing_chain(self):
        product = {
            "id": 120,
            "store_id": 1,
            "kind": "product",
            "name": "补水精华",
            "url": "/data/uploads/test-product.png",
            "volcengine_asset_id": "",
            "status": "normal",
        }
        server.DB["assets"].append(product)
        server.DB["model_profiles"].append({
            "id": "local-no-person-test",
            "display_name": "本地测试",
            "provider": "local",
            "model": "local-mock-v1",
            "availability": "available",
            "unit_price_720p": 0,
        })
        script = {
            "execution_plan": {"video_goal": "project_ad"},
            "duration": 10,
            "script_text": "补水也要先看需求。",
            "creative": {"title": "补水产品展示"},
            "shots": [{
                "order": 1,
                "duration": 10,
                "dialogue": "补水也要先看需求。",
                "shot_type": "产品近景",
                "character_action": "人物拿起产品",
                "visual": "人物在门店展示产品",
            }],
        }
        token = self.login()
        with patch.object(server, "generate_ad_script", return_value=(script, "fallback", "test fallback")):
            preview = self.request("/api/ad-script-previews", "POST", {
                "presenter_mode": "none",
                "product_asset_id": product["id"],
                "store_name": "沐光美肌管理中心",
                "industry": "美业",
                "main_offer": "补水精华",
                "video_goal": "project_ad",
            }, token)

        self.assertEqual(preview["presenter_mode"], "none")
        self.assertIsNone(preview["person_asset_id"])
        stored_preview = next(item for item in server.DB["ad_previews"] if item["id"] == preview["id"])
        stored_request = stored_preview["prompt_compilation"]["requests"][0]["input"]
        self.assertEqual([item["role"] for item in stored_request["media"]], ["产品或仪器"])
        self.assertIn("不得出现人物、真人手部或身体", stored_request["prompt"])

        plan = self.request("/api/video-plans", "POST", {
            "preview_id": preview["id"],
            "model_profile_id": "local-no-person-test",
        }, token)
        self.assertEqual(plan["presenter_mode"], "none")
        self.assertIsNone(plan["person_asset_id"])
        self.assertEqual(plan["shots"][0]["reference_assets"], [product["id"]])

        balance_before_submit = next(user for user in server.DB["users"] if user["account"] == "meili001")["coin_balance"]
        with patch.object(server, "process_job", return_value=None):
            job = self.request("/api/video-jobs", "POST", {
                "plan_id": plan["id"],
                "model_profile_id": "local-no-person-test",
            }, token)
            replay = self.request("/api/video-jobs", "POST", {
                "plan_id": plan["id"],
                "model_profile_id": "local-no-person-test",
            }, token)
        self.assertEqual(replay["id"], job["id"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len(server.DB["jobs"]), 1)
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        self.assertEqual(merchant["coin_balance"], balance_before_submit - job["coin_cost"])
        video_charges = [
            item for item in server.DB["coin_transactions"]
            if item.get("related_type") == "video_job" and item.get("related_id") == job["id"]
        ]
        self.assertEqual(len(video_charges), 1)
        detail = self.request(f"/api/video-jobs/{job['id']}", token=token)
        self.assertEqual(detail["presenter_mode"], "none")
        self.assertIsNone(detail["person_asset_id"])
        self.assertEqual(detail["person_name"], "无人出镜")
        self.assertEqual(detail["product_name"], "补水精华")

    def test_no_person_preview_requires_a_product(self):
        token = self.login()
        request = urllib.request.Request(
            self.base_url + "/api/ad-script-previews",
            data=json.dumps({
                "presenter_mode": "none",
                "store_name": "沐光美肌管理中心",
                "industry": "美业",
                "main_offer": "补水精华",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request, timeout=5)
        error = json.loads(raised.exception.read().decode("utf-8"))["error"]
        raised.exception.close()
        self.assertIn("必须选择产品或仪器素材", error)

    def test_video_submission_save_failure_restores_balance_job_and_plan(self):
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        product = {
            "id": 806,
            "store_id": 1,
            "kind": "product",
            "name": "测试产品",
            "url": "/platform-assets/test-product.png",
            "status": "normal",
        }
        server.DB["assets"].append(product)
        server.DB["model_profiles"].append({
            "id": "local-submit-rollback",
            "display_name": "本地回滚测试",
            "provider": "local",
            "model": "local-mock-v1",
            "availability": "available",
        })
        plan = {
            "id": 807,
            "user_id": merchant["id"],
            "store_id": 1,
            "template_id": 1,
            "template_version": 1,
            "status": "ready",
            "presenter_mode": "none",
            "person_asset_id": None,
            "scene_asset_id": None,
            "product_asset_id": product["id"],
            "title": "回滚测试",
            "script_text": "测试文案",
            "target_duration": 10,
            "aspect_ratio": "9:16",
            "coin_cost": 1135,
            "shots": [{"order": 1, "duration": 10, "dialogue": "测试", "status": "ready"}],
        }
        server.DB["video_plans"].append(plan)
        starting_balance = merchant["coin_balance"]
        transaction_count = len(server.DB["coin_transactions"])

        with patch.object(server, "save_db", side_effect=OSError("disk unavailable")), \
             self.assertRaises(urllib.error.HTTPError) as raised:
            self.request("/api/video-jobs", "POST", {
                "plan_id": plan["id"], "model_profile_id": "local-submit-rollback",
            }, self.login())

        self.assertEqual(raised.exception.code, 500)
        raised.exception.close()
        self.assertEqual(merchant["coin_balance"], starting_balance)
        self.assertEqual(len(server.DB["coin_transactions"]), transaction_count)
        self.assertEqual(server.DB["jobs"], [])
        self.assertEqual(plan["status"], "ready")
        self.assertNotIn("job_id", plan)

    def test_manual_portrait_verification_binds_asset_after_admin_completion(self):
        person = {
            "id": 100,
            "store_id": 1,
            "kind": "person",
            "name": "王店长",
            "url": "/data/uploads/test-person.png",
            "consent_checked": True,
            "volcengine_asset_id": "",
            "status": "normal",
            "created_at": server.now(),
        }
        server.DB["assets"].append(person)
        merchant_token = self.login()
        admin_token = self.login_admin()

        request_item = self.request("/api/portrait-verifications", "POST", {
            "person_asset_id": person["id"],
            "subject_name": "王店长",
            "merchant_note": "现场试用",
            "consent_confirmed": True,
        }, merchant_token)
        self.assertEqual(request_item["status"], "pending")

        qr_ready = self.request(
            f"/api/admin/portrait-verifications/{request_item['id']}",
            "PUT",
            {"status": "qr_ready", "verification_url": "https://example.test/verify"},
            admin_token,
        )
        self.assertEqual(qr_ready["status"], "qr_ready")

        completed = self.request(
            f"/api/admin/portrait-verifications/{request_item['id']}",
            "PUT",
            {"status": "completed", "volcengine_asset_id": "asset-202607170001-test"},
            admin_token,
        )
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["bound_asset_id"], "asset-202607170001-test")
        self.assertEqual(person["volcengine_asset_id"], "asset-202607170001-test")
        self.assertEqual(person["verification_request_id"], request_item["id"])
        merchant_view = self.request("/api/portrait-verifications", token=merchant_token)["items"][0]
        self.assertEqual(merchant_view["status"], "completed")
        self.assertNotIn("volcengine_asset_id", merchant_view)
        self.assertNotIn("bound_asset_id", merchant_view)

        for payload, expected_status in (
            ({"status": "rejected"}, 400),
            ({"status": "completed", "volcengine_asset_id": "asset-202607170002-other"}, 409),
        ):
            request = urllib.request.Request(
                self.base_url + f"/api/admin/portrait-verifications/{request_item['id']}",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {admin_token}"},
                method="PUT",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, expected_status)
            raised.exception.close()
        self.assertEqual(person["volcengine_asset_id"], "asset-202607170001-test")

    def test_portrait_verification_save_failure_rolls_back_and_allows_retry(self):
        person = {
            "id": 101,
            "store_id": 1,
            "kind": "person",
            "name": "李店长",
            "url": "/data/uploads/test-person-retry.png",
            "consent_checked": True,
            "volcengine_asset_id": "",
            "status": "normal",
            "created_at": server.now(),
        }
        server.DB["assets"].append(person)
        merchant_token = self.login()
        payload = {
            "person_asset_id": person["id"],
            "subject_name": "李店长",
            "consent_confirmed": True,
        }
        request = urllib.request.Request(
            self.base_url + "/api/portrait-verifications",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {merchant_token}"},
            method="POST",
        )

        with patch.object(server, "save_db", side_effect=OSError("simulated database outage")):
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
        self.assertEqual(raised.exception.code, 500)
        error = json.loads(raised.exception.read().decode("utf-8"))["error"]
        raised.exception.close()
        self.assertIn("认证申请保存失败", error)
        self.assertFalse(any(
            item.get("person_asset_id") == person["id"]
            for item in server.DB["portrait_verifications"]
        ))

        retried = self.request("/api/portrait-verifications", "POST", payload, merchant_token)
        self.assertEqual(retried["status"], "pending")
        self.assertEqual(retried["person_asset_id"], person["id"])

    def test_merchant_cannot_manually_bind_a_cloud_asset_identifier(self):
        asset = {
            "id": 121,
            "store_id": 1,
            "kind": "scene",
            "name": "门店前台",
            "url": "/data/uploads/front-desk.png",
            "volcengine_asset_id": "",
            "status": "normal",
        }
        server.DB["assets"].append(asset)
        token = self.login()
        request = urllib.request.Request(
            self.base_url + f"/api/assets/{asset['id']}",
            data=json.dumps({
                "name": "被篡改的名字",
                "volcengine_asset_id": "asset-202607200001-forged",
            }).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
            method="PUT",
        )

        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(raised.exception.code, 403)
        raised.exception.close()
        self.assertEqual(asset["name"], "门店前台")
        self.assertEqual(asset["volcengine_asset_id"], "")

    def test_persisted_debug_payload_uses_a_tos_marker_not_a_signed_url(self):
        scene = {
            "id": 122,
            "store_id": 1,
            "kind": "scene",
            "name": "云端门店",
            "url": "/data/uploads/cloud-scene.png",
            "status": "normal",
            "storage_provider": "tos",
            "storage_status": "ready",
            "storage_key": "trial-assets/store-1/scene/cloud-scene.png",
        }
        server.DB["assets"].append(scene)
        compilation = {
            "requests": [{
                "shot_order": 1,
                "duration": 5,
                "input": {
                    "prompt": "镜头缓慢展示门店空间",
                    "negative_prompt": "人物",
                    "parameters": {"duration": 5},
                    "media": [{"role": "门店环境", "index": 1}],
                },
            }],
        }

        payloads = server.seedance_payload_preview(
            {"store_id": 1, "scene_asset_id": scene["id"]},
            compilation,
        )
        serialized = json.dumps(payloads, ensure_ascii=False)
        self.assertIn("tos-private://trial-assets/store-1/scene/cloud-scene.png", serialized)
        self.assertNotIn("X-Tos-", serialized)
        self.assertNotIn("Signature", serialized)

    def test_provider_errors_never_persist_or_expose_signed_url_credentials(self):
        signed_url = (
            "https://private.example.test/scene.png?X-Tos-Algorithm=TOS4-HMAC-SHA256"
            "&X-Tos-Credential=credential-value&X-Tos-Signature=signature-value#signed-fragment"
        )
        provider_body = (
            f'{{"error":{{"message":"Seedance rejected image_url {signed_url}",'
            '"Authorization":"Bearer secret-bearer","api_key":"secret-api-key"}}}'
        ).encode("utf-8")
        http_error = urllib.error.HTTPError(
            "https://ark.example.test/tasks",
            400,
            "Bad Request",
            {},
            io.BytesIO(provider_body),
        )
        with patch.dict(os.environ, {"VOLCENGINE_API_KEY": "secret-api-key"}, clear=False), \
             patch.object(server.urllib.request, "urlopen", side_effect=http_error):
            provider = server.SeedanceVideoProvider(server.configured_video_profile())
            with self.assertRaises(RuntimeError) as raised:
                provider._json_request("https://ark.example.test/tasks", {"model": "test"})
        provider_error = raised.exception
        job = {
            "id": 901,
            "user_id": 2,
            "store_id": 1,
            "template_id": 1,
            "presenter_mode": "none",
            "person_asset_id": None,
            "scene_asset_id": None,
            "product_asset_id": None,
            "model_profile_json": server.configured_video_profile(),
            "shot_jobs": [{
                "order": 1,
                "duration": 5,
                "status": "queued",
                "error": None,
                "retry_count": 0,
            }],
            "status": "queued",
            "coin_charged": False,
            "created_at": server.now(),
        }
        debug_run = {
            "id": 902,
            "user_id": 1,
            "store_id": 1,
            "model_profile_id": "seedance-2.0",
            "person_asset_id": None,
            "scene_asset_id": None,
            "product_asset_id": None,
            "shot_results": [{
                "id": 903,
                "shot_order": 1,
                "duration": 5,
                "status": "queued",
            }],
            "created_at": server.now(),
        }
        server.DB["jobs"].append(job)
        server.DB["debug_runs"].append(debug_run)

        class FailingProvider:
            def generate_shot(self, _job, _shot):
                raise provider_error

        with patch.dict(os.environ, {"VOLCENGINE_API_KEY": "secret-api-key"}, clear=False), \
             patch.object(server, "provider_for_job", return_value=FailingProvider()):
            server.process_job(job["id"])
        with patch.dict(os.environ, {"VOLCENGINE_API_KEY": "secret-api-key"}, clear=False), \
             patch.object(server.SeedanceVideoProvider, "generate_shot", side_effect=provider_error):
            server.process_debug_shot(debug_run["id"], debug_run["shot_results"][0]["id"])

        persisted = json.dumps({"job": job, "debug": debug_run, "events": server.DB["debug_events"]})
        public = json.dumps({
            "job": self.request(f"/api/video-jobs/{job['id']}", token=self.login()),
            "debug": self.request(f"/api/debug/runs/{debug_run['id']}", token=self.login_admin()),
        })
        for serialized in (persisted, public):
            self.assertIn("https://private.example.test/scene.png", serialized)
            self.assertNotIn("?", serialized)
            self.assertNotIn("#signed-fragment", serialized)
            self.assertNotIn("X-Tos-", serialized)
            self.assertNotIn("credential-value", serialized)
            self.assertNotIn("signature-value", serialized)
            self.assertNotIn("secret-bearer", serialized)
            self.assertNotIn("secret-api-key", serialized)

    def test_debug_shot_submission_reuses_the_active_result(self):
        debug_run = {
            "id": 904,
            "user_id": next(user for user in server.DB["users"] if user["account"] == "admin")["id"],
            "store_id": 1,
            "model_profile_id": "seedance-2.0",
            "person_asset_id": None,
            "scene_asset_id": None,
            "product_asset_id": None,
            "script_json": {"shots": [{"order": 1, "duration": 5, "dialogue": "测试镜头"}]},
            "prompt_compilation": {"seedance-2.0": {"requests": [{
                "shot_order": 1,
                "duration": 5,
                "input": {"prompt": "测试画面", "negative_prompt": "", "media": []},
            }]}},
            "api_payloads": [{"shot_order": 1, "payload": {"model": "test", "content": []}}],
            "shot_results": [],
            "created_at": server.now(),
        }
        server.DB["debug_runs"].append(debug_run)
        token = self.login_admin()

        with patch.object(server, "seedance_reference_readiness", return_value={"ready": True, "checks": []}), \
             patch.object(server, "process_debug_shot", return_value=None):
            first = self.request(f"/api/debug/runs/{debug_run['id']}/shot", "POST", {"shot_order": 1}, token)
            replay = self.request(f"/api/debug/runs/{debug_run['id']}/shot", "POST", {"shot_order": 1}, token)

        self.assertEqual(first["result"]["id"], replay["result"]["id"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len(debug_run["shot_results"]), 1)

    def test_seedance_post_transport_failure_is_submission_ambiguous(self):
        provider = server.SeedanceVideoProvider(
            server.configured_video_profile(),
        )
        transport_error = urllib.error.URLError("response lost")
        with patch.dict(
            os.environ, {"VOLCENGINE_API_KEY": "test-key"}, clear=False,
        ), patch.object(
            server.urllib.request, "urlopen", side_effect=transport_error,
        ):
            provider.api_key = "test-key"
            with self.assertRaises(
                server.SeedanceSubmissionAmbiguousError,
            ) as submitted:
                provider._json_request(
                    "https://ark.example.test/tasks", {"model": "test"},
                )
            with self.assertRaises(server.SeedanceTransientConnectionError):
                provider._json_request(
                    "https://ark.example.test/tasks/provider-task-1",
                )

        self.assertEqual(
            submitted.exception.code,
            server.SEEDANCE_SUBMISSION_AMBIGUOUS_CODE,
        )
        self.assertFalse(submitted.exception.retryable)
        self.assertIn("供应商可能已受理", str(submitted.exception))

    def test_submission_ambiguous_job_is_not_refunded_or_retried(self):
        merchant = next(
            user for user in server.DB["users"]
            if user["account"] == "meili001"
        )
        run = {
            "id": 9902,
            "user_id": merchant["id"],
            "store_id": 1,
            "status": "generating_media",
            "job_id": 9901,
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        job = {
            "id": 9901,
            "user_id": merchant["id"],
            "store_id": 1,
            "template_id": 1,
            "creation_run_id": run["id"],
            "presenter_mode": "none",
            "person_asset_id": None,
            "scene_asset_id": None,
            "product_asset_id": None,
            "status": "queued",
            "coin_cost": 1500,
            "coin_charged": True,
            "coin_refunded": False,
            "shot_jobs": [{
                "order": 1,
                "duration": 15,
                "status": "queued",
                "provider_job_id": None,
                "error": None,
                "retry_count": 0,
            }],
            "created_at": server.now(),
        }
        server.DB["creation_runs"].append(run)
        server.DB["jobs"].append(job)
        starting_balance = merchant["coin_balance"]

        class AmbiguousProvider:
            calls = 0

            def generate_shot(self, _job, _shot):
                self.calls += 1
                raise server.SeedanceSubmissionAmbiguousError(
                    "supplier accepted but response was lost",
                )

        provider = AmbiguousProvider()
        with patch.object(server, "provider_for_job", return_value=provider):
            server.process_job(job["id"])
            # Even a direct recovery invocation must not resubmit this shot.
            server.process_job(job["id"])

        shot = job["shot_jobs"][0]
        self.assertEqual(provider.calls, 1)
        self.assertEqual(job["status"], "submission_ambiguous")
        self.assertEqual(shot["status"], "submission_ambiguous")
        self.assertEqual(
            job["error_code"],
            server.SEEDANCE_SUBMISSION_AMBIGUOUS_CODE,
        )
        self.assertEqual(shot["provider_task_status"], "submission_ambiguous")
        self.assertIsNone(shot["provider_job_id"])
        self.assertEqual(shot["retry_count"], 0)
        self.assertFalse(job["coin_refunded"])
        self.assertEqual(merchant["coin_balance"], starting_balance)
        self.assertFalse(any(
            item.get("related_type") == "video_job_refund"
            and item.get("related_id") == job["id"]
            for item in server.DB["coin_transactions"]
        ))

        failure = server._video_job_failure_for_user(job)
        self.assertFalse(failure["retryable"])
        self.assertIn("可能已受理", failure["message"])
        server.sync_creation_run_with_job(run)
        self.assertEqual(run["status"], "failed")
        self.assertEqual(
            run["error_code"],
            server.SEEDANCE_SUBMISSION_AMBIGUOUS_CODE,
        )
        self.assertIsNone(run["retryable_stage"])

        def assert_retry_blocked(path, token):
            request = urllib.request.Request(
                self.base_url + path,
                data=b"{}",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {token}",
                },
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 409)
            payload = json.loads(
                raised.exception.read().decode("utf-8"),
            )
            raised.exception.close()
            self.assertEqual(
                payload["error_code"],
                server.SEEDANCE_SUBMISSION_AMBIGUOUS_CODE,
            )
            self.assertFalse(payload["retryable"])
            self.assertIn("已停止自动重试", payload["error"])

        merchant_token = self.login()
        assert_retry_blocked(
            f"/api/creation-runs/{run['id']}/retry", merchant_token,
        )
        assert_retry_blocked(
            f"/api/video-jobs/{job['id']}/shots/1/retry", merchant_token,
        )
        assert_retry_blocked(
            f"/api/admin/video-jobs/{job['id']}/retry",
            self.login_admin(),
        )

        ordinary_job = {
            "id": 9903,
            "user_id": merchant["id"],
            "store_id": 1,
            "template_id": 1,
            "status": "failed",
            "shot_jobs": [{
                "order": 1, "duration": 5, "status": "failed",
                "retry_count": 0,
            }],
            "created_at": server.now(),
        }
        server.DB["jobs"].append(ordinary_job)
        with patch.object(server, "process_job", return_value=None):
            self.request(
                f"/api/video-jobs/{ordinary_job['id']}/shots/1/retry",
                "POST", {}, merchant_token,
            )
        self.assertEqual(ordinary_job["status"], "queued")
        self.assertEqual(ordinary_job["shot_jobs"][0]["retry_count"], 1)
        self.assertTrue(server._video_job_failure_for_user({
            "status": "failed", "error_message": "供应商明确拒绝",
        })["retryable"])

    def test_failed_shot_retry_cannot_start_twice(self):
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        job = {
            "id": 905,
            "user_id": merchant["id"],
            "store_id": 1,
            "template_id": 1,
            "status": "failed",
            "shot_jobs": [
                {"order": 1, "duration": 5, "status": "failed", "retry_count": 0},
                {"order": 2, "duration": 5, "status": "failed", "retry_count": 0},
            ],
            "created_at": server.now(),
        }
        server.DB["jobs"].append(job)
        token = self.login()
        path = f"/api/video-jobs/{job['id']}/shots/1/retry"

        with patch.object(server, "process_job", return_value=None):
            self.request(path, "POST", {}, token)
            with self.assertRaises(urllib.error.HTTPError) as raised:
                self.request(path, "POST", {}, token)
            with self.assertRaises(urllib.error.HTTPError) as other_shot:
                self.request(f"/api/video-jobs/{job['id']}/shots/2/retry", "POST", {}, token)

        self.assertEqual(raised.exception.code, 409)
        raised.exception.close()
        self.assertEqual(other_shot.exception.code, 409)
        other_shot.exception.close()
        self.assertEqual(job["shot_jobs"][0]["retry_count"], 1)
        self.assertEqual(job["shot_jobs"][0]["status"], "queued")
        self.assertEqual(job["shot_jobs"][1]["retry_count"], 1)
        self.assertEqual(job["shot_jobs"][1]["status"], "queued")

    def test_refunded_job_requires_confirmation_and_recharges_once_before_retry(self):
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        job = {
            "id": 906,
            "user_id": merchant["id"],
            "store_id": 1,
            "template_id": 1,
            "status": "failed",
            "coin_cost": 1135,
            "coin_charged": True,
            "coin_refunded": True,
            "refund_reason": "已自动退回光影点",
            "shot_jobs": [{"order": 1, "duration": 5, "status": "failed", "retry_count": 0}],
            "created_at": server.now(),
        }
        server.DB["jobs"].append(job)
        starting_balance = merchant["coin_balance"]
        token = self.login()
        path = f"/api/video-jobs/{job['id']}/shots/1/retry"

        with self.assertRaises(urllib.error.HTTPError) as unconfirmed:
            self.request(path, "POST", {}, token)
        self.assertEqual(unconfirmed.exception.code, 409)
        unconfirmed.exception.close()
        self.assertEqual(merchant["coin_balance"], starting_balance)

        with patch.object(server, "process_job", return_value=None):
            self.request(path, "POST", {"confirm_recharge": True}, token)

        self.assertEqual(merchant["coin_balance"], starting_balance - job["coin_cost"])
        self.assertFalse(job["coin_refunded"])
        retry_charges = [
            item for item in server.DB["coin_transactions"]
            if item.get("related_type") == "video_job_retry" and item.get("related_id") == job["id"]
        ]
        self.assertEqual(len(retry_charges), 1)

    def test_unreachable_scene_is_rejected_before_charging_or_creating_job(self):
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        starting_balance = merchant["coin_balance"]
        person = {
            "id": 100,
            "store_id": 1,
            "kind": "person",
            "name": "测试店长",
            "url": "/platform-assets/test.png",
            "volcengine_asset_id": "asset-202607180001-test",
            "status": "normal",
        }
        scene = {
            "id": 101,
            "store_id": 1,
            "kind": "scene",
            "name": "已丢失的场景",
            "url": "/data/uploads/does-not-exist.png",
            "volcengine_asset_id": "",
            "status": "normal",
        }
        server.DB["assets"].extend([person, scene])
        server.DB["video_plans"].append({
            "id": 1,
            "user_id": merchant["id"],
            "store_id": 1,
            "status": "ready",
            "person_asset_id": person["id"],
            "scene_asset_id": scene["id"],
            "product_asset_id": None,
            "coin_cost": 1135,
        })

        with patch.dict("os.environ", {
            "VOLCENGINE_API_KEY": "test-key",
            "VOLCENGINE_ASSET_BASE_URL": "https://assets.example.test",
        }, clear=False):
            request = urllib.request.Request(
                self.base_url + "/api/video-jobs",
                data=json.dumps({"plan_id": 1, "model_profile_id": "seedance-2.0"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.login()}"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            error = json.loads(raised.exception.read().decode("utf-8"))["error"]
            raised.exception.close()

        self.assertIn("本地图片文件不存在", error)
        self.assertEqual(merchant["coin_balance"], starting_balance)
        self.assertEqual(server.DB["jobs"], [])
        self.assertEqual(server.DB["video_plans"][0]["status"], "ready")

    def test_remote_preflight_failure_is_rejected_before_charging_or_creating_job(self):
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        starting_balance = merchant["coin_balance"]
        person = {
            "id": 102,
            "store_id": 1,
            "kind": "person",
            "name": "测试店长",
            "url": "/platform-assets/test.png",
            "volcengine_asset_id": "asset-202607180001-test",
            "status": "normal",
        }
        scene = {
            "id": 103,
            "store_id": 1,
            "kind": "scene",
            "name": "公网不可达场景",
            "url": "/data/uploads/remote-scene.png",
            "volcengine_asset_id": "",
            "status": "normal",
        }
        server.DB["assets"].extend([person, scene])
        server.DB["video_plans"].append({
            "id": 2,
            "user_id": merchant["id"],
            "store_id": 1,
            "status": "ready",
            "person_asset_id": person["id"],
            "scene_asset_id": scene["id"],
            "product_asset_id": None,
            "coin_cost": 1135,
        })

        with tempfile.TemporaryDirectory() as upload_dir, \
             patch.object(server, "UPLOADS", Path(upload_dir)), \
             patch.dict(os.environ, {
                 "ASSET_STORAGE_PROVIDER": "local_tunnel",
                 "VOLCENGINE_API_KEY": "test-key",
                 "VOLCENGINE_ASSET_BASE_URL": "https://assets.example.test",
             }, clear=False), \
             patch("services.asset_delivery.preflight_reference", return_value={
                 "ready": False,
                 "message": "公网图片通道不可用",
                 "content_type": "",
             }) as preflight:
            (Path(upload_dir) / "remote-scene.png").write_bytes(PNG_BYTES)
            request = urllib.request.Request(
                self.base_url + "/api/video-jobs",
                data=json.dumps({"plan_id": 2, "model_profile_id": "seedance-2.0"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.login()}"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            error = json.loads(raised.exception.read().decode("utf-8"))["error"]
            raised.exception.close()

        self.assertIn("公网图片通道不可用", error)
        preflight.assert_called_once()
        self.assertEqual(merchant["coin_balance"], starting_balance)
        self.assertEqual(server.DB["jobs"], [])
        self.assertEqual(server.DB["video_plans"][0]["status"], "ready")

    def test_trial_mode_blocks_debug_login_and_test_recharge(self):
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        starting_balance = merchant["coin_balance"]
        with patch.dict("os.environ", {"LIGHT_MATRIX_TRIAL_MODE": "1"}, clear=False):
            debug_request = urllib.request.Request(
                self.base_url + "/api/auth/login",
                data=json.dumps({"account": "debug", "password": "debug123"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as debug_error:
                urllib.request.urlopen(debug_request, timeout=5)
            self.assertEqual(debug_error.exception.code, 403)
            debug_error.exception.close()

            token = self.login()
            order_request = urllib.request.Request(
                self.base_url + "/api/billing/orders",
                data=json.dumps({"type": "package", "item_id": "trial", "test_paid": True}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as order_error:
                urllib.request.urlopen(order_request, timeout=5)
            self.assertEqual(order_error.exception.code, 403)
            order_error.exception.close()

        self.assertEqual(merchant["coin_balance"], starting_balance)
        self.assertEqual(server.DB["billing_orders"], [])

    def test_test_payment_requires_explicit_switch_and_manual_order_needs_admin_confirmation(self):
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        starting_balance = merchant["coin_balance"]
        token = self.login()
        with patch.dict(os.environ, {
            "LIGHT_MATRIX_TRIAL_MODE": "0",
            "LIGHT_MATRIX_ALLOW_TEST_PAYMENTS": "0",
        }, clear=False):
            with self.assertRaises(urllib.error.HTTPError) as raised:
                self.request("/api/billing/orders", "POST", {
                    "type": "package", "item_id": "trial", "test_paid": True,
                }, token)
            self.assertEqual(raised.exception.code, 403)
            raised.exception.close()
            pending = self.request("/api/billing/orders", "POST", {
                "type": "package", "item_id": "trial", "test_paid": False,
            }, token)["order"]

        self.assertEqual(pending["status"], "pending")
        self.assertEqual(merchant["coin_balance"], starting_balance)
        paid = self.request(
            f"/api/admin/billing-orders/{pending['id']}/mark-paid",
            "POST",
            {},
            self.login_admin(),
        )
        self.assertEqual(paid["status"], "paid")
        self.assertEqual(merchant["coin_balance"], starting_balance + pending["points"])

    def test_uploaded_scene_file_is_removed_when_asset_is_deleted(self):
        with tempfile.TemporaryDirectory() as upload_dir, \
             patch.object(server, "UPLOADS", Path(upload_dir)), \
             patch.dict(
                 os.environ,
                 {"ASSET_STORAGE_PROVIDER": "local_tunnel"},
                 clear=False,
             ):
            token = self.login()
            created = self.request("/api/assets/scene", "POST", {
                "name": "临时测试场景",
                "scene_role": "front_desk",
                "image_data": "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode("ascii"),
            }, token)
            self.assertEqual(created["scene_role"], "front_desk")
            file_path = Path(upload_dir) / Path(created["url"]).name
            self.assertTrue(file_path.is_file())

            deleted = self.request(f"/api/assets/{created['id']}", "DELETE", token=token)
            self.assertTrue(deleted["ok"])
            self.assertFalse(file_path.exists())
            self.assertFalse(any(item["id"] == created["id"] for item in server.DB["assets"]))

    def test_tos_upload_and_delete_keep_local_cloud_and_database_consistent(self):
        fake = FakeServerTOSStorage()
        with tempfile.TemporaryDirectory() as upload_dir, \
             patch.object(server, "UPLOADS", Path(upload_dir)), \
             patch.object(
                 server,
                 "create_asset_storage_service",
                 return_value=fake_asset_storage_service(fake),
             ), \
             patch.dict(os.environ, {"ASSET_STORAGE_PROVIDER": "tos"}, clear=False):
            token = self.login()
            created = self.request("/api/assets/product", "POST", {
                "name": "云端测试产品",
                "image_data": "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode("ascii"),
            }, token)
            stored = next(item for item in server.DB["assets"] if item["id"] == created["id"])
            local_file = Path(upload_dir) / Path(created["url"]).name

            self.assertTrue(local_file.is_file())
            self.assertEqual(stored["storage_provider"], "tos")
            self.assertEqual(stored["storage_status"], "ready")
            self.assertEqual(len(fake.uploaded), 1)
            self.assertEqual(created["delivery"]["method"], "tos_private")
            self.assertTrue(created["delivery"]["ready"])
            self.assertNotIn("storage_key", created)
            self.assertNotIn("storage_etag", created)
            self.assertNotIn("volcengine_asset_id", created)
            self.assertNotIn("reference", created["delivery"])

            deleted = self.request(f"/api/assets/{created['id']}", "DELETE", token=token)
            self.assertTrue(deleted["ok"])
            self.assertEqual(fake.deleted, [stored["storage_key"]])
            self.assertFalse(local_file.exists())
            self.assertFalse(any(item["id"] == created["id"] for item in server.DB["assets"]))

    def test_tos_upload_failure_rolls_back_local_file_and_database(self):
        fake = FakeServerTOSStorage()
        fake.fail_upload = True
        with tempfile.TemporaryDirectory() as upload_dir, \
             patch.object(server, "UPLOADS", Path(upload_dir)), \
             patch.object(
                 server,
                 "create_asset_storage_service",
                 return_value=fake_asset_storage_service(fake),
             ), \
             patch.dict(os.environ, {"ASSET_STORAGE_PROVIDER": "tos"}, clear=False):
            token = self.login()
            request = urllib.request.Request(
                self.base_url + "/api/assets/scene",
                data=json.dumps({
                    "name": "失败场景",
                    "image_data": "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode("ascii"),
                }).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 503)
            raised.exception.close()
            self.assertEqual(list(Path(upload_dir).iterdir()), [])
            self.assertFalse(any(item.get("name") == "失败场景" for item in server.DB["assets"]))

    def test_tos_database_save_failure_rolls_back_cloud_local_and_memory(self):
        fake = FakeServerTOSStorage()
        with tempfile.TemporaryDirectory() as upload_dir, \
             patch.object(server, "UPLOADS", Path(upload_dir)), \
             patch.object(
                 server,
                 "create_asset_storage_service",
                 return_value=fake_asset_storage_service(fake),
             ), \
             patch.dict(os.environ, {"ASSET_STORAGE_PROVIDER": "tos"}, clear=False):
            token = self.login()
            request = urllib.request.Request(
                self.base_url + "/api/assets/product",
                data=json.dumps({
                    "name": "数据库失败产品",
                    "image_data": "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode("ascii"),
                }).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
                method="POST",
            )
            with patch.object(server, "save_db", side_effect=OSError("simulated database outage")):
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(request, timeout=5)

            self.assertEqual(raised.exception.code, 500)
            raised.exception.close()
            self.assertEqual(len(fake.uploaded), 1)
            self.assertEqual(fake.deleted, [fake.uploaded[0][0]])
            self.assertEqual(list(Path(upload_dir).iterdir()), [])
            self.assertFalse(any(item.get("name") == "数据库失败产品" for item in server.DB["assets"]))

    def test_tos_double_failure_keeps_local_record_and_durable_cleanup_manifest(self):
        fake = FakeServerTOSStorage()
        fake.fail_delete = True
        with tempfile.TemporaryDirectory() as upload_dir, \
             tempfile.TemporaryDirectory() as backup_dir, \
             patch.object(server, "UPLOADS", Path(upload_dir)), \
             patch.object(server, "BACKUPS", Path(backup_dir)), \
             patch.object(
                 server,
                 "create_asset_storage_service",
                 return_value=fake_asset_storage_service(fake),
             ), \
             patch.dict(os.environ, {"ASSET_STORAGE_PROVIDER": "tos"}, clear=False):
            token = self.login()
            request = urllib.request.Request(
                self.base_url + "/api/assets/product",
                data=json.dumps({
                    "name": "待人工清理产品",
                    "image_data": "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode("ascii"),
                }).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
                method="POST",
            )
            with patch.object(server, "save_db", side_effect=OSError("simulated database outage")):
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(request, timeout=5)

            self.assertEqual(raised.exception.code, 500)
            raised.exception.close()
            pending = next(item for item in server.DB["assets"] if item.get("name") == "待人工清理产品")
            self.assertEqual(pending["storage_status"], "delete_pending")
            self.assertTrue((Path(upload_dir) / Path(pending["url"]).name).is_file())
            manifests = list(Path(backup_dir).glob("tos-cleanup-pending-*.json"))
            self.assertEqual(len(manifests), 1)
            manifest = json.loads(manifests[0].read_text("utf-8"))
            self.assertEqual(manifest["storage_key"], pending["storage_key"])
            self.assertEqual(manifest["asset_id"], pending["id"])

    def test_tos_delete_failure_keeps_an_unusable_retryable_record(self):
        fake = FakeServerTOSStorage()
        with tempfile.TemporaryDirectory() as upload_dir, \
             patch.object(server, "UPLOADS", Path(upload_dir)), \
             patch.object(
                 server,
                 "create_asset_storage_service",
                 return_value=fake_asset_storage_service(fake),
             ), \
             patch.dict(os.environ, {"ASSET_STORAGE_PROVIDER": "tos"}, clear=False):
            token = self.login()
            created = self.request("/api/assets/scene", "POST", {
                "name": "待重试场景",
                "image_data": "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode("ascii"),
            }, token)
            local_file = Path(upload_dir) / Path(created["url"]).name
            fake.fail_delete = True
            request = urllib.request.Request(
                self.base_url + f"/api/assets/{created['id']}",
                headers={"Authorization": f"Bearer {token}"},
                method="DELETE",
            )
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, 503)
            raised.exception.close()

            stored = next(item for item in server.DB["assets"] if item["id"] == created["id"])
            self.assertEqual(stored["status"], "delete_pending")
            self.assertEqual(stored["storage_status"], "delete_pending")
            self.assertTrue(local_file.exists())
            merchant_view = self.request("/api/assets", token=token)["items"]
            item = next(value for value in merchant_view if value["id"] == created["id"])
            self.assertFalse(item["delivery"]["ready"])

            fake.fail_delete = False
            retried = self.request(f"/api/assets/{created['id']}", "DELETE", token=token)
            self.assertTrue(retried["ok"])
            self.assertFalse(local_file.exists())
            self.assertFalse(any(value["id"] == created["id"] for value in server.DB["assets"]))
            self.assertEqual(fake.deleted, [stored["storage_key"]])

    def test_store_delete_can_retry_after_a_partial_tos_cleanup_failure(self):
        fake = FakeServerTOSStorage()
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        second_store = {
            "id": 2,
            "user_id": merchant["id"],
            "name": "待清理测试门店",
            "industry": "美业",
            "city": "杭州",
            "main_project": "补水护理",
            "created_at": server.now(),
        }
        server.DB["stores"].append(second_store)
        cloud_keys = [
            "trial-assets/store-2/scene/scene-a.png",
            "trial-assets/store-2/product/product-b.png",
        ]
        assets = [
            {
                "id": 201,
                "store_id": 2,
                "kind": "scene",
                "name": "场景 A",
                "url": "/data/uploads/store-2-scene.png",
                "status": "normal",
                "storage_provider": "tos",
                "storage_status": "ready",
                "storage_key": cloud_keys[0],
            },
            {
                "id": 202,
                "store_id": 2,
                "kind": "product",
                "name": "产品 B",
                "url": "/data/uploads/store-2-product.png",
                "status": "normal",
                "storage_provider": "tos",
                "storage_status": "ready",
                "storage_key": cloud_keys[1],
            },
            {
                "id": 203,
                "store_id": 2,
                "kind": "person",
                "name": "人物 C",
                "url": "/data/uploads/store-2-person.png",
                "status": "normal",
                "consent_checked": True,
            },
        ]
        server.DB["assets"].extend(assets)
        server.DB["portrait_verifications"].append({
            "id": 31,
            "store_id": 2,
            "person_asset_id": 203,
            "status": "qr_ready",
            "qr_image_url": "/data/uploads/portrait-qr-31-test.png",
        })

        with tempfile.TemporaryDirectory() as root_dir:
            test_root = Path(root_dir)
            upload_dir = test_root / "data" / "uploads"
            upload_dir.mkdir(parents=True)
            patches = (
                patch.object(server, "ROOT", test_root),
                patch.object(server, "UPLOADS", upload_dir),
                patch.object(
                    server,
                    "create_asset_storage_service",
                    return_value=fake_asset_storage_service(fake),
                ),
                patch.dict(os.environ, {"ASSET_STORAGE_PROVIDER": "tos"}, clear=False),
            )
            with patches[0], patches[1], patches[2], patches[3]:
                for filename in (
                    "store-2-scene.png", "store-2-product.png", "store-2-person.png",
                    "portrait-qr-31-test.png",
                ):
                    (upload_dir / filename).write_bytes(PNG_BYTES)
                token = self.login()
                fake.fail_delete_keys.add(cloud_keys[1])
                request = urllib.request.Request(
                    self.base_url + "/api/stores/2",
                    headers={"Authorization": f"Bearer {token}"},
                    method="DELETE",
                )
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(raised.exception.code, 503)
                raised.exception.close()
                self.assertTrue(any(store["id"] == 2 for store in server.DB["stores"]))
                self.assertEqual(len([asset for asset in server.DB["assets"] if asset["store_id"] == 2]), 3)
                self.assertFalse((upload_dir / "store-2-scene.png").exists())
                self.assertTrue((upload_dir / "store-2-product.png").exists())

                fake.fail_delete_keys.clear()
                retried = self.request("/api/stores/2", "DELETE", token=token)
                self.assertTrue(retried["ok"])
                self.assertFalse(any(store["id"] == 2 for store in server.DB["stores"]))
                self.assertFalse(any(asset["store_id"] == 2 for asset in server.DB["assets"]))
                self.assertFalse(any(item.get("store_id") == 2 for item in server.DB["portrait_verifications"]))
                self.assertEqual(list(upload_dir.iterdir()), [])
                self.assertEqual(fake.deleted, [cloud_keys[0], cloud_keys[0], cloud_keys[1]])

    def _wait_idea_batch(self, token, batch_id, statuses, timeout=3):
        deadline = time.time() + timeout
        latest = None
        while time.time() < deadline:
            latest = self.request(f"/api/ad-idea-batches/{batch_id}", token=token)["batch"]
            if latest["status"] in statuses:
                return latest
            time.sleep(0.02)
        self.fail(f"idea batch did not reach {statuses}: {latest}")

    def test_batch_candidate_call_matches_real_generator_signature(self):
        scope = {
            "store": {"id": 1, "name": "签名测试门店", "main_project": "头皮养护"},
            "ad_kind": "project",
            "object_name": "头皮养护",
            "object_description": "不要硬推",
            "person": None,
            "scene": None,
            "product": None,
            "video_goal": "project_ad",
            "presenter_mode": "platform",
            "presenter_preference": "auto",
            "creation_mode": "creative",
            "target_duration": 30,
            "creative_module_ids": ["history-china-court"],
            "creative_card": {"opening_hook": "当堂翻案"},
        }
        generated = {
            "title": "真实签名可以调用",
            "visual_hook": "第一秒翻开案卷",
            "core_selling_point": "先判断再选择",
        }
        with patch.object(
            server,
            "generate_ad_idea_candidate",
            autospec=True,
            return_value=(generated, "volcengine", None),
        ) as generate_candidate:
            result = server.generate_batch_candidate(
                {"locked_scope": scope},
                {"route_id": "story_conflict"},
            )

        self.assertEqual(result["idea"], generated)
        self.assertEqual(result["source"], "ai")
        generate_candidate.assert_called_once_with(
            store=scope["store"],
            ad_kind="project",
            object_name="头皮养护",
            route_id="story_conflict",
            object_description="不要硬推",
            person=None,
            scene=None,
            product=None,
            video_goal="project_ad",
            presenter_mode="platform",
            creation_mode="creative",
            target_duration=30,
            creative_module_ids=["history-china-court"],
            creative_card={"opening_hook": "当堂翻案"},
        )

    def test_all_failed_idea_batch_releases_and_allows_a_new_group(self):
        token = self.login()
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        starting_balance = merchant["coin_balance"]

        def always_fail(**_kwargs):
            raise RuntimeError("simulated candidate failure")

        with patch.object(server, "generate_ad_idea_candidate", side_effect=always_fail):
            created = self.request("/api/ad-idea-batches", "POST", {
                "request_id": "allfailedbatch01",
                "initial_batch": True,
                "video_goal": "project_ad",
                "ad_kind": "project",
                "presenter_mode": "platform",
                "target_duration": 30,
                "object_name": "头皮养护",
            }, token)
            failed = self._wait_idea_batch(token, created["batch"]["id"], {"failed"})

        stored = next(
            item for item in server.DB["ad_idea_batches"]
            if item["id"] == created["batch"]["id"]
        )
        self.assertEqual(failed["ready_count"], 0)
        self.assertEqual(stored["billing_status"], "released")
        self.assertEqual(stored["billing_authorization"]["status"], "released")
        self.assertTrue(all(not item["retryable"] for item in failed["candidates"]))
        self.assertEqual(merchant["coin_balance"], starting_balance)
        self.assertEqual(merchant.get("weekly_free_idea_refresh", {}).get("used_count", 0), 0)
        state = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project"
            "&presenter_mode=platform&target_duration=30",
            token=token,
        )
        self.assertIsNone(state["active_batch_id"])
        self.assertTrue(state["initial_batch_available"])

        route_indexes = {
            "story_conflict": 0,
            "visual_symbol": 1,
            "counterintuitive_reframe": 2,
        }

        def succeed(**kwargs):
            ideas = _fallback_ideas(
                server.store_for(merchant["id"]),
                "project_ad",
                "project",
                "头皮养护",
                target_duration=30,
            )["ideas"]
            return ideas[route_indexes[kwargs["route_id"]]], "volcengine", None

        with patch.object(server, "generate_ad_idea_candidate", side_effect=succeed):
            restarted = self.request("/api/ad-idea-batches", "POST", {
                "request_id": "afterallfailed01",
                "initial_batch": True,
                "video_goal": "project_ad",
                "ad_kind": "project",
                "presenter_mode": "platform",
                "target_duration": 30,
                "object_name": "头皮养护",
            }, token)
            finished = self._wait_idea_batch(token, restarted["batch"]["id"], {"ready_ai"})
        self.assertIsNotNone(finished["idea_record_id"])

    def test_partial_failed_idea_batch_stays_retryable(self):
        route_indexes = {
            "story_conflict": 0,
            "visual_symbol": 1,
            "counterintuitive_reframe": 2,
        }

        def partially_fail(**kwargs):
            if kwargs["route_id"] == "visual_symbol":
                raise RuntimeError("simulated one-candidate failure")
            ideas = _fallback_ideas(
                kwargs["store"],
                kwargs["video_goal"],
                kwargs["ad_kind"],
                kwargs["object_name"],
                target_duration=kwargs["target_duration"],
            )["ideas"]
            return ideas[route_indexes[kwargs["route_id"]]], "volcengine", None

        token = self.login()
        with patch.object(server, "generate_ad_idea_candidate", side_effect=partially_fail):
            created = self.request("/api/ad-idea-batches", "POST", {
                "request_id": "partialfailed01",
                "initial_batch": True,
                "video_goal": "project_ad",
                "ad_kind": "project",
                "presenter_mode": "platform",
                "target_duration": 30,
                "object_name": "头皮养护",
            }, token)
            waiting = self._wait_idea_batch(token, created["batch"]["id"], {"awaiting_retry"})

        self.assertEqual(waiting["ready_count"], 2)
        failed = [item for item in waiting["candidates"] if item["status"] == "failed"]
        self.assertEqual(len(failed), 1)
        self.assertTrue(failed[0]["retryable"])
        state = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project"
            "&presenter_mode=platform&target_duration=30",
            token=token,
        )
        self.assertEqual(state["active_batch_id"], created["batch"]["id"])

    def test_stale_all_failed_batch_is_closed_during_startup_migration(self):
        batch_id = 99001
        state_id = 99002
        server.DB["ad_idea_batches"].append({
            "id": batch_id,
            "user_id": 1,
            "store_id": 1,
            "status": "awaiting_retry",
            "idea_record_id": None,
            "billing_status": "reserved",
            "billing_authorization": {"status": "reserved", "mode": "initial"},
            "candidates": [
                {
                    "candidate_id": f"failed-{index}",
                    "status": "failed",
                    "retryable": True,
                    "failure_message": "old failure",
                }
                for index in range(3)
            ],
        })
        server.DB["idea_goal_states"].append({
            "id": state_id,
            "user_id": 1,
            "store_id": 1,
            "active_batch_id": batch_id,
        })

        changed = server.mark_interrupted_batches(server.DB, lambda: "2026-07-23T20:00:00+08:00")

        self.assertTrue(changed)
        batch = next(item for item in server.DB["ad_idea_batches"] if item["id"] == batch_id)
        state = next(item for item in server.DB["idea_goal_states"] if item["id"] == state_id)
        self.assertEqual(batch["status"], "failed")
        self.assertEqual(batch["billing_status"], "released")
        self.assertEqual(batch["billing_authorization"]["status"], "released")
        self.assertIsNone(state["active_batch_id"])

    def test_progressive_idea_batch_persists_real_completion_order_and_settles_once(self):
        route_indexes = {
            "story_conflict": 0,
            "visual_symbol": 1,
            "counterintuitive_reframe": 2,
        }
        delays = {"story_conflict": 0.12, "visual_symbol": 0.02, "counterintuitive_reframe": 0.06}
        concurrency = {"active": 0, "max": 0}
        concurrency_lock = threading.Lock()

        def fake_candidate(store, ad_kind, object_name, route_id, **kwargs):
            with concurrency_lock:
                concurrency["active"] += 1
                concurrency["max"] = max(concurrency["max"], concurrency["active"])
            try:
                time.sleep(delays[route_id])
                ideas = _fallback_ideas(
                    store, "project_ad", ad_kind, object_name, target_duration=30,
                )["ideas"]
                return ideas[route_indexes[route_id]], "volcengine", None
            finally:
                with concurrency_lock:
                    concurrency["active"] -= 1

        token = self.login()
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        starting_balance = merchant["coin_balance"]
        model_config = {**server.text_llm_config(), "max_concurrency": 2}
        with (
            patch.object(server, "generate_ad_idea_candidate", side_effect=fake_candidate),
            patch.object(server, "text_llm_config", return_value=model_config),
        ):
            created = self.request("/api/ad-idea-batches", "POST", {
                "request_id": "progressivebatch01",
                "initial_batch": True,
                "video_goal": "project_ad",
                "ad_kind": "project",
                "presenter_mode": "platform",
                "target_duration": 30,
                "object_name": "补水护理",
            }, token)
            batch_id = created["batch"]["id"]
            state_during = self.request(
                "/api/ad-idea-state?video_goal=project_ad&ad_kind=project"
                "&presenter_mode=platform&target_duration=30",
                token=token,
            )
            self.assertEqual(state_during["active_batch_id"], batch_id)
            finished = self._wait_idea_batch(token, batch_id, {"ready_ai"})

        revealed = sorted(finished["candidates"], key=lambda item: item["display_order"])
        self.assertEqual(
            [item["route_id"] for item in revealed],
            ["visual_symbol", "counterintuitive_reframe", "story_conflict"],
        )
        self.assertEqual(concurrency["max"], 2)
        self.assertIsNotNone(finished["idea_record_id"])
        self.assertEqual(
            [item["title"] for item in finished["idea_record"]["ideas_json"]["ideas"]],
            [item["result"]["title"] for item in revealed],
        )
        self.assertEqual(finished["idea_record"]["billing_status"], "free_initial")
        self.assertEqual(merchant["coin_balance"], starting_balance)
        self.assertEqual(len(server.DB["ad_ideas"]), 1)
        replay = self.request("/api/ad-idea-batches", "POST", {
            "request_id": "progressivebatch01",
            "initial_batch": True,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "target_duration": 30,
            "object_name": "不会再次生成",
        }, token)
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(replay["batch"]["id"], batch_id)
        self.assertEqual(len(server.DB["ad_ideas"]), 1)

    def test_exact_idea_scope_uses_chat_version_and_ignores_irrelevant_product(self):
        route_indexes = {
            "story_conflict": 0,
            "visual_symbol": 1,
            "counterintuitive_reframe": 2,
        }

        def fake_candidate(store, ad_kind, object_name, route_id, **kwargs):
            ideas = _fallback_ideas(
                store, "project_ad", ad_kind, object_name, target_duration=30,
            )["ideas"]
            return ideas[route_indexes[route_id]], "volcengine", None

        token = self.login()
        chat = self.request("/api/creative-chats", "POST", {
            "target_duration": 30,
            "object_name": "scope-project",
            "object_description": "scope-description",
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
        }, token)["chat"]
        product_id = 99001
        server.DB["assets"].append({
            "id": product_id,
            "store_id": 1,
            "kind": "product",
            "name": "仅用于范围归一化测试",
            "url": "/data/uploads/scope-product.png",
            "status": "normal",
            "created_at": server.now(),
        })
        with patch.object(server, "generate_ad_idea_candidate", side_effect=fake_candidate):
            created = self.request("/api/ad-idea-batches", "POST", {
                "request_id": "exactscopechat01",
                "initial_batch": True,
                "video_goal": "project_ad",
                "ad_kind": "project",
                "presenter_mode": "platform",
                "creation_mode": "creative",
                "target_duration": 30,
                "object_name": "scope-project",
                "object_description": "scope-description",
                "creative_chat_id": chat["id"],
            }, token)
            finished = self._wait_idea_batch(token, created["batch"]["id"], {"ready_ai"})

        base_query = {
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "creation_mode": "creative",
            "target_duration": 30,
            "object_name": "scope-project",
            "object_description": "scope-description",
            "creative_chat_id": chat["id"],
            "creative_chat_version_id": chat["applied_version_id"],
            # A stale client may still carry a selected product in project mode.
            "product_asset_id": product_id,
        }
        exact = self.request(
            "/api/ad-idea-state?" + urllib.parse.urlencode(base_query),
            token=token,
        )
        self.assertEqual(
            exact["state"]["idea_record"]["id"],
            finished["idea_record"]["id"],
        )

        wrong_version = dict(base_query)
        wrong_version["creative_chat_version_id"] = chat["applied_version_id"] + 1
        mismatched = self.request(
            "/api/ad-idea-state?" + urllib.parse.urlencode(wrong_version),
            token=token,
        )
        self.assertIsNone(mismatched["state"]["idea_record"])
        self.assertIsNone(mismatched["active_batch_id"])

    def test_fallback_batch_requires_explicit_free_keep_and_releases_active_scope(self):
        route_indexes = {
            "story_conflict": 0,
            "visual_symbol": 1,
            "counterintuitive_reframe": 2,
        }

        def fake_candidate(store, ad_kind, object_name, route_id, **kwargs):
            ideas = _fallback_ideas(
                store, "project_ad", ad_kind, object_name, target_duration=30,
            )["ideas"]
            source = "fallback" if route_id == "visual_symbol" else "volcengine"
            return ideas[route_indexes[route_id]], source, "simulated timeout" if source == "fallback" else None

        token = self.login()
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        starting_balance = merchant["coin_balance"]
        with patch.object(server, "generate_ad_idea_candidate", side_effect=fake_candidate):
            created = self.request("/api/ad-idea-batches", "POST", {
                "request_id": "fallbackbatch001",
                "initial_batch": True,
                "video_goal": "project_ad",
                "ad_kind": "project",
                "presenter_mode": "platform",
                "target_duration": 30,
                "object_name": "补水护理",
            }, token)
            batch = self._wait_idea_batch(token, created["batch"]["id"], {"ready_fallback"})

        self.assertIsNone(batch["idea_record_id"])
        self.assertEqual(server.DB["ad_ideas"], [])
        self.assertEqual(merchant["coin_balance"], starting_balance)
        kept = self.request(
            f"/api/ad-idea-batches/{batch['id']}/keep-fallback", "POST", {}, token,
        )
        self.assertEqual(kept["idea_record"]["billing_status"], "free_fallback")
        self.assertEqual(kept["idea_record"]["coin_cost"], 0)
        self.assertEqual(merchant.get("weekly_free_idea_refresh", {}).get("used_count", 0), 0)
        self.assertIsNone(kept["state"]["active_batch_id"])
        self.assertIsNone(
            self.request(
                "/api/ad-idea-state?video_goal=project_ad&ad_kind=project"
                "&presenter_mode=platform&target_duration=30",
                token=token,
            )["active_batch_id"]
        )

    def test_retry_only_replaces_fallback_candidate_and_finishes_same_batch(self):
        route_indexes = {
            "story_conflict": 0,
            "visual_symbol": 1,
            "counterintuitive_reframe": 2,
        }
        attempts = {"visual_symbol": 0}

        def fake_candidate(store, ad_kind, object_name, route_id, **kwargs):
            ideas = _fallback_ideas(
                store, "project_ad", ad_kind, object_name, target_duration=30,
            )["ideas"]
            if route_id == "visual_symbol":
                attempts[route_id] += 1
                source = "fallback" if attempts[route_id] == 1 else "volcengine"
            else:
                source = "volcengine"
            return ideas[route_indexes[route_id]], source, "first call failed" if source == "fallback" else None

        token = self.login()
        with patch.object(server, "generate_ad_idea_candidate", side_effect=fake_candidate):
            created = self.request("/api/ad-idea-batches", "POST", {
                "request_id": "retryonebatch01",
                "initial_batch": True,
                "video_goal": "project_ad",
                "ad_kind": "project",
                "presenter_mode": "platform",
                "target_duration": 30,
                "object_name": "补水护理",
            }, token)
            batch = self._wait_idea_batch(token, created["batch"]["id"], {"ready_fallback"})
            fallback = next(item for item in batch["candidates"] if item["status"] == "ready_fallback")
            preserved = {
                item["candidate_id"]: item["attempt_count"]
                for item in batch["candidates"]
                if item["candidate_id"] != fallback["candidate_id"]
            }
            self.request(
                f"/api/ad-idea-batches/{batch['id']}/candidates/"
                f"{fallback['candidate_id']}/retry",
                "POST",
                {},
                token,
            )
            finished = self._wait_idea_batch(token, batch["id"], {"ready_ai"})

        retried = next(
            item for item in finished["candidates"]
            if item["candidate_id"] == fallback["candidate_id"]
        )
        self.assertEqual(retried["attempt_count"], 2)
        self.assertEqual(retried["result_source"], "ai")
        for candidate_id, attempt_count in preserved.items():
            current = next(
                item for item in finished["candidates"]
                if item["candidate_id"] == candidate_id
            )
            self.assertEqual(current["attempt_count"], attempt_count)
        self.assertEqual(len(server.DB["ad_ideas"]), 1)

    def test_only_one_active_billable_idea_batch_is_allowed_per_user(self):
        entered = threading.Event()
        release = threading.Event()
        route_indexes = {
            "story_conflict": 0,
            "visual_symbol": 1,
            "counterintuitive_reframe": 2,
        }

        def slow_candidate(store, ad_kind, object_name, route_id, **kwargs):
            entered.set()
            release.wait(2)
            ideas = _fallback_ideas(
                store, "project_ad", ad_kind, object_name, target_duration=30,
            )["ideas"]
            return ideas[route_indexes[route_id]], "volcengine", None

        token = self.login()
        with patch.object(server, "generate_ad_idea_candidate", side_effect=slow_candidate):
            first = self.request("/api/ad-idea-batches", "POST", {
                "request_id": "activebatch0001",
                "initial_batch": True,
                "video_goal": "project_ad",
                "ad_kind": "project",
                "presenter_mode": "platform",
                "target_duration": 30,
                "object_name": "补水护理",
            }, token)
            self.assertTrue(entered.wait(1))
            try:
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    self.request("/api/ad-idea-batches", "POST", {
                        "request_id": "activebatch0002",
                        "video_goal": "project_ad",
                        "ad_kind": "project",
                        "presenter_mode": "platform",
                        "target_duration": 30,
                        "object_name": "另一个方向",
                    }, token)
                self.assertEqual(raised.exception.code, 409)
                payload = json.loads(raised.exception.read().decode("utf-8"))
                raised.exception.close()
                self.assertEqual(payload["active_batch_id"], first["batch"]["id"])
            finally:
                release.set()
            self._wait_idea_batch(token, first["batch"]["id"], {"ready_ai"})

    def test_paid_idea_batch_settles_once_and_idempotent_replay_never_recharges(self):
        route_indexes = {
            "story_conflict": 0,
            "visual_symbol": 1,
            "counterintuitive_reframe": 2,
        }

        def fake_candidate(store, ad_kind, object_name, route_id, **kwargs):
            ideas = _fallback_ideas(
                store, "project_ad", ad_kind, object_name, target_duration=30,
            )["ideas"]
            return ideas[route_indexes[route_id]], "volcengine", None

        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        free = server.free_refresh_status(merchant)
        merchant["weekly_free_idea_refresh"]["used_count"] = free["free_limit"]
        starting_balance = merchant["coin_balance"]
        cost = server.BILLING_COSTS["idea_refresh"]
        token = self.login()
        payload = {
            "request_id": "paidbatchonce01",
            "max_coin_cost": cost,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "target_duration": 30,
            "object_name": "补水护理",
        }
        with patch.object(server, "generate_ad_idea_candidate", side_effect=fake_candidate):
            created = self.request("/api/ad-idea-batches", "POST", payload, token)
            finished = self._wait_idea_batch(
                token, created["batch"]["id"], {"ready_ai"},
            )

        self.assertEqual(finished["idea_record"]["billing_status"], "charged")
        self.assertEqual(finished["idea_record"]["coin_cost"], cost)
        self.assertEqual(merchant["coin_balance"], starting_balance - cost)
        charges = [
            item for item in server.DB["coin_transactions"]
            if item.get("related_type") == "ad_idea"
        ]
        self.assertEqual(len(charges), 1)
        replay = self.request("/api/ad-idea-batches", "POST", payload, token)
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(merchant["coin_balance"], starting_balance - cost)
        self.assertEqual(
            len([
                item for item in server.DB["coin_transactions"]
                if item.get("related_type") == "ad_idea"
            ]),
            1,
        )

    def test_shot_download_is_authenticated_streamed_and_not_public_static(self):
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        job = {
            "id": 950,
            "user_id": merchant["id"],
            "store_id": 1,
            "template_id": 1,
            "status": "generating_shot_2",
            "shot_jobs": [{
                "order": 5,
                "duration": 8,
                "status": "success",
                "result_url": "/data/videos/job-950-shot-5.mp4",
            }],
            "created_at": server.now(),
        }
        server.DB["jobs"].append(job)
        token = self.login()
        original_balance = merchant["coin_balance"]
        original_transactions = len(server.DB["coin_transactions"])
        payload = b"\x00\x00\x00\x18ftypmp42shot-five-bytes"

        with tempfile.TemporaryDirectory() as video_dir, patch.object(server, "VIDEOS", Path(video_dir)):
            (Path(video_dir) / "job-950-shot-5.mp4").write_bytes(payload)
            request = urllib.request.Request(
                self.base_url + "/api/video-jobs/950/shots/5/download",
                headers={"Authorization": f"Bearer {token}"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                self.assertEqual(response.read(), payload)
                self.assertEqual(response.headers["Content-Type"], "video/mp4")
                self.assertEqual(int(response.headers["Content-Length"]), len(payload))
                self.assertEqual(response.headers["Cache-Control"], "private, no-store")
                self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
                disposition = response.headers["Content-Disposition"]
                self.assertIn('filename="light-matrix-job-950-shot-05-8s.mp4"', disposition)
                self.assertIn("filename*=UTF-8''", disposition)

            job["status"] = "failed"
            with urllib.request.urlopen(request, timeout=5) as response:
                self.assertEqual(response.read(), payload)

            admin_request = urllib.request.Request(
                self.base_url + "/api/video-jobs/950/shots/5/download",
                headers={"Authorization": f"Bearer {self.login_admin()}"},
            )
            with urllib.request.urlopen(admin_request, timeout=5) as response:
                self.assertEqual(response.read(), payload)

            with self.assertRaises(urllib.error.HTTPError) as public_static:
                urllib.request.urlopen(
                    self.base_url + "/data/videos/job-950-shot-5.mp4",
                    timeout=5,
                )
            self.assertEqual(public_static.exception.code, 404)
            public_static.exception.close()

        self.assertEqual(merchant["coin_balance"], original_balance)
        self.assertEqual(len(server.DB["coin_transactions"]), original_transactions)

    def test_shot_download_hides_ownership_and_rejects_unready_or_unsafe_files(self):
        merchant = next(user for user in server.DB["users"] if user["account"] == "meili001")
        other_user = {
            "id": 44,
            "account": "other-merchant",
            "password_hash": server.password_hash("other-pass"),
            "role": "merchant",
            "quota_total": 1,
            "quota_used": 0,
            "coin_balance": 100,
            "enabled": True,
            "created_at": server.now(),
        }
        server.DB["users"].append(other_user)
        server.DB["stores"].append({
            "id": 44,
            "user_id": other_user["id"],
            "name": "其他门店",
            "industry": "美业",
            "main_project": "测试项目",
            "created_at": server.now(),
        })
        other_token = self.request(
            "/api/auth/login",
            "POST",
            {"account": "other-merchant", "password": "other-pass"},
        )["token"]
        job = {
            "id": 951,
            "user_id": merchant["id"],
            "store_id": 1,
            "template_id": 1,
            "status": "running",
            "shot_jobs": [{
                "order": 1,
                "duration": 7,
                "status": "queued",
                "result_url": "/data/videos/job-951-shot-1.mp4",
            }],
            "created_at": server.now(),
        }
        server.DB["jobs"].append(job)
        path = "/api/video-jobs/951/shots/1/download"

        for token, expected_status in ((None, 401), (other_token, 404)):
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            request = urllib.request.Request(self.base_url + path, headers=headers)
            with self.assertRaises(urllib.error.HTTPError) as raised:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(raised.exception.code, expected_status)
            raised.exception.close()

        owner_token = self.login()
        owner_request = urllib.request.Request(
            self.base_url + path,
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        with self.assertRaises(urllib.error.HTTPError) as unready:
            urllib.request.urlopen(owner_request, timeout=5)
        self.assertEqual(unready.exception.code, 409)
        unready.exception.close()

        with tempfile.TemporaryDirectory() as video_dir, patch.object(server, "VIDEOS", Path(video_dir)):
            shot = job["shot_jobs"][0]
            shot["status"] = "success"
            for unsafe_url in (
                "/data/videos/../db.json",
                "/data/videos/job-999-shot-1.mp4",
                "https://example.test/job-951-shot-1.mp4",
                "/data/uploads/job-951-shot-1.mp4",
            ):
                shot["result_url"] = unsafe_url
                with self.assertRaises(urllib.error.HTTPError) as unsafe:
                    urllib.request.urlopen(owner_request, timeout=5)
                self.assertEqual(unsafe.exception.code, 404)
                unsafe.exception.close()

            shot["result_url"] = "/data/videos/job-951-shot-1.mp4"
            with self.assertRaises(urllib.error.HTTPError) as missing:
                urllib.request.urlopen(owner_request, timeout=5)
            self.assertEqual(missing.exception.code, 404)
            missing.exception.close()

            outside = Path(video_dir).parent / "outside-shot.mp4"
            outside.write_bytes(b"outside")
            symlink = Path(video_dir) / "job-951-shot-1.mp4"
            try:
                symlink.symlink_to(outside)
                with self.assertRaises(urllib.error.HTTPError) as escaped:
                    urllib.request.urlopen(owner_request, timeout=5)
                self.assertEqual(escaped.exception.code, 404)
                escaped.exception.close()
            finally:
                symlink.unlink(missing_ok=True)
                outside.unlink(missing_ok=True)

    def test_video_job_activity_recognizes_any_positive_shot_number(self):
        for status in (
            "planning",
            "generating",
            "generating_shot_1",
            "generating_shot_5",
            "generating_shot_27",
            "composing",
        ):
            self.assertTrue(server.is_active_video_job_status(status))
        for status in ("success", "failed", "generating_shot_0", "generating_shot_x"):
            self.assertFalse(server.is_active_video_job_status(status))

    def test_legacy_compatible_record_is_separate_and_exact_state_wins(self):
        token = self.login()
        legacy = {
            "id": 9701,
            "user_id": 2,
            "store_id": 1,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "ideas_json": {"ideas": [{"title": "历史默认一"}, {"title": "历史默认二"}, {"title": "历史默认三"}]},
            "selected_idea_index": 0,
            "status": "active",
            "created_at": server.now(),
        }
        server.DB["ad_ideas"].append(legacy)
        response = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project"
            "&presenter_mode=platform&presenter_preference=auto"
            "&creation_mode=standard&target_duration=30",
            token=token,
        )
        self.assertIsNone(response["state"])
        self.assertTrue(response["legacy_compatible"])
        self.assertEqual(response["legacy_compatible_record"]["id"], legacy["id"])

        exact = {
            **legacy,
            "id": 9702,
            "presenter_preference": "auto",
            "creation_mode": "standard",
            "target_duration": 30,
        }
        server.DB["ad_ideas"].append(exact)
        state = server.idea_goal_state_for(
            2, 1, "project_ad", "project", True, "platform",
            "standard", 30, [], "auto",
        )
        state["idea_record_id"] = exact["id"]
        response = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project"
            "&presenter_mode=platform&presenter_preference=auto"
            "&creation_mode=standard&target_duration=30",
            token=token,
        )
        self.assertEqual(response["state"]["idea_record"]["id"], exact["id"])
        self.assertFalse(response["legacy_compatible"])
        self.assertIsNone(response["legacy_compatible_record"])

    def test_auto_can_restore_and_continue_a_legacy_own_presenter_record(self):
        token = self.login()
        legacy = {
            "id": 9703,
            "user_id": 2,
            "store_id": 1,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "own",
            "ideas_json": {"ideas": [{
                "title": "旧商家真人方案",
                "required_assets": ["person"],
            }]},
            "selected_idea_index": 0,
            "status": "active",
            "created_at": server.now(),
        }
        server.DB["ad_ideas"].append(legacy)
        restored = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project"
            "&presenter_mode=platform&presenter_preference=auto",
            token=token,
        )
        self.assertIsNone(restored["state"])
        self.assertEqual(restored["legacy_compatible_record"]["id"], legacy["id"])
        self.assertFalse(restored["initial_batch_available"])

        explicit_platform = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project"
            "&presenter_mode=platform&presenter_preference=platform",
            token=token,
        )
        self.assertIsNone(explicit_platform["legacy_compatible_record"])

        selection = self.request("/api/ad-idea-state", "PUT", {
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "presenter_preference": "auto",
            "idea_record_id": legacy["id"],
            "selected_idea_index": 0,
        }, token)
        self.assertTrue(selection["legacy"])
        script = {
            "execution_plan": {"video_goal": "project_ad"},
            "duration": 20,
            "script_text": "真人讲清楚选择逻辑。",
            "creative": {"title": "旧商家真人方案"},
            "shots": [{
                "order": 1,
                "duration": 20,
                "dialogue": "先了解需求，再选择。",
                "visual": "人物近景表达观点",
                "required_assets": ["person"],
            }],
        }
        with patch.object(server, "generate_ad_script", return_value=(script, "fallback", None)):
            preview = self.request("/api/ad-script-previews", "POST", {
                "idea_id": legacy["id"],
                "idea_index": 0,
                "presenter_mode": "platform",
                "presenter_preference": "auto",
            }, token)
        self.assertEqual(preview["presenter_mode"], "own")
        self.assertEqual(preview["presenter_preference"], "own")
        self.assertTrue(preview["material_binding_deferred"])

    def test_auto_and_platform_presenter_preferences_do_not_share_state(self):
        token = self.login()
        for record_id, preference in ((9711, "auto"), (9712, "platform")):
            record = {
                "id": record_id,
                "user_id": 2,
                "store_id": 1,
                "video_goal": "project_ad",
                "ad_kind": "project",
                "presenter_mode": "platform",
                "presenter_preference": preference,
                "creation_mode": "standard",
                "target_duration": 30,
                "ideas_json": {"ideas": [{"title": preference}]},
                "selected_idea_index": 0,
                "status": "active",
                "created_at": server.now(),
            }
            server.DB["ad_ideas"].append(record)
            state = server.idea_goal_state_for(
                2, 1, "project_ad", "project", True, "platform",
                "standard", 30, [], preference,
            )
            state["idea_record_id"] = record_id
        auto = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project"
            "&presenter_mode=platform&presenter_preference=auto",
            token=token,
        )
        platform = self.request(
            "/api/ad-idea-state?video_goal=project_ad&ad_kind=project"
            "&presenter_mode=platform&presenter_preference=platform",
            token=token,
        )
        self.assertEqual(auto["state"]["idea_record"]["id"], 9711)
        self.assertEqual(platform["state"]["idea_record"]["id"], 9712)

    def test_versioned_platform_records_migrate_to_auto_preference(self):
        db = server.seed_db()
        db["ad_ideas"].append({
            "id": 9713,
            "user_id": 2,
            "store_id": 1,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "creation_mode": "standard",
            "target_duration": 30,
            "ideas_json": {"ideas": [{"title": "迁移测试"}]},
            "status": "active",
        })
        db["idea_goal_states"].append({
            "id": 9714,
            "user_id": 2,
            "store_id": 1,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "platform",
            "creation_mode": "standard",
            "target_duration": 30,
            "creative_module_ids": [],
            "idea_record_id": 9713,
        })
        with tempfile.TemporaryDirectory() as directory:
            db_file = Path(directory) / "db.json"
            db_file.write_text(json.dumps(db, ensure_ascii=False), "utf-8")
            with patch.object(server, "DB_FILE", db_file):
                loaded = server.load_db()
        record = next(item for item in loaded["ad_ideas"] if item["id"] == 9713)
        state = next(item for item in loaded["idea_goal_states"] if item["id"] == 9714)
        self.assertEqual(record["presenter_preference"], "auto")
        self.assertEqual(state["presenter_preference"], "auto")

    def test_failed_batch_releases_only_its_exact_presenter_preference_state(self):
        auto_state = server.idea_goal_state_for(
            2, 1, "project_ad", "project", True, "platform",
            "standard", 30, [], "auto",
        )
        platform_state = server.idea_goal_state_for(
            2, 1, "project_ad", "project", True, "platform",
            "standard", 30, [], "platform",
        )
        auto_state["active_batch_id"] = 9715
        platform_state["active_batch_id"] = 9715
        batch = {
            "id": 9715,
            "user_id": 2,
            "store_id": 1,
            "locked_scope": {
                "video_goal": "project_ad",
                "ad_kind": "project",
                "presenter_mode": "platform",
                "presenter_preference": "platform",
                "creation_mode": "standard",
                "target_duration": 30,
                "creative_module_ids": [],
            },
            "billing_authorization": {},
        }
        server.release_idea_batch_authorization(batch, "测试失败")
        self.assertEqual(auto_state["active_batch_id"], 9715)
        self.assertIsNone(platform_state["active_batch_id"])

    def test_deferred_material_confirmation_routes_each_shot_and_can_rebuild_plan(self):
        token = self.login()
        server.ensure_platform_assets_for_store(server.DB, server.DB["stores"][0])
        platform_people = [
            asset for asset in server.DB["assets"]
            if asset.get("kind") == "person" and asset.get("is_platform_asset")
        ]
        product = {
            "id": 9721,
            "store_id": 1,
            "kind": "product",
            "name": "测试精华",
            "url": "/platform-assets/test-product.png",
            "volcengine_asset_id": "asset-test-product-9721",
            "status": "normal",
        }
        server.DB["assets"].append(product)
        server.DB["model_profiles"].append({
            "id": "local-material-plan",
            "display_name": "本地素材计划测试",
            "provider": "local",
            "model": "local-mock-v1",
            "availability": "available",
            "unit_price_720p": 0,
        })
        idea = {
            "id": 9722,
            "user_id": 2,
            "store_id": 1,
            "video_goal": "project_ad",
            "ad_kind": "product",
            "presenter_mode": "platform",
            "presenter_preference": "auto",
            "creation_mode": "standard",
            "target_duration": 20,
            "object_name": "测试精华",
            "ideas_json": {"ideas": [{
                "title": "逐镜素材测试",
                "duration_tier": 20,
                "required_assets": ["person", "product"],
            }]},
            "selected_idea_index": 0,
            "status": "active",
            "used_count": 0,
            "created_at": server.now(),
        }
        server.DB["ad_ideas"].append(idea)
        script = {
            "execution_plan": {"video_goal": "project_ad"},
            "duration": 20,
            "script_text": "先讲观点，再看产品。",
            "creative": {"title": "逐镜素材测试"},
            "shots": [
                {
                    "order": 1,
                    "duration": 10,
                    "dialogue": "先讲清楚选择逻辑。",
                    "shot_type": "人物近景",
                    "character_action": "人物看向镜头表达观点",
                    "visual": "人物近景表达专业观点",
                    "required_assets": ["person"],
                },
                {
                    "order": 2,
                    "duration": 10,
                    "dialogue": "再看产品细节。",
                    "shot_type": "产品微距",
                    "character_action": "产品保持静置",
                    "visual": "产品微距与包装特写",
                    "required_assets": ["product"],
                },
            ],
        }
        with patch.object(server, "generate_ad_script", return_value=(script, "fallback", None)):
            preview = self.request("/api/ad-script-previews", "POST", {
                "idea_id": idea["id"],
                "idea_index": 0,
                "presenter_mode": "platform",
                "presenter_preference": "auto",
                "store_name": "沐光美肌管理中心",
                "industry": "美业",
                "main_offer": "测试精华",
            }, token)
        self.assertTrue(preview["material_binding_deferred"])
        self.assertIsNone(preview["person_asset_id"])
        self.assertEqual(
            [row["required_roles"] for row in preview["asset_plan"]["per_shot_requirements"]],
            [["person"], ["product"]],
        )

        with self.assertRaises(urllib.error.HTTPError) as missing:
            self.request("/api/video-plans", "POST", {
                "preview_id": preview["id"],
                "model_profile_id": "local-material-plan",
            }, token)
        self.assertEqual(missing.exception.code, 400)
        missing.exception.close()

        def selection(person_id):
            return {
                "confirmed": True,
                "person_strategy": "brand_person",
                "person_asset_id": person_id,
                "scene_strategy": "studio",
                "product_asset_id": product["id"],
            }

        server.DB["assets"].append({
            "id": 9723,
            "store_id": 999,
            "kind": "person",
            "name": "其他门店人物",
            "status": "normal",
        })
        with self.assertRaises(urllib.error.HTTPError) as cross_store:
            self.request("/api/video-plans", "POST", {
                "preview_id": preview["id"],
                "model_profile_id": "local-material-plan",
                "material_selection": selection(9723),
            }, token)
        self.assertEqual(cross_store.exception.code, 400)
        cross_store.exception.close()

        first_plan = self.request("/api/video-plans", "POST", {
            "preview_id": preview["id"],
            "model_profile_id": "local-material-plan",
            "material_selection": selection(platform_people[0]["id"]),
        }, token)
        stored_first_live = next(
            item for item in server.DB["video_plans"] if item["id"] == first_plan["id"]
        )
        self.assertEqual(first_plan["shots"][0]["reference_assets"], [platform_people[0]["id"]])
        self.assertEqual(first_plan["shots"][1]["reference_assets"], [product["id"]])
        self.assertEqual(
            [
                item["role"]
                for item in stored_first_live["prompt_compilation"]["requests"][0]["input"]["media"]
            ],
            ["唯一出镜人物"],
        )
        self.assertEqual(
            [
                item["role"]
                for item in stored_first_live["prompt_compilation"]["requests"][1]["input"]["media"]
            ],
            ["产品或仪器"],
        )
        self.assertNotIn(
            "参考图1人物",
            stored_first_live["prompt_compilation"]["requests"][1]["input"]["prompt"],
        )

        second_plan = self.request("/api/video-plans", "POST", {
            "preview_id": preview["id"],
            "model_profile_id": "local-material-plan",
            "material_selection": selection(platform_people[1]["id"]),
        }, token)
        self.assertNotEqual(first_plan["id"], second_plan["id"])
        stored_first = next(item for item in server.DB["video_plans"] if item["id"] == first_plan["id"])
        self.assertEqual(stored_first["status"], "invalidated")
        stored_preview = next(item for item in server.DB["ad_previews"] if item["id"] == preview["id"])
        self.assertEqual(stored_preview["script_json"], preview["script_json"])

        with self.assertRaises(urllib.error.HTTPError) as stale:
            self.request("/api/video-jobs", "POST", {
                "plan_id": first_plan["id"],
                "model_profile_id": "local-material-plan",
            }, token)
        self.assertEqual(stale.exception.code, 409)
        stale.exception.close()

    def test_real_product_fallback_routes_product_to_a_hero_shot(self):
        token = self.login()
        server.ensure_platform_assets_for_store(server.DB, server.DB["stores"][0])
        person = next(
            asset for asset in server.DB["assets"]
            if asset.get("kind") == "person" and asset.get("is_platform_asset")
        )
        scene = {
            "id": 9724,
            "store_id": 1,
            "kind": "scene",
            "name": "测试门店",
            "url": "/platform-assets/test-scene.png",
            "volcengine_asset_id": "scene-9724",
            "status": "normal",
        }
        product = {
            "id": 9725,
            "store_id": 1,
            "kind": "product",
            "name": "补水精华",
            "url": "/platform-assets/test-product.png",
            "volcengine_asset_id": "product-9725",
            "status": "normal",
        }
        server.DB["assets"].extend([scene, product])
        server.DB["model_profiles"].append({
            "id": "local-real-product-plan",
            "display_name": "真实产品链路测试",
            "provider": "local",
            "model": "local-mock-v1",
            "availability": "available",
            "unit_price_720p": 0,
        })
        idea = {
            "id": 9726,
            "user_id": 2,
            "store_id": 1,
            "video_goal": "project_ad",
            "ad_kind": "product",
            "presenter_mode": "platform",
            "presenter_preference": "platform",
            "creation_mode": "standard",
            "target_duration": 20,
            "object_name": "补水精华",
            "ideas_json": {"ideas": [{
                "title": "补水精华细节",
                "duration_tier": 20,
                "required_assets": ["person", "scene", "product"],
                "core_selling_point": "看清补水精华细节",
            }]},
            "selected_idea_index": 0,
            "status": "active",
            "created_at": server.now(),
        }
        server.DB["ad_ideas"].append(idea)
        with patch(
            "services.ad_script_generator_service.llm_config",
            return_value={"api_key": ""},
        ):
            preview = self.request("/api/ad-script-previews", "POST", {
                "idea_id": idea["id"],
                "idea_index": 0,
                "presenter_mode": "platform",
                "presenter_preference": "platform",
            }, token)
        self.assertEqual(preview["asset_plan"]["product"]["requirement"], "required")
        self.assertTrue(any(
            "product" in row["required_roles"]
            for row in preview["asset_plan"]["per_shot_requirements"]
        ))
        plan = self.request("/api/video-plans", "POST", {
            "preview_id": preview["id"],
            "model_profile_id": "local-real-product-plan",
            "material_selection": {
                "confirmed": True,
                "person_strategy": "brand_person",
                "person_asset_id": person["id"],
                "scene_strategy": "store_reference",
                "scene_asset_id": scene["id"],
                "product_asset_id": product["id"],
            },
        }, token)
        stored = next(item for item in server.DB["video_plans"] if item["id"] == plan["id"])
        product_requests = [
            request
            for request in stored["prompt_compilation"]["requests"]
            if any(
                item["role"] == "产品或仪器"
                for item in request["input"]["media"]
            )
        ]
        self.assertTrue(product_requests)
        self.assertTrue(any(
            product["id"] in shot["reference_assets"]
            for shot in stored["shots"]
        ))

    def test_idea_based_no_people_space_script_does_not_require_a_product(self):
        token = self.login()
        server.DB["model_profiles"].append({
            "id": "local-space-plan",
            "display_name": "空间叙事测试",
            "provider": "local",
            "model": "local-mock-v1",
            "availability": "available",
            "unit_price_720p": 0,
        })
        idea = {
            "id": 9730,
            "user_id": 2,
            "store_id": 1,
            "video_goal": "project_ad",
            "ad_kind": "project",
            "presenter_mode": "none",
            "presenter_preference": "none",
            "creation_mode": "standard",
            "target_duration": 20,
            "object_name": "空间光影",
            "ideas_json": {"ideas": [{
                "title": "让空间自己说话",
                "duration_tier": 20,
                "required_assets": [],
                "product_role": "可选品牌道具，不影响空间叙事",
            }]},
            "selected_idea_index": 0,
            "status": "active",
            "used_count": 0,
            "created_at": server.now(),
        }
        server.DB["ad_ideas"].append(idea)
        with patch(
            "services.ad_script_generator_service.llm_config",
            return_value={"api_key": ""},
        ):
            preview = self.request("/api/ad-script-previews", "POST", {
                "idea_id": idea["id"],
                "idea_index": 0,
                "presenter_mode": "none",
                "presenter_preference": "none",
            }, token)
        self.assertEqual(preview["asset_plan"]["product"]["requirement"], "recommended")
        self.assertIn(
            preview["asset_plan"]["scene"]["strategy"],
            ("generated_world", "none"),
        )
        self.assertTrue(all(
            "product" not in shot.get("required_assets", [])
            for shot in preview["script_json"]["shots"]
        ))
        plan = self.request("/api/video-plans", "POST", {
            "preview_id": preview["id"],
            "model_profile_id": "local-space-plan",
            "material_selection": {
                "confirmed": True,
                "person_strategy": "no_people",
                "scene_strategy": "none",
            },
        }, token)
        self.assertIsNone(plan["product_asset_id"])
        self.assertTrue(all(not shot["reference_assets"] for shot in plan["shots"]))
        stored = next(item for item in server.DB["video_plans"] if item["id"] == plan["id"])
        self.assertTrue(all(
            shot["product_requirement"] == "unused"
            for shot in stored["shots"]
        ))
        self.assertTrue(all(
            "不得凭空添加产品或仪器" in shot["prompt"]
            for shot in stored["shots"]
        ))

    def test_generated_and_no_people_plans_do_not_require_person_or_product_reference(self):
        token = self.login()
        server.DB["model_profiles"].append({
            "id": "local-no-reference-plan",
            "display_name": "本地无参考测试",
            "provider": "local",
            "model": "local-mock-v1",
            "availability": "available",
            "unit_price_720p": 0,
        })
        script = {
            "execution_plan": {"video_goal": "project_ad"},
            "duration": 20,
            "script_text": "让空间自己说话。",
            "creative": {"title": "无人空间"},
            "shots": [
                {
                    "order": 1,
                    "duration": 10,
                    "dialogue": "先看空间的变化。",
                    "visual": "纯色空间中的光影变化",
                    "required_assets": [],
                },
                {
                    "order": 2,
                    "duration": 10,
                    "dialogue": "再看动线如何收口。",
                    "visual": "空间动线完成收口",
                    "required_assets": [],
                },
            ],
        }
        preview = {
            "id": 9731,
            "user_id": 2,
            "store_id": 1,
            "presenter_mode": "none",
            "presenter_preference": "none",
            "video_goal": "project_ad",
            "ad_kind": "project",
            "creation_mode": "standard",
            "target_duration": 20,
            "script_json": script,
            "asset_plan": {
                "version": 1,
                "person": {
                    "strategy": "no_people", "level": "unused",
                    "requirement": "unused", "strategy_locked": True,
                },
                "scene": {
                    "strategy": "none", "level": "unused", "requirement": "unused",
                },
                "product": {"level": "unused", "requirement": "unused"},
                "per_shot_requirements": [
                    {
                        "shot_order": 1, "required_roles": [],
                        "person_strategy": "no_people", "scene_strategy": "none",
                        "product_requirement": "unused",
                    },
                    {
                        "shot_order": 2, "required_roles": [],
                        "person_strategy": "no_people", "scene_strategy": "none",
                        "product_requirement": "unused",
                    },
                ],
            },
            "material_binding_deferred": True,
            "planner_source": "fallback",
            "video_coin_cost": 100,
            "status": "draft",
            "created_at": server.now(),
        }
        server.DB["ad_previews"].append(preview)
        plan = self.request("/api/video-plans", "POST", {
            "preview_id": preview["id"],
            "model_profile_id": "local-no-reference-plan",
            "material_selection": {
                "confirmed": True,
                "person_strategy": "no_people",
                "scene_strategy": "none",
            },
        }, token)
        self.assertIsNone(plan["person_asset_id"])
        self.assertIsNone(plan["product_asset_id"])
        self.assertTrue(all(not shot["reference_assets"] for shot in plan["shots"]))
        stored_plan = next(item for item in server.DB["video_plans"] if item["id"] == plan["id"])
        self.assertTrue(
            all(
                "不得凭空添加产品或仪器" in shot["prompt"]
                for shot in stored_plan["shots"]
            )
        )

    def test_seedance_provider_sends_only_each_shots_declared_reference_role(self):
        person = {
            "id": 9741,
            "store_id": 1,
            "kind": "person",
            "name": "人物参考",
            "volcengine_asset_id": "person-9741",
            "status": "normal",
        }
        product = {
            "id": 9742,
            "store_id": 1,
            "kind": "product",
            "name": "产品参考",
            "volcengine_asset_id": "product-9742",
            "status": "normal",
        }
        server.DB["assets"].extend([person, product])
        job = {
            "id": 9743,
            "store_id": 1,
            "presenter_mode": "platform",
            "person_asset_id": person["id"],
            "scene_asset_id": None,
            "product_asset_id": product["id"],
            "asset_plan": {"version": 1},
        }
        provider = server.SeedanceVideoProvider(server.configured_video_profile())
        submitted = []

        def fake_request(url, payload=None, timeout=90):
            if payload is not None:
                submitted.append(payload)
                return {"id": f"task-{len(submitted)}"}
            return {
                "status": "succeeded",
                "content": {"video_url": "https://video.example.test/result.mp4"},
            }

        shots = [
            {
                "order": 1,
                "duration": 5,
                "dialogue": "人物表达观点",
                "reference_roles": ["person"],
                "person_strategy": "brand_person",
                "product_requirement": "unused",
            },
            {
                "order": 2,
                "duration": 5,
                "dialogue": "产品细节",
                "reference_roles": ["product"],
                "person_strategy": "no_people",
                "product_requirement": "required",
            },
        ]
        with patch.object(provider, "_json_request", side_effect=fake_request), \
             patch.object(provider, "_download"):
            provider.generate_shot(job, shots[0])
            provider.generate_shot(job, shots[1])
        self.assertEqual(
            [item["image_url"]["url"] for item in submitted[0]["content"][1:]],
            ["asset://person-9741"],
        )
        self.assertEqual(
            [item["image_url"]["url"] for item in submitted[1]["content"][1:]],
            ["asset://product-9742"],
        )
        missing = {
            **shots[1],
            "provider_job_id": None,
        }
        broken_job = {**job, "product_asset_id": 999999}
        with patch.object(provider, "_json_request") as request_mock:
            with self.assertRaisesRegex(RuntimeError, "产品参考素材已失效"):
                provider.generate_shot(broken_job, missing)
        request_mock.assert_not_called()

    def test_seedance_provider_uses_profile_limit_for_ordered_references(self):
        scenes = [
            {
                "id": 9750 + index,
                "store_id": 1,
                "kind": "scene",
                "name": f"场景参考 {index}",
                "volcengine_asset_id": f"scene-{index}",
                "status": "normal",
            }
            for index in range(1, 4)
        ]
        server.DB["assets"].extend(scenes)
        job = {
            "id": 9754,
            "store_id": 1,
            "presenter_mode": "none",
            "person_asset_id": None,
            "scene_asset_id": scenes[0]["id"],
            "product_asset_id": None,
            "asset_plan": {"version": 4},
        }
        shot = {
            "order": 1,
            "duration": 15,
            "dialogue": "完整十五秒口播",
            "reference_assets": [item["id"] for item in scenes],
            "reference_binding_mode": "ordered",
            "reference_map": [
                {"index": index, "asset_id": item["id"]}
                for index, item in enumerate(scenes, 1)
            ],
            "person_strategy": "no_people",
            "product_requirement": "unused",
        }
        submitted = []

        def fake_request(url, payload=None, timeout=90):
            if payload is not None:
                submitted.append(payload)
                return {"id": "ordered-reference-task"}
            return {
                "status": "succeeded",
                "content": {
                    "video_url": "https://video.example.test/result.mp4",
                },
            }

        provider = server.SeedanceVideoProvider({
            "model": "seedance-test",
            "max_reference_images": 3,
        })
        with patch.object(
            provider,
            "_json_request",
            side_effect=fake_request,
        ), patch.object(provider, "_download"):
            provider.generate_shot(job, dict(shot))
        payload = submitted[0]
        self.assertEqual(payload["model"], provider.model)
        self.assertEqual(provider.model, "doubao-seedance-2-0-260128")
        self.assertEqual(payload["content"][0]["type"], "text")
        self.assertEqual(
            [item["image_url"]["url"] for item in payload["content"][1:]],
            ["asset://scene-1", "asset://scene-2", "asset://scene-3"],
        )
        self.assertTrue(all(
            item["role"] == "reference_image"
            for item in payload["content"][1:]
        ))
        prompt = payload["content"][0]["text"]
        self.assertEqual(prompt.count("--resolution 720p"), 1)
        self.assertEqual(prompt.count("--duration 15"), 1)
        self.assertEqual(prompt.count("--ratio 9:16"), 1)
        self.assertEqual(prompt.count("--generate_audio true"), 1)
        self.assertNotIn("negative_prompt", payload)
        self.assertNotIn("provider_parameters", payload)
        self.assertNotIn("tools", payload)

        limited_provider = server.SeedanceVideoProvider({
            "model": "seedance-test",
            "max_reference_images": 2,
        })
        with patch.object(limited_provider, "_json_request") as request_mock:
            with self.assertRaisesRegex(
                RuntimeError,
                "最多支持 2 张参考图",
            ):
                limited_provider.generate_shot(job, dict(shot))
        request_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
