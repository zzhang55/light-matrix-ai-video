import json
import unittest
from unittest.mock import patch

from tests._server_test_runtime import reset_server_state, server


class TemplateGalleryApiTests(unittest.TestCase):
    def setUp(self):
        reset_server_state()
        self.user = next(
            item for item in server.DB["users"]
            if item["account"] == "meili001"
        )
        self.store = next(
            item for item in server.DB["stores"]
            if item["user_id"] == self.user["id"]
        )
        self.store.update({
            "name": "光谷舒缓馆",
            "industry": "养生馆",
            "city": "武汉",
            "main_project": "肩颈舒缓",
            "default_platform": "douyin",
            "default_cta": "提前预约了解详情",
        })
        self.offer = {
            "id": 901,
            "store_id": self.store["id"],
            "version": 2,
            "name": "肩颈舒缓体验",
            "platforms": ["douyin"],
            "selling_points": ["独立安静空间"],
            "benefits": [],
            "default_cta": "提前预约了解详情",
            "source_text": "肩颈舒缓体验",
            "status": "active",
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["store_offers"] = [self.offer]
        self.handler = server._InternalWorkflowHandler(self.user)

    def body(self, request_id="template_gallery_create_001", **overrides):
        payload = {
            "request_id": request_id,
            "source_type": "template_gallery",
            "gallery_template_id": "store_atmosphere_offer",
            "gallery_template_version_id": "store_atmosphere_offer_v1",
            "mode": "scripts_first",
            "offer_id": self.offer["id"],
            "platform": "douyin",
            "presenter_mode": "none",
            "max_script_coin_cost": 0,
            "max_video_coin_cost": 0,
        }
        payload.update(overrides)
        return payload

    def assert_api_error(self, body, text, status=None):
        with self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post("/api/creation-runs", body)
        self.assertIn(text, str(raised.exception))
        if status is not None:
            self.assertEqual(raised.exception.status, status)

    def test_gallery_get_returns_only_safe_card_and_slot_summary(self):
        response = self.handler.api_get("/api/template-gallery", {})
        self.assertEqual(len(response["items"]), 1)
        item = response["items"][0]
        self.assertEqual(item["gallery_template_id"], "store_atmosphere_offer")
        self.assertEqual(
            item["gallery_template_version_id"],
            "store_atmosphere_offer_v1",
        )
        self.assertEqual(item["duration_seconds"], 15)
        self.assertEqual(item["aspect_ratio"], "9:16")
        self.assertEqual(item["presenter_mode"], "none")
        self.assertEqual(item["required_asset_count"], 3)
        self.assertFalse(item["capabilities"]["bgm"])
        self.assertFalse(item["capabilities"]["voice_clone"])
        self.assertEqual(
            [
                slot["slot_type"]
                for slot in item["slots"]
                if slot["slot_type"] != "text"
            ],
            ["scene", "scene", "product"],
        )
        serialized = json.dumps(response, ensure_ascii=False)
        for forbidden in (
            "candidate_template",
            "dialogue_segments_template",
            "visual_beats_template",
            "template_spec_snapshot",
            "template_execution_snapshot",
            "prompt_template",
        ):
            self.assertNotIn(forbidden, serialized)

        admin = next(
            item for item in server.DB["users"]
            if item["role"] == "admin"
        )
        with self.assertRaises(server.CreationRunStageError) as raised:
            server._InternalWorkflowHandler(admin).api_get(
                "/api/template-gallery", {}
            )
        self.assertEqual(raised.exception.status, 403)

    def test_template_create_is_one_candidate_run_in_existing_flow(self):
        runs_before = len(server.DB["creation_runs"])
        ideas_before = len(server.DB["ad_ideas"])
        batches_before = len(server.DB["ad_idea_batches"])
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run") as start,
        ):
            response = self.handler.api_post(
                "/api/creation-runs", self.body()
            )
            scripts_response = self.handler.api_get(
                f"/api/creation-runs/{response['id']}/scripts", {}
            )
            candidate = scripts_response["scripts"][0]
            selected = self.handler.api_post(
                f"/api/creation-runs/{response['id']}/select-script",
                {
                    "candidate_id": candidate["candidate_id"],
                    "script_index": 0,
                },
            )

        self.assertEqual(response["status"], "scripts_ready")
        self.assertEqual(response["source_type"], "template_gallery")
        self.assertEqual(response["gallery_template_id"], "store_atmosphere_offer")
        self.assertEqual(
            response["gallery_template_version_id"],
            "store_atmosphere_offer_v1",
        )
        history_by_key = {
            item["key"]: item for item in response["step_details"]
        }
        self.assertEqual(
            history_by_key["scripts"]["title"],
            "生成模板单稿",
        )
        self.assertEqual(
            history_by_key["selection"]["title"],
            "确认唯一单稿",
        )
        self.assertFalse(start.called)
        self.assertEqual(len(server.DB["creation_runs"]), runs_before + 1)
        self.assertEqual(len(server.DB["ad_ideas"]), ideas_before + 1)
        self.assertEqual(len(server.DB["ad_idea_batches"]), batches_before)
        run = next(
            item for item in server.DB["creation_runs"]
            if item["id"] == response["id"]
        )
        record = next(
            item for item in server.DB["ad_ideas"]
            if item["id"] == run["idea_record_id"]
        )
        self.assertEqual(record["creation_run_id"], run["id"])
        self.assertEqual(len(record["ideas_json"]["ideas"]), 1)
        self.assertEqual(run["template_id"], "boss_talk")
        self.assertNotEqual(run["template_id"], run["gallery_template_id"])
        for private_key in (
            "template_spec_snapshot",
            "template_input_snapshot",
            "template_execution_snapshot",
            "template_input_sources",
        ):
            self.assertIn(private_key, run)
            self.assertNotIn(private_key, response)
        self.assertEqual(selected["status"], "awaiting_script_edit")
        self.assertEqual(selected["selected_script_id"], candidate["candidate_id"])

    def test_idempotent_replay_creates_no_second_run_or_idea(self):
        body = self.body("template_idempotent_001")
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
        ):
            first = self.handler.api_post("/api/creation-runs", body)
            second = self.handler.api_post("/api/creation-runs", body)
        self.assertEqual(first["id"], second["id"])
        self.assertTrue(second["idempotent_replay"])
        self.assertEqual(
            len([
                run for run in server.DB["creation_runs"]
                if run.get("request_id") == body["request_id"]
            ]),
            1,
        )
        self.assertEqual(
            len([
                idea for idea in server.DB["ad_ideas"]
                if idea.get("request_id") == body["request_id"]
            ]),
            1,
        )

    def test_template_and_offer_identifiers_are_strict(self):
        with patch.object(server, "save_db", lambda db: None):
            self.assert_api_error(
                self.body(
                    "wrong_template_001",
                    gallery_template_id="unknown_template",
                ),
                "不存在",
                404,
            )
            self.assert_api_error(
                self.body(
                    "wrong_version_001",
                    gallery_template_version_id="store_atmosphere_offer_v2",
                ),
                "不存在",
                404,
            )
            self.assert_api_error(
                self.body("wrong_mode_001", mode="direct_video"),
                "scripts_first",
                409,
            )
            self.assert_api_error(
                self.body("missing_offer_001", offer_id=None),
                "显式选择",
                409,
            )
            self.assert_api_error(
                self.body("invalid_offer_001", offer_id=999999),
                "不存在或已停用",
                404,
            )
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["ad_ideas"], [])

    def test_missing_store_is_rejected_without_creating_minimal_store(self):
        server.DB["stores"] = [
            store for store in server.DB["stores"]
            if store.get("user_id") != self.user["id"]
        ]
        with patch.object(server, "save_db", lambda db: None):
            self.assert_api_error(
                self.body("template_missing_store_001"),
                "完善门店",
                409,
            )
        self.assertFalse(any(
            store.get("user_id") == self.user["id"]
            for store in server.DB["stores"]
        ))
        self.assertEqual(server.DB["creation_runs"], [])

    def test_overlong_unmarked_and_unsafe_copy_is_rejected_before_create(self):
        with patch.object(server, "save_db", lambda db: None):
            self.assert_api_error(
                self.body(
                    "template_long_copy_001",
                    template_inputs={
                        "project_selling_point": "卖" * 21,
                    },
                ),
                "最大20字",
                409,
            )
            self.assert_api_error(
                self.body(
                    "template_long_name_001",
                    template_inputs={
                        "project_name": "项" * 15,
                    },
                ),
                "最大14字",
                409,
            )
            self.assert_api_error(
                self.body(
                    "template_unmarked_copy_001",
                    project_selling_point="独立空间",
                ),
                "template_inputs",
            )
            self.assert_api_error(
                self.body(
                    "template_unsafe_copy_001",
                    template_inputs={
                        "project_selling_point": "保证治愈",
                    },
                ),
                "高风险承诺",
                409,
            )
            self.assert_api_error(
                self.body(
                    "template_unsafe_cta_001",
                    template_inputs={
                        "cta_text": "立即预约百分百有效",
                    },
                ),
                "高风险承诺",
                409,
            )
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["ad_ideas"], [])

    def test_missing_confirmed_copy_and_identity_limits_are_rejected(self):
        with patch.object(server, "save_db", lambda db: None):
            self.offer["selling_points"] = []
            self.offer["benefits"] = []
            self.assert_api_error(
                self.body("template_missing_selling_point_001"),
                "template_inputs.project_selling_point",
                409,
            )

            self.offer["selling_points"] = ["独立安静空间"]
            self.offer["default_cta"] = ""
            self.store["default_cta"] = ""
            self.assert_api_error(
                self.body("template_missing_cta_001"),
                "template_inputs.cta_text",
                409,
            )

            self.offer["default_cta"] = "提前预约了解详情"
            self.store["name"] = "门" * 13
            self.assert_api_error(
                self.body("template_long_store_name_001"),
                "最大12字",
                409,
            )

            self.store["name"] = "光谷舒缓馆"
            self.store["city"] = "城" * 11
            self.assert_api_error(
                self.body("template_long_city_001"),
                "最大10字",
                409,
            )

        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["ad_ideas"], [])

    def test_explicit_template_inputs_support_long_offer_name_and_keep_sources(self):
        self.offer.update({
            "name": "60分钟全身传统推拿加20分钟草本热敷体验套餐",
            "selling_points": [],
            "benefits": [],
            "default_cta": "",
        })
        self.store["default_cta"] = ""
        body = self.body(
            "template_confirmed_inputs_001",
            template_inputs={
                "project_name": "舒缓体验",
                "project_selling_point": "独立安静空间",
                "cta_text": "提前预约了解",
            },
        )
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
        ):
            response = self.handler.api_post("/api/creation-runs", body)
        run = next(
            item for item in server.DB["creation_runs"]
            if item["id"] == response["id"]
        )
        self.assertEqual(
            set(run["template_input_sources"].values())
            & {"template_inputs.merchant_confirmed"},
            {"template_inputs.merchant_confirmed"},
        )
        self.assertEqual(
            run["template_input_sources"]["project_name"],
            "template_inputs.merchant_confirmed",
        )
        self.assertEqual(
            run["template_input_sources"]["project_selling_point"],
            "template_inputs.merchant_confirmed",
        )
        self.assertEqual(
            run["template_input_sources"]["cta_text"],
            "template_inputs.merchant_confirmed",
        )
        confirmed = run["template_input_snapshot"]["confirmed_variables"]
        self.assertEqual(confirmed["project_name"], "舒缓体验")
        self.assertEqual(confirmed["cta_text"], "提前预约了解")
        self.assertNotIn("template_input_sources", response)

    def test_active_template_run_blocks_a_second_request(self):
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
        ):
            first = self.handler.api_post(
                "/api/creation-runs",
                self.body("template_active_first_001"),
            )
            self.assertEqual(first["status"], "scripts_ready")
            self.assert_api_error(
                self.body("template_active_second_001"),
                "正在处理",
                409,
            )
        self.assertEqual(len(server.DB["creation_runs"]), 1)
        self.assertEqual(len(server.DB["ad_ideas"]), 1)

    def test_linked_preview_rejects_missing_wrong_and_unconfirmed_run(self):
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
        ):
            created = self.handler.api_post(
                "/api/creation-runs",
                self.body("template_preview_guard_001"),
            )
            run = next(
                item for item in server.DB["creation_runs"]
                if item["id"] == created["id"]
            )
            preview_body = {
                "idea_id": run["idea_record_id"],
                "idea_index": 0,
                "presenter_mode": "none",
            }

            with self.assertRaisesRegex(
                server.CreationRunStageError,
                "关联的一键成片任务",
            ) as missing_run:
                self.handler.api_post(
                    "/api/ad-script-previews",
                    preview_body,
                )
            self.assertEqual(missing_run.exception.status, 409)

            with self.assertRaisesRegex(
                server.CreationRunStageError,
                "确认脚本",
            ) as unconfirmed:
                self.handler.api_post(
                    "/api/ad-script-previews",
                    {
                        **preview_body,
                        "creation_run_id": run["id"],
                    },
                )
            self.assertEqual(unconfirmed.exception.status, 409)

            wrong_run = json.loads(json.dumps(run, ensure_ascii=False))
            wrong_run.update({
                "id": run["id"] + 1000,
                "request_id": "template_preview_wrong_owner_001",
                "selection_confirmed": True,
                "status": "resolving_assets",
            })
            server.DB["creation_runs"].append(wrong_run)
            with self.assertRaisesRegex(
                server.CreationRunStageError,
                "关联的一键成片任务",
            ) as wrong_owner:
                self.handler.api_post(
                    "/api/ad-script-previews",
                    {
                        **preview_body,
                        "creation_run_id": wrong_run["id"],
                    },
                )
            self.assertEqual(wrong_owner.exception.status, 409)

        self.assertEqual(server.DB["ad_previews"], [])

    def test_template_script_is_read_only_through_rewrite_and_confirm_apis(self):
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
        ):
            created = self.handler.api_post(
                "/api/creation-runs",
                self.body("template_locked_script_001"),
            )
            scripts = self.handler.api_get(
                f"/api/creation-runs/{created['id']}/scripts",
                {},
            )["scripts"]
            candidate = scripts[0]
            self.handler.api_post(
                f"/api/creation-runs/{created['id']}/select-script",
                {
                    "candidate_id": candidate["candidate_id"],
                    "script_index": 0,
                },
            )
            run = next(
                item for item in server.DB["creation_runs"]
                if item["id"] == created["id"]
            )
            source_segments = run[
                "selected_script_original_dialogue_segments"
            ]
            source_visual = run["selected_script_original_visual_brief"]
            common = {
                "candidate_id": run["selected_script_id"],
                "source_hash": run["selected_script_original_hash"],
            }

            with self.assertRaisesRegex(
                server.CreationRunStageError,
                "不支持局部改写",
            ) as segment_error:
                self.handler.api_post(
                    f"/api/creation-runs/{created['id']}/rewrite-segment",
                    common,
                )
            self.assertEqual(segment_error.exception.status, 409)
            with self.assertRaisesRegex(
                server.CreationRunStageError,
                "不支持整体改写",
            ) as script_error:
                self.handler.api_post(
                    f"/api/creation-runs/{created['id']}/rewrite-script",
                    common,
                )
            self.assertEqual(script_error.exception.status, 409)

            edited_dialogue = [
                {
                    "segment_id": item["segment_id"],
                    "exact_text": (
                        "这是一句未经模板确认的新台词"
                        if index == 0 else item["exact_text"]
                    ),
                }
                for index, item in enumerate(source_segments)
            ]
            with self.assertRaisesRegex(
                server.CreationRunStageError,
                "台词已锁定",
            ) as dialogue_error:
                self.handler.api_post(
                    f"/api/creation-runs/{created['id']}/confirm-script",
                    {
                        **common,
                        "dialogue_segments": edited_dialogue,
                        "visual_brief": source_visual,
                    },
                )
            self.assertEqual(dialogue_error.exception.status, 409)

            original_dialogue = [
                {
                    "segment_id": item["segment_id"],
                    "exact_text": item["exact_text"],
                }
                for item in source_segments
            ]
            with self.assertRaisesRegex(
                server.CreationRunStageError,
                "画面结构已锁定",
            ) as visual_error:
                self.handler.api_post(
                    f"/api/creation-runs/{created['id']}/confirm-script",
                    {
                        **common,
                        "dialogue_segments": original_dialogue,
                        "visual_brief": f"{source_visual}，再加入新镜头",
                    },
                )
            self.assertEqual(visual_error.exception.status, 409)

            with patch(
                "services.ad_script_generator_service."
                "revise_campaign_script_dialogue"
            ) as revise:
                confirmed = self.handler.api_post(
                    f"/api/creation-runs/{created['id']}/confirm-script",
                    {
                        **common,
                        "dialogue_segments": original_dialogue,
                        "visual_brief": source_visual,
                    },
                )
            self.assertFalse(revise.called)
            self.assertEqual(confirmed["status"], "resolving_assets")
            self.assertEqual(
                run["selected_script_hash"],
                run["selected_script_original_hash"],
            )
            record = next(
                item for item in server.DB["ad_ideas"]
                if item["id"] == run["idea_record_id"]
            )
            external_handler_type = type(
                "ExternalWorkflowProbe",
                (),
                {},
            )
            with (
                patch.object(
                    server,
                    "_InternalWorkflowHandler",
                    external_handler_type,
                ),
                self.assertRaisesRegex(
                    server.CreationRunStageError,
                    "任务协调器创建",
                ) as external_preview,
            ):
                self.handler.api_post(
                    "/api/ad-script-previews",
                    {
                        "creation_run_id": run["id"],
                        "idea_id": record["id"],
                        "idea_index": run["selected_script_index"],
                        "presenter_mode": "none",
                    },
                )
            self.assertEqual(external_preview.exception.status, 409)
            preview = server._ensure_creation_preview(
                run,
                record,
                run["selected_script_index"],
                self.handler,
            )
            asset_plan = server._creation_asset_plan_for_selection(preview)

            self.assertEqual(preview["presenter_mode"], "none")
            self.assertEqual(
                [
                    (
                        requirement["requirement_id"],
                        requirement["allowed_asset_kinds"],
                        requirement["count"],
                    )
                    for requirement in asset_plan["requirements"]
                ],
                [
                    ("storefront_scene", ["scene"], 1),
                    ("interior_scene", ["scene"], 1),
                    ("project_product", ["product"], 1),
                ],
            )
            self.assertFalse(any(
                "person" in requirement["allowed_asset_kinds"]
                for requirement in asset_plan["requirements"]
            ))

            with self.assertRaisesRegex(
                server.CreationRunStageError,
                "关联的一键成片任务",
            ) as missing_plan_run:
                self.handler.api_post(
                    "/api/video-plans",
                    {"preview_id": preview["id"]},
                )
            self.assertEqual(missing_plan_run.exception.status, 409)
            with self.assertRaisesRegex(
                server.CreationRunStageError,
                "不能创建视频计划",
            ) as early_plan:
                self.handler.api_post(
                    "/api/video-plans",
                    {
                        "creation_run_id": run["id"],
                        "preview_id": preview["id"],
                    },
                )
            self.assertEqual(early_plan.exception.status, 409)

            run["status"] = "planning_video"
            with (
                patch.object(
                    server,
                    "_InternalWorkflowHandler",
                    external_handler_type,
                ),
                self.assertRaisesRegex(
                    server.CreationRunStageError,
                    "任务协调器创建",
                ) as external_plan,
            ):
                self.handler.api_post(
                    "/api/video-plans",
                    {
                        "creation_run_id": run["id"],
                        "preview_id": preview["id"],
                    },
                )
            self.assertEqual(external_plan.exception.status, 409)

            fake_plan = {
                "id": server.next_id(server.DB["video_plans"]),
                "user_id": run["user_id"],
                "store_id": run["store_id"],
                "creation_run_id": run["id"],
                "ad_preview_id": preview["id"],
                "presenter_mode": "none",
                "person_asset_id": None,
                "status": "draft",
                "coin_cost": 0,
                "target_duration": 15,
            }
            server.DB["video_plans"].append(fake_plan)
            run["video_plan_id"] = fake_plan["id"]
            run["status"] = "submitting"
            run["coin_cost_snapshot"] = 0
            run["billing_authorization"]["max_video_coin_cost"] = 0

            with self.assertRaisesRegex(
                server.CreationRunStageError,
                "关联的一键成片任务提交",
            ) as missing_job_run:
                self.handler.api_post(
                    "/api/video-jobs",
                    {"plan_id": fake_plan["id"]},
                )
            self.assertEqual(missing_job_run.exception.status, 409)
            with (
                patch.object(
                    server,
                    "_InternalWorkflowHandler",
                    external_handler_type,
                ),
                self.assertRaisesRegex(
                    server.CreationRunStageError,
                    "任务协调器提交",
                ) as external_job,
            ):
                self.handler.api_post(
                    "/api/video-jobs",
                    {
                        "plan_id": fake_plan["id"],
                        "creation_run_id": run["id"],
                    },
                )
            self.assertEqual(external_job.exception.status, 409)


if __name__ == "__main__":
    unittest.main()
