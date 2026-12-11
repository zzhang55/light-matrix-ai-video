import json
import unittest

from services.script_full_rewrite_service import (
    ScriptFullRewriteError,
    collaborate_script_rewrite,
)


class ScriptFullRewriteServiceTests(unittest.TestCase):
    def setUp(self):
        self.segments = [
            {"segment_id": "hook", "exact_text": "久坐一天，肩背又紧又累吗？"},
            {
                "segment_id": "body",
                "exact_text": "六十分钟全身传统推拿搭配二十分钟草本热敷，慢慢放松紧绷状态。",
            },
            {"segment_id": "cta", "exact_text": "想放松就来问问。"},
        ]
        self.visual = "真实门店内完成痛点、服务和放松三个画面，全程无字幕、无屏幕文字。"

    def test_discussion_returns_directions_without_proposal(self):
        captured = {}

        def fake_chat(messages, **kwargs):
            captured["prompt"] = messages[1]["content"]
            return json.dumps({
                "reply": "现在的问题是钩子有痛点，但缺少反差。可以加强紧迫感，也可以改成更像顾客真实分享。",
                "directions": [
                    {"label": "痛点更直接", "instruction": "开头直接点出久坐肩背紧，正文更利落"},
                    {"label": "真人分享感", "instruction": "整条改成顾客体验后的自然分享语气"},
                ],
            }, ensure_ascii=False), {}

        result = collaborate_script_rewrite(
            action="discuss",
            instruction="这版有点平，我也不知道怎么改",
            current_segments=self.segments,
            visual_brief=self.visual,
            history=[],
            chat_json_fn=fake_chat,
        )

        self.assertEqual(result["action"], "discuss")
        self.assertIsNone(result["proposal"])
        self.assertEqual(len(result["directions"]), 2)
        self.assertIn("现在只分析和讨论", captured["prompt"])

    def test_rewrite_returns_same_segment_structure_as_preview(self):
        def fake_chat(_messages, **_kwargs):
            return json.dumps({
                "reply": "我把开头拉得更直接，正文和结尾也一起收紧了。",
                "change_summary": "钩子更直接，正文更短，结尾更自然，画面同步收紧。",
                "segments": [
                    {"segment_id": "hook", "exact_text": "肩背紧得像块板，还准备硬扛吗？"},
                    {
                        "segment_id": "body",
                        "exact_text": "六十分钟全身传统推拿搭配二十分钟草本热敷，慢慢放松下来。",
                    },
                    {"segment_id": "cta", "exact_text": "想轻松一点，就来问问。"},
                ],
                "visual_brief": "真实门店内用肩背痛点、店员服务和放松状态三个画面推进，不出现字幕或任何屏幕文字。",
            }, ensure_ascii=False), {}

        result = collaborate_script_rewrite(
            action="rewrite",
            instruction="开头更抓人，整条短一点",
            current_segments=self.segments,
            visual_brief=self.visual,
            history=[{"role": "assistant", "content": "建议加强痛点反差。"}],
            chat_json_fn=fake_chat,
        )

        proposal = result["proposal"]
        self.assertEqual(
            [item["segment_id"] for item in proposal["segments"]],
            ["hook", "body", "cta"],
        )
        self.assertLessEqual(proposal["spoken_character_count"], 65)
        self.assertIn("不出现字幕", proposal["visual_brief"])

    def test_rewrite_rejects_new_unconfirmed_number(self):
        def fake_chat(_messages, **_kwargs):
            return json.dumps({
                "reply": "已修改。",
                "segments": [
                    {"segment_id": "hook", "exact_text": "肩背紧得难受吗？"},
                    {"segment_id": "body", "exact_text": "现在只要九十九元，就能到店轻松体验。"},
                    {"segment_id": "cta", "exact_text": "想放松就来问问。"},
                ],
                "visual_brief": "真实门店服务画面，不出现字幕或任何屏幕文字。",
            }, ensure_ascii=False), {}

        with self.assertRaisesRegex(ScriptFullRewriteError, "未确认的数字"):
            collaborate_script_rewrite(
                action="rewrite",
                instruction="更有吸引力",
                current_segments=self.segments,
                visual_brief=self.visual,
                chat_json_fn=fake_chat,
            )

    def test_rewrite_rejects_changed_segment_ids(self):
        def fake_chat(_messages, **_kwargs):
            return json.dumps({
                "reply": "已修改。",
                "segments": [
                    {"segment_id": "opening", "exact_text": "肩背紧得难受吗？"},
                    {"segment_id": "body", "exact_text": "六十分钟全身传统推拿，慢慢放松。"},
                    {"segment_id": "cta", "exact_text": "想放松就来问问。"},
                ],
                "visual_brief": "真实门店服务画面，不出现字幕或任何屏幕文字。",
            }, ensure_ascii=False), {}

        with self.assertRaisesRegex(ScriptFullRewriteError, "脚本结构"):
            collaborate_script_rewrite(
                action="rewrite",
                instruction="更抓人",
                current_segments=self.segments,
                visual_brief=self.visual,
                chat_json_fn=fake_chat,
            )


if __name__ == "__main__":
    unittest.main()
