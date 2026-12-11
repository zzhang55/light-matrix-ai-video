import copy
import re
import unittest
from unittest.mock import patch

from services.imported_script_candidate_service import (
    build_imported_script_candidate,
)
from services.script_import_service import analyze_script_packet
from services.massage_script_service import (
    upgrade_massage_candidate,
    validate_massage_candidate_quality,
)
from tests.test_script_import_service import SCRIPT_PACKET


class ImportedScriptCandidateServiceTests(unittest.TestCase):
    def setUp(self):
        self.store = {
            "id": 7,
            "name": "肩肩熊",
            "city": "武汉",
            "industry": "按摩推拿",
            "main_project": "上班族肩颈放松",
        }
        self.script = {
            "temp_id": "shoulder_script_1",
            "title": "痛点共情种草风",
            "declared_duration_seconds": 45,
            "style": "真实接地气、温柔治愈",
            "spoken_text": (
                "天天久坐办公，肩颈又僵又硬。"
                "想按摩放松，又怕进店被推销、强制办卡。"
                "原稿写70分钟推拿热敷60元，还写了90分钟128元。"
                "也宣称可以治愈、修复和改善肩颈问题。"
                "最后强调不推销、不办卡、按次收费。"
            ),
            "ending_text": "全国门店｜无套路纯放松",
        }
        self.offer = {
            "name": "推拿加草本热敷",
            "price": "88元",
            "total_duration": "65分钟",
            "components": [
                {"name": "推拿"},
                {"name": "草本热敷"},
            ],
        }

    def test_45_second_original_becomes_an_independent_15_second_candidate(self):
        candidate = build_imported_script_candidate(
            self.script,
            self.store,
            self.offer,
        )

        self.assertEqual(candidate["duration_seconds"], 15)
        self.assertEqual(candidate["duration_tier"], 15)
        self.assertEqual(candidate["script_json"]["duration_seconds"], 15)
        self.assertEqual(candidate["declared_duration_seconds"], 45)
        self.assertEqual(
            candidate["script_json"]["declared_duration_seconds"],
            45,
        )
        self.assertIn("原稿声明45秒", candidate["adaptation_note"])
        self.assertIn("独立的15秒适配稿", candidate["adaptation_note"])

    def test_source_is_preserved_in_full_instead_of_silent_truncation(self):
        script = copy.deepcopy(self.script)
        script["spoken_text"] += "这是原稿最后的唯一追溯标记XYZ。"
        before = copy.deepcopy(script)

        candidate = build_imported_script_candidate(script, self.store, self.offer)

        self.assertEqual(candidate["source_script_snapshot"], before)
        self.assertEqual(
            candidate["script_json"]["source_script_snapshot"],
            before,
        )
        self.assertIn(
            "唯一追溯标记XYZ",
            candidate["source_script_snapshot"]["spoken_text"],
        )
        self.assertNotIn("唯一追溯标记XYZ", candidate["full_dialogue"])
        self.assertIn("未静默截断", candidate["adaptation_note"])
        self.assertEqual(script, before)

    def test_price_and_service_duration_only_come_from_the_offer(self):
        candidate = build_imported_script_candidate(
            self.script,
            self.store,
            self.offer,
        )
        dialogue = candidate["full_dialogue"]

        self.assertIn("88元", dialogue)
        self.assertIn("65分钟", dialogue)
        for unconfirmed_source_value in (
            "60元",
            "70分钟",
            "90分钟",
            "128元",
        ):
            self.assertNotIn(unconfirmed_source_value, dialogue)
        self.assertEqual(candidate["source_offer_snapshot"], self.offer)

    def test_maternal_script_without_offer_invents_no_price_or_duration(self):
        store = {
            "name": "宝妈部落",
            "city": "武汉",
            "industry": "母婴产康",
            "main_project": "女性全周期养护",
        }
        script = {
            "title": "宝妈痛点共情风",
            "declared_duration_seconds": 30,
            "spoken_text": (
                "孕期和产后容易疲惫，原稿宣称可以治愈焦虑、"
                "修复身体并改善状态，还建议宝妈科学调理。"
            ),
        }

        candidate = build_imported_script_candidate(script, store)
        dialogue = candidate["full_dialogue"]

        self.assertIsNone(candidate["source_offer_snapshot"])
        self.assertNotRegex(dialogue, r"\d+\s*(?:元|块|分钟|小时)")
        self.assertNotRegex(dialogue, r"治愈|修复|改善|根治")
        self.assertIn("中性服务表达", candidate["adaptation_note"])
        self.assertNotIn("current_campaign_offer", candidate["script_json"]["fact_refs"])

    def test_result_uses_existing_upgrade_and_passes_the_canonical_contract(self):
        with patch(
            "services.imported_script_candidate_service.upgrade_massage_candidate",
            wraps=upgrade_massage_candidate,
        ) as mocked_upgrade:
            candidate = build_imported_script_candidate(
                self.script,
                self.store,
                self.offer,
            )

        mocked_upgrade.assert_called_once()
        self.assertEqual(
            mocked_upgrade.call_args.kwargs["presenter_mode"],
            "none",
        )
        script_json = candidate["script_json"]
        dialogues = script_json["dialogue_segments"]
        beats = script_json["visual_beats"]
        requirements = script_json["asset_requirements"]["requirements"]
        spoken_count = len(re.sub(
            r"[\s，。！？、；：,.!?;:'\"“”‘’（）()\[\]《》—…-]",
            "",
            "".join(item["exact_text"] for item in dialogues),
        ))

        self.assertEqual(script_json["presenter_mode"], "none")
        self.assertGreaterEqual(len(dialogues), 2)
        self.assertLessEqual(len(dialogues), 5)
        self.assertGreaterEqual(spoken_count, 24)
        self.assertLessEqual(spoken_count, 52)
        self.assertEqual(len(beats), 4)
        self.assertEqual(beats[0]["start_seconds"], 0)
        self.assertEqual(beats[-1]["end_seconds"], 15)
        self.assertTrue(all(
            left["end_seconds"] == right["start_seconds"]
            for left, right in zip(beats, beats[1:])
        ))
        self.assertTrue(any(
            item["allowed_asset_kinds"] == ["scene"]
            for item in requirements
        ))
        self.assertFalse(any(
            "person" in item["allowed_asset_kinds"]
            for item in requirements
        ))
        none_mode_visual_text = " ".join(
            f"{beat['visual']} {beat['primary_action']}" for beat in beats
        )
        self.assertNotRegex(
            none_mode_visual_text,
            r"顾客|技师|真人|人物|身体|背影|侧脸|双手",
        )

        validate_massage_candidate_quality(
            candidate,
            store_name=self.store["name"],
            city=self.store["city"],
            has_current_offer=True,
            current_offer_value_fact_refs=["current_campaign_offer"],
            confirmed_cta_text=script_json["cta"],
            available_asset_kinds={"scene"},
        )

    def test_declared_product_material_is_bound_to_the_value_beat(self):
        script = copy.deepcopy(self.script)
        script["material_requirements"] = {
            "people": [],
            "scenes": ["门店环境"],
            "products": ["保持本店指定草本热敷包的品牌包装一致"],
            "reference_images": [],
        }

        candidate = build_imported_script_candidate(
            script,
            self.store,
            self.offer,
        )
        script_json = candidate["script_json"]
        requirements = script_json["asset_requirements"]["requirements"]
        value_beat = next(
            beat for beat in script_json["visual_beats"]
            if beat["beat_id"] == "value_beat"
        )
        reaction_beat = next(
            beat for beat in script_json["visual_beats"]
            if beat["beat_id"] == "reaction_beat"
        )

        self.assertTrue(any(
            item["requirement_id"] == "project_detail"
            and item["allowed_asset_kinds"] == ["product"]
            for item in requirements
        ))
        self.assertIn("project_detail", value_beat["asset_requirement_ids"])
        self.assertNotIn("project_detail", reaction_beat["asset_requirement_ids"])

    def test_first_hook_keeps_source_voice_but_removes_unconfirmed_hard_facts(self):
        script = copy.deepcopy(self.script)
        script["spoken_text"] = (
            "60元做70分钟，还宣称能根治肩颈问题，真的吗？"
            "到店前应该先看真实项目内容。"
        )

        candidate = build_imported_script_candidate(
            script,
            self.store,
            self.offer,
        )
        hook = candidate["first_hook"]

        self.assertIn("真的吗", hook)
        self.assertNotRegex(hook, r"60\s*元|70\s*分钟")
        self.assertNotRegex(hook, r"治愈|治好|根治|治疗|修复|改善")
        self.assertIn("88元", candidate["full_dialogue"])
        self.assertIn("65分钟", candidate["full_dialogue"])

    def test_six_supplied_scripts_keep_pairwise_distinct_hooks_and_visuals(self):
        analysis = analyze_script_packet(SCRIPT_PACKET)
        candidates = []

        for group in analysis["store_groups"]:
            store = {
                "name": group["name"],
                "city": group["city"],
                "industry": group["industry"],
            }
            offer = group["offers"][0] if group["offers"] else None
            for script in group["scripts"]:
                candidate = build_imported_script_candidate(
                    script,
                    store,
                    offer,
                    presenter_mode="none",
                )
                candidates.append((script, candidate))

        self.assertEqual(len(candidates), 6)
        hooks = [candidate["first_hook"] for _, candidate in candidates]
        visual_signatures = [
            tuple(
                beat["visual"]
                for beat in candidate["script_json"]["visual_beats"]
            )
            for _, candidate in candidates
        ]
        self.assertEqual(len(set(hooks)), 6)
        self.assertEqual(len(set(visual_signatures)), 6)
        self.assertEqual(len({
            candidate["style_direction"]
            for _, candidate in candidates[:3]
        }), 3)
        self.assertEqual(len({
            candidate["style_direction"]
            for _, candidate in candidates[3:]
        }), 3)

        for script, candidate in candidates:
            self.assertEqual(candidate["source_style"], script["style"])
            self.assertEqual(
                candidate["source_visual_requirements"],
                script["visual_requirements"],
            )
            self.assertEqual(
                candidate["source_script_snapshot"],
                script,
            )
            self.assertTrue(candidate["visual_adaptation_map"])
            self.assertEqual(
                candidate["first_hook"],
                re.split(r"(?<=[。！？!?])", script["spoken_text"], maxsplit=1)[0],
            )
            beat_text = " ".join(
                f"{beat['visual']} {beat['primary_action']}"
                for beat in candidate["script_json"]["visual_beats"]
            )
            self.assertNotRegex(
                beat_text,
                r"顾客|技师|产康师|真人|人物|身体|背影|侧脸|双手|"
                r"按肩颈|腰背特写|放松舒展",
            )
            self.assertNotRegex(
                candidate["full_dialogue"],
                r"治愈|治好|根治|治疗|修复|改善|调理|缓解|"
                r"气血不足|驱寒|渗透全身|催乳",
            )

        maternal_dialogues = [
            candidate["full_dialogue"]
            for script, candidate in candidates
            if "宝妈部落" in candidate["source_script_snapshot"].get(
                "spoken_text", ""
            )
        ]
        self.assertEqual(len(maternal_dialogues), 3)
        self.assertTrue(all(
            not re.search(r"\d+\s*(?:元|块|分钟|小时)", dialogue)
            for dialogue in maternal_dialogues
        ))


if __name__ == "__main__":
    unittest.main()
