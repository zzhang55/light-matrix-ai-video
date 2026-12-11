"""Formal merchant-entry regression for the 15-second local-life workflow.

This test intentionally mocks only the three external provider boundaries:
three script-model calls, one storyboard-model call, and one video provider.
The CreationRun coordinator, script batch, preview, material binding, final
storyboard, Seedance prompt compilation, video plan, and job worker all remain
the production implementations.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from tests._server_test_runtime import (
    assert_test_database_isolated,
    reset_server_state,
    server,
)
from services.massage_script_service import MASSAGE_SCRIPT_CANDIDATE_COUNT


class _FakeVideoProvider:
    """Write a provider-owned artifact while leaving the real job worker intact."""

    def __init__(self, root: Path):
        self.root = root
        self.calls = []

    def generate_shot(self, job, shot):
        self.calls.append(
            {
                "job_id": job["id"],
                "order": shot["order"],
                "duration": shot["duration"],
                "provider": (
                    job.get("model_profile_json") or {}
                ).get("provider"),
            }
        )
        public_url = (
            f"/data/videos/formal-e2e-job-{job['id']}"
            f"-shot-{shot['order']}.mp4"
        )
        output = self.root / public_url.lstrip("/")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"formal-creation-e2e-video" * 256)
        return {
            "provider_job_id": (
                f"formal-e2e-{job['id']}-{shot['order']}"
            ),
            "result_url": public_url,
            "cost": 0,
            "usage": {"billable_seconds": int(shot["duration"])},
        }


class FormalCreationE2ETests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            server.Handler,
        )
        cls.base_url = f"http://127.0.0.1:{cls.httpd.server_port}"
        cls.http_thread = threading.Thread(
            target=cls.httpd.serve_forever,
            daemon=True,
        )
        cls.http_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.http_thread.join(timeout=2)

    def setUp(self):
        reset_server_state()
        assert_test_database_isolated()
        self.store = server.DB["stores"][0]
        self.store.update(
            {
                "name": "光谷舒缓馆",
                "industry": "按摩推拿",
                "city": "武汉",
                "description": "",
                "main_project": "",
                "business_district": "",
                "address": "",
                "store_features": [],
                "professional_strengths": [],
                "environment_strengths": [],
                "target_customers": [],
                "information_items": [
                    {
                        "category": "professional_strength",
                        "value": "专业服务流程",
                        "confirmed": True,
                    }
                ],
                "default_cta": "想了解这套项目就先预约。",
                "default_platform": "douyin",
            }
        )
        self.offer = {
            "id": 1,
            "store_id": self.store["id"],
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
            "service_duration": "",
            "confirmed_total_duration": "",
            "benefits": [],
            "target_customers": [],
            "selling_points": [],
            "usage_limits": "",
            "validity_text": "",
            "default_cta": "想了解这套项目就先预约。",
            "fact_source": "structured_offer",
            "status": "active",
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["store_offers"].append(self.offer)
        self.store["default_offer_id"] = self.offer["id"]
        server.DB["assets"].extend(
            [
                {
                    "id": 9101,
                    "store_id": self.store["id"],
                    "user_id": self.store["user_id"],
                    "kind": "scene",
                    "name": "项目房全景",
                    "description": "门店真实项目房，能看到床铺与入口",
                    "scene_role": "room_wide",
                    "url": "/data/uploads/formal-e2e-room.png",
                    "status": "normal",
                    "created_at": server.now(),
                },
                {
                    "id": 9102,
                    "store_id": self.store["id"],
                    "user_id": self.store["user_id"],
                    "kind": "scene",
                    "name": "床铺毛巾细节",
                    "description": "折叠毛巾和床铺局部细节",
                    "scene_role": "service_detail",
                    "url": "/data/uploads/formal-e2e-detail.png",
                    "status": "normal",
                    "created_at": server.now(),
                },
            ]
        )
        server.DB["model_profiles"].append(
            {
                "id": "local-formal-e2e",
                "display_name": "本地正式入口回归",
                "enabled": True,
                "availability": "available",
                "provider": "local",
                "model": "local-formal-e2e-v1",
                "max_reference_images": 9,
                "duration_options": [15],
                "ratio": "9:16",
                "resolution": "720p",
                "supports_native_audio": True,
            }
        )

    def request_json(
        self,
        path,
        method="GET",
        body=None,
        token=None,
        timeout=8,
    ):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = (
            json.dumps(body, ensure_ascii=False).encode("utf-8")
            if body is not None
            else None
        )
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            headers=headers,
            method=method,
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def request_text(self, path):
        with urllib.request.urlopen(
            self.base_url + path,
            timeout=8,
        ) as response:
            return response.read().decode("utf-8")

    def wait_for_run(self, run_id, token, predicate, timeout=12):
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            last = self.request_json(
                f"/api/creation-runs/{run_id}/scripts",
                token=token,
            )
            if predicate(last):
                return last
            time.sleep(0.03)
        self.fail(f"正式创作任务未在时限内推进：{last}")

    @staticmethod
    def _script_payload(route):
        openings = {
            "massage_pain_seed": "等等，这个问题我是不是问到点上了？",
            "massage_project_compare": "这两个项目，我是不是拿反了？",
            "massage_trust_commitment": "先别介绍，刚才那个动作是做什么？",
            "massage_after_work": "下班到店，这两项原来能这样搭？",
            "massage_local_benefit": "这个项目组合，我真的没看错吧？",
            "massage_visible_space": "先让我看看，里面到底是什么样？",
            "massage_service_process": "刚才那一步，为什么要先这样准备？",
            "massage_first_visit": "第一次来，我该先看哪个细节？",
            "massage_sensory_detail": "等等，这个细节和我想的不一样？",
            "massage_staff_personality": "我突然这么问，你会怎么回答？",
            "massage_action_reveal": "这个动作做到一半，后面是什么？",
            "massage_local_discovery": "两个服务放一起，到底怎么理解？",
        }
        route_id = route["route_id"]
        direction = route["direction_type"]
        opening = openings[route_id]
        answer = "没看错，60分钟全身传统推拿，再加20分钟草本热敷。"
        cta = "想了解这套项目就先预约。"
        return {
            "idea": {
                "title": f"{direction}现场回应",
                "direction_type": direction,
                "customer_tension": f"顾客面对{direction}时拿不准",
                "core_selling_point": (
                    "用真实项目组合和门店素材把疑问说明白"
                ),
                "creative_mechanism": (
                    f"{direction}触发后的即时声音回应"
                ),
                "creative_event": (
                    "画外顾客突然发问，项目房与床铺细节立刻切换，"
                    "门店画外音随即把本次项目组合说清楚"
                ),
                "interaction_trigger": (
                    f"画外顾客用“{opening}”形成开场刺激"
                ),
                "emotional_turn": (
                    f"从{direction}带来的迟疑转为看懂项目组合"
                ),
                "offer_value_expression": (
                    "把60分钟全身传统推拿与20分钟草本热敷放进回应"
                ),
                "world_setting": "门店现有项目房与服务准备细节",
                "visual_hook": f"{direction}触发时镜头立刻推进",
                "product_role": "当次到店服务组合",
                "first_hook": opening,
                "why_this_works": (
                    f"{direction}先制造疑问，再让真实项目事实落地"
                ),
                "target_audience": "想先看懂项目再预约的人",
            },
            "script": {
                "script_id": f"model_{route_id}",
                "duration_seconds": 15,
                "creative_hook": opening,
                "dialogue_segments": [
                    {
                        "segment_id": "opening_voice",
                        "speaker_role": "画外顾客",
                        "visibility": "off_screen",
                        "exact_text": opening,
                        "delivery": "突然发问，带一点不确定",
                        "start_at_hint": 0,
                    },
                    {
                        "segment_id": "answer_voice",
                        "speaker_role": "门店画外音",
                        "visibility": "voice_over",
                        "exact_text": answer,
                        "delivery": "先肯定，再清楚说出两项服务",
                        "start_at_hint": 6,
                    },
                    {
                        "segment_id": "closing_voice",
                        "speaker_role": "门店画外音",
                        "visibility": "voice_over",
                        "exact_text": cta,
                        "delivery": "语速稍快，自然邀请",
                        "start_at_hint": 12,
                    },
                ],
                "visual_beats": [
                    {
                        "beat_id": "trigger_beat",
                        "start_seconds": 0,
                        "end_seconds": 3,
                        "narrative_role": "trigger",
                        "purpose": "用声音疑问立刻起题",
                        "visual": "项目房入口与床铺进入画面",
                        "primary_action": "镜头从门框前景快速推进",
                        "camera": "入口低机位中景",
                        "dialogue_segment_ids": ["opening_voice"],
                        "sound_continuity": "画外问题连续进入",
                        "asset_requirement_ids": ["room_wide"],
                    },
                    {
                        "beat_id": "reaction_beat",
                        "start_seconds": 3,
                        "end_seconds": 6,
                        "narrative_role": "reaction",
                        "purpose": "让疑问产生即时视觉反应",
                        "visual": "折叠毛巾与床铺局部细节进入画面",
                        "primary_action": "镜头横移后迅速下压到细节",
                        "camera": "细节俯拍近景",
                        "dialogue_segment_ids": ["opening_voice"],
                        "sound_continuity": "同一句画外问题跨切连续",
                        "asset_requirement_ids": ["service_detail"],
                    },
                    {
                        "beat_id": "value_beat",
                        "start_seconds": 6,
                        "end_seconds": 12,
                        "narrative_role": "value",
                        "purpose": "用已确认项目组成回答疑问",
                        "visual": "项目房空间与服务准备细节交替出现",
                        "primary_action": (
                            "镜头跟随回答在空间与细节之间切换"
                        ),
                        "camera": "空间广角与细节近景交替",
                        "dialogue_segment_ids": ["answer_voice"],
                        "sound_continuity": (
                            "门店画外回答连续，不重复台词"
                        ),
                        "asset_requirement_ids": [
                            "room_wide",
                            "service_detail",
                        ],
                    },
                    {
                        "beat_id": "cta_beat",
                        "start_seconds": 12,
                        "end_seconds": 15,
                        "narrative_role": "cta",
                        "purpose": "给出低压力下一步",
                        "visual": (
                            "镜头从毛巾细节拉回项目房完整空间"
                        ),
                        "primary_action": (
                            "镜头快速拉回并在结束前收住"
                        ),
                        "camera": "由近及远的广角",
                        "dialogue_segment_ids": ["closing_voice"],
                        "sound_continuity": "门店画外音自然收尾",
                        "asset_requirement_ids": [
                            "room_wide",
                            "service_detail",
                        ],
                    },
                ],
                "asset_requirements": {
                    "requirements": [
                        {
                            "requirement_id": "room_wide",
                            "label": "门店项目房全景",
                            "purpose": "承载入口、床铺与完整空间",
                            "allowed_asset_kinds": ["scene"],
                            "count": 1,
                            "required": True,
                            "used_by_visual_beats": [
                                "trigger_beat",
                                "value_beat",
                                "cta_beat",
                            ],
                            "evidence_asset_ids": [9101],
                        },
                        {
                            "requirement_id": "service_detail",
                            "label": "床铺和毛巾服务细节",
                            "purpose": (
                                "承载折叠毛巾与床铺局部细节"
                            ),
                            "allowed_asset_kinds": ["scene"],
                            "count": 1,
                            "required": True,
                            "used_by_visual_beats": [
                                "reaction_beat",
                                "value_beat",
                                "cta_beat",
                            ],
                            "evidence_asset_ids": [9102],
                        },
                    ],
                    "selection_guidance": (
                        "分别选择项目房全景与床铺毛巾细节原图"
                    ),
                },
                "cta": cta,
                "risk_notes": [],
            },
        }

    @staticmethod
    def _storyboard_for(model_input):
        script = model_input["selected_script"]
        segments = script["dialogue_segments"]
        if len(segments) != 3:
            raise AssertionError("测试脚本应保持三个锁定台词段")
        answer = segments[1]["exact_text"]
        answer_split = max(1, len(answer) // 2)
        phrases = [
            {
                "phrase_id": "p1",
                "segment_id": segments[0]["segment_id"],
                "exact_text": segments[0]["exact_text"],
            },
            {
                "phrase_id": "p2",
                "segment_id": segments[1]["segment_id"],
                "exact_text": answer[:answer_split],
            },
            {
                "phrase_id": "p3",
                "segment_id": segments[1]["segment_id"],
                "exact_text": answer[answer_split:],
            },
            {
                "phrase_id": "p4",
                "segment_id": segments[2]["segment_id"],
                "exact_text": segments[2]["exact_text"],
            },
        ]
        return {
            "duration_seconds": 15,
            "dialogue_phrases": phrases,
            "shots": [
                {
                    "shot_id": "shot_1",
                    "start_seconds": 0,
                    "end_seconds": 3.75,
                    "purpose": "开场声音触发后立即进入真实空间",
                    "visual": "项目房入口和床铺形成前后景",
                    "primary_action": "门框从前景快速移出画面",
                    "camera": {
                        "shot_size": "中景",
                        "angle": "入口平视",
                        "composition": "门框前景包住项目房纵深",
                        "movement": "快速推进",
                        "focus": "入口后的床铺",
                    },
                    "reference_requirement_ids": ["room_wide"],
                    "visible_person_requirement_ids": [],
                    "dialogue_phrase_ids": ["p1"],
                    "sound_continuity": "画外问题连续进入",
                    "transition": "动作硬切",
                },
                {
                    "shot_id": "shot_2",
                    "start_seconds": 3.75,
                    "end_seconds": 7.5,
                    "purpose": "用服务准备细节接住疑问",
                    "visual": "折叠毛巾和床铺局部进入画面",
                    "primary_action": "画面横移后下压到毛巾边缘",
                    "camera": {
                        "shot_size": "近景",
                        "angle": "轻俯拍",
                        "composition": "毛巾位于下三分之一交点",
                        "movement": "横移下压",
                        "focus": "折叠毛巾和床铺纹理",
                    },
                    "reference_requirement_ids": ["service_detail"],
                    "visible_person_requirement_ids": [],
                    "dialogue_phrase_ids": ["p2"],
                    "sound_continuity": "回答声音接续问题",
                    "transition": "匹配切",
                },
                {
                    "shot_id": "shot_3",
                    "start_seconds": 7.5,
                    "end_seconds": 11.25,
                    "purpose": "让两项已确认服务组成完整落地",
                    "visual": "毛巾细节与项目房纵深形成层次",
                    "primary_action": "镜头沿床铺边缘弧线移动",
                    "camera": {
                        "shot_size": "广角",
                        "angle": "低机位",
                        "composition": "床铺引导线指向房间纵深",
                        "movement": "短弧线移动",
                        "focus": "床铺边缘和项目房空间",
                    },
                    "reference_requirement_ids": [
                        "room_wide",
                        "service_detail",
                    ],
                    "visible_person_requirement_ids": [],
                    "dialogue_phrase_ids": ["p3"],
                    "sound_continuity": "同一回答声音连续跨切",
                    "transition": "声音桥硬切",
                },
                {
                    "shot_id": "shot_4",
                    "start_seconds": 11.25,
                    "end_seconds": 15,
                    "purpose": "在真实门店空间中完成预约邀请",
                    "visual": "毛巾细节向项目房完整空间展开",
                    "primary_action": "镜头从细节快速拉回完整空间",
                    "camera": {
                        "shot_size": "特写转全景",
                        "angle": "俯拍转平视",
                        "composition": "细节居中后让出完整空间",
                        "movement": "快速拉远",
                        "focus": "从毛巾切换到项目房整体",
                    },
                    "reference_requirement_ids": [
                        "room_wide",
                        "service_detail",
                    ],
                    "visible_person_requirement_ids": [],
                    "dialogue_phrase_ids": ["p4"],
                    "sound_continuity": "门店画外音自然收尾",
                    "transition": "动作结束收口",
                },
            ],
        }

    def test_formal_entry_progresses_three_scripts_then_one_video_job(self):
        script_events = {}
        script_call_routes = []
        script_call_lock = threading.Lock()
        all_script_calls_started = threading.Event()
        storyboard_inputs = []
        original_cta = "想了解这套项目就先预约。"
        edited_cta = "想了解就先问我吧。"

        def script_chat(prompt, _system, **_kwargs):
            match = re.search(
                r"本条文案方向：(.*?)\n本条独立视觉路线：",
                prompt,
                re.S,
            )
            if not match:
                raise AssertionError("脚本模型没有收到当前创意镜头")
            route = json.loads(match.group(1))
            route_id = route["route_id"]
            with script_call_lock:
                script_call_routes.append(route_id)
                gate = script_events.setdefault(
                    route_id,
                    threading.Event(),
                )
                if len(script_call_routes) == MASSAGE_SCRIPT_CANDIDATE_COUNT:
                    all_script_calls_started.set()
            if not gate.wait(15):
                raise TimeoutError(f"测试没有释放脚本方向：{route_id}")
            return json.dumps(
                self._script_payload(route),
                ensure_ascii=False,
            )

        def storyboard_chat(messages, **_kwargs):
            user_message = messages[-1]["content"]
            model_start = user_message.find("{")
            if model_start < 0:
                raise AssertionError("分镜模型没有收到冻结输入")
            model_input, _ = json.JSONDecoder().raw_decode(
                user_message[model_start:]
            )
            storyboard_inputs.append(model_input)
            return (
                json.dumps(
                    self._storyboard_for(model_input),
                    ensure_ascii=False,
                ),
                {
                    "provider": "mock-text",
                    "model": "mock-storyboard",
                },
            )

        with tempfile.TemporaryDirectory(
            prefix="formal-creation-e2e-",
        ) as temp_dir:
            temp_root = Path(temp_dir)
            videos_dir = temp_root / "data" / "videos"
            videos_dir.mkdir(parents=True)
            fake_video_provider = _FakeVideoProvider(temp_root)
            with (
                patch.dict(
                    os.environ,
                    {
                        "DEFAULT_VIDEO_MODEL_ID": "local-formal-e2e",
                        "IDEA_BATCH_MAX_CONCURRENCY": "5",
                    },
                ),
                patch(
                    "services.ad_script_generator_service.llm_config",
                    return_value={
                        "api_key": "formal-e2e-text-key",
                        "provider": "mock-text",
                        "model": "mock-scripts",
                    },
                ),
                patch(
                    "services.ad_script_generator_service._chat_json",
                    side_effect=script_chat,
                ) as script_model,
                patch.object(
                    server,
                    "text_llm_config",
                    return_value={
                        "provider": "mock-text",
                        "model": "mock-scripts",
                        "max_concurrency": 5,
                    },
                ),
                patch(
                    "services.local_life_storyboard_service.chat_json",
                    side_effect=storyboard_chat,
                ) as storyboard_model,
                patch.object(
                    server,
                    "provider_for_job",
                    return_value=fake_video_provider,
                ),
                patch.object(server, "ROOT", temp_root),
                patch.object(server, "VIDEOS", videos_dir),
                patch.object(
                    server,
                    "media_metadata",
                    return_value={
                        "duration": 15,
                        "width": 720,
                        "height": 1280,
                        "fps": "30/1",
                        "video_codec": "h264",
                        "audio_codec": "aac",
                        "has_audio": True,
                    },
                ),
                patch.object(
                    server,
                    "create_job_cover",
                    return_value=None,
                ),
                patch.object(
                    server.SeedanceVideoProvider,
                    "_json_request",
                    side_effect=AssertionError(
                        "正式本地回归不应触发 Seedance 网络"
                    ),
                ) as seedance_network,
            ):
                try:
                    html = self.request_text("/react/create")
                    self.assertIn('<div id="root"></div>', html)

                    token = self.request_json(
                        "/api/auth/login",
                        "POST",
                        {
                            "account": "meili001",
                            "password": "123456",
                        },
                    )["token"]
                    readiness_query = urllib.parse.urlencode(
                        {
                            "offer_id": self.offer["id"],
                            "platform": "douyin",
                            "content_mode": "boss_talk",
                            "presenter_mode": "none",
                        }
                    )
                    readiness = self.request_json(
                        f"/api/creation-readiness?{readiness_query}",
                        token=token,
                    )
                    self.assertTrue(readiness["ready"], readiness)
                    video_cost_ceiling = int(
                        readiness["estimated_coin_cost"]
                    )

                    created = self.request_json(
                        "/api/creation-runs",
                        "POST",
                        {
                            "request_id": "formal_creation_e2e_001",
                            "mode": "scripts_first",
                            "offer_id": self.offer["id"],
                            "platform": "douyin",
                            "content_mode": "boss_talk",
                            "presenter_mode": "none",
                            "person_asset_id": None,
                            "raw_instruction": "",
                            "store_brief": "",
                            "offer_brief": "",
                            "max_script_coin_cost": 0,
                            "max_video_coin_cost": 0,
                            "model_profile_id": "local-formal-e2e",
                        },
                        token=token,
                    )
                    run_id = created["id"]
                    self.assertTrue(
                        all_script_calls_started.wait(5),
                        script_call_routes,
                    )
                    self.assertEqual(
                        len(script_call_routes),
                        MASSAGE_SCRIPT_CANDIDATE_COUNT,
                    )
                    self.assertEqual(
                        len(set(script_call_routes)),
                        MASSAGE_SCRIPT_CANDIDATE_COUNT,
                    )

                    initial_progress = self.request_json(
                        f"/api/creation-runs/{run_id}/scripts",
                        token=token,
                    )
                    self.assertEqual(
                        [slot["display_order"] for slot in initial_progress[
                            "script_slots"
                        ]],
                        list(range(1, MASSAGE_SCRIPT_CANDIDATE_COUNT + 1)),
                    )
                    self.assertEqual(
                        initial_progress["script_batch"]["ready_count"],
                        0,
                    )
                    self.assertTrue(
                        all(
                            slot["result"] is None
                            for slot in initial_progress["script_slots"]
                        )
                    )

                    display_routes = [
                        slot["route_id"]
                        for slot in initial_progress["script_slots"]
                    ]
                    completed_ids = set()
                    for expected_ready, route_id in enumerate(
                        reversed(display_routes),
                        1,
                    ):
                        script_events[route_id].set()
                        progress = self.wait_for_run(
                            run_id,
                            token,
                            lambda item, count=expected_ready: (
                                (item.get("script_batch") or {}).get(
                                    "ready_count"
                                )
                                == count
                            ),
                        )
                        slots = progress["script_slots"]
                        next_completed = {
                            slot["candidate_id"]
                            for slot in slots
                            if slot["status"] == "ready_ai"
                        }
                        self.assertEqual(
                            len(next_completed),
                            expected_ready,
                        )
                        self.assertTrue(
                            completed_ids.issubset(next_completed)
                        )
                        completed_ids = next_completed
                        self.assertEqual(
                            len(slots),
                            MASSAGE_SCRIPT_CANDIDATE_COUNT,
                        )
                        self.assertTrue(
                            all(
                                (
                                    slot["result"] is not None
                                    if slot["status"] == "ready_ai"
                                    else slot["result"] is None
                                )
                                for slot in slots
                            )
                        )

                    scripts_ready = self.wait_for_run(
                        run_id,
                        token,
                        lambda item: item["status"] == "scripts_ready",
                    )
                    slots = scripts_ready["script_slots"]
                    self.assertEqual(
                        len(scripts_ready["scripts"]),
                        MASSAGE_SCRIPT_CANDIDATE_COUNT,
                    )
                    self.assertEqual(
                        [slot["status"] for slot in slots],
                        ["ready_ai"] * MASSAGE_SCRIPT_CANDIDATE_COUNT,
                    )
                    self.assertTrue(
                        scripts_ready["script_batch"]["all_ready"]
                    )
                    self.assertTrue(
                        scripts_ready["script_batch"]["can_select"]
                    )
                    self.assertEqual(
                        len({slot["candidate_id"] for slot in slots}),
                        MASSAGE_SCRIPT_CANDIDATE_COUNT,
                    )
                    self.assertEqual(
                        len({slot["route_id"] for slot in slots}),
                        MASSAGE_SCRIPT_CANDIDATE_COUNT,
                    )
                    self.assertEqual(
                        script_model.call_count,
                        MASSAGE_SCRIPT_CANDIDATE_COUNT,
                    )
                    batch = server.DB["ad_idea_batches"][0]
                    self.assertTrue(
                        all(
                            item["result_source"] == "ai"
                            for item in batch["candidates"]
                        )
                    )
                    self.assertNotIn(
                        "fallback",
                        {
                            item["status"]
                            for item in batch["candidates"]
                        },
                    )

                    selected_index = 0
                    selected_slot = slots[selected_index]
                    selected = self.request_json(
                        f"/api/creation-runs/{run_id}/select-script",
                        "POST",
                        {
                            "script_index": selected_index,
                            "selected_index": selected_index,
                            "selected_idea_index": selected_index,
                            "idea_index": selected_index,
                            "script_id": selected_slot["candidate_id"],
                            "candidate_id": selected_slot[
                                "candidate_id"
                            ],
                            "max_video_coin_cost": video_cost_ceiling,
                        },
                        token=token,
                    )
                    self.assertEqual(
                        selected["status"],
                        "awaiting_script_edit",
                        selected,
                    )
                    self.assertEqual(server.DB["ad_previews"], [])
                    original_segments = selected["script_edit"][
                        "original_dialogue_segments"
                    ]
                    edited_segments = [
                        {
                            "segment_id": segment["segment_id"],
                            "exact_text": (
                                edited_cta
                                if index == len(original_segments) - 1
                                else segment["exact_text"]
                            ),
                        }
                        for index, segment in enumerate(original_segments)
                    ]
                    self.request_json(
                        f"/api/creation-runs/{run_id}/confirm-script",
                        "POST",
                        {
                            "candidate_id": selected[
                                "selected_script_id"
                            ],
                            "source_hash": selected["script_edit"][
                                "source_hash"
                            ],
                            "dialogue_segments": edited_segments,
                        },
                        token=token,
                    )
                    awaiting_materials = self.wait_for_run(
                        run_id,
                        token,
                        lambda item: item["status"]
                        in ("awaiting_materials", "failed"),
                    )
                    self.assertEqual(
                        awaiting_materials["status"],
                        "awaiting_materials",
                        awaiting_materials,
                    )
                    self.assertTrue(
                        awaiting_materials["selection_confirmed"]
                    )
                    asset_plan = next(
                        item["asset_plan_snapshot"]
                        for item in server.DB["creation_runs"]
                        if item["id"] == run_id
                    )
                    self.assertEqual(
                        [
                            item["requirement_id"]
                            for item in asset_plan["requirements"]
                        ],
                        ["room_wide", "service_detail"],
                    )

                    self.request_json(
                        f"/api/creation-runs/{run_id}/resume",
                        "POST",
                        {
                            "max_video_coin_cost": video_cost_ceiling,
                            "max_script_coin_cost": 0,
                            "asset_bindings": [
                                {
                                    "requirement_id": "room_wide",
                                    "asset_id": 9101,
                                },
                                {
                                    "requirement_id": "service_detail",
                                    "asset_id": 9102,
                                },
                            ],
                        },
                        token=token,
                    )
                    completed = self.wait_for_run(
                        run_id,
                        token,
                        lambda item: item["status"]
                        in (
                            "success",
                            "failed",
                            "awaiting_confirmation",
                        ),
                        timeout=15,
                    )
                    self.assertEqual(
                        completed["status"],
                        "success",
                        {
                            "public": completed,
                            "internal": next(
                                item
                                for item in server.DB["creation_runs"]
                                if item["id"] == run_id
                            ),
                        },
                    )
                finally:
                    for gate in script_events.values():
                        gate.set()

                self.assertEqual(
                    script_model.call_count,
                    MASSAGE_SCRIPT_CANDIDATE_COUNT,
                )
                self.assertEqual(storyboard_model.call_count, 1)
                self.assertEqual(len(storyboard_inputs), 1)
                self.assertEqual(seedance_network.call_count, 0)

                runs = [
                    item
                    for item in server.DB["creation_runs"]
                    if item["id"] == run_id
                ]
                records = [
                    item
                    for item in server.DB["ad_ideas"]
                    if item.get("creation_run_id") == run_id
                ]
                previews = [
                    item
                    for item in server.DB["ad_previews"]
                    if item.get("creation_run_id") == run_id
                ]
                plans = [
                    item
                    for item in server.DB["video_plans"]
                    if item.get("creation_run_id") == run_id
                ]
                jobs = [
                    item
                    for item in server.DB["jobs"]
                    if item.get("creation_run_id") == run_id
                ]
                self.assertEqual(
                    tuple(
                        len(items)
                        for items in (
                            runs,
                            records,
                            previews,
                            plans,
                            jobs,
                        )
                    ),
                    (1, 1, 1, 1, 1),
                )
                run = runs[0]
                record = records[0]
                preview = previews[0]
                plan = plans[0]
                job = jobs[0]
                self.assertEqual(record["planner_result_type"], "ai")
                self.assertEqual(record["planner_source"], "volcengine")
                selected_script = preview["script_json"]
                self.assertEqual(selected_script["cta"], edited_cta)
                self.assertIn(
                    edited_cta,
                    selected_script["full_dialogue"],
                )
                self.assertNotIn(
                    original_cta,
                    selected_script["full_dialogue"],
                )
                self.assertEqual(
                    record["ideas_json"]["ideas"][0][
                        "script_json"
                    ]["cta"],
                    edited_cta,
                )
                locked_dialogue = "".join(
                    item["exact_text"]
                    for item in selected_script["dialogue_segments"]
                )
                self.assertEqual(
                    locked_dialogue,
                    storyboard_inputs[0]["locked_dialogue"],
                )

                self.assertEqual(plan["generation_mode"], "single_task")
                self.assertEqual(plan["target_duration"], 15)
                self.assertEqual(len(plan["shots"]), 1)
                self.assertEqual(plan["shots"][0]["duration"], 15)
                self.assertEqual(
                    plan["postprocess_mode"],
                    "provider_passthrough",
                )
                self.assertIsNone(plan["edit_plan"])
                self.assertIsNone(plan["edit_plan_version"])
                storyboard = plan["storyboard"]
                self.assertEqual(
                    storyboard["storyboard_version"],
                    "local-life-storyboard/v1",
                )
                self.assertEqual(len(storyboard["shots"]), 4)
                self.assertEqual(
                    storyboard["locked_dialogue"],
                    locked_dialogue,
                )
                self.assertEqual(
                    "".join(
                        item["exact_text"]
                        for item in storyboard["dialogue_phrases"]
                    ),
                    locked_dialogue,
                )

                compilation = plan["prompt_compilation"]
                self.assertEqual(compilation["postprocess_plan"], [])
                self.assertEqual(
                    compilation["storyboard_version"],
                    "local-life-storyboard/v1",
                )
                self.assertEqual(len(compilation["timeline"]), 4)
                self.assertEqual(len(compilation["requests"]), 1)
                request = compilation["requests"][0]
                self.assertEqual(request["duration"], 15)
                self.assertEqual(
                    request["input"]["parameters"]["duration"],
                    15,
                )
                self.assertEqual(
                    [
                        item["asset_id"]
                        for item in request["input"]["media"]
                    ],
                    [9101, 9102],
                )
                prompt = request["input"]["prompt"]
                negative_prompt = request["input"]["negative_prompt"]
                self.assertIn(edited_cta, prompt)
                self.assertNotIn(original_cta, prompt)
                self.assertIn("不要生成字幕", prompt)
                self.assertIn("不添加背景音乐", prompt)
                self.assertIn("所有台词只用画外音", prompt)
                self.assertIn("空间和物品保持原位", prompt)
                self.assertNotIn("店员的两只手", prompt)
                self.assertNotIn("肤色自然", prompt)
                self.assertNotIn("镜内原声", prompt)
                self.assertIn("字幕", negative_prompt)
                self.assertIn("背景音乐", negative_prompt)
                self.assertEqual(selected_script["subtitle_cues"], [])
                self.assertFalse(
                    selected_script["postprocess"]["subtitles"]
                )
                self.assertEqual(
                    selected_script["postprocess"]["subtitle_cues"],
                    [],
                )
                self.assertIsNone(
                    selected_script["postprocess"]["bgm_track_id"]
                )
                self.assertIsNone(
                    selected_script["bgm"]["track_id"]
                )
                self.assertTrue(
                    selected_script["production"]["no_subtitles"]
                )
                self.assertTrue(
                    selected_script["production"]["no_bgm"]
                )

                self.assertEqual(job["status"], "success")
                self.assertEqual(job["provider"], "local")
                self.assertEqual(job["duration_seconds"], 15)
                self.assertEqual(len(job["shot_jobs"]), 1)
                self.assertEqual(job["shot_jobs"][0]["duration"], 15)
                self.assertEqual(
                    job["compose_metadata"]["mode"],
                    "provider_passthrough",
                )
                self.assertFalse(
                    job["compose_metadata"]["subtitles_added"]
                )
                self.assertFalse(
                    job["compose_metadata"]["bgm_added"]
                )
                self.assertEqual(
                    fake_video_provider.calls,
                    [
                        {
                            "job_id": job["id"],
                            "order": 1,
                            "duration": 15,
                            "provider": "local",
                        }
                    ],
                )
                result_path = (
                    temp_root
                    / job["result_video_url"].lstrip("/")
                )
                self.assertTrue(result_path.is_file())
                self.assertGreater(result_path.stat().st_size, 1024)
                self.assertEqual(run["storyboard_version"], (
                    "local-life-storyboard/v1"
                ))
                assert_test_database_isolated()


if __name__ == "__main__":
    unittest.main()
