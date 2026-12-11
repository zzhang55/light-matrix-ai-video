import unittest
from unittest.mock import patch

from services.ad_script_generator_service import generate_campaign_script_candidate
from services.asset_plan_service import build_asset_plan
from services.brief_parser import parse_creation_brief
from services.script_selection_service import score_script_candidate
from services.video_pipeline_service import build_video_plan


class NativeCampaignTemplateTests(unittest.TestCase):
    def setUp(self):
        self.store = {
            "id": 1,
            "name": "光谷舒缓馆",
            "industry": "养生馆",
            "city": "武汉",
            "main_project": "肩颈舒缓",
            "environment_strengths": ["独立安静项目房"],
            "professional_strengths": ["服务流程清楚"],
            "target_customers": ["久坐上班族"],
            "default_cta": "点开视频下方团购链接看详情",
        }
        self.offer = {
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

    def generate(self, content_mode, duration=None, presenter_mode="platform"):
        with patch(
            "services.ad_script_generator_service.llm_config",
            return_value={"api_key": ""},
        ):
            candidate, source, warning = generate_campaign_script_candidate(
                self.store,
                self.offer,
                "douyin",
                ["deal", "trust"],
                "吸引光谷附近上班族",
                "pain_point",
                presenter_mode=presenter_mode,
                content_mode=content_mode,
                target_duration=duration,
            )
        self.assertEqual(source, "fallback")
        self.assertIn("本地团购引流脚本", warning)
        return candidate

    def test_brief_uses_native_duration_contracts(self):
        boss = parse_creation_brief(
            "老板真诚讲清团购",
            platform="douyin",
            offer=self.offer,
            store=self.store,
            presenter_profile={"speaking_tone": "真诚"},
        )
        story_10 = parse_creation_brief(
            "做一个10秒有梗小剧情",
            platform="douyin",
            offer=self.offer,
            store=self.store,
        )
        story_15 = parse_creation_brief(
            "做一个15秒地铁小剧场",
            platform="douyin",
            offer=self.offer,
            store=self.store,
        )
        self.assertEqual(
            (boss["content_mode"], boss["execution_duration"]),
            ("boss_talk", 15),
        )
        self.assertEqual((story_10["content_mode"], story_10["execution_duration"]), ("ai_micro_story", 12))
        self.assertTrue(any(
            "10 秒需求已安全调整为 12 秒" in item
            for item in story_10["ambiguities"]
        ))
        self.assertEqual(story_15["execution_duration"], 15)

    def test_boss_talk_script_has_native_semantics_and_preserves_own_presenter(self):
        candidate = self.generate("boss_talk", 20, "own")
        script = candidate["script_json"]
        self.assertEqual(script["content_mode"], "boss_talk")
        self.assertEqual(script["presenter_mode"], "own")
        self.assertEqual(script["duration"], 20)
        self.assertEqual([shot["duration"] for shot in script["shots"]], [7, 7, 6])
        self.assertEqual(
            [shot["required_assets"] for shot in script["shots"]],
            [["person", "scene"], ["scene"], ["person", "scene"]],
        )
        self.assertEqual(
            [shot["source_intent"] for shot in script["shots"]],
            [
                "generated_with_references",
                "exact_store_photo",
                "generated_with_references",
            ],
        )
        self.assertEqual(
            [shot["narrative_role"] for shot in script["shots"]],
            ["hook", "offer_proof", "cta"],
        )

    def test_micro_story_defaults_to_12_and_supports_15_seconds(self):
        for requested, expected, durations in (
            (10, 12, [4, 4, 4]),
            (12, 12, [4, 4, 4]),
            (15, 15, [5, 5, 5]),
        ):
            with self.subTest(requested=requested):
                candidate = self.generate(
                    "ai_micro_story",
                    requested,
                    "own",
                )
                script = candidate["script_json"]
                self.assertEqual(script["content_mode"], "ai_micro_story")
                self.assertEqual(script["presenter_mode"], "generated")
                self.assertEqual(script["duration"], expected)
                self.assertEqual(
                    [shot["duration"] for shot in script["shots"]],
                    durations,
                )
                self.assertTrue(script["creative"]["character_bible"])
                self.assertTrue(all(
                    shot["person_strategy_hint"] == "generated_character"
                    and shot["scene_strategy_hint"] == "generated_world"
                    and shot["source_intent"] == "generated_world"
                    for shot in script["shots"]
                ))

    def test_native_asset_plans_are_template_driven(self):
        boss = self.generate("boss_talk", 20, "own")
        boss_plan = build_asset_plan(
            boss["script_json"],
            selected_idea=boss,
            creation_mode="standard",
        )
        self.assertEqual(boss_plan["person"]["strategy"], "brand_person")
        self.assertEqual(boss_plan["scene"]["strategy"], "store_reference")
        self.assertEqual(
            [row["person_strategy"] for row in boss_plan["per_shot_requirements"]],
            ["brand_person", "no_people", "brand_person"],
        )
        self.assertEqual(
            [row["source_policy"] for row in boss_plan["per_shot_requirements"]],
            [
                "generated_with_references",
                "exact_store_photo",
                "generated_with_references",
            ],
        )

        story = self.generate("ai_micro_story", 12, "generated")
        story_plan = build_asset_plan(
            story["script_json"],
            selected_idea=story,
            creation_mode="creative",
        )
        self.assertEqual(story_plan["person"]["strategy"], "generated_character")
        self.assertEqual(story_plan["scene"]["strategy"], "generated_world")
        self.assertTrue(all(
            not row["required_roles"]
            and row["source_policy"] == "generated_world"
            for row in story_plan["per_shot_requirements"]
        ))

    def test_script_selector_accepts_both_native_templates(self):
        for mode, duration in (("boss_talk", 20), ("ai_micro_story", 12)):
            candidate = self.generate(
                mode,
                duration,
                "own" if mode == "boss_talk" else "generated",
            )
            scored = score_script_candidate(
                {"candidate_id": mode, "result": candidate},
                offer=self.offer,
                content_mode=mode,
                scene_count=3,
                presenter_available=mode == "boss_talk",
            )
            self.assertTrue(scored["eligible"], scored["rejected_reasons"])

    def test_script_selector_accepts_thirty_second_two_clip_script(self):
        script = {
            "duration": 30,
            "generation_mode": "multi_clip",
            "script_text": "久坐肩背总是紧吗？先把本次项目讲清楚，再决定要不要来体验。",
            "shots": [
                {"duration": 15, "dialogue": "久坐肩背总是紧吗？"},
                {"duration": 15, "dialogue": "先把本次项目讲清楚，再决定要不要来体验。"},
            ],
        }
        scored = score_script_candidate(
            {
                "candidate_id": "thirty-second",
                "result": {"route_id": "pain_point", "script_json": script},
            },
            offer={},
            content_mode="boss_talk",
            scene_count=1,
            presenter_available=False,
        )

        self.assertTrue(scored["eligible"], scored["rejected_reasons"])

    def test_video_plan_accepts_native_total_and_rejects_invalid_shots(self):
        template = {"id": "native", "version": 1, "title": "原生模板"}
        profile = {"unit_price_720p": 0}
        content = {
            "content_mode": "ai_micro_story",
            "title": "AI 微剧情",
            "shots": [
                {"duration": 4, "dialogue": "第一拍"},
                {"duration": 4, "dialogue": "第二拍"},
                {"duration": 4, "dialogue": "第三拍"},
            ],
        }
        plan = build_video_plan(
            template,
            self.store,
            None,
            None,
            content,
            1,
            2,
            "2026-07-27T00:00:00+08:00",
            profile,
            target_duration=12,
            presenter_mode="generated",
        )
        self.assertEqual(plan["target_duration"], 12)
        self.assertEqual([shot["duration"] for shot in plan["shots"]], [4, 4, 4])

        invalid = {
            **content,
            "shots": [
                {"duration": 3, "dialogue": "太短"},
                {"duration": 4, "dialogue": "第二拍"},
                {"duration": 5, "dialogue": "第三拍"},
            ],
        }
        with self.assertRaisesRegex(ValueError, "4～15 秒"):
            build_video_plan(
                template,
                self.store,
                None,
                None,
                invalid,
                2,
                2,
                "2026-07-27T00:00:00+08:00",
                profile,
                target_duration=12,
                presenter_mode="generated",
            )

        mismatch = {
            **content,
            "shots": [
                {"duration": 4, "dialogue": "第一拍"},
                {"duration": 4, "dialogue": "第二拍"},
                {"duration": 5, "dialogue": "第三拍"},
            ],
        }
        with self.assertRaisesRegex(ValueError, "必须等于目标时长"):
            build_video_plan(
                template,
                self.store,
                None,
                None,
                mismatch,
                3,
                2,
                "2026-07-27T00:00:00+08:00",
                profile,
                target_duration=12,
                presenter_mode="generated",
            )

    def test_legacy_campaign_stays_replayable_without_content_mode(self):
        candidate = self.generate(None, 20, "none")
        script = candidate["script_json"]
        self.assertNotIn("content_mode", script)
        self.assertEqual(script["presenter_mode"], "none")
        self.assertEqual([shot["duration"] for shot in script["shots"]], [7, 7, 6])
        self.assertTrue(all(
            "source_intent" not in shot for shot in script["shots"]
        ))


if __name__ == "__main__":
    unittest.main()
