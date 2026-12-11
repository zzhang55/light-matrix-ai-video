import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FEATURE = ROOT / "frontend" / "src" / "features" / "group-buy-cocreate"


class GroupBuyCocreateChatExperienceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = (FEATURE / "GroupBuyCoCreatePage.tsx").read_text(encoding="utf-8")
        cls.operation = (FEATURE / "chat-operation.ts").read_text(encoding="utf-8")
        cls.bubble = (FEATURE / "ChatOperationBubble.tsx").read_text(encoding="utf-8")
        cls.progressive = (FEATURE / "ProgressiveAssistantMessage.tsx").read_text(
            encoding="utf-8"
        )
        cls.styles = (FEATURE / "group-buy-cocreate.css").read_text(encoding="utf-8")

    def test_completed_plain_reply_hides_status_only_after_message_arrives(self):
        self.assertIn("shouldShowChatOperationBubble", self.operation)
        self.assertIn("operation.status !== 'succeeded'", self.operation)
        self.assertIn("['discussion', 'clarification']", self.operation)
        self.assertIn("operation.stale !== true", self.operation)
        self.assertIn("operation.assistant_message_id != null", self.operation)
        self.assertIn("assistantMessageDelivered", self.operation)
        self.assertIn("message.id != null", self.page)
        self.assertIn("String(message.id) === String(chatOperation.assistant_message_id)", self.page)
        self.assertIn("chatOperation && showChatOperationBubble", self.page)

    def test_proposal_and_non_success_states_keep_semantic_status_cards(self):
        self.assertIn("operation.response_type === 'proposal'", self.bubble)
        self.assertIn("? 'AI 修改摘要'", self.bubble)
        self.assertIn("? 'AI 正在处理'", self.bubble)
        self.assertIn(": 'AI 回复状态'", self.bubble)
        self.assertIn("if (operation.status !== 'succeeded') return true", self.operation)

    def test_only_a_live_operation_completion_arms_the_progressive_reply(self):
        self.assertIn("observedIncompleteChatOperations", self.page)
        self.assertIn("if (operation.status !== 'succeeded')", self.page)
        self.assertIn(
            "observedIncompleteChatOperations.current.has(operation.request_id)",
            self.page,
        )
        self.assertIn("playedAssistantMessages", self.page)
        self.assertIn("chatHistoryHydrated", self.page)
        self.assertIn("playedAssistantMessages.current.add(String(message.id))", self.page)
        self.assertIn("setProgressiveAssistantMessageId(messageId)", self.page)
        self.assertIn(
            "key={animateAssistantReply ? `revealing-${key}` : `settled-${key}`}",
            self.page,
        )
        self.assertIn("observedIncompleteChatOperations.current.clear()", self.page)
        self.assertIn("playedAssistantMessages.current.clear()", self.page)

    def test_progressive_text_uses_graphemes_punctuation_pauses_and_reduced_motion(self):
        self.assertIn("new Intl.Segmenter('zh-CN', { granularity: 'grapheme' })", self.progressive)
        self.assertIn("SENTENCE_PAUSE_MS", self.progressive)
        self.assertIn("CLAUSE_PAUSE_MS", self.progressive)
        self.assertIn("MAX_REVEAL_DURATION_MS = 5_000", self.progressive)
        self.assertIn("MAX_REVEAL_DURATION_MS / naturalDuration", self.progressive)
        self.assertIn("Math.floor(delay * scale)", self.progressive)
        self.assertIn("prefers-reduced-motion: reduce", self.progressive)
        self.assertIn("animationFinished.current = true", self.progressive)
        self.assertIn("if (!animate) return content", self.progressive)
        self.assertNotIn("if (!animate || reducedMotion) return content", self.progressive)
        self.assertIn("gcc-progressive-text__reduced", self.progressive)
        self.assertIn('aria-hidden="true"', self.progressive)
        self.assertIn('aria-live="polite"', self.progressive)
        self.assertIn('aria-atomic="true"', self.progressive)
        self.assertNotIn('aria-live="polite"\n            onScroll', self.page)

        # A maximum-length 600-grapheme backend reply must complete within the
        # five-second budget, including the longer sentence punctuation pauses.
        natural_delays = [28 if index == 0 else (132 if index % 40 == 0 else 28)
                          for index in range(600)]
        scale = 5_000 / sum(natural_delays)
        scheduled = [max(1, int(delay * scale)) for delay in natural_delays]
        self.assertLessEqual(sum(scheduled), 5_000)

    def test_progress_only_scrolls_the_chat_container_when_following(self):
        self.assertIn("const container = chatMessagesRef.current", self.page)
        self.assertIn("if (!container || !chatShouldFollowRef.current) return", self.page)
        self.assertIn(
            "container.scrollTo({ top: container.scrollHeight, behavior: 'auto' })",
            self.page,
        )
        self.assertIn("gcc-progressive-text__measure", self.styles)
        self.assertIn("visibility: hidden", self.styles)
        self.assertIn("gcc-progressive-text__visible", self.styles)
        self.assertIn("position: absolute", self.styles)


if __name__ == "__main__":
    unittest.main()
