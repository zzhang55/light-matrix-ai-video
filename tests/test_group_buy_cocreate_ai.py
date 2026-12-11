import json
import unittest
from unittest import mock

from services.group_buy_cocreate_ai import (
    CocreateModelUnavailableError,
    build_group_buy_cocreate_generator,
    generate_group_buy_cocreate,
)
from services.script_full_rewrite_service import ScriptFullRewriteError


LOCKED_CONTEXT = {
    "store": {"id": 7, "name": "晴禾养护"},
    "offer": {"id": 9, "store_id": 7, "version": 2, "name": "肩颈舒缓团购"},
}


class GroupBuyCocreateAiTests(unittest.TestCase):
    @staticmethod
    def complete_draft(title="当前稿"):
        return {
            "title": title,
            "target_duration": 18,
            "visual_brief": "真实门店空间自然展示。",
            "visual_beats": [],
            "dialogue_segments": [],
            "asset_requirements": {},
        }

    def test_initial_draft_uses_model_and_preserves_domain_shape(self):
        calls = []

        def fake_chat(messages, **kwargs):
            calls.append((messages, kwargs))
            return json.dumps({
                "reply": "我先按上班族的语气起一版。",
                "change_summary": "开头更直接。",
                "segments": [
                    {"segment_id": "hook", "exact_text": "久坐肩颈发紧，先别硬扛。"},
                    {"segment_id": "value", "exact_text": "来晴禾养护看看肩颈舒缓团购，详情以页面为准。"},
                    {"segment_id": "cta", "exact_text": "觉得适合，再预约到店体验。"},
                ],
                "visual_brief": "使用真实门店服务空间，画面自然干净，无字幕、无屏幕文字。",
            }, ensure_ascii=False), {}

        result = generate_group_buy_cocreate({
            "action": "initial_draft",
            "instruction": "面向附近上班族，语气真诚",
            "locked_context": LOCKED_CONTEXT,
        }, chat_json_fn=fake_chat)

        self.assertEqual(result["draft"]["dialogue_segments"][0]["segment_id"], "hook")
        self.assertEqual(result["draft"]["target_duration"], 18)
        self.assertEqual(result["draft"]["dialogue_segments"][0]["start"], 0)
        self.assertEqual(len(result["draft"]["visual_beats"]), 4)
        self.assertIn("上班族", calls[0][0][1]["content"])
        self.assertEqual(calls[0][1]["timeout_seconds"], 30)
        self.assertEqual(calls[0][1]["total_timeout_seconds"], 32)
        self.assertEqual(calls[0][1]["max_attempts"], 1)
        self.assertEqual(
            result["draft"]["asset_requirements"],
            {
                "required_asset_roles": [
                    "person", "voice", "store_scene",
                ],
                "person_required": True,
                "voice_required": True,
            },
        )

    def test_rewrite_keeps_current_structure_and_returns_pending_shape(self):
        current = {
            "title": "当前稿",
            "target_duration": 18,
            "dialogue_segments": [
                {"segment_id": "hook", "exact_text": "先看看这家店。", "start": 0, "end": 5},
                {"segment_id": "value", "exact_text": "这里有肩颈舒缓团购，详情以页面为准。", "start": 5, "end": 14},
                {"segment_id": "cta", "exact_text": "合适再预约。", "start": 14, "end": 18},
            ],
            "visual_brief": "使用真实门店空间，画面自然，无字幕、无屏幕文字。",
            "visual_beats": [
                {
                    "id": "visual-1",
                    "title": "门店",
                    "start": 0,
                    "end": 18,
                    "visual": "真实门店空间",
                    "action": "自然展示门店",
                    "camera": "稳定中景",
                    "reference_roles": ["store_scene"],
                }
            ],
            "asset_requirements": {},
        }

        def fake_chat(_messages, **_kwargs):
            return json.dumps({
                "response_type": "proposal",
                "reply": "我把开头改得更直接。",
                "change_summary": "收紧开头，保留原有事实。",
                "draft": {
                    **current,
                    "dialogue_segments": [
                        {"segment_id": "hook", "exact_text": "肩颈紧的时候，可以先看看这家店。", "start": 0, "end": 5},
                        {"segment_id": "value", "exact_text": "这里有肩颈舒缓团购，详情以页面为准。", "start": 5, "end": 14},
                        {"segment_id": "cta", "exact_text": "觉得合适，再预约到店。", "start": 14, "end": 18},
                    ],
                    "visual_brief": "使用真实门店空间，突出安静氛围，无字幕、无屏幕文字。",
                },
            }, ensure_ascii=False), {}

        result = generate_group_buy_cocreate({
            "action": "rewrite",
            "instruction": "开头直接一点",
            "locked_context": LOCKED_CONTEXT,
            "current_draft": current,
            "history": [],
        }, chat_json_fn=fake_chat)

        self.assertEqual(result["proposal"]["title"], "当前稿")
        self.assertEqual(
            [row["segment_id"] for row in result["proposal"]["dialogue_segments"]],
            ["hook", "value", "cta"],
        )
        self.assertIn("收紧开头", result["change_summary"])

    def test_auto_turn_lets_model_choose_discussion_or_clarification(self):
        for response_type in ("discussion", "clarification"):
            with self.subTest(response_type=response_type):
                def fake_chat(_messages, **_kwargs):
                    return {
                        "response_type": response_type,
                        "reply": "我们先把最重要的方向说清楚。",
                    }

                result = generate_group_buy_cocreate({
                    "action": "auto",
                    "instruction": "你觉得这版怎么样",
                    "locked_context": LOCKED_CONTEXT,
                    "current_draft": self.complete_draft(),
                }, chat_json_fn=fake_chat)

                self.assertEqual(result["response_type"], response_type)
                self.assertIsNone(result["proposal"])

    def test_auto_proposal_requires_complete_draft(self):
        def incomplete_chat(_messages, **_kwargs):
            return {
                "response_type": "proposal",
                "reply": "我改好了。",
                "draft": {
                    "title": "缺少双轨",
                    "dialogue_segments": [],
                },
            }

        with self.assertRaisesRegex(ValueError, "complete dual-track"):
            generate_group_buy_cocreate({
                "action": "auto",
                "instruction": "直接改吧",
                "locked_context": LOCKED_CONTEXT,
                "current_draft": self.complete_draft(),
            }, chat_json_fn=incomplete_chat)

    def test_model_input_contains_current_pending_and_recent_history(self):
        captured = {}
        system_prompt = []
        current = self.complete_draft("左侧当前稿")
        pending = self.complete_draft("右侧待选稿")

        def fake_chat(messages, **_kwargs):
            system_prompt.append(messages[0]["content"])
            captured.update(json.loads(messages[1]["content"]))
            return {
                "response_type": "discussion",
                "reply": "上一版还没有同步，我们可以继续讨论。",
            }

        result = generate_group_buy_cocreate({
            "action": "auto",
            "instruction": "上一版呢",
            "locked_context": LOCKED_CONTEXT,
            "current_draft": current,
            "pending_draft": pending,
            "intent_constraints": {
                "duration_extension": True,
                "visual_only": False,
            },
            "history": [{"role": "user", "content": "先改开头"}],
        }, chat_json_fn=fake_chat)

        self.assertEqual(result["response_type"], "discussion")
        self.assertEqual(captured["current_draft"]["title"], "左侧当前稿")
        self.assertEqual(captured["pending_draft"]["title"], "右侧待选稿")
        self.assertEqual(captured["working_draft"]["title"], "右侧待选稿")
        self.assertIn(
            "proposal 必须从 working_draft 继续修改",
            system_prompt[0],
        )
        self.assertEqual(
            captured["intent_constraints"],
            {"duration_extension": True, "visual_only": False},
        )
        self.assertEqual(captured["recent_history"][-1]["content"], "先改开头")

    def test_model_input_contains_safe_budget_and_whitelisted_repair_only(self):
        captured = {}

        def fake_chat(messages, **_kwargs):
            captured.update(json.loads(messages[1]["content"]))
            self.assertIn("speech_budget", messages[0]["content"])
            self.assertIn("repair_context", messages[0]["content"])
            return {
                "response_type": "discussion",
                "reply": "我会按预算精简并重新安排停顿。",
            }

        result = generate_group_buy_cocreate({
            "action": "auto",
            "instruction": "按检查结果继续修正",
            "locked_context": LOCKED_CONTEXT,
            "current_draft": self.complete_draft(),
            "speech_budget": {
                "target_duration_seconds": 40,
                "playable_window_seconds": 40,
                "recommended_units_per_second": 4.0,
                "recommended_max_speech_units": 160,
                "absolute_max_units_per_segment_second": 6.0,
                "preferred_pause_boundaries_seconds": [14, 27],
                "suggested_generation_segments": [
                    {"index": 1, "start": 0, "end": 14},
                    {"index": 2, "start": 14, "end": 27},
                    {"index": 3, "start": 27, "end": 40},
                ],
                "provider_secret": "must-not-reach-model",
            },
            "repair_context": {
                "code": "script_too_long",
                "repair_round": 1,
                "safe_values": {
                    "speech_units": 165,
                    "max_speech_units": 160,
                    "provider_request_id": 987654,
                },
                "instruction": "保持事实不变并精简口播。",
                "raw_candidate": "must-not-reach-model",
            },
        }, chat_json_fn=fake_chat)

        self.assertEqual(result["response_type"], "discussion")
        self.assertEqual(
            captured["speech_budget"]["recommended_max_speech_units"],
            160,
        )
        self.assertNotIn("provider_secret", captured["speech_budget"])
        self.assertEqual(
            captured["repair_context"]["safe_values"],
            {"speech_units": 165, "max_speech_units": 160},
        )
        self.assertNotIn("raw_candidate", captured["repair_context"])

    def test_auto_response_type_is_required(self):
        with self.assertRaisesRegex(ValueError, "response_type"):
            generate_group_buy_cocreate({
                "action": "auto",
                "instruction": "继续",
                "locked_context": LOCKED_CONTEXT,
                "current_draft": self.complete_draft(),
            }, chat_json_fn=lambda *_args, **_kwargs: {"reply": "继续聊。"})

    def test_generator_without_model_only_falls_back_for_initial_draft(self):
        fallback = mock.Mock(return_value={"draft": {"safe": True}})
        with mock.patch(
            "services.group_buy_cocreate_ai.text_model_config",
            return_value={"api_key": ""},
        ):
            generator = build_group_buy_cocreate_generator(
                chat_json_fn=lambda *_args, **_kwargs: None,
                fallback=fallback,
            )
        self.assertEqual(
            generator({"action": "initial_draft"}),
            {"draft": {"safe": True}},
        )
        with self.assertRaises(CocreateModelUnavailableError) as raised:
            generator({"action": "auto"})
        self.assertEqual(raised.exception.status, 503)
        with self.assertRaises(CocreateModelUnavailableError):
            generator({"action": "discuss"})
        with self.assertRaises(CocreateModelUnavailableError):
            generator({"action": "rewrite"})
        fallback.assert_called_once_with({"action": "initial_draft"})

    def test_configured_generator_falls_back_for_any_initial_model_failure_only(self):
        failures = (
            ScriptFullRewriteError("provider down", 503),
            TimeoutError("chat timeout"),
            ValueError("invalid model json"),
        )
        for failure in failures:
            with self.subTest(failure=type(failure).__name__):
                fallback = mock.Mock(return_value={"draft": {"safe": True}})
                with (
                    mock.patch(
                        "services.group_buy_cocreate_ai.text_model_config",
                        return_value={"api_key": "configured"},
                    ),
                    mock.patch(
                        "services.group_buy_cocreate_ai.generate_group_buy_cocreate",
                        side_effect=failure,
                    ),
                ):
                    generator = build_group_buy_cocreate_generator(
                        chat_json_fn=lambda *_args, **_kwargs: None,
                        fallback=fallback,
                    )
                    self.assertEqual(
                        generator({"action": "initial_draft"}),
                        {"draft": {"safe": True}},
                    )
                    with self.assertRaises(type(failure)):
                        generator({"action": "rewrite"})

    def test_configured_generator_handles_real_timeout_and_bad_json_by_action(self):
        failures = (
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                TimeoutError("chat timeout")
            ),
            lambda *_args, **_kwargs: "this is not json",
        )
        for chat_json_fn in failures:
            with self.subTest(chat_json_fn=chat_json_fn):
                fallback = mock.Mock(return_value={"draft": {"safe": True}})
                with mock.patch(
                    "services.group_buy_cocreate_ai.text_model_config",
                    return_value={"api_key": "configured"},
                ):
                    generator = build_group_buy_cocreate_generator(
                        chat_json_fn=chat_json_fn,
                        fallback=fallback,
                    )
                self.assertEqual(
                    generator({"action": "initial_draft"}),
                    {"draft": {"safe": True}},
                )
                with self.assertRaises((TimeoutError, ValueError)):
                    generator({"action": "rewrite"})


if __name__ == "__main__":
    unittest.main()
