import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FEATURE_ROOT = ROOT / "frontend" / "src" / "features" / "group-buy-cocreate"


class GroupBuyCocreateOptionalSceneReferenceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.materials = (FEATURE_ROOT / "GroupBuyMaterialPreparation.tsx").read_text(
            encoding="utf-8"
        )
        cls.timeline = (FEATURE_ROOT / "MaterialArrangementTimeline.tsx").read_text(
            encoding="utf-8"
        )
        cls.api = (FEATURE_ROOT / "api.ts").read_text(encoding="utf-8")
        cls.types = (FEATURE_ROOT / "types.ts").read_text(encoding="utf-8")
        cls.styles = (FEATURE_ROOT / "group-buy-cocreate.css").read_text(
            encoding="utf-8"
        )

    def test_none_is_a_first_class_state_not_a_missing_scene(self):
        self.assertIn("type SceneSelectionValue = number | 'none' | null", self.materials)
        self.assertIn("if (selection === 'none') return true", self.materials)
        self.assertIn("if (assetId === 'none') return false", self.materials)
        self.assertIn("selectedNoReference", self.materials)
        self.assertIn("? '无需上传'", self.materials)

    def test_none_card_is_the_first_visible_radio_choice_with_honest_copy(self):
        none_card = self.materials.index("sceneChoiceId('none')")
        image_choices = self.materials.index("{sceneOptions.map(asset =>", none_card)
        self.assertLess(none_card, image_choices)
        for text in (
            "不使用场景参考图",
            "无需上传图片",
            "AI 按分镜生成",
            "与真实门店一致性可能较弱",
        ):
            self.assertIn(text, self.materials)
        self.assertIn('role="radio"', self.materials[none_card:image_choices])
        self.assertIn("aria-checked={selectedNoReference}", self.materials)
        self.assertIn("chooseSceneFromPicker(segment.segment_index, 'none')", self.materials)

    def test_request_sends_explicit_none_only_for_required_segments(self):
        self.assertIn("requiredSceneSegmentIndexes.flatMap", self.materials)
        self.assertIn("use_scene_reference: false", self.materials)
        self.assertIn("scene_asset_id: null", self.materials)
        self.assertIn("use_scene_reference: true", self.materials)
        self.assertIn(
            "requiredSceneSegments.map(segment => segment.segment_index)",
            self.materials,
        )

    def test_server_and_browser_restore_preserve_explicit_none(self):
        self.assertIn("use_scene_reference: boolean", self.types)
        self.assertIn("scene_asset_id: number | null", self.types)
        self.assertIn("assignment.use_scene_reference === false", self.api)
        self.assertIn("scene_asset_id: explicitlySkipsReference ? null", self.api)
        self.assertIn("source.use_scene_reference !== false", self.materials)
        self.assertIn("item.use_scene_reference === false ? 'none'", self.materials)

    def test_none_invalidates_quote_can_be_replaced_and_is_not_overwritten_by_ai(self):
        self.assertIn("function chooseScene(segmentIndex: number, selection: SceneSelectionValue)", self.materials)
        self.assertIn("setAcceptedSceneWarnings", self.materials)
        self.assertIn("invalidateQuote()", self.materials)
        self.assertIn("if (!userChangedMaterials.current)", self.materials)
        self.assertIn("chooseSceneFromPicker(segment.segment_index, asset.id)", self.materials)

    def test_timeline_and_conflict_state_explain_no_reference(self):
        self.assertIn("selection === 'none'", self.timeline)
        self.assertIn("'无场景参考图'", self.timeline)
        self.assertIn("is-no-reference", self.timeline)
        self.assertIn("确认按文字生成", self.materials)
        self.assertIn("AI 会按分镜生成通用环境和动作，不会参考真实门店", self.materials)
        self.assertIn("gcc-segment-material__notice--no-reference", self.styles)

    def test_mobile_keeps_two_columns_and_none_is_keyboard_selectable(self):
        mobile = self.styles[self.styles.index("@media (max-width: 560px)") :]
        self.assertIn("grid-template-columns: repeat(2, minmax(0, 1fr))", mobile)
        self.assertIn("min-height: 44px", self.styles)
        self.assertIn("handleSceneChoiceKeyDown('none', event)", self.materials)
        for key in ("ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"):
            self.assertIn(f"'{key}'", self.materials)


if __name__ == "__main__":
    unittest.main()
