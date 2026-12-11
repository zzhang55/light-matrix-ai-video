import unittest
from unittest.mock import patch

from tests._server_test_runtime import reset_server_state, server


class FakeVoiceStorage:
    provider = "tos"


class GroupBuyWorkspaceApiTests(unittest.TestCase):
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
            "city": "武汉",
            "industry": "按摩推拿",
            "main_project": "肩颈推拿",
            "description": "光谷附近的按摩推拿门店",
        })
        self.offer = {
            "id": server.next_id(server.DB["store_offers"]),
            "store_id": self.store["id"],
            "name": "60 分钟肩颈推拿",
            "source_text": "60 分钟肩颈推拿，团购价 99 元，需提前预约",
            "deal_price": "99元",
            "service_duration": "60分钟",
            "service_items": ["肩颈推拿"],
            "platforms": ["douyin", "meituan"],
            "version": 1,
            "status": "active",
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["store_offers"].append(self.offer)
        self.handler = server._InternalWorkflowHandler(self.user)

    def add_quick_template_materials(self):
        person_id = server.next_id(server.DB["assets"])
        verification_id = server.next_id(server.DB["portrait_verifications"])
        person = {
            "id": person_id,
            "store_id": self.store["id"],
            "kind": "person",
            "name": "店长本人",
            "url": "/data/uploads/manager.png",
            "description": "店长本人正面照",
            "consent_checked": True,
            "volcengine_asset_id": "asset-manager-test-0001",
            "verified_bound_at": server.now(),
            "verification_request_id": verification_id,
            "status": "normal",
            "created_at": server.now(),
        }
        room = {
            "id": person_id + 1,
            "store_id": self.store["id"],
            "kind": "scene",
            "name": "护理室",
            "url": "/data/uploads/room.png",
            "description": "门店护理室实拍",
            "scene_role": "service_room",
            "status": "normal",
            "created_at": server.now(),
        }
        storefront = {
            "id": person_id + 2,
            "store_id": self.store["id"],
            "kind": "scene",
            "name": "门头",
            "url": "/data/uploads/storefront.png",
            "description": "门店外观",
            "scene_role": "storefront",
            "status": "normal",
            "created_at": server.now(),
        }
        voice = {
            "id": 1,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "name": "店长参考声音",
            "purpose": "voice_style",
            "mime_type": "audio/wav",
            "extension": "wav",
            "size_bytes": 128,
            "fingerprint": "voice-fingerprint",
            "consent_confirmed": True,
            "storage_status": "ready",
            "storage_key": "stores/voice/manager.wav",
            "status": "active",
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["assets"].extend([person, room, storefront])
        server.DB["portrait_verifications"].append({
            "id": verification_id,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "person_asset_id": person_id,
            "status": "completed",
            "created_at": server.now(),
            "updated_at": server.now(),
        })
        server.DB["voice_assets"].append(voice)
        return person, room, storefront, voice

    def add_platform_quick_template_materials(self):
        _, room, storefront, voice = self.add_quick_template_materials()
        server.ensure_platform_assets_for_store(server.DB, self.store)
        person = next(
            item for item in server.DB["assets"]
            if item.get("store_id") == self.store["id"]
            and item.get("kind") == "person"
            and item.get("is_platform_asset") is True
        )
        return person, room, storefront, voice

    def quick_template_body(self, person, room, voice, **overrides):
        body = {
            "request_id": "group_buy_quick_001",
            "source_type": "group_buy_workspace",
            "group_buy_mode": "massage_template",
            "group_buy_store_id": self.store["id"],
            "group_buy_offer_version": self.offer["version"],
            "offer_id": self.offer["id"],
            "mode": "scripts_first",
            "platform": "douyin",
            "content_mode": "boss_talk",
            "raw_instruction": "使用按摩推拿自动模板",
            "voice_asset_id": voice["id"],
            "person_asset_id": person["id"],
            "service_room_asset_id": room["id"],
            "presenter_mode": (
                "platform" if person.get("is_platform_asset") else "own"
            ),
            "target_duration": 15,
            "max_script_coin_cost": 0,
            "max_video_coin_cost": 0,
        }
        body.update(overrides)
        return body

    def test_organize_existing_context_is_read_only(self):
        stores_before = len(server.DB["stores"])
        offers_before = len(server.DB["store_offers"])
        result = self.handler.api_post("/api/group-buy/organize", {
            "store_input": {"id": self.store["id"]},
            "offer_input": {"id": self.offer["id"]},
        })

        recognition = result["recognition"]
        self.assertEqual(recognition["store"]["resolution"], "existing")
        self.assertEqual(recognition["offer"]["resolution"], "existing")
        self.assertTrue(recognition["requires_confirmation"])
        self.assertEqual(len(server.DB["stores"]), stores_before)
        self.assertEqual(len(server.DB["store_offers"]), offers_before)

    def test_organize_uses_evidence_backed_ai_overlay_when_configured(self):
        with (
            patch.object(
                server,
                "text_llm_config",
                return_value={"api_key": "configured-for-test"},
            ),
            patch.object(
                server,
                "organize_group_buy_inputs_with_ai",
                return_value={
                    "store": {"name": "杭州舒心推拿馆", "city": "杭州"},
                    "offer": {
                        "name": "60分钟肩颈推拿",
                        "deal_price": "99元",
                        "service_duration": "60分钟",
                        "source_text": "60 分钟肩颈推拿，团购价 99 元",
                    },
                },
            ) as organizer,
        ):
            result = self.handler.api_post("/api/group-buy/organize", {
                "store_input": "杭州舒心推拿馆，在杭州",
                "offer_input": "60 分钟肩颈推拿，团购价 99 元",
            })

        organizer.assert_called_once()
        recognition = result["recognition"]
        self.assertEqual(recognition["organization_source"], "injected_organizer")
        self.assertEqual(
            recognition["offer"]["proposal"]["deal_price"],
            "99元",
        )

    def test_organize_falls_back_to_safe_parser_when_ai_is_unavailable(self):
        with (
            patch.object(
                server,
                "text_llm_config",
                return_value={"api_key": "configured-for-test"},
            ),
            patch.object(
                server,
                "organize_group_buy_inputs_with_ai",
                side_effect=RuntimeError("provider unavailable"),
            ),
        ):
            result = self.handler.api_post("/api/group-buy/organize", {
                "store_input": "杭州舒心推拿馆，在杭州",
                "offer_input": "60 分钟肩颈推拿，团购价 99 元",
            })

        recognition = result["recognition"]
        self.assertEqual(recognition["organization_source"], "deterministic")
        self.assertIn("AI 暂未完成整理", recognition["organization_warning"])
        self.assertEqual(
            recognition["offer"]["proposal"]["deal_price"],
            "99元",
        )

    def test_new_store_and_offer_write_only_after_confirmation(self):
        organized = self.handler.api_post("/api/group-buy/organize", {
            "store_input": "杭州舒心推拿馆，在西湖区",
            "offer_input": "60 分钟肩颈推拿，团购价 99 元，需提前一天预约",
        })
        self.assertEqual(organized["recognition"]["store"]["resolution"], "proposal")
        self.assertEqual(organized["recognition"]["offer"]["resolution"], "proposal")
        self.assertFalse(any(
            item.get("name") == "杭州舒心推拿馆"
            for item in server.DB["stores"]
        ))

        with patch.object(server, "save_db", lambda db: None):
            confirmed = self.handler.api_post("/api/group-buy/confirm", {
                "recognition": organized["recognition"],
                "acknowledge_possible_duplicates": False,
            })

        self.assertEqual(confirmed["store"]["user_id"], self.user["id"])
        self.assertEqual(confirmed["offer"]["store_id"], confirmed["store"]["id"])
        self.assertEqual(self.user["active_store_id"], confirmed["store"]["id"])
        self.assertEqual(
            confirmed["preset_context"]["offer_id"],
            confirmed["offer"]["id"],
        )

    def test_empty_city_confirmation_plan_reuses_same_name_inside_lock(self):
        plan = {
            "schema_version": 1,
            "user_id": self.user["id"],
            "store": {
                "action": "create",
                "values": {
                    "name": "无城市舒心推拿馆",
                    "city": "",
                    "industry": "按摩推拿",
                    "main_project": "肩颈推拿",
                    "address": "",
                    "description": "",
                },
            },
            "offer": {
                "action": "create",
                "store_id_from": "store.id",
                "values": {
                    "name": "肩颈放松体验",
                    "source_text": "",
                    "service_items": ["肩颈推拿"],
                    "platforms": ["douyin"],
                },
            },
        }

        with patch.object(server, "save_db", lambda db: None):
            first = server.persist_group_buy_confirmation_plan(
                self.user,
                plan,
            )
            second = server.persist_group_buy_confirmation_plan(
                self.user,
                plan,
            )

        self.assertEqual(second["store"]["id"], first["store"]["id"])
        self.assertEqual(second["offer"]["id"], first["offer"]["id"])
        self.assertEqual(
            len([
                item for item in server.DB["stores"]
                if item.get("user_id") == self.user["id"]
                and item.get("name") == "无城市舒心推拿馆"
            ]),
            1,
        )

    def test_empty_city_confirmation_rejects_ambiguous_same_name_stores(self):
        duplicate_name = "同名推拿馆"
        next_store_id = server.next_id(server.DB["stores"])
        server.DB["stores"].extend([
            {
                "id": next_store_id,
                "user_id": self.user["id"],
                "name": duplicate_name,
                "city": "武汉",
            },
            {
                "id": next_store_id + 1,
                "user_id": self.user["id"],
                "name": duplicate_name,
                "city": "长沙",
            },
        ])
        plan = {
            "schema_version": 1,
            "user_id": self.user["id"],
            "store": {
                "action": "create",
                "values": {
                    "name": duplicate_name,
                    "city": "",
                    "industry": "按摩推拿",
                },
            },
            "offer": {
                "action": "create",
                "store_id_from": "store.id",
                "values": {
                    "name": "肩颈套餐",
                    "source_text": "",
                    "platforms": ["douyin"],
                },
            },
        }

        with self.assertRaises(server.GroupBuyWorkspaceError) as raised:
            server.persist_group_buy_confirmation_plan(self.user, plan)

        self.assertEqual(raised.exception.code, "ambiguous_store_match")
        self.assertEqual(
            len([
                item for item in server.DB["stores"]
                if item.get("user_id") == self.user["id"]
                and item.get("name") == duplicate_name
            ]),
            2,
        )

    def test_possible_duplicate_requires_explicit_acknowledgement(self):
        organized = self.handler.api_post("/api/group-buy/organize", {
            "store_input": {
                "name": "光谷舒缓馆二店",
                "city": "武汉",
            },
            "offer_input": {
                "name": "新客肩颈推拿",
                "source_text": "新客肩颈推拿 99 元",
            },
        })
        self.assertTrue(organized["recognition"]["warnings"])
        with self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post("/api/group-buy/confirm", {
                "recognition": organized["recognition"],
                "acknowledge_possible_duplicates": False,
            })
        self.assertEqual(
            raised.exception.code,
            "possible_duplicate_requires_confirmation",
        )

    def test_preset_rejects_storefront_and_accepts_verified_three_assets(self):
        person, room, storefront, voice = self.add_quick_template_materials()
        common = {
            "store_id": self.store["id"],
            "offer_id": self.offer["id"],
            "person_asset_id": person["id"],
            "voice_asset_id": voice["id"],
        }
        with (
            patch.object(
                server,
                "create_voice_asset_storage",
                return_value=FakeVoiceStorage(),
            ),
            self.assertRaises(server.CreationRunStageError) as raised,
        ):
            self.handler.api_post("/api/group-buy/preset/validate", {
                **common,
                "service_room_asset_id": storefront["id"],
            })
        self.assertEqual(
            raised.exception.code,
            "storefront_cannot_replace_service_room",
        )

        with patch.object(
            server,
            "create_voice_asset_storage",
            return_value=FakeVoiceStorage(),
        ):
            ready = self.handler.api_post("/api/group-buy/preset/validate", {
                **common,
                "service_room_asset_id": room["id"],
            })
        self.assertTrue(ready["ready"])
        bindings = ready["preset_context"]["template_preset"]["asset_bindings"]
        self.assertEqual({item["slot_id"] for item in bindings}, {
            "presenter_person", "service_room", "reference_voice",
        })

    def test_preset_accepts_same_store_platform_presenter(self):
        person, room, _, voice = self.add_platform_quick_template_materials()
        with patch.object(
            server,
            "create_voice_asset_storage",
            return_value=FakeVoiceStorage(),
        ):
            ready = self.handler.api_post("/api/group-buy/preset/validate", {
                "store_id": self.store["id"],
                "offer_id": self.offer["id"],
                "person_asset_id": person["id"],
                "service_room_asset_id": room["id"],
                "voice_asset_id": voice["id"],
            })

        self.assertTrue(ready["ready"])
        self.assertTrue(server.public_asset(person)["presenter_usable"])
        bindings = ready["preset_context"]["template_preset"][
            "asset_bindings"
        ]
        self.assertEqual(
            next(
                item["asset_id"] for item in bindings
                if item["slot_id"] == "presenter_person"
            ),
            person["id"],
        )

    def test_quick_material_preparation_rejects_positive_exterior_visuals_first(self):
        run = {
            "selected_script_snapshot": {
                "script_json": {
                    "visual_beats": [{
                        "visual": "店长从门头招牌走进护理室",
                    }],
                },
            },
        }
        asset_plan = {
            "requirements": [{
                "label": "护理室",
                "purpose": "护理室内完成口播",
            }],
        }

        with self.assertRaises(server.GroupBuyWorkspaceError) as raised:
            server.prepare_group_buy_quick_materials(
                run,
                self.user,
                asset_plan,
            )

        self.assertEqual(
            raised.exception.code,
            "massage_template_exterior_visual_forbidden",
        )

    def test_quick_template_creates_one_existing_creation_run_without_persona(self):
        person, room, _, voice = self.add_quick_template_materials()
        body = {
            "request_id": "group_buy_quick_001",
            "source_type": "group_buy_workspace",
            "group_buy_mode": "massage_template",
            "group_buy_store_id": self.store["id"],
            "group_buy_offer_version": self.offer["version"],
            "offer_id": self.offer["id"],
            "mode": "scripts_first",
            "platform": "douyin",
            "content_mode": "boss_talk",
            "raw_instruction": "使用按摩推拿自动模板",
            "voice_asset_id": voice["id"],
            "person_asset_id": person["id"],
            "service_room_asset_id": room["id"],
            "presenter_mode": "own",
            "target_duration": 15,
            "max_script_coin_cost": 0,
            "max_video_coin_cost": 0,
        }
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(
                server,
                "create_voice_asset_storage",
                return_value=FakeVoiceStorage(),
            ),
        ):
            created = self.handler.api_post("/api/creation-runs", body)

        run = next(
            item for item in server.DB["creation_runs"]
            if item["id"] == created["id"]
        )
        self.assertEqual(run["source_type"], "group_buy_workspace")
        self.assertEqual(run["group_buy_mode"], "massage_template")
        self.assertEqual(run["presenter_mode"], "own")
        self.assertEqual(
            run["locked_facts_snapshot"]["presenter"]["asset"]["id"],
            person["id"],
        )
        self.assertEqual(
            run["group_buy_preset_context"]["offer_id"],
            self.offer["id"],
        )
        self.assertEqual(len(server.DB["creation_runs"]), 1)

    def test_quick_template_locks_platform_presenter_without_merchant_profile(self):
        person, room, _, voice = self.add_platform_quick_template_materials()
        server.DB["presenter_profiles"].append({
            "id": server.next_id(server.DB["presenter_profiles"]),
            "store_id": self.store["id"],
            "default_person_asset_id": person["id"],
            "display_name": "不应复用的平台人设",
            "status": "active",
        })
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(
                server,
                "create_voice_asset_storage",
                return_value=FakeVoiceStorage(),
            ),
        ):
            created = self.handler.api_post(
                "/api/creation-runs",
                self.quick_template_body(
                    person,
                    room,
                    voice,
                    request_id="group_buy_platform_quick_001",
                ),
            )

        run = next(
            item for item in server.DB["creation_runs"]
            if item["id"] == created["id"]
        )
        presenter = run["locked_facts_snapshot"]["presenter"]
        self.assertEqual(run["presenter_mode"], "platform")
        self.assertEqual(run["person_asset_id"], person["id"])
        self.assertIsNone(run["presenter_profile_id"])
        self.assertEqual(presenter["mode"], "platform")
        self.assertIsNone(presenter["profile"])
        self.assertTrue(presenter["asset"]["is_platform_asset"])

        run["selected_script_snapshot"] = {
            "script_json": {
                "dialogue_segments": [{
                    "segment_id": "body",
                    "speaker_role": "店长",
                    "visibility": "on_screen",
                    "exact_text": "在护理室里讲清本次团购。",
                }],
                "visual_beats": [{
                    "visual": "人物在真实护理室内自然口播",
                }],
            },
        }
        asset_plan = {
            "generation_mode": "single_task",
            "requirements": [
                {
                    "requirement_id": "speaker",
                    "label": "出镜人物",
                    "purpose": "完成店长口播",
                    "allowed_asset_kinds": ["person"],
                    "count": 1,
                    "required": True,
                },
                {
                    "requirement_id": "service_room",
                    "label": "护理室",
                    "purpose": "承载真实门店环境",
                    "allowed_asset_kinds": ["scene"],
                    "count": 1,
                    "required": True,
                },
            ],
            "person": {"strategy": "brand_person"},
            "scene": {"strategy": "store_reference"},
        }
        with patch.object(
            server,
            "create_voice_asset_storage",
            return_value=FakeVoiceStorage(),
        ):
            bindings, selection, roles = (
                server.prepare_group_buy_quick_materials(
                    run,
                    self.user,
                    asset_plan,
                )
            )
        self.assertTrue(selection["confirmed"])
        self.assertEqual(
            {item["asset_id"] for item in bindings["bindings"]},
            {person["id"], room["id"]},
        )
        self.assertEqual(
            roles["roles"][0]["person_asset_id"],
            person["id"],
        )
        server.bind_creation_run_presenter(run, bindings)
        self.assertEqual(run["presenter_mode"], "platform")
        self.assertIsNone(run["presenter_profile_id"])
        self.assertEqual(
            run["locked_facts_snapshot"]["presenter"]["mode"],
            "platform",
        )
        self.assertIsNone(
            run["locked_facts_snapshot"]["presenter"]["profile"]
        )

    def test_quick_template_infers_platform_mode_when_omitted(self):
        person, room, _, voice = self.add_platform_quick_template_materials()
        body = self.quick_template_body(
            person,
            room,
            voice,
            request_id="group_buy_platform_inferred_001",
        )
        body.pop("presenter_mode")
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(
                server,
                "create_voice_asset_storage",
                return_value=FakeVoiceStorage(),
            ),
        ):
            created = self.handler.api_post("/api/creation-runs", body)

        run = next(
            item for item in server.DB["creation_runs"]
            if item["id"] == created["id"]
        )
        self.assertEqual(run["presenter_mode"], "platform")
        self.assertEqual(run["person_asset_id"], person["id"])

    def test_quick_template_rejects_mismatched_mode_cross_store_and_unbound_platform(self):
        person, room, _, voice = self.add_platform_quick_template_materials()
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(
                server,
                "create_voice_asset_storage",
                return_value=FakeVoiceStorage(),
            ),
            self.assertRaises(server.CreationRunStageError) as mismatched,
        ):
            self.handler.api_post(
                "/api/creation-runs",
                self.quick_template_body(
                    person,
                    room,
                    voice,
                    request_id="group_buy_platform_mode_mismatch_001",
                    presenter_mode="own",
                ),
            )
        self.assertEqual(mismatched.exception.status, 409)
        self.assertIn("人物类型", str(mismatched.exception))

        other_store = {
            **self.store,
            "id": server.next_id(server.DB["stores"]),
            "name": "同账号其他门店",
        }
        server.DB["stores"].append(other_store)
        server.ensure_platform_assets_for_store(server.DB, other_store)
        other_person = next(
            item for item in server.DB["assets"]
            if item.get("store_id") == other_store["id"]
            and item.get("is_platform_asset") is True
        )
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(
                server,
                "create_voice_asset_storage",
                return_value=FakeVoiceStorage(),
            ),
            self.assertRaises(server.CreationRunStageError) as crossed,
        ):
            self.handler.api_post(
                "/api/creation-runs",
                self.quick_template_body(
                    other_person,
                    room,
                    voice,
                    request_id="group_buy_platform_cross_store_001",
                ),
            )
        self.assertEqual(crossed.exception.status, 409)

        person["volcengine_asset_id"] = ""
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(
                server,
                "create_voice_asset_storage",
                return_value=FakeVoiceStorage(),
            ),
            self.assertRaises(server.CreationRunStageError) as unbound,
        ):
            self.handler.api_post(
                "/api/creation-runs",
                self.quick_template_body(
                    person,
                    room,
                    voice,
                    request_id="group_buy_platform_unbound_001",
                ),
            )
        self.assertEqual(unbound.exception.status, 409)
        self.assertIn("绑定", str(unbound.exception))

    def test_workspace_rejects_non_active_store_context(self):
        other_store = {
            **self.store,
            "id": server.next_id(server.DB["stores"]),
            "name": "同账号的另一家店",
        }
        server.DB["stores"].append(other_store)
        with self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post("/api/creation-runs", {
                "request_id": "group_buy_wrong_store_001",
                "source_type": "group_buy_workspace",
                "group_buy_mode": "ai_co_create",
                "group_buy_store_id": other_store["id"],
                "group_buy_offer_version": self.offer["version"],
                "offer_id": self.offer["id"],
                "mode": "scripts_first",
                "raw_instruction": "先写一版团购引流脚本",
                "max_script_coin_cost": 0,
                "max_video_coin_cost": 0,
            })
        self.assertEqual(raised.exception.status, 409)
        self.assertIn("当前门店已经变化", str(raised.exception))
        self.assertEqual(server.DB["creation_runs"], [])


if __name__ == "__main__":
    unittest.main()
