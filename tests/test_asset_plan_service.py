import unittest

from services.asset_plan_service import (
    build_asset_plan,
    normalize_material_selection,
)


class AssetPlanServiceTests(unittest.TestCase):
    def test_history_creative_uses_generated_character_and_world(self):
        plan = build_asset_plan(
            {
                "execution_plan": {"creation_mode": "creative"},
                "shots": [{
                    "order": 1,
                    "visual": "古装战争法庭中，主角举起证物",
                    "required_assets": ["person", "scene", "product"],
                }],
            },
            selected_idea={"required_assets": ["person", "scene", "product"]},
            creation_mode="creative",
            ad_kind="product",
            presenter_preference="auto",
        )
        self.assertEqual(plan["person"]["strategy"], "generated_character")
        self.assertEqual(plan["person"]["level"], "unused")
        self.assertEqual(plan["scene"]["strategy"], "generated_world")
        self.assertEqual(plan["scene"]["level"], "unused")
        self.assertEqual(plan["product"]["level"], "required")
        self.assertEqual(plan["per_shot_requirements"][0]["required_roles"], ["product"])

    def test_creative_store_documentary_keeps_real_store(self):
        plan = build_asset_plan(
            {
                "execution_plan": {"creation_mode": "creative"},
                "shots": [{
                    "order": 1,
                    "visual": "门店幕后实拍，记录护理流程和接待区",
                    "required_assets": ["person", "scene"],
                }],
            },
            selected_idea={"required_assets": ["person", "scene"]},
            creation_mode="creative",
        )
        self.assertEqual(plan["scene"]["strategy"], "store_reference")
        self.assertEqual(plan["scene"]["level"], "required")
        self.assertIn("scene", plan["per_shot_requirements"][0]["required_roles"])

    def test_scene_strategy_is_classified_per_shot(self):
        plan = build_asset_plan(
            {
                "shots": [
                    {
                        "order": 1,
                        "visual": "历史战争画卷展开",
                        "required_assets": ["person", "scene"],
                    },
                    {
                        "order": 2,
                        "visual": "回到门店接待区完成到店流程",
                        "required_assets": ["person", "scene"],
                    },
                    {
                        "order": 3,
                        "visual": "产品微距与包装特写",
                        "required_assets": ["product"],
                    },
                    {
                        "order": 4,
                        "visual": "纯色画面中的一句画外音",
                        "required_assets": [],
                    },
                ],
            },
            selected_idea={"required_assets": []},
            ad_kind="product",
        )
        self.assertEqual(
            [item["scene_strategy"] for item in plan["per_shot_requirements"]],
            ["generated_world", "store_reference", "studio", "none"],
        )
        self.assertNotIn("scene", plan["per_shot_requirements"][0]["required_roles"])
        self.assertIn("scene", plan["per_shot_requirements"][1]["required_roles"])

    def test_product_recommended_accepts_with_or_without_asset(self):
        plan = {
            "person": {"strategy": "generated_character", "strategy_locked": False},
            "scene": {"strategy": "generated_world"},
            "product": {"level": "recommended", "requirement": "recommended"},
        }
        without_product = normalize_material_selection(plan, {
            "confirmed": True,
            "person_strategy": "generated_character",
            "scene_strategy": "generated_world",
        })
        with_product = normalize_material_selection(plan, {
            "confirmed": True,
            "person_strategy": "generated_character",
            "scene_strategy": "generated_world",
            "product_asset_id": 12,
        })
        self.assertIsNone(without_product["product_asset_id"])
        self.assertEqual(with_product["product_asset_id"], 12)

    def test_product_unused_rejects_asset(self):
        plan = {
            "person": {"strategy": "no_people", "strategy_locked": True},
            "scene": {"strategy": "none"},
            "product": {"level": "unused", "requirement": "unused"},
        }
        with self.assertRaisesRegex(ValueError, "不使用产品"):
            normalize_material_selection(plan, {
                "confirmed": True,
                "person_strategy": "no_people",
                "scene_strategy": "none",
                "product_asset_id": 12,
            })

    def test_ip_building_locks_brand_person_even_when_preference_is_none(self):
        plan = build_asset_plan(
            {
                "shots": [{
                    "order": 1,
                    "visual": "店长分享专业观点",
                    "required_assets": ["person"],
                }],
            },
            video_goal="ip_building",
            presenter_preference="none",
        )
        self.assertEqual(plan["person"]["strategy"], "brand_person")
        self.assertTrue(plan["person"]["strategy_locked"])
        with self.assertRaisesRegex(ValueError, "人物 IP"):
            normalize_material_selection(plan, {
                "confirmed": True,
                "person_strategy": "generated_character",
                "scene_strategy": "none",
            })

    def test_no_people_can_use_no_product_when_script_does_not_need_it(self):
        plan = build_asset_plan(
            {
                "shots": [{
                    "order": 1,
                    "visual": "空镜记录服务空间光影变化",
                    "required_assets": ["scene"],
                }],
            },
            presenter_preference="none",
            ad_kind="project",
        )
        self.assertEqual(plan["person"]["strategy"], "no_people")
        self.assertEqual(plan["product"]["level"], "unused")
        selection = normalize_material_selection(plan, {
            "confirmed": True,
            "person_strategy": "no_people",
            "scene_strategy": plan["scene"]["strategy"],
            "scene_asset_id": 4 if plan["scene"]["strategy"] == "store_reference" else None,
        })
        self.assertIsNone(selection["product_asset_id"])

    def test_store_reference_accepts_a_different_scene_for_each_shot(self):
        plan = build_asset_plan(
            {
                "shots": [
                    {
                        "order": 1,
                        "visual": "门店门头实拍",
                        "required_assets": ["scene"],
                    },
                    {
                        "order": 2,
                        "visual": "接待区实拍",
                        "required_assets": ["scene"],
                    },
                    {
                        "order": 3,
                        "visual": "项目房护理床实拍",
                        "required_assets": ["scene"],
                    },
                ],
            },
            presenter_preference="none",
        )
        selection = normalize_material_selection(plan, {
            "confirmed": True,
            "person_strategy": "no_people",
            "scene_strategy": "store_reference",
            "shot_scene_assignments": [
                {"shot_order": 1, "scene_asset_id": 101},
                {"shot_order": 2, "scene_asset_id": 102},
                {"shot_order": 3, "scene_asset_id": 103},
            ],
        })
        self.assertEqual(selection["scene_asset_id"], 101)
        self.assertEqual(
            selection["shot_scene_assignments"],
            [
                {"shot_order": 1, "scene_asset_id": 101},
                {"shot_order": 2, "scene_asset_id": 102},
                {"shot_order": 3, "scene_asset_id": 103},
            ],
        )

    def test_legacy_scene_asset_fills_every_store_reference_shot(self):
        plan = build_asset_plan(
            {
                "shots": [
                    {"order": 1, "visual": "门店门头实拍", "required_assets": ["scene"]},
                    {"order": 2, "visual": "接待区实拍", "required_assets": ["scene"]},
                ],
            },
            presenter_preference="none",
        )
        selection = normalize_material_selection(plan, {
            "confirmed": True,
            "person_strategy": "no_people",
            "scene_strategy": "store_reference",
            "scene_asset_id": 88,
        })
        self.assertEqual(
            selection["shot_scene_assignments"],
            [
                {"shot_order": 1, "scene_asset_id": 88},
                {"shot_order": 2, "scene_asset_id": 88},
            ],
        )

    def test_store_reference_accepts_an_explicit_no_image_shot(self):
        plan = build_asset_plan(
            {
                "shots": [
                    {"order": 1, "visual": "门店门头实拍", "required_assets": ["scene"]},
                    {"order": 2, "visual": "护理师操作细节", "required_assets": ["scene"]},
                ],
            },
            presenter_preference="none",
        )
        selection = normalize_material_selection(plan, {
            "confirmed": True,
            "person_strategy": "no_people",
            "scene_strategy": "store_reference",
            "shot_scene_assignments": [
                {
                    "shot_order": 1,
                    "use_scene_reference": True,
                    "scene_asset_id": 101,
                },
                {
                    "shot_order": 2,
                    "use_scene_reference": False,
                    "scene_asset_id": None,
                },
            ],
        })
        self.assertEqual(selection["scene_asset_id"], 101)
        self.assertEqual(
            selection["shot_scene_assignments"],
            [
                {
                    "shot_order": 1,
                    "use_scene_reference": True,
                    "scene_asset_id": 101,
                },
                {
                    "shot_order": 2,
                    "use_scene_reference": False,
                    "scene_asset_id": None,
                },
            ],
        )

    def test_store_reference_accepts_all_explicit_no_image_shots(self):
        plan = build_asset_plan(
            {
                "shots": [
                    {"order": 1, "visual": "护理操作", "required_assets": ["scene"]},
                    {"order": 2, "visual": "服务细节", "required_assets": ["scene"]},
                ],
            },
            presenter_preference="none",
        )
        selection = normalize_material_selection(plan, {
            "confirmed": True,
            "person_strategy": "no_people",
            "scene_strategy": "store_reference",
            "shot_scene_assignments": [
                {"shot_order": 1, "scene_asset_id": None},
                {"shot_order": 2, "scene_asset_id": None},
            ],
        })
        self.assertIsNone(selection["scene_asset_id"])
        self.assertEqual(
            selection["shot_scene_assignments"],
            [
                {
                    "shot_order": 1,
                    "use_scene_reference": False,
                    "scene_asset_id": None,
                },
                {
                    "shot_order": 2,
                    "use_scene_reference": False,
                    "scene_asset_id": None,
                },
            ],
        )

    def test_store_reference_rejects_incomplete_shot_scene_assignments(self):
        plan = build_asset_plan(
            {
                "shots": [
                    {"order": 1, "visual": "门店门头实拍", "required_assets": ["scene"]},
                    {"order": 2, "visual": "项目房实拍", "required_assets": ["scene"]},
                ],
            },
            presenter_preference="none",
        )
        with self.assertRaisesRegex(ValueError, "每个真实门店镜头"):
            normalize_material_selection(plan, {
                "confirmed": True,
                "person_strategy": "no_people",
                "scene_strategy": "store_reference",
                "shot_scene_assignments": [
                    {"shot_order": 1, "scene_asset_id": 101},
                ],
            })


if __name__ == "__main__":
    unittest.main()
