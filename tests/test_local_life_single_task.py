import copy
import unittest

from services.asset_plan_service import (
    build_asset_plan,
    normalize_asset_bindings,
)
from services.local_life_video_plan_service import (
    build_local_life_single_task_plan,
)
from services.massage_script_service import upgrade_massage_candidate
from services.seedance_prompt_service import (
    compile_local_life_seedance_video,
)


class LocalLifeSingleTaskTests(unittest.TestCase):
    def setUp(self):
        self.store = {
            "id": 7,
            "name": "武汉沐光推拿",
            "industry": "按摩推拿",
            "city": "武汉",
            "main_project": "50分钟传统推拿和90分钟精油SPA",
            "source_text": (
                "主要做50分钟传统推拿和90分钟精油SPA，环境干净，"
                "做项目时不会强推办卡。"
            ),
        }
        self.offer = {
            "name": "50分钟新客推拿99元",
            "source_text": "50分钟新客推拿99元，需提前预约。",
        }
        candidate = upgrade_massage_candidate(
            {
                "route_id": "massage_pain_seed",
                "direction_type": "顾客真实疑问",
                "direction_instruction": "用真实疑问建立到店兴趣",
                "title": "价格和体验直接问",
                "first_hook": "99元真能体验50分钟？",
                "core_selling_point": "当次团购事实与真实门店画面结合",
                "why_this_works": "先回应顾客最关心的问题",
                "target_audience": "第一次到店的顾客",
                "script_json": {
                    "script_id": "dynamic_single_task_example",
                    "duration_seconds": 15,
                    "dialogue_segments": [
                        {
                            "segment_id": "customer_question",
                            "speaker_role": "顾客画外音",
                            "visibility": "off_screen",
                            "exact_text": "99元，真能体验50分钟？",
                            "delivery": "直接、带一点惊讶",
                            "start_at_hint": 0,
                        },
                        {
                            "segment_id": "staff_answer",
                            "speaker_role": "门店工作人员",
                            "visibility": "on_screen",
                            "exact_text": "当然可以，想了解就来问问。",
                            "delivery": "自然、有欢迎感",
                            "start_at_hint": 3,
                        },
                    ],
                    "visual_beats": [
                        {
                            "beat_id": "question_beat",
                            "start_seconds": 0,
                            "end_seconds": 3,
                            "purpose": "第一秒建立疑问",
                            "visual": "工作人员在真实门店空间里抬头回应",
                            "primary_action": "人物听到问题后立即转向镜头",
                            "camera": "中景快速推近",
                            "dialogue_segment_ids": ["customer_question"],
                            "sound_continuity": "顾客声音来自画外",
                            "asset_requirement_ids": [
                                "speaker",
                                "room_wide",
                            ],
                        },
                        {
                            "beat_id": "answer_beat",
                            "start_seconds": 3,
                            "end_seconds": 8,
                            "purpose": "工作人员直接回答",
                            "visual": "工作人员在门店内自然回答",
                            "primary_action": "人物带笑点头并抬手示意",
                            "camera": "稳定中近景",
                            "dialogue_segment_ids": ["staff_answer"],
                            "sound_continuity": "工作人员原声连续",
                            "asset_requirement_ids": [
                                "speaker",
                                "room_wide",
                            ],
                        },
                        {
                            "beat_id": "detail_beat",
                            "start_seconds": 8,
                            "end_seconds": 12,
                            "purpose": "补充服务细节画面",
                            "visual": "切到门店现有服务细节",
                            "primary_action": "镜头沿细节轻移",
                            "camera": "近景横移",
                            "dialogue_segment_ids": [],
                            "sound_continuity": "延续自然环境声",
                            "asset_requirement_ids": ["service_detail"],
                        },
                        {
                            "beat_id": "closing_beat",
                            "start_seconds": 12,
                            "end_seconds": 15,
                            "purpose": "真实门店空间收尾",
                            "visual": "回到门店整体空间",
                            "primary_action": "镜头停稳结束",
                            "camera": "稳定中景",
                            "dialogue_segment_ids": [],
                            "sound_continuity": "保留人物尾音和环境声",
                            "asset_requirement_ids": ["room_wide"],
                        },
                    ],
                    "asset_requirements": {
                        "requirements": [
                            {
                                "requirement_id": "speaker",
                                "label": "本条出镜工作人员",
                                "purpose": "完成镜内回答",
                                "allowed_asset_kinds": ["person"],
                                "count": 1,
                                "required": True,
                                "used_by_visual_beats": [
                                    "question_beat",
                                    "answer_beat",
                                ],
                            },
                            {
                                "requirement_id": "room_wide",
                                "label": "本条真实门店空间",
                                "purpose": "建立并收回门店环境",
                                "allowed_asset_kinds": ["scene"],
                                "count": 1,
                                "required": True,
                                "used_by_visual_beats": [
                                    "question_beat",
                                    "answer_beat",
                                    "closing_beat",
                                ],
                            },
                            {
                                "requirement_id": "service_detail",
                                "label": "本条服务细节",
                                "purpose": "承接回答后的细节画面",
                                "allowed_asset_kinds": ["scene"],
                                "count": 1,
                                "required": True,
                                "used_by_visual_beats": ["detail_beat"],
                            },
                        ],
                        "selection_guidance": "按这条脚本实际需要选择三张参考素材",
                    },
                    "cta": "想了解就来问问。",
                    "fact_refs": ["current_campaign_offer"],
                    "risk_notes": [],
                },
            },
            presenter_mode="platform",
        )
        self.script = candidate["script_json"]
        self.asset_plan = build_asset_plan(
            self.script,
            selected_idea=candidate,
            video_goal="store_traffic",
            ad_kind="project",
            creation_mode="standard",
            presenter_preference="platform",
        )
        self.assets = [
            {
                "id": 11,
                "store_id": 7,
                "kind": "person",
                "name": "演示店员",
                "status": "normal",
                "is_platform_asset": True,
            },
            {
                "id": 12,
                "store_id": 7,
                "kind": "scene",
                "name": "包间全景",
                "status": "normal",
            },
            {
                "id": 13,
                "store_id": 7,
                "kind": "scene",
                "name": "毛巾细节",
                "status": "normal",
            },
        ]
        self.profile = {
            "id": "seedance-2.0",
            "model": "doubao-seedance-2-0-260128",
            "max_reference_images": 9,
            "unit_price_720p": 1.0,
        }

    def _bindings(self):
        return normalize_asset_bindings(
            self.asset_plan,
            [
                {"requirement_id": "speaker", "asset_id": 11},
                {"requirement_id": "room_wide", "asset_id": 12},
                {"requirement_id": "service_detail", "asset_id": 13},
            ],
            assets=self.assets,
            store_id=7,
            max_reference_images=9,
        )

    def test_selected_script_is_one_complete_fifteen_second_task(self):
        self.assertEqual(self.script["generation_mode"], "single_task")
        self.assertEqual(self.script["duration_seconds"], 15)
        self.assertEqual(len(self.script["shots"]), 1)
        self.assertEqual(self.script["subtitle_cues"], [])
        self.assertIsNone(self.script["bgm"]["track_id"])
        self.assertIn("99元，真能体验50分钟？", self.script["full_dialogue"])
        self.assertIn(
            "当然可以，想了解就来问问。",
            self.script["full_dialogue"],
        )
        self.assertEqual(
            [
                item["requirement_id"]
                for item in self.asset_plan["requirements"]
            ],
            ["speaker", "room_wide", "service_detail"],
        )

    def test_flat_frontend_bindings_compile_to_one_seedance_request(self):
        bindings = self._bindings()
        compilation = compile_local_life_seedance_video(
            self.script,
            self.asset_plan,
            bindings,
            self.profile,
        )
        self.assertEqual(len(compilation["requests"]), 1)
        self.assertEqual(compilation["requests"][0]["duration"], 15)
        self.assertEqual(compilation["postprocess_plan"], [])
        self.assertEqual(
            bindings["reference_asset_ids"],
            [11, 12, 13],
        )
        prompt = compilation["video_prompt"]
        self.assertIn(
            "第0帧直接进入首个动作或声音",
            prompt,
        )
        self.assertIn("不要生成字幕", prompt)
        self.assertIn("不添加背景音乐", prompt)
        self.assertIn("工作人员@图片1", prompt)
        self.assertIn("真实门店空间@图片2", prompt)

    def test_text_generated_people_compile_with_scene_references_only(self):
        script = copy.deepcopy(self.script)
        script["presenter_mode"] = "generated"
        for beat in script["visual_beats"]:
            beat["asset_requirement_ids"] = [
                item for item in beat["asset_requirement_ids"]
                if item != "speaker"
            ]
        asset_plan = copy.deepcopy(self.asset_plan)
        asset_plan["person"].update({
            "strategy": "generated_character",
            "level": "generated",
            "requirement": "unused",
        })
        asset_plan["requirements"] = [
            item for item in asset_plan["requirements"]
            if item["requirement_id"] != "speaker"
        ]
        bindings = normalize_asset_bindings(
            asset_plan,
            [
                {"requirement_id": "room_wide", "asset_id": 12},
                {"requirement_id": "service_detail", "asset_id": 13},
            ],
            assets=self.assets,
            store_id=7,
            max_reference_images=9,
        )

        compilation = compile_local_life_seedance_video(
            script,
            asset_plan,
            bindings,
            self.profile,
        )

        self.assertEqual(bindings["reference_asset_ids"], [12, 13])
        self.assertIn(
            "只生成锁定脚本和分镜明确需要的最少数量虚构成年人",
            compilation["video_prompt"],
        )
        self.assertIn("真人实拍纪实摄影", compilation["video_prompt"])
        self.assertIn("不代表动画或虚拟造型", compilation["video_prompt"])
        self.assertIn("不得共用同一张脸", compilation["video_prompt"])
        self.assertNotIn("参考图1是唯一人物", compilation["video_prompt"])

    def test_no_people_prompt_never_reintroduces_people_or_hands(self):
        script = copy.deepcopy(self.script)
        script["presenter_mode"] = "none"
        for segment in script["dialogue_segments"]:
            segment["visibility"] = "voice_over"
        for beat in script["visual_beats"]:
            beat["asset_requirement_ids"] = [
                requirement_id
                for requirement_id in beat["asset_requirement_ids"]
                if requirement_id != "speaker"
            ]
            beat["visual"] = "真实门店空间与毛巾细节"
            beat["primary_action"] = "镜头沿空间完成一次稳定移动"
        asset_plan = copy.deepcopy(self.asset_plan)
        asset_plan["person"].update({
            "strategy": "no_people",
            "level": "none",
            "requirement": "unused",
        })
        asset_plan["requirements"] = [
            item for item in asset_plan["requirements"]
            if item["requirement_id"] != "speaker"
        ]
        bindings = normalize_asset_bindings(
            asset_plan,
            [
                {"requirement_id": "room_wide", "asset_id": 12},
                {"requirement_id": "service_detail", "asset_id": 13},
            ],
            assets=self.assets,
            store_id=7,
            max_reference_images=9,
        )

        compilation = compile_local_life_seedance_video(
            script,
            asset_plan,
            bindings,
            self.profile,
        )
        prompt = compilation["video_prompt"]

        self.assertIn("全程无人出镜", prompt)
        self.assertIn("所有台词只用画外音", prompt)
        self.assertIn("空间和物品保持原位", prompt)
        self.assertNotIn("镜内原声", prompt)
        self.assertNotIn("店员的两只手", prompt)
        self.assertNotIn("肤色自然", prompt)

        camera_reveal_script = copy.deepcopy(script)
        camera_reveal_script["visual_beats"][0]["visual"] = (
            "毛巾细节向项目房完整空间展开"
        )
        camera_reveal_script["visual_beats"][0]["primary_action"] = (
            "镜头从毛巾细节快速拉回完整空间"
        )
        camera_reveal = compile_local_life_seedance_video(
            camera_reveal_script,
            asset_plan,
            bindings,
            self.profile,
        )
        self.assertIn("镜头从毛巾细节快速拉回完整空间", camera_reveal["video_prompt"])

        invalid_script = copy.deepcopy(script)
        invalid_script["visual_beats"][0]["visual"] = "毛巾被展开并铺到床面"
        invalid_script["visual_beats"][0]["primary_action"] = (
            "毛巾从折叠状态展开并落到床面"
        )
        with self.assertRaisesRegex(
            ValueError,
            "no_people 分镜包含需要人物操作的服务动作",
        ):
            compile_local_life_seedance_video(
                invalid_script,
                asset_plan,
                bindings,
                self.profile,
            )

    def test_generated_story_frame_preserves_distinct_people_without_clones(self):
        script = copy.deepcopy(self.script)
        for beat in script["visual_beats"]:
            beat["asset_requirement_ids"] = [
                "generated_story_frame" if item == "speaker" else item
                for item in beat["asset_requirement_ids"]
            ]
        asset_plan = copy.deepcopy(self.asset_plan)
        asset_plan["person"]["strategy"] = "generated_character"
        for requirement in asset_plan["requirements"]:
            if requirement["requirement_id"] == "speaker":
                requirement.update({
                    "requirement_id": "generated_story_frame",
                    "label": "AI 剧情参考画面",
                    "purpose": "固定宝妈与产康师的角色关系",
                    "allowed_asset_kinds": ["scene"],
                })
        assets = copy.deepcopy(self.assets)
        assets[0].update({
            "kind": "scene",
            "name": "宝妈与产康师剧情参考",
            "asset_origin": "ai_generated",
            "reference_role": "generated_story_frame",
            "contains_generated_person": True,
        })
        bindings = normalize_asset_bindings(
            asset_plan,
            [
                {"requirement_id": "generated_story_frame", "asset_id": 11},
                {"requirement_id": "room_wide", "asset_id": 12},
                {"requirement_id": "service_detail", "asset_id": 13},
            ],
            assets=assets,
            store_id=7,
            max_reference_images=9,
        )

        compilation = compile_local_life_seedance_video(
            script,
            asset_plan,
            bindings,
            self.profile,
        )
        prompt = compilation["video_prompt"]

        self.assertIn("已经确认的虚构人物组合", prompt)
        self.assertIn("不得共用同一张脸或复制成克隆人", prompt)
        self.assertIn("禁止把同一张脸复制给多人", prompt)
        self.assertNotIn("不得新增第二人物", prompt)

        plan = build_local_life_single_task_plan(
            plan_id=19,
            user_id=3,
            store=self.store,
            template={"id": "local-life", "version": 1},
            script_json=self.script,
            asset_plan=self.asset_plan,
            asset_bindings=bindings,
            assets=self.assets,
            model_profile=self.profile,
            compilation=compilation,
            timestamp="2026-07-30T12:00:00+08:00",
        )
        self.assertEqual(plan["generation_mode"], "single_task")
        self.assertEqual(plan["postprocess_mode"], "provider_passthrough")
        self.assertEqual(plan["edit_plan"], None)
        self.assertEqual(len(plan["shots"]), 1)
        self.assertEqual(
            plan["shots"][0]["reference_assets"],
            [11, 12, 13],
        )

    def test_model_reference_limit_is_the_only_count_ceiling(self):
        with self.assertRaisesRegex(ValueError, "最多支持 2 张"):
            normalize_asset_bindings(
                self.asset_plan,
                [
                    {"requirement_id": "speaker", "asset_id": 11},
                    {"requirement_id": "room_wide", "asset_id": 12},
                    {"requirement_id": "service_detail", "asset_id": 13},
                ],
                assets=self.assets,
                store_id=7,
                max_reference_images=2,
            )

    def test_concrete_scene_fact_only_accepts_its_source_asset(self):
        script = copy.deepcopy(self.script)
        for requirement in script["asset_requirements"]["requirements"]:
            if requirement["requirement_id"] == "room_wide":
                requirement["evidence_asset_ids"] = [12]
        plan = build_asset_plan(
            script,
            selected_idea={},
            video_goal="store_traffic",
            ad_kind="project",
            creation_mode="standard",
            presenter_preference="platform",
        )
        room_requirement = next(
            item for item in plan["requirements"]
            if item["requirement_id"] == "room_wide"
        )
        self.assertEqual(room_requirement["evidence_asset_ids"], [12])
        with self.assertRaisesRegex(ValueError, "具体门店事实"):
            normalize_asset_bindings(
                plan,
                [
                    {"requirement_id": "speaker", "asset_id": 11},
                    {"requirement_id": "room_wide", "asset_id": 13},
                    {"requirement_id": "service_detail", "asset_id": 12},
                ],
                assets=self.assets,
                store_id=7,
                max_reference_images=9,
            )

    def test_plan_interaction_metadata_comes_from_selected_script(self):
        script = copy.deepcopy(self.script)
        script["dialogue_segments"] = [
            {
                "segment_id": "narration",
                "speaker_role": "体验者旁白",
                "visibility": "voice_over",
                "exact_text": "下班以后，我只想安静放松一会儿。",
                "delivery": "松弛、轻声",
                "start_at_hint": 0,
            },
        ]
        script["full_dialogue"] = script["dialogue_segments"][0][
            "exact_text"
        ]
        script["visual_beats"] = [
            {
                "beat_id": "arrival",
                "start_seconds": 0,
                "end_seconds": 6,
                "visual": "晚间灯光下的真实门店入口",
                "primary_action": "镜头跟随脚步进入门店",
            },
            {
                "beat_id": "relax",
                "start_seconds": 6,
                "end_seconds": 15,
                "visual": "整洁包间和已经备好的毛巾",
                "primary_action": "暖光扫过床铺与毛巾细节",
            },
        ]
        bindings = self._bindings()
        compilation = compile_local_life_seedance_video(
            self.script,
            self.asset_plan,
            bindings,
            self.profile,
        )

        plan = build_local_life_single_task_plan(
            plan_id=20,
            user_id=3,
            store=self.store,
            template={"id": "local-life", "version": 1},
            script_json=script,
            asset_plan=self.asset_plan,
            asset_bindings=bindings,
            assets=self.assets,
            model_profile=self.profile,
            compilation=compilation,
            timestamp="2026-07-30T12:00:00+08:00",
        )

        shot = plan["shots"][0]
        self.assertEqual(
            shot["voice_role"],
            "体验者旁白（旁白，松弛、轻声）",
        )
        self.assertEqual(
            shot["character_action"],
            (
                "0-6秒：镜头跟随脚步进入门店；"
                "6-15秒：暖光扫过床铺与毛巾细节"
            ),
        )
        self.assertEqual(
            shot["visual"],
            (
                "0-6秒：晚间灯光下的真实门店入口；"
                "6-15秒：整洁包间和已经备好的毛巾"
            ),
        )
        self.assertNotIn("顾客", shot["voice_role"])
        self.assertNotIn("店员", shot["voice_role"])


if __name__ == "__main__":
    unittest.main()
