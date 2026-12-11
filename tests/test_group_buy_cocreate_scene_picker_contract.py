import re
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
MATERIALS_PATH = FEATURE_ROOT / "GroupBuyMaterialPreparation.tsx"
STYLES_PATH = FEATURE_ROOT / "group-buy-cocreate.css"


def _css_rule(source: str, selector: str) -> str:
    match = re.search(rf"{re.escape(selector)}\s*\{{(?P<body>[^}}]*)\}}", source)
    if not match:
        raise AssertionError(f"missing CSS rule for {selector}")
    return match.group("body")


class GroupBuyCocreateScenePickerContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.materials = MATERIALS_PATH.read_text(encoding="utf-8")
        cls.styles = STYLES_PATH.read_text(encoding="utf-8")

        start = cls.materials.index(
            "{pickerOpen && ("
        )
        end = cls.materials.index(
            '<div className="gcc-segment-material__reason">',
            start,
        )
        cls.picker = cls.materials[start:end]

    def test_each_segment_chooses_from_real_image_buttons_not_a_name_select(self):
        self.assertNotIn("<select", self.picker)
        self.assertNotIn("<option", self.picker)
        self.assertIn('className="gcc-segment-material__gallery"', self.picker)
        self.assertIn("<button", self.picker)
        self.assertRegex(self.picker, r"<img\s+src=\{asset\.url\}")
        self.assertLess(self.picker.index("<button"), self.picker.index("<img"))
        self.assertLess(self.picker.index("<img"), self.picker.rindex("</button>"))

    def test_recommended_selected_and_unavailable_states_are_visible_on_the_image(self):
        expected_badges = (
            'className="gcc-segment-material__choice-badges"',
            '<i className="is-recommended">AI 推荐</i>',
            '<i className="is-selected">已选择</i>',
            '<i className="is-unavailable">不可用</i>',
        )
        for badge in expected_badges:
            self.assertIn(badge, self.picker)
        self.assertIn("selected = asset.id === selectedId", self.picker)
        self.assertIn("recommended = asset.id === recommendedId", self.picker)

    def test_blank_unnamed_and_duplicate_names_receive_stable_distinguishable_labels(self):
        helper = re.search(
            r"function sceneAssetName\(asset: Asset, sceneAssets: Asset\[\]\)\s*"
            r"\{(?P<body>.*?)\n\}",
            self.materials,
            re.DOTALL,
        )
        self.assertIsNotNone(helper)
        body = helper.group("body")
        self.assertIn("asset.name?.trim()", body)
        self.assertIn("[...sceneAssets].sort", body)
        self.assertIn("stableOrder.findIndex", body)
        self.assertIn("`场景图 ${", body)
        self.assertIn("未命名", body)
        self.assertIn("const duplicateName = sceneAssets.some", body)
        self.assertIn("`${name} · ${fallback}`", body)

        self.assertIn(
            "const displayName = sceneAssetName(asset, sceneOptions)",
            self.picker,
        )
        self.assertIn("<b>{displayName}</b>", self.picker)
        self.assertIn("aria-label={`${displayName}", self.picker)

    def test_unavailable_images_explain_why_and_remain_accessibly_identified(self):
        self.assertIn("const disabledReason = !assetReady(asset)", self.picker)
        self.assertIn("? unavailableReason(asset)", self.picker)
        self.assertIn("? '这张图不符合当前生成要求'", self.picker)
        self.assertIn("aria-disabled={hardDisabled}", self.picker)
        self.assertIn("不可用：${disabledReason}", self.picker)
        self.assertIn("if (hardDisabled) return", self.picker)
        self.assertIn("hardDisabled\n                                        ? disabledReason", self.picker)

    def test_image_choices_expose_one_labeled_radio_group_and_checked_state(self):
        self.assertIn('role="radiogroup"', self.picker)
        self.assertIn("aria-labelledby={scenePickerLabelId}", self.picker)
        self.assertIn('role="radio"', self.picker)
        self.assertIn("aria-checked={selected}", self.picker)
        self.assertIn("aria-label={`${displayName}", self.picker)
        self.assertIn("aria-hidden=\"true\"", self.picker)

    def test_gallery_can_be_opened_and_closed_and_selection_closes_it(self):
        self.assertIn("aria-expanded={pickerOpen}", self.materials)
        self.assertIn("aria-controls={scenePickerId}", self.materials)
        for label in ("收起选择", "更换选择", "选择使用方式"):
            self.assertIn(label, self.materials)
        self.assertIn(
            "if (firstMissingScene) setOpenScenePicker(firstMissingScene.segment_index)",
            self.materials,
        )
        self.assertIn(
            "chooseSceneFromPicker(segment.segment_index, asset.id)",
            self.picker,
        )
        chooser = re.search(
            r"function chooseSceneFromPicker\(segmentIndex: number, selection: Exclude<SceneSelectionValue, null>\)\s*"
            r"\{(?P<body>.*?)\n\s*\}",
            self.materials,
            re.DOTALL,
        )
        self.assertIsNotNone(chooser)
        self.assertIn("chooseScene(segmentIndex, selection)", chooser.group("body"))
        self.assertIn("setOpenScenePicker(null)", chooser.group("body"))

        scene_chooser = re.search(
            r"function chooseScene\(segmentIndex: number, selection: SceneSelectionValue\)\s*"
            r"\{(?P<body>.*?)\n\s*\}",
            self.materials,
            re.DOTALL,
        )
        self.assertIsNotNone(scene_chooser)
        self.assertIn("invalidateQuote()", scene_chooser.group("body"))

    def test_broken_image_urls_show_a_named_placeholder_without_removing_the_choice(self):
        self.assertIn(
            "const [failedImageUrls, setFailedImageUrls] = useState<string[]>([])",
            self.materials,
        )
        self.assertIn("function markImageFailed(url: string)", self.materials)
        self.assertIn("onError={() => markImageFailed(asset.url)}", self.picker)
        self.assertIn(
            'className="gcc-segment-material__choice-image-placeholder"',
            self.picker,
        )
        self.assertIn("预览暂时无法显示", self.picker)
        self.assertIn(
            'className="gcc-segment-material__preview-placeholder"',
            self.materials,
        )

    def test_radio_choices_support_roving_focus_and_direction_keys(self):
        self.assertIn("tabIndex={asset.id === radioTabStopValue ? 0 : -1}", self.picker)
        self.assertIn("onKeyDown={event => handleSceneChoiceKeyDown", self.picker)
        for key in (
            "ArrowLeft",
            "ArrowRight",
            "ArrowUp",
            "ArrowDown",
            "Home",
            "End",
        ):
            self.assertIn(f"'{key}'", self.materials)
        self.assertIn("event.preventDefault()", self.materials)
        self.assertIn("selectableSceneValues[nextIndex]", self.materials)
        self.assertIn(
            "chooseScene(segment.segment_index, nextValue)",
            self.materials,
        )
        self.assertIn(
            "`gcc-segment-scene-option-${segment.segment_index}-${value}`",
            self.materials,
        )

    def test_ai_recommendation_refresh_explicitly_preserves_manual_choices(self):
        self.assertIn("if (!userChangedMaterials.current)", self.materials)
        self.assertIn("AI 推荐已更新", self.materials)
        self.assertIn("你的手动选择已保留", self.materials)

    def test_mobile_gallery_keeps_two_columns_and_touch_targets_are_at_least_44px(self):
        toggle_rule = _css_rule(
            self.styles,
            ".gcc-segment-material__picker-toggle",
        )
        choice_rule = _css_rule(
            self.styles,
            ".gcc-segment-material__choice",
        )
        self.assertRegex(toggle_rule, r"min-height:\s*44px")
        self.assertRegex(choice_rule, r"min-height:\s*44px")

        desktop_gallery_rule = _css_rule(
            self.styles,
            ".gcc-segment-material__gallery",
        )
        self.assertRegex(
            desktop_gallery_rule,
            r"grid-template-columns:\s*repeat\(4,\s*minmax\(0,\s*1fr\)\)",
        )

        mobile_start = self.styles.index("@media (max-width: 560px)")
        mobile_styles = self.styles[mobile_start:]
        gallery_rule = _css_rule(
            mobile_styles,
            ".gcc-segment-material__gallery",
        )
        self.assertRegex(
            gallery_rule,
            r"grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)",
        )


if __name__ == "__main__":
    unittest.main()
