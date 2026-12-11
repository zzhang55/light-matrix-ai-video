import unittest

from services.script_segment_rewrite_service import (
    ScriptSegmentRewriteError,
    rewrite_script_segment,
)


class ScriptSegmentRewriteServiceTests(unittest.TestCase):
    def test_returns_only_preview_replacement(self):
        captured = {}

        def fake_chat(messages, **kwargs):
            captured["messages"] = messages
            captured["kwargs"] = kwargs
            return '{"replacement":"生完宝宝后，总觉得身体容易累吗？"}', {}

        result = rewrite_script_segment(
            selected_text="生完宝宝后总感觉浑身疲惫、状态变差？",
            instruction="更口语化，不要太焦虑",
            segment_text="是不是很多宝妈，生完宝宝后总感觉浑身疲惫、状态变差？",
            locked_context={"store": {"name": "宝妈部落"}},
            chat_json_fn=fake_chat,
        )

        self.assertEqual(
            result["replacement"],
            "生完宝宝后，总觉得身体容易累吗？",
        )
        self.assertIn("只改写一段", captured["messages"][1]["content"])
        self.assertEqual(captured["kwargs"]["max_tokens"], 260)

    def test_rejects_text_not_in_current_segment(self):
        with self.assertRaisesRegex(ScriptSegmentRewriteError, "已经变化"):
            rewrite_script_segment(
                selected_text="不在台词里",
                instruction="改得自然一点",
                segment_text="这是当前台词",
                chat_json_fn=lambda *_args, **_kwargs: ('{}', {}),
            )

    def test_visual_rewrite_changes_only_selected_visual_passage(self):
        captured = {}

        def fake_chat(messages, **kwargs):
            captured["prompt"] = messages[1]["content"]
            return '{"replacement":"东方神话的祥云与金色光影"}', {}

        result = rewrite_script_segment(
            selected_text="暖色柔和光影",
            instruction="加入神话元素，但保留写实感",
            segment_text="真实门店场景，使用暖色柔和光影",
            content_kind="visual",
            chat_json_fn=fake_chat,
        )

        self.assertEqual(
            result["replacement"],
            "东方神话的祥云与金色光影",
        )
        self.assertIn("不生成、改写或解释口播台词", captured["prompt"])
        self.assertIn("不复刻具体影视或商业 IP", captured["prompt"])

    def test_rejects_empty_instruction_before_calling_model(self):
        with self.assertRaisesRegex(ScriptSegmentRewriteError, "怎么改"):
            rewrite_script_segment(
                selected_text="当前台词",
                instruction="",
                segment_text="当前台词",
                chat_json_fn=lambda *_args, **_kwargs: ('{}', {}),
            )


if __name__ == "__main__":
    unittest.main()
