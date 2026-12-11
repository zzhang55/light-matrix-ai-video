import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FEATURE_ROOT = (
    ROOT
    / "frontend"
    / "src"
    / "features"
    / "group-buy-cocreate"
)
PAGE_PATH = FEATURE_ROOT / "GroupBuyCoCreatePage.tsx"
MATERIALS_PATH = FEATURE_ROOT / "GroupBuyMaterialPreparation.tsx"


class GroupBuyCocreateMaterialClarityContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = PAGE_PATH.read_text(encoding="utf-8")
        cls.materials = MATERIALS_PATH.read_text(encoding="utf-8")

    def test_chat_auto_follow_scrolls_only_the_chat_container(self):
        self.assertNotIn("messageEndRef", self.page)
        self.assertIn("const chatMessagesRef = useRef<HTMLDivElement>(null)", self.page)
        self.assertIn("ref={chatMessagesRef}", self.page)
        self.assertIn(
            "container.scrollTo({ top: container.scrollHeight, behavior })",
            self.page,
        )
        self.assertIn("if (!container || !messages.length || locked) return", self.page)
        self.assertIn("chatShouldFollowRef.current", self.page)

    def test_unchanged_poll_results_do_not_replace_the_message_array(self):
        self.assertIn("function sameCoCreateMessage", self.page)
        self.assertIn("next.every((message, index) => sameCoCreateMessage", self.page)
        self.assertIn("? current\n    : next", self.page)

    def test_material_stage_hides_the_old_script_and_chat_workspace(self):
        condition = "{(!scriptConfirmed || productionStarted) && ("
        self.assertGreaterEqual(self.page.count(condition), 2)
        self.assertIn("选择参考素材并查看费用", self.page)

    def test_material_page_explains_the_three_user_steps(self):
        expected_copy = (
            "全片人物和声音各选一次",
            "每个视频片段选一张场景图",
            "查看费用后开始生成",
            "会拍什么",
            "会说什么",
            "本段参考哪张图",
            "下一步：查看费用",
            "确认并开始生成",
        )
        for text in expected_copy:
            self.assertIn(text, self.materials)


if __name__ == "__main__":
    unittest.main()
