import unittest
from unittest.mock import patch

from services.group_buy_director_ai import (
    build_group_buy_director_planner,
    generate_group_buy_director_plan,
)


class GroupBuyDirectorAITests(unittest.TestCase):
    def test_adapter_sends_locked_script_and_seedance_constraints(self):
        captured = {}

        def fake_chat(messages, **kwargs):
            captured["messages"] = messages
            captured["kwargs"] = kwargs
            return '{"execution_plan":{"segment_count":2}}', {}

        result = generate_group_buy_director_plan(
            {
                "instruction": "节奏舒缓一点",
                "script_draft": {
                    "dialogue_segments": [
                        {"segment_id": "a", "exact_text": "确认台词"}
                    ]
                },
                "locked_context": {"store": {"name": "门店"}},
                "constraints": {"segment_duration_seconds": [4, 15]},
                "deterministic_plan": {"segment_count": 1},
            },
            chat_json_fn=fake_chat,
        )

        self.assertEqual(result["execution_plan"]["segment_count"], 2)
        prompt = captured["messages"][1]["content"]
        self.assertIn("确认台词", prompt)
        self.assertIn("segment_duration_seconds", prompt)
        system_prompt = captured["messages"][0]["content"]
        self.assertIn("不能重新安排、改写或绑定画面与口播", system_prompt)
        self.assertIn("系统会按时间重叠", system_prompt)
        self.assertEqual(captured["kwargs"]["temperature"], 0.2)
        self.assertEqual(captured["kwargs"]["max_attempts"], 1)

    def test_unconfigured_builder_uses_domain_fallback(self):
        with patch(
            "services.group_buy_director_ai.text_model_config",
            return_value={"api_key": ""},
        ):
            self.assertIsNone(
                build_group_buy_director_planner(chat_json_fn=lambda *_a, **_k: {})
            )

    def test_configured_builder_returns_callable(self):
        with patch(
            "services.group_buy_director_ai.text_model_config",
            return_value={"api_key": "configured"},
        ):
            planner = build_group_buy_director_planner(
                chat_json_fn=lambda *_a, **_k: ('{"execution_plan":{}}', {})
            )
        self.assertTrue(callable(planner))


if __name__ == "__main__":
    unittest.main()
