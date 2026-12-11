import json
import unittest
from unittest.mock import patch

from services.creative_reference_service import (
    CreativeReferenceError,
    analyze_creative_reference,
)
from tests._server_test_runtime import reset_server_state, server


class CreativeReferenceServiceTests(unittest.TestCase):
    def test_rejects_a_platform_link_without_readable_context(self):
        with self.assertRaisesRegex(
            CreativeReferenceError,
            "不能只凭链接",
        ):
            analyze_creative_reference("https://v.douyin.com/example/")

    def test_analyzes_text_and_builds_compact_generation_instruction(self):
        captured = {}

        def fake_chat(messages, **kwargs):
            captured["messages"] = messages
            captured["kwargs"] = kwargs
            return json.dumps({
                "source_summary": "用人群标签和数字盘点制造自我对照",
                "mechanism_summary": "观众会逐条判断自己是否符合，并期待后续行为升级。",
                "mechanisms": ["身份代入", "数字盘点", "行为升级", "评论互动"],
                "adaptation_direction": "改成武汉上班族到店前后的五个真实状态",
                "interaction_idea": "画外音逐条追问，工作人员用动作回应",
                "shooting_note": "在门店入口和服务空间完成连续动作",
                "copy_risk": "更换原标题、具体行为和结尾，不照搬原作",
            }, ensure_ascii=False), {}

        with patch(
            "services.creative_reference_service.chat_json",
            side_effect=fake_chat,
        ):
            result = analyze_creative_reference(
                "中年少女沦陷的8个行为，我喜欢它让观众逐条对照自己。",
                store={
                    "name": "武汉沐光推拿",
                    "city": "武汉",
                    "description": "传统推拿，环境干净，不强推办卡。",
                },
                offer={
                    "name": "50分钟新客推拿",
                    "deal_price": "99元",
                    "service_duration": "50分钟",
                },
            )

        prompt = captured["messages"][1]["content"]
        self.assertIn("武汉沐光推拿", prompt)
        self.assertIn("99元", prompt)
        self.assertEqual(result["mechanisms"][0], "身份代入")
        self.assertIn("仅迁移机制", result["generation_instruction"])
        self.assertLessEqual(len(result["generation_instruction"]), 240)
        self.assertTrue(
            result["generation_instruction"].startswith("仅迁移机制，不照抄")
        )


class CreativeReferenceEndpointTests(unittest.TestCase):
    def setUp(self):
        reset_server_state()
        self.user = next(
            item for item in server.DB["users"]
            if item["account"] == "meili001"
        )
        self.handler = server._InternalWorkflowHandler(self.user)

    def test_endpoint_uses_current_store_without_persisting_a_new_object(self):
        expected = {
            "source_summary": "参考内容摘要",
            "mechanism_summary": "参考内容机制",
            "mechanisms": ["人物互动"],
            "adaptation_direction": "门店化方向",
            "interaction_idea": "互动方式",
            "shooting_note": "拍摄提醒",
            "copy_risk": "避免照抄",
            "generation_instruction": "精简生成要求",
        }
        before_keys = set(server.DB)
        with patch.object(
            server,
            "analyze_creative_reference",
            return_value=expected,
        ) as mocked:
            response = self.handler.api_post(
                "/api/creative-reference/analyze",
                {"text": "一个带互动反差的参考标题"},
            )

        self.assertEqual(response["analysis"], expected)
        self.assertEqual(set(server.DB), before_keys)
        mocked.assert_called_once()
        self.assertEqual(
            mocked.call_args.kwargs["store"]["id"],
            server.DB["stores"][0]["id"],
        )
        self.assertIsNone(mocked.call_args.kwargs["offer"])


if __name__ == "__main__":
    unittest.main()
