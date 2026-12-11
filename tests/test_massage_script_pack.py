import copy
import json
import time
import unittest
from unittest.mock import patch

from tests._server_test_runtime import reset_server_state, server
from services.ad_script_generator_service import (
    MASSAGE_C_END_SCRIPT_PACK,
    _campaign_derive_fact_refs,
    _campaign_dynamic_fact_payload,
    _campaign_compact_quality_issue,
    _campaign_compact_cta_issue,
    _campaign_normalize_compact_copy,
    _campaign_unbound_service_claim_error,
    generate_campaign_script_candidate,
    load_massage_script_contract,
    massage_script_strategy_metadata,
    revise_campaign_script_dialogue,
)
from services.massage_script_service import (
    MASSAGE_C_END_SCRIPT_ROUTES,
    MASSAGE_SCRIPT_CANDIDATE_COUNT,
    MASSAGE_SCRIPT_STRATEGY_ID,
    MASSAGE_SCRIPT_STRATEGY_VERSION,
    MASSAGE_CTA_ROUTE_IDS,
    MASSAGE_CTA_ROUTES,
    MASSAGE_VISUAL_ROUTE_IDS,
    MASSAGE_VISUAL_ROUTES,
    massage_cta_route,
    select_massage_cta_routes,
    select_massage_script_routes,
    select_massage_visual_routes,
    upgrade_massage_candidate,
)


ROUTES_BY_ID = {
    item["route_id"]: item for item in MASSAGE_C_END_SCRIPT_ROUTES
}


def model_payload(
    route_id,
    *,
    offer_line="",
    split_points=(3.0, 7.0, 11.0),
    fact_refs=None,
):
    """Return a structurally valid model result without relying on local copy."""
    route = ROUTES_BY_ID[route_id]
    route_number = list(ROUTES_BY_ID).index(route_id) + 1
    first_line = (
        "这个团购信息，我是不是看错了？"
        if offer_line else
        "第一次来，先看什么才不容易选错？"
    )
    response_line = (
        offer_line
        or "先别急，看看真实空间，再决定怎么体验。"
    )
    cta = "想了解就先问问。"
    first_end, second_end, third_end = split_points
    resolved_fact_refs = (
        list(fact_refs)
        if fact_refs is not None else ["store_city"]
    )
    if offer_line and fact_refs is None:
        resolved_fact_refs.append("current_campaign_offer")
    return {
        "idea": {
            "title": f"{route['direction_type']}方案{route_number}",
            "direction_type": route["direction_type"],
            "customer_tension": f"第一次到店前不知道先看什么{route_number}",
            "core_selling_point": f"用真实门店画面说明到店体验{route_number}",
            "creative_mechanism": f"动态机制{route_number}",
            "creative_event": route["instruction"],
            "interaction_trigger": route["copy_brief"],
            "emotional_turn": (
                f"围绕{route['direction_type']}，从犹豫转为明确选择"
            ),
            "offer_value_expression": (
                "用当次项目事实回答选择问题"
                if offer_line else
                "用真实门店空间降低第一次到店顾虑"
            ),
            "world_setting": "门店现有空间",
            "visual_hook": f"开场动作{route_number}",
            "product_role": "到店服务",
            "first_hook": f"第一秒动作{route_number}",
            "why_this_works": f"先让顾客看到真实画面{route_number}",
            "target_audience": "附近有到店需求的人",
        },
        "script": {
            "script_id": f"model_{route_id}",
            "duration_seconds": 15,
            "creative_hook": f"开场动作{route_number}",
            "dialogue_segments": [
                {
                    "segment_id": "opening_voice",
                    "speaker_role": "画外音",
                    "visibility": "voice_over",
                    "exact_text": first_line,
                    "delivery": "带一点犹豫，问题来得突然",
                    "start_at_hint": 0,
                },
                {
                    "segment_id": "response_voice",
                    "speaker_role": "门店画外音",
                    "visibility": "voice_over",
                    "exact_text": response_line,
                    "delivery": "先意外停顿，再自然肯定",
                    "start_at_hint": first_end,
                },
                {
                    "segment_id": "closing_voice",
                    "speaker_role": "画外音",
                    "visibility": "voice_over",
                    "exact_text": cta,
                    "delivery": "放松下来，轻声邀请",
                    "start_at_hint": third_end,
                },
            ],
            "visual_beats": [
                {
                    "beat_id": "opening_beat",
                    "start_seconds": 0,
                    "end_seconds": first_end,
                    "narrative_role": "trigger",
                    "purpose": "建立开场事件",
                    "visual": f"门店现有空间与入口方向同框{route_number}",
                    "primary_action": f"画外音问题突然进入现场声音{route_number}",
                    "camera": "入口方向中景",
                    "dialogue_segment_ids": ["opening_voice"],
                    "sound_continuity": "保留自然环境声",
                    "asset_requirement_ids": ["store_scene"],
                },
                {
                    "beat_id": "reaction_beat",
                    "start_seconds": first_end,
                    "end_seconds": second_end,
                    "narrative_role": "reaction",
                    "purpose": "对问题作出即时回应",
                    "visual": f"门店现有空间保持真实状态{route_number}",
                    "primary_action": f"门店画外音停顿后马上接住问题{route_number}",
                    "camera": "空间中景",
                    "dialogue_segment_ids": ["response_voice"],
                    "sound_continuity": "延续上一拍环境声",
                    "asset_requirement_ids": ["store_scene"],
                },
                {
                    "beat_id": "value_beat",
                    "start_seconds": second_end,
                    "end_seconds": third_end,
                    "narrative_role": "value",
                    "purpose": "让真实项目价值进入事件",
                    "visual": f"与本条价值对应的门店现有场景{route_number}",
                    "primary_action": f"声音把注意力带向真实到店选择{route_number}",
                    "camera": "场景细节中景",
                    "dialogue_segment_ids": ["response_voice"],
                    "sound_continuity": "回应声音连续，不重复朗读",
                    "asset_requirement_ids": ["store_scene"],
                },
                {
                    "beat_id": "closing_beat",
                    "start_seconds": third_end,
                    "end_seconds": 15,
                    "narrative_role": "cta",
                    "purpose": "完成自然邀请",
                    "visual": f"门店现有空间保留自然收口{route_number}",
                    "primary_action": f"声音放慢并给出低压力下一步{route_number}",
                    "camera": "空间近景",
                    "dialogue_segment_ids": ["closing_voice"],
                    "sound_continuity": "画外音自然收尾",
                    "asset_requirement_ids": ["store_scene"],
                },
            ],
            "asset_requirements": {
                "requirements": [
                    {
                        "requirement_id": "store_scene",
                        "label": "本条需要的真实门店场景",
                        "purpose": "承载整条视频的真实空间",
                        "allowed_asset_kinds": ["scene"],
                        "count": 1,
                        "required": True,
                        "used_by_visual_beats": [
                            "opening_beat",
                            "reaction_beat",
                            "value_beat",
                            "closing_beat",
                        ],
                    }
                ],
                "selection_guidance": "选择与本条开场动作匹配的真实店内图",
            },
            "cta": cta,
            "fact_refs": resolved_fact_refs,
            "risk_notes": [],
        },
    }


def server_candidate(**kwargs):
    """Build a valid AI candidate for CreationRun integration tests."""
    route_id = kwargs["route_id"]
    route = ROUTES_BY_ID[route_id]
    route_number = list(ROUTES_BY_ID).index(route_id) + 1
    offer = kwargs.get("offer") or {}
    offer_line = ""
    if str(offer.get("source_text") or "").strip():
        offer_line = "本次99元能体验50分钟传统推拿。"
    parsed = model_payload(route_id, offer_line=offer_line)
    idea = copy.deepcopy(parsed["idea"])
    script = copy.deepcopy(parsed["script"])
    route_dialogues = (
        ("门口这声停顿，你刚刚也听见了吗？", "先看真实空间，再决定要不要进来。", "想清楚再问我。"),
        ("这两个项目拿反了，第一次该怎么选？", "先看这次真实组成，别靠名字猜。", "拿不准就先问。"),
        ("先等等，这个准备动作真的有必要吗？", "能拍到的过程证据，比口头保证更可靠。", "看明白再预约。"),
        ("下班提示音一响，现在最想先做什么？", "别急着听大道理，先选此刻需要的体验。", "有需要就问问。"),
        ("这个价格和时长，我是不是看错了？", "没看错，只按本次确认的项目事实来讲。", "想了解就来问。"),
        ("刚才是谁让了一下，里面到底什么样？", "不靠空镜硬夸，先把真实空间给你看。", "看完再决定。"),
        ("顺序是不是弄反了，第一步到底做什么？", "先按真实服务组成理清，不凭空演操作。", "不明白就先问。"),
        ("第一次到门口停住，最担心的是什么？", "先把你的问题接住，再聊适合的选择。", "放心问就行。"),
        ("刚才那个声音是什么，为什么会停一下？", "细节先引出反应，再让真实信息落地。", "想知道就问我。"),
        ("你怎么突然不说了，是听到什么了吗？", "先有真实反应，再说清自己的选择理由。", "愿意了解就问。"),
        ("这个动作做到一半，后面要揭晓什么？", "只用现有素材能证明的动作带出项目信息。", "想看清就问。"),
        ("原来在武汉也能发现这种门店方式？", "城市只做背景，先把这次真实互动说清。", "附近需要就问。"),
    )
    opening_line, response_line, closing_line = route_dialogues[
        (route_number - 1) % len(route_dialogues)
    ]
    script["dialogue_segments"][0]["exact_text"] = opening_line
    script["dialogue_segments"][1]["exact_text"] = (
        offer_line or response_line
    )
    script["dialogue_segments"][2]["exact_text"] = closing_line
    script["cta"] = closing_line
    presenter_mode = kwargs.get("presenter_mode") or "none"
    if presenter_mode in ("platform", "own"):
        script["dialogue_segments"][1]["visibility"] = "on_screen"
        script["dialogue_segments"][1]["speaker_role"] = "门店工作人员"
        script["asset_requirements"]["requirements"].append({
            "requirement_id": "staff_person",
            "label": "本条出镜工作人员",
            "purpose": "承担镜内回应",
            "allowed_asset_kinds": ["person"],
            "count": 1,
            "required": True,
            "used_by_visual_beats": [
                "reaction_beat",
                "value_beat",
            ],
        })
        for beat in script["visual_beats"][1:3]:
            beat["asset_requirement_ids"].append("staff_person")
    idea.update({
        "creative_event": (
            f"{route['direction_type']}事件：{route['instruction']}"
        ),
        "interaction_trigger": (
            f"{route['direction_type']}刺激：{route['copy_brief']}"
        ),
        "emotional_turn": (
            f"{route['direction_type']}从突然停顿转成明确回应"
        ),
        "creative_mechanism": (
            f"{route['direction_type']}通过一问一答推进同一件事"
        ),
        "first_hook": opening_line,
        "visual_hook": f"{route['direction_type']}对应的第一秒刺激动作",
        "why_this_works": (
            f"{route['copy_brief']}，因此不是另一条方向的换标题版本"
        ),
    })
    script.update({
        "campaign": {
            "route_id": route_id,
            "direction_type": route["direction_type"],
        },
        "direction": {
            "id": route_id,
            "name": route["direction_type"],
            "objective": route["instruction"],
        },
    })
    candidate = {
        **idea,
        "route_id": route_id,
        "direction_type": route["direction_type"],
        "direction_instruction": route["instruction"],
        "script_json": script,
    }
    return (
        upgrade_massage_candidate(
            candidate,
            presenter_mode=presenter_mode,
        ),
        "volcengine",
        None,
    )


class MassageScriptPackTests(unittest.TestCase):
    def setUp(self):
        self.store = {
            "id": 1,
            "name": "光谷舒缓馆",
            "industry": "按摩推拿",
            "city": "武汉",
            "main_project": "按摩推拿到店服务",
            "source_text": "主要服务附近有到店需求的顾客。",
            "fact_source": "merchant_store_brief",
        }
        self.no_offer = {
            "id": None,
            "name": "按摩推拿到店服务",
            "platforms": ["douyin"],
            "source_text": "",
            "fact_source": "not_provided",
        }

    def structured_component_offer(self, *, confirmed_total_duration=""):
        return {
            "id": 18,
            "version": 1,
            "name": "传统推拿加草本热敷",
            "platforms": ["douyin"],
            "source_text": "60分钟全身传统推拿➕20分钟草本热敷",
            "components_confirmed": True,
            "components": [
                {
                    "component_id": "component_1",
                    "name": "全身传统推拿",
                    "duration_text": "60分钟",
                    "duration_minutes": 60,
                    "source_text": "60分钟全身传统推拿",
                    "order": 1,
                },
                {
                    "component_id": "component_2",
                    "name": "草本热敷",
                    "duration_text": "20分钟",
                    "duration_minutes": 20,
                    "source_text": "20分钟草本热敷",
                    "order": 2,
                },
            ],
            "service_items": ["全身传统推拿", "草本热敷"],
            "service_duration": confirmed_total_duration,
            "confirmed_total_duration": confirmed_total_duration,
            "fact_source": "structured_offer",
        }

    def generate(self, route_id, payload, offer=None):
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ),
        ):
            return generate_campaign_script_candidate(
                self.store,
                offer or self.no_offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )

    def test_merchant_dialogue_revision_reuses_structure_and_revalidates(self):
        route_id = "massage_first_visit"
        candidate, source, _ = self.generate(
            route_id,
            model_payload(route_id),
        )
        self.assertEqual(source, "volcengine")
        candidate["candidate_id"] = "script-ready-1"
        candidate["display_order"] = 1
        original_dialogue = candidate["script_json"]["full_dialogue"]
        updates = [
            {
                "segment_id": "opening_voice",
                "exact_text": "这次进店，我先问环境还是先问项目？",
            },
            {
                "segment_id": "response_voice",
                "exact_text": "先看真实场景，再把本次体验问明白。",
            },
            {
                "segment_id": "closing_voice",
                "exact_text": "想了解就先问问。",
            },
        ]

        revised = revise_campaign_script_dialogue(
            candidate,
            updates,
            {
                "script_pack_type": MASSAGE_C_END_SCRIPT_PACK,
                "store": self.store,
                "offer": self.no_offer,
                "platform": "douyin",
                "focuses": [],
                "extra_instruction": "",
                "presenter_mode": "none",
                "asset_evidence": [],
            },
        )

        self.assertEqual(revised["candidate_id"], "script-ready-1")
        self.assertEqual(revised["display_order"], 1)
        self.assertEqual(
            revised["script_json"]["full_dialogue"],
            "\n".join(item["exact_text"] for item in updates),
        )
        self.assertEqual(
            revised["script_json"]["cta"],
            updates[-1]["exact_text"],
        )
        self.assertEqual(
            [
                item["delivery"]
                for item in revised["script_json"]["dialogue_segments"]
            ],
            [
                item["delivery"]
                for item in candidate["script_json"]["dialogue_segments"]
            ],
        )
        self.assertEqual(
            revised["script_json"]["visual_beats"],
            candidate["script_json"]["visual_beats"],
        )
        self.assertEqual(
            candidate["script_json"]["full_dialogue"],
            original_dialogue,
        )

    def test_merchant_can_confirm_visual_brief_without_changing_dialogue(self):
        route_id = "massage_first_visit"
        candidate, _, _ = self.generate(route_id, model_payload(route_id))
        updates = [
            {
                "segment_id": segment["segment_id"],
                "exact_text": segment["exact_text"],
            }
            for segment in candidate["script_json"]["dialogue_segments"]
        ]
        visual_brief = (
            "保留真实门店感，加入东方神话的祥云、"
            "金色光影和守护感，不复刻具体影视角色。"
        )

        revised = revise_campaign_script_dialogue(
            candidate,
            updates,
            {
                "script_pack_type": MASSAGE_C_END_SCRIPT_PACK,
                "store": self.store,
                "offer": self.no_offer,
                "platform": "douyin",
                "focuses": [],
                "extra_instruction": "",
                "presenter_mode": "none",
                "asset_evidence": [],
            },
            visual_brief=visual_brief,
        )

        self.assertEqual(
            revised["script_json"]["source_visual_requirements"],
            visual_brief,
        )
        self.assertEqual(revised["visual_hook"], visual_brief)
        self.assertEqual(
            revised["script_json"]["full_dialogue"],
            candidate["script_json"]["full_dialogue"],
        )

    def test_merchant_dialogue_revision_rejects_new_unconfirmed_fact(self):
        route_id = "massage_first_visit"
        candidate, _, _ = self.generate(
            route_id,
            model_payload(route_id),
        )
        updates = [
            {
                "segment_id": segment["segment_id"],
                "exact_text": segment["exact_text"],
            }
            for segment in candidate["script_json"]["dialogue_segments"]
        ]
        updates[1]["exact_text"] = "当然可以体验60分钟草本热敷。"

        with self.assertRaises(ValueError):
            revise_campaign_script_dialogue(
                candidate,
                updates,
                {
                    "script_pack_type": MASSAGE_C_END_SCRIPT_PACK,
                    "store": self.store,
                    "offer": self.no_offer,
                    "platform": "douyin",
                    "presenter_mode": "none",
                    "asset_evidence": [],
                },
            )

    def test_merchant_dialogue_revision_cannot_add_or_remove_segments(self):
        route_id = "massage_first_visit"
        candidate, _, _ = self.generate(
            route_id,
            model_payload(route_id),
        )
        updates = [
            {
                "segment_id": segment["segment_id"],
                "exact_text": segment["exact_text"],
            }
            for segment in candidate["script_json"]["dialogue_segments"][:-1]
        ]

        with self.assertRaisesRegex(ValueError, "全部台词段"):
            revise_campaign_script_dialogue(
                candidate,
                updates,
                {
                    "script_pack_type": MASSAGE_C_END_SCRIPT_PACK,
                    "store": self.store,
                    "offer": self.no_offer,
                    "presenter_mode": "none",
                },
            )

    def assert_generation_rejected(self, route_id, payload, offer=None):
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ) as mocked,
            self.assertRaisesRegex(ValueError, "本次没有生成可用脚本"),
        ):
            generate_campaign_script_candidate(
                self.store,
                offer or self.no_offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(mocked.call_count, 1)

    def test_generation_contract_is_dynamic_and_versioned(self):
        contract = load_massage_script_contract()
        self.assertEqual(
            contract["strategy_id"],
            MASSAGE_SCRIPT_STRATEGY_ID,
        )
        self.assertEqual(
            contract["strategy_version"],
            MASSAGE_SCRIPT_STRATEGY_VERSION,
        )
        self.assertGreaterEqual(len(contract["creative_lenses"]), 7)
        self.assertEqual(
            [item["route_id"] for item in contract["creative_lenses"]],
            [item["route_id"] for item in MASSAGE_C_END_SCRIPT_ROUTES],
        )
        self.assertEqual(
            massage_script_strategy_metadata()["script_pack_type"],
            MASSAGE_C_END_SCRIPT_PACK,
        )
        self.assertEqual(
            massage_script_strategy_metadata()["contract_path"],
            "services/massage_script_contract.json",
        )
        self.assertNotIn(
            "fact_refs",
            contract["output_contract"]["required_script_fields"],
        )
        self.assertIn("fact_refs由后台", json.dumps(
            contract["global_rules"],
            ensure_ascii=False,
        ))
        self.assertEqual(
            [item["visual_route_id"] for item in contract["visual_routes"]],
            list(MASSAGE_VISUAL_ROUTE_IDS),
        )
        self.assertEqual(
            len({
                item["visual_grammar_id"]
                for item in contract["visual_routes"]
            }),
            MASSAGE_SCRIPT_CANDIDATE_COUNT,
        )
        self.assertTrue(all(
            len(item["event_types"]) >= 3
            and item["diversity_rule"]
            and item["service_visual_budget"]
            and len(item["director_event_blueprint"]) == 5
            for item in contract["visual_routes"]
        ))
        self.assertEqual(
            len(MASSAGE_VISUAL_ROUTES),
            MASSAGE_SCRIPT_CANDIDATE_COUNT,
        )
        self.assertEqual(
            [item["cta_route_id"] for item in contract["cta_routes"]],
            list(MASSAGE_CTA_ROUTE_IDS),
        )
        self.assertEqual(
            len(MASSAGE_CTA_ROUTES),
            MASSAGE_SCRIPT_CANDIDATE_COUNT,
        )

    def test_copy_and_visual_routes_are_independent_batch_dimensions(self):
        context = {
            "request_id": "visual-route-decoupling",
            "script_pack_type": MASSAGE_C_END_SCRIPT_PACK,
            "store": self.store,
            "offer": self.structured_component_offer(),
            "asset_evidence": [],
        }

        specs = server.campaign_candidate_specs(context)

        self.assertEqual(len(specs), MASSAGE_SCRIPT_CANDIDATE_COUNT)
        self.assertEqual(
            len({item["route_id"] for item in specs}),
            MASSAGE_SCRIPT_CANDIDATE_COUNT,
        )
        self.assertEqual(
            len({item["visual_route_id"] for item in specs}),
            MASSAGE_SCRIPT_CANDIDATE_COUNT,
        )
        self.assertEqual(
            {
                item["visual_route_id"]
                for item in select_massage_visual_routes(
                    selection_seed=context["request_id"],
                )
            },
            set(MASSAGE_VISUAL_ROUTE_IDS),
        )
        self.assertEqual(
            len({item["cta_route_id"] for item in specs}),
            MASSAGE_SCRIPT_CANDIDATE_COUNT,
        )
        self.assertEqual(
            {
                item["cta_route_id"]
                for item in select_massage_cta_routes(
                    selection_seed=context["request_id"],
                )
            },
            set(MASSAGE_CTA_ROUTE_IDS),
        )

    def test_cta_routes_require_concrete_actions_and_reject_vague_farewells(self):
        valid_ctas = {
            "visit_experience": "想试试这套项目，可以来店体验一下。",
            "group_buy_detail": "点击下方团购，先看看项目详情。",
            "consult_before_visit": "不确定怎么选，可以先问问再预约。",
        }
        for cta_route_id, cta in valid_ctas.items():
            with self.subTest(cta_route_id=cta_route_id):
                route = massage_cta_route(cta_route_id)
                self.assertEqual(
                    _campaign_compact_cta_issue({"cta": cta}, route),
                    "",
                )
                self.assertIn(
                    "空泛寒暄",
                    _campaign_compact_cta_issue(
                        {"cta": "有空来放松下呀"}, route,
                    ),
                )

    def test_locked_group_buy_cta_uses_one_text_call_when_valid(self):
        compact = {
            "title": "肩背放松体验",
            "hook": "久坐一天肩背紧得难受，",
            "body": (
                "六十分钟全身传统推拿搭配二十分钟草本热敷，"
                "把套餐内容一次说清。"
            ),
            "cta": "点击下方团购，先看看项目详情。",
            "visual_direction": "真实门店纪实感",
        }
        prompts = []

        def fake_chat(prompt, _system, **_kwargs):
            prompts.append(prompt)
            return json.dumps(compact, ensure_ascii=False)

        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                side_effect=fake_chat,
            ),
        ):
            candidate, source, warning = generate_campaign_script_candidate(
                self.store,
                self.structured_component_offer(),
                "douyin",
                [],
                "",
                "massage_local_benefit",
                presenter_mode="deferred",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
                visual_route_id="offer_component_handoff",
                cta_route_id="group_buy_detail",
            )

        self.assertEqual(source, "volcengine")
        self.assertIsNone(warning)
        self.assertEqual(len(prompts), 1)
        self.assertIn("本条独立结尾任务", prompts[0])
        self.assertEqual(candidate["cta_route_id"], "group_buy_detail")
        self.assertEqual(
            candidate["script_json"]["cta"], compact["cta"],
        )

    def test_locked_cta_route_rejects_vague_farewell_without_repair_call(self):
        compact = {
            "title": "肩背放松体验",
            "hook": "久坐一天肩背紧得难受，",
            "body": (
                "六十分钟全身传统推拿搭配二十分钟草本热敷，"
                "把套餐内容一次说清。"
            ),
            "cta": "有空来放松下呀",
            "visual_direction": "真实门店纪实感",
        }
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(compact, ensure_ascii=False),
            ) as model,
            self.assertRaisesRegex(ValueError, "空泛寒暄"),
        ):
            generate_campaign_script_candidate(
                self.store,
                self.structured_component_offer(),
                "douyin",
                [],
                "",
                "massage_pain_seed",
                presenter_mode="deferred",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
                visual_route_id="customer_state_change",
                cta_route_id="visit_experience",
            )

        self.assertEqual(model.call_count, 1)

    def test_short_candidates_compile_three_distinct_visual_grammars(self):
        compact = {
            "title": "下班后的放松局",
            "hook": "久坐一天肩背紧得难受，",
            "body": (
                "六十分钟全身传统推拿搭配二十分钟草本热敷，"
                "慢慢放松紧绷状态。"
            ),
            "cta": "想放松就来看看。",
            "visual_direction": "自然暖调，真实门店纪实感",
        }
        candidates = []
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(compact, ensure_ascii=False),
            ),
        ):
            for visual_route_id in MASSAGE_VISUAL_ROUTE_IDS:
                candidate, source, warning = (
                    generate_campaign_script_candidate(
                        self.store,
                        self.structured_component_offer(),
                        "douyin",
                        [],
                        "",
                        "massage_pain_seed",
                        presenter_mode="deferred",
                        content_mode="boss_talk",
                        script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
                        visual_route_id=visual_route_id,
                    )
                )
                self.assertEqual(source, "volcengine")
                self.assertIsNone(warning)
                candidates.append(candidate)

        self.assertEqual(
            {item["visual_route_id"] for item in candidates},
            set(MASSAGE_VISUAL_ROUTE_IDS),
        )
        self.assertEqual(
            len({item["creative_mechanism"] for item in candidates}),
            MASSAGE_SCRIPT_CANDIDATE_COUNT,
        )
        self.assertEqual(
            len({
                item["script_json"]["visual_beats"][0]["beat_id"]
                for item in candidates
            }),
            MASSAGE_SCRIPT_CANDIDATE_COUNT,
        )
        self.assertEqual(
            {
                item["script_json"]["visual_route"]["name"]
                for item in candidates
            },
            {"生活场景对照", "到店互动叙事", "到店体验切片"},
        )
        self.assertEqual(
            len({
                item["script_json"]["visual_route"][
                    "visual_grammar_id"
                ]
                for item in candidates
            }),
            MASSAGE_SCRIPT_CANDIDATE_COUNT,
        )
        life_candidate = next(
            item for item in candidates
            if item["visual_route_id"] == "customer_state_change"
        )
        self.assertEqual(
            life_candidate["script_json"]["visual_route"][
                "rough_scene_modes"
            ],
            [
                "generated_life_context",
                "store_reference",
                "generated_life_context",
            ],
        )
        self.assertEqual(
            [
                beat["asset_requirement_ids"]
                for beat in life_candidate["script_json"]["visual_beats"]
            ],
            [[], ["reference_person", "store_scene"], []],
        )
        self.assertTrue(all(
            "空镜" not in item["script_json"]["visual_beats"][-1][
                "visual"
            ]
            for item in candidates
        ))
        component_candidate = next(
            item for item in candidates
            if item["visual_route_id"] == "offer_component_handoff"
        )
        component_visual = json.dumps(
            component_candidate["script_json"]["visual_beats"],
            ensure_ascii=False,
        )
        self.assertIn("草本热敷", component_visual)
        self.assertNotIn("全身传统推拿", component_visual)
        self.assertEqual(
            component_candidate["script_json"]["visual_route"][
                "service_visual_budget"
            ],
            "三个粗节拍中最多一个以具体服务操作为主体",
        )

    def test_short_candidate_uses_structured_visual_beats_from_same_call(self):
        compact = {
            "title": "肩背放松体验",
            "hook": "久坐一天肩背紧得难受，",
            "body": (
                "六十分钟全身传统推拿搭配二十分钟草本热敷，"
                "把套餐内容一次说清。"
            ),
            "cta": "点击下方团购，先看看项目详情。",
            "visual_direction": "真实门店纪实感",
            "visual_beats": [
                {
                    "start_seconds": 0,
                    "end_seconds": 3,
                    "visual": "顾客轻缓转肩，店员在一侧观察动作并指向肩胛外侧落点",
                    "primary_action": "店员视线跟随顾客肩部移动，随后抬手确认服务区域",
                    "camera": "带店员侧脸和顾客肩背的关系中景，焦点移到确认手势",
                },
                {
                    "start_seconds": 3,
                    "end_seconds": 10,
                    "visual": "店员双手根据刚才确认的落点，选择并准备全身传统推拿",
                    "primary_action": "店员从确认手势转为准备服务，双手进入肩背服务位置",
                    "camera": "从店员手势切到准备细节，再侧移接到顾客服务位",
                },
                {
                    "start_seconds": 10,
                    "end_seconds": 15,
                    "visual": "店员切换到草本热敷，完成后收手观察顾客肩部反馈",
                    "primary_action": "店员改变操作方式并完成热敷覆盖，收手后顾客自然落肩",
                    "camera": "从热敷关系近景轻拉到店员与顾客同框的侧后方中景",
                },
            ],
        }
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(compact, ensure_ascii=False),
            ) as model,
        ):
            candidate, source, warning = generate_campaign_script_candidate(
                self.store,
                self.structured_component_offer(),
                "douyin",
                [],
                "",
                "massage_local_benefit",
                presenter_mode="deferred",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
                visual_route_id="staff_action_chain",
                cta_route_id="group_buy_detail",
            )

        self.assertEqual(source, "volcengine")
        self.assertIsNone(warning)
        self.assertEqual(model.call_count, 1)
        script = candidate["script_json"]
        self.assertEqual(script["visual_design_source"], "model_same_call")
        self.assertEqual(
            [beat["end_seconds"] for beat in script["visual_beats"]],
            [3.0, 10.0, 15.0],
        )
        self.assertIn(
            "观察动作并指向肩胛外侧落点",
            script["visual_beats"][0]["visual"],
        )
        self.assertEqual(
            [segment["start_at_hint"] for segment in script["dialogue_segments"]],
            [0.0, 3.0, 10.0],
        )

    def test_same_call_component_beats_bind_person_from_locked_route(self):
        compact = {
            "title": "肩背放松体验",
            "hook": "久坐一天肩背紧得难受，",
            "body": (
                "六十分钟全身传统推拿搭配二十分钟草本热敷，"
                "把套餐内容一次说清。"
            ),
            "cta": "来店里体验一下，看看适不适合自己。",
            "visual_direction": "真实门店纪实感",
            "visual_beats": [
                {
                    "start_seconds": 0,
                    "end_seconds": 4,
                    "visual": "全身传统推拿从肩背落点开始，顾客保持俯卧姿势",
                    "primary_action": "从接触肩背推进到向外推移并离开原落点",
                    "camera": "侧上方近景沿动作方向短距离跟随",
                },
                {
                    "start_seconds": 4,
                    "end_seconds": 10,
                    "visual": "草本热敷接续覆盖肩背，热敷包位置清楚变化",
                    "primary_action": "结束前一动作后拿起热敷包并覆盖到肩背",
                    "camera": "俯侧近景固定动作轴后轻微横移",
                },
                {
                    "start_seconds": 10,
                    "end_seconds": 15,
                    "visual": "顾客在同一位置缓慢坐起并自然转动肩部",
                    "primary_action": "顾客抬起上身、坐稳并完成一次轻缓转肩",
                    "camera": "从肩背近景轻拉到侧后方中近景",
                },
            ],
        }
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(compact, ensure_ascii=False),
            ) as model,
        ):
            candidate, source, warning = generate_campaign_script_candidate(
                self.store,
                self.structured_component_offer(),
                "douyin",
                [],
                "",
                "massage_local_benefit",
                presenter_mode="deferred",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
                visual_route_id="offer_component_handoff",
                cta_route_id="visit_experience",
            )

        self.assertEqual(source, "volcengine")
        self.assertIsNone(warning)
        self.assertEqual(model.call_count, 1)
        script = candidate["script_json"]
        self.assertEqual(script["visual_design_source"], "model_same_call")
        person = next(
            requirement
            for requirement in script["asset_requirements"]["requirements"]
            if requirement["requirement_id"] == "reference_person"
        )
        beat_ids = [beat["beat_id"] for beat in script["visual_beats"]]
        self.assertEqual(set(person["used_by_visual_beats"]), set(beat_ids))
        self.assertTrue(all(
            "reference_person" in beat["asset_requirement_ids"]
            for beat in script["visual_beats"]
        ))

    def test_invalid_visual_draft_falls_back_without_another_call(self):
        compact = {
            "title": "肩背放松体验",
            "hook": "久坐一天肩背紧得难受，",
            "body": (
                "六十分钟全身传统推拿搭配二十分钟草本热敷，"
                "把套餐内容一次说清。"
            ),
            "cta": "点击下方团购，先看看项目详情。",
            "visual_direction": "真实门店纪实感",
            "visual_beats": [
                {
                    "start_seconds": 0,
                    "end_seconds": 3,
                    "visual": "门头招牌和价格字幕进入画面",
                    "primary_action": "镜头移动到招牌并停下",
                    "camera": "门头中景轻推",
                },
                {
                    "start_seconds": 3,
                    "end_seconds": 10,
                    "visual": "店员双手在顾客肩背继续操作",
                    "primary_action": "双手按压后沿肩线移动",
                    "camera": "侧上方操作近景",
                },
                {
                    "start_seconds": 10,
                    "end_seconds": 15,
                    "visual": "店员双手退出，顾客仍在画面中",
                    "primary_action": "双手松开并退出画面",
                    "camera": "侧后方中近景轻拉",
                },
            ],
        }
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(compact, ensure_ascii=False),
            ) as model,
        ):
            candidate, _, _ = generate_campaign_script_candidate(
                self.store,
                self.structured_component_offer(),
                "douyin",
                [],
                "",
                "massage_local_benefit",
                presenter_mode="deferred",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
                visual_route_id="staff_action_chain",
                cta_route_id="group_buy_detail",
            )

        self.assertEqual(model.call_count, 1)
        script = candidate["script_json"]
        self.assertEqual(script["visual_design_source"], "route_fallback")
        self.assertNotIn("门头", script["visual_beats"][0]["visual"])
        self.assertEqual(
            [beat["end_seconds"] for beat in script["visual_beats"]],
            [2.5, 12.0, 15.0],
        )

    def test_route_selection_changes_with_current_evidence(self):
        minimal = select_massage_script_routes(
            self.store,
            {},
            [],
            selection_seed="same-request",
        )
        rich = select_massage_script_routes(
            self.store,
            {
                "source_text": "99元50分钟传统推拿",
                "service_items": ["传统推拿", "精油SPA"],
            },
            [
                {"kind": "person", "name": "门店工作人员"},
                {
                    "kind": "scene",
                    "name": "按摩床和毛巾细节",
                    "scene_role": "service_detail",
                },
            ],
            selection_seed="same-request",
        )
        minimal_ids = [item["route_id"] for item in minimal]
        rich_ids = [item["route_id"] for item in rich]
        self.assertEqual(len(set(minimal_ids)), MASSAGE_SCRIPT_CANDIDATE_COUNT)
        self.assertEqual(len(set(rich_ids)), MASSAGE_SCRIPT_CANDIDATE_COUNT)
        self.assertNotEqual(minimal_ids, rich_ids)
        self.assertNotIn("massage_local_benefit", minimal_ids)
        self.assertIn("massage_local_benefit", rich_ids)

    def test_confirmed_free_store_information_enters_generation_facts(self):
        store = {
            **self.store,
            "source_text": "位于光谷附近。",
            "information_items": [
                {
                    "id": "store-info-brand",
                    "label": "品牌规模",
                    "value": "全国100+门店",
                    "category": "brand_scale",
                    "confirmed": True,
                },
                {
                    "id": "store-info-promise",
                    "label": "服务承诺",
                    "value": "按次收费，不推销，不办卡",
                    "category": "service_promise",
                    "confirmed": True,
                },
                {
                    "id": "store-info-strength",
                    "label": "专业资历",
                    "value": "15年专业服务经验",
                    "category": "professional_strength",
                    "confirmed": True,
                },
                {
                    "id": "store-info-unconfirmed",
                    "label": "待确认",
                    "value": "保证立刻见效",
                    "category": "other",
                    "confirmed": False,
                },
            ],
        }
        payload = _campaign_dynamic_fact_payload(store, self.no_offer, [])
        profile = payload["stable_store_profile"]
        self.assertIn("全国100+门店", profile["store_features"])
        self.assertIn("按次收费，不推销，不办卡", profile["store_features"])
        self.assertIn("15年专业服务经验", profile["professional_strengths"])
        serialized = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn("保证立刻见效", serialized)

        refs = _campaign_derive_fact_refs(
            {
                "idea": {"core_selling_point": "全国100+门店"},
                "script": {
                    "dialogue_segments": [
                        {"exact_text": "全国100+门店，按次收费，不推销，不办卡。"},
                    ],
                    "visual_beats": [],
                },
            },
            payload,
        )
        self.assertTrue(any(
            fact_id.startswith("store_store_features_")
            for fact_id in refs
        ))

    def test_approved_marketing_directions_are_kept_when_facts_allow(self):
        store = {
            **self.store,
            "information_items": [
                {
                    "id": "store-info-promise",
                    "label": "服务承诺",
                    "value": "不推销，不办卡",
                    "category": "service_promise",
                    "confirmed": True,
                },
            ],
        }
        selected_ids = {
            item["route_id"]
            for item in select_massage_script_routes(
                store,
                self.structured_component_offer(),
                [],
                selection_seed="approved-marketing-directions",
            )
        }
        self.assertTrue({
            "massage_pain_seed",
            "massage_trust_commitment",
            "massage_after_work",
        }.issubset(selected_ids))

    def test_no_text_model_never_returns_local_script(self):
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": ""},
            ),
            self.assertRaisesRegex(ValueError, "不会改用本地固定稿"),
        ):
            generate_campaign_script_candidate(
                self.store,
                self.no_offer,
                "douyin",
                [],
                "",
                "massage_first_visit",
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )

    def test_model_authored_dialogue_beats_cta_and_assets_are_preserved(self):
        route_id = "massage_first_visit"
        payload = model_payload(
            route_id,
            split_points=(3.7, 7.9, 11.8),
        )
        candidate, source, warning = self.generate(
            route_id,
            payload,
        )
        self.assertEqual(source, "volcengine")
        self.assertIsNone(warning)
        script = candidate["script_json"]
        self.assertEqual(
            [item["exact_text"] for item in script["dialogue_segments"]],
            [
                item["exact_text"]
                for item in payload["script"]["dialogue_segments"]
            ],
        )
        self.assertEqual(script["cta"], payload["script"]["cta"])
        self.assertEqual(
            [item["end_seconds"] for item in script["visual_beats"]],
            [3.7, 7.9, 11.8, 15.0],
        )
        self.assertEqual(
            [item["visual"] for item in script["visual_beats"]],
            [
                item["visual"]
                for item in payload["script"]["visual_beats"]
            ],
        )
        self.assertEqual(
            script["asset_requirements"]["requirements"][0]["label"],
            payload["script"]["asset_requirements"]["requirements"][0][
                "label"
            ],
        )
        self.assertEqual(script["generation_mode"], "single_task")
        self.assertEqual(script["subtitle_cues"], [])
        self.assertIsNone(script["bgm"]["track_id"])

    def test_prompt_only_requests_compact_offer_led_copy(self):
        captured = {}
        route_id = "massage_first_visit"

        def fake_chat(prompt, system, **kwargs):
            captured["prompt"] = prompt
            captured["system"] = system
            captured["call_options"] = kwargs
            return json.dumps(model_payload(route_id), ensure_ascii=False)

        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                side_effect=fake_chat,
            ),
        ):
            generate_campaign_script_candidate(
                self.store,
                self.no_offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertIn("当前不做最终分镜、不绑定素材", captured["prompt"])
        self.assertIn("一段自然完整的口播", captured["prompt"])
        self.assertIn("推荐 45–55 个中文字符", captured["prompt"])
        self.assertIn("38–60 个字符均可", captured["prompt"])
        self.assertIn("前 3 秒钩子", captured["prompt"])
        self.assertIn('"visual_direction":""', captured["prompt"])
        self.assertIn("people", captured["prompt"])
        self.assertIn("scenes", captured["prompt"])
        self.assertIn("整条视频不要字幕", captured["prompt"])
        self.assertNotIn("visual_beats 时间", captured["prompt"])
        self.assertNotIn("asset_requirements_shape", captured["prompt"])
        self.assertNotIn("target_audience` 只描述", captured["prompt"])
        self.assertIn("本地生活营销文案策划", captured["system"])
        self.assertNotIn("# 本地生活常规引流脚本", captured["system"])
        self.assertLess(len(captured["system"]), 500)
        self.assertEqual(
            captured["call_options"]["thinking_type"],
            "disabled",
        )
        self.assertEqual(captured["call_options"]["timeout_seconds"], 40)
        self.assertEqual(captured["call_options"]["max_attempts"], 1)
        self.assertEqual(
            captured["call_options"]["total_timeout_seconds"],
            50,
        )
        self.assertEqual(
            captured["call_options"]["queue_timeout_seconds"],
            8,
        )
        self.assertNotIn("retry_categories", captured["call_options"])
        self.assertGreaterEqual(
            captured["call_options"]["total_timeout_seconds"],
            (
                captured["call_options"]["queue_timeout_seconds"]
                + (
                    captured["call_options"]["timeout_seconds"]
                    * captured["call_options"]["max_attempts"]
                )
                + 1
            ),
        )

    def test_compact_generation_excludes_old_store_project_and_assets(self):
        captured = {}
        store = {
            **self.store,
            "main_project": "深层清洁与补水护理",
            "source_text": "历史美容护理项目介绍",
        }
        compact = {
            "title": "下班后的放松局",
            "hook": "久坐一天肩背紧得难受，",
            "body": (
                "六十分钟全身传统推拿搭配二十分钟草本热敷，"
                "慢慢放松紧绷状态。"
            ),
            "cta": "想放松就来看看。",
            "visual_direction": "暖色真实门店，节奏舒缓",
        }

        def fake_chat(prompt, _system, **_kwargs):
            captured["prompt"] = prompt
            return json.dumps(compact, ensure_ascii=False)

        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                side_effect=fake_chat,
            ),
        ):
            candidate, source, warning = generate_campaign_script_candidate(
                store,
                self.structured_component_offer(),
                "douyin",
                [],
                "",
                "massage_pain_seed",
                presenter_mode="deferred",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
                asset_evidence=[{
                    "asset_id": 91,
                    "kind": "scene",
                    "name": "护理区旧照片",
                }],
            )

        self.assertEqual(source, "volcengine")
        self.assertIsNone(warning)
        self.assertNotIn("深层清洁", captured["prompt"])
        self.assertNotIn("美容护理", captured["prompt"])
        self.assertNotIn("护理区旧照片", captured["prompt"])
        requirements = candidate["script_json"]["asset_requirements"][
            "requirements"
        ]
        self.assertEqual(
            [item["requirement_id"] for item in requirements],
            ["reference_person", "store_scene"],
        )
        self.assertEqual(
            [item["allowed_asset_kinds"] for item in requirements],
            [["person"], ["scene"]],
        )
        self.assertEqual(
            candidate["script_json"]["asset_requirements"]["requirements"][1][
                "evidence_asset_ids"
            ],
            [],
        )
        self.assertIn("全身传统推拿", candidate["full_dialogue"])
        self.assertIn("草本热敷", candidate["full_dialogue"])
        self.assertEqual(candidate["duration_seconds"], 15)
        self.assertEqual(candidate["script_json"]["generation_mode"], "single_task")
        self.assertEqual(len(candidate["dialogue_segments"]), 3)
        self.assertEqual(
            [shot["duration"] for shot in candidate["script_json"]["shots"]],
            [15],
        )
        self.assertEqual(len(candidate["script_json"]["visual_beats"]), 3)
        self.assertEqual(
            [
                shot["person_reference_policy"]
                for shot in candidate["script_json"]["shots"]
            ],
            ["brand_staff"],
        )
        self.assertTrue(all(
            shot["audio_delivery"] == "voice_over"
            for shot in candidate["script_json"]["shots"]
        ))
        self.assertEqual(
            [
                len(shot["timeline_beats"])
                for shot in candidate["script_json"]["shots"]
            ],
            [3],
        )
        self.assertTrue(all(
            [
                (beat["start_seconds"], beat["end_seconds"])
                for beat in shot["timeline_beats"]
            ] == [(0.0, 3.0), (3.0, 11.0), (11.0, 15.0)]
            for shot in candidate["script_json"]["shots"]
        ))

    def test_compact_copy_marks_flat_opening_for_improvement_without_discarding_it(self):
        result = _campaign_normalize_compact_copy({
            "title": "门店体验介绍",
            "hook": "今天来到店里看看环境",
            "body": (
                "六十分钟全身传统推拿先从肩背到全身慢慢放松，"
                "再接二十分钟草本热敷，让久坐后的紧绷感有一个舒缓过程。"
                "全程按你的日常状态沟通，不急着加项目，也不用硬撑着做完。"
            ),
            "cta": "想放松就来看看。",
        })

        self.assertIn("前3秒钩子", _campaign_compact_quality_issue(result))
        self.assertEqual(result["hook"], "今天来到店里看看环境")

    def test_compact_copy_accepts_complete_sixty_eight_character_script(self):
        result = _campaign_normalize_compact_copy({
            "title": "门店体验",
            "hook": "久坐肩背又酸又累吗？",
            "body": "先做" * 25 + "放",
            "cta": "想放松就来问问吧",
        })

        self.assertEqual(result["title"], "门店体验")

    def test_compact_generation_keeps_human_readable_visual_direction(self):
        compact = {
            "title": "三伏调理团购",
            "hook": "久坐一天肩背紧得难受，",
            "body": (
                "六十分钟全身传统推拿搭配二十分钟草本热敷，"
                "慢慢放松紧绷状态。"
            ),
            "cta": "想放松就来看看。",
            "visual_direction": "氛围放松舒缓的养生理疗门店场景",
        }

        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(compact, ensure_ascii=False),
            ),
        ):
            candidate, source, warning = generate_campaign_script_candidate(
                self.store,
                self.structured_component_offer(),
                "douyin",
                [],
                "",
                "massage_pain_seed",
                presenter_mode="deferred",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )

        self.assertEqual(source, "volcengine")
        self.assertIsNone(warning)
        self.assertEqual(candidate["title"], "三伏调理团购")
        self.assertIn("理疗", candidate["visual_hook"])
        self.assertIn("全程不要字幕", candidate["visual_hook"])

    def test_compact_visual_staff_adds_one_reference_person_slot(self):
        compact = {
            "title": "肩颈放松体验",
            "hook": "肩颈硬得像石板，还准备继续扛吗？",
            "body": (
                "到店先了解状态，再做六十分钟全身传统推拿，"
                "搭配二十分钟草本热敷。"
            ),
            "cta": "想放松就来问问。",
            "visual_direction": "暖调自然光，真实门店生活感",
            "people": ["一位门店技师为顾客完成肩颈操作"],
            "scenes": ["服务操作间", "门店门头"],
            "visual_beats": [
                "女生按揉肩颈",
                "女生在工位摸脖子",
                "技师完成精油开穴操作",
                "门店门头空镜收束",
            ],
        }

        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(compact, ensure_ascii=False),
            ),
        ):
            candidate, source, warning = generate_campaign_script_candidate(
                self.store,
                self.structured_component_offer(),
                "douyin",
                [],
                "",
                "massage_pain_seed",
                presenter_mode="deferred",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )

        requirements = candidate["script_json"]["asset_requirements"][
            "requirements"
        ]
        self.assertEqual(source, "volcengine")
        self.assertIsNone(warning)
        self.assertEqual(
            [item["requirement_id"] for item in requirements],
            ["reference_person", "store_scene"],
        )
        self.assertEqual(requirements[0]["label"], "出镜店员或店长")
        self.assertEqual(candidate["script_json"]["presenter_mode"], "deferred")
        self.assertEqual(len(candidate["script_json"]["visual_beats"]), 3)
        asset_plan = server.build_asset_plan(
            candidate["script_json"],
            presenter_preference="auto",
        )
        self.assertEqual(
            [
                row["person_strategy"]
                for row in asset_plan["per_shot_requirements"]
            ],
            ["brand_person"],
        )
        self.assertEqual(
            [
                row["required_roles"]
                for row in asset_plan["per_shot_requirements"]
            ],
            [["person", "scene"]],
        )
        compilation = server.compile_seedance20_ad_by_shot(
            candidate["script_json"],
            asset_plan,
            person_strategy="brand_person",
        )
        self.assertEqual(len(compilation["requests"]), 1)
        for request in compilation["requests"]:
            prompt = request["input"]["prompt"]
            self.assertIn("15秒内部三画面时间轴", prompt)
            self.assertIn("0-3秒", prompt)
            self.assertIn("3-11秒", prompt)
            self.assertIn("11-15秒", prompt)
            self.assertIn("锁定画外音旁白（只允许逐字说一遍）", prompt)
            self.assertIn("所有画面人物全程闭口", prompt)
            self.assertIn("不得再说咨询、预约", prompt)
            self.assertIn("结尾不得指向文字", prompt)
            self.assertNotIn("指向咨询/预约/服务区", prompt)
        request = compilation["requests"][0]
        self.assertEqual(
            [item["role"] for item in request["input"]["media"]],
            ["门店工作人员（只扮演店员）", "门店环境"],
        )
        self.assertIn("绝不能扮演顾客", request["input"]["prompt"])
        self.assertIn("不得演绎身体不适", request["input"]["prompt"])
        self.assertNotIn("门头远景", request["input"]["prompt"])

    def test_compact_generation_does_not_use_legacy_quality_gate(self):
        compact = {
            "title": "下班后的放松局",
            "hook": "久坐一天肩背紧得难受，",
            "body": (
                "六十分钟全身传统推拿搭配二十分钟草本热敷，"
                "慢慢放松紧绷状态。"
            ),
            "cta": "想放松就来看看。",
        }

        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(compact, ensure_ascii=False),
            ),
            patch(
                "services.ad_script_generator_service.validate_massage_candidate_quality",
                side_effect=AssertionError("legacy gate should not run"),
            ),
        ):
            candidate, source, warning = generate_campaign_script_candidate(
                self.store,
                self.structured_component_offer(),
                "douyin",
                [],
                "",
                "massage_pain_seed",
                presenter_mode="deferred",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )

        self.assertEqual(source, "volcengine")
        self.assertIsNone(warning)
        self.assertIn("全身传统推拿", candidate["full_dialogue"])

    def test_compact_generation_still_rejects_explicit_new_service(self):
        compact = {
            "title": "下班后的放松局",
            "hook": "久坐一天肩背紧得难受，",
            "body": (
                "本店主打泰式按摩，"
                "也有六十分钟全身传统推拿和二十分钟草本热敷。"
            ),
            "cta": "想放松就来看看。",
        }

        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(compact, ensure_ascii=False),
            ),
        ):
            with self.assertRaisesRegex(
                ValueError,
                "事实表没有完整提供的具体服务",
            ):
                generate_campaign_script_candidate(
                    self.store,
                    self.structured_component_offer(),
                    "douyin",
                    [],
                    "",
                    "massage_pain_seed",
                    presenter_mode="deferred",
                    content_mode="boss_talk",
                    script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
                )

    def test_compact_length_error_gets_one_copy_only_repair(self):
        responses = [
            {
                "title": "需要压缩的口播",
                "hook": "久坐一天肩背又紧又累，整个人都提不起精神，",
                "body": (
                    "六十分钟全身传统推拿再加二十分钟草本热敷，"
                    "把这周的疲惫都慢慢放下来。我们会先仔细了解你的状态，"
                    "再逐步安排每个环节，不赶时间、不盲目加项目，也不让你硬撑。"
                    "结束后还会继续讲很多很多没有必要重复的内容来让整段口播故意超过限制。"
                ),
                "cta": "想放松就来店里看看。",
                "visual_direction": "暖色真实门店，节奏舒缓",
            },
            {
                "title": "下班后的放松局",
                "hook": "久坐一天肩背紧得难受，",
                "body": (
                    "六十分钟全身传统推拿搭配二十分钟草本热敷，"
                    "慢慢放松紧绷状态。"
                ),
                "cta": "想放松就来看看。",
                "visual_direction": "暖色真实门店，节奏舒缓",
            },
        ]
        prompts = []

        def fake_chat(prompt, _system, **_kwargs):
            prompts.append(prompt)
            return json.dumps(responses[len(prompts) - 1], ensure_ascii=False)

        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                side_effect=fake_chat,
            ),
        ):
            candidate, _, _ = generate_campaign_script_candidate(
                self.store,
                self.structured_component_offer(),
                "douyin",
                [],
                "",
                "massage_pain_seed",
                presenter_mode="deferred",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )

        self.assertEqual(len(prompts), 2)
        self.assertIn("只修订下面这条约 15 秒口播", prompts[1])
        self.assertIn("visual_beats", prompts[1])
        self.assertIn("全身传统推拿", candidate["full_dialogue"])

    def test_quality_gate_rejects_static_padding(self):
        route_id = "massage_first_visit"
        payload = model_payload(route_id)
        payload["script"]["visual_beats"][2][
            "primary_action"
        ] = "固定展示门店空间"
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ) as mocked,
            self.assertRaisesRegex(ValueError, "静止补时"),
        ):
            generate_campaign_script_candidate(
                self.store,
                self.no_offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(mocked.call_count, 1)

    def test_none_mode_rejects_visible_person_action(self):
        route_id = "massage_first_visit"
        payload = model_payload(route_id)
        candidate = {
            **payload["idea"],
            "route_id": route_id,
            "script_json": payload["script"],
        }
        candidate["script_json"]["visual_beats"][1][
            "primary_action"
        ] = "工作人员抬手看向镜头，马上接住问题"
        with self.assertRaisesRegex(
            ValueError,
            "无人出镜脚本不能要求可见人物",
        ):
            upgrade_massage_candidate(
                candidate,
                presenter_mode="none",
            )

    def test_none_mode_does_not_treat_customer_as_visible_without_visual_relation(
        self,
    ):
        route_id = "massage_first_visit"
        payload = model_payload(route_id)
        candidate = {
            **payload["idea"],
            "route_id": route_id,
            "script_json": payload["script"],
        }
        candidate["script_json"]["visual_beats"][1][
            "primary_action"
        ] = "镜头锁定开场场景，对顾客疑问进行回应"
        upgraded = upgrade_massage_candidate(
            candidate,
            presenter_mode="none",
        )
        self.assertEqual(
            upgraded["script_json"]["presenter_mode"],
            "none",
        )

    def test_none_mode_rejects_person_asset_requirement(self):
        route_id = "massage_first_visit"
        payload = model_payload(route_id)
        payload["script"]["asset_requirements"]["requirements"].append({
            "requirement_id": "staff_person",
            "label": "工作人员",
            "purpose": "镜内回应",
            "allowed_asset_kinds": ["person"],
            "count": 1,
            "required": True,
            "used_by_visual_beats": ["reaction_beat"],
        })
        payload["script"]["visual_beats"][1][
            "asset_requirement_ids"
        ].append("staff_person")
        candidate = {
            **payload["idea"],
            "route_id": route_id,
            "script_json": payload["script"],
        }
        with self.assertRaisesRegex(
            ValueError,
            "无人出镜脚本不能声明人物素材需求",
        ):
            upgrade_massage_candidate(
                candidate,
                presenter_mode="none",
            )

    def test_explicit_presenter_requires_person_asset_slot(self):
        route_id = "massage_first_visit"
        payload = model_payload(route_id)
        candidate = {
            **payload["idea"],
            "route_id": route_id,
            "script_json": payload["script"],
        }
        with self.assertRaisesRegex(
            ValueError,
            "已选择人物出镜时",
        ):
            upgrade_massage_candidate(
                candidate,
                presenter_mode="platform",
            )
        deferred = upgrade_massage_candidate(
            candidate,
            presenter_mode="deferred",
        )
        self.assertEqual(
            deferred["script_json"]["presenter_mode"],
            "deferred",
        )

    def test_unknown_service_is_rejected_without_fixed_offer_list(self):
        route_id = "massage_first_visit"
        payload = model_payload(route_id)
        payload["script"]["dialogue_segments"][1][
            "exact_text"
        ] = "当然可以先体验草本热敷，再决定。"
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ) as mocked,
            self.assertRaisesRegex(
                ValueError,
                "事实表没有完整提供的具体服务",
            ),
        ):
            generate_campaign_script_candidate(
                self.store,
                self.no_offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(mocked.call_count, 1)

    def test_unknown_service_in_creative_metadata_is_also_rejected(self):
        route_id = "massage_first_visit"
        payload = model_payload(route_id)
        payload["idea"][
            "creative_event"
        ] = "画外音听见草本热敷后突然改口"
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ),
            self.assertRaisesRegex(
                ValueError,
                "事实表没有完整提供的具体服务",
            ),
        ):
            generate_campaign_script_candidate(
                self.store,
                self.no_offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )

    def test_declared_industry_term_is_allowed_only_as_a_generic_reference(self):
        offer = {
            "id": 91,
            "version": 1,
            "name": "精油经络开穴加手工三伏专用艾灸",
            "source_text": (
                "10分钟精油经络开穴，20分钟手工三伏专用艾灸"
            ),
            "components_confirmed": True,
            "components": [
                {
                    "component_id": "opening",
                    "name": "精油经络开穴",
                    "duration_text": "10分钟",
                },
                {
                    "component_id": "moxibustion",
                    "name": "手工三伏专用艾灸",
                    "duration_text": "20分钟",
                },
            ],
            "service_items": [
                "精油经络开穴",
                "手工三伏专用艾灸",
            ],
            "fact_source": "structured_offer",
        }
        facts = _campaign_dynamic_fact_payload(
            self.store,
            offer,
            [],
        )

        for claim in (
            "做推拿前先把问题问清楚",
            "第一次到按摩店，先看什么",
            "顾客把推拿项目的名字听反了",
            "武汉本地推拿门店日常",
            "精油开穴相关的门店服务场景",
            "艾灸相关的门店服务场景",
            "想体验三伏艾灸搭配经络开穴的顾客",
            "三伏调理团购，10分钟精油开穴加20分钟三伏艾灸",
            "三伏护理体验，先做精油开穴再做三伏艾灸",
        ):
            with self.subTest(claim=claim):
                self.assertEqual(
                    _campaign_unbound_service_claim_error(
                        claim,
                        facts,
                    ),
                    "",
                )

        for claim in (
            "今天带你看看泰式按摩",
            "当然可以先体验草本热敷",
            "60分钟调理套餐，10分钟精油开穴加20分钟三伏艾灸",
            "新增调理项目，10分钟精油开穴加20分钟三伏艾灸",
        ):
            with self.subTest(claim=claim):
                self.assertIn(
                    "事实表没有完整提供的具体服务",
                    _campaign_unbound_service_claim_error(
                        claim,
                        facts,
                    ),
                )

        no_industry_facts = _campaign_dynamic_fact_payload(
            {
                **self.store,
                "name": "某某推拿",
                "industry": "",
            },
            offer,
            [],
        )
        self.assertIn(
            "事实表没有完整提供的具体服务",
            _campaign_unbound_service_claim_error(
                "做推拿前先把问题问清楚",
                no_industry_facts,
            ),
        )

    def test_target_audience_cannot_recombine_service_and_industry_names(self):
        route_id = "massage_first_visit"
        offer = self.structured_component_offer()
        payload = model_payload(
            route_id,
            offer_line="60分钟全身传统推拿，再加20分钟草本热敷。",
        )
        payload["idea"]["target_audience"] = (
            "武汉想体验草本热敷推拿的顾客"
        )
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ) as mocked,
            self.assertRaisesRegex(
                ValueError,
                "目标人群只能描述顾客阶段或决策状态",
            ),
        ):
            generate_campaign_script_candidate(
                self.store,
                offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(mocked.call_count, 1)

    def test_quality_gate_rejects_unconfirmed_platform_cta(self):
        route_id = "massage_first_visit"
        payload = model_payload(route_id)
        payload["script"]["dialogue_segments"][-1][
            "exact_text"
        ] = "点击左下角抢购。"
        payload["script"]["cta"] = "点击左下角抢购。"
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ) as mocked,
            self.assertRaisesRegex(ValueError, "未确认平台动作"),
        ):
            generate_campaign_script_candidate(
                self.store,
                self.no_offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(mocked.call_count, 1)

    def test_current_offer_value_must_be_spoken_in_value_beat(self):
        route_id = "massage_local_benefit"
        offer = {
            **self.no_offer,
            "name": "本次到店团购",
            "deal_price": "99",
            "source_text": "本次到店团购价99元。",
            "fact_source": "merchant_offer_brief",
        }
        payload = model_payload(
            route_id,
            offer_line="本次到店团购价99元。",
        )
        payload["idea"]["core_selling_point"] = (
            "本次到店团购价99元。"
        )
        payload["script"]["dialogue_segments"][1]["exact_text"] = (
            "先别急，看看真实空间，再决定怎么体验。"
        )
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ) as mocked,
            self.assertRaisesRegex(
                ValueError,
                "当次项目价值必须实际出现在 value 节拍",
            ),
        ):
            generate_campaign_script_candidate(
                self.store,
                offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(mocked.call_count, 1)

    def test_selected_offer_hides_historical_main_project_from_prompt_facts(self):
        store = {
            **self.store,
            "main_project": "深层清洁与补水护理",
            "environment_strengths": ["护理区空间已确认"],
        }
        offer = self.structured_component_offer()
        facts = _campaign_dynamic_fact_payload(store, offer, [])
        self.assertEqual(
            facts["stable_store_profile"]["main_project"],
            "",
        )
        self.assertEqual(
            facts["stable_store_profile"]["environment_strengths"],
            ["护理区空间已确认"],
        )
        self.assertNotIn(
            "stable_main_project",
            {
                item["fact_id"] for item in facts["fact_table"]
            },
        )
        self.assertEqual(
            facts["current_campaign_offer"]["name"],
            offer["name"],
        )

    def test_rough_delivery_rows_do_not_repeat_continuing_dialogue(self):
        route_id = "massage_first_visit"
        payload = model_payload(route_id)
        candidate, source, _ = self.generate(route_id, payload)
        self.assertEqual(source, "volcengine")
        response = payload["script"]["dialogue_segments"][1][
            "exact_text"
        ]
        rows = candidate["shots"]
        self.assertEqual(
            sum(response in row["dialogue"] for row in rows),
            1,
        )
        self.assertTrue(
            all(row["storyboard_stage"] == "pre_material_rough"
                for row in rows)
        )
        self.assertTrue(
            all(row["required_assets"] == ["scene"] for row in rows)
        )

    def test_director_numbers_are_not_treated_as_offer_claims(self):
        route_id = "massage_first_visit"
        payload = model_payload(route_id)
        payload["script"]["visual_beats"][0]["camera"] = (
            "3秒推近，按9:16竖屏构图，15秒内完成"
        )
        candidate, source, _ = self.generate(route_id, payload)
        self.assertEqual(source, "volcengine")
        self.assertIn(
            "3秒推近",
            candidate["script_json"]["visual_beats"][0]["camera"],
        )

    def test_current_offer_allows_equivalent_numeric_format(self):
        route_id = "massage_local_benefit"
        offer = {
            **self.no_offer,
            "source_text": "本次50.0分钟传统推拿，团购价99.00元。",
            "fact_source": "merchant_offer_brief",
        }
        payload = model_payload(
            route_id,
            offer_line="本次99元能体验50分钟传统推拿。",
        )
        candidate, source, _ = self.generate(route_id, payload, offer)
        self.assertEqual(source, "volcengine")
        self.assertIn("99元", candidate["script_json"]["full_dialogue"])
        self.assertIn("50分钟", candidate["script_json"]["full_dialogue"])

    def test_structured_offer_fields_supply_price_and_duration_units(self):
        route_id = "massage_local_benefit"
        offer = {
            **self.no_offer,
            "deal_price": "99",
            "service_duration": "50",
            "service_items": ["传统推拿"],
            "fact_source": "structured_offer",
        }
        payload = model_payload(
            route_id,
            offer_line="本次99元能体验50分钟传统推拿。",
        )
        captured = {}

        def fake_chat(prompt, system, **kwargs):
            captured["prompt"] = prompt
            return json.dumps(payload, ensure_ascii=False)

        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                side_effect=fake_chat,
            ),
        ):
            candidate, source, _ = generate_campaign_script_candidate(
                self.store,
                offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(source, "volcengine")
        self.assertIn('"deal_price": "99元"', captured["prompt"])
        self.assertIn('"service_duration": "50分钟"', captured["prompt"])
        self.assertIn("99元", candidate["script_json"]["full_dialogue"])
        self.assertIn("50分钟", candidate["script_json"]["full_dialogue"])

    def test_component_fact_table_preserves_pairs_without_inferred_total(self):
        payload = _campaign_dynamic_fact_payload(
            self.store,
            self.structured_component_offer(),
            [],
        )
        facts = {
            item["fact_id"]: item["value"]
            for item in payload["fact_table"]
        }
        self.assertEqual(
            facts["current_campaign_component_1"],
            "60分钟全身传统推拿",
        )
        self.assertEqual(
            facts["current_campaign_component_2"],
            "20分钟草本热敷",
        )
        self.assertNotIn(
            "80分钟",
            json.dumps(payload["fact_table"], ensure_ascii=False),
        )

    def test_exact_component_duration_pairs_are_accepted(self):
        route_id = "massage_local_benefit"
        offer = self.structured_component_offer()
        payload = model_payload(
            route_id,
            offer_line="60分钟全身传统推拿，再加20分钟草本热敷。",
        )
        payload["script"].pop("fact_refs")
        candidate, source, _ = self.generate(route_id, payload, offer)
        self.assertEqual(source, "volcengine")
        self.assertEqual(
            candidate["script_json"]["fact_refs"],
            [
                "current_campaign_component_1",
                "current_campaign_component_2",
            ],
        )

    def test_model_fact_refs_are_ignored_and_derived_by_backend(self):
        route_id = "massage_local_benefit"
        offer = self.structured_component_offer()
        payload = model_payload(
            route_id,
            offer_line="60分钟全身传统推拿，再加20分钟草本热敷。",
            fact_refs=["model_copied_a_nonexistent_internal_id"],
        )
        candidate, source, _ = self.generate(route_id, payload, offer)
        self.assertEqual(source, "volcengine")
        self.assertEqual(
            candidate["script_json"]["fact_refs"],
            [
                "current_campaign_component_1",
                "current_campaign_component_2",
            ],
        )
        self.assertNotIn(
            "model_copied_a_nonexistent_internal_id",
            candidate["script_json"]["fact_refs"],
        )

    def test_swapped_component_durations_have_displayable_reason(self):
        route_id = "massage_local_benefit"
        offer = self.structured_component_offer()
        payload = model_payload(
            route_id,
            offer_line="60分钟草本热敷。",
            fact_refs=["made_up_id"],
        )
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ) as mocked,
            self.assertRaisesRegex(
                ValueError,
                "草本热敷.*20分钟.*60分钟.*没有改写台词",
            ),
        ):
            generate_campaign_script_candidate(
                self.store,
                offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(mocked.call_count, 1)

    def test_unconfirmed_total_duration_is_rejected(self):
        route_id = "massage_local_benefit"
        offer = self.structured_component_offer()
        payload = model_payload(
            route_id,
            offer_line="这一套一共80分钟。",
            fact_refs=["store_city", "current_campaign_offer"],
        )
        self.assert_generation_rejected(route_id, payload, offer)

    def test_confirmed_total_duration_can_be_used(self):
        route_id = "massage_local_benefit"
        offer = self.structured_component_offer(
            confirmed_total_duration="80分钟"
        )
        payload = model_payload(
            route_id,
            offer_line="这一套一共80分钟。",
            fact_refs=["store_city", "current_campaign_offer"],
        )
        candidate, source, _ = self.generate(route_id, payload, offer)
        self.assertEqual(source, "volcengine")
        self.assertIn("80分钟", candidate["script_json"]["full_dialogue"])

    def test_selected_offer_rejects_sibling_service_with_allowed_duration(self):
        route_id = "massage_local_benefit"
        offer = self.structured_component_offer()
        payload = model_payload(
            route_id,
            offer_line="20分钟手工三伏专用艾灸。",
            fact_refs=[
                "store_city",
                "current_campaign_component_2",
            ],
        )
        self.assert_generation_rejected(route_id, payload, offer)

    def test_price_substring_does_not_authorize_different_price(self):
        route_id = "massage_local_benefit"
        offer = {
            **self.no_offer,
            "source_text": "本次50分钟传统推拿，团购价99元。",
            "fact_source": "merchant_offer_brief",
        }
        payload = model_payload(
            route_id,
            offer_line="本次9元能体验50分钟传统推拿。",
        )
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ) as mocked,
            self.assertRaisesRegex(ValueError, "本次没有生成可用脚本"),
        ):
            generate_campaign_script_candidate(
                self.store,
                offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(mocked.call_count, 1)

    def test_unconfirmed_offer_and_service_claims_are_rejected(self):
        route_id = "massage_first_visit"
        payload = model_payload(
            route_id,
            offer_line="39元限时体验，还免费赠送一次。",
        )
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ) as mocked,
            self.assertRaisesRegex(ValueError, "本次没有生成可用脚本"),
        ):
            generate_campaign_script_candidate(
                self.store,
                self.no_offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(mocked.call_count, 1)

    def test_no_offer_rejects_bare_price_and_english_duration_claims(self):
        route_id = "massage_first_visit"
        for claim in ("今天只要99。", "这次可以体验50min。"):
            with self.subTest(claim=claim):
                payload = model_payload(route_id)
                payload["script"]["dialogue_segments"][0][
                    "exact_text"
                ] = claim
                payload["script"]["fact_refs"] = ["store_city"]
                self.assert_generation_rejected(route_id, payload)

    def test_unprovided_specific_service_names_are_rejected(self):
        route_id = "massage_first_visit"
        for service_name in ("泰式按摩", "采耳"):
            with self.subTest(service_name=service_name):
                payload = model_payload(route_id)
                payload["script"]["dialogue_segments"][0][
                    "exact_text"
                ] = f"今天带你看看{service_name}。"
                payload["script"]["fact_refs"] = ["store_city"]
                self.assert_generation_rejected(route_id, payload)

    def test_asset_requirement_cannot_be_optional(self):
        route_id = "massage_first_visit"
        payload = model_payload(route_id)
        payload["script"]["asset_requirements"]["requirements"][0][
            "required"
        ] = False
        self.assert_generation_rejected(route_id, payload)

    def test_concrete_asset_fact_must_bind_the_same_asset(self):
        route_id = "massage_visible_space"
        asset_evidence = [{
            "asset_id": 71,
            "kind": "scene",
            "name": "独立包间全景",
            "description": "图片能看到独立包间",
        }]
        payload = model_payload(route_id)
        payload["idea"]["visual_hook"] = "独立包间全景快速入画"
        payload["script"]["visual_beats"][0]["visual"] = (
            "独立包间从门口向内展开"
        )
        payload["script"]["fact_refs"] = [
            "model_should_not_copy_asset_fact_ids",
        ]
        payload["script"]["asset_requirements"]["requirements"][0][
            "evidence_asset_ids"
        ] = [71]
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ),
        ):
            candidate, source, _ = generate_campaign_script_candidate(
                self.store,
                self.no_offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
                asset_evidence=asset_evidence,
            )
        self.assertEqual(source, "volcengine")
        requirement = candidate["script_json"]["asset_requirements"][
            "requirements"
        ][0]
        self.assertEqual(requirement["evidence_asset_ids"], [71])
        self.assertIn(
            "asset_evidence_1",
            candidate["script_json"]["fact_refs"],
        )
        self.assertNotIn(
            "model_should_not_copy_asset_fact_ids",
            candidate["script_json"]["fact_refs"],
        )

        payload["script"]["asset_requirements"]["requirements"][0][
            "evidence_asset_ids"
        ] = []
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ),
            self.assertRaisesRegex(
                ValueError,
                "本次没有生成可用脚本",
            ),
        ):
            generate_campaign_script_candidate(
                self.store,
                self.no_offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
                asset_evidence=asset_evidence,
            )

    def test_placeholder_offer_name_cannot_reauthorize_stale_numbers(self):
        route_id = "massage_first_visit"
        placeholder = {
            **self.no_offer,
            "name": "旧活动99元50分钟传统推拿",
            "source_text": "",
            "fact_source": "not_provided",
        }
        payload = model_payload(
            route_id,
            offer_line="本次99元能体验50分钟传统推拿。",
        )
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ) as mocked,
            self.assertRaisesRegex(ValueError, "本次没有生成可用脚本"),
        ):
            generate_campaign_script_candidate(
                self.store,
                placeholder,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(mocked.call_count, 1)

    def test_stale_offer_numbers_are_removed_from_stable_profile_prompt(self):
        route_id = "massage_first_visit"
        stale_store = {
            **self.store,
            "main_project": "老活动99元50分钟传统推拿",
            "source_text": "之前做过99元50分钟活动，现在不确定。",
        }
        captured = {}

        def fake_chat(prompt, system, **kwargs):
            captured["prompt"] = prompt
            return json.dumps(model_payload(route_id), ensure_ascii=False)

        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                side_effect=fake_chat,
            ),
        ):
            candidate, source, _ = generate_campaign_script_candidate(
                stale_store,
                self.no_offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(source, "volcengine")
        self.assertNotIn("99元", captured["prompt"])
        self.assertNotIn("50分钟", captured["prompt"])
        self.assertNotIn("99元", candidate["script_json"]["full_dialogue"])

    def test_invalid_structure_is_rejected_without_automatic_retry(self):
        route_id = "massage_first_visit"
        payload = model_payload(route_id)
        payload["script"]["visual_beats"] = [
            payload["script"]["visual_beats"][0]
        ]
        with (
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": "configured"},
            ),
            patch(
                "services.ad_script_generator_service._chat_json",
                return_value=json.dumps(payload, ensure_ascii=False),
            ) as mocked,
            self.assertRaisesRegex(ValueError, "本次没有生成可用脚本"),
        ):
            generate_campaign_script_candidate(
                self.store,
                self.no_offer,
                "douyin",
                [],
                "",
                route_id,
                presenter_mode="none",
                content_mode="boss_talk",
                script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
            )
        self.assertEqual(mocked.call_count, 1)


class MassageCreationRunTests(unittest.TestCase):
    def setUp(self):
        reset_server_state()
        self.user = next(
            item for item in server.DB["users"]
            if item["account"] == "meili001"
        )
        self.store = server.DB["stores"][0]
        self.store.update({
            "name": "光谷舒缓馆",
            "industry": "按摩推拿",
            "city": "武汉",
            "main_project": "按摩推拿到店服务",
            "description": "",
            "script_brief": "",
        })
        server.DB["store_offers"] = []
        server.DB["presenter_profiles"] = []
        server.DB["assets"] = [
            item for item in server.DB["assets"]
            if item.get("kind") != "scene"
        ]
        self.handler = server._InternalWorkflowHandler(self.user)

    def wait_for(self, run_id, statuses, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            run = next(
                item
                for item in server.DB["creation_runs"]
                if item["id"] == run_id
            )
            if run.get("status") in set(statuses):
                return run
            time.sleep(0.02)
        self.fail(f"任务未推进到 {statuses}：{run}")

    def create_ready_run(
        self,
        request_id,
        *,
        store_brief="",
        offer_brief="",
    ):
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "generate_campaign_script_candidate",
                side_effect=server_candidate,
            ),
        ):
            created = self.handler.api_post("/api/creation-runs", {
                "request_id": request_id,
                "mode": "scripts_first",
                "platform": "douyin",
                "content_mode": "boss_talk",
                "store_brief": store_brief,
                "offer_brief": offer_brief,
                "raw_instruction": "",
                "max_script_coin_cost": 0,
                "max_video_coin_cost": 0,
            })
            return self.wait_for(
                created["id"],
                {"scripts_ready", "failed"},
            )

    def test_minimal_store_can_generate_without_merchant_copy(self):
        self.store["offer_brief"] = "旧活动199元60分钟，已经下线。"
        ready = self.create_ready_run("minimal_store_dynamic_001")
        self.assertEqual(ready["status"], "scripts_ready")
        self.assertEqual(ready["store_brief"], "")
        self.assertEqual(ready["offer_brief"], "")
        self.assertEqual(ready["locked_facts_snapshot"]["store"]["name"], "光谷舒缓馆")
        self.assertEqual(ready["locked_facts_snapshot"]["store"]["city"], "武汉")
        self.assertFalse(
            ready["locked_facts_snapshot"]["offer"].get("source_text")
        )
        self.assertEqual(
            self.store["offer_brief"],
            "旧活动199元60分钟，已经下线。",
        )
        scripts = server.scripts_for_creation_run(ready)
        self.assertEqual(len(scripts), MASSAGE_SCRIPT_CANDIDATE_COUNT)
        all_dialogue = "\n".join(
            item["script_json"]["full_dialogue"]
            for item in scripts
        )
        self.assertNotIn("199元", all_dialogue)
        self.assertNotIn("60分钟", all_dialogue)

    def test_store_brief_never_overwrites_confirmed_identity(self):
        ready = self.create_ready_run(
            "identity_lock_dynamic_001",
            store_brief="我想拍一条杭州新店的感觉，但还没有文案。",
        )
        self.assertEqual(ready["status"], "scripts_ready")
        locked_store = ready["locked_facts_snapshot"]["store"]
        self.assertEqual(locked_store["name"], "光谷舒缓馆")
        self.assertEqual(locked_store["city"], "武汉")
        self.assertEqual(locked_store["industry"], "按摩推拿")

    def test_store_save_without_offer_field_preserves_legacy_value(self):
        self.store["offer_brief"] = "旧活动99元50分钟，仅留作历史记录。"
        with patch.object(server, "save_db", lambda db: None):
            saved = self.handler.api_put("/api/store", {
                "name": "光谷舒缓馆",
                "city": "武汉",
                "script_brief": "",
                "script_profile_saved": True,
            })
        self.assertEqual(
            saved["offer_brief"],
            "旧活动99元50分钟，仅留作历史记录。",
        )
        self.assertEqual(saved["script_brief"], "")

    def test_no_offer_placeholder_snapshot_excludes_old_main_project(self):
        old_main_project = "旧活动199元60分钟传统推拿"
        self.store["main_project"] = old_main_project
        ready = self.create_ready_run("placeholder_without_stale_main_001")
        self.assertEqual(ready["status"], "scripts_ready")
        locked_offer = ready["locked_facts_snapshot"]["offer"]
        self.assertIsNone(locked_offer["id"])
        self.assertEqual(locked_offer["source_text"], "")
        self.assertNotIn(
            old_main_project,
            json.dumps(locked_offer, ensure_ascii=False),
        )

    def test_selection_freezes_stable_id_snapshot_and_hash(self):
        ready = self.create_ready_run("selection_freeze_dynamic_001")
        self.assertEqual(ready["status"], "scripts_ready")
        scripts = server.scripts_for_creation_run(ready)
        selected = scripts[0]
        original_title = selected["title"]
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "generate_campaign_script_candidate",
                side_effect=server_candidate,
            ),
        ):
            self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/select-script",
                {
                    "script_id": selected["candidate_id"],
                    "script_index": 0,
                    "max_video_coin_cost": 0,
                },
            )
        run = next(
            item
            for item in server.DB["creation_runs"]
            if item["id"] == ready["id"]
        )
        self.assertEqual(
            run["selected_script_id"],
            selected["candidate_id"],
        )
        self.assertEqual(
            run["selected_script_hash"],
            server.script_snapshot_hash(
                run["selected_script_snapshot"]
            ),
        )
        self.assertEqual(
            run["selected_script_snapshot"]["title"],
            original_title,
        )
        record = next(
            item
            for item in server.DB["ad_ideas"]
            if item["id"] == run["idea_record_id"]
        )
        record["ideas_json"]["ideas"][0]["title"] = "后续数据被意外修改"
        frozen_scripts = server.scripts_for_creation_run(run)
        self.assertEqual(frozen_scripts[0]["title"], original_title)

    def test_deferred_presenter_becomes_none_when_script_needs_no_person(self):
        ready = self.create_ready_run("deferred_no_person_dynamic_001")
        self.assertEqual(ready["status"], "scripts_ready")
        self.assertTrue(ready["presenter_binding_deferred"])
        scene = {
            "id": 901,
            "store_id": self.store["id"],
            "kind": "scene",
            "name": "测试门店环境",
            "url": "/data/uploads/test-store-scene.png",
            "description": "真实门店空间",
            "scene_role": "other",
            "status": "normal",
            "created_at": server.now(),
        }
        server.DB["assets"].append(scene)
        scripts = server.scripts_for_creation_run(ready)
        with patch.object(server, "save_db", lambda db: None):
            selected = self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/select-script",
                {
                    "script_id": scripts[0]["candidate_id"],
                    "script_index": 0,
                    "max_video_coin_cost": 0,
                },
            )
            self.assertEqual(selected["status"], "awaiting_script_edit")
            with patch(
                (
                    "services.ad_script_generator_service."
                    "revise_campaign_script_dialogue"
                ),
                side_effect=(
                    lambda original_candidate, **_: original_candidate
                ),
                create=True,
            ):
                self.handler.api_post(
                    f"/api/creation-runs/{ready['id']}/confirm-script",
                    {
                        "candidate_id": selected["selected_script_id"],
                        "source_hash": selected["script_edit"][
                            "source_hash"
                        ],
                        "dialogue_segments": [],
                    },
                )
            waiting = self.wait_for(
                ready["id"],
                {"awaiting_materials", "failed"},
            )
            self.assertEqual(waiting["status"], "awaiting_materials")
            resumed = self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/resume",
                {
                    "asset_bindings": [
                        {
                            "requirement_id": "store_scene",
                            "asset_id": scene["id"],
                        }
                    ]
                },
            )
        self.assertEqual(resumed["presenter_mode"], "none")
        self.assertIsNone(resumed["person_asset_id"])
        self.assertFalse(resumed["presenter_binding_deferred"])

    def test_deferred_boss_talk_keeps_person_choice_when_script_requires_person(self):
        def candidate_with_person(**kwargs):
            candidate, source, warning = server_candidate(**kwargs)
            script = copy.deepcopy(candidate["script_json"])
            beat_ids = [
                beat["beat_id"] for beat in script["visual_beats"]
            ]
            script["asset_requirements"]["requirements"].insert(0, {
                "requirement_id": "reference_person",
                "label": "本条视频的参考人物",
                "purpose": "保持出镜人物形象一致",
                "allowed_asset_kinds": ["person"],
                "count": 1,
                "required": True,
                "used_by_visual_beats": beat_ids,
                "evidence_asset_ids": [],
            })
            for beat in script["visual_beats"]:
                beat["asset_requirement_ids"].insert(
                    0, "reference_person",
                )
            candidate["script_json"] = script
            return (
                upgrade_massage_candidate(
                    candidate,
                    presenter_mode="deferred",
                ),
                source,
                warning,
            )

        scene = {
            "id": 902,
            "store_id": self.store["id"],
            "kind": "scene",
            "name": "测试门店环境",
            "url": "/data/uploads/test-store-scene.png",
            "description": "真实门店空间",
            "scene_role": "other",
            "status": "normal",
            "created_at": server.now(),
        }
        server.DB["assets"].append(scene)
        server.ensure_platform_assets_for_store(server.DB, self.store)
        person = next(
            item for item in server.DB["assets"]
            if item.get("store_id") == self.store["id"]
            and item.get("kind") == "person"
            and item.get("is_platform_asset")
        )
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "generate_campaign_script_candidate",
                side_effect=candidate_with_person,
            ),
        ):
            created = self.handler.api_post("/api/creation-runs", {
                "request_id": "deferred_person_dynamic_001",
                "mode": "scripts_first",
                "platform": "douyin",
                "content_mode": "boss_talk",
                "raw_instruction": "",
                "max_script_coin_cost": 0,
                "max_video_coin_cost": 0,
            })
            ready = self.wait_for(
                created["id"],
                {"scripts_ready", "failed"},
            )
            scripts = server.scripts_for_creation_run(ready)
            selected = self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/select-script",
                {
                    "script_id": scripts[0]["candidate_id"],
                    "script_index": 0,
                    "max_video_coin_cost": 0,
                },
            )
            with patch(
                (
                    "services.ad_script_generator_service."
                    "revise_campaign_script_dialogue"
                ),
                side_effect=(
                    lambda original_candidate, **_: original_candidate
                ),
                create=True,
            ):
                self.handler.api_post(
                    f"/api/creation-runs/{ready['id']}/confirm-script",
                    {
                        "candidate_id": selected["selected_script_id"],
                        "source_hash": selected["script_edit"][
                            "source_hash"
                        ],
                        "dialogue_segments": [],
                    },
                )
            waiting = self.wait_for(
                ready["id"],
                {"awaiting_materials", "failed"},
            )
            self.assertEqual(waiting["status"], "awaiting_materials")
            self.assertTrue(waiting["presenter_binding_deferred"])
            self.assertEqual(
                [
                    item["requirement_id"]
                    for item in waiting["asset_plan_snapshot"][
                        "requirements"
                    ]
                ],
                ["reference_person", "store_scene"],
            )
            resumed = self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/resume",
                {
                    "asset_bindings": [
                        {
                            "requirement_id": "reference_person",
                            "asset_id": person["id"],
                        },
                        {
                            "requirement_id": "store_scene",
                            "asset_id": scene["id"],
                        },
                    ],
                },
            )
        self.assertEqual(resumed["presenter_mode"], "platform")
        self.assertEqual(resumed["person_asset_id"], person["id"])
        self.assertFalse(resumed["presenter_binding_deferred"])

    def test_explicit_none_presenter_cannot_be_changed_by_material_binding(self):
        person = {
            "id": 992,
            "store_id": self.store["id"],
            "kind": "person",
            "name": "测试平台人物",
            "status": "normal",
            "is_platform_asset": True,
        }
        server.DB["assets"].append(person)
        run = {
            "id": 991,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "presenter_mode": "none",
            "presenter_binding_deferred": False,
            "locked_facts_snapshot": {},
        }
        with self.assertRaisesRegex(
            server.CreationRunStageError,
            "已锁定为无人出镜",
        ):
            server.bind_creation_run_presenter(
                run,
                {
                    "confirmed": True,
                    "bindings": [{
                        "kind": "person",
                        "asset_id": person["id"],
                    }],
                },
            )

    def test_schema_seven_rejects_index_only_selection(self):
        ready = self.create_ready_run("stable_id_required_dynamic_001")
        self.assertEqual(ready["status"], "scripts_ready")
        with self.assertRaisesRegex(
            server.CreationRunStageError,
            "稳定标识",
        ):
            self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/select-script",
                {"script_index": 0},
            )

    def test_schema_seven_only_accepts_server_candidate_id(self):
        ready = self.create_ready_run("server_candidate_id_dynamic_001")
        self.assertEqual(ready["status"], "scripts_ready")
        scripts = server.scripts_for_creation_run(ready)
        model_script_id = scripts[0]["script_json"]["script_id"]
        with self.assertRaisesRegex(
            server.CreationRunStageError,
            "标识已经失效",
        ):
            self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/select-script",
                {
                    "script_id": model_script_id,
                    "script_index": 0,
                },
            )
        with self.assertRaisesRegex(
            server.CreationRunStageError,
            "顺序已经变化",
        ):
            self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/select-script",
                {
                    "script_id": scripts[0]["candidate_id"],
                    "script_index": 1,
                },
            )

    def test_formal_run_fails_without_model_and_creates_no_local_scripts(self):
        with (
            patch.object(server, "save_db", lambda db: None),
            patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": ""},
            ),
        ):
            created = self.handler.api_post("/api/creation-runs", {
                "request_id": "no_model_no_fallback_001",
                "mode": "scripts_first",
                "platform": "douyin",
                "content_mode": "boss_talk",
                "store_brief": "",
                "offer_brief": "",
                "raw_instruction": "",
                "max_script_coin_cost": 0,
                "max_video_coin_cost": 0,
            })
            failed = self.wait_for(created["id"], {"failed"})
        self.assertEqual(failed["status"], "failed")
        self.assertIsNone(failed.get("idea_record_id"))
        self.assertIsNone(failed.get("preview_id"))
        self.assertIsNone(failed.get("job_id"))
        self.assertEqual(
            [
                item
                for item in server.DB["ad_ideas"]
                if item.get("request_id") == "no_model_no_fallback_001"
            ],
            [],
        )


if __name__ == "__main__":
    unittest.main()
