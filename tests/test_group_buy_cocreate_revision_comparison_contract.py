import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FEATURE = ROOT / "frontend" / "src" / "features" / "group-buy-cocreate"


class GroupBuyCocreateRevisionComparisonContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = (FEATURE / "GroupBuyCoCreatePage.tsx").read_text(encoding="utf-8")
        cls.timeline = (FEATURE / "DualTrackTimeline.tsx").read_text(encoding="utf-8")
        cls.api = (FEATURE / "api.ts").read_text(encoding="utf-8")
        cls.styles = (FEATURE / "group-buy-cocreate.css").read_text(encoding="utf-8")

    def test_current_and_candidate_share_one_scale_and_one_native_scroller(self):
        self.assertEqual(
            self.timeline.count('className="gcc-comparison-timeline__scroller"'),
            1,
        )
        self.assertIn(
            "const sharedDuration = Math.max(1, currentDuration, candidateDuration)",
            self.timeline,
        )
        self.assertIn("gcc-comparison-version--current", self.timeline)
        self.assertIn("gcc-comparison-version--candidate", self.timeline)
        self.assertGreaterEqual(
            self.timeline.count("positionStyle(beat.start, beat.end, sharedDuration)"),
            2,
        )
        self.assertGreaterEqual(
            self.timeline.count("positionStyle(segment.start, segment.end, sharedDuration)"),
            2,
        )
        self.assertIn("当前稿到这里结束", self.timeline)
        self.assertIn("overflow-x: auto", self.styles)
        self.assertIn("gcc-comparison-timeline__end-marker", self.styles)

    def test_current_is_read_only_and_candidate_is_directly_editable(self):
        self.assertIn('className="is-readonly"', self.timeline)
        self.assertIn("aria-label={`编辑 AI 新稿画面", self.timeline)
        self.assertIn("aria-label={`编辑 AI 新稿第", self.timeline)
        self.assertIn('aria-label="编辑 AI 新稿标题"', self.timeline)
        self.assertIn("onVisualChange(selectedVisual.id", self.timeline)
        self.assertIn("onDialogueChange(selectedDialogue.segment_id", self.timeline)
        for label in ("已修改", "新增", "我的调整"):
            self.assertIn(label, self.timeline)

    def test_footer_only_keeps_or_replaces_the_complete_candidate(self):
        self.assertIn("保留当前稿", self.page)
        self.assertIn("用这版替换当前稿", self.page)
        self.assertIn("const effectiveSections = [...APPLY_SECTIONS]", self.page)
        self.assertIn("sections: effectiveSections", self.page)
        self.assertNotIn("InlineProposalReviewSection", self.page)
        self.assertNotIn("selectedProposalSections", self.page)

        action_rule = self.styles.index(".gcc-comparison-actions .gcc-button")
        self.assertIn(
            "min-height: 44px",
            self.styles[action_rule : action_rule + 120],
        )
        mobile_rule = self.styles.rindex(".gcc-comparison-actions")
        self.assertIn(
            "grid-template-columns: minmax(0, 1fr)",
            self.styles[mobile_rule : mobile_rule + 220],
        )
        mobile_tabs_rule = self.styles.rindex(".gcc-mobile-tabs button {")
        self.assertIn(
            "min-height: 44px",
            self.styles[mobile_tabs_rule : mobile_tabs_rule + 180],
        )

    def test_pending_draft_has_separate_save_and_discard_routes(self):
        self.assertIn("export async function savePendingCoCreateDraft", self.api)
        self.assertIn("/revisions/${encodeURIComponent(revision)}/draft", self.api)
        self.assertIn("export async function discardPendingCoCreateDraft", self.api)
        self.assertIn("/revisions/${encodeURIComponent(revision)}/discard", self.api)
        self.assertIn("expected_pending_hash", self.page)

    def test_pending_autosave_is_serial_and_chat_waits_for_it(self):
        self.assertIn("const pendingSaveInFlight = useRef(false)", self.page)
        self.assertIn("if (pendingSaveInFlight.current) return null", self.page)
        self.assertIn("pendingSaveInFlight.current = true", self.page)
        self.assertIn("pendingSaveInFlight.current = false", self.page)
        self.assertIn(
            "setPendingSaveState(current => current === 'saving' ? current : 'idle')",
            self.page,
        )
        self.assertIn("loadedPendingRevisionId.current = savedId", self.page)
        self.assertIn("pendingSaveBase.current = {", self.page)
        self.assertIn("if (pendingEditGeneration.current === generation)", self.page)
        self.assertIn("setPendingDirty(true)", self.page)
        self.assertIn(
            "locked={sending || applying || discarding || confirming}",
            self.page,
        )
        self.assertNotIn(
            "locked={sending || applying || discarding || confirming || pendingSaveState === 'saving'}",
            self.page,
        )

        save_before_chat = self.page.index(
            "if (pendingRevision && pendingDirty)",
            self.page.index("async function submitMessage"),
        )
        send_chat = self.page.index("await sendCoCreateMessage", save_before_chat)
        self.assertLess(save_before_chat, send_chat)


if __name__ == "__main__":
    unittest.main()
