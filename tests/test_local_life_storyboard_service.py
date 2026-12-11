import copy
import json
import re
import unittest
from unittest import mock

from services.local_life_storyboard_service import (
    STORYBOARD_VERSION,
    StoryboardGenerationError,
    _compact_selected_script,
    _fallback_primary_actions,
    _fallback_visuals_and_purposes,
    _guaranteed_shot_timing,
    _script_visual_rows,
    generate_local_life_storyboard,
    is_anonymous_customer_partial,
    preflight_local_life_execution,
    preflight_local_life_script,
    script_allows_anonymous_customer_partial,
    storyboard_system_prompt,
    validate_local_life_storyboard,
)
from services.local_life_video_plan_service import (
    build_local_life_single_task_plan,
)
from services.seedance_prompt_service import (
    compile_local_life_seedance_video,
)


class LocalLifeStoryboardServiceTests(unittest.TestCase):
    def setUp(self):
        self.script = {
            "schema_version": 3,
            "generation_mode": "single_task",
            "duration_seconds": 15,
            "full_dialogue": (
                "99元，真能按50分钟？\n"
                "当然可以！新客团购包含50分钟传统推拿，提前预约就好。"
            ),
            "dialogue_segments": [
                {
                    "segment_id": "customer_question",
                    "speaker_role": "顾客画外音",
                    "visibility": "off_screen",
                    "exact_text": "99元，真能按50分钟？",
                    "delivery": "直接、带一点惊讶",
                },
                {
                    "segment_id": "staff_answer",
                    "speaker_role": "门店工作人员",
                    "visibility": "on_screen",
                    "exact_text": (
                        "当然可以！新客团购包含50分钟传统推拿，"
                        "提前预约就好。"
                    ),
                    "delivery": "先爽快回应，再有欢迎感地收口",
                },
            ],
            "visual_beats": [
                {
                    "beat_id": "rough_1",
                    "start_seconds": 0,
                    "end_seconds": 5,
                    "purpose": "粗粒度互动",
                    "visual": "工作人员回应",
                    "primary_action": "人物转头",
                    "camera": "中景",
                    "dialogue_segment_ids": [
                        "customer_question",
                        "staff_answer",
                    ],
                    "asset_requirement_ids": ["speaker", "room_wide"],
                    "sound_continuity": "原声连续",
                },
                {
                    "beat_id": "rough_2",
                    "start_seconds": 5,
                    "end_seconds": 15,
                    "purpose": "粗粒度证据",
                    "visual": "服务细节和门店空间",
                    "primary_action": "准备毛巾",
                    "camera": "近景",
                    "dialogue_segment_ids": [],
                    "asset_requirement_ids": [
                        "service_detail",
                        "room_wide",
                    ],
                    "sound_continuity": "自然环境声",
                },
            ],
            "creative": {"title": "99元真能按50分钟"},
        }
        self.asset_plan = {
            "requirements": [
                {
                    "requirement_id": "speaker",
                    "label": "出镜门店工作人员",
                    "purpose": "回应顾客问题并完成口播",
                    "allowed_asset_kinds": ["person"],
                    "count": 1,
                    "required": True,
                },
                {
                    "requirement_id": "room_wide",
                    "label": "真实门店包间",
                    "purpose": "承载人物回应和环境证据",
                    "allowed_asset_kinds": ["scene"],
                    "count": 1,
                    "required": True,
                },
                {
                    "requirement_id": "service_detail",
                    "label": "毛巾与铺床细节",
                    "purpose": "承接服务准备细节",
                    "allowed_asset_kinds": ["scene"],
                    "count": 1,
                    "required": True,
                },
            ],
        }
        self.bindings = {
            "confirmed": True,
            "reference_asset_ids": [11, 12, 13],
            "bindings": [
                {
                    "reference_index": 1,
                    "requirement_id": "speaker",
                    "asset_id": 11,
                    "kind": "person",
                    "label": "出镜门店工作人员",
                    "purpose": "回应顾客问题并完成口播",
                },
                {
                    "reference_index": 2,
                    "requirement_id": "room_wide",
                    "asset_id": 12,
                    "kind": "scene",
                    "label": "真实门店包间",
                    "purpose": "承载人物回应和环境证据",
                },
                {
                    "reference_index": 3,
                    "requirement_id": "service_detail",
                    "asset_id": 13,
                    "kind": "scene",
                    "label": "毛巾与铺床细节",
                    "purpose": "承接服务准备细节",
                },
            ],
        }
        self.assets = [
            {
                "id": 11,
                "store_id": 7,
                "kind": "person",
                "name": "演示店员",
                "description": "门店工作人员，绿色工作服",
                "is_platform_asset": True,
            },
            {
                "id": 12,
                "store_id": 7,
                "kind": "scene",
                "name": "包间全景",
                "description": "暖色木质包间，有整洁床铺",
            },
            {
                "id": 13,
                "store_id": 7,
                "kind": "scene",
                "name": "毛巾细节",
                "description": "折叠毛巾与床铺局部",
            },
        ]
        self.profile = {
            "id": "seedance-2.0",
            "model": "doubao-seedance-2-0-260128",
            "max_reference_images": 9,
            "unit_price_720p": 1.0,
        }
        self.storyboard = {
            "duration_seconds": 15,
            "dialogue_phrases": [
                {
                    "phrase_id": "p1",
                    "segment_id": "customer_question",
                    "exact_text": "99元，真能按50分钟？",
                },
                {
                    "phrase_id": "p2",
                    "segment_id": "staff_answer",
                    "exact_text": "当然可以！",
                },
                {
                    "phrase_id": "p3",
                    "segment_id": "staff_answer",
                    "exact_text": "新客团购包含50分钟传统推拿，",
                },
                {
                    "phrase_id": "p4",
                    "segment_id": "staff_answer",
                    "exact_text": "提前预约",
                },
                {
                    "phrase_id": "p5",
                    "segment_id": "staff_answer",
                    "exact_text": "就好。",
                },
            ],
            "shots": [
                {
                    "shot_id": "shot_1",
                    "start_seconds": 0,
                    "end_seconds": 2.6,
                    "purpose": "画外问题打断准备动作",
                    "visual": (
                        "工作人员正整理毛巾，听到镜头外问题后"
                        "手上动作停住并抬眼"
                    ),
                    "primary_action": "双手停住，视线迅速转向声音方向",
                    "camera": {
                        "shot_size": "中近景",
                        "angle": "平视侧前方",
                        "composition": "人物居右，左侧留出声音方向",
                        "movement": "短促推近",
                        "focus": "从手部动作转到人物眼神",
                    },
                    "reference_requirement_ids": [
                        "speaker",
                        "room_wide",
                    ],
                    "visible_person_requirement_ids": ["speaker"],
                    "dialogue_phrase_ids": ["p1"],
                    "sound_continuity": "顾客声音来自画外",
                    "transition": "hard_cut",
                },
                {
                    "shot_id": "shot_2",
                    "start_seconds": 2.6,
                    "end_seconds": 5.3,
                    "purpose": "人物爽快回应",
                    "visual": "工作人员笑意起来，正面看向镜头回答",
                    "primary_action": "眉眼放松并利落点头",
                    "camera": {
                        "shot_size": "近景",
                        "angle": "轻微仰角正面",
                        "composition": "人物面部与上半身居中",
                        "movement": "手持微跟",
                        "focus": "人物表情和口型",
                    },
                    "reference_requirement_ids": [
                        "speaker",
                        "room_wide",
                    ],
                    "visible_person_requirement_ids": ["speaker"],
                    "dialogue_phrase_ids": ["p2"],
                    "sound_continuity": "工作人员原声开始",
                    "transition": "hard_cut",
                },
                {
                    "shot_id": "shot_3",
                    "start_seconds": 5.3,
                    "end_seconds": 8.9,
                    "purpose": "用准备细节证明服务项目",
                    "visual": "干净毛巾被展开并顺势铺到床面",
                    "primary_action": "毛巾从折叠状态展开并落到床面",
                    "camera": {
                        "shot_size": "手部特写",
                        "angle": "俯拍四十五度",
                        "composition": "毛巾运动轨迹斜穿画面",
                        "movement": "快速下压跟随",
                        "focus": "毛巾展开的边缘和床面",
                    },
                    "reference_requirement_ids": ["service_detail"],
                    "visible_person_requirement_ids": [],
                    "dialogue_phrase_ids": ["p3"],
                    "sound_continuity": "同一人物原声跨切后声音连续播放",
                    "transition": "match_cut",
                },
                {
                    "shot_id": "shot_4",
                    "start_seconds": 8.9,
                    "end_seconds": 12.2,
                    "purpose": "补充预约规则",
                    "visual": "工作人员从床边侧身走向包间门口并回头",
                    "primary_action": "走出两步后回头抬手示意",
                    "camera": {
                        "shot_size": "全身中景",
                        "angle": "门口斜侧方",
                        "composition": "门框形成前景，人物沿纵深移动",
                        "movement": "侧向短跟",
                        "focus": "人物行进和回头动作",
                    },
                    "reference_requirement_ids": [
                        "speaker",
                        "room_wide",
                    ],
                    "visible_person_requirement_ids": ["speaker"],
                    "dialogue_phrase_ids": ["p4"],
                    "sound_continuity": "人物原声从细节镜头自然接回",
                    "transition": "hard_cut",
                },
                {
                    "shot_id": "shot_5",
                    "start_seconds": 12.2,
                    "end_seconds": 15,
                    "purpose": "用欢迎动作自然收口",
                    "visual": "工作人员在门口侧身让出包间空间，带笑看向镜头",
                    "primary_action": "手臂从身侧抬起并完成邀请手势",
                    "camera": {
                        "shot_size": "广角中景",
                        "angle": "平视门外向内",
                        "composition": "人物居左，包间纵深完整露出",
                        "movement": "轻快拉远",
                        "focus": "从邀请手势转到完整包间",
                    },
                    "reference_requirement_ids": [
                        "speaker",
                        "room_wide",
                    ],
                    "visible_person_requirement_ids": ["speaker"],
                    "dialogue_phrase_ids": ["p5"],
                    "sound_continuity": "尾字落在邀请手势完成时",
                    "transition": "action_end",
                },
            ],
        }

    def _validate(self, storyboard=None):
        return validate_local_life_storyboard(
            storyboard or self.storyboard,
            self.script,
            self.asset_plan,
            self.bindings,
            self.assets,
            self.profile,
        )

    def _generated_character_case(self, *, customer_in_script=True):
        script = copy.deepcopy(self.script)
        script["presenter_mode"] = "generated"
        script["visual_beats"][0]["visual"] = (
            "虚构顾客坐在包间内看向虚构员工"
            if customer_in_script else
            "虚构员工听到镜头外问题后回应"
        )
        script["visual_beats"][0]["primary_action"] = "员工停下整理动作并抬眼"

        asset_plan = {
            "generation_mode": "single_task",
            "person": {
                "strategy": "generated_character",
                "level": "generated",
                "requirement": "unused",
            },
            "requirements": copy.deepcopy(
                self.asset_plan["requirements"][1:]
            ),
        }
        asset_plan["requirements"][1]["allowed_asset_kinds"] = [
            "product"
        ]
        bindings = {
            "confirmed": True,
            "reference_asset_ids": [12, 13],
            "bindings": copy.deepcopy(self.bindings["bindings"][1:]),
        }
        for index, binding in enumerate(bindings["bindings"], 1):
            binding["reference_index"] = index
        bindings["bindings"][1]["kind"] = "product"
        assets = copy.deepcopy(self.assets[1:])
        assets[1]["kind"] = "product"

        storyboard = copy.deepcopy(self.storyboard)
        for shot in storyboard["shots"]:
            shot["reference_requirement_ids"] = [
                requirement_id
                for requirement_id in shot["reference_requirement_ids"]
                if requirement_id != "speaker"
            ]
            shot["visible_person_requirement_ids"] = []
        storyboard["shots"][0]["visual"] = (
            "AI生成的虚构顾客坐在包间内看向虚构员工，"
            "员工停下整理动作"
        )
        storyboard["shots"][0]["primary_action"] = "员工停下动作并抬眼"
        return script, asset_plan, bindings, assets, storyboard

    def test_confirmed_visual_brief_enters_storyboard_visual_rows(self):
        script = copy.deepcopy(self.script)
        script["source_visual_requirements"] = (
            "保留真实门店感，加入东方神话的祥云和金色光影"
        )

        self.assertIn(
            script["source_visual_requirements"],
            _script_visual_rows(script),
        )

    def test_generated_character_uses_text_people_and_bound_scene_references(self):
        script, asset_plan, bindings, assets, storyboard = (
            self._generated_character_case()
        )

        normalized = validate_local_life_storyboard(
            storyboard,
            script,
            asset_plan,
            bindings,
            assets,
            self.profile,
        )

        self.assertIn("generated_character", storyboard_system_prompt())
        self.assertIn(
            "visible_person_requirement_ids` 必须为空数组",
            storyboard_system_prompt(),
        )
        self.assertIn("真人写实摄影风格", storyboard_system_prompt())
        self.assertIn("虚构顾客", normalized["shots"][0]["visual"])
        self.assertTrue(all(
            shot["visible_person_requirement_ids"] == []
            for shot in normalized["shots"]
        ))
        self.assertTrue(all(
            set(shot["reference_requirement_ids"])
            <= {"room_wide", "service_detail"}
            for shot in normalized["shots"]
        ))
        self.assertEqual(
            {item["asset_id"] for item in bindings["bindings"]},
            {12, 13},
        )
        self.assertEqual({item["kind"] for item in assets}, {"scene", "product"})

        compilation = compile_local_life_seedance_video(
            script,
            asset_plan,
            bindings,
            self.profile,
            storyboard=normalized,
            bound_assets=assets,
        )
        prompt = compilation["video_prompt"]
        self.assertIn("真人实拍纪实摄影", prompt)
        self.assertIn("产后女性不得出现孕肚", prompt)
        self.assertIn("不代表动画或虚拟造型", prompt)
        self.assertIn(
            "出镜：文字生成的虚构真人清晰出镜（无人物参考图）",
            prompt,
        )
        self.assertIn(
            "声音：镜内原声（门店工作人员",
            prompt,
        )
        self.assertNotIn(
            "出镜：没有人物主体｜主体：虚构顾客",
            prompt,
        )
        self.assertNotIn("AI生成的虚构顾客", prompt)
        self.assertIn("真人实拍画面中的虚构顾客", prompt)

    def test_generated_character_rejects_unrequested_role_and_person_ids(self):
        script, asset_plan, bindings, assets, storyboard = (
            self._generated_character_case(customer_in_script=False)
        )
        with self.assertRaisesRegex(ValueError, "脚本未要求的虚构顾客"):
            validate_local_life_storyboard(
                storyboard,
                script,
                asset_plan,
                bindings,
                assets,
                self.profile,
            )

        script, asset_plan, bindings, assets, storyboard = (
            self._generated_character_case()
        )
        storyboard["shots"][0]["visible_person_requirement_ids"] = [
            "room_wide"
        ]
        with self.assertRaisesRegex(
            ValueError,
            "visible_person_requirement_ids 必须为空",
        ):
            validate_local_life_storyboard(
                storyboard,
                script,
                asset_plan,
                bindings,
                assets,
                self.profile,
            )

    def test_no_people_does_not_inherit_generated_character_exception(self):
        script, asset_plan, bindings, assets, storyboard = (
            self._generated_character_case()
        )
        asset_plan["person"]["strategy"] = "no_people"
        with self.assertRaisesRegex(ValueError, "no_people 模式下出现了人物"):
            validate_local_life_storyboard(
                storyboard,
                script,
                asset_plan,
                bindings,
                assets,
                self.profile,
            )

    def test_generation_receives_compact_prompt_without_slow_thinking(self):
        captured = {}

        def fake_chat(messages, **kwargs):
            captured["messages"] = copy.deepcopy(messages)
            captured["kwargs"] = copy.deepcopy(kwargs)
            return (
                json.dumps(self.storyboard, ensure_ascii=False),
                {"provider": "test", "model": "director-test"},
            )

        self.script["fact_table"] = [
            {"fact_id": f"unused_{index}", "value": "不应发送给分镜导演"}
            for index in range(20)
        ]
        self.script["delivery_v2"] = {
            "legacy_projection": "不应发送给分镜导演"
        }
        script_snapshot = copy.deepcopy(self.script)
        with mock.patch(
            "services.local_life_storyboard_service.chat_json",
            side_effect=fake_chat,
        ), mock.patch(
            "services.local_life_storyboard_service.last_call",
            return_value={"request_id": "req_storyboard_1"},
        ):
            result = generate_local_life_storyboard(
                self.script,
                self.asset_plan,
                self.bindings,
                self.assets,
                self.profile,
            )

        self.assertEqual(
            storyboard_system_prompt(),
            captured["messages"][0]["content"],
        )
        self.assertIn(
            "`locked_dialogue` 是唯一台词真源",
            captured["messages"][0]["content"],
        )
        self.assertIn(
            "这些段间换行不是口播内容",
            captured["messages"][0]["content"],
        )
        self.assertIn(
            "镜头秒数 × 5.5 + 1",
            captured["messages"][0]["content"],
        )
        self.assertIn(
            '"rough_visual_beats_are_final_timing": false',
            captured["messages"][1]["content"],
        )
        self.assertLess(len(captured["messages"][0]["content"]), 4000)
        self.assertEqual(captured["kwargs"]["thinking_type"], "disabled")
        self.assertEqual(captured["kwargs"]["timeout_seconds"], 90)
        self.assertEqual(captured["kwargs"]["max_attempts"], 1)
        self.assertEqual(captured["kwargs"]["total_timeout_seconds"], 100)
        self.assertNotIn("fact_table", captured["messages"][1]["content"])
        self.assertNotIn("delivery_v2", captured["messages"][1]["content"])
        self.assertIn("演示店员", captured["messages"][1]["content"])
        self.assertIn("毛巾细节", captured["messages"][1]["content"])
        self.assertEqual(self.script, script_snapshot)
        self.assertEqual(result["storyboard_version"], STORYBOARD_VERSION)
        self.assertEqual(
            result["locked_dialogue"],
            "".join(
                item["exact_text"]
                for item in self.script["dialogue_segments"]
            ),
        )
        self.assertNotIn("\n", result["locked_dialogue"])
        self.assertEqual(
            result["generation_strategy"]["id"],
            "local-life-storyboard-director",
        )
        self.assertFalse(result["diagnostic"]["repair_used"])

    def test_compact_director_input_keeps_locked_visual_grammar(self):
        script = copy.deepcopy(self.script)
        script["visual_route"] = {
            "visual_route_id": "staff_action_chain",
            "name": "店员专业判断",
            "visual_grammar_id": "staff_professional_judgment",
            "event_types": ["观察确认", "选择准备", "方式切换"],
            "diversity_rule": "不能把三个节拍都写成双手按压",
        }

        compact = _compact_selected_script(script)

        self.assertEqual(compact["visual_route"], script["visual_route"])
        self.assertNotIn("fact_table", compact)

    def test_local_fallback_uses_three_different_visual_grammars(self):
        components = ["精油经络开穴", "手工三伏专用艾灸"]
        rough_beats = [
            {
                "beat_id": "rough_1",
                "purpose": "开场",
                "visual": "同一服务位",
                "primary_action": "动作开始",
            },
            {
                "beat_id": "rough_2",
                "purpose": "中段",
                "visual": "同一服务位",
                "primary_action": "动作推进",
            },
            {
                "beat_id": "rough_3",
                "purpose": "结尾",
                "visual": "同一服务位",
                "primary_action": "动作结束",
            },
        ]
        source_indices = [0, 0, 1, 1, 2]

        route_results = {}
        for route_id in (
            "customer_state_change",
            "staff_action_chain",
            "offer_component_handoff",
        ):
            actions = _fallback_primary_actions(
                rough_beats, components, route_id,
            )
            visuals, purposes = _fallback_visuals_and_purposes(
                rough_beats, source_indices, components, route_id,
            )
            route_results[route_id] = " ".join((*actions, *visuals, *purposes))

        self.assertIn("办公桌", route_results["customer_state_change"])
        self.assertIn("键盘", route_results["customer_state_change"])
        self.assertIn("迎接", route_results["staff_action_chain"])
        self.assertIn("送别", route_results["staff_action_chain"])
        self.assertIn("进入门店", route_results["offer_component_handoff"])
        self.assertIn("随身物品", route_results["offer_component_handoff"])
        self.assertEqual(len(set(route_results.values())), 3)

    def test_invalid_board_uses_local_fallback_without_second_model_call(self):
        invalid = copy.deepcopy(self.storyboard)
        invalid["dialogue_phrases"][0]["exact_text"] = "改写后的问题\n"
        calls = []

        def fake_chat(messages, **kwargs):
            calls.append(copy.deepcopy(messages))
            return (
                json.dumps(invalid, ensure_ascii=False),
                {"provider": "test", "model": "director-test"},
            )

        script_snapshot = copy.deepcopy(self.script)
        with mock.patch(
            "services.local_life_storyboard_service.chat_json",
            side_effect=fake_chat,
        ), mock.patch(
            "services.local_life_storyboard_service.last_call",
            return_value={},
        ):
            result = generate_local_life_storyboard(
                self.script,
                self.asset_plan,
                self.bindings,
                self.assets,
                self.profile,
            )

        self.assertEqual(len(calls), 1)
        self.assertEqual(result["diagnostic"]["attempt_count"], 1)
        self.assertTrue(result["diagnostic"]["repair_used"])
        self.assertTrue(result["diagnostic"]["fallback_used"])
        self.assertEqual(len(result["shots"]), 5)
        self.assertEqual(
            result["locked_dialogue"],
            "".join(
                item["exact_text"]
                for item in self.script["dialogue_segments"]
            ),
        )
        self.assertEqual(self.script, script_snapshot)

    def test_static_model_shot_is_repaired_without_discarding_storyboard(self):
        storyboard = copy.deepcopy(self.storyboard)
        storyboard["shots"][2]["visual"] = (
            "同一服务位的热敷包保持静止，整体画面稳定"
        )
        storyboard["shots"][2]["primary_action"] = (
            "热敷包保持静止，整体画面稳定"
        )
        calls = []

        def fake_chat(messages, **kwargs):
            calls.append(copy.deepcopy(messages))
            return (
                json.dumps(storyboard, ensure_ascii=False),
                {"provider": "test", "model": "director-test"},
            )

        with mock.patch(
            "services.local_life_storyboard_service.chat_json",
            side_effect=fake_chat,
        ), mock.patch(
            "services.local_life_storyboard_service.last_call",
            return_value={},
        ):
            result = generate_local_life_storyboard(
                self.script,
                self.asset_plan,
                self.bindings,
                self.assets,
                self.profile,
            )

        self.assertEqual(len(calls), 1)
        self.assertTrue(
            result["diagnostic"]["localized_content_repaired"],
            result["diagnostic"],
        )
        self.assertFalse(result["diagnostic"]["fallback_used"])
        self.assertEqual(
            [shot["shot_id"] for shot in result["shots"]],
            [shot["shot_id"] for shot in storyboard["shots"]],
        )
        self.assertIn("完成覆盖", result["shots"][2]["primary_action"])
        self.assertNotIn("保持静止", result["shots"][2]["visual"])

    def test_customer_state_route_falls_back_with_staff_and_scene_bindings(self):
        script = {
            "duration_seconds": 15,
            "fact_table": [
                {
                    "fact_id": "current_campaign_component_1",
                    "source": "current_campaign_component",
                    "value": "10分钟精油经络开穴",
                },
                {
                    "fact_id": "current_campaign_component_2",
                    "source": "current_campaign_component",
                    "value": "20分钟手工三伏专用艾灸",
                },
            ],
            "dialogue_segments": [
                {
                    "segment_id": "hook",
                    "speaker_role": "画外音",
                    "visibility": "voice_over",
                    "exact_text": "坐一天肩颈硬得转不动？",
                },
                {
                    "segment_id": "body",
                    "speaker_role": "画外音",
                    "visibility": "voice_over",
                    "exact_text": (
                        "十分钟精油经络开穴加二十分钟手工三伏专用艾灸"
                        "只要九十九元"
                    ),
                },
                {
                    "segment_id": "cta",
                    "speaker_role": "画外音",
                    "visibility": "voice_over",
                    "exact_text": "先过来问问适合不适合，再预约体验",
                },
            ],
            "visual_beats": [
                {
                    "beat_id": "customer_trigger",
                    "purpose": "先看见顾客身体状态",
                    "visual": "匿名成年顾客只露肩颈和背影，尝试轻缓转颈",
                    "primary_action": "顾客从尝试转动肩颈到动作受限",
                    "asset_requirement_ids": ["store_scene"],
                },
                {
                    "beat_id": "customer_service",
                    "purpose": "形成连续服务过程",
                    "visual": "同一位顾客保持在画面内，店员从接触肩背开始服务",
                    "primary_action": "接触、按压、同向移动、松开连续发生",
                    "asset_requirement_ids": [
                        "reference_person", "store_scene",
                    ],
                },
                {
                    "beat_id": "customer_payoff",
                    "purpose": "回到顾客身上完成结果动作",
                    "visual": "顾客缓慢转动肩颈并自然放下肩部，店员手部退出",
                    "primary_action": "顾客完成一次转颈和落肩动作",
                    "asset_requirement_ids": [
                        "reference_person", "store_scene",
                    ],
                },
            ],
        }
        plan = {
            "requirements": [
                {
                    "requirement_id": "reference_person",
                    "label": "出镜店员或店长",
                    "purpose": "只用于店员服务画面",
                    "allowed_asset_kinds": ["person"],
                    "required": True,
                },
                {
                    "requirement_id": "store_scene",
                    "label": "真实门店场景",
                    "purpose": "承载同一服务过程",
                    "allowed_asset_kinds": ["scene"],
                    "required": True,
                },
            ],
            "person": {"strategy": "brand_person"},
        }
        bindings = {
            "confirmed": True,
            "bindings": [
                {
                    "reference_index": 1,
                    "requirement_id": "reference_person",
                    "asset_id": 11,
                    "kind": "person",
                },
                {
                    "reference_index": 2,
                    "requirement_id": "store_scene",
                    "asset_id": 12,
                    "kind": "scene",
                },
            ],
        }
        calls = []

        def fake_chat(messages, **kwargs):
            calls.append(copy.deepcopy(messages))
            return "{}", {"provider": "test", "model": "director-test"}

        with mock.patch(
            "services.local_life_storyboard_service.chat_json",
            side_effect=fake_chat,
        ), mock.patch(
            "services.local_life_storyboard_service.last_call",
            return_value={},
        ):
            result = generate_local_life_storyboard(
                script,
                plan,
                bindings,
                self.assets[:2],
                self.profile,
            )

        self.assertEqual(len(calls), 1)
        self.assertTrue(result["diagnostic"]["fallback_used"])
        self.assertEqual(len(result["shots"]), 5)
        self.assertEqual(
            {item for shot in result["shots"] for item in shot[
                "reference_requirement_ids"
            ]},
            {"reference_person", "store_scene"},
        )
        self.assertIn("顾客", result["shots"][-1]["visual"])
        visual_text = " ".join(
            shot["visual"] for shot in result["shots"]
        )
        self.assertIn("精油经络开穴", visual_text)
        self.assertNotIn("手工三伏专用艾灸", visual_text)
        self.assertIn("办公桌边", visual_text)
        self.assertIn("双手离开键盘", visual_text)
        self.assertEqual(
            [shot["scene_mode"] for shot in result["shots"]],
            [
                "generated_life_context",
                "generated_life_context",
                "store_reference",
                "generated_life_context",
                "generated_life_context",
            ],
        )
        self.assertTrue(all(
            not shot["reference_requirement_ids"]
            for index, shot in enumerate(result["shots"])
            if index != 2
        ))
        self.assertEqual(
            len({shot["visual"] for shot in result["shots"][1:4]}),
            3,
        )

    def test_voice_over_timing_is_rebalanced_without_rewriting_locked_copy(self):
        script = {
            "duration_seconds": 15,
            "full_dialogue": (
                "是不是很多宝妈，生完宝宝后总感觉浑身疲惫、状态变差？\n"
                "先看真实服务内容，再决定怎么安排。\n"
                "到店前先确认规则。"
            ),
            "dialogue_segments": [
                {
                    "segment_id": "opening_voice",
                    "speaker_role": "顾虑画外音",
                    "visibility": "voice_over",
                    "exact_text": (
                        "是不是很多宝妈，生完宝宝后总感觉"
                        "浑身疲惫、状态变差？"
                    ),
                },
                {
                    "segment_id": "value_voice",
                    "speaker_role": "门店画外音",
                    "visibility": "voice_over",
                    "exact_text": "先看真实服务内容，再决定怎么安排。",
                },
                {
                    "segment_id": "closing_voice",
                    "speaker_role": "收口画外音",
                    "visibility": "voice_over",
                    "exact_text": "到店前先确认规则。",
                },
            ],
            "visual_beats": [
                {
                    "beat_id": "opening_beat",
                    "start_seconds": 0,
                    "end_seconds": 3.2,
                    "dialogue_segment_ids": ["opening_voice"],
                },
                {
                    "beat_id": "value_beat",
                    "start_seconds": 6.6,
                    "end_seconds": 11.2,
                    "dialogue_segment_ids": ["value_voice"],
                },
            ],
        }
        asset_plan = {
            "requirements": [{
                "requirement_id": "room_wide",
                "label": "真实门店场景",
                "purpose": "承载环境和服务流程",
                "allowed_asset_kinds": ["scene"],
                "count": 1,
                "required": True,
            }],
        }
        bindings = {
            "confirmed": True,
            "reference_asset_ids": [12],
            "bindings": [{
                "reference_index": 1,
                "requirement_id": "room_wide",
                "asset_id": 12,
                "kind": "scene",
                "label": "真实门店场景",
                "purpose": "承载环境和服务流程",
            }],
        }
        assets = [{
            "id": 12,
            "store_id": 7,
            "kind": "scene",
            "name": "武汉门店护理室",
            "description": "暖色调、整洁真实的护理空间",
        }]
        bad_board = {
            "duration_seconds": 15,
            "dialogue_phrases": [
                {
                    "phrase_id": "p1",
                    "segment_id": "opening_voice",
                    "exact_text": script["dialogue_segments"][0]["exact_text"],
                },
                {
                    "phrase_id": "p2",
                    "segment_id": "value_voice",
                    "exact_text": script["dialogue_segments"][1]["exact_text"],
                },
                {
                    "phrase_id": "p3",
                    "segment_id": "closing_voice",
                    "exact_text": script["dialogue_segments"][2]["exact_text"],
                },
            ],
            "shots": [
                {
                    "shot_id": "shot_1",
                    "start_seconds": 0,
                    "end_seconds": 3.2,
                    "purpose": "用空间入口建立开场",
                    "visual": "柔和灯光下的护理室入口",
                    "primary_action": "房门从半开状态缓慢打开",
                    "camera": {
                        "shot_size": "中景",
                        "angle": "平视",
                        "composition": "入口居中",
                        "movement": "横向滑动",
                        "focus": "门内空间",
                    },
                    "reference_requirement_ids": ["room_wide"],
                    "visible_person_requirement_ids": [],
                    "dialogue_phrase_ids": ["p1"],
                    "sound_continuity": "画外音从开场连续播放",
                    "transition": "hard_cut",
                },
                {
                    "shot_id": "shot_2",
                    "start_seconds": 3.2,
                    "end_seconds": 6.6,
                    "purpose": "切到整洁服务空间",
                    "visual": "铺设整齐的护理床与毛巾",
                    "primary_action": "窗帘随室内气流轻微摆动",
                    "camera": {
                        "shot_size": "近景",
                        "angle": "俯拍",
                        "composition": "床铺占据画面下方",
                        "movement": "快速推近",
                        "focus": "毛巾纹理",
                    },
                    "reference_requirement_ids": ["room_wide"],
                    "visible_person_requirement_ids": [],
                    "dialogue_phrase_ids": ["p2"],
                    "sound_continuity": "同一画外音跨切连续",
                    "transition": "hard_cut",
                },
                {
                    "shot_id": "shot_3",
                    "start_seconds": 6.6,
                    "end_seconds": 10.8,
                    "purpose": "呈现服务用品细节",
                    "visual": "摆放有序的护理用品与置物台",
                    "primary_action": "暖光沿置物台由左向右移动",
                    "camera": {
                        "shot_size": "广角",
                        "angle": "低角度",
                        "composition": "置物台形成对角线",
                        "movement": "侧向跟移",
                        "focus": "用品轮廓",
                    },
                    "reference_requirement_ids": ["room_wide"],
                    "visible_person_requirement_ids": [],
                    "dialogue_phrase_ids": [],
                    "sound_continuity": "画外音自然延续",
                    "transition": "match_cut",
                },
                {
                    "shot_id": "shot_4",
                    "start_seconds": 10.8,
                    "end_seconds": 15,
                    "purpose": "回到完整空间收口",
                    "visual": "护理室与门店走廊形成纵深",
                    "primary_action": "焦点从近处门框转向护理室",
                    "camera": {
                        "shot_size": "特写",
                        "angle": "斜侧",
                        "composition": "门框作为前景",
                        "movement": "轻快拉远",
                        "focus": "完整护理室",
                    },
                    "reference_requirement_ids": ["room_wide"],
                    "visible_person_requirement_ids": [],
                    "dialogue_phrase_ids": ["p3"],
                    "sound_continuity": "画外音在最后动作结束时收口",
                    "transition": "action_end",
                },
            ],
        }
        script_snapshot = copy.deepcopy(script)
        calls = []

        preflight = preflight_local_life_script(script)
        self.assertTrue(preflight["ready"])
        self.assertEqual(preflight["spoken_character_count"], 46)
        self.assertEqual(
            sum(preflight["shot_spoken_allocations"]),
            46,
        )

        def fake_chat(messages, **kwargs):
            calls.append(copy.deepcopy(messages))
            return (
                json.dumps(bad_board, ensure_ascii=False),
                {"provider": "test", "model": "director-test"},
            )

        with mock.patch(
            "services.local_life_storyboard_service.chat_json",
            side_effect=fake_chat,
        ), mock.patch(
            "services.local_life_storyboard_service.last_call",
            return_value={},
        ):
            result = generate_local_life_storyboard(
                script,
                asset_plan,
                bindings,
                assets,
                self.profile,
            )

        self.assertEqual(len(calls), 1)
        self.assertTrue(result["diagnostic"]["timing_rebalanced"])
        self.assertTrue(result["diagnostic"]["repair_used"])
        self.assertEqual(script, script_snapshot)
        self.assertEqual(
            "".join(item["exact_text"] for item in result["dialogue_phrases"]),
            "".join(
                item["exact_text"] for item in script["dialogue_segments"]
            ),
        )
        for segment in script["dialogue_segments"]:
            self.assertEqual(
                "".join(
                    item["exact_text"]
                    for item in result["dialogue_phrases"]
                    if item["segment_id"] == segment["segment_id"]
                ),
                segment["exact_text"],
            )
        phrase_by_id = {
            item["phrase_id"]: item for item in result["dialogue_phrases"]
        }
        for shot in result["shots"]:
            spoken = "".join(
                phrase_by_id[phrase_id]["exact_text"]
                for phrase_id in shot["dialogue_phrase_ids"]
            )
            spoken_count = len(re.sub(
                r"[\s，。！？、；：,.!?;:'\"“”‘’（）()\[\]《》—…-]",
                "",
                spoken,
            ))
            duration = shot["end_seconds"] - shot["start_seconds"]
            self.assertLessEqual(spoken_count, duration * 5.5 + 1)
            if not shot["dialogue_phrase_ids"]:
                self.assertLessEqual(duration, 2.8)

    def test_on_screen_timing_is_rebalanced_as_same_voice_cutaways(self):
        bad_board = copy.deepcopy(self.storyboard)
        bad_board["dialogue_phrases"] = [
            {
                "phrase_id": "p1",
                "segment_id": "customer_question",
                "exact_text": self.script["dialogue_segments"][0][
                    "exact_text"
                ],
            },
            {
                "phrase_id": "p2",
                "segment_id": "staff_answer",
                "exact_text": self.script["dialogue_segments"][1][
                    "exact_text"
                ],
            },
        ]
        bad_board["shots"][0]["dialogue_phrase_ids"] = ["p1"]
        bad_board["shots"][1]["dialogue_phrase_ids"] = ["p2"]
        for shot in bad_board["shots"][2:]:
            shot["dialogue_phrase_ids"] = []

        calls = []

        def fake_chat(messages, **kwargs):
            calls.append(copy.deepcopy(messages))
            return (
                json.dumps(bad_board, ensure_ascii=False),
                {"provider": "test", "model": "director-test"},
            )

        preflight = preflight_local_life_script(self.script)
        self.assertTrue(preflight["ready"])
        with mock.patch(
            "services.local_life_storyboard_service.chat_json",
            side_effect=fake_chat,
        ), mock.patch(
            "services.local_life_storyboard_service.last_call",
            return_value={},
        ):
            result = generate_local_life_storyboard(
                self.script,
                self.asset_plan,
                self.bindings,
                self.assets,
                self.profile,
            )

        self.assertEqual(len(calls), 1)
        self.assertTrue(result["diagnostic"]["timing_rebalanced"])
        self.assertEqual(
            "".join(item["exact_text"] for item in result["dialogue_phrases"]),
            "".join(
                item["exact_text"]
                for item in self.script["dialogue_segments"]
            ),
        )
        phrase_segments = {
            item["phrase_id"]: item["segment_id"]
            for item in result["dialogue_phrases"]
        }
        cutaway_shots = [
            shot for shot in result["shots"]
            if not shot["visible_person_requirement_ids"]
            and any(
                phrase_segments[phrase_id] == "staff_answer"
                for phrase_id in shot["dialogue_phrase_ids"]
            )
        ]
        self.assertTrue(cutaway_shots)
        self.assertTrue(all(
            "声音连续" in shot["sound_continuity"]
            for shot in cutaway_shots
        ))

    def test_preflight_uses_capacity_guaranteed_for_every_shot_count(self):
        accepted_text = "字" * 84
        accepted_script = {
            "duration_seconds": 15,
            "full_dialogue": accepted_text,
            "dialogue_segments": [{
                "segment_id": "voice_over",
                "speaker_role": "画外音",
                "visibility": "voice_over",
                "exact_text": accepted_text,
            }],
        }
        preflight = preflight_local_life_script(accepted_script)
        self.assertEqual(preflight["spoken_capacity"], 84)
        self.assertEqual(preflight["guaranteed_shot_count_range"], [4, 7])
        for shot_count in range(4, 8):
            timing = _guaranteed_shot_timing(shot_count, 84)
            self.assertIsNotNone(timing)
            self.assertEqual(sum(timing["allocations"]), 84)

        rejected_text = "字" * 85
        rejected_script = copy.deepcopy(accepted_script)
        rejected_script["full_dialogue"] = rejected_text
        rejected_script["dialogue_segments"][0][
            "exact_text"
        ] = rejected_text
        with self.assertRaisesRegex(ValueError, "稳定承载的84字"):
            preflight_local_life_script(rejected_script)

    def test_preflight_blocks_unfit_copy_and_missing_materials_before_planning(self):
        oversized_text = "这是一段明显超过十五秒容量的锁定口播" * 8
        oversized_script = {
            "duration_seconds": 15,
            "full_dialogue": oversized_text,
            "dialogue_segments": [{
                "segment_id": "voice_over",
                "speaker_role": "画外音",
                "visibility": "voice_over",
                "exact_text": oversized_text,
            }],
        }
        with self.assertRaisesRegex(ValueError, "确认生成前精简口播"):
            preflight_local_life_script(oversized_script)

        with self.assertRaisesRegex(ValueError, "素材绑定为空"):
            preflight_local_life_execution(
                self.script,
                self.asset_plan,
                {"confirmed": True, "bindings": []},
                self.assets,
                self.profile,
            )

    def test_too_few_model_shots_fall_back_to_five_local_shots(self):
        invalid = copy.deepcopy(self.storyboard)
        invalid["shots"] = invalid["shots"][:3]
        with mock.patch(
            "services.local_life_storyboard_service.chat_json",
            return_value=(
                json.dumps(invalid, ensure_ascii=False),
                {"provider": "test", "model": "director-test"},
            ),
        ), mock.patch(
            "services.local_life_storyboard_service.last_call",
            return_value={},
        ):
            result = generate_local_life_storyboard(
                self.script,
                self.asset_plan,
                self.bindings,
                self.assets,
                self.profile,
            )
        self.assertEqual(result["diagnostic"]["attempt_count"], 1)
        self.assertTrue(result["diagnostic"]["fallback_used"])
        self.assertEqual(len(result["shots"]), 5)
        self.assertEqual(
            self.script["full_dialogue"],
            (
                "99元，真能按50分钟？\n"
                "当然可以！新客团购包含50分钟传统推拿，提前预约就好。"
            ),
        )

    def test_validator_rejects_unbound_customer_and_static_padding(self):
        customer = copy.deepcopy(self.storyboard)
        customer["shots"][2]["visual"] = "顾客躺下后伸手整理毛巾"
        with self.assertRaisesRegex(ValueError, "没有绑定素材的可见顾客"):
            self._validate(customer)

        static = copy.deepcopy(self.storyboard)
        static["shots"][2]["primary_action"] = "静止展示毛巾"
        with self.assertRaisesRegex(ValueError, "静止展示补时长"):
            self._validate(static)

        stable_ending = copy.deepcopy(self.storyboard)
        stable_ending["shots"][-1]["primary_action"] = (
            "保持服务完成后的稳定状态"
        )
        with self.assertRaisesRegex(ValueError, "静止展示补时长"):
            self._validate(stable_ending)

    def test_brand_person_allows_scripted_anonymous_customer_partial(self):
        script = copy.deepcopy(self.script)
        script["visual_beats"][0]["visual"] = (
            "匿名成年顾客只露肩颈或背影承接疲惫痛点，全程不露正脸"
        )
        storyboard = copy.deepcopy(self.storyboard)
        storyboard["shots"][2]["visual"] = (
            "匿名成年顾客只露肩颈和背影，肩部在呼气后缓慢放松"
        )
        storyboard["shots"][2]["primary_action"] = "肩部从耸起变为自然下沉"

        normalized = validate_local_life_storyboard(
            storyboard,
            script,
            self.asset_plan,
            self.bindings,
            self.assets,
            self.profile,
        )
        self.assertEqual(
            normalized["shots"][2]["visible_person_requirement_ids"],
            [],
        )
        self.assertIn("不露脸顾客局部", storyboard_system_prompt())
        self.assertIn("不得让店员参考人物扮演顾客", storyboard_system_prompt())

        compilation = compile_local_life_seedance_video(
            script,
            self.asset_plan,
            self.bindings,
            self.profile,
            storyboard=normalized,
            bound_assets=self.assets,
        )
        prompt = compilation["video_prompt"]
        self.assertIn(
            "一位匿名成年顾客局部入画（无身份参考图、全程不露脸）",
            prompt,
        )
        self.assertIn("已绑定参考人物只扮演本店店员", prompt)
        self.assertIn("绝不扮演顾客", prompt)
        self.assertIn("不要新增人物、复制人物", prompt)
        self.assertIn("全片只允许一位与店员明显不同的匿名成年顾客", prompt)
        self.assertIn("全片只允许一位与店员明显不同的匿名成年顾客", prompt)
        self.assertIn("恰好只有店员的两只手执行动作", prompt)
        self.assertNotIn("除这一位不露脸的匿名顾客局部外", prompt)

    def test_customer_body_region_opts_into_anonymous_partial(self):
        self.assertTrue(is_anonymous_customer_partial(
            "顾客颈肩局部承接疲惫痛点",
        ))
        self.assertTrue(is_anonymous_customer_partial(
            "顾客背部接受缓慢按压，不展示面部",
        ))
        script = copy.deepcopy(self.script)
        script["visual_beats"][0]["visual"] = (
            "顾客颈肩局部承接疲惫痛点"
        )
        self.assertTrue(script_allows_anonymous_customer_partial(script))

    def test_brand_person_still_rejects_clear_unbound_customer(self):
        script = copy.deepcopy(self.script)
        script["visual_beats"][0]["visual"] = (
            "匿名成年顾客只露肩颈或背影，全程不露正脸"
        )
        storyboard = copy.deepcopy(self.storyboard)
        storyboard["shots"][2]["visual"] = (
            "顾客以正脸上半身看向镜头并露出放松表情"
        )
        storyboard["shots"][2]["primary_action"] = "顾客转身看向镜头"

        with self.assertRaisesRegex(ValueError, "没有绑定素材的可见顾客"):
            validate_local_life_storyboard(
                storyboard,
                script,
                self.asset_plan,
                self.bindings,
                self.assets,
                self.profile,
            )

    def test_storyboard_compiles_to_one_request_and_plan_persists_it(self):
        self.script["visual_beats"][0][
            "visual"
        ] = "OLD_ROUGH_BEAT_MUST_NOT_REACH_FINAL_PROMPT"
        normalized = self._validate()
        compilation = compile_local_life_seedance_video(
            self.script,
            self.asset_plan,
            self.bindings,
            self.profile,
            storyboard=normalized,
            bound_assets=self.assets,
        )
        self.assertEqual(len(compilation["requests"]), 1)
        self.assertEqual(compilation["requests"][0]["duration"], 15)
        self.assertEqual(compilation["storyboard_version"], STORYBOARD_VERSION)
        self.assertIn("素材绑定（素材编号与输入图片顺序一致）", compilation["video_prompt"])
        self.assertIn(
            "同一人物原声跨镜连续",
            compilation["video_prompt"],
        )
        self.assertIn(
            "新客团购包含50分钟传统推拿，",
            compilation["video_prompt"],
        )
        prompt = compilation["video_prompt"]
        self.assertIn("真实手机纪实摄影", prompt)
        self.assertIn("同一房间、同一服务位", prompt)
        self.assertIn("相邻机位保持服务位同侧", prompt)
        self.assertIn("默认 5 镜", storyboard_system_prompt())
        self.assertIn("每次切换都带来新的动作阶段", prompt)
        self.assertIn("镜头顺序（台词已分配到对应镜头", prompt)
        self.assertIn(
            "出镜门店工作人员@图片1的双手作为动作主体",
            prompt,
        )
        self.assertNotIn(
            "毛巾从折叠状态展开并落到床面｜出镜：没有人物主体",
            prompt,
        )
        self.assertNotIn("p1｜来自customer_question", prompt)
        self.assertNotIn("speaker_role", prompt)
        self.assertNotIn("visibility", prompt)
        self.assertNotIn("sound_continuity", prompt)
        self.assertNotIn("hard_cut", prompt)
        self.assertNotIn("本地生活团购引流短视频", prompt)
        self.assertNotIn("多机位碎切", prompt)
        self.assertNotIn("商业校色", prompt)
        for phrase in normalized["dialogue_phrases"]:
            self.assertEqual(prompt.count(phrase["exact_text"]), 1)
        phrase_positions = [
            prompt.index(f"：“{phrase['exact_text']}”")
            for phrase in normalized["dialogue_phrases"]
        ]
        self.assertEqual(phrase_positions, sorted(phrase_positions))
        reference_aliases = [
            f"{item['label']}@图片{item['index']}"
            for item in compilation["reference_map"]
        ]
        reference_positions = [
            prompt.index(alias) for alias in reference_aliases
        ]
        self.assertEqual(reference_positions, sorted(reference_positions))
        self.assertEqual(
            [item["asset_id"] for item in compilation["reference_map"]],
            [
                item["asset_id"]
                for item in compilation["requests"][0]["input"]["media"]
            ],
        )
        self.assertLessEqual(len(prompt), 2000)
        self.assertNotIn("不得新增顾客", compilation["video_prompt"])
        self.assertNotIn(
            "OLD_ROUGH_BEAT_MUST_NOT_REACH_FINAL_PROMPT",
            compilation["video_prompt"],
        )

        plan = build_local_life_single_task_plan(
            plan_id=21,
            user_id=3,
            store={"id": 7, "name": "武汉沐光推拿"},
            template={"id": "local-life", "version": 1},
            script_json=self.script,
            asset_plan=self.asset_plan,
            asset_bindings=self.bindings,
            assets=self.assets,
            model_profile=self.profile,
            compilation=compilation,
            storyboard=normalized,
            timestamp="2026-07-30T12:00:00+08:00",
        )
        self.assertEqual(plan["storyboard_version"], STORYBOARD_VERSION)
        self.assertEqual(plan["storyboard"]["shots"], normalized["shots"])
        self.assertTrue(plan["prompt_version"].endswith("/v6"))
        self.assertEqual(plan["script_text"], normalized["locked_dialogue"])
        self.assertEqual(
            plan["shots"][0]["dialogue"],
            normalized["locked_dialogue"],
        )
        self.assertNotIn("\n", plan["script_text"])
        self.assertNotIn(
            "OLD_ROUGH_BEAT_MUST_NOT_REACH_FINAL_PROMPT",
            plan["shots"][0]["prompt"],
        )
        self.assertIn(
            "听到镜头外问题后",
            plan["shots"][0]["visual"],
        )

    def test_mixed_life_and_store_storyboard_uses_scoped_continuity(self):
        storyboard = copy.deepcopy(self.storyboard)
        storyboard["shots"][0].update({
            "scene_mode": "generated_life_context",
            "visual": "匿名成年顾客坐在办公桌边，放下鼠标后轻轻转肩",
            "primary_action": "顾客放下鼠标并缓慢转动肩部",
            "reference_requirement_ids": [],
            "visible_person_requirement_ids": [],
        })
        script = copy.deepcopy(self.script)
        script["visual_beats"][0]["visual"] = (
            "匿名成年顾客只露肩颈和背影，在办公桌边转动肩部"
        )
        script["visual_beats"][0]["primary_action"] = (
            "顾客放下鼠标并缓慢转动肩部"
        )

        normalized = validate_local_life_storyboard(
            storyboard,
            script,
            self.asset_plan,
            self.bindings,
            self.assets,
            self.profile,
        )
        compilation = compile_local_life_seedance_video(
            script,
            self.asset_plan,
            self.bindings,
            self.profile,
            storyboard=normalized,
            bound_assets=self.assets,
        )
        prompt = compilation["video_prompt"]

        self.assertIn("生活场景与门店镜头用明确硬切", prompt)
        self.assertIn("两个空间不融合", prompt)
        self.assertIn("门店镜头组内部保持同一房间", prompt)
        self.assertNotIn("所有切镜发生在同一天、同一房间", prompt)
        self.assertEqual(
            compilation["timeline"][0]["scene_mode"],
            "generated_life_context",
        )

    def test_plan_rejects_storyboard_that_differs_from_compilation(self):
        normalized = self._validate()
        compilation = compile_local_life_seedance_video(
            self.script,
            self.asset_plan,
            self.bindings,
            self.profile,
            storyboard=normalized,
            bound_assets=self.assets,
        )
        different_storyboard = copy.deepcopy(normalized)
        different_storyboard["shots"][0][
            "purpose"
        ] = "另一份没有参与提示词编译的分镜"

        with self.assertRaisesRegex(ValueError, "分镜不一致"):
            build_local_life_single_task_plan(
                plan_id=22,
                user_id=3,
                store={"id": 7, "name": "武汉沐光推拿"},
                template={"id": "local-life", "version": 1},
                script_json=self.script,
                asset_plan=self.asset_plan,
                asset_bindings=self.bindings,
                assets=self.assets,
                model_profile=self.profile,
                compilation=compilation,
                storyboard=different_storyboard,
                timestamp="2026-07-30T12:00:00+08:00",
            )

    def test_old_four_argument_compiler_call_remains_supported(self):
        compilation = compile_local_life_seedance_video(
            self.script,
            self.asset_plan,
            self.bindings,
            self.profile,
        )
        self.assertEqual(len(compilation["requests"]), 1)
        self.assertNotIn("storyboard", compilation)
        self.assertIn("镜头顺序（台词已分配到对应镜头", compilation["video_prompt"])

    def test_legacy_compiler_accepts_confirmed_62_character_dialogue(self):
        script = copy.deepcopy(self.script)
        current_count = len(re.sub(
            r"[\s，。！？；、,.!?;：:“”‘’\"'（）()《》—-]+",
            "",
            "".join(
                item["exact_text"]
                for item in script["dialogue_segments"]
            ),
        ))
        addition = ("欢迎到店了解项目安排" * 10)[:62 - current_count]
        script["dialogue_segments"][1]["exact_text"] += addition
        script["full_dialogue"] = "\n".join(
            item["exact_text"] for item in script["dialogue_segments"]
        )

        compilation = compile_local_life_seedance_video(
            script,
            self.asset_plan,
            self.bindings,
            self.profile,
        )

        self.assertEqual(
            compilation["validation"]["status"],
            "warning",
        )
        self.assertTrue(compilation["validation"]["warnings"])


if __name__ == "__main__":
    unittest.main()
