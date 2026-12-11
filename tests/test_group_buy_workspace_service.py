import copy
import unittest

from services.group_buy_workspace_service import (
    GroupBuyWorkspaceError,
    build_massage_quick_template_preset_context,
    confirm_group_buy_workspace,
    inspect_massage_quick_template_assets,
    massage_quick_template_applicability,
    recognize_group_buy_workspace,
    validate_massage_quick_template_assets,
    validate_massage_quick_template_visual_semantics,
)


class GroupBuyWorkspaceServiceTests(unittest.TestCase):
    def setUp(self):
        self.store = {
            "id": 10,
            "user_id": 1,
            "name": "舒心推拿馆",
            "city": "杭州",
            "industry": "养生馆",
            "main_project": "肩颈推拿",
            "description": "社区按摩推拿门店",
        }
        self.other_store = {
            "id": 11,
            "user_id": 2,
            "name": "其他门店",
            "city": "杭州",
        }
        self.offer = {
            "id": 20,
            "store_id": 10,
            "name": "60分钟肩颈推拿",
            "deal_price": "99元",
            "service_duration": "60分钟",
            "service_items": ["肩颈推拿"],
            "platforms": ["douyin"],
            "version": 3,
            "status": "active",
        }
        self.person = {
            "id": 100,
            "store_id": 10,
            "kind": "person",
            "name": "王店长",
            "status": "normal",
            "consent_checked": True,
        }
        self.room = {
            "id": 101,
            "store_id": 10,
            "kind": "scene",
            "name": "护理室",
            "scene_role": "service_room",
            "status": "normal",
        }
        self.voice = {
            "id": 200,
            "user_id": 1,
            "store_id": 10,
            "name": "王店长声音",
            "purpose": "voice_style",
            "status": "active",
            "consent_confirmed": True,
        }

    def recognize_existing(self, *, stores=None, offers=None):
        return recognize_group_buy_workspace(
            1,
            {"id": 10},
            {"id": 20},
            stores=stores or [self.store, self.other_store],
            offers=offers or [self.offer],
        )

    def material_kwargs(self, **overrides):
        result = {
            "user_id": 1,
            "store": self.store,
            "assets": [self.person, self.room],
            "voice_assets": [self.voice],
            "person_asset_id": 100,
            "service_room_asset_id": 101,
            "voice_asset_id": 200,
        }
        result.update(overrides)
        return result

    def test_recognition_reuses_existing_records_without_mutating_inputs(self):
        stores = [copy.deepcopy(self.store), copy.deepcopy(self.other_store)]
        offers = [copy.deepcopy(self.offer)]
        before = copy.deepcopy((stores, offers))

        result = recognize_group_buy_workspace(
            1,
            {"name": "舒心 推拿馆", "city": "杭州"},
            {"name": "60分钟肩颈推拿"},
            stores=stores,
            offers=offers,
        )

        self.assertEqual(result["store"]["resolution"], "existing")
        self.assertEqual(result["offer"]["resolution"], "existing")
        self.assertFalse(result["has_new_proposal"])
        self.assertEqual((stores, offers), before)

        # Returned snapshots cannot mutate the repository rows either.
        result["store"]["record"]["name"] = "被客户端修改"
        self.assertEqual(stores[0]["name"], "舒心推拿馆")

    def test_deterministic_string_parser_forms_read_only_proposals(self):
        stores = []
        offers = []
        result = recognize_group_buy_workspace(
            1,
            "杭州舒心推拿馆，位于西湖区",
            "肩颈推拿套餐，团购价99元，60分钟",
            stores=stores,
            offers=offers,
        )
        self.assertEqual(result["store"]["resolution"], "proposal")
        self.assertEqual(result["offer"]["resolution"], "proposal")
        self.assertEqual(result["offer"]["proposal"]["deal_price"], "99元")
        self.assertEqual(result["offer"]["proposal"]["service_duration"], "60分钟")
        self.assertEqual(stores, [])
        self.assertEqual(offers, [])

    def test_invalid_requested_ids_are_not_silently_turned_into_new_records(self):
        with self.assertRaises(GroupBuyWorkspaceError) as raised:
            recognize_group_buy_workspace(
                1,
                {"id": "bad", "name": "不应新建"},
                {"name": "套餐"},
                stores=[],
                offers=[],
            )
        self.assertEqual(raised.exception.code, "store_id_invalid")

        with self.assertRaises(GroupBuyWorkspaceError) as raised:
            recognize_group_buy_workspace(
                1,
                {"name": "新门店"},
                {"id": False, "name": "不应新建"},
                stores=[],
                offers=[],
            )
        self.assertEqual(raised.exception.code, "offer_id_invalid")

    def test_injected_organizer_can_structure_but_not_choose_record_ids(self):
        seen = {}

        def organizer(payload):
            seen.update(payload)
            payload["known_stores"].clear()
            return {
                "store": {"id": 999, "name": "AI整理推拿馆", "city": "宁波"},
                "offer": {
                    "id": 998,
                    "name": "肩颈舒缓套餐",
                    "deal_price": "88元",
                },
            }

        result = recognize_group_buy_workspace(
            1,
            {"name": "待整理门店"},
            {"name": "待整理套餐"},
            stores=[self.store, self.other_store],
            offers=[self.offer, {"id": 99, "store_id": 11, "name": "私有套餐"}],
            organizer=organizer,
        )
        self.assertEqual(result["organization_source"], "injected_organizer")
        self.assertEqual(result["store"]["proposal"]["name"], "AI整理推拿馆")
        self.assertEqual(result["offer"]["proposal"]["name"], "肩颈舒缓套餐")
        self.assertNotIn("requested_id", result["store"]["proposal"])
        self.assertEqual([item["id"] for item in seen["known_stores"]], [])
        self.assertNotIn(99, [item["id"] for item in seen["known_offers"]])

    def test_confirmation_rechecks_store_ownership(self):
        recognition = self.recognize_existing()
        moved_store = {**self.store, "user_id": 2}
        with self.assertRaises(GroupBuyWorkspaceError) as raised:
            confirm_group_buy_workspace(
                recognition,
                user_id=1,
                stores=[moved_store],
                offers=[self.offer],
            )
        self.assertEqual(raised.exception.code, "store_not_owned")

    def test_confirmation_rechecks_offer_store_link(self):
        recognition = self.recognize_existing()
        moved_offer = {**self.offer, "store_id": 999}
        with self.assertRaises(GroupBuyWorkspaceError) as raised:
            confirm_group_buy_workspace(
                recognition,
                user_id=1,
                stores=[self.store],
                offers=[moved_offer],
            )
        self.assertEqual(raised.exception.code, "offer_store_mismatch")

    def test_confirmation_requires_explicit_duplicate_ack_and_one_persist_call(self):
        recognition = recognize_group_buy_workspace(
            1,
            {"name": "舒心推拿馆新店", "city": "杭州"},
            {"name": "肩颈推拿新客套餐"},
            stores=[self.store],
            offers=[self.offer],
        )
        self.assertEqual(recognition["warnings"][0]["code"], "possible_duplicate_store")
        with self.assertRaises(GroupBuyWorkspaceError) as raised:
            confirm_group_buy_workspace(
                recognition,
                user_id=1,
                stores=[self.store],
                offers=[self.offer],
            )
        self.assertEqual(
            raised.exception.code, "possible_duplicate_requires_confirmation"
        )

        calls = []

        def persist(plan):
            calls.append(plan)
            return {
                "store": {
                    **plan["store"]["values"],
                    "id": 12,
                    "user_id": 1,
                },
                "offer": {
                    **plan["offer"]["values"],
                    "id": 21,
                    "store_id": 12,
                    "version": 1,
                    "status": "active",
                },
            }

        confirmed = confirm_group_buy_workspace(
            recognition,
            user_id=1,
            stores=[self.store],
            offers=[self.offer],
            acknowledge_possible_duplicates=True,
            persist=persist,
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["store"]["action"], "create")
        self.assertEqual(calls[0]["offer"]["store_id_from"], "store.id")
        self.assertEqual(confirmed["preset_context"]["store_id"], 12)
        self.assertEqual(confirmed["preset_context"]["offer_id"], 21)

    def test_new_proposal_needs_existing_atomic_persistence_boundary(self):
        recognition = recognize_group_buy_workspace(
            1,
            {"name": "全新推拿馆", "city": "绍兴"},
            {"name": "全身推拿套餐"},
            stores=[],
            offers=[],
        )
        with self.assertRaises(GroupBuyWorkspaceError) as raised:
            confirm_group_buy_workspace(
                recognition, user_id=1, stores=[], offers=[]
            )
        self.assertEqual(raised.exception.code, "persistence_handler_required")
        plan = raised.exception.details["persistence_plan"]
        self.assertEqual(plan["store"]["action"], "create")
        self.assertEqual(plan["offer"]["action"], "create")

    def test_existing_confirmation_only_outputs_creation_run_preset(self):
        result = confirm_group_buy_workspace(
            self.recognize_existing(),
            user_id=1,
            stores=[self.store],
            offers=[self.offer],
        )
        preset = result["preset_context"]
        self.assertEqual(preset["domain"], "group_buy_lead_generation")
        self.assertEqual(preset["store_id"], 10)
        self.assertEqual(preset["offer_id"], 20)
        self.assertEqual(preset["offer_version"], 3)
        self.assertNotIn("video_plan_id", preset)
        self.assertNotIn("job_id", preset)

    def test_persistence_result_must_keep_offer_linked_to_confirmed_store(self):
        recognition = recognize_group_buy_workspace(
            1,
            {"id": 10},
            {"name": "全新肩颈套餐"},
            stores=[self.store],
            offers=[],
        )

        def persist(plan):
            return {
                "store": self.store,
                "offer": {
                    **plan["offer"]["values"],
                    "id": 30,
                    "store_id": 999,
                    "status": "active",
                },
            }

        with self.assertRaises(GroupBuyWorkspaceError) as raised:
            confirm_group_buy_workspace(
                recognition,
                user_id=1,
                stores=[self.store],
                offers=[],
                persist=persist,
            )
        self.assertEqual(raised.exception.code, "offer_store_mismatch")

    def test_massage_applicability_is_deterministic(self):
        applicable = massage_quick_template_applicability(self.store, self.offer)
        self.assertTrue(applicable["applicable"])
        self.assertEqual(len(applicable["required_slots"]), 3)

        unrelated = massage_quick_template_applicability(
            {
                **self.store,
                "name": "街角咖啡店",
                "industry": "咖啡",
                "main_project": "手冲咖啡",
                "description": "",
            },
            {**self.offer, "name": "双人下午茶", "service_items": [], "source_text": ""},
        )
        self.assertFalse(unrelated["applicable"])
        self.assertEqual(unrelated["reasons"][0]["code"], "massage_signal_missing")

    def test_massage_material_slots_accept_authorized_person_room_and_voice(self):
        result = inspect_massage_quick_template_assets(**self.material_kwargs())
        self.assertTrue(result["ready"])
        self.assertEqual(result["bindings"]["presenter_person_asset_id"], 100)
        self.assertEqual(result["bindings"]["service_room_asset_id"], 101)
        self.assertEqual(result["bindings"]["voice_asset_id"], 200)

    def test_storefront_cannot_replace_service_room(self):
        storefront = {**self.room, "scene_role": "storefront", "name": "门头"}
        with self.assertRaises(GroupBuyWorkspaceError) as raised:
            validate_massage_quick_template_assets(
                **self.material_kwargs(assets=[self.person, storefront])
            )
        self.assertEqual(
            raised.exception.code, "storefront_cannot_replace_service_room"
        )

    def test_massage_visual_gate_allows_negated_exterior_terms(self):
        selected_script = {
            "script_json": {
                "visual_brief": (
                    "全程不要门头、入口、外景或招牌，只拍已确认的护理室"
                ),
                "visual_beats": [{
                    "visual": "店长在护理室整理毛巾并自然开口",
                    "camera": "护理床侧前方中景",
                }],
                "asset_requirements": {
                    "selection_guidance": "不使用门头，只选择护理室图片",
                    "requirements": [{
                        "label": "护理室实拍",
                        "purpose": "承载同一护理室内的口播",
                    }],
                },
            }
        }
        asset_plan = {
            "requirements": [{
                "label": "护理室实拍",
                "purpose": "不要门头，只还原护理室",
            }],
        }

        result = validate_massage_quick_template_visual_semantics(
            selected_script,
            asset_plan,
        )

        self.assertTrue(result["ready"])
        self.assertEqual(result["matches"], [])

    def test_massage_visual_gate_rejects_positive_script_or_plan_semantics(self):
        with self.assertRaises(GroupBuyWorkspaceError) as script_raised:
            validate_massage_quick_template_visual_semantics(
                {
                    "script_json": {
                        "visual_beats": [{
                            "visual": "从门头招牌推进到护理室",
                        }],
                    }
                },
                {},
            )
        self.assertEqual(
            script_raised.exception.code,
            "massage_template_exterior_visual_forbidden",
        )
        self.assertIn(
            "script.visual_beats",
            script_raised.exception.details["matches"][0]["path"],
        )

        with self.assertRaises(GroupBuyWorkspaceError) as plan_raised:
            validate_massage_quick_template_visual_semantics(
                {"script_json": {"visual_brief": "只拍护理室"}},
                {
                    "requirements": [{
                        "label": "护理室场景",
                        "purpose": "先展示门店入口，再切到护理室",
                    }],
                },
            )
        self.assertEqual(
            plan_raised.exception.code,
            "massage_template_exterior_visual_forbidden",
        )
        self.assertEqual(
            plan_raised.exception.details["matches"][0]["term"],
            "入口",
        )

    def test_person_and_voice_each_require_consent_and_voice_must_be_active(self):
        unauthorized_person = {**self.person, "consent_checked": False}
        result = inspect_massage_quick_template_assets(
            **self.material_kwargs(assets=[unauthorized_person, self.room])
        )
        self.assertEqual(result["errors"][0]["code"], "person_consent_required")

        inactive_voice = {**self.voice, "status": "disabled"}
        result = inspect_massage_quick_template_assets(
            **self.material_kwargs(voice_assets=[inactive_voice])
        )
        self.assertEqual(result["errors"][0]["code"], "voice_asset_inactive")

        legacy_voice = {**self.voice, "status": "normal"}
        result = inspect_massage_quick_template_assets(
            **self.material_kwargs(voice_assets=[legacy_voice])
        )
        self.assertEqual(result["errors"][0]["code"], "voice_asset_inactive")

        no_consent_voice = {**self.voice, "consent_confirmed": False}
        result = inspect_massage_quick_template_assets(
            **self.material_kwargs(voice_assets=[no_consent_voice])
        )
        self.assertEqual(result["errors"][0]["code"], "voice_consent_required")

    def test_missing_slot_ids_do_not_match_malformed_records(self):
        result = inspect_massage_quick_template_assets(
            **self.material_kwargs(
                assets=[{}, self.room],
                voice_assets=[{}],
                person_asset_id=None,
                voice_asset_id=None,
            )
        )
        self.assertEqual(result["errors"][0]["code"], "person_asset_not_found")
        self.assertEqual(result["errors"][1]["code"], "voice_asset_not_found")

    def test_massage_preset_contains_bindings_but_no_generation_chain(self):
        preset = build_massage_quick_template_preset_context(
            self.store,
            self.offer,
            **{
                key: value
                for key, value in self.material_kwargs().items()
                if key != "store"
            },
        )
        self.assertEqual(
            preset["template_preset"]["version_id"],
            "massage_group_buy_quick_v1",
        )
        slots = {
            item["slot_id"]: item
            for item in preset["template_preset"]["asset_bindings"]
        }
        self.assertEqual(slots["service_room"]["required_scene_role"], "service_room")
        self.assertFalse(
            preset["template_preset"]["rules"][
                "storefront_can_replace_service_room"
            ]
        )
        self.assertNotIn("video_plan", preset)
        self.assertNotIn("video_job", preset)


if __name__ == "__main__":
    unittest.main()
