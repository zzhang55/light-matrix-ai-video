import copy
import unittest
from unittest.mock import Mock, patch

from tests._server_test_runtime import reset_server_state, server


class GroupBuyUnifiedProductionApiTests(unittest.TestCase):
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
            "description": "光谷附近的真实到店服务空间",
        })
        self.offer = {
            "id": server.next_id(server.DB["store_offers"]),
            "store_id": self.store["id"],
            "name": "肩颈舒缓到店团购",
            "source_text": "肩颈舒缓到店团购，具体内容以团购详情为准",
            "service_items": ["肩颈舒缓"],
            "platforms": ["douyin"],
            "version": 1,
            "status": "active",
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["store_offers"].append(self.offer)
        self.handler = server._InternalWorkflowHandler(self.user)
        self.people = [self._person(index) for index in range(1, 5)]
        self.room = self._scene("护理室", "service_room")
        self.storefront = self._scene("门头", "storefront")
        self.voice = self._voice("店长声音")

    def _person(self, index, **overrides):
        item = {
            "id": server.next_id(server.DB["assets"]),
            "store_id": self.store["id"],
            "kind": "person",
            "name": f"测试人物{index}",
            "url": f"/data/uploads/person-{index}.png",
            "status": "normal",
            "consent_checked": True,
            "volcengine_asset_id": f"asset-person-{index:04d}",
            "is_platform_asset": True,
            "asset_origin": "volcengine_official_virtual",
            "created_at": server.now(),
        }
        item.update(overrides)
        server.DB["assets"].append(item)
        return item

    def _scene(self, name, scene_role, *, store_id=None):
        item = {
            "id": server.next_id(server.DB["assets"]),
            "store_id": store_id or self.store["id"],
            "kind": "scene",
            "name": name,
            "url": f"/data/uploads/{name}.png",
            "status": "normal",
            "scene_role": scene_role,
            "volcengine_asset_id": (
                f"asset-scene-{name.encode('utf-8').hex()[:24]}"
            ),
            "created_at": server.now(),
        }
        server.DB["assets"].append(item)
        return item

    def _voice(self, name):
        item = {
            "id": server.next_id(server.DB["voice_assets"]),
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "name": name,
            "purpose": "voice_style",
            "mime_type": "audio/mpeg",
            "extension": "mp3",
            "size_bytes": 1024,
            "fingerprint": (name.encode("utf-8").hex() + "0" * 64)[:64],
            "consent_confirmed": True,
            "storage_status": "ready",
            "storage_key": f"test/{name}.mp3",
            "status": "active",
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["voice_assets"].append(item)
        return item

    def _create_and_confirm_script(self, suffix):
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=server.deterministic_cocreate_generator,
            ),
        ):
            created = self.handler.api_post(
                "/api/group-buy/co-creation-sessions",
                {
                    "store_id": self.store["id"],
                    "offer_id": self.offer["id"],
                    "expected_offer_version": 1,
                    "request_id": f"unified_session_{suffix}",
                    "initial_message": "我没想法，先帮我写一版",
                },
            )
        current = created["current_revision"]
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server, "build_group_buy_director_planner", return_value=None,
            ),
        ):
            confirmed = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{created['session']['id']}/confirm-script"
                ),
                {
                    "request_id": f"unified_script_{suffix}",
                    "revision": current["revision"],
                    "draft_hash": current["draft_hash"],
                    "session_version": created["session"]["session_version"],
                },
            )
        return created, confirmed

    def _quote(
        self,
        confirmed,
        suffix,
        *,
        person=None,
        voice=None,
        scene=None,
        segment_assignments=None,
    ):
        person = person or self.people[0]
        voice = voice or self.voice
        scene = scene or self.room
        director = confirmed["director_plan"]
        execution = confirmed["execution_plan"]
        with patch.object(server, "save_db", lambda db: None):
            return self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/production/quote"
                ),
                {
                    "request_id": f"unified_quote_{suffix}",
                    "plan_id": director["id"],
                    "expected_version": director["version"],
                    "expected_plan_hash": execution["plan_hash"],
                    "material_selection": {
                        "person_asset_id": person["id"],
                        "voice_asset_id": voice["id"],
                        "bindings": [{
                            "requirement_id": "store_scene",
                            "asset_id": scene["id"],
                        }],
                        **({
                            "segment_scene_assignments": (
                                segment_assignments
                            ),
                        } if segment_assignments is not None else {}),
                    },
                },
            )

    def _final_confirm(self, confirmed, quote, suffix):
        director = confirmed["director_plan"]
        execution = confirmed["execution_plan"]
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
        ):
            return self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/director-plan/confirm"
                ),
                {
                    "request_id": f"unified_final_{suffix}",
                    "plan_id": director["id"],
                    "expected_version": director["version"],
                    "expected_plan_hash": execution["plan_hash"],
                    "max_video_coin_cost": execution["estimated_coin_cost"],
                    "quote_hash": quote["quote"]["quote_hash"],
                },
            )

    def test_quote_precedes_run_and_final_freezes_one_run(self):
        _, confirmed = self._create_and_confirm_script("freeze_001")
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])

        quoted = self._quote(confirmed, "freeze_001")
        self.assertEqual(quoted["status"], "quoted")
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])

        first = self._final_confirm(confirmed, quoted, "freeze_001")
        second = self._final_confirm(confirmed, quoted, "freeze_001")
        self.assertFalse(first["idempotent_replay"])
        self.assertTrue(second["idempotent_replay"])
        self.assertEqual(len(server.DB["creation_runs"]), 1)
        run = server.DB["creation_runs"][0]
        frozen_bindings = copy.deepcopy(run["asset_bindings_snapshot"])
        frozen_roles = copy.deepcopy(run["role_references_snapshot"])
        self.assertEqual(run["person_asset_id"], self.people[0]["id"])
        self.assertEqual(run["scene_asset_id"], self.room["id"])
        self.assertEqual(
            run["group_buy_material_snapshot"]["voice_asset_id"],
            self.voice["id"],
        )

        self.people[0]["name"] = "后来改名的人物"
        self.room["name"] = "后来改名的场景"
        self.voice["name"] = "后来改名的声音"
        self.assertEqual(run["asset_bindings_snapshot"], frozen_bindings)
        self.assertEqual(run["role_references_snapshot"], frozen_roles)

    def test_material_arrangement_ai_is_idempotent_and_creates_no_task(self):
        _, confirmed = self._create_and_confirm_script("arrange_ai_001")
        director = confirmed["director_plan"]
        execution = confirmed["execution_plan"]
        preparation = confirmed["production_preparation"]
        base = preparation["material_arrangement"]
        self.assertEqual(base["planner_source"], "deterministic")
        self.assertEqual(
            len(base["segments"]), len(execution["segments"])
        )
        self.assertIn("尚未分析图片内容", base["disclosure"])

        def proposal(payload):
            return {"segments": [
                {
                    "segment_index": row["segment_index"],
                    "recommended_scene_asset_id": row[
                        "candidate_scenes"
                    ][-1]["id"],
                    "reason": "按本段已确认画面语义和场景标签选择。",
                }
                for row in payload["segments"]
            ]}

        planner = Mock(side_effect=proposal)
        arrange_body = {
            "request_id": "unified_arrange_ai_001",
            "plan_id": director["id"],
            "expected_version": director["version"],
            "expected_plan_hash": execution["plan_hash"],
        }
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_material_arrangement_planner",
                return_value=planner,
            ),
        ):
            arranged = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/production/arrange"
                ),
                arrange_body,
            )
            replayed = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/production/arrange"
                ),
                arrange_body,
            )
        self.assertEqual(planner.call_count, 1)
        self.assertEqual(
            arranged["material_arrangement"]["planner_source"], "ai"
        )
        self.assertFalse(arranged["idempotent_replay"])
        self.assertTrue(replayed["idempotent_replay"])
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])

    def test_material_arrangement_ai_failure_falls_back_honestly(self):
        _, confirmed = self._create_and_confirm_script("arrange_busy_001")
        director = confirmed["director_plan"]
        execution = confirmed["execution_plan"]
        planner = Mock(side_effect=TimeoutError("provider timeout"))
        arrange_body = {
            "request_id": "unified_arrange_busy_001",
            "plan_id": director["id"],
            "expected_version": director["version"],
            "expected_plan_hash": execution["plan_hash"],
        }
        path = (
            "/api/group-buy/co-creation-sessions/"
            f"{confirmed['session']['id']}/production/arrange"
        )
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_material_arrangement_planner",
                return_value=planner,
            ),
        ):
            arranged = self.handler.api_post(path, arrange_body)
            replayed = self.handler.api_post(path, arrange_body)

        recommendation = arranged["material_arrangement"]
        self.assertEqual(recommendation["planner_source"], "deterministic")
        self.assertIn("智能安排暂时繁忙", recommendation["planner_warning"])
        self.assertFalse(arranged["idempotent_replay"])
        self.assertTrue(replayed["idempotent_replay"])
        self.assertEqual(planner.call_count, 1)
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])

    def test_mixed_scene_segment_is_disclosed_as_one_scene_conflict(self):
        arrangement = server.build_material_arrangement(
            plan_hash="mixed-plan",
            execution_segments=[{
                "index": 1,
                "start_seconds": 0,
                "end_seconds": 13,
                "duration_seconds": 13,
            }],
            visual_beats=[
                {
                    "id": "care",
                    "start": 0,
                    "end": 4,
                    "title": "护理床细节",
                    "visual": "护理床和服务过程",
                    "action": "展示操作床位",
                    "reference_roles": ["store_scene"],
                },
                {
                    "id": "entrance",
                    "start": 4,
                    "end": 13,
                    "title": "门店入口收尾",
                    "visual": "回到门头入口",
                    "action": "自然邀请到店",
                    "reference_roles": ["store_scene"],
                },
            ],
            dialogue_segments=[],
            person_required=False,
            voice_required=False,
            scene_required=True,
            person_options=[],
            voice_options=[],
            scene_options=[
                {"asset": self.room, "disabled": False},
                {"asset": self.storefront, "disabled": False},
            ],
        )
        segment = arrangement["segments"][0]
        self.assertEqual(
            segment["scene_assignment"]["compatibility"],
            "mixed_scene_conflict",
        )
        self.assertEqual(
            segment["conflicts"][0]["code"],
            "mixed_scene_in_one_generation_segment",
        )
        self.assertIn("只能使用一张主场景图", segment[
            "scene_assignment"
        ]["warning"])
        self.assertIn(
            "storefront",
            segment["scene_assignment"]["allowed_scene_roles"],
        )
        self.assertIn(
            "service_room",
            segment["scene_assignment"]["allowed_scene_roles"],
        )

    def test_arrangement_does_not_require_scene_when_script_has_no_scene_slot(self):
        arrangement = server.build_material_arrangement(
            plan_hash="no-scene-plan",
            execution_segments=[{
                "index": 1,
                "start_seconds": 0,
                "end_seconds": 10,
                "duration_seconds": 10,
            }],
            visual_beats=[],
            dialogue_segments=[],
            person_required=False,
            voice_required=False,
            scene_required=False,
            person_options=[],
            voice_options=[],
            scene_options=[],
        )
        scene = arrangement["segments"][0]["scene_assignment"]
        self.assertFalse(scene["required"])
        self.assertIsNone(scene["recommended_asset_id"])
        self.assertEqual(scene["candidate_asset_ids"], [])

    def test_segment_scene_assignments_freeze_every_scene_and_allow_reuse(self):
        _, confirmed = self._create_and_confirm_script("segments_001")
        second_scene = self._scene("服务过程", "service_process")
        segment_count = len(confirmed["execution_plan"]["segments"])
        self.assertGreaterEqual(segment_count, 2)
        assignments = [
            {
                "segment_index": index,
                "use_scene_reference": True,
                "scene_asset_id": (
                    self.room["id"] if index % 2 else second_scene["id"]
                ),
            }
            for index in range(1, segment_count + 1)
        ]
        quoted = self._quote(
            confirmed,
            "segments_001",
            segment_assignments=assignments,
        )
        self.assertEqual(
            quoted["selection"]["segment_scene_assignments"], assignments
        )
        self.assertEqual(
            quoted["quote"]["segment_assignments_hash"],
            quoted["selection"]["segment_assignments_hash"],
        )
        self._final_confirm(confirmed, quoted, "segments_001")
        run = server.DB["creation_runs"][0]
        self.assertEqual(
            run["material_selection_snapshot"]["shot_scene_assignments"],
            [
                {
                    "shot_order": row["segment_index"],
                    "use_scene_reference": True,
                    "scene_asset_id": row["scene_asset_id"],
                }
                for row in assignments
            ],
        )
        frozen = run["group_buy_material_snapshot"]
        self.assertEqual(frozen["schema_version"], 2)
        self.assertEqual(frozen["segment_scene_assignments"], assignments)
        selected_ids = {
            item["id"]
            for item in server.DB["group_buy_director_plans"][0][
                "production_preparation"
            ]["selection_snapshot"]["selected_assets"]
        }
        self.assertTrue(
            {self.room["id"], second_scene["id"]} <= selected_ids
        )

    def test_explicit_no_scene_reference_is_frozen_without_early_task(self):
        _, confirmed = self._create_and_confirm_script("segment_none_001")
        segment_count = len(confirmed["execution_plan"]["segments"])
        self.assertGreaterEqual(segment_count, 2)
        assignments = [
            {
                "segment_index": index,
                "use_scene_reference": index != 2,
                "scene_asset_id": self.room["id"] if index != 2 else None,
            }
            for index in range(1, segment_count + 1)
        ]
        balance_before = int(self.user["coin_balance"])

        quoted = self._quote(
            confirmed,
            "segment_none_001",
            segment_assignments=assignments,
        )

        self.assertEqual(
            quoted["selection"]["segment_scene_assignments"], assignments
        )
        self.assertFalse(
            quoted["material_arrangement"]["segments"][1][
                "scene_assignment"
            ]["use_scene_reference"]
        )
        self.assertIsNone(
            quoted["material_arrangement"]["segments"][1][
                "scene_assignment"
            ]["selected_asset_id"]
        )
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])
        self.assertEqual(int(self.user["coin_balance"]), balance_before)

        first = self._final_confirm(
            confirmed, quoted, "segment_none_001"
        )
        replay = self._final_confirm(
            confirmed, quoted, "segment_none_001"
        )
        self.assertFalse(first["idempotent_replay"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(len(server.DB["creation_runs"]), 1)
        run = server.DB["creation_runs"][0]
        self.assertEqual(
            run["group_buy_material_snapshot"][
                "segment_scene_assignments"
            ],
            assignments,
        )
        self.assertEqual(
            run["material_selection_snapshot"][
                "shot_scene_assignments"
            ][1],
            {
                "shot_order": 2,
                "use_scene_reference": False,
                "scene_asset_id": None,
            },
        )
        self.assertEqual(server.DB["jobs"], [])
        self.assertEqual(int(self.user["coin_balance"]), balance_before)

    def test_all_no_scene_drops_stale_legacy_binding_and_global_scene(self):
        _, confirmed = self._create_and_confirm_script("all_none_001")
        raw_assignments = [
            {
                "segment_index": index,
                "scene_asset_id": None,
            }
            for index, _segment in enumerate(
                confirmed["execution_plan"]["segments"], 1
            )
        ]
        assignments = [
            {
                "segment_index": index,
                "use_scene_reference": False,
                "scene_asset_id": None,
            }
            for index, _segment in enumerate(
                confirmed["execution_plan"]["segments"], 1
            )
        ]
        quoted = self._quote(
            confirmed,
            "all_none_001",
            segment_assignments=raw_assignments,
        )
        self.assertEqual(
            quoted["selection"]["segment_scene_assignments"], assignments
        )
        self.assertNotIn(
            "store_scene",
            {
                row["requirement_id"]
                for row in quoted["selection"]["bindings"]
            },
        )

        self._final_confirm(confirmed, quoted, "all_none_001")
        run = server.DB["creation_runs"][0]
        self.assertIsNone(run["scene_asset_id"])
        self.assertIsNone(
            run["material_selection_snapshot"]["scene_asset_id"]
        )
        self.assertNotIn(
            "scene",
            {
                row["kind"]
                for row in run["asset_bindings_snapshot"]["bindings"]
            },
        )

    def test_missing_segment_is_not_treated_as_explicit_no_scene(self):
        _, confirmed = self._create_and_confirm_script("missing_none_001")
        segment_count = len(confirmed["execution_plan"]["segments"])
        assignments = [
            {
                "segment_index": index,
                "use_scene_reference": False,
                "scene_asset_id": None,
            }
            for index in range(1, segment_count)
        ]

        with self.assertRaises(server.CreationRunStageError) as raised:
            self._quote(
                confirmed,
                "missing_none_001",
                segment_assignments=assignments,
            )

        self.assertEqual(
            raised.exception.code, "segment_scene_assignments_incomplete"
        )
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])

    def test_no_scene_flag_cannot_hide_a_positive_scene_id(self):
        _, confirmed = self._create_and_confirm_script("none_conflict_001")
        assignments = [
            {
                "segment_index": index,
                "use_scene_reference": False,
                "scene_asset_id": self.room["id"],
            }
            for index, _segment in enumerate(
                confirmed["execution_plan"]["segments"], 1
            )
        ]

        with self.assertRaises(server.CreationRunStageError) as raised:
            self._quote(
                confirmed,
                "none_conflict_001",
                segment_assignments=assignments,
            )

        self.assertEqual(
            raised.exception.code, "segment_scene_assignments_invalid"
        )
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])

    def test_non_primary_segment_scene_change_invalidates_quote(self):
        _, confirmed = self._create_and_confirm_script("segments_stale_001")
        second_scene = self._scene("第二护理室", "service_room")
        segment_count = len(confirmed["execution_plan"]["segments"])
        assignments = [
            {
                "segment_index": index,
                "scene_asset_id": (
                    self.room["id"] if index == 1 else second_scene["id"]
                ),
            }
            for index in range(1, segment_count + 1)
        ]
        quoted = self._quote(
            confirmed,
            "segments_stale_001",
            segment_assignments=assignments,
        )
        second_scene["url"] = "/data/uploads/changed-after-quote.png"
        with self.assertRaises(server.CreationRunStageError) as raised:
            self._final_confirm(
                confirmed, quoted, "segments_stale_001"
            )
        self.assertEqual(
            raised.exception.code, "material_quote_assets_stale"
        )
        self.assertEqual(server.DB["creation_runs"], [])

    def test_all_compatible_people_are_visible(self):
        _, confirmed = self._create_and_confirm_script("people_001")
        requirements = confirmed["production_preparation"][
            "material_requirements"
        ]["requirements"]
        person = next(
            item for item in requirements
            if "person" in item["allowed_asset_kinds"]
        )
        enabled_ids = {
            item["asset"]["id"]
            for item in person["candidates"] if not item["disabled"]
        }
        self.assertTrue({item["id"] for item in self.people} <= enabled_ids)

    def test_explicit_no_person_script_makes_person_optional(self):
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "build_group_buy_cocreate_generator",
                return_value=server.deterministic_cocreate_generator,
            ),
        ):
            created = self.handler.api_post(
                "/api/group-buy/co-creation-sessions",
                {
                    "store_id": self.store["id"],
                    "offer_id": self.offer["id"],
                    "expected_offer_version": 1,
                    "request_id": "unified_no_person_session_001",
                    "initial_message": "不要人物出镜，只用场景和画外音",
                },
            )
        current = created["current_revision"]
        draft = copy.deepcopy(current["draft"])
        draft["asset_requirements"] = {
            "required_asset_roles": ["voice", "store_scene"],
            "person_required": False,
            "voice_required": True,
        }
        for beat in draft["visual_beats"]:
            beat["reference_roles"] = ["store_scene"]
        with patch.object(server, "save_db", lambda db: None):
            saved = self.handler.api_put(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{created['session']['id']}/draft"
                ),
                {
                    "request_id": "unified_no_person_save_001",
                    "base_revision": current["revision"],
                    "session_version": created["session"]["session_version"],
                    "draft": draft,
                },
            )
        latest = saved["current_revision"]
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server, "build_group_buy_director_planner",
                return_value=None,
            ),
        ):
            confirmed = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{created['session']['id']}/confirm-script"
                ),
                {
                    "request_id": "unified_no_person_confirm_001",
                    "revision": latest["revision"],
                    "draft_hash": latest["draft_hash"],
                    "session_version": saved["session"]["session_version"],
                },
            )
        requirements = confirmed["production_preparation"][
            "material_requirements"
        ]["requirements"]
        self.assertFalse(any(
            "person" in item["allowed_asset_kinds"]
            for item in requirements
        ))
        director = confirmed["director_plan"]
        execution = confirmed["execution_plan"]
        with patch.object(server, "save_db", lambda db: None):
            quoted = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{created['session']['id']}/production/quote"
                ),
                {
                    "request_id": "unified_no_person_quote_001",
                    "plan_id": director["id"],
                    "expected_version": director["version"],
                    "expected_plan_hash": execution["plan_hash"],
                    "material_selection": {
                        "voice_asset_id": self.voice["id"],
                        "bindings": [{
                            "requirement_id": "store_scene",
                            "asset_id": self.room["id"],
                        }],
                    },
                },
            )
        final = self._final_confirm(
            confirmed, quoted, "no_person_001"
        )
        self.assertEqual(final["session"]["state"], "handed_off")
        self.assertIsNone(server.DB["creation_runs"][0]["person_asset_id"])

    def test_quote_rejects_foreign_and_unauthorized_but_warns_scene_role(self):
        _, confirmed = self._create_and_confirm_script("invalid_001")
        other_store = {
            **self.store,
            "id": server.next_id(server.DB["stores"]),
            "name": "其他门店",
        }
        server.DB["stores"].append(other_store)
        foreign = self._scene(
            "其他门店护理室", "service_room", store_id=other_store["id"]
        )
        with self.assertRaises(server.CreationRunStageError) as foreign_error:
            self._quote(confirmed, "invalid_foreign_001", scene=foreign)
        self.assertEqual(foreign_error.exception.code, "material_asset_not_owned")

        scene_quote = self._quote(
            confirmed, "invalid_scene_001", scene=self.storefront
        )
        self.assertEqual(scene_quote["status"], "quoted")
        self.assertTrue(any(
            item.get("code") == "scene_role_mismatch"
            for item in (
                scene_quote.get("selection") or {}
            ).get("compatibility_warnings") or []
        ))
        self.assertEqual(server.DB["creation_runs"], [])

        unauthorized = self._person(9, consent_checked=False)
        with self.assertRaises(server.CreationRunStageError) as person_error:
            self._quote(
                confirmed, "invalid_person_001", person=unauthorized
            )
        self.assertEqual(person_error.exception.code, "person_consent_required")
        self.assertEqual(server.DB["creation_runs"], [])

    def test_unusable_scene_is_disabled_and_cannot_bypass_quote(self):
        unusable = self._scene("本地文件已丢失", "service_room")
        unusable.pop("volcengine_asset_id", None)
        unusable["url"] = "/data/uploads/definitely-missing-scene.png"
        _, confirmed = self._create_and_confirm_script(
            "unusable_scene_001"
        )
        scene_requirement = next(
            item
            for item in confirmed["production_preparation"][
                "material_requirements"
            ]["requirements"]
            if "scene" in item["allowed_asset_kinds"]
        )
        option = next(
            item for item in scene_requirement["candidates"]
            if item["asset"]["id"] == unusable["id"]
        )
        self.assertTrue(option["disabled"])
        self.assertEqual(
            option["error_code"], "material_asset_unavailable"
        )
        balance_before = self.user["coin_balance"]
        transactions_before = copy.deepcopy(
            server.DB.get("coin_transactions", [])
        )
        with self.assertRaises(server.CreationRunStageError) as raised:
            self._quote(
                confirmed, "unusable_scene_001", scene=unusable
            )
        self.assertEqual(
            raised.exception.code, "material_asset_unavailable"
        )
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])
        self.assertEqual(self.user["coin_balance"], balance_before)
        self.assertEqual(
            server.DB.get("coin_transactions", []), transactions_before
        )

    def test_quote_rejects_conflicting_person_id_and_binding(self):
        _, confirmed = self._create_and_confirm_script("person_conflict_001")
        director = confirmed["director_plan"]
        execution = confirmed["execution_plan"]
        with self.assertRaises(server.CreationRunStageError) as raised:
            with patch.object(server, "save_db", lambda db: None):
                self.handler.api_post(
                    (
                        "/api/group-buy/co-creation-sessions/"
                        f"{confirmed['session']['id']}/production/quote"
                    ),
                    {
                        "request_id": "unified_person_conflict_001",
                        "plan_id": director["id"],
                        "expected_version": director["version"],
                        "expected_plan_hash": execution["plan_hash"],
                        "material_selection": {
                            "person_asset_id": self.people[0]["id"],
                            "voice_asset_id": self.voice["id"],
                            "bindings": [
                                {
                                    "requirement_id": "brand_person",
                                    "asset_id": self.people[1]["id"],
                                },
                                {
                                    "requirement_id": "store_scene",
                                    "asset_id": self.room["id"],
                                },
                            ],
                        },
                    },
                )
        self.assertEqual(raised.exception.code, "person_binding_conflict")
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])

    def test_final_confirm_checks_balance_before_creating_run(self):
        _, confirmed = self._create_and_confirm_script("low_balance_001")
        quoted = self._quote(confirmed, "low_balance_001")
        required_cost = int(quoted["quote"]["estimated_coin_cost"])
        self.user["coin_balance"] = max(0, required_cost - 1)
        balance_before = self.user["coin_balance"]
        transactions_before = copy.deepcopy(
            server.DB.get("coin_transactions", [])
        )

        with self.assertRaises(server.CreationRunStageError) as raised:
            self._final_confirm(confirmed, quoted, "low_balance_001")
        self.assertEqual(raised.exception.code, "insufficient_balance")
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])
        self.assertEqual(server.DB["ad_ideas"], [])
        self.assertEqual(
            server.DB["group_buy_director_plans"][0]["status"], "draft"
        )
        self.assertEqual(self.user["coin_balance"], balance_before)
        self.assertEqual(
            server.DB.get("coin_transactions", []), transactions_before
        )

    def test_quote_is_invalidated_when_asset_or_plan_changes(self):
        _, confirmed = self._create_and_confirm_script("stale_001")
        quoted = self._quote(confirmed, "stale_asset_001")
        self.room["name"] = "报价后改名"
        with self.assertRaises(server.CreationRunStageError) as asset_error:
            self._final_confirm(confirmed, quoted, "stale_asset_001")
        self.assertEqual(
            asset_error.exception.code, "material_quote_assets_stale"
        )
        self.assertEqual(server.DB["creation_runs"], [])

        self.room["name"] = "护理室"
        quoted = self._quote(confirmed, "stale_plan_001")
        director = confirmed["director_plan"]
        execution = confirmed["execution_plan"]
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server, "build_group_buy_director_planner", return_value=None,
            ),
        ):
            replanned = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/director-plan/replan"
                ),
                {
                    "request_id": "unified_replan_stale_001",
                    "plan_id": director["id"],
                    "expected_version": director["version"],
                    "expected_plan_hash": execution["plan_hash"],
                    "instruction": "在完整句子处切段",
                },
            )
        with self.assertRaises(server.CreationRunStageError) as plan_error:
            with patch.object(server, "save_db", lambda db: None):
                self.handler.api_post(
                    (
                        "/api/group-buy/co-creation-sessions/"
                        f"{confirmed['session']['id']}/director-plan/confirm"
                    ),
                    {
                        "request_id": "unified_final_stale_plan_001",
                        "plan_id": director["id"],
                        "expected_version": replanned["director_plan"]["version"],
                        "expected_plan_hash": replanned["execution_plan"]["plan_hash"],
                        "max_video_coin_cost": replanned["execution_plan"][
                            "estimated_coin_cost"
                        ],
                        "quote_hash": quoted["quote"]["quote_hash"],
                    },
                )
        self.assertEqual(plan_error.exception.code, "material_quote_plan_stale")

    def test_quote_is_invalidated_when_cost_or_script_version_changes(self):
        _, confirmed = self._create_and_confirm_script("stale_core_001")
        quoted = self._quote(confirmed, "stale_core_001")
        director = confirmed["director_plan"]
        execution = confirmed["execution_plan"]
        record = next(
            item for item in server.DB["group_buy_director_plans"]
            if item["id"] == director["id"]
        )

        original_cost = int(record["execution_plan"]["estimated_coin_cost"])
        record["execution_plan"]["estimated_coin_cost"] = original_cost + 1
        with self.assertRaises(server.CreationRunStageError) as cost_error:
            with patch.object(server, "save_db", lambda db: None):
                self.handler.api_post(
                    (
                        "/api/group-buy/co-creation-sessions/"
                        f"{confirmed['session']['id']}/director-plan/confirm"
                    ),
                    {
                        "request_id": "unified_final_stale_cost_001",
                        "plan_id": director["id"],
                        "expected_version": director["version"],
                        "expected_plan_hash": execution["plan_hash"],
                        "max_video_coin_cost": original_cost + 1,
                        "quote_hash": quoted["quote"]["quote_hash"],
                    },
                )
        self.assertEqual(
            cost_error.exception.code, "material_quote_cost_stale"
        )
        self.assertEqual(server.DB["creation_runs"], [])

        record["execution_plan"]["estimated_coin_cost"] = original_cost
        record["script_hash"] = "script-version-changed-after-quote"
        with self.assertRaises(server.CreationRunStageError) as script_error:
            with patch.object(server, "save_db", lambda db: None):
                self.handler.api_post(
                    (
                        "/api/group-buy/co-creation-sessions/"
                        f"{confirmed['session']['id']}/director-plan/confirm"
                    ),
                    {
                        "request_id": "unified_final_stale_script_001",
                        "plan_id": director["id"],
                        "expected_version": director["version"],
                        "expected_plan_hash": execution["plan_hash"],
                        "max_video_coin_cost": original_cost,
                        "quote_hash": quoted["quote"]["quote_hash"],
                    },
                )
        self.assertEqual(
            script_error.exception.code, "material_quote_script_stale"
        )
        self.assertEqual(server.DB["creation_runs"], [])

    def test_reopen_preserves_compatible_selection_but_requires_new_quote(self):
        created, confirmed = self._create_and_confirm_script("reopen_001")
        assignments = [
            {
                "segment_index": index,
                "use_scene_reference": index != 2,
                "scene_asset_id": self.room["id"] if index != 2 else None,
            }
            for index, _segment in enumerate(
                confirmed["execution_plan"]["segments"], 1
            )
        ]
        quoted = self._quote(
            confirmed,
            "reopen_001",
            segment_assignments=assignments,
        )
        with patch.object(server, "save_db", lambda db: None):
            reopened = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/production/reopen"
                ),
                {
                    "request_id": "unified_reopen_001",
                    "session_version": confirmed["session"]["session_version"],
                },
            )
        self.assertEqual(reopened["session"]["state"], "active")
        self.assertIsNotNone(reopened["retained_material_selection"])
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["group_buy_director_plans"][0]["status"], "superseded")

        current = reopened["current_revision"]
        draft = copy.deepcopy(current["draft"])
        draft["title"] = "返回后修改的脚本"
        with patch.object(server, "save_db", lambda db: None):
            saved = self.handler.api_put(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/draft"
                ),
                {
                    "request_id": "unified_reopen_save_001",
                    "base_revision": current["revision"],
                    "session_version": reopened["session"]["session_version"],
                    "draft": draft,
                },
            )
        latest = saved["current_revision"]
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server, "build_group_buy_director_planner", return_value=None,
            ),
        ):
            confirmed_again = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/confirm-script"
                ),
                {
                    "request_id": "unified_reopen_confirm_002",
                    "revision": latest["revision"],
                    "draft_hash": latest["draft_hash"],
                    "session_version": saved["session"]["session_version"],
                },
            )
        self.assertEqual(
            confirmed_again["production_preparation"]["status"],
            "awaiting_quote",
        )
        self.assertIsNotNone(
            confirmed_again["production_preparation"]["selection"]
        )
        self.assertEqual(
            len(
                confirmed_again["production_preparation"]["selection"][
                    "segment_scene_assignments"
                ]
            ),
            len(confirmed_again["execution_plan"]["segments"]),
        )
        self.assertEqual(
            confirmed_again["production_preparation"]["selection"][
                "segment_scene_assignments"
            ][1],
            {
                "segment_index": 2,
                "use_scene_reference": False,
                "scene_asset_id": None,
            },
        )
        self.assertIsNone(
            confirmed_again["production_preparation"]["quote"]
        )
        self.assertNotEqual(
            quoted["plan_id"], confirmed_again["director_plan"]["id"]
        )

    def test_reopen_without_edit_creates_fresh_director_confirmation_epoch(self):
        _, confirmed = self._create_and_confirm_script("reopen_same_001")
        quoted = self._quote(confirmed, "reopen_same_001")
        first_plan_id = confirmed["director_plan"]["id"]
        balance_before = int(self.user["coin_balance"])
        transactions_before = copy.deepcopy(
            server.DB.get("coin_transactions", [])
        )
        with patch.object(server, "save_db", lambda db: None):
            reopened = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/production/reopen"
                ),
                {
                    "request_id": "unified_reopen_same_001",
                    "session_version": confirmed["session"][
                        "session_version"
                    ],
                },
            )
        current = reopened["current_revision"]
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server, "build_group_buy_director_planner",
                return_value=None,
            ),
        ):
            confirmed_again = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/confirm-script"
                ),
                {
                    "request_id": "unified_reconfirm_same_002",
                    "revision": current["revision"],
                    "draft_hash": current["draft_hash"],
                    "session_version": reopened["session"][
                        "session_version"
                    ],
                },
            )

        second_plan = confirmed_again["director_plan"]
        self.assertNotEqual(second_plan["id"], first_plan_id)
        self.assertEqual(second_plan["status"], "draft")
        self.assertEqual(second_plan["confirmation_epoch"], 2)
        self.assertEqual(
            confirmed_again["production_preparation"]["status"],
            "awaiting_quote",
        )
        self.assertIsNone(
            confirmed_again["production_preparation"]["quote"]
        )
        self.assertNotEqual(
            quoted["plan_id"],
            confirmed_again["production_preparation"]["plan_id"],
        )
        plans = server.DB["group_buy_director_plans"]
        self.assertEqual(plans[0]["status"], "superseded")
        self.assertEqual(plans[-1]["status"], "draft")
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])
        self.assertEqual(self.user["coin_balance"], balance_before)
        self.assertEqual(
            server.DB.get("coin_transactions", []), transactions_before
        )

    def test_reopen_keeps_each_compatible_selection_independently(self):
        _, confirmed = self._create_and_confirm_script("reopen_partial_001")
        self._quote(confirmed, "reopen_partial_001")
        self.voice["status"] = "deleted"
        with patch.object(server, "save_db", lambda db: None):
            reopened = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/production/reopen"
                ),
                {
                    "request_id": "unified_reopen_partial_001",
                    "session_version": confirmed["session"][
                        "session_version"
                    ],
                },
            )
        retained = reopened["retained_material_selection"]
        self.assertEqual(
            retained["person_asset_id"], self.people[0]["id"]
        )
        self.assertIsNone(retained["voice_asset_id"])
        self.assertEqual(
            {
                item["requirement_id"]: item["asset_id"]
                for item in retained["bindings"]
            },
            {
                "brand_person": self.people[0]["id"],
                "store_scene": self.room["id"],
            },
        )
        reason = reopened["selection_reset_reason"]
        self.assertEqual(
            reason["error_code"], "material_selection_partially_reset"
        )
        self.assertEqual(
            reason["cleared_items"][0]["field"], "voice_asset_id"
        )

        current = reopened["current_revision"]
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server, "build_group_buy_director_planner",
                return_value=None,
            ),
        ):
            confirmed_again = self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/confirm-script"
                ),
                {
                    "request_id": "unified_reconfirm_partial_002",
                    "revision": current["revision"],
                    "draft_hash": current["draft_hash"],
                    "session_version": reopened["session"][
                        "session_version"
                    ],
                },
            )
        preparation = confirmed_again["production_preparation"]
        self.assertEqual(preparation["status"], "awaiting_materials")
        self.assertEqual(
            preparation["selection"]["person_asset_id"],
            self.people[0]["id"],
        )
        self.assertIsNone(preparation["selection"]["voice_asset_id"])
        self.assertIsNone(preparation["quote"])
        self.assertEqual(
            confirmed_again["session"]["selection_reset_reason"][
                "error_code"
            ],
            "material_selection_partially_reset",
        )
        self.assertEqual(server.DB["creation_runs"], [])
        self.assertEqual(server.DB["jobs"], [])

    def test_existing_confirm_endpoint_requires_quote_without_creating_run(self):
        _, confirmed = self._create_and_confirm_script("legacy_001")
        director = confirmed["director_plan"]
        execution = confirmed["execution_plan"]
        with self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post(
                (
                    "/api/group-buy/co-creation-sessions/"
                    f"{confirmed['session']['id']}/director-plan/confirm"
                ),
                {
                    "request_id": "unified_legacy_final_001",
                    "plan_id": director["id"],
                    "expected_version": director["version"],
                    "expected_plan_hash": execution["plan_hash"],
                    "max_video_coin_cost": execution["estimated_coin_cost"],
                },
            )
        self.assertEqual(raised.exception.code, "material_selection_required")
        self.assertEqual(server.DB["creation_runs"], [])

    def test_voice_choice_changes_only_selection_not_script_plan_or_cost(self):
        _, confirmed = self._create_and_confirm_script("voice_001")
        second_voice = self._voice("第二个声音")
        first = self._quote(confirmed, "voice_first_001", voice=self.voice)
        second = self._quote(
            confirmed, "voice_second_001", voice=second_voice
        )
        self.assertEqual(first["script_hash"], second["script_hash"])
        self.assertEqual(first["plan_hash"], second["plan_hash"])
        self.assertEqual(
            first["quote"]["estimated_coin_cost"],
            second["quote"]["estimated_coin_cost"],
        )
        self.assertNotEqual(
            first["quote"]["selection_hash"],
            second["quote"]["selection_hash"],
        )


if __name__ == "__main__":
    unittest.main()
