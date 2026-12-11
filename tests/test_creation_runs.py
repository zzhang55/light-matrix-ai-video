import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tests._server_test_runtime import reset_server_state, server
from services import ad_script_generator_service
from services import video_pipeline_service as video_pipeline
from services.massage_script_service import (
    MASSAGE_C_END_SCRIPT_PACK,
    MASSAGE_C_END_SCRIPT_ROUTES,
    MASSAGE_SCRIPT_CANDIDATE_COUNT,
    MASSAGE_SCRIPT_STRATEGY_VERSION,
    upgrade_massage_candidate,
)


class CreationRunTests(unittest.TestCase):
    def setUp(self):
        reset_server_state()
        self.store = server.DB["stores"][0]
        self.user = next(
            item for item in server.DB["users"]
            if item["account"] == "meili001"
        )
        self.store.update({
            "name": "光谷舒缓馆",
            "industry": "养生馆",
            "city": "武汉",
            "main_project": "肩颈舒缓",
            "target_customers": ["久坐上班族"],
            "professional_strengths": ["服务流程清楚"],
            "environment_strengths": ["独立安静项目房"],
            "default_cta": "点开视频下方团购链接看详情",
        })
        server.ensure_platform_assets_for_store(server.DB, self.store)
        self.offer = {
            "id": 1,
            "store_id": self.store["id"],
            "name": "肩颈舒缓 60 分钟",
            "platforms": ["douyin"],
            "original_price": "298.00",
            "deal_price": "99.00",
            "service_items": ["肩颈舒缓"],
            "service_duration": "60 分钟",
            "benefits": ["赠热敷 10 分钟"],
            "target_customers": ["久坐上班族"],
            "selling_points": ["流程清楚"],
            "usage_limits": "需提前预约",
            "validity_text": "以团购页为准",
            "default_cta": "点开视频下方团购链接看详情",
            "status": "active",
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["store_offers"].append(self.offer)
        self.store["default_offer_id"] = self.offer["id"]
        server.DB["model_profiles"].append({
            "id": "local-creation-test",
            "display_name": "本地一键成片测试",
            "provider": "local",
            "model": "local-test",
            "availability": "available",
            "max_reference_images": 9,
        })
        self.legacy_campaign_generator = (
            server.generate_campaign_script_candidate
        )
        self.handler = server._InternalWorkflowHandler(self.user)

    def wait_for(self, run_id, predicate, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            run = next(
                item for item in server.DB["creation_runs"]
                if item["id"] == run_id
            )
            if predicate(run):
                return run
            time.sleep(0.02)
        self.fail(f"一键成片任务未在时限内推进：{run}")

    def create_run(self, request_id, **overrides):
        body = {
            "request_id": request_id,
            "offer_id": self.offer["id"],
            "platform": "douyin",
            "raw_instruction": "吸引光谷附近上班族，讲清团购",
            "content_mode": "ai_micro_story",
            "max_video_coin_cost": server.video_coin_cost_for_duration(12),
            "model_profile_id": "local-creation-test",
        }
        body.update(overrides)
        return self.handler.api_post("/api/creation-runs", body)

    def create_scripts_first_without_offer_id(
        self,
        request_id,
        *,
        store_brief="",
    ):
        body = {
            "request_id": request_id,
            "mode": "scripts_first",
            "platform": "douyin",
            "content_mode": "boss_talk",
            "raw_instruction": "",
            "max_script_coin_cost": 0,
            "max_video_coin_cost": 0,
        }
        if store_brief is not None:
            body["store_brief"] = store_brief
        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(server, "start_creation_run", return_value=False),
        ):
            return self.handler.api_post("/api/creation-runs", body)

    def test_scripts_first_auto_selects_only_active_offer_and_locks_version(self):
        self.offer.update({
            "version": 3,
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
        })
        created = self.create_scripts_first_without_offer_id(
            "single_offer_auto_select_001"
        )
        run = next(
            item for item in server.DB["creation_runs"]
            if item["id"] == created["id"]
        )
        self.assertEqual(run["offer_id"], self.offer["id"])
        self.assertEqual(run["offer_version"], 3)
        self.assertEqual(run["target_duration"], 15)
        self.assertEqual(
            run["locked_facts_snapshot"]["snapshot_meta"][
                "offer_selection_source"
            ],
            "single_active_offer",
        )
        self.assertEqual(
            run["locked_facts_snapshot"]["offer"]["components"][1]["name"],
            "草本热敷",
        )

    def test_scripts_first_requires_selection_when_multiple_offers_exist(self):
        second = {
            **json.loads(json.dumps(self.offer, ensure_ascii=False)),
            "id": 2,
            "name": "艾灸项目",
            "source_text": "10分钟精油经络开穴，20分钟手工三伏专用艾灸",
        }
        server.DB["store_offers"].append(second)
        self.store["default_offer_id"] = self.offer["id"]

        readiness = server.creation_readiness_for(
            self.user,
            platform="douyin",
        )
        offer_check = next(
            item for item in readiness["checks"]
            if item["key"] == "offer"
        )
        self.assertFalse(offer_check["ready"])
        self.assertIsNone(readiness["default_offer_id"])
        self.assertIn("多个团购项目", offer_check["message"])

        with self.assertRaises(server.CreationRunStageError) as raised:
            self.create_scripts_first_without_offer_id(
                "multiple_offers_require_choice_001"
            )
        self.assertEqual(raised.exception.status, 409)
        self.assertIn("多个团购项目", str(raised.exception))
        self.assertEqual(server.DB["creation_runs"], [])

    def test_creation_run_keeps_offer_snapshot_after_project_update(self):
        self.offer.update({
            "version": 1,
            "source_text": "60分钟全身传统推拿",
            "components_confirmed": True,
            "components": [{
                "component_id": "component_1",
                "name": "全身传统推拿",
                "duration_text": "60分钟",
                "duration_minutes": 60,
                "source_text": "60分钟全身传统推拿",
                "order": 1,
            }],
        })
        created = self.create_scripts_first_without_offer_id(
            "offer_version_snapshot_001"
        )
        run = next(
            item for item in server.DB["creation_runs"]
            if item["id"] == created["id"]
        )
        self.offer.update({
            "version": 2,
            "source_text": "20分钟草本热敷",
            "components": [{
                "component_id": "component_1",
                "name": "草本热敷",
                "duration_text": "20分钟",
                "duration_minutes": 20,
                "source_text": "20分钟草本热敷",
                "order": 1,
            }],
        })

        locked_offer = server._creation_offer(run)
        self.assertEqual(locked_offer["version"], 1)
        self.assertEqual(
            locked_offer["components"][0]["name"],
            "全身传统推拿",
        )
        self.assertNotIn(
            "草本热敷",
            json.dumps(locked_offer, ensure_ascii=False),
        )

    def test_scripts_first_uses_only_location_clauses_from_legacy_store_brief(self):
        self.store["script_brief"] = (
            "位于光谷软件园附近，地铁口步行约5分钟，"
            "主要做50分钟传统推拿和90分钟精油SPA，环境干净。"
        )
        created = self.create_scripts_first_without_offer_id(
            "legacy_store_brief_location_only_001",
            store_brief=None,
        )
        run = next(
            item for item in server.DB["creation_runs"]
            if item["id"] == created["id"]
        )
        locked_store = run["locked_facts_snapshot"]["store"]
        self.assertIn("光谷软件园附近", locked_store["source_text"])
        self.assertIn("地铁口步行约5分钟", locked_store["source_text"])
        self.assertNotIn("传统推拿", locked_store["source_text"])
        self.assertNotIn("精油SPA", locked_store["source_text"])
        self.assertNotIn("环境干净", locked_store["source_text"])

    def add_boss_profile_and_scenes(self):
        person = next(
            item for item in server.DB["assets"]
            if item.get("is_platform_asset")
        )
        response = self.handler.api_put("/api/presenter-profile", {
            "default_person_asset_id": person["id"],
            "display_name": "舒缓馆老板",
            "role_title": "门店老板",
            "persona_keywords": ["真诚", "实在"],
            "business_beliefs": ["不做一锤子买卖"],
            "service_promises": ["不强行推销"],
            "preferred_phrases": ["先了解再选择"],
            "forbidden_phrases": ["保证治愈"],
            "speaking_tone": "真诚自然",
            "voice_strategy": "provider_audio",
        })
        for asset_id, name in (
            (101, "门头"), (102, "前台"), (103, "项目房"),
        ):
            server.DB["assets"].append({
                "id": asset_id,
                "store_id": self.store["id"],
                "kind": "scene",
                "name": name,
                "url": f"/data/uploads/creation-{asset_id}.png",
                "description": name,
                "scene_role": "other",
                "status": "normal",
                "created_at": server.now(),
            })
        return response["profile"], person

    def workflow_patches(self):
        return (
            patch.object(server, "save_db", lambda db: None),
            patch.multiple(
                server,
                generate_campaign_script_candidate=Mock(
                    side_effect=self.generate_campaign_candidate,
                ),
                generate_local_life_storyboard=Mock(
                    side_effect=self.generate_storyboard,
                ),
            ),
            patch.object(server, "process_job", return_value=None),
        )

    def generate_storyboard(
        self,
        script_json,
        asset_plan,
        asset_bindings,
        bound_assets,
        model_profile,
    ):
        del bound_assets, model_profile
        segments = list(script_json.get("dialogue_segments") or [])
        phrases = []
        target_phrase_count = 4
        remaining_parts = target_phrase_count
        for segment_index, segment in enumerate(segments):
            text = str(segment.get("exact_text") or "")
            segments_left = len(segments) - segment_index
            part_count = max(
                1,
                remaining_parts - (segments_left - 1),
            )
            part_count = min(part_count, max(1, len(text)))
            cursor = 0
            for part_index in range(part_count):
                remaining_text = len(text) - cursor
                remaining_for_segment = part_count - part_index
                size = max(
                    1,
                    round(remaining_text / remaining_for_segment),
                )
                exact_text = text[cursor:cursor + size]
                cursor += size
                phrases.append({
                    "phrase_id": f"phrase_{len(phrases) + 1}",
                    "segment_id": segment["segment_id"],
                    "exact_text": exact_text,
                })
            remaining_parts -= part_count
        while len(phrases) < target_phrase_count:
            last = phrases[-1]
            if len(last["exact_text"]) <= 1:
                break
            suffix = last["exact_text"][-1:]
            last["exact_text"] = last["exact_text"][:-1]
            phrases.append({
                "phrase_id": f"phrase_{len(phrases) + 1}",
                "segment_id": last["segment_id"],
                "exact_text": suffix,
            })

        requirement_ids = [
            item["requirement_id"]
            for item in asset_plan.get("requirements") or []
        ]
        person_requirement_ids = [
            item["requirement_id"]
            for item in asset_plan.get("requirements") or []
            if "person" in (item.get("allowed_asset_kinds") or [])
        ]
        timings = ((0, 3.4), (3.4, 7.2), (7.2, 11.1), (11.1, 15))
        camera_rows = (
            ("中近景", "平视侧前方", "人物或空间主体居中", "短促推近", "开场反应"),
            ("近景", "轻微侧俯", "主体位于三分线", "侧向短跟", "回答动作"),
            ("细节特写", "俯拍四十五度", "动作轨迹贯穿画面", "快速下压", "服务证据"),
            ("广角中景", "平视正面", "空间纵深完整露出", "轻快拉远", "结尾动作"),
        )
        shots = []
        for index, phrase in enumerate(phrases[:4]):
            start, end = timings[index]
            visible_people = (
                list(person_requirement_ids)
                if person_requirement_ids else []
            )
            visual = (
                f"工作人员在真实门店完成第{index + 1}次状态变化"
                if visible_people else
                f"真实门店空间里的可见主体完成第{index + 1}次状态变化"
            )
            camera = camera_rows[index]
            shots.append({
                "shot_id": f"shot_{index + 1}",
                "start_seconds": start,
                "end_seconds": end,
                "purpose": f"推进锁定台词第{index + 1}段",
                "visual": visual,
                "primary_action": f"主体从动作{index + 1}切换到动作{index + 2}",
                "camera": {
                    "shot_size": camera[0],
                    "angle": camera[1],
                    "composition": camera[2],
                    "movement": camera[3],
                    "focus": camera[4],
                },
                "reference_requirement_ids": list(requirement_ids),
                "visible_person_requirement_ids": visible_people,
                "dialogue_phrase_ids": [phrase["phrase_id"]],
                "sound_continuity": "锁定声音连续并按原文说完",
                "transition": "hard_cut",
            })
        return {
            "storyboard_version": "local-life-storyboard/v1",
            "duration_seconds": 15,
            "dialogue_phrases": phrases[:4],
            "shots": shots,
        }

    def generate_campaign_candidate(self, **kwargs):
        if kwargs.get("script_pack_type") != MASSAGE_C_END_SCRIPT_PACK:
            with patch(
                "services.ad_script_generator_service.llm_config",
                return_value={"api_key": ""},
            ):
                return self.legacy_campaign_generator(**kwargs)
        route_id = kwargs["route_id"]
        visual_route_id = str(
            kwargs.get("visual_route_id") or "customer_state_change"
        )
        route = next(
            item
            for item in MASSAGE_C_END_SCRIPT_ROUTES
            if item["route_id"] == route_id
        )
        route_number = (
            [item["route_id"] for item in MASSAGE_C_END_SCRIPT_ROUTES]
            .index(route_id)
            + 1
        )
        presenter_mode = kwargs.get("presenter_mode") or "none"
        extra_instruction = str(
            kwargs.get("extra_instruction") or ""
        )
        has_person = (
            presenter_mode in ("platform", "own")
            or (
                presenter_mode == "deferred"
                and any(
                    term in extra_instruction
                    for term in ("老板", "店长", "工作人员出镜")
                )
            )
        )
        answer_visibility = "on_screen" if has_person else "voice_over"
        opening_lines = (
            "第一次来，这个项目到底怎么选？",
            "两个步骤，先做哪个才不会弄反？",
            "只看门店，服务细节怎么确认？",
            "刚下班这么累，现在该怎么选？",
            "这次团购，项目内容能说清楚吗？",
            "门店里这个动静，是在准备什么？",
            "项目做到哪一步，才算讲明白？",
            "进店先问哪一句，最容易选对？",
            "这个细节突然出现，前后差在哪？",
            "刚才被打断后，你为什么先点头？",
            "手里这件东西一拿开，会露出什么？",
            "路过这家店，第一眼先看哪里？",
        )
        opening_line = opening_lines[
            (route_number - 1) % len(opening_lines)
        ]
        offer = kwargs.get("offer") or {}
        price = str(offer.get("deal_price") or "").strip()
        if price.endswith(".00"):
            price = price[:-3]
        duration = str(
            offer.get("service_duration") or ""
        ).replace(" ", "")
        service_items = offer.get("service_items") or []
        service_name = (
            str(service_items[0]).strip()
            if service_items else
            str(offer.get("name") or "本次到店项目").strip()
        )
        offer_value = "".join(filter(None, (
            f"{price}元" if price else "",
            duration,
            service_name,
        ))) or "本次到店项目"
        cta_line = "想了解就先问问。"
        opening_assets = ["store_scene"]
        if has_person:
            opening_assets.insert(0, "speaker")
        all_beat_ids = [
            "trigger_beat",
            "reaction_beat",
            "value_beat",
            "cta_beat",
        ]
        requirements = [
            {
                "requirement_id": "store_scene",
                "label": "真实门店场景",
                "purpose": "承载本条脚本的门店画面",
                "allowed_asset_kinds": ["scene"],
                "count": 1,
                "required": True,
                "used_by_visual_beats": all_beat_ids,
                "evidence_asset_ids": [],
            }
        ]
        if has_person:
            requirements.insert(0, {
                "requirement_id": "speaker",
                "label": "出镜门店工作人员",
                "purpose": "由门店工作人员完成脚本中的镜内回答",
                "allowed_asset_kinds": ["person"],
                "count": 1,
                "required": True,
                "used_by_visual_beats": all_beat_ids,
                "evidence_asset_ids": [],
            })
        candidate = {
            "route_id": route_id,
            "visual_route_id": visual_route_id,
            "visual_route_name": visual_route_id,
            "direction_type": route["direction_type"],
            "direction_instruction": route["instruction"],
            "title": f"{route['direction_type']}方案{route_number}",
            "first_hook": opening_line,
            "visual_hook": f"{route['direction_type']}画面：{opening_line}",
            "creative_mechanism": (
                route.get("copy_brief") or route["instruction"]
            ),
            "creative_event": (
                f"{route['direction_type']}事件：{route['instruction']}"
            ),
            "interaction_trigger": (
                f"“{opening_line}”触发{route['direction_type']}的即时回应"
            ),
            "emotional_turn": (
                f"围绕{route['direction_type']}，从意外打断转为理解"
            ),
            "offer_value_expression": f"把{offer_value}放进回应而非念清单",
            "customer_tension": f"第一次到店前的顾虑{route_number}",
            "core_selling_point": f"用当次事实回应顾虑{route_number}",
            "why_this_works": (
                route.get("copy_brief") or
                f"用{route['direction_type']}解决一个真实问题"
            ),
            "target_audience": "附近有到店需求的人",
            "script_json": {
                "script_id": f"model_{route_id}",
                "visual_route": {
                    "visual_route_id": visual_route_id,
                    "name": visual_route_id,
                },
                "duration_seconds": 15,
                "creative_hook": opening_line,
                "dialogue_segments": [
                    {
                        "segment_id": "opening_line",
                        "speaker_role": "顾客画外音",
                        "visibility": "off_screen",
                        "exact_text": opening_line,
                        "delivery": "突然发问、带一点犹豫",
                        "start_at_hint": 0,
                    },
                    {
                        "segment_id": "reaction_line",
                        "speaker_role": (
                            "门店工作人员" if has_person else "门店画外音"
                        ),
                        "visibility": answer_visibility,
                        "exact_text": "先别急，我给你说清楚。",
                        "delivery": (
                            "被打断后抬眼、马上接住问题"
                            if has_person else
                            "短暂停顿后马上接住问题"
                        ),
                        "start_at_hint": 3,
                    },
                    {
                        "segment_id": "value_line",
                        "speaker_role": (
                            "门店工作人员" if has_person else "门店画外音"
                        ),
                        "visibility": answer_visibility,
                        "exact_text": f"这次就是{offer_value}。",
                        "delivery": "肯定、只说重点",
                        "start_at_hint": 6,
                    },
                    {
                        "segment_id": "cta_line",
                        "speaker_role": (
                            "门店工作人员" if has_person else "门店画外音"
                        ),
                        "visibility": answer_visibility,
                        "exact_text": cta_line,
                        "delivery": "放松、自然邀请",
                        "start_at_hint": 11,
                    },
                ],
                "visual_beats": [
                    {
                        "beat_id": "trigger_beat",
                        "start_seconds": 0,
                        "end_seconds": 3,
                        "narrative_role": "trigger",
                        "purpose": "第一秒让问题打断原状态",
                        "visual": f"真实门店中的第{route_number}种开场状态",
                        "primary_action": (
                            f"画外问题让主体动作在第{route_number}种节点中断"
                        ),
                        "camera": "中景快速推近",
                        "dialogue_segment_ids": ["opening_line"],
                        "sound_continuity": "顾客声音来自画外",
                        "asset_requirement_ids": opening_assets,
                    },
                    {
                        "beat_id": "reaction_beat",
                        "start_seconds": 3,
                        "end_seconds": 6,
                        "narrative_role": "reaction",
                        "purpose": (
                            "工作人员立刻接住问题"
                            if has_person else
                            "画外回答立刻接住问题"
                        ),
                        "visual": (
                            f"真实门店人物出现第{route_number}种反应状态"
                            if has_person else
                            f"真实门店场景切到第{route_number}种回应构图"
                        ),
                        "primary_action": (
                            f"人物抬眼并转向声音来源{route_number}"
                            if has_person else
                            f"画外回答触发场景焦点切换{route_number}"
                        ),
                        "camera": "中近景捕捉反应",
                        "dialogue_segment_ids": ["reaction_line"],
                        "sound_continuity": "回应紧接画外问题",
                        "asset_requirement_ids": opening_assets,
                    },
                    {
                        "beat_id": "value_beat",
                        "start_seconds": 6,
                        "end_seconds": 11,
                        "narrative_role": "value",
                        "purpose": "让当次项目价值进入同一事件",
                        "visual": f"真实门店场景承载第{route_number}种项目说明",
                        "primary_action": (
                            f"人物顺着回应指向当前项目线索{route_number}"
                            if has_person else
                            f"回答声音把画面切向当前项目线索{route_number}"
                        ),
                        "camera": "近景切门店细节",
                        "dialogue_segment_ids": ["value_line"],
                        "sound_continuity": "回答声音连续不重念",
                        "asset_requirement_ids": opening_assets,
                    },
                    {
                        "beat_id": "cta_beat",
                        "start_seconds": 11,
                        "end_seconds": 15,
                        "narrative_role": "cta",
                        "purpose": "自然邀请顾客继续了解",
                        "visual": f"真实门店中的第{route_number}种放松收口状态",
                        "primary_action": (
                            f"人物放松语气并完成第{route_number}种邀请动作"
                            if has_person else
                            f"画外声音放松并触发首尾呼应{route_number}"
                        ),
                        "camera": "中景轻快拉远",
                        "dialogue_segment_ids": ["cta_line"],
                        "sound_continuity": "语气自然落下",
                        "asset_requirement_ids": opening_assets,
                    },
                ],
                "asset_requirements": {
                    "requirements": requirements,
                    "selection_guidance": "按脚本实际需要选择素材",
                },
                "cta": cta_line,
                "fact_refs": ["current_campaign_offer"],
                "risk_notes": [],
                "campaign": {
                    "route_id": route_id,
                    "direction_type": route["direction_type"],
                    "presenter_profile": kwargs.get(
                        "presenter_profile"
                    ) or {},
                },
                "direction": {
                    "id": route_id,
                    "name": route["direction_type"],
                    "objective": route["instruction"],
                },
            },
        }
        return (
            upgrade_massage_candidate(
                candidate,
                presenter_mode=presenter_mode,
            ),
            "volcengine",
            None,
        )

    def material_bindings_for_run(self, run, *, person_asset_id=None):
        requirements = (
            (run.get("asset_plan_snapshot") or {}).get("requirements")
            or []
        )
        used = set()
        bindings = []
        for requirement in requirements:
            allowed = set(requirement.get("allowed_asset_kinds") or [])
            if "person" in allowed and person_asset_id:
                asset = next(
                    item for item in server.DB["assets"]
                    if item.get("id") == person_asset_id
                )
            else:
                asset = next(
                    item for item in server.DB["assets"]
                    if item.get("store_id") == run["store_id"]
                    and item.get("kind") in allowed
                    and item.get("status", "normal") == "normal"
                    and item.get("id") not in used
                )
            used.add(asset["id"])
            bindings.append({
                "requirement_id": requirement["requirement_id"],
                "asset_id": asset["id"],
            })
        return bindings

    def select_bind_and_wait(
        self,
        ready,
        script_index,
        *,
        person_asset_id=None,
        max_video_coin_cost=None,
    ):
        scripts = server.scripts_for_creation_run(ready)
        selected = self.handler.api_post(
            f"/api/creation-runs/{ready['id']}/select-script",
            {
                "script_index": script_index,
                "script_id": scripts[script_index]["candidate_id"],
                "max_video_coin_cost": (
                    server.video_coin_cost_for_duration(15)
                    if max_video_coin_cost is None
                    else max_video_coin_cost
                ),
            },
        )
        self.assertEqual(selected["status"], "awaiting_script_edit")
        self.assertEqual(server.DB["ad_previews"], [])
        with patch.object(
            ad_script_generator_service,
            "revise_campaign_script_dialogue",
            side_effect=lambda original_candidate, **_: original_candidate,
            create=True,
        ):
            confirmed = self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/confirm-script",
                {
                    "candidate_id": selected["selected_script_id"],
                    "source_hash": selected["script_edit"]["source_hash"],
                    "dialogue_segments": [],
                },
            )
        self.assertIn(
            confirmed["status"],
            ("resolving_assets", "awaiting_materials"),
        )
        waiting = self.wait_for(
            ready["id"],
            lambda item: item["status"] in (
                "awaiting_materials", "failed",
            ),
        )
        self.assertEqual(waiting["status"], "awaiting_materials")
        self.assertEqual(
            waiting["required_action"]["type"],
            "select_materials",
        )
        bindings = self.material_bindings_for_run(
            waiting,
            person_asset_id=person_asset_id,
        )
        self.handler.api_post(
            f"/api/creation-runs/{ready['id']}/resume",
            {"asset_bindings": bindings},
        )
        return self.wait_for(
            ready["id"],
            lambda item: bool(item.get("job_id"))
            or item["status"] in ("failed", "awaiting_confirmation"),
        )

    def test_failed_planning_can_return_to_selected_script_editor(self):
        candidate = {
            "candidate_id": "editable-selected-script",
            "title": "可返回修改的脚本",
            "script_json": {
                "duration_seconds": 15,
                "full_dialogue": "开场稍长一点。讲清项目。现在预约。",
                "dialogue_segments": [
                    {
                        "segment_id": "hook",
                        "speaker_role": "画外音",
                        "visibility": "voice_over",
                        "exact_text": "开场稍长一点。",
                    },
                    {
                        "segment_id": "body",
                        "speaker_role": "画外音",
                        "visibility": "voice_over",
                        "exact_text": "讲清项目。",
                    },
                    {
                        "segment_id": "cta",
                        "speaker_role": "画外音",
                        "visibility": "voice_over",
                        "exact_text": "现在预约。",
                    },
                ],
                "source_visual_requirements": "只用选中的真实门店场景，全程无字幕",
                "asset_requirements": {"requirements": []},
            },
        }
        candidate_hash = server.script_snapshot_hash(candidate)
        run_id = 8808
        idea_id = 8809
        preview_id = 8810
        plan_id = 8811
        bindings = {
            "confirmed": True,
            "bindings": [
                {
                    "requirement_id": "store_scene",
                    "asset_id": 10,
                }
            ],
        }
        run = {
            "id": run_id,
            "schema_version": 7,
            "flow_type": "local_campaign_v03",
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "mode": "scripts_first",
            "status": "failed",
            "stage_progress": server._creation_progress("failed"),
            "selected_script_index": 0,
            "selected_script_original_index": 0,
            "selected_script_id": candidate["candidate_id"],
            "selected_script_hash": candidate_hash,
            "selected_script_original_hash": candidate_hash,
            "selected_script_snapshot": json.loads(json.dumps(candidate)),
            "selected_script_original_dialogue_segments": (
                server.script_dialogue_segments(candidate)
            ),
            "selected_script_original_visual_brief": (
                server.script_visual_brief(candidate)
            ),
            "selection_confirmed": True,
            "script_edit_confirmed_at": server.now(),
            "idea_record_id": idea_id,
            "preview_id": preview_id,
            "video_plan_id": plan_id,
            "job_id": None,
            "asset_bindings_snapshot": json.loads(json.dumps(bindings)),
            "retryable_stage": "planning_video",
            "error_code": "storyboard_generation_failed",
            "error_message": "口播过长",
            "created_at": server.now(),
            "updated_at": server.now(),
            "finished_at": server.now(),
        }
        record = {
            "id": idea_id,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "ideas_json": {"ideas": [json.loads(json.dumps(candidate))]},
        }
        preview = {
            "id": preview_id,
            "creation_run_id": run_id,
            "user_id": self.user["id"],
            "status": "planned",
            "plan_id": plan_id,
            "script_json": json.loads(json.dumps(candidate["script_json"])),
        }
        plan = {
            "id": plan_id,
            "creation_run_id": run_id,
            "ad_preview_id": preview_id,
            "user_id": self.user["id"],
            "status": "draft",
        }
        server.DB["creation_runs"].append(run)
        server.DB["ad_ideas"].append(record)
        server.DB["ad_previews"].append(preview)
        server.DB["video_plans"].append(plan)

        with patch.object(server, "save_db", lambda db: None):
            reopened = self.handler.api_post(
                f"/api/creation-runs/{run_id}/edit-script",
                {},
            )

        self.assertEqual(reopened["status"], "awaiting_script_edit")
        self.assertEqual(reopened["script_edit"]["state"], "draft")
        self.assertFalse(run["selection_confirmed"])
        self.assertIsNone(run["video_plan_id"])
        self.assertEqual(run["asset_bindings_snapshot"], bindings)
        self.assertEqual(plan["status"], "invalidated")

        revised = json.loads(json.dumps(candidate))
        revised["script_json"]["dialogue_segments"][0][
            "exact_text"
        ] = "开场短一点。"
        revised["script_json"]["full_dialogue"] = (
            "开场短一点。讲清项目。现在预约。"
        )
        with (
            patch.object(
                ad_script_generator_service,
                "revise_campaign_script_dialogue",
                return_value=revised,
                create=True,
            ),
            patch.object(server, "start_creation_run", return_value=False),
            patch.object(server, "save_db", lambda db: None),
        ):
            confirmed = self.handler.api_post(
                f"/api/creation-runs/{run_id}/confirm-script",
                {
                    "candidate_id": candidate["candidate_id"],
                    "source_hash": reopened["script_edit"]["source_hash"],
                    "dialogue_segments": [
                        {
                            "segment_id": "hook",
                            "exact_text": "开场短一点。",
                        },
                        {
                            "segment_id": "body",
                            "exact_text": "讲清项目。",
                        },
                        {
                            "segment_id": "cta",
                            "exact_text": "现在预约。",
                        },
                    ],
                    "visual_brief": "只用选中的真实门店场景，全程无字幕",
                },
            )

        self.assertEqual(confirmed["status"], "resolving_assets")
        self.assertEqual(
            preview["script_json"]["dialogue_segments"][0]["exact_text"],
            "开场短一点。",
        )
        self.assertEqual(run["asset_bindings_snapshot"], bindings)

    def test_first_ready_script_can_end_batch_without_late_worker_writeback(self):
        profile, person = self.add_boss_profile_and_scenes()
        release_workers = threading.Event()
        call_lock = threading.Lock()
        call_count = 0

        def gated_candidate(**kwargs):
            nonlocal call_count
            with call_lock:
                call_count += 1
                position = call_count
            if position > 1:
                release_workers.wait(3)
            return self.generate_campaign_candidate(**kwargs)

        try:
            with (
                patch.object(server, "save_db", lambda db: None),
                patch.object(
                    server,
                    "generate_campaign_script_candidate",
                    side_effect=gated_candidate,
                ),
            ):
                created = self.create_run(
                    "creation_early_script_selection_001",
                    mode="scripts_first",
                    content_mode="boss_talk",
                    presenter_mode="platform",
                    presenter_profile_id=profile["id"],
                    person_asset_id=person["id"],
                    max_video_coin_cost=0,
                )

                def has_one_ready(run):
                    batch = server.script_batch_for_creation_run(run)
                    return bool(
                        batch
                        and any(
                            item.get("status") == "ready_ai"
                            for item in batch.get("candidates", [])
                        )
                    )

                generating = self.wait_for(
                    created["id"],
                    has_one_ready,
                )
                batch = server.script_batch_for_creation_run(generating)
                candidate = next(
                    item for item in batch["candidates"]
                    if item.get("status") == "ready_ai"
                )
                selected = self.handler.api_post(
                    f"/api/creation-runs/{created['id']}/select-script",
                    {
                        "candidate_id": candidate["candidate_id"],
                        "script_index": (
                            int(candidate["display_order"]) - 1
                        ),
                    },
                )

                self.assertEqual(
                    selected["status"],
                    "awaiting_script_edit",
                )
                self.assertEqual(batch["status"], "selected")
                self.assertEqual(
                    batch["selected_candidate_id"],
                    candidate["candidate_id"],
                )
                self.assertEqual(
                    batch["billing_authorization"]["status"],
                    "settled",
                )
                self.assertEqual(len(server.DB["ad_ideas"]), 1)
                self.assertEqual(
                    server.DB["ad_ideas"][0]["ideas_json"]["script_count"],
                    1,
                )
                self.assertEqual(
                    len(
                        server.DB["ad_ideas"][0]["ideas_json"]["ideas"]
                    ),
                    1,
                )
                self.assertEqual(server.DB["ad_previews"], [])
                self.assertTrue(all(
                    item is candidate
                    or item.get("status") == "ignored"
                    or item.get("selection_disposition")
                    == "ignored_after_selection"
                    for item in batch["candidates"]
                ))
        finally:
            release_workers.set()

        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and any(
            item.get("status") == "generating"
            for item in batch["candidates"]
        ):
            time.sleep(0.02)
        self.assertEqual(batch["status"], "selected")
        self.assertEqual(len(server.DB["ad_ideas"]), 1)
        self.assertTrue(all(
            item is candidate or item.get("status") == "ignored"
            for item in batch["candidates"]
        ))

    def test_selected_script_is_persisted_only_after_dialogue_confirmation(self):
        profile, person = self.add_boss_profile_and_scenes()
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_script_edit_gate_001",
                mode="scripts_first",
                content_mode="boss_talk",
                presenter_mode="platform",
                presenter_profile_id=profile["id"],
                person_asset_id=person["id"],
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item["status"] in (
                    "scripts_ready",
                    "failed",
                ),
            )
            self.assertEqual(ready["status"], "scripts_ready")
            scripts = server.scripts_for_creation_run(ready)
            selected = self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/select-script",
                {
                    "script_index": 0,
                    "candidate_id": scripts[0]["candidate_id"],
                },
            )
            self.assertEqual(selected["status"], "awaiting_script_edit")
            self.assertTrue(
                selected["script_edit"]["original_visual_brief"]
            )
            self.assertEqual(server.DB["ad_previews"], [])
            record_count = len(server.DB["ad_ideas"])
            replay = self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/select-script",
                {
                    "script_index": 0,
                    "candidate_id": scripts[0]["candidate_id"],
                },
            )
            self.assertEqual(replay["status"], "awaiting_script_edit")
            self.assertEqual(len(server.DB["ad_ideas"]), record_count)

            switched = self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/select-script",
                {
                    "script_index": 1,
                    "candidate_id": scripts[1]["candidate_id"],
                },
            )
            self.assertEqual(switched["status"], "awaiting_script_edit")
            self.assertEqual(
                switched["selected_script_id"],
                scripts[1]["candidate_id"],
            )
            self.assertFalse(switched["selection_confirmed"])
            self.assertEqual(len(server.DB["ad_ideas"]), record_count)

            selected = self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/select-script",
                {
                    "script_index": 0,
                    "candidate_id": scripts[0]["candidate_id"],
                },
            )

            source_segment = ready["selected_script_original_dialogue_segments"][0]
            source_text = source_segment["exact_text"]
            selected_text = source_text[:min(6, len(source_text))]
            snapshot_before_rewrite = json.loads(json.dumps(
                ready["selected_script_snapshot"],
                ensure_ascii=False,
            ))
            with patch.object(
                server,
                "rewrite_script_segment",
                return_value={
                    "selected_text": selected_text,
                    "replacement": "更自然的开头",
                },
            ):
                rewritten = self.handler.api_post(
                    f"/api/creation-runs/{ready['id']}/rewrite-segment",
                    {
                        "candidate_id": ready["selected_script_id"],
                        "source_hash": ready["selected_script_original_hash"],
                        "segment_id": source_segment["segment_id"],
                        "segment_text": source_text,
                        "selected_text": selected_text,
                        "instruction": "更口语化",
                    },
                )
            self.assertEqual(rewritten["replacement"], "更自然的开头")
            self.assertEqual(
                ready["selected_script_snapshot"],
                snapshot_before_rewrite,
            )

            original_visual = selected["script_edit"]["original_visual_brief"]
            visual_selection = original_visual[:min(6, len(original_visual))]
            with patch.object(
                server,
                "rewrite_script_segment",
                return_value={
                    "selected_text": visual_selection,
                    "replacement": "东方神话祥云光影",
                },
            ) as visual_rewrite:
                visual_result = self.handler.api_post(
                    f"/api/creation-runs/{ready['id']}/rewrite-segment",
                    {
                        "candidate_id": ready["selected_script_id"],
                        "source_hash": ready["selected_script_original_hash"],
                        "target_kind": "visual",
                        "segment_id": "visual_brief",
                        "segment_text": original_visual,
                        "selected_text": visual_selection,
                        "instruction": "加入东方神话元素",
                    },
                )
            self.assertEqual(
                visual_result["replacement"],
                "东方神话祥云光影",
            )
            self.assertEqual(
                visual_rewrite.call_args.kwargs["content_kind"],
                "visual",
            )

            current_draft_segments = [
                {
                    "segment_id": segment["segment_id"],
                    "exact_text": segment["exact_text"],
                }
                for segment in ready[
                    "selected_script_original_dialogue_segments"
                ]
            ]
            with patch.object(
                server,
                "collaborate_script_rewrite",
                return_value={
                    "action": "discuss",
                    "reply": "这版钩子有痛点，但还可以增加反差。",
                    "directions": [
                        {
                            "label": "痛点更直接",
                            "instruction": "开头直接点出肩背紧，正文更利落",
                        },
                        {
                            "label": "真人分享感",
                            "instruction": "改成顾客自然分享语气",
                        },
                    ],
                    "proposal": None,
                },
            ) as whole_rewrite:
                discussed = self.handler.api_post(
                    f"/api/creation-runs/{ready['id']}/rewrite-script",
                    {
                        "candidate_id": ready["selected_script_id"],
                        "source_hash": ready[
                            "selected_script_original_hash"
                        ],
                        "rewrite_action": "discuss",
                        "segments": current_draft_segments,
                        "visual_brief": original_visual,
                        "instruction": "这版有点平，我不知道怎么改",
                        "history": [],
                    },
                )
            self.assertEqual(discussed["action"], "discuss")
            self.assertEqual(len(discussed["directions"]), 2)
            self.assertEqual(
                whole_rewrite.call_args.kwargs["current_segments"],
                current_draft_segments,
            )
            self.assertEqual(
                ready["selected_script_snapshot"],
                snapshot_before_rewrite,
            )

            old_hash = ready["selected_script_hash"]
            original_snapshot = json.loads(json.dumps(
                ready["selected_script_snapshot"],
                ensure_ascii=False,
            ))
            draft_segments = [
                {
                    "segment_id": segment["segment_id"],
                    "exact_text": segment["exact_text"],
                }
                for segment in ready["selected_script_snapshot"][
                    "script_json"
                ]["dialogue_segments"]
            ]
            with self.assertRaisesRegex(
                server.CreationRunStageError,
                "脚本选择已经变化",
            ):
                self.handler.api_post(
                    f"/api/creation-runs/{ready['id']}/confirm-script",
                    {
                        "candidate_id": "stale-candidate",
                        "source_hash": (
                            ready["selected_script_original_hash"]
                        ),
                        "dialogue_segments": draft_segments,
                    },
                )
            with self.assertRaisesRegex(
                server.CreationRunStageError,
                "脚本原稿已经变化",
            ):
                self.handler.api_post(
                    f"/api/creation-runs/{ready['id']}/confirm-script",
                    {
                        "candidate_id": ready["selected_script_id"],
                        "source_hash": "stale-source-hash",
                        "dialogue_segments": draft_segments,
                    },
                )
            self.assertEqual(
                ready["selected_script_snapshot"],
                original_snapshot,
            )

            confirmed_visual = (
                "真实门店为主，加入东方神话的祥云和金色光影"
            )

            def revise(original_candidate, **kwargs):
                revised = json.loads(json.dumps(
                    original_candidate,
                    ensure_ascii=False,
                ))
                revised["script_json"]["dialogue_segments"][0][
                    "exact_text"
                ] = "这句是商家确认后的开场。"
                revised["script_json"]["source_visual_requirements"] = (
                    kwargs["visual_brief"]
                )
                return revised

            with (
                patch.object(
                    ad_script_generator_service,
                    "revise_campaign_script_dialogue",
                    side_effect=revise,
                    create=True,
                ),
                patch.object(
                    server,
                    "start_creation_run",
                    return_value=False,
                ),
            ):
                confirmed = self.handler.api_post(
                    f"/api/creation-runs/{ready['id']}/confirm-script",
                    {
                        "candidate_id": ready["selected_script_id"],
                        "source_hash": (
                            ready["selected_script_original_hash"]
                        ),
                        "dialogue_segments": [
                            {
                                "segment_id": segment["segment_id"],
                                "exact_text": (
                                    "这句是商家确认后的开场。"
                                    if index == 0
                                    else segment["exact_text"]
                                ),
                            }
                            for index, segment in enumerate(
                                ready["selected_script_snapshot"][
                                    "script_json"
                                ]["dialogue_segments"]
                            )
                        ],
                        "visual_brief": confirmed_visual,
                    },
                )

        self.assertEqual(confirmed["status"], "resolving_assets")
        self.assertNotEqual(ready["selected_script_hash"], old_hash)
        self.assertEqual(
            ready["selected_script_snapshot"]["script_json"][
                "dialogue_segments"
            ][0]["exact_text"],
            "这句是商家确认后的开场。",
        )
        self.assertEqual(
            ready["selected_script_snapshot"]["script_json"][
                "source_visual_requirements"
            ],
            confirmed_visual,
        )
        record = next(
            item for item in server.DB["ad_ideas"]
            if item["id"] == ready["idea_record_id"]
        )
        self.assertEqual(
            record["ideas_json"]["ideas"][0]["script_json"][
                "dialogue_segments"
            ][0]["exact_text"],
            "这句是商家确认后的开场。",
        )
        self.assertEqual(server.DB["ad_previews"], [])

    def test_micro_story_one_click_is_idempotent_and_needs_no_store_photo(self):
        balance_before = self.user["coin_balance"]
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run("creation_micro_idempotent_001")
            replay = self.create_run("creation_micro_idempotent_001")
            self.assertEqual(replay["id"], created["id"])
            self.assertTrue(replay["idempotent_replay"])
            run = self.wait_for(
                created["id"],
                lambda item: bool(item.get("job_id")) or item["status"] == "failed",
            )

        self.assertEqual(run["status"], "submitted")
        self.assertEqual(len(server.DB["ad_previews"]), 1)
        self.assertEqual(len(server.DB["video_plans"]), 1)
        self.assertEqual(len(server.DB["jobs"]), 1)
        plan = server.DB["video_plans"][0]
        job = server.DB["jobs"][0]
        self.assertEqual(plan["target_duration"], 12)
        self.assertEqual(plan["presenter_mode"], "generated")
        self.assertEqual(
            [shot["source_policy"] for shot in plan["shots"]],
            ["generated_world"] * 3,
        )
        self.assertEqual(plan["edit_plan_version"], "edit-plan/v1")
        self.assertEqual(job["creation_run_id"], run["id"])
        charges = [
            item for item in server.DB["coin_transactions"]
            if item.get("related_type") == "video_job"
        ]
        self.assertEqual(len(charges), 1)
        self.assertEqual(
            self.user["coin_balance"],
            balance_before - job["coin_cost"],
        )

    def test_creation_plan_disables_unresolved_bgm_before_real_composition(self):
        class FakeProvider:
            def generate_shot(self, job, shot):
                return {
                    "provider_job_id": f"fake-{job['id']}-{shot['order']}",
                    "result_url": (
                        f"/data/videos/fake-{job['id']}-{shot['order']}.mp4"
                    ),
                    "cost": 0,
                    "usage": {},
                }

        def fake_ffmpeg(command, timeout=120):
            Path(command[-1]).write_bytes(b"0" * 4096)
            return ""

        def fake_metadata(_path):
            job = server.DB["jobs"][0]
            return {
                "duration": sum(
                    float(shot.get("duration") or 0)
                    for shot in job["shot_jobs"]
                ),
                "width": 720,
                "height": 1280,
                "fps": "30/1",
                "video_codec": "h264",
                "audio_codec": "aac",
                "has_audio": True,
            }

        with tempfile.TemporaryDirectory(dir=server.ROOT / "runtime") as video_dir, patch.object(
            server,
            "save_db",
            lambda db: None,
        ), patch(
            "services.ad_script_generator_service.llm_config",
            return_value={"api_key": ""},
        ), patch.object(
            server,
            "provider_for_job",
            return_value=FakeProvider(),
        ), patch.object(
            server,
            "VIDEOS",
            Path(video_dir),
        ), patch.object(
            video_pipeline,
            "render_caption_png",
        ), patch.object(
            video_pipeline,
            "has_audio",
            return_value=False,
        ), patch.object(
            video_pipeline,
            "run",
            side_effect=fake_ffmpeg,
        ), patch.object(
            video_pipeline,
            "media_metadata",
            side_effect=fake_metadata,
        ):
            created = self.create_run("creation_bgm_guard_001")
            run = self.wait_for(
                created["id"],
                lambda item: bool(item.get("job_id"))
                or item["status"] == "failed",
            )
            deadline = time.monotonic() + 5
            job = None
            while time.monotonic() < deadline:
                job = next(
                    (
                        item for item in server.DB["jobs"]
                        if item.get("creation_run_id") == run["id"]
                    ),
                    None,
                )
                if job and job["status"] in ("success", "failed"):
                    break
                time.sleep(0.02)
            else:
                self.fail(f"视频任务未在时限内完成：{job}")

        self.assertEqual(run["status"], "submitted")
        self.assertEqual(job["status"], "success", job.get("error_message"))
        preview = server.DB["ad_previews"][0]
        source_postprocess = preview["script_json"]["postprocess"]
        self.assertTrue(source_postprocess["bgm_track_id"])
        edit_audio = job["plan_json"]["edit_plan"]["audio"]
        self.assertIsNone(edit_audio["bgm_track_id"])
        self.assertEqual(edit_audio["bgm_status"], "not_configured")
        self.assertEqual(
            edit_audio["music_mood"],
            source_postprocess["music_mood"],
        )
        self.assertFalse(job["compose_metadata"]["bgm_applied"])
        self.assertIsNone(job["compose_metadata"]["bgm_track_id"])

    def test_readiness_and_presenter_profile_follow_template_requirements(self):
        with patch.object(server, "save_db", lambda db: None), patch.dict(
            os.environ,
            {"DEFAULT_VIDEO_MODEL_ID": "local-creation-test"},
        ):
            story = server.creation_readiness_for(
                self.user,
                offer_id=self.offer["id"],
                content_mode="ai_micro_story",
            )
            boss_before = server.creation_readiness_for(
                self.user,
                offer_id=self.offer["id"],
                content_mode="boss_talk",
            )
            auto_before = server.creation_readiness_for(
                self.user,
                offer_id=self.offer["id"],
            )
            profile, person = self.add_boss_profile_and_scenes()
            boss_after = server.creation_readiness_for(
                self.user,
                offer_id=self.offer["id"],
                content_mode="boss_talk",
            )
            public = self.handler.api_get("/api/presenter-profile", {})

        self.assertTrue(story["ready"])
        self.assertFalse(boss_before["ready"])
        self.assertEqual(
            auto_before["recommended_content_mode"],
            "ai_micro_story",
        )
        self.assertTrue(boss_after["ready"])
        self.assertEqual(profile["default_person_asset_id"], person["id"])
        self.assertEqual(
            public["profile"]["default_person_asset_id"],
            person["id"],
        )

    def test_scripts_first_boss_keeps_native_sources_then_submits_once(self):
        profile, person = self.add_boss_profile_and_scenes()
        self.assertEqual(profile["default_person_asset_id"], person["id"])
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_boss_scripts_first_001",
                mode="scripts_first",
                content_mode="boss_talk",
                raw_instruction="老板真诚讲清楚团购和门店环境",
                max_video_coin_cost=server.video_coin_cost_for_duration(15),
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item["status"] in ("scripts_ready", "failed"),
            )
            self.assertEqual(ready["status"], "scripts_ready")
            self.assertEqual(
                ready["generation_strategy"]["id"],
                "massage-local-life-script-factory",
            )
            self.assertEqual(
                ready["generation_strategy"]["version"],
                MASSAGE_SCRIPT_STRATEGY_VERSION,
            )
            detail = self.handler.api_get(
                f"/api/creation-runs/{ready['id']}/scripts",
                {},
            )
            self.assertEqual(
                len(detail["scripts"]),
                MASSAGE_SCRIPT_CANDIDATE_COUNT,
            )
            batch = next(
                item for item in server.DB["ad_idea_batches"]
                if item["id"] == ready["script_batch_id"]
            )
            self.assertEqual(
                len({
                    item["visual_route_id"]
                    for item in batch["candidates"]
                }),
                MASSAGE_SCRIPT_CANDIDATE_COUNT,
            )
            self.assertEqual(
                len({
                    item["cta_route_id"]
                    for item in batch["candidates"]
                }),
                MASSAGE_SCRIPT_CANDIDATE_COUNT,
            )
            self.assertEqual(
                len({
                    script["visual_route_id"]
                    for script in detail["scripts"]
                }),
                MASSAGE_SCRIPT_CANDIDATE_COUNT,
            )
            self.assertEqual(
                len({
                    script["cta_route_id"]
                    for script in detail["scripts"]
                }),
                MASSAGE_SCRIPT_CANDIDATE_COUNT,
            )
            self.assertTrue(all(
                script["script_json"]["content_mode"] == "boss_talk"
                and script["script_json"]["duration"] == 15
                and script["script_json"]["generation_mode"]
                == "single_task"
                and len(script["script_json"]["shots"]) == 1
                and script["generation_strategy"]["id"]
                == "massage-local-life-script-factory"
                for script in detail["scripts"]
            ))
            submitted = self.select_bind_and_wait(
                ready,
                2,
                person_asset_id=person["id"],
            )

        self.assertEqual(submitted["status"], "submitted")
        preview = server.DB["ad_previews"][0]
        plan = server.DB["video_plans"][0]
        job = server.DB["jobs"][0]
        self.assertEqual(preview["person_asset_id"], person["id"])
        self.assertEqual(plan["person_asset_id"], person["id"])
        self.assertEqual(job["person_asset_id"], person["id"])
        self.assertEqual(
            [shot["source_policy"] for shot in plan["shots"]],
            ["generated_with_references"],
        )
        self.assertEqual(plan["generation_mode"], "single_task")
        self.assertEqual(plan["postprocess_mode"], "provider_passthrough")
        self.assertIsNone(plan["edit_plan"])
        self.assertEqual(len(server.DB["jobs"]), 1)

    def test_scripts_first_run_keeps_original_store_after_active_store_switch(self):
        profile, person = self.add_boss_profile_and_scenes()
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_store_switch_001",
                mode="scripts_first",
                content_mode="boss_talk",
                presenter_mode="platform",
                presenter_profile_id=profile["id"],
                person_asset_id=person["id"],
                max_video_coin_cost=server.video_coin_cost_for_duration(15),
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item["status"] in ("scripts_ready", "failed"),
            )
            self.assertEqual(ready["status"], "scripts_ready")
            other_store = {
                "id": max(item["id"] for item in server.DB["stores"]) + 1,
                "user_id": self.user["id"],
                "name": "切换后的另一家店",
                "industry": "养生馆",
                "city": "武汉",
                "main_project": "足疗",
                "created_at": server.now(),
            }
            server.DB["stores"].append(other_store)
            self.user["active_store_id"] = other_store["id"]

            submitted = self.select_bind_and_wait(
                ready,
                1,
                person_asset_id=person["id"],
            )

        self.assertEqual(submitted["status"], "submitted")
        for record in (
            server.DB["ad_previews"][0],
            server.DB["video_plans"][0],
            server.DB["jobs"][0],
        ):
            self.assertEqual(record["store_id"], self.store["id"])
            self.assertEqual(record["person_asset_id"], person["id"])

    def test_video_cost_pause_resumes_without_duplicate_plan_or_charge(self):
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_cost_confirmation_001",
                max_video_coin_cost=0,
            )
            waiting = self.wait_for(
                created["id"],
                lambda item: item["status"] in (
                    "awaiting_confirmation", "failed",
                ),
            )
            self.assertEqual(waiting["status"], "awaiting_confirmation")
            self.assertEqual(waiting["required_action"]["stage"], "video")
            self.assertEqual(len(server.DB["video_plans"]), 1)
            self.assertEqual(server.DB["jobs"], [])
            self.handler.api_post(
                f"/api/creation-runs/{waiting['id']}/resume",
                {
                    "max_video_coin_cost": waiting["coin_cost_snapshot"],
                },
            )
            submitted = self.wait_for(
                waiting["id"],
                lambda item: bool(item.get("job_id"))
                or item["status"] == "failed",
            )

        self.assertEqual(submitted["status"], "submitted")
        self.assertEqual(len(server.DB["video_plans"]), 1)
        self.assertEqual(len(server.DB["jobs"]), 1)
        self.assertEqual(
            len([
                item for item in server.DB["coin_transactions"]
                if item.get("related_type") == "video_job"
            ]),
            1,
        )

    def test_seven_steps_are_safe_read_only_history_with_confirmed_selection(self):
        self.add_boss_profile_and_scenes()
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_step_history_001",
                mode="scripts_first",
                content_mode="boss_talk",
                raw_instruction="老板真诚讲清楚团购和真实门店环境",
                max_video_coin_cost=server.video_coin_cost_for_duration(15),
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item["status"] in ("scripts_ready", "failed"),
            )
            self.assertEqual(ready["status"], "scripts_ready")
            ready_public = self.handler.api_get(
                f"/api/creation-runs/{ready['id']}/scripts",
                {},
            )

            self.assertEqual(ready_public["stage_index"], 3)
            self.assertEqual(len(ready_public["step_details"]), 7)
            self.assertEqual(
                [row["index"] for row in ready_public["step_details"]],
                list(range(1, 8)),
            )
            self.assertTrue(all(
                set(row) == {
                    "index",
                    "key",
                    "title",
                    "summary",
                    "items",
                    "available",
                    "is_current",
                }
                for row in ready_public["step_details"]
            ))
            self.assertEqual(
                [row["available"] for row in ready_public["step_details"]],
                [True, True, True, False, False, False, False],
            )
            self.assertFalse(ready_public["selection_confirmed"])
            selection_text = json.dumps(
                ready_public["step_details"][2],
                ensure_ascii=False,
            )
            self.assertIn("等待", selection_text)
            self.assertNotIn("本次选择了", selection_text)

            safe_history = json.dumps(
                ready_public["step_details"],
                ensure_ascii=False,
            )
            for secret_key in (
                "billing_authorization",
                "locked_facts_snapshot",
                "provider_job_id",
                "negative_prompt",
                "video_prompt",
                "prompt_template",
                "storage_key",
            ):
                self.assertNotIn(secret_key, safe_history)

            submitted = self.select_bind_and_wait(
                ready,
                2,
            )
            self.assertEqual(submitted["status"], "submitted")
            submitted_public = self.handler.api_get(
                f"/api/creation-runs/{ready['id']}/scripts",
                {},
            )

        self.assertTrue(submitted_public["selection_confirmed"])
        self.assertEqual(submitted_public["stage_index"], 5)
        self.assertEqual(
            [row["available"] for row in submitted_public["step_details"]],
            [True, True, True, True, True, False, False],
        )
        selection_text = json.dumps(
            submitted_public["step_details"][2],
            ensure_ascii=False,
        )
        self.assertIn("第 3 条", selection_text)
        self.assertIn("本次选择了", selection_text)
        self.assertTrue(
            submitted_public["step_details"][3]["items"],
        )
        self.assertTrue(
            submitted_public["step_details"][4]["is_current"],
        )

    def test_auto_content_mode_is_normalized_to_locked_no_presenter_boss_talk(self):
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_auto_compat_001",
                mode="scripts_first",
                content_mode="auto",
                presenter_mode="none",
                presenter_profile_id=None,
                person_asset_id=None,
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item["status"] in ("scripts_ready", "failed"),
            )

        self.assertEqual(ready["status"], "scripts_ready")
        self.assertEqual(ready["schema_version"], 7)
        self.assertEqual(ready["content_mode"], "boss_talk")
        self.assertEqual(ready["presenter_mode"], "none")
        self.assertIsNone(ready["person_asset_id"])
        self.assertEqual(ready["presenter_selection_source"], "explicit")
        self.assertEqual(
            ready["locked_facts_snapshot"]["presenter"]["mode"],
            "none",
        )

    def test_partial_script_batch_keeps_five_visible_slots_and_retry_finishes_run(self):
        attempts = {}
        failed_routes = []

        def fail_once(**kwargs):
            route_id = kwargs["route_id"]
            attempts[route_id] = attempts.get(route_id, 0) + 1
            if not failed_routes:
                failed_routes.append(route_id)
                raise ValueError("规范化后的脚本包含本次未确认的经营事实")
            return self.generate_campaign_candidate(**kwargs)

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "generate_campaign_script_candidate",
                side_effect=fail_once,
            ),
            patch.object(server, "process_job", return_value=None),
        ):
            created = self.create_run(
                "creation_partial_slots_001",
                mode="scripts_first",
                content_mode="boss_talk",
                presenter_mode="none",
                presenter_profile_id=None,
                person_asset_id=None,
                max_script_coin_cost=0,
                max_video_coin_cost=0,
            )
            waiting = self.wait_for(
                created["id"],
                lambda item: (
                    item.get("required_action") or {}
                ).get("type") == "select_script",
            )
            public = self.handler.api_get(
                f"/api/creation-runs/{created['id']}/scripts",
                {},
            )

            self.assertEqual(waiting["status"], "scripts_ready")
            self.assertEqual(public["script_batch"]["status"], "awaiting_retry")
            self.assertEqual(
                len(public["script_slots"]),
                MASSAGE_SCRIPT_CANDIDATE_COUNT,
            )
            self.assertEqual(public["script_batch"]["ready_count"], 2)
            failed_slot = next(
                item for item in public["script_slots"]
                if item["status"] == "failed"
            )
            failed_route = failed_routes[0]
            self.assertEqual(failed_slot["route_id"], failed_route)
            failed_visual_route = failed_slot["visual_route_id"]
            self.assertTrue(failed_visual_route)
            failed_cta_route = failed_slot["cta_route_id"]
            self.assertTrue(failed_cta_route)
            self.assertTrue(failed_slot["retryable"])
            self.assertIn("服务项目", failed_slot["failure_message"])
            self.assertTrue(all(
                item["result"] is not None
                for item in public["script_slots"]
                if item["status"] == "ready_ai"
            ))

            self.handler.api_post(
                (
                    f"/api/script-batches/{public['script_batch']['id']}"
                    f"/candidates/{failed_slot['candidate_id']}/retry"
                ),
                {},
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item["status"] in ("scripts_ready", "failed"),
            )

        self.assertEqual(ready["status"], "scripts_ready")
        self.assertIsNotNone(ready["idea_record_id"])
        self.assertEqual(attempts[failed_route], 2)
        finished = server.public_creation_run_response(
            ready,
            include_scripts=True,
        )
        self.assertTrue(finished["script_batch"]["all_ready"])
        self.assertEqual(
            [item["status"] for item in finished["script_slots"]],
            ["ready_ai"] * MASSAGE_SCRIPT_CANDIDATE_COUNT,
        )
        retried_slot = next(
            item for item in finished["script_slots"]
            if item["route_id"] == failed_route
        )
        self.assertEqual(
            retried_slot["visual_route_id"], failed_visual_route,
        )
        self.assertEqual(retried_slot["cta_route_id"], failed_cta_route)

    def test_partial_script_batch_can_select_ready_without_retrying_failure(self):
        failed_once = False

        def fail_one_candidate(**kwargs):
            nonlocal failed_once
            if not failed_once:
                failed_once = True
                raise ValueError(
                    "规范化后的脚本包含本次未确认的经营事实"
                )
            return self.generate_campaign_candidate(**kwargs)

        with (
            patch.object(server, "save_db", lambda db: None),
            patch.object(
                server,
                "generate_campaign_script_candidate",
                side_effect=fail_one_candidate,
            ),
            patch.object(server, "process_job", return_value=None),
        ):
            created = self.create_run(
                "creation_partial_select_ready_001",
                mode="scripts_first",
                content_mode="boss_talk",
                presenter_mode="none",
                presenter_profile_id=None,
                person_asset_id=None,
                max_script_coin_cost=0,
                max_video_coin_cost=0,
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item.get("status") == "scripts_ready",
            )
            public = self.handler.api_get(
                f"/api/creation-runs/{created['id']}/scripts",
                {},
            )
            ready_slot = next(
                item for item in public["script_slots"]
                if item["status"] == "ready_ai"
            )
            selected = self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/select-script",
                {
                    "candidate_id": ready_slot["candidate_id"],
                    "script_index": int(ready_slot["display_order"]) - 1,
                },
            )

        self.assertEqual(public["script_batch"]["ready_count"], 2)
        self.assertEqual(
            sum(
                item["status"] == "failed"
                for item in public["script_slots"]
            ),
            1,
        )
        self.assertEqual(selected["status"], "awaiting_script_edit")
        self.assertEqual(
            server.script_batch_for_creation_run(ready)["status"],
            "selected",
        )

    def test_old_failed_run_is_recovered_from_awaiting_retry_batch(self):
        run = {
            "id": 8801,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "status": "failed",
            "script_batch_id": 8802,
            "idea_record_id": None,
            "job_id": None,
            "error_code": "script_batch_awaiting_retry",
            "error_message": "有脚本未完成",
            "retryable_stage": "generating_scripts",
            "finished_at": server.now(),
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        candidates = []
        for index, route in enumerate(MASSAGE_C_END_SCRIPT_ROUTES, 1):
            failed = index > 2
            candidates.append({
                "candidate_id": f"recover-{index}",
                "route_id": route["route_id"],
                "direction_type": route["direction_type"],
                "display_order": index,
                "status": "failed" if failed else "ready_ai",
                "result": None if failed else {"title": f"已完成 {index}"},
                "failure_category": (
                    "candidate_error" if failed else None
                ),
                "failure_message": (
                    "脚本引用了不存在的事实 ID" if failed else None
                ),
                "retryable": failed,
            })
        batch = {
            "id": 8802,
            "flow_type": "local_campaign",
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "creation_run_id": run["id"],
            "status": "awaiting_retry",
            "idea_record_id": None,
            "billing_status": "reserved",
            "billing_authorization": {"status": "reserved"},
            "candidates": candidates,
        }
        server.DB["creation_runs"].append(run)
        server.DB["ad_idea_batches"].append(batch)

        changed = server.recover_creation_runs_for_script_batches(
            server.DB,
            lambda: "2026-07-30T18:00:00+08:00",
        )
        public = server.public_creation_run_response(
            run,
            include_scripts=True,
        )

        self.assertTrue(changed)
        self.assertEqual(run["status"], "scripts_ready")
        self.assertIsNone(run["finished_at"])
        self.assertEqual(
            run["required_action"]["type"],
            "select_script",
        )
        self.assertEqual(len(public["script_slots"]), 5)
        self.assertEqual(public["script_batch"]["ready_count"], 2)
        self.assertEqual(
            [item["retryable"] for item in public["script_slots"]],
            [False, False, True, True, True],
        )
        self.assertTrue(all(
            "门店资料" in item["failure_message"]
            for item in public["script_slots"][2:]
        ))
        self.assertEqual(
            server.active_creation_run_for(
                server.DB,
                self.user["id"],
                self.store["id"],
            )["id"],
            run["id"],
        )

    def test_cancel_partial_script_run_releases_batch_authorization(self):
        run = {
            "id": 8901,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "status": "generating_scripts",
            "script_batch_id": 8902,
            "idea_record_id": None,
            "job_id": None,
            "required_action": {
                "type": "retry_script_candidates",
            },
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        batch = {
            "id": 8902,
            "flow_type": "local_campaign",
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "creation_run_id": run["id"],
            "status": "awaiting_retry",
            "idea_record_id": None,
            "billing_status": "reserved",
            "billing_authorization": {"status": "reserved", "mode": "coins"},
            "candidates": [
                {
                    "candidate_id": f"cancel-{index}",
                    "status": "failed",
                    "retryable": True,
                }
                for index in range(1, 6)
            ],
        }
        server.DB["creation_runs"].append(run)
        server.DB["ad_idea_batches"].append(batch)

        with patch.object(server, "save_db", lambda db: None):
            response = self.handler.api_post(
                f"/api/creation-runs/{run['id']}/cancel",
                {"reason": "重新生成整组"},
            )

        self.assertEqual(response["status"], "cancelled")
        self.assertEqual(batch["status"], "cancelled")
        self.assertEqual(batch["billing_status"], "released")
        self.assertEqual(
            batch["billing_authorization"]["status"],
            "released",
        )
        self.assertIsNone(
            server.active_batch_for(
                server.DB,
                self.user["id"],
                store_id=self.store["id"],
            )
        )

    def test_cancelled_pre_submission_run_is_terminal_for_stale_worker(self):
        run = {
            "id": 8912,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "status": "planning_video",
            "script_batch_id": None,
            "idea_record_id": 10,
            "job_id": None,
            "required_action": None,
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["creation_runs"].append(run)

        with patch.object(server, "save_db", lambda db: None):
            response = self.handler.api_post(
                f"/api/creation-runs/{run['id']}/cancel",
                {"reason": "user_requested"},
            )
            # Simulate an older planner returning after cancellation.
            server._persist_creation_run(
                run,
                "submitting",
                coin_cost_snapshot=2935,
            )

        self.assertEqual(response["status"], "cancelled")
        self.assertEqual(run["status"], "cancelled")
        self.assertNotIn("coin_cost_snapshot", run)

    def test_cancel_unsubmitted_video_refunds_once_and_is_idempotent(self):
        self.user["coin_balance"] = 19065
        run = {
            "id": 8903,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "status": "submitted",
            "job_id": 8904,
            "required_action": None,
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        job = {
            "id": 8904,
            "template_id": 0,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "creation_run_id": run["id"],
            "status": "queued",
            "coin_cost": 2935,
            "coin_charged": True,
            "coin_refunded": False,
            "shot_jobs": [
                {
                    "id": 1,
                    "order": 1,
                    "status": "queued",
                    "provider_job_id": None,
                },
                {
                    "id": 2,
                    "order": 2,
                    "status": "queued",
                    "provider_job_id": None,
                },
            ],
        }
        server.DB["creation_runs"].append(run)
        server.DB["jobs"].append(job)
        transaction_count = len(server.DB["coin_transactions"])

        with patch.object(server, "save_db", lambda db: None):
            before = server.public_creation_run_response(run, self.handler)
            first = self.handler.api_post(
                f"/api/creation-runs/{run['id']}/cancel",
                {"reason": "user_requested"},
            )
            replay = self.handler.api_post(
                f"/api/creation-runs/{run['id']}/cancel",
                {"reason": "user_requested"},
            )
            active = self.handler.api_get(
                "/api/creation-runs",
                {"active": ["1"], "scope": ["all"]},
            )

        self.assertTrue(before["cancelability"]["can_cancel"])
        self.assertEqual(first["status"], "cancelled")
        self.assertTrue(first["coin_refunded"])
        self.assertFalse(first["cancelability"]["can_cancel"])
        self.assertEqual(
            first["cancelability"]["code"], "already_cancelled",
        )
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(active["items"], [])
        self.assertIsNone(active["active_run"])
        self.assertEqual(self.user["coin_balance"], 22000)
        self.assertEqual(run["status"], "cancelled")
        self.assertEqual(job["status"], "cancelled")
        self.assertEqual(
            [shot["status"] for shot in job["shot_jobs"]],
            ["cancelled", "cancelled"],
        )
        refunds = server.DB["coin_transactions"][transaction_count:]
        self.assertEqual(len(refunds), 1)
        self.assertEqual(refunds[0]["amount"], 2935)
        self.assertEqual(
            refunds[0]["related_type"], "video_job_cancel_refund",
        )

    def test_cancel_refuses_generating_video_without_claiming_provider_stop(self):
        self.user["coin_balance"] = 19065
        run = {
            "id": 8906,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "status": "generating_media",
            "job_id": 8907,
            "required_action": None,
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        job = {
            "id": 8907,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "creation_run_id": run["id"],
            "status": "generating_shot_1",
            "coin_cost": 2935,
            "coin_charged": True,
            "coin_refunded": False,
            "shot_jobs": [{
                "id": 1,
                "order": 1,
                # No task ID does not prove safety: the POST may be in flight.
                "status": "generating",
                "provider_job_id": None,
            }],
        }
        server.DB["creation_runs"].append(run)
        server.DB["jobs"].append(job)
        transaction_count = len(server.DB["coin_transactions"])

        with (
            patch.object(server, "save_db", lambda db: None),
            self.assertRaises(server.CreationRunStageError) as raised,
        ):
            self.handler.api_post(
                f"/api/creation-runs/{run['id']}/cancel",
                {"reason": "user_requested"},
            )

        self.assertEqual(raised.exception.status, 409)
        self.assertEqual(
            raised.exception.code, "provider_work_already_started",
        )
        self.assertFalse(
            raised.exception.payload["cancelability"]["can_cancel"]
        )
        self.assertEqual(run["status"], "generating_media")
        self.assertEqual(job["status"], "generating_shot_1")
        self.assertFalse(job["coin_refunded"])
        self.assertEqual(self.user["coin_balance"], 19065)
        self.assertEqual(
            len(server.DB["coin_transactions"]), transaction_count,
        )

    def test_cancel_refuses_ambiguous_submission_without_refund(self):
        self.user["coin_balance"] = 19065
        run = {
            "id": 8913,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "status": "failed",
            "job_id": 8914,
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        job = {
            "id": 8914,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "creation_run_id": run["id"],
            "status": "submission_ambiguous",
            "error_code": server.SEEDANCE_SUBMISSION_AMBIGUOUS_CODE,
            "coin_cost": 2935,
            "coin_charged": True,
            "coin_refunded": False,
            "shot_jobs": [{
                "id": 1,
                "order": 1,
                "status": "submission_ambiguous",
                "provider_job_id": None,
            }],
        }
        server.DB["creation_runs"].append(run)
        server.DB["jobs"].append(job)
        transaction_count = len(server.DB["coin_transactions"])

        with self.assertRaises(server.CreationRunStageError) as raised:
            self.handler.api_post(
                f"/api/creation-runs/{run['id']}/cancel",
                {"reason": "user_requested"},
            )

        self.assertEqual(raised.exception.status, 409)
        self.assertEqual(
            raised.exception.code, "provider_submission_ambiguous",
        )
        self.assertFalse(job["coin_refunded"])
        self.assertEqual(self.user["coin_balance"], 19065)
        self.assertEqual(
            len(server.DB["coin_transactions"]), transaction_count,
        )

    def test_cancelled_job_cannot_be_revived_by_waiting_worker(self):
        run = {
            "id": 8908,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "status": "submitted",
            "job_id": 8909,
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        job = {
            "id": 8909,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "creation_run_id": run["id"],
            "status": "queued",
            "coin_cost": 0,
            "coin_charged": False,
            "coin_refunded": False,
            "shot_jobs": [{
                "id": 1,
                "order": 1,
                "status": "queued",
                "provider_job_id": None,
            }],
        }
        server.DB["creation_runs"].append(run)
        server.DB["jobs"].append(job)

        with patch.object(server, "save_db", lambda db: None):
            server.cancel_unsubmitted_video_job(
                job["id"], self.user["id"], "user_requested",
            )
            with patch.object(
                server, "generate_job_shot_once",
            ) as generate:
                server.process_job(job["id"])

        generate.assert_not_called()
        self.assertEqual(job["status"], "cancelled")
        self.assertEqual(run["status"], "cancelled")

    def test_cancel_persistence_failure_rolls_back_refund_and_status(self):
        self.user["coin_balance"] = 19065
        run = {
            "id": 8915,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "status": "submitted",
            "job_id": 8916,
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        job = {
            "id": 8916,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "creation_run_id": run["id"],
            "status": "queued",
            "coin_cost": 2935,
            "coin_charged": True,
            "coin_refunded": False,
            "shot_jobs": [{
                "id": 1,
                "order": 1,
                "status": "queued",
                "provider_job_id": None,
            }],
        }
        server.DB["creation_runs"].append(run)
        server.DB["jobs"].append(job)
        transaction_count = len(server.DB["coin_transactions"])

        with (
            patch.object(
                server, "save_db", side_effect=OSError("disk full"),
            ),
            self.assertRaises(OSError),
        ):
            server.cancel_unsubmitted_video_job(
                job["id"], self.user["id"], "user_requested",
            )

        self.assertEqual(run["status"], "submitted")
        self.assertEqual(job["status"], "queued")
        self.assertFalse(job["coin_refunded"])
        self.assertEqual(self.user["coin_balance"], 19065)
        self.assertEqual(
            len(server.DB["coin_transactions"]), transaction_count,
        )

    def test_cancel_requires_creation_run_ownership(self):
        run = {
            "id": 8910,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "status": "scripts_ready",
            "job_id": None,
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["creation_runs"].append(run)
        other_user = {
            "id": 8911,
            "account": "othermerchant",
            "role": "merchant",
            "enabled": True,
        }
        server.DB["users"].append(other_user)
        other_handler = server._InternalWorkflowHandler(other_user)

        with self.assertRaises(server.CreationRunStageError) as raised:
            other_handler.api_post(
                f"/api/creation-runs/{run['id']}/cancel", {},
            )

        self.assertEqual(raised.exception.status, 404)
        self.assertEqual(run["status"], "scripts_ready")

    def test_multi_clip_requires_explicit_reference_binding(self):
        scene = {
            "id": 8905,
            "store_id": self.store["id"],
            "kind": "scene",
            "name": "服务包间",
            "status": "normal",
        }
        server.DB["assets"].append(scene)
        preview = {
            "asset_plan": {
                "version": 3,
                "person": {
                    "requirement": "unused",
                    "strategy": "no_people",
                },
                "scene": {
                    "requirement": "required",
                    "strategy": "store_reference",
                },
                "product": {"requirement": "unused"},
                "per_shot_requirements": [
                    {"shot_order": 1, "required_roles": ["scene"]},
                    {"shot_order": 2, "required_roles": ["scene"]},
                ],
            },
            "script_json": {
                "production": {"generation_mode": "multi_clip"},
                "asset_requirements": {
                    "selection_guidance": "先确认真实门店图",
                    "requirements": [{
                        "requirement_id": "store_scene",
                        "label": "真实门店场景",
                        "allowed_asset_kinds": ["scene"],
                        "count": 1,
                        "required": True,
                    }],
                },
            },
        }

        asset_plan = server._creation_asset_plan_for_selection(preview)
        bindings = server.normalize_asset_bindings(
            asset_plan,
            {
                "confirmed": True,
                "bindings": [{
                    "requirement_id": "store_scene",
                    "asset_id": scene["id"],
                }],
            },
            assets=server.DB["assets"],
            store_id=self.store["id"],
            max_reference_images=9,
        )
        material = server._material_selection_from_asset_bindings(
            asset_plan,
            bindings,
        )

        self.assertEqual(asset_plan["generation_mode"], "multi_clip")
        self.assertEqual(
            asset_plan["requirements"][0]["requirement_id"],
            "store_scene",
        )
        self.assertEqual(material["scene_asset_id"], scene["id"])
        self.assertEqual(
            material["shot_scene_assignments"],
            [
                {"shot_order": 1, "scene_asset_id": scene["id"]},
                {"shot_order": 2, "scene_asset_id": scene["id"]},
            ],
        )

    def test_visual_people_restore_person_slot_and_each_relevant_clip(self):
        preview = {
            "asset_plan": {
                "version": 3,
                "person": {
                    "requirement": "unused",
                    "strategy": "no_people",
                    "strategy_locked": True,
                },
                "scene": {
                    "requirement": "required",
                    "strategy": "store_reference",
                },
                "product": {"requirement": "unused"},
                "per_shot_requirements": [
                    {
                        "shot_order": 1,
                        "required_roles": ["scene"],
                        "reference_roles": ["scene"],
                        "person_strategy": "no_people",
                    },
                    {
                        "shot_order": 2,
                        "required_roles": ["scene"],
                        "reference_roles": ["scene"],
                        "person_strategy": "no_people",
                    },
                ],
                "shot_asset_roles": [
                    {"shot_order": 1, "use_person_reference": False},
                    {"shot_order": 2, "use_person_reference": False},
                ],
            },
            "script_json": {
                "production": {"generation_mode": "multi_clip"},
                "source_visual_requirements": (
                    "人物：普通上班族女生；场景：真实门店服务间"
                ),
                "visual_beats": [
                    {"beat_id": "trigger", "visual": "女生按揉肩颈"},
                    {"beat_id": "value", "visual": "技师完成推拿操作"},
                ],
                "shots": [
                    {"order": 1, "visual": "女生按揉肩颈"},
                    {"order": 2, "visual": "技师完成推拿操作"},
                ],
                "asset_requirements": {
                    "requirements": [{
                        "requirement_id": "store_scene",
                        "label": "真实门店场景",
                        "allowed_asset_kinds": ["scene"],
                        "count": 1,
                        "required": True,
                    }],
                },
            },
        }

        asset_plan = server._creation_asset_plan_for_selection(preview)

        self.assertEqual(
            [item["requirement_id"] for item in asset_plan["requirements"]],
            ["reference_person", "store_scene"],
        )
        self.assertEqual(asset_plan["person"]["strategy"], "brand_person")
        self.assertFalse(asset_plan["person"]["strategy_locked"])
        self.assertTrue(all(
            "person" in row["required_roles"]
            and row["person_strategy"] == "brand_person"
            for row in asset_plan["per_shot_requirements"]
        ))
        self.assertTrue(all(
            row["use_person_reference"]
            for row in asset_plan["shot_asset_roles"]
        ))
        self.assertIn("店员或店长", asset_plan["selection_guidance"])

    def test_customer_clip_never_receives_the_selected_staff_reference(self):
        preview = {
            "asset_plan": {
                "version": 3,
                "person": {
                    "requirement": "required",
                    "strategy": "brand_person",
                },
                "scene": {
                    "requirement": "required",
                    "strategy": "store_reference",
                },
                "product": {"requirement": "unused"},
                "per_shot_requirements": [
                    {
                        "shot_order": 1,
                        "required_roles": ["scene"],
                        "reference_roles": ["scene"],
                        "person_strategy": "generated_character",
                    },
                    {
                        "shot_order": 2,
                        "required_roles": ["person", "scene"],
                        "reference_roles": ["person", "scene"],
                        "person_strategy": "brand_person",
                    },
                ],
                "shot_asset_roles": [
                    {"shot_order": 1, "use_person_reference": False},
                    {"shot_order": 2, "use_person_reference": True},
                ],
            },
            "script_json": {
                "production": {"generation_mode": "multi_clip"},
                "source_visual_requirements": (
                    "前半段匿名顾客痛点，后半段店员服务"
                ),
                "visual_beats": [
                    {"beat_id": "trigger", "visual": "顾客背影按揉肩颈"},
                    {"beat_id": "preparation", "visual": "店员准备用品"},
                ],
                "shots": [
                    {
                        "order": 1,
                        "visual": "顾客背影按揉肩颈；门店入口空镜",
                        "person_reference_policy": "anonymous_customer",
                    },
                    {
                        "order": 2,
                        "visual": "店员准备用品并完成服务操作",
                        "person_reference_policy": "brand_staff",
                    },
                ],
                "asset_requirements": {
                    "requirements": [
                        {
                            "requirement_id": "reference_person",
                            "label": "出镜店员或店长",
                            "allowed_asset_kinds": ["person"],
                            "count": 1,
                            "required": True,
                        },
                        {
                            "requirement_id": "store_scene",
                            "label": "真实门店场景",
                            "allowed_asset_kinds": ["scene"],
                            "count": 1,
                            "required": True,
                        },
                    ],
                },
            },
        }

        asset_plan = server._creation_asset_plan_for_selection(preview)

        first, second = asset_plan["per_shot_requirements"]
        self.assertEqual(first["person_strategy"], "generated_character")
        self.assertNotIn("person", first["required_roles"])
        self.assertEqual(second["person_strategy"], "brand_person")
        self.assertIn("person", second["required_roles"])
        self.assertFalse(
            asset_plan["shot_asset_roles"][0]["use_person_reference"]
        )
        self.assertTrue(
            asset_plan["shot_asset_roles"][1]["use_person_reference"]
        )

    def test_component_mismatch_failure_keeps_the_confirmed_pair_in_public_copy(self):
        message = server.merchant_failure_message(
            "candidate_error",
            (
                "文本模型本次没有生成可用脚本："
                "团购服务与时长不匹配："
                "「草本热敷」已确认是20分钟，脚本写成了60分钟。"
                "系统没有改写台词，请重新生成这一条"
            ),
        )

        self.assertEqual(
            message,
            (
                "「草本热敷」已确认是20分钟，脚本写成了60分钟。"
                "系统没有改写台词，请重新生成这一条"
            ),
        )

    def test_script_quality_failures_explain_the_problem_on_the_slot(self):
        self.assertEqual(
            server.merchant_failure_message(
                "candidate_error",
                (
                    "文本模型本次没有生成可用脚本："
                    "台词缺少可执行的情绪变化"
                ),
            ),
            "这条只有平铺直叙的介绍，没有人物情绪变化，请重写这一条",
        )
        self.assertEqual(
            server.merchant_failure_message(
                "candidate_error",
                (
                    "文本模型本次没有生成可用脚本："
                    "当次项目价值必须实际出现在 value 节拍的锁定台词中"
                ),
            ),
            "这条没有把本次团购内容真正说进台词，请重写这一条",
        )
        self.assertEqual(
            server.merchant_failure_message(
                "candidate_error",
                (
                    "文本模型本次没有生成可用脚本："
                    "结尾不能使用空泛寒暄“有空来”，"
                    "请明确告诉观众下一步做什么"
                ),
            ),
            "这条结尾没有明确告诉顾客下一步做什么，请重写这一条",
        )

    def test_circuit_breaker_failure_is_not_reported_as_content_review(self):
        self.assertEqual(
            server.merchant_failure_message(
                "circuit_open",
                "AI 服务暂时不可用，请 1 分钟后重试",
            ),
            "AI 服务刚刚连续超时，请 1 分钟后再试",
        )

    def test_network_failure_is_not_reported_as_content_review(self):
        self.assertEqual(
            server.merchant_failure_message(
                "network_error",
                "无法连接 AI 服务，请检查网络或稍后重试",
            ),
            "当前网络无法连接 AI 服务，请检查网络后再试",
        )

    def test_script_fact_failures_name_the_unconfirmed_item_on_the_slot(self):
        self.assertEqual(
            server.merchant_failure_message(
                "candidate_error",
                (
                    "文本模型本次没有生成可用脚本："
                    "脚本写入了事实表没有完整提供的具体服务“草本热敷”；"
                    "请逐字使用已确认的完整项目名"
                ),
            ),
            "这条写入了门店资料里没有确认的服务“草本热敷”，请重写这一条",
        )
        self.assertEqual(
            server.merchant_failure_message(
                "candidate_error",
                (
                    "文本模型本次没有生成可用脚本："
                    "脚本使用了没有对应事实或素材证明的“包间”"
                ),
            ),
            "这条写入了现有资料或场景图不能证明的“包间”，请重写这一条",
        )
        self.assertEqual(
            server.merchant_failure_message(
                "candidate_error",
                (
                    "文本模型本次没有生成可用脚本："
                    "目标人群只能描述顾客阶段或决策状态，"
                    "不能复述服务项目"
                ),
            ),
            "这条把服务项目写进了目标人群，请重写这一条",
        )

    def test_unsafe_claim_failure_names_the_blocked_word(self):
        self.assertEqual(
            server.merchant_failure_message(
                "candidate_error",
                (
                    "文本模型本次没有生成可用脚本："
                    "脚本包含不允许的疗效或绝对化表达：治愈"
                ),
            ),
            "这条用了不适合广告的疗效词“治愈”，系统没有让它直接发布",
        )

    def test_explicit_platform_presenter_is_locked_and_provider_id_is_private(self):
        profile, person = self.add_boss_profile_and_scenes()
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_platform_lock_001",
                mode="scripts_first",
                content_mode="boss_talk",
                presenter_mode="platform",
                presenter_profile_id=profile["id"],
                person_asset_id=person["id"],
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item["status"] in ("scripts_ready", "failed"),
            )
            public = self.handler.api_get(
                f"/api/creation-runs/{created['id']}/scripts",
                {},
            )

        self.assertEqual(ready["status"], "scripts_ready")
        self.assertEqual(ready["person_asset_id"], person["id"])
        self.assertEqual(ready["presenter_profile_id"], profile["id"])
        self.assertEqual(ready["presenter_selection_source"], "explicit")
        locked = ready["locked_facts_snapshot"]["presenter"]
        self.assertEqual(
            locked["provider_binding"]["volcengine_asset_id"],
            person["volcengine_asset_id"],
        )
        self.assertNotIn("locked_facts_snapshot", public)
        self.assertNotIn(
            person["volcengine_asset_id"],
            json.dumps(public, ensure_ascii=False),
        )
        batch = next(
            item for item in server.DB["ad_idea_batches"]
            if item.get("id") == ready.get("script_batch_id")
        )
        safe_profile = batch["locked_scope"]["presenter_profile"]
        self.assertEqual(safe_profile["display_name"], "舒缓馆老板")
        self.assertEqual(safe_profile["speaking_tone"], "真诚自然")
        self.assertNotIn("id", safe_profile)
        self.assertNotIn("default_person_asset_id", safe_profile)
        self.assertNotIn("provider_binding", safe_profile)
        self.assertNotIn(
            person["volcengine_asset_id"],
            json.dumps(batch["locked_scope"], ensure_ascii=False),
        )
        self.assertTrue(all(
            script["script_json"]["campaign"]["presenter_profile"]
            == safe_profile
            for script in ((next(
                item for item in server.DB["ad_ideas"]
                if item.get("id") == ready.get("idea_record_id")
            ).get("ideas_json") or {}).get("ideas") or [])
        ))

    def test_public_presenter_usability_matches_profile_save_validation(self):
        platform_person = next(
            item for item in server.DB["assets"]
            if item.get("is_platform_asset")
        )
        self.assertTrue(
            server.public_asset(platform_person)["presenter_usable"]
        )
        platform_person["volcengine_asset_id"] = "invalid-provider-id"
        public_platform = server.public_asset(platform_person)
        self.assertFalse(public_platform["presenter_usable"])
        self.assertEqual(public_platform["presenter_mode"], "platform")
        self.assertIn("绑定", public_platform["presenter_unavailable_reason"])
        with self.assertRaises(server.CreationRunStageError):
            self.handler.api_put("/api/presenter-profile", {
                "default_person_asset_id": platform_person["id"],
            })

        incomplete_own = {
            "id": 280,
            "store_id": self.store["id"],
            "kind": "person",
            "name": "缺失认证记录的店主",
            "url": "/data/uploads/incomplete-owner.png",
            "consent_checked": True,
            "volcengine_asset_id": "asset-incomplete-owner-001",
            "verification_request_id": 88,
            "verified_bound_at": server.now(),
            "status": "normal",
            "created_at": server.now(),
        }
        server.DB["assets"].append(incomplete_own)
        public_own = server.public_asset(incomplete_own)
        self.assertFalse(public_own["presenter_usable"])
        self.assertEqual(public_own["presenter_mode"], "own")
        self.assertIn("认证", public_own["presenter_unavailable_reason"])
        with self.assertRaises(server.CreationRunStageError):
            self.handler.api_put("/api/presenter-profile", {
                "default_person_asset_id": incomplete_own["id"],
            })

    def test_explicit_verified_own_presenter_is_accepted(self):
        own = {
            "id": 200,
            "store_id": self.store["id"],
            "kind": "person",
            "name": "认证店主",
            "url": "/data/uploads/verified-owner.png",
            "consent_checked": True,
            "volcengine_asset_id": "asset-verified-owner-001",
            "verification_request_id": 51,
            "verified_bound_at": server.now(),
            "status": "normal",
            "created_at": server.now(),
        }
        server.DB["assets"].append(own)
        server.DB["portrait_verifications"].append({
            "id": 51,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "person_asset_id": own["id"],
            "status": "completed",
            "consent_confirmed": True,
            "volcengine_asset_id": own["volcengine_asset_id"],
            "created_at": server.now(),
            "updated_at": server.now(),
        })
        with patch.object(server, "save_db", lambda db: None):
            profile = self.handler.api_put("/api/presenter-profile", {
                "default_person_asset_id": own["id"],
                "display_name": "认证店主",
            })["profile"]
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_verified_own_001",
                mode="scripts_first",
                content_mode="boss_talk",
                presenter_mode="own",
                presenter_profile_id=profile["id"],
                person_asset_id=own["id"],
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item["status"] in ("scripts_ready", "failed"),
            )

        self.assertEqual(ready["status"], "scripts_ready")
        self.assertEqual(ready["presenter_mode"], "own")
        self.assertEqual(ready["person_asset_id"], own["id"])

    def test_presenter_selection_rejects_cross_store_and_invalid_binding(self):
        other_store = {
            "id": 99,
            "user_id": 999,
            "name": "其他门店",
            "industry": "养生馆",
            "city": "武汉",
            "main_project": "推拿",
            "created_at": server.now(),
        }
        server.DB["stores"].append(other_store)
        server.ensure_platform_assets_for_store(server.DB, other_store)
        other_person = next(
            item for item in server.DB["assets"]
            if item.get("store_id") == other_store["id"]
            and item.get("is_platform_asset")
        )
        other_profile = {
            "id": 99,
            "store_id": other_store["id"],
            "default_person_asset_id": other_person["id"],
            "display_name": other_person["name"],
            "consent_status": "platform",
            "is_default": True,
            "status": "active",
        }
        server.DB["presenter_profiles"].append(other_profile)
        with self.assertRaises(server.CreationRunStageError) as crossed:
            self.create_run(
                "creation_cross_store_001",
                content_mode="boss_talk",
                presenter_mode="platform",
                presenter_profile_id=other_profile["id"],
                person_asset_id=other_person["id"],
            )
        self.assertEqual(crossed.exception.status, 409)

        profile, person = self.add_boss_profile_and_scenes()
        person["volcengine_asset_id"] = ""
        with self.assertRaises(server.CreationRunStageError) as unbound:
            self.create_run(
                "creation_unbound_platform_001",
                content_mode="boss_talk",
                presenter_mode="platform",
                presenter_profile_id=profile["id"],
                person_asset_id=person["id"],
            )
        self.assertEqual(unbound.exception.status, 409)
        self.assertIn("绑定", str(unbound.exception))

        unverified_own = {
            "id": 250,
            "store_id": self.store["id"],
            "kind": "person",
            "name": "未认证店主",
            "url": "/data/uploads/unverified-owner.png",
            "consent_checked": True,
            "volcengine_asset_id": "asset-unverified-owner-001",
            "status": "normal",
            "created_at": server.now(),
        }
        unverified_profile = {
            "id": 501,
            "store_id": self.store["id"],
            "default_person_asset_id": unverified_own["id"],
            "display_name": unverified_own["name"],
            "consent_status": "verified",
            "is_default": False,
            "status": "active",
        }
        server.DB["assets"].append(unverified_own)
        server.DB["presenter_profiles"].append(unverified_profile)
        with self.assertRaises(server.CreationRunStageError) as uncertified:
            self.create_run(
                "creation_unverified_own_001",
                content_mode="boss_talk",
                presenter_mode="own",
                presenter_profile_id=unverified_profile["id"],
                person_asset_id=unverified_own["id"],
            )
        self.assertEqual(uncertified.exception.status, 409)
        self.assertIn("认证", str(uncertified.exception))

    def test_presenter_profile_partial_update_preserves_existing_persona(self):
        profile, first_person = self.add_boss_profile_and_scenes()
        second_person = next(
            item for item in server.DB["assets"]
            if item.get("is_platform_asset")
            and item["id"] != first_person["id"]
        )
        with patch.object(server, "save_db", lambda db: None):
            updated = self.handler.api_put("/api/presenter-profile", {
                "default_person_asset_id": second_person["id"],
            })["profile"]

        self.assertEqual(
            updated["default_person_asset_id"], second_person["id"],
        )
        self.assertEqual(updated["display_name"], profile["display_name"])
        self.assertEqual(updated["role_title"], profile["role_title"])
        self.assertEqual(
            updated["persona_keywords"], profile["persona_keywords"],
        )
        self.assertEqual(
            updated["business_beliefs"], profile["business_beliefs"],
        )
        self.assertEqual(
            updated["forbidden_phrases"], profile["forbidden_phrases"],
        )

    def test_schema_five_run_does_not_follow_later_default_person_change(self):
        profile, first_person = self.add_boss_profile_and_scenes()
        second_person = next(
            item for item in server.DB["assets"]
            if item.get("is_platform_asset")
            and item["id"] != first_person["id"]
        )
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_person_change_001",
                mode="scripts_first",
                content_mode="boss_talk",
                presenter_mode="platform",
                presenter_profile_id=profile["id"],
                person_asset_id=first_person["id"],
                max_video_coin_cost=server.video_coin_cost_for_duration(15),
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item["status"] in ("scripts_ready", "failed"),
            )
            self.assertEqual(ready["status"], "scripts_ready")
            self.handler.api_put("/api/presenter-profile", {
                "default_person_asset_id": second_person["id"],
            })
            submitted = self.select_bind_and_wait(
                ready,
                0,
                person_asset_id=first_person["id"],
            )

        self.assertEqual(submitted["status"], "submitted")
        self.assertEqual(submitted["person_asset_id"], first_person["id"])
        self.assertEqual(
            server.DB["video_plans"][0]["person_asset_id"],
            first_person["id"],
        )
        self.assertEqual(
            server.DB["ad_previews"][0]["person_asset_id"],
            first_person["id"],
        )
        self.assertEqual(
            server.DB["jobs"][0]["person_asset_id"],
            first_person["id"],
        )

    def test_schema_five_plan_rejects_a_different_person(self):
        profile, first_person = self.add_boss_profile_and_scenes()
        second_person = next(
            item for item in server.DB["assets"]
            if item.get("is_platform_asset")
            and item["id"] != first_person["id"]
        )
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_plan_person_tamper_001",
                mode="scripts_first",
                content_mode="boss_talk",
                presenter_mode="platform",
                presenter_profile_id=profile["id"],
                person_asset_id=first_person["id"],
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item["status"] in ("scripts_ready", "failed"),
            )
            record = next(
                item for item in server.DB["ad_ideas"]
                if item.get("id") == ready.get("idea_record_id")
            )
            # This unit probes the plan-level presenter lock directly.  Put
            # the fixture in the same confirmed coordinator phases that the
            # real CreationRun reaches before preview and planning calls.
            ready["selection_confirmed"] = True
            ready["status"] = "resolving_assets"
            preview = server._ensure_creation_preview(
                ready, record, 0, self.handler,
            )
            ready["status"] = "planning_video"
            mismatched_bindings = self.material_bindings_for_run(
                {
                    **ready,
                    "asset_plan_snapshot": preview["asset_plan"],
                },
                person_asset_id=second_person["id"],
            )
            with self.assertRaises(
                server.CreationRunStageError
            ) as mismatch:
                self.handler.api_post("/api/video-plans", {
                    "creation_run_id": ready["id"],
                    "preview_id": preview["id"],
                    "asset_bindings": mismatched_bindings,
                    "model_profile_id": "local-creation-test",
                })

        self.assertEqual(mismatch.exception.status, 409)
        self.assertEqual(server.DB["video_plans"], [])

    def test_revoked_presenter_blocks_failed_shot_retry_and_provider_submit(self):
        profile, person = self.add_boss_profile_and_scenes()
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_retry_consent_001",
                content_mode="boss_talk",
                presenter_mode="platform",
                presenter_profile_id=profile["id"],
                person_asset_id=person["id"],
                max_video_coin_cost=server.video_coin_cost_for_duration(20),
            )
            waiting = self.wait_for(
                created["id"],
                lambda item: item["status"] in (
                    "awaiting_materials", "failed",
                ),
            )
            self.assertEqual(waiting["status"], "awaiting_materials")
            self.handler.api_post(
                f"/api/creation-runs/{waiting['id']}/resume",
                {"asset_bindings": self.material_bindings_for_run(
                    waiting,
                    person_asset_id=person["id"],
                )},
            )
            submitted = self.wait_for(
                created["id"],
                lambda item: bool(item.get("job_id"))
                or item["status"] == "failed",
            )
            self.assertEqual(submitted["status"], "submitted")
            job = server.DB["jobs"][0]
            shot = job["shot_jobs"][0]
            shot["status"] = "failed"
            shot["error"] = "供应商失败"
            job["status"] = "failed"
            person["consent_checked"] = False
            retry_count = shot["retry_count"]

            with self.assertRaises(
                server.CreationRunStageError
            ) as retry_error:
                self.handler.api_post(
                    f"/api/video-jobs/{job['id']}/shots/{shot['order']}/retry",
                    {},
                )

        self.assertEqual(retry_error.exception.status, 409)
        self.assertEqual(shot["status"], "failed")
        self.assertEqual(shot["retry_count"], retry_count)
        provider = server.SeedanceVideoProvider({
            "provider": "seedance",
            "model": "test-model",
        })
        with patch.object(provider, "_json_request") as request:
            with self.assertRaises(server.CreationRunStageError):
                provider.generate_shot(job, shot)
        request.assert_not_called()

    def test_binding_invalidation_pauses_locked_run_without_fallback(self):
        profile, person = self.add_boss_profile_and_scenes()
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_binding_invalidated_001",
                mode="scripts_first",
                content_mode="boss_talk",
                presenter_mode="platform",
                presenter_profile_id=profile["id"],
                person_asset_id=person["id"],
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item["status"] in ("scripts_ready", "failed"),
            )
            self.assertEqual(ready["status"], "scripts_ready")
            person["volcengine_asset_id"] = ""
            scripts = server.scripts_for_creation_run(ready)
            selected = self.handler.api_post(
                f"/api/creation-runs/{ready['id']}/select-script",
                {
                    "script_index": 0,
                    "script_id": scripts[0]["candidate_id"],
                },
            )
            self.assertEqual(selected["status"], "awaiting_script_edit")
            with patch.object(
                ad_script_generator_service,
                "revise_campaign_script_dialogue",
                side_effect=lambda original_candidate, **_: original_candidate,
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
            paused = self.wait_for(
                ready["id"],
                lambda item: item["status"] in (
                    "awaiting_materials", "failed",
                ),
            )

        self.assertEqual(paused["status"], "awaiting_materials")
        self.assertEqual(paused["person_asset_id"], person["id"])
        self.assertEqual(server.DB["video_plans"], [])
        self.assertEqual(server.DB["jobs"], [])

    def test_idempotent_replay_keeps_original_presenter_selection(self):
        profile, first_person = self.add_boss_profile_and_scenes()
        second_person = next(
            item for item in server.DB["assets"]
            if item.get("is_platform_asset")
            and item["id"] != first_person["id"]
        )
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_presenter_replay_001",
                mode="scripts_first",
                content_mode="boss_talk",
                presenter_mode="platform",
                presenter_profile_id=profile["id"],
                person_asset_id=first_person["id"],
            )
            self.handler.api_put("/api/presenter-profile", {
                "default_person_asset_id": second_person["id"],
            })
            replay = self.create_run(
                "creation_presenter_replay_001",
                mode="scripts_first",
                content_mode="boss_talk",
                presenter_mode="platform",
                presenter_profile_id=profile["id"],
                person_asset_id=second_person["id"],
            )
            ready = self.wait_for(
                created["id"],
                lambda item: item["status"] in ("scripts_ready", "failed"),
            )
            if ready["status"] == "scripts_ready":
                self.handler.api_post(
                    f"/api/creation-runs/{ready['id']}/cancel",
                    {},
                )

        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual(replay["id"], created["id"])
        self.assertEqual(replay["person_asset_id"], first_person["id"])

    def test_readiness_accepts_saved_briefs_and_explicit_no_presenter(self):
        self.store.update({
            "script_profile_saved": True,
            "script_brief": "武汉光谷肩颈舒缓门店，服务久坐上班族。",
            "offer_brief": "肩颈舒缓体验，具体价格与规则以门店确认为准。",
            "main_project": "",
        })
        server.DB["store_offers"].clear()
        server.DB["assets"].append({
            "id": 301,
            "store_id": self.store["id"],
            "kind": "scene",
            "name": "门店前台",
            "url": "/data/uploads/readiness-scene.png",
            "status": "normal",
            "created_at": server.now(),
        })
        with patch.dict(
            os.environ,
            {"DEFAULT_VIDEO_MODEL_ID": "local-creation-test"},
        ):
            readiness = server.creation_readiness_for(
                self.user,
                content_mode="boss_talk",
                presenter_mode="none",
            )

        checks = {item["key"]: item for item in readiness["checks"]}
        self.assertTrue(checks["store"]["ready"])
        self.assertTrue(checks["offer"]["ready"])
        self.assertTrue(checks["presenter"]["ready"])
        self.assertTrue(readiness["ready"])

    def test_readiness_allows_empty_offer_for_saved_minimum_script_profile(self):
        self.store.update({
            "script_profile_saved": True,
            "script_brief": "武汉光谷肩颈舒缓门店，服务久坐上班族。",
            "offer_brief": "",
            "main_project": "",
        })
        server.DB["store_offers"].clear()
        server.DB["assets"].append({
            "id": 351,
            "store_id": self.store["id"],
            "kind": "scene",
            "name": "门店环境",
            "url": "/data/uploads/empty-offer-scene.png",
            "status": "normal",
            "created_at": server.now(),
        })
        with patch.dict(
            os.environ,
            {"DEFAULT_VIDEO_MODEL_ID": "local-creation-test"},
        ):
            readiness = server.creation_readiness_for(
                self.user,
                content_mode="boss_talk",
                presenter_mode="none",
            )

        checks = {item["key"]: item for item in readiness["checks"]}
        self.assertTrue(readiness["ready"])
        self.assertTrue(checks["offer"]["ready"])
        self.assertFalse(checks["offer"]["blocking"])
        self.assertIn("常规引流", checks["offer"]["message"])
        self.assertIn("不会编造价格、福利", checks["offer"]["message"])
        self.assertIsNone(checks["offer"]["action"])

    def test_no_presenter_with_store_scenes_does_not_require_product_asset(self):
        for asset_id, name in ((401, "门头"), (402, "前台"), (403, "项目房")):
            server.DB["assets"].append({
                "id": asset_id,
                "store_id": self.store["id"],
                "kind": "scene",
                "name": name,
                "url": f"/data/uploads/no-person-{asset_id}.png",
                "description": name,
                "scene_role": "other",
                "status": "normal",
                "created_at": server.now(),
            })
        save_patch, llm_patch, job_patch = self.workflow_patches()
        with save_patch, llm_patch, job_patch:
            created = self.create_run(
                "creation_no_person_scenes_001",
                content_mode="boss_talk",
                presenter_mode="none",
                presenter_profile_id=None,
                person_asset_id=None,
                max_video_coin_cost=server.video_coin_cost_for_duration(20),
            )
            submitted = self.wait_for(
                created["id"],
                lambda item: bool(item.get("job_id"))
                or item["status"] in ("failed", "awaiting_materials"),
            )
            self.assertEqual(submitted["status"], "awaiting_materials")
            self.handler.api_post(
                f"/api/creation-runs/{submitted['id']}/resume",
                {"asset_bindings": self.material_bindings_for_run(
                    submitted,
                )},
            )
            submitted = self.wait_for(
                created["id"],
                lambda item: bool(item.get("job_id"))
                or item["status"] == "failed",
            )

        self.assertEqual(submitted["status"], "submitted")
        self.assertEqual(server.DB["video_plans"][0]["presenter_mode"], "none")
        self.assertIsNone(server.DB["video_plans"][0]["person_asset_id"])
        self.assertEqual(len(server.DB["jobs"]), 1)

    def test_schema_four_compatibility_still_uses_current_default_profile(self):
        profile, first_person = self.add_boss_profile_and_scenes()
        run = {
            "schema_version": 4,
            "store_id": self.store["id"],
            "presenter_mode": "platform",
            "person_asset_id": first_person["id"],
        }
        second_person = next(
            item for item in server.DB["assets"]
            if item.get("is_platform_asset")
            and item["id"] != first_person["id"]
        )
        with patch.object(server, "save_db", lambda db: None):
            self.handler.api_put("/api/presenter-profile", {
                "default_person_asset_id": second_person["id"],
            })

        self.assertEqual(profile["id"], server.DB["presenter_profiles"][0]["id"])
        self.assertEqual(
            server.locked_presenter_asset_for_run(run)["id"],
            second_person["id"],
        )

    def test_visual_duplicate_check_uses_actual_beats_not_route_labels(self):
        beats = [
            {
                "visual": "顾客肩背留在画面中，店员双手进入",
                "primary_action": "双手接触肩背并向下按压",
                "camera": "俯侧肩背近景轻跟",
            },
            {
                "visual": "同一双手沿肩线持续移动",
                "primary_action": "按压、移动并换落点",
                "camera": "侧上方操作近景横移",
            },
            {
                "visual": "店员双手退出，顾客仍在画面中",
                "primary_action": "双手松开并退出",
                "camera": "侧后方中近景轻拉",
            },
        ]
        candidates = [
            {
                "candidate_id": "script-a",
                "result": {
                    "visual_route_id": "staff_action_chain",
                    "script_json": {
                        "visual_design_source": "model_same_call",
                        "visual_beats": beats,
                    },
                },
            },
            {
                "candidate_id": "script-b",
                "result": {
                    "visual_route_id": "customer_state_change",
                    "script_json": {
                        "visual_design_source": "model_same_call",
                        "visual_beats": json.loads(json.dumps(beats)),
                    },
                },
            },
        ]

        self.assertEqual(
            server._duplicate_visual_candidate_ids(candidates),
            {"script-b"},
        )
        candidates[1]["result"]["script_json"]["visual_beats"][0] = {
            "visual": "顾客从侧后方尝试转动肩颈",
            "primary_action": "顾客抬肩后转动受限并停下",
            "camera": "侧后方人物中近景跟随",
        }
        candidates[1]["result"]["script_json"]["visual_beats"][2] = {
            "visual": "顾客重新转肩并自然放下肩部",
            "primary_action": "顾客完成转肩后缓慢落肩",
            "camera": "回到开场相近构图轻拉",
        }
        self.assertEqual(
            server._duplicate_visual_candidate_ids(candidates),
            set(),
        )


if __name__ == "__main__":
    unittest.main()
