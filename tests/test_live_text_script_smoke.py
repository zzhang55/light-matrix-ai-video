"""Opt-in smoke test for the real local-life text-script model.

This module deliberately stops at ``generate_campaign_script_candidate``.
It does not import the HTTP server or touch the database, video plan, or
Seedance pipeline.
"""

from difflib import SequenceMatcher
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import combinations
import json
import os
import re
import unittest

from services.ad_script_generator_service import (
    generate_campaign_script_candidate,
)
from services.massage_script_service import (
    MASSAGE_C_END_SCRIPT_PACK,
    select_massage_script_routes,
)
from services.text_model_client import config as text_model_config


RUN_LIVE_TEXT_MODEL = (
    os.environ.get("RUN_LIVE_TEXT_MODEL", "").strip() == "1"
)
RUN_LIVE_TEXT_ROUTE_ID = os.environ.get(
    "RUN_LIVE_TEXT_ROUTE_ID",
    "",
).strip()


def _compact(value):
    return re.sub(
        r"[\s，。！？、；：,.!?;:'\"“”‘’（）()\[\]《》—…-]+",
        "",
        str(value or "").lower(),
    )


def _bigram_overlap(left, right):
    left = _compact(left)
    right = _compact(right)
    left_pairs = {
        left[index:index + 2]
        for index in range(max(0, len(left) - 1))
    }
    right_pairs = {
        right[index:index + 2]
        for index in range(max(0, len(right) - 1))
    }
    if not left_pairs or not right_pairs:
        return 0.0
    return len(left_pairs & right_pairs) / len(
        left_pairs | right_pairs
    )


def _candidate_event_text(candidate):
    fields = (
        "creative_event",
        "interaction_trigger",
        "emotional_turn",
        "creative_mechanism",
        "first_hook",
        "visual_hook",
        "why_this_works",
    )
    return "｜".join(
        _compact(candidate.get(field))
        for field in fields
        if _compact(candidate.get(field))
    )


def _assert_candidates_are_distinct(test_case, candidates):
    """Apply the production duplicate thresholds without importing server."""
    for left, right in combinations(candidates, 2):
        left_event = _candidate_event_text(left)
        right_event = _candidate_event_text(right)
        left_dialogue = _compact(
            left.get("full_dialogue")
            or (left.get("script_json") or {}).get("full_dialogue")
        )
        right_dialogue = _compact(
            right.get("full_dialogue")
            or (right.get("script_json") or {}).get("full_dialogue")
        )
        left_hook = _compact(left.get("first_hook"))
        right_hook = _compact(right.get("first_hook"))
        test_case.assertTrue(left_event and right_event)
        test_case.assertTrue(left_dialogue and right_dialogue)
        test_case.assertTrue(left_hook and right_hook)

        event_ratio = SequenceMatcher(
            None, left_event, right_event,
        ).ratio()
        dialogue_ratio = SequenceMatcher(
            None, left_dialogue, right_dialogue,
        ).ratio()
        hook_ratio = SequenceMatcher(
            None, left_hook, right_hook,
        ).ratio()
        repeated = (
            event_ratio >= 0.78
            or _bigram_overlap(left_event, right_event) >= 0.68
            or (
                dialogue_ratio >= 0.78
                and hook_ratio >= 0.58
            )
        )
        test_case.assertFalse(
            repeated,
            (
                "真实模型生成了过于相似的候选："
                f"{left.get('route_id')} / {right.get('route_id')}"
            ),
        )


@unittest.skipUnless(
    RUN_LIVE_TEXT_MODEL,
    "设置 RUN_LIVE_TEXT_MODEL=1 后才执行真实文本模型烟测",
)
class LiveTextScriptSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        settings = text_model_config()
        if not str(settings.get("api_key") or "").strip():
            raise unittest.SkipTest(
                "现有文本模型运行配置未提供 API Key"
            )

    def test_five_real_candidates_pass_script_quality_and_difference_gates(
        self,
    ):
        store = {
            "name": "沐光推拿",
            "city": "武汉",
            "industry": "按摩推拿",
            # Deliberately stale and unrelated. A selected current offer must
            # prevent this historical project from reaching model output.
            "main_project": "深层清洁与补水护理",
            "source_text": "",
            "fact_source": "store_identity_only",
        }
        offer = {
            "id": 900001,
            "version": 1,
            "name": "精油经络开穴加手工三伏专用艾灸",
            "components_confirmed": True,
            "components": [
                {
                    "component_id": "essential_oil_opening",
                    "name": "精油经络开穴",
                    "duration_text": "10分钟",
                    "duration_minutes": 10,
                    "source_text": "10分钟精油经络开穴",
                    "order": 1,
                },
                {
                    "component_id": "sanfu_moxibustion",
                    "name": "手工三伏专用艾灸",
                    "duration_text": "20分钟",
                    "duration_minutes": 20,
                    "source_text": "20分钟手工三伏专用艾灸",
                    "order": 2,
                },
            ],
            "service_items": [
                "精油经络开穴",
                "手工三伏专用艾灸",
            ],
            "service_duration": "",
            "confirmed_total_duration": "",
            "source_text": (
                "10分钟精油经络开穴，"
                "20分钟手工三伏专用艾灸"
            ),
            "fact_source": "structured_offer",
        }
        routes = select_massage_script_routes(
            store,
            offer,
            [],
            selection_seed="live-text-script-smoke",
        )
        self.assertEqual(len(routes), 5)
        self.assertEqual(
            len({route["route_id"] for route in routes}),
            5,
        )
        if RUN_LIVE_TEXT_ROUTE_ID:
            routes = tuple(
                route for route in routes
                if route["route_id"] == RUN_LIVE_TEXT_ROUTE_ID
            )
            self.assertEqual(
                len(routes),
                1,
                f"当前五个方向中没有 {RUN_LIVE_TEXT_ROUTE_ID}",
            )

        def generate_one(route):
            try:
                result = generate_campaign_script_candidate(
                    store=store,
                    offer=offer,
                    platform="douyin",
                    focuses=[],
                    extra_instruction=(
                        "做成一件正在发生的真实互动，"
                        "不要把两个项目念成清单。"
                    ),
                    route_id=route["route_id"],
                    presenter_mode="none",
                    content_mode="boss_talk",
                    target_duration=15,
                    script_pack_type=MASSAGE_C_END_SCRIPT_PACK,
                    presenter_profile=None,
                    asset_evidence=[],
                )
            except Exception as exc:
                raise AssertionError(
                    f"{route['route_id']} 真实脚本生成失败：{exc}"
                ) from exc
            return route, result

        worker_count = max(
            1,
            min(5, int(text_model_config().get("max_concurrency") or 2)),
        )
        with ThreadPoolExecutor(
            max_workers=worker_count,
            thread_name_prefix="live-script-smoke",
        ) as pool:
            future_routes = {
                pool.submit(generate_one, route): route
                for route in routes
            }
            generated_by_route = {}
            failures = []
            for future in as_completed(future_routes):
                route = future_routes[future]
                try:
                    generated_by_route[route["route_id"]] = future.result()
                except Exception as exc:
                    failures.append(
                        f"{route['route_id']}: {exc}"
                    )
            self.assertFalse(
                failures,
                "真实脚本失败方向：\n" + "\n".join(sorted(failures)),
            )
            generated = [
                generated_by_route[route["route_id"]]
                for route in routes
            ]

        candidates = []
        for route, result in generated:
            candidate, source, warning = result
            self.assertEqual(source, "volcengine")
            self.assertIsNone(warning)
            self.assertEqual(candidate.get("route_id"), route["route_id"])
            self.assertEqual(candidate.get("duration_seconds"), 15)

            script = candidate.get("script_json")
            self.assertIsInstance(script, dict)
            self.assertEqual(script.get("duration_seconds"), 15)
            self.assertEqual(
                script.get("visual_beats_stage"),
                "pre_material_rough",
            )
            beats = script.get("visual_beats")
            self.assertIsInstance(beats, list)
            self.assertGreaterEqual(len(beats), 4)
            self.assertLessEqual(len(beats), 7)
            self.assertTrue({
                "trigger",
                "reaction",
                "value",
                "cta",
            }.issubset({
                str(beat.get("narrative_role") or "")
                for beat in beats
                if isinstance(beat, dict)
            }))
            for field in (
                "creative_event",
                "interaction_trigger",
                "emotional_turn",
                "offer_value_expression",
            ):
                self.assertGreaterEqual(
                    len(_compact(candidate.get(field))),
                    4,
                    f"{route['route_id']} 缺少具体创意字段 {field}",
                )

            public_result = json.dumps(
                candidate,
                ensure_ascii=False,
            )
            self.assertNotIn(
                "深层清洁与补水护理",
                public_result,
            )
            full_dialogue = str(
                script.get("full_dialogue") or ""
            )
            self.assertNotRegex(
                full_dialogue,
                r"(?:[¥￥]\s*)?\d+(?:\.\d+)?\s*(?:元|块)",
            )
            self.assertNotRegex(
                full_dialogue,
                r"[一二三四五六七八九十百千]+\s*(?:元|块)",
            )
            self.assertNotIn("30分钟", full_dialogue)
            self.assertTrue(
                any(
                    fact_id == "current_campaign_offer"
                    or fact_id.startswith(
                        "current_campaign_component_"
                    )
                    for fact_id in script.get("fact_refs") or []
                )
            )
            candidates.append(candidate)

        _assert_candidates_are_distinct(self, candidates)
