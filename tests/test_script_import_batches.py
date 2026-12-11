import base64
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tests._server_test_runtime import reset_server_state, server
from tests.test_script_import_service import SCRIPT_PACKET


PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwC"
    "AAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
PNG_DATA_URL = "data:image/png;base64," + base64.b64encode(
    PNG_BYTES
).decode("ascii")
GENERATED_PNG_BYTES = b"\x89PNG\r\n\x1a\nscript-generated-frame"


def reviewed_group(script_count=2):
    scripts = []
    for index in range(1, script_count + 1):
        scripts.append({
            "temp_id": f"store_1_script_{index}",
            "selected_offer_temp_id": "store_1_offer_1",
            "title": f"上班族脚本 {index}",
            "declared_duration_seconds": 45,
            "style": "真实接地气、温柔治愈",
            "spoken_text": (
                "久坐一天肩颈发紧，想放松又怕被推销。"
                "这次把项目内容和收费规则讲清楚，到店前先确认。"
            ),
            "ending_text": "按次收费｜到店前确认规则",
            "visual_requirements": ["门店环境", "项目细节"],
            "material_requirements": {
                "people": [],
                "scenes": ["门店环境"],
                "products": [],
                "reference_images": ["真实门店"],
            },
            "uploaded_reference_images": [{
                "id": f"upload_{index}",
                "name": f"门店参考图 {index}",
                "kind": "scene",
                "data_url": "data:image/png;base64,placeholder",
                "consent_checked": False,
            }],
            "risk_warnings": [],
            "source_text": f"脚本{index}完整原文",
        })
    return {
        "temp_id": "store_1",
        "name": "肩肩熊",
        "city": "武汉",
        "industry": "按摩推拿",
        "matched_store_id": None,
        "store_facts": [{
            "id": "store_1_fact_1",
            "label": "收费与服务承诺",
            "value": "按次收费、不推销、不办卡",
            "category": "service_promise",
            "source_text": "按次收费、不推销、不办卡",
            "confirmed": False,
        }],
        "offers": [{
            "temp_id": "store_1_offer_1",
            "name": "专业推拿 + 草本热敷",
            "price": "60元",
            "total_duration": "70分钟",
            "components": [
                {"name": "专业推拿", "duration": "50分钟"},
                {"name": "草本热敷", "duration": "20分钟"},
            ],
            "source_text": "50分钟专业推拿加20分钟草本热敷，70分钟60元",
            "needs_confirmation": [],
        }],
        "scripts": scripts,
        "source_text": "完整门店分组原文",
    }


def story_group(*, stable_person=False):
    group = reviewed_group(script_count=1)
    script = group["scripts"][0]
    script["visual_requirements"] = (
        [
            "同一位上班族低头办公",
            "同一位上班族到店体验",
            "真实门店环境",
        ]
        if stable_person else
        ["一位上班族低头办公", "真实门店环境"]
    )
    script["material_requirements"]["people"] = []
    script["uploaded_reference_images"] = [{
        "id": "real_store_upload",
        "name": "真实门店实拍",
        "kind": "scene",
        "data_url": PNG_DATA_URL,
        "consent_checked": False,
        "asset_origin": "merchant_upload",
        "reference_role": "store_scene",
    }]
    return group


class ScriptImportBatchTests(unittest.TestCase):
    def setUp(self):
        reset_server_state()
        self.user = next(
            item for item in server.DB["users"]
            if item["account"] == "meili001"
        )
        self.handler = server._InternalWorkflowHandler(self.user)

    def create_review_batch(self):
        stamp = server.now()
        batch = {
            "id": 1,
            "schema_version": 1,
            "request_id": "import_batch_test_001",
            "user_id": self.user["id"],
            "status": "review",
            "source_text": "原始整包",
            "store_groups": [],
            "warnings": [],
            "unclassified": [],
            "selected_script_ids": [],
            "items": [],
            "required_action": None,
            "created_at": stamp,
            "updated_at": stamp,
            "finished_at": None,
        }
        server.DB["script_import_batches"].append(batch)
        return batch

    def test_analyze_endpoint_keeps_six_scripts_and_is_idempotent(self):
        payload = {
            "text": SCRIPT_PACKET,
            "request_id": "script_packet_0001",
        }
        with patch.object(server, "save_db", lambda db: None):
            first = self.handler.api_post(
                "/api/script-imports/analyze",
                payload,
            )
            replay = self.handler.api_post(
                "/api/script-imports/analyze",
                payload,
            )

        batch = first["batch"]
        self.assertEqual(len(batch["store_groups"]), 2)
        self.assertEqual(
            sum(len(group["scripts"]) for group in batch["store_groups"]),
            6,
        )
        self.assertEqual(replay["batch"]["id"], batch["id"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len(server.DB["script_import_batches"]), 1)

    def test_preview_returns_exact_fifteen_second_draft_without_saving_store(self):
        self.create_review_batch()
        group = reviewed_group(script_count=1)
        counts_before = {
            key: len(server.DB[key])
            for key in ("stores", "store_offers", "creation_runs")
        }

        response = self.handler.api_post(
            "/api/script-imports/1/preview",
            {
                "store_groups": [group],
                "script_id": "store_1_script_1",
            },
        )

        preview = response["preview"]
        self.assertEqual(preview["execution_duration_seconds"], 15)
        self.assertEqual(preview["offer"]["price"], "60元")
        self.assertEqual(len(preview["dialogue_segments"]), 3)
        self.assertEqual(len(preview["visual_beats"]), 4)
        self.assertTrue(preview["execution_preflight"]["ready"])
        self.assertIn("未静默截断", preview["adaptation_note"])
        for key, count in counts_before.items():
            self.assertEqual(len(server.DB[key]), count)

    def test_start_preflight_failure_stays_in_review_with_script_reason(self):
        batch = self.create_review_batch()
        group = reviewed_group(script_count=1)
        counts_before = {
            key: len(server.DB[key])
            for key in (
                "stores", "store_offers", "assets",
                "creation_runs", "jobs",
            )
        }

        with patch.object(
            server,
            "preflight_local_life_script",
            side_effect=ValueError("15秒执行稿口播过长，请精简"),
        ):
            with self.assertRaises(server.CreationRunStageError) as raised:
                self.handler.api_post(
                    "/api/script-imports/1/start",
                    {
                        "store_groups": [group],
                        "selected_script_ids": ["store_1_script_1"],
                    },
                )

        response = raised.exception.payload
        detail = response["missing_scripts"][0]
        self.assertEqual(raised.exception.status, 409)
        self.assertEqual(detail["script_id"], "store_1_script_1")
        self.assertIn("口播台词", detail["missing_fields"][0])
        self.assertIn("请精简", detail["reason"])
        self.assertEqual(batch["status"], "review")
        self.assertEqual(batch["items"], [])
        for key, count in counts_before.items():
            self.assertEqual(len(server.DB[key]), count)

    def test_frozen_material_preflight_failure_rolls_back_before_run_creation(self):
        batch = self.create_review_batch()
        group = reviewed_group(script_count=1)
        counts_before = {
            key: len(server.DB[key])
            for key in (
                "stores", "store_offers", "assets",
                "creation_runs", "jobs",
            )
        }

        with (
            patch.object(
                server,
                "_script_import_upload_assets",
                side_effect=self.fake_upload,
            ),
            patch.object(
                server,
                "_script_import_save_audio",
                return_value=None,
            ),
            patch.object(
                server,
                "_preflight_script_import_candidate",
                side_effect=ValueError("存在没有实际绑定的必选素材位"),
            ),
            patch.object(server, "save_db", lambda db: None),
        ):
            with self.assertRaises(server.CreationRunStageError) as raised:
                self.handler.api_post(
                    "/api/script-imports/1/start",
                    {
                        "store_groups": [group],
                        "selected_script_ids": ["store_1_script_1"],
                    },
                )

        detail = raised.exception.payload["missing_scripts"][0]
        self.assertEqual(raised.exception.status, 409)
        self.assertIn("参考素材", detail["missing_fields"][0])
        self.assertIn("必选素材位", detail["reason"])
        self.assertEqual(batch["status"], "review")
        self.assertEqual(batch["items"], [])
        for key, count in counts_before.items():
            self.assertEqual(len(server.DB[key]), count)

    def test_person_story_frame_generation_is_disabled(self):
        self.create_review_batch()
        group = story_group()
        payload = {
            "request_id": "image_generation_0001",
            "store_groups": [group],
            "script_id": "store_1_script_1",
        }
        provider = Mock()
        with patch.object(
            server,
            "ArkImageGenerationProvider",
            return_value=provider,
        ), self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post(
                    "/api/script-imports/1/reference-images/generate",
                    payload,
                )
        self.assertEqual(raised.exception.status, 400)
        self.assertIn("没有需要 AI 补充的人物画面", str(raised.exception))
        provider.generate.assert_not_called()

    def test_repeated_people_never_enable_person_reference_generation(self):
        self.create_review_batch()
        provider_factory = Mock()
        fixed_group = story_group(stable_person=True)
        with patch.object(
            server,
            "ArkImageGenerationProvider",
            provider_factory,
        ), self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post(
                "/api/script-imports/1/reference-images/generate",
                {
                    "request_id": "image_missing_person_01",
                    "store_groups": [fixed_group],
                    "script_id": "store_1_script_1",
                },
            )

        normalized = server.normalize_reviewed_store_groups([fixed_group])
        plan = normalized[0]["scripts"][0]["visual_reference_plan"]
        self.assertFalse(plan["needs_reference_person"])
        self.assertFalse(plan["needs_generated_story_frame"])
        self.assertTrue(plan["person_continuity_requested"])
        self.assertEqual(raised.exception.status, 400)
        provider_factory.assert_not_called()

    def test_generation_rejects_ai_scene_as_real_store_anchor(self):
        self.create_review_batch()
        store = server.store_for(self.user["id"])
        ai_scene = {
            "id": server.next_id(server.DB["assets"]),
            "store_id": store["id"],
            "kind": "scene",
            "name": "AI 门店图",
            "url": "/data/uploads/ai-store.png",
            "status": "normal",
            "asset_origin": "ai_generated",
            "created_at": server.now(),
        }
        server.DB["assets"].append(ai_scene)
        group = story_group()
        group["matched_store_id"] = store["id"]
        group["scripts"][0]["reference_store_asset_id"] = ai_scene["id"]
        provider_factory = Mock()

        with patch.object(
            server,
            "ArkImageGenerationProvider",
            provider_factory,
        ), self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post(
                "/api/script-imports/1/preview",
                {
                    "store_groups": [group],
                    "script_id": "store_1_script_1",
                },
            )

        self.assertEqual(raised.exception.status, 409)
        self.assertIn("真实门店参考不能使用 AI", str(raised.exception))
        provider_factory.assert_not_called()

    def test_legacy_generated_story_frame_is_dropped_before_video_binding(self):
        batch = self.create_review_batch()
        group = story_group()
        group["scripts"][0]["uploaded_reference_images"].append({
            "id": "legacy_generated_people",
            "name": "旧 AI 人物剧情图",
            "kind": "scene",
            "data_url": PNG_DATA_URL,
            "asset_origin": "ai_generated",
            "reference_role": "generated_story_frame",
            "contains_generated_person": True,
            "consent_checked": False,
        })
        preview = self.handler.api_post(
                    "/api/script-imports/1/preview",
                    {
                        "store_groups": [group],
                        "script_id": "store_1_script_1",
                    },
                )
        with (
            patch.object(
                server,
                "_script_import_upload_assets",
                side_effect=self.fake_upload_preserving_metadata,
            ),
            patch.object(
                server,
                "_script_import_save_audio",
                return_value=None,
            ),
            patch.object(server, "start_creation_run", return_value=False),
        ):
            response = self.handler.api_post(
                        "/api/script-imports/1/start",
                        {
                            "store_groups": [group],
                            "selected_script_ids": ["store_1_script_1"],
                        },
                    )

        self.assertEqual(preview["preview"]["execution_duration_seconds"], 15)
        self.assertEqual(response["batch"]["status"], "running")
        bindings = batch["items"][0]["asset_bindings_snapshot"]["bindings"]
        self.assertEqual(
            {item["requirement_id"] for item in bindings},
            {"store_scene"},
        )
        run = server.DB["creation_runs"][0]
        self.assertEqual(run["presenter_mode"], "generated")
        self.assertIsNone(run["person_asset_id"])
        self.assertEqual(run["asset_bindings_snapshot"], batch["items"][0]["asset_bindings_snapshot"])
        self.assertFalse(
            batch["items"][0]["candidate_snapshot"]
            ["script_json"]["visual_reference_plan"]
            ["needs_generated_story_frame"]
        )

    def test_generated_person_image_cannot_be_relabelled_as_real_store_photo(self):
        self.create_review_batch()
        group = story_group()
        group["scripts"][0]["uploaded_reference_images"] = [{
            "id": "relabelled_generated_people",
            "name": "伪装成门店图的 AI 人物图",
            "kind": "scene",
            "data_url": PNG_DATA_URL,
            "asset_origin": "merchant_upload",
            "reference_role": "store_scene",
            "contains_generated_person": True,
            "consent_checked": False,
        }]
        with self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post(
                "/api/script-imports/1/preview",
                {
                    "store_groups": [group],
                    "script_id": "store_1_script_1",
                },
            )

        self.assertEqual(raised.exception.status, 409)
        self.assertIn("门店场景参考图", str(raised.exception.payload))

    def fake_upload(self, batch, user, group, script, store):
        asset = {
            "id": server.next_id(server.DB["assets"]),
            "store_id": store["id"],
            "kind": "scene",
            "name": f"{script['title']}参考图",
            "url": "/data/uploads/test-scene.png",
            "status": "normal",
            "created_at": server.now(),
        }
        server.DB["assets"].append(asset)
        return [asset]

    def fake_upload_preserving_metadata(
        self,
        batch,
        user,
        group,
        script,
        store,
    ):
        assets = []
        for upload in script.get("uploaded_reference_images") or []:
            asset = {
                "id": server.next_id(server.DB["assets"]),
                "store_id": store["id"],
                "kind": upload.get("kind") or "scene",
                "name": upload.get("name") or "脚本参考图",
                "url": f"/data/uploads/{upload.get('id')}.png",
                "status": "normal",
                "asset_origin": upload.get("asset_origin"),
                "reference_role": upload.get("reference_role"),
                "contains_generated_person": bool(
                    upload.get("contains_generated_person")
                ),
                "script_import_fingerprint": server.hashlib.sha256(
                    str(upload.get("data_url") or "").encode("utf-8")
                ).hexdigest(),
                "created_at": server.now(),
            }
            server.DB["assets"].append(asset)
            assets.append(asset)
        return assets

    @staticmethod
    def reference_audio_draft():
        raw_audio = b"ID3\x04\x00\x00\x00\x00\x00\x00"
        return {
            "name": "统一口播语气.mp3",
            "mime_type": "audio/mpeg",
            "purpose": "voice_style",
            "size_bytes": len(raw_audio),
            "data_url": (
                "data:audio/mpeg;base64,"
                + base64.b64encode(raw_audio).decode("ascii")
            ),
        }

    @staticmethod
    def reference_audio_record():
        return {
            "id": 99,
            "name": "统一口播语气.mp3",
            "purpose": "voice_style",
            "mime_type": "audio/mpeg",
            "size_bytes": 10,
        }

    def seed_running_batch_with_job(self, job_status="success"):
        batch = self.create_review_batch()
        batch.update({
            "status": "running",
            "items": [
                {
                    "id": 1,
                    "script_id": "store_1_script_1",
                    "title": "第一条",
                    "creation_run_id": 101,
                    "status": "submitted",
                    "progress": 70,
                },
                {
                    "id": 2,
                    "script_id": "store_1_script_2",
                    "title": "第二条",
                    "creation_run_id": None,
                    "status": "queued",
                    "progress": 0,
                },
            ],
        })
        run = {
            "id": 101,
            "request_id": "script-import-1-1",
            "user_id": self.user["id"],
            "store_id": 1,
            "script_import_batch_id": batch["id"],
            "script_import_item_id": 1,
            "job_id": 501,
            "status": "submitted",
            "stage_progress": server._creation_progress("submitted"),
            "created_at": server.now(),
            "updated_at": server.now(),
            "finished_at": None,
        }
        job = {
            "id": 501,
            "user_id": self.user["id"],
            "store_id": 1,
            "status": job_status,
            "result_video_url": (
                "/data/videos/job-501.mp4" if job_status == "success" else ""
            ),
            "error_message": (
                "供应商生成失败" if job_status == "failed" else ""
            ),
        }
        server.DB["creation_runs"].append(run)
        server.DB["jobs"].append(job)
        return batch, run, job

    def assert_terminal_job_advances_once(self, job_status):
        batch, first_run, job = self.seed_running_batch_with_job(job_status)
        created = []

        def fake_create(source_batch, item, user):
            next_run = {
                "id": 102,
                "request_id": "script-import-1-2",
                "user_id": user["id"],
                "store_id": 1,
                "script_import_batch_id": source_batch["id"],
                "script_import_item_id": item["id"],
                "job_id": None,
                "status": "created",
                "stage_progress": server._creation_progress("created"),
                "created_at": server.now(),
                "updated_at": server.now(),
                "finished_at": None,
            }
            server.DB["creation_runs"].append(next_run)
            item.update({
                "creation_run_id": next_run["id"],
                "status": "created",
                "progress": 1,
            })
            created.append(next_run["id"])
            return next_run

        with (
            patch.object(
                server,
                "_create_script_import_run",
                side_effect=fake_create,
            ),
            patch.object(server, "save_db", lambda db: None),
        ):
            server.sync_script_import_batch_for_job(job["id"])
            server.sync_script_import_batch_for_job(job["id"])

        self.assertEqual(first_run["status"], job_status)
        self.assertEqual(batch["items"][0]["status"], job_status)
        self.assertEqual(batch["items"][1]["creation_run_id"], 102)
        self.assertEqual(batch["items"][1]["status"], "created")
        self.assertEqual(created, [102])

    def test_confirmed_batch_saves_store_offer_and_queues_one_run_at_a_time(self):
        batch = self.create_review_batch()
        group = reviewed_group(script_count=2)
        active_before = server.store_for(self.user["id"])["id"]

        with (
            patch.object(
                server,
                "_script_import_upload_assets",
                side_effect=self.fake_upload,
            ),
            patch.object(
                server,
                "_script_import_save_audio",
                return_value=self.reference_audio_record(),
            ),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(server, "save_db", lambda db: None),
        ):
            response = self.handler.api_post(
                "/api/script-imports/1/start",
                {
                    "store_groups": [group],
                    "selected_script_ids": [
                        "store_1_script_1", "store_1_script_2",
                    ],
                    "shared_reference_audio": self.reference_audio_draft(),
                },
            )

        saved_store = next(
            item for item in server.DB["stores"]
            if item["name"] == "肩肩熊"
        )
        self.assertEqual(server.store_for(self.user["id"])["id"], active_before)
        self.assertEqual(saved_store["city"], "武汉")
        self.assertEqual(
            saved_store["information_items"][0]["value"],
            "按次收费、不推销、不办卡",
        )
        offers = [
            item for item in server.DB["store_offers"]
            if item["store_id"] == saved_store["id"]
        ]
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0]["deal_price"], "60元")
        self.assertEqual(offers[0]["service_duration"], "70分钟")
        self.assertEqual(len(batch["items"]), 2)
        self.assertEqual(batch["shared_reference_audio"]["id"], 99)
        self.assertNotIn("data_url", batch["shared_reference_audio"])
        self.assertIsNotNone(batch["items"][0]["creation_run_id"])
        self.assertIsNone(batch["items"][1]["creation_run_id"])
        run = server.DB["creation_runs"][0]
        self.assertEqual(run["source_type"], "script_import")
        self.assertEqual(run["target_duration"], 15)
        self.assertTrue(run["selection_confirmed"])
        self.assertEqual(
            run["selected_script_snapshot"]["declared_duration_seconds"],
            45,
        )
        self.assertIn(
            "未静默截断",
            run["selected_script_snapshot"]["adaptation_note"],
        )
        self.assertEqual(response["batch"]["status"], "running")
        self.assertNotIn(
            "candidate_snapshot",
            response["batch"]["items"][0],
        )

    def test_optional_script_retry_does_not_block_imported_video_run(self):
        batch = self.create_review_batch()
        retrying_run = {
            "id": 7001,
            "request_id": "optional-script-retry-7001",
            "user_id": self.user["id"],
            "store_id": 1,
            "mode": "scripts_first",
            "job_id": None,
            "status": "generating_scripts",
            "stage_progress": server._creation_progress(
                "generating_scripts"
            ),
            "required_action": {
                "type": "retry_script_candidates",
                "batch_id": 7002,
                "message": "有脚本没有完成，可按需重写",
            },
            "created_at": server.now(),
            "updated_at": server.now(),
            "finished_at": None,
        }
        server.DB["creation_runs"].append(retrying_run)
        server.DB["ad_idea_batches"].append({
            "id": 7002,
            "flow_type": "local_campaign",
            "user_id": self.user["id"],
            "store_id": 1,
            "creation_run_id": retrying_run["id"],
            "status": "awaiting_retry",
            "idea_record_id": None,
            "candidates": [],
        })

        with (
            patch.object(
                server,
                "_script_import_upload_assets",
                side_effect=self.fake_upload,
            ),
            patch.object(
                server,
                "_script_import_save_audio",
                return_value=None,
            ),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(server, "save_db", lambda db: None),
        ):
            response = self.handler.api_post(
                "/api/script-imports/1/start",
                {
                    "store_groups": [reviewed_group(script_count=1)],
                    "selected_script_ids": ["store_1_script_1"],
                },
            )

        imported_run = next(
            item for item in server.DB["creation_runs"]
            if item.get("source_type") == "script_import"
        )
        self.assertEqual(response["batch"]["status"], "running")
        self.assertEqual(
            response["batch"]["items"][0]["creation_run_id"],
            imported_run["id"],
        )
        self.assertEqual(retrying_run["status"], "generating_scripts")
        self.assertEqual(
            retrying_run["required_action"]["type"],
            "retry_script_candidates",
        )
        self.assertEqual(server.DB["jobs"], [])

    def test_scripts_ready_intelligent_creation_does_not_block_import_queue(self):
        batch = self.create_review_batch()
        batch.update({
            "status": "queued",
            "items": [{
                "id": 1,
                "script_id": "store_1_script_1",
                "title": "待生成脚本",
                "creation_run_id": None,
                "status": "queued",
                "progress": 0,
            }],
        })
        server.DB["creation_runs"].append({
            "id": 7101,
            "request_id": "scripts-ready-7101",
            "user_id": self.user["id"],
            "store_id": 1,
            "mode": "scripts_first",
            "job_id": None,
            "status": "scripts_ready",
            "stage_progress": server._creation_progress("scripts_ready"),
            "required_action": {
                "type": "select_script",
                "message": "已有脚本可选",
            },
            "created_at": server.now(),
            "updated_at": server.now(),
            "finished_at": None,
        })

        def fake_create(source_batch, item, user):
            item.update({
                "creation_run_id": 7102,
                "status": "created",
                "progress": 1,
            })
            return {"id": 7102}

        with (
            patch.object(
                server,
                "_create_script_import_run",
                side_effect=fake_create,
            ),
            patch.object(server, "save_db", lambda db: None),
        ):
            server.sync_script_import_batch(batch, self.user)

        self.assertEqual(batch["items"][0]["creation_run_id"], 7102)

    def test_newer_script_only_run_cannot_hide_active_import_video(self):
        batch = self.create_review_batch()
        batch.update({
            "status": "queued",
            "items": [{
                "id": 1,
                "script_id": "store_1_script_1",
                "title": "待生成脚本",
                "creation_run_id": None,
                "status": "queued",
                "progress": 0,
            }],
        })
        imported_run = {
            "id": 7201,
            "request_id": "script-import-older-active",
            "user_id": self.user["id"],
            "store_id": 1,
            "source_type": "script_import",
            "script_import_batch_id": 99,
            "mode": "direct_video",
            "job_id": None,
            "status": "created",
            "stage_progress": server._creation_progress("created"),
            "required_action": None,
            "created_at": server.now(),
            "updated_at": server.now(),
            "finished_at": None,
        }
        server.DB["creation_runs"].extend([
            imported_run,
            {
                "id": 7202,
                "request_id": "scripts-ready-newer",
                "user_id": self.user["id"],
                "store_id": 1,
                "mode": "scripts_first",
                "job_id": None,
                "status": "scripts_ready",
                "stage_progress": server._creation_progress(
                    "scripts_ready"
                ),
                "required_action": {"type": "select_script"},
                "created_at": server.now(),
                "updated_at": server.now(),
                "finished_at": None,
            },
        ])
        create_run = Mock()

        with (
            patch.object(
                server,
                "_create_script_import_run",
                create_run,
            ),
            patch.object(server, "save_db", lambda db: None),
        ):
            server.sync_script_import_batch(batch, self.user)

        create_run.assert_not_called()
        self.assertIsNone(batch["items"][0]["creation_run_id"])
        self.assertEqual(
            batch["required_action"]["creation_run_id"],
            imported_run["id"],
        )

    def test_one_batch_keeps_scripts_offers_and_runs_bound_to_two_stores(self):
        batch = self.create_review_batch()
        first_group = reviewed_group(script_count=1)
        second_group = reviewed_group(script_count=1)
        second_group.update({
            "temp_id": "store_2",
            "name": "宝妈部落",
            "industry": "母婴产康",
            "offers": [],
        })
        second_group["scripts"][0].update({
            "temp_id": "store_2_script_1",
            "title": "宝妈走心脚本",
            "spoken_text": "孕期产后想放松，先看清真实服务内容和使用规则。",
        })
        second_group["scripts"][0]["uploaded_reference_images"][0][
            "id"
        ] = "upload_store_2"

        with (
            patch.object(
                server,
                "_script_import_upload_assets",
                side_effect=self.fake_upload,
            ),
            patch.object(
                server,
                "_script_import_save_audio",
                return_value=self.reference_audio_record(),
            ),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(server, "save_db", lambda db: None),
        ):
            response = self.handler.api_post(
                "/api/script-imports/1/start",
                {
                    "store_groups": [first_group, second_group],
                    "selected_script_ids": [
                        "store_1_script_1",
                        "store_2_script_1",
                    ],
                    "shared_reference_audio": self.reference_audio_draft(),
                },
            )

        items = response["batch"]["items"]
        self.assertEqual(len(items), 2)
        self.assertNotEqual(items[0]["store_id"], items[1]["store_id"])
        self.assertEqual(
            {item["store_name"] for item in items},
            {"肩肩熊", "宝妈部落"},
        )
        self.assertIsNotNone(items[0]["offer_id"])
        self.assertIsNone(items[1]["offer_id"])
        self.assertEqual(
            server.DB["creation_runs"][0]["store_id"],
            items[0]["store_id"],
        )
        self.assertIsNone(items[1]["creation_run_id"])

    def test_imported_store_intro_without_offer_can_build_preview(self):
        self.create_review_batch()
        group = reviewed_group(script_count=1)
        group.update({
            "name": "无团购产康馆",
            "city": "武汉",
            "industry": "母婴产康",
            "offers": [],
        })
        group["scripts"][0].update({
            "selected_offer_temp_id": "",
            "title": "门店服务介绍",
            "spoken_text": (
                "想了解孕产服务，先看清门店环境、服务内容和到店规则。"
            ),
        })

        with (
            patch.object(
                server,
                "_script_import_upload_assets",
                side_effect=self.fake_upload,
            ),
            patch.object(server, "_script_import_save_audio", return_value=None),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(server, "save_db", lambda db: None),
        ):
            self.handler.api_post(
                "/api/script-imports/1/start",
                {
                    "store_groups": [group],
                    "selected_script_ids": ["store_1_script_1"],
                },
            )
            run = server.DB["creation_runs"][0]
            record = server.DB["ad_ideas"][0]
            preview = server._ensure_creation_preview(
                run, record, 0, self.handler,
            )

        self.assertEqual(preview["object_name"], "母婴产康")
        self.assertIsNone(
            preview["script_json"].get("source_offer_snapshot")
        )

    def test_sync_starts_second_script_after_first_is_terminal(self):
        batch = self.create_review_batch()
        groups = server.normalize_reviewed_store_groups([
            reviewed_group(script_count=2),
        ])
        selected, scripts = server.validate_selected_scripts(
            groups,
            ["store_1_script_1", "store_1_script_2"],
            shared_reference_audio=self.reference_audio_draft(),
        )
        with (
            patch.object(
                server,
                "_script_import_upload_assets",
                side_effect=self.fake_upload,
            ),
            patch.object(server, "_script_import_save_audio", return_value=None),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(server, "save_db", lambda db: None),
        ):
            server.prepare_script_import_batch(
                batch, self.user, groups, selected, scripts,
            )
            server.sync_script_import_batch(batch, self.user)
            first_run = server.DB["creation_runs"][0]
            server.update_creation_run(first_run, "success")
            server.sync_script_import_batch(batch, self.user)

        self.assertEqual(len(server.DB["creation_runs"]), 2)
        self.assertEqual(batch["items"][0]["status"], "success")
        self.assertIsNotNone(batch["items"][1]["creation_run_id"])
        self.assertEqual(batch["items"][1]["status"], "created")

    def test_successful_job_advances_batch_without_page_polling(self):
        self.assert_terminal_job_advances_once("success")

    def test_failed_job_advances_batch_without_page_polling(self):
        self.assert_terminal_job_advances_once("failed")

    def test_unrelated_completed_creation_releases_waiting_import_batch(self):
        batch = self.create_review_batch()
        batch.update({
            "status": "queued",
            "items": [{
                "id": 1,
                "script_id": "store_1_script_1",
                "title": "等待中的脚本",
                "creation_run_id": None,
                "status": "queued",
                "progress": 0,
            }],
        })
        external_run = {
            "id": 901,
            "request_id": "regular-creation-901",
            "user_id": self.user["id"],
            "store_id": 1,
            "job_id": 902,
            "status": "submitted",
            "stage_progress": server._creation_progress("submitted"),
            "created_at": server.now(),
            "updated_at": server.now(),
            "finished_at": None,
        }
        server.DB["creation_runs"].append(external_run)
        server.DB["jobs"].append({
            "id": 902,
            "user_id": self.user["id"],
            "store_id": 1,
            "status": "success",
            "result_video_url": "/data/videos/job-902.mp4",
        })

        def fake_create(source_batch, item, user):
            item.update({
                "creation_run_id": 903,
                "status": "created",
                "progress": 1,
            })
            return {"id": 903}

        with (
            patch.object(
                server,
                "_create_script_import_run",
                side_effect=fake_create,
            ),
            patch.object(server, "save_db", lambda db: None),
        ):
            server.sync_script_import_batch_for_job(902)

        self.assertEqual(external_run["status"], "submitted")
        self.assertEqual(batch["items"][0]["creation_run_id"], 903)

    def test_startup_recovers_nonterminal_batch_once(self):
        batch, _, _ = self.seed_running_batch_with_job("success")
        created = []

        def fake_create(source_batch, item, user):
            next_run = {
                "id": 102,
                "request_id": "script-import-1-2",
                "user_id": user["id"],
                "store_id": 1,
                "script_import_batch_id": source_batch["id"],
                "script_import_item_id": item["id"],
                "job_id": None,
                "status": "created",
                "stage_progress": server._creation_progress("created"),
                "created_at": server.now(),
                "updated_at": server.now(),
                "finished_at": None,
            }
            server.DB["creation_runs"].append(next_run)
            item.update({
                "creation_run_id": next_run["id"],
                "status": "created",
                "progress": 1,
            })
            created.append(next_run["id"])
            return next_run

        with (
            patch.object(
                server,
                "_create_script_import_run",
                side_effect=fake_create,
            ),
            patch.object(server, "save_db", lambda db: None),
        ):
            self.assertEqual(server.resume_incomplete_script_import_batches(), 1)
            self.assertEqual(server.resume_incomplete_script_import_batches(), 1)

        self.assertEqual(batch["items"][0]["status"], "success")
        self.assertEqual(batch["items"][1]["creation_run_id"], 102)
        self.assertEqual(created, [102])

    def test_process_job_notifies_import_queue_after_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            videos = root / "videos"
            videos.mkdir()
            source = root / "shot.mp4"
            source.write_bytes(b"0" * 2048)
            job = {
                "id": 701,
                "user_id": self.user["id"],
                "store_id": 1,
                "status": "pending",
                "shot_jobs": [{
                    "order": 1,
                    "status": "success",
                    "result_url": "/shot.mp4",
                    "cost": 0,
                }],
                "plan_json": {"generation_mode": "single_task"},
                "quota_charged": False,
            }
            server.DB["jobs"].append(job)
            with (
                patch.object(server, "ROOT", root),
                patch.object(server, "VIDEOS", videos),
                patch.object(server, "media_metadata", return_value={
                    "duration": 15,
                    "width": 720,
                    "height": 1280,
                    "video_codec": "h264",
                    "audio_codec": "aac",
                    "has_audio": True,
                }),
                patch.object(server, "create_job_cover", return_value=None),
                patch.object(server, "save_db", lambda db: None),
                patch.object(
                    server,
                    "sync_script_import_batch_for_job",
                ) as notify,
            ):
                server.process_job(job["id"])

        self.assertEqual(job["status"], "success")
        notify.assert_called_once_with(job["id"])

    def test_process_job_notifies_import_queue_after_failure(self):
        job = {
            "id": 702,
            "user_id": self.user["id"],
            "store_id": 1,
            "status": "pending",
            "shot_jobs": [{"order": 1, "status": "pending"}],
            "plan_json": {},
            "coin_charged": False,
        }
        server.DB["jobs"].append(job)

        class FailingProvider:
            @staticmethod
            def generate_shot(source_job, shot):
                raise RuntimeError("provider failed")

        with (
            patch.object(server, "provider_for_job", return_value=FailingProvider()),
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "sync_script_import_batch_for_job",
            ) as notify,
        ):
            server.process_job(job["id"])

        self.assertEqual(job["status"], "failed")
        notify.assert_called_once_with(job["id"])

    def test_incomplete_selection_returns_script_specific_missing_fields(self):
        batch = self.create_review_batch()
        group = reviewed_group(script_count=1)
        group["city"] = ""
        group["scripts"][0]["uploaded_reference_images"] = []

        with self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post(
                "/api/script-imports/1/start",
                {
                    "store_groups": [group],
                    "selected_script_ids": ["store_1_script_1"],
                },
            )
        response = raised.exception.payload

        self.assertEqual(response["error"], "选中的脚本还有信息需要补充")
        self.assertEqual(
            response["missing_scripts"][0]["script_id"],
            "store_1_script_1",
        )
        self.assertIn("所在城市", response["missing_scripts"][0]["missing_fields"])
        self.assertIn(
            "门店场景参考图",
            response["missing_scripts"][0]["missing_fields"],
        )
        self.assertEqual(batch["status"], "review")
        self.assertEqual(server.DB["creation_runs"], [])

    def test_reopen_clears_old_scene_and_script_selection(self):
        batch = self.create_review_batch()
        group = reviewed_group(script_count=1)
        group["matched_store_id"] = 1
        group["scripts"][0]["reference_store_asset_id"] = 16
        group["scripts"][0]["uploaded_reference_images"] = [{
            "id": "old_store_scene",
            "asset_id": 16,
            "name": "上次使用的门店图",
            "kind": "scene",
            "asset_origin": "merchant_upload",
            "reference_role": "store_scene",
        }]
        batch.update({
            "status": "completed_with_errors",
            "store_groups": [group],
            "selected_script_ids": ["store_1_script_1"],
            "items": [{
                "id": 1,
                "script_id": "store_1_script_1",
                "status": "failed",
                "progress": 100,
                "error": "上次生成失败",
            }],
            "finished_at": server.now(),
        })

        with patch.object(server, "save_db", lambda db: None):
            response = self.handler.api_post(
                "/api/script-imports/1/reopen",
                {},
            )

        reopened = response["batch"]
        script = reopened["store_groups"][0]["scripts"][0]
        self.assertEqual(reopened["status"], "review")
        self.assertEqual(reopened["selected_script_ids"], [])
        self.assertIsNone(script["reference_store_asset_id"])
        self.assertIsNone(script["reference_person_asset_id"])
        self.assertEqual(script["uploaded_reference_images"], [])

    def test_planning_failure_immediately_advances_import_queues_once(self):
        direct_batch = self.create_review_batch()
        direct_batch.update({
            "status": "running",
            "items": [
                {
                    "id": 1,
                    "script_id": "store_1_script_1",
                    "title": "第一条失败脚本",
                    "creation_run_id": 801,
                    "status": "planning_video",
                    "progress": 58,
                    "required_action": None,
                    "error": "",
                },
                {
                    "id": 2,
                    "script_id": "store_1_script_2",
                    "title": "同批下一条脚本",
                    "creation_run_id": None,
                    "status": "queued",
                    "progress": 0,
                    "required_action": None,
                    "error": "",
                },
            ],
        })
        waiting_batch = {
            **copy.deepcopy(direct_batch),
            "id": 2,
            "request_id": "import_batch_test_002",
            "status": "queued",
            "items": [{
                "id": 1,
                "script_id": "store_2_script_1",
                "title": "下一批脚本",
                "creation_run_id": None,
                "status": "queued",
                "progress": 0,
                "required_action": None,
                "error": "",
            }],
        }
        server.DB["script_import_batches"].append(waiting_batch)
        first_run = {
            "id": 801,
            "user_id": self.user["id"],
            "store_id": 1,
            "source_type": "script_import",
            "script_import_batch_id": direct_batch["id"],
            "script_import_item_id": 1,
            "mode": "direct_video",
            "job_id": None,
            "status": "failed",
            "stage_progress": server._creation_progress("failed"),
            "error_code": "storyboard_generation_failed",
            "error_message": "分镜没有完成",
            "retryable_stage": "planning_video",
            "required_action": None,
            "created_at": server.now(),
            "updated_at": server.now(),
            "finished_at": server.now(),
        }
        server.DB["creation_runs"].append(first_run)
        created = []

        def fake_create(batch, item, user):
            run_id = 802 + len(created)
            run = {
                "id": run_id,
                "user_id": user["id"],
                "store_id": 1,
                "source_type": "script_import",
                "script_import_batch_id": batch["id"],
                "script_import_item_id": item["id"],
                "mode": "direct_video",
                "job_id": None,
                "status": "created",
                "stage_progress": server._creation_progress("created"),
                "required_action": None,
                "created_at": server.now(),
                "updated_at": server.now(),
                "finished_at": None,
            }
            server.DB["creation_runs"].append(run)
            item.update({
                "creation_run_id": run_id,
                "status": "created",
                "progress": 1,
                "updated_at": server.now(),
            })
            batch.update({
                "status": "running",
                "required_action": None,
                "updated_at": server.now(),
            })
            created.append((batch["id"], item["id"], run))
            return run

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "_create_script_import_run",
                side_effect=fake_create,
            ),
        ):
            server._sync_script_import_queue_after_planning_failure(801)
            server._sync_script_import_queue_after_planning_failure(801)

            second_run = created[0][2]
            server.update_creation_run(
                second_run,
                "failed",
                error_code="storyboard_generation_failed",
                error_message="第二条分镜也没有完成",
                retryable_stage="planning_video",
                required_action=None,
            )
            server._sync_script_import_queue_after_planning_failure(
                second_run["id"],
            )
            server._sync_script_import_queue_after_planning_failure(
                second_run["id"],
            )

        self.assertEqual(
            [(batch_id, item_id) for batch_id, item_id, _ in created],
            [(direct_batch["id"], 2), (waiting_batch["id"], 1)],
        )
        self.assertEqual(
            direct_batch["items"][1]["creation_run_id"],
            created[0][2]["id"],
        )
        self.assertEqual(direct_batch["status"], "completed_with_errors")
        self.assertIsNotNone(direct_batch["finished_at"])
        self.assertEqual(waiting_batch["status"], "running")
        self.assertEqual(
            waiting_batch["items"][0]["creation_run_id"],
            created[1][2]["id"],
        )
        self.assertEqual(
            len({item["id"] for item in server.DB["creation_runs"]}),
            3,
        )

    def test_internal_planning_failure_is_not_a_confirmation_and_retry_reopens_batch(self):
        batch = self.create_review_batch()
        batch.update({
            "status": "completed_with_errors",
            "finished_at": server.now(),
            "items": [{
                "id": 1,
                "script_id": "store_1_script_1",
                "title": "宝妈共情脚本",
                "creation_run_id": 801,
                "status": "failed",
                "progress": 100,
                "required_action": {"type": "retry"},
                "error": "分镜没有完成",
            }],
        })
        run = {
            "id": 801,
            "schema_version": 7,
            "request_id": "script-import-1-1",
            "user_id": self.user["id"],
            "store_id": 1,
            "source_type": "script_import",
            "script_import_batch_id": batch["id"],
            "script_import_item_id": 1,
            "idea_record_id": 1,
            "selected_script_index": 0,
            "mode": "direct_video",
            "job_id": None,
            "status": "failed",
            "stage_progress": server._creation_progress("failed"),
            "error_code": "storyboard_generation_failed",
            "error_message": "分镜没有完成",
            "retryable_stage": "planning_video",
            "required_action": {
                "type": "retry",
                "message": "可以从失败步骤继续重试",
            },
            "planning_auto_retry_count": 1,
            "created_at": server.now(),
            "updated_at": server.now(),
            "finished_at": server.now(),
        }
        server.DB["creation_runs"].append(run)

        with patch.object(server, "save_db", lambda db: None):
            server.sync_script_import_batch(batch, self.user)

        self.assertEqual(batch["items"][0]["status"], "failed")
        self.assertIsNone(batch["items"][0]["required_action"])

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
        ):
            self.handler.api_post("/api/creation-runs/801/retry", {})

        self.assertEqual(run["status"], "resolving_assets")
        self.assertEqual(run["planning_auto_retry_count"], 0)
        self.assertEqual(batch["status"], "running")
        self.assertIsNone(batch["finished_at"])
        self.assertEqual(batch["items"][0]["status"], "resolving_assets")
        self.assertEqual(batch["items"][0]["error"], "")
        self.assertIsNone(batch["items"][0]["required_action"])

    def test_stale_existing_store_binding_cannot_overwrite_another_store(self):
        batch = self.create_review_batch()
        existing = server.store_for(self.user["id"])
        original = copy.deepcopy(existing)
        group = reviewed_group(script_count=1)
        group["matched_store_id"] = existing["id"]

        with (
            patch.object(server, "save_db", lambda db: None),
            self.assertRaises(server.CreationRunStageError) as raised,
        ):
            self.handler.api_post(
                "/api/script-imports/1/start",
                {
                    "store_groups": [group],
                    "selected_script_ids": ["store_1_script_1"],
                },
            )

        self.assertIn("重新确认保存到哪家门店", str(raised.exception))
        self.assertEqual(batch["status"], "review")
        self.assertEqual(existing, original)

    def test_final_import_save_reuses_same_name_city_without_binding(self):
        existing = server.store_for(self.user["id"])
        existing.update({
            "name": "肩肩熊",
            "city": "武汉",
            "industry": "按摩推拿",
            "information_items": [],
        })
        group = reviewed_group(script_count=1)
        group["matched_store_id"] = None
        before_count = len([
            item for item in server.DB["stores"]
            if item.get("user_id") == self.user["id"]
        ])

        resolved, created = server._script_import_store_for_group(
            self.user,
            group,
            batch_id=1,
        )

        self.assertFalse(created)
        self.assertEqual(resolved["id"], existing["id"])
        self.assertEqual(len([
            item for item in server.DB["stores"]
            if item.get("user_id") == self.user["id"]
        ]), before_count)
        self.assertIn(
            "按次收费、不推销、不办卡",
            {
                item["value"]
                for item in resolved["information_items"]
            },
        )

    def test_preparing_batch_rejects_a_duplicate_start(self):
        batch = self.create_review_batch()
        batch["status"] = "preparing"

        with self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post(
                "/api/script-imports/1/start",
                {
                    "store_groups": [reviewed_group(script_count=1)],
                    "selected_script_ids": ["store_1_script_1"],
                },
            )

        self.assertEqual(raised.exception.status, 409)
        self.assertIn("不要重复提交", str(raised.exception))

    def test_restart_returns_interrupted_preparing_batch_to_review(self):
        batch = self.create_review_batch()
        batch["status"] = "preparing"
        group = server.normalize_reviewed_store_groups([
            reviewed_group(script_count=1),
        ])[0]

        with patch.object(server, "save_db", lambda db: None):
            partial_store, created = server._script_import_store_for_group(
                self.user,
                group,
                batch_id=batch["id"],
            )
            server.resume_incomplete_script_import_batches()
            reused_store, created_again = server._script_import_store_for_group(
                self.user,
                group,
                batch_id=batch["id"],
            )

        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(reused_store["id"], partial_store["id"])
        self.assertEqual(batch["status"], "review")
        self.assertIn("被中断", batch["required_action"]["message"])

    def test_multiple_videos_do_not_require_reference_audio(self):
        group = reviewed_group(script_count=2)
        groups = server.normalize_reviewed_store_groups([group])

        selected, selected_scripts = server.validate_selected_scripts(
            groups,
            ["store_1_script_1", "store_1_script_2"],
        )

        self.assertEqual(
            selected,
            ["store_1_script_1", "store_1_script_2"],
        )
        self.assertEqual(len(selected_scripts), 2)

    def test_script_must_explicitly_choose_one_offer_when_group_has_options(self):
        group = reviewed_group(script_count=1)
        second_offer = copy.deepcopy(group["offers"][0])
        second_offer.update({
            "temp_id": "store_1_offer_2",
            "name": "全身精油 SPA",
            "price": "128元",
            "total_duration": "90分钟",
        })
        group["offers"].append(second_offer)
        group["scripts"][0]["selected_offer_temp_id"] = ""
        groups = server.normalize_reviewed_store_groups([group])

        with self.assertRaises(server.ScriptImportReviewError) as raised:
            server.validate_selected_scripts(
                groups,
                ["store_1_script_1"],
            )

        self.assertIn(
            "推广项目",
            raised.exception.details[0]["missing_fields"],
        )

    def test_generic_people_guidance_does_not_force_a_person_upload(self):
        group = reviewed_group(script_count=1)
        group["scripts"][0]["material_requirements"]["people"] = [
            "疲惫上班族",
            "专业技师",
        ]
        group["scripts"][0]["uploaded_reference_images"].append({
            "id": "generated_people_frame",
            "name": "AI 人物剧情图",
            "kind": "scene",
            "data_url": PNG_DATA_URL,
            "asset_origin": "ai_generated",
            "reference_role": "generated_story_frame",
            "contains_generated_person": True,
            "consent_checked": False,
        })
        groups = server.normalize_reviewed_store_groups([group])

        selected, _ = server.validate_selected_scripts(
            groups,
            ["store_1_script_1"],
        )

        self.assertEqual(selected, ["store_1_script_1"])

    def test_only_selected_store_groups_and_scripts_are_persisted(self):
        batch = self.create_review_batch()
        first_group = reviewed_group(script_count=1)
        second_group = reviewed_group(script_count=1)
        second_group.update({
            "temp_id": "store_2",
            "name": "未选择的门店",
            "city": "",
            "industry": "其他",
            "offers": [],
        })
        second_group["scripts"][0].update({
            "temp_id": "store_2_script_1",
            "selected_offer_temp_id": "",
            "title": "未选择脚本",
        })

        with (
            patch.object(
                server,
                "_script_import_upload_assets",
                side_effect=self.fake_upload,
            ),
            patch.object(server, "_script_import_save_audio", return_value=None),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(server, "save_db", lambda db: None),
        ):
            self.handler.api_post(
                "/api/script-imports/1/start",
                {
                    "store_groups": [first_group, second_group],
                    "selected_script_ids": ["store_1_script_1"],
                },
            )

        self.assertEqual(
            [group["temp_id"] for group in batch["store_groups"]],
            ["store_1"],
        )
        self.assertFalse(any(
            item.get("name") == "未选择的门店"
            for item in server.DB["stores"]
        ))
        self.assertNotIn(
            "data:image/",
            str(batch["store_groups"]),
        )

    def test_failed_second_script_rolls_back_saved_store_offer_and_assets(self):
        batch = self.create_review_batch()
        groups = server.normalize_reviewed_store_groups([
            reviewed_group(script_count=2),
        ])
        selected, scripts = server.validate_selected_scripts(
            groups,
            ["store_1_script_1", "store_1_script_2"],
            shared_reference_audio=self.reference_audio_draft(),
        )
        counts_before = {
            key: len(server.DB[key])
            for key in ("stores", "store_offers", "assets")
        }
        upload_calls = 0

        def fail_second_upload(batch_value, user, group, script, store):
            nonlocal upload_calls
            upload_calls += 1
            if upload_calls == 2:
                raise ValueError("第二条素材保存失败")
            return self.fake_upload(batch_value, user, group, script, store)

        with (
            patch.object(
                server,
                "_script_import_upload_assets",
                side_effect=fail_second_upload,
            ),
            patch.object(server, "_script_import_save_audio", return_value=None),
            patch.object(server, "cleanup_asset_storage") as cleanup_asset,
            patch.object(server, "save_db", lambda db: None),
        ):
            with self.assertRaisesRegex(ValueError, "第二条素材保存失败"):
                server.prepare_script_import_batch(
                    batch,
                    self.user,
                    groups,
                    selected,
                    scripts,
                )

        self.assertEqual(batch["status"], "review")
        cleanup_asset.assert_called_once()
        for key, count in counts_before.items():
            self.assertEqual(len(server.DB[key]), count)

    def test_reference_audio_is_saved_as_metadata_only_and_locked_to_the_run(self):
        batch = self.create_review_batch()
        group = reviewed_group(script_count=1)
        raw_audio = b"ID3\x04\x00\x00\x00\x00\x00\x00"
        group["scripts"][0]["uploaded_reference_audio"] = {
            "name": "口播语气.mp3",
            "mime_type": "audio/mpeg",
            "purpose": "voice_style",
            "size_bytes": len(raw_audio),
            "data_url": (
                "data:audio/mpeg;base64,"
                + base64.b64encode(raw_audio).decode("ascii")
            ),
        }
        groups = server.normalize_reviewed_store_groups([group])
        selected, scripts = server.validate_selected_scripts(
            groups,
            ["store_1_script_1"],
        )

        with tempfile.TemporaryDirectory() as directory, patch.object(
            server,
            "SCRIPT_REFERENCE_AUDIO",
            Path(directory),
        ), patch.object(
                server,
                "_script_import_upload_assets",
                side_effect=self.fake_upload,
        ), patch.object(
            server,
            "start_creation_run",
            return_value=False,
        ), patch.object(server, "save_db", lambda db: None):
            server.prepare_script_import_batch(
                batch, self.user, groups, selected, scripts,
            )
            server.sync_script_import_batch(batch, self.user)
            audio_record = server.DB["script_reference_audio"][0]
            self.assertTrue(
                (Path(directory) / Path(audio_record["file_path"]).name).is_file()
            )

        script_audio = batch["store_groups"][0]["scripts"][0][
            "uploaded_reference_audio"
        ]
        self.assertNotIn("data_url", script_audio)
        self.assertEqual(script_audio["purpose"], "voice_style")
        self.assertEqual(script_audio["model_delivery"], "creative_reference_only")
        public = server.public_script_import_batch(batch)
        self.assertNotIn(
            "data_url",
            public["store_groups"][0]["scripts"][0]["uploaded_reference_audio"],
        )
        run = server.DB["creation_runs"][0]
        self.assertEqual(
            run["reference_audio_snapshot"]["id"],
            audio_record["id"],
        )
        self.assertIn(
            "不接收参考音频文件",
            run["reference_audio_snapshot"]["delivery_note"],
        )


if __name__ == "__main__":
    unittest.main()
