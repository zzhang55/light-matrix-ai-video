import math
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TIMELINE_PATH = (
    ROOT
    / "frontend"
    / "src"
    / "features"
    / "group-buy-cocreate"
    / "DualTrackTimeline.tsx"
)
STYLES_PATH = TIMELINE_PATH.with_name("group-buy-cocreate.css")
ARRANGEMENT_TIMELINE_PATH = TIMELINE_PATH.with_name(
    "MaterialArrangementTimeline.tsx"
)


def _jsx_div(source: str, class_marker: str) -> str:
    """Return the balanced div containing one unique class marker."""

    marker_index = source.index(class_marker)
    start = source.rfind("<div", 0, marker_index)
    if start < 0:
        raise AssertionError(f"missing opening div for {class_marker}")

    depth = 0
    for match in re.finditer(r"<div\b|</div>", source[start:]):
        if match.group(0).startswith("</"):
            depth -= 1
            if depth == 0:
                return source[start : start + match.end()]
        else:
            depth += 1
    raise AssertionError(f"unbalanced div for {class_marker}")


def _css_rule(source: str, selector: str) -> str:
    match = re.search(rf"{re.escape(selector)}\s*\{{(?P<body>[^}}]*)\}}", source)
    if not match:
        raise AssertionError(f"missing CSS rule for {selector}")
    return match.group("body")


class GroupBuyCocreateTimelineScrollContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.timeline = TIMELINE_PATH.read_text(encoding="utf-8")
        cls.styles = STYLES_PATH.read_text(encoding="utf-8")

    def test_short_timelines_fit_and_long_timelines_expand_at_24_pixels_per_second(self):
        fit_limit = int(
            re.search(
                r"FIT_TIMELINE_DURATION_SECONDS\s*=\s*(\d+)",
                self.timeline,
            ).group(1)
        )
        pixels_per_second = int(
            re.search(
                r"TIMELINE_PIXELS_PER_SECOND\s*=\s*(\d+)",
                self.timeline,
            ).group(1)
        )
        helper = re.search(
            r"function timelineTrackMinimumWidth\(total: number\)\s*\{(?P<body>.*?)\n\}",
            self.timeline,
            re.DOTALL,
        ).group("body")

        self.assertEqual(fit_limit, 20)
        self.assertEqual(pixels_per_second, 24)
        self.assertIn("total <= FIT_TIMELINE_DURATION_SECONDS", helper)
        self.assertIn("Math.ceil(total * TIMELINE_PIXELS_PER_SECOND)", helper)

        width_for = lambda seconds: (
            0 if seconds <= fit_limit else math.ceil(seconds * pixels_per_second)
        )
        self.assertEqual(width_for(15), 0)
        self.assertEqual(width_for(20), 0)
        self.assertEqual(width_for(30), 720)
        self.assertEqual(width_for(40), 960)

        canvas_rule = _css_rule(self.styles, ".gcc-dual-timeline__canvas")
        self.assertIn("width: max(", canvas_rule)
        self.assertIn("var(--gcc-timeline-label-width)", canvas_rule)
        self.assertIn("var(--gcc-timeline-column-gap)", canvas_rule)
        self.assertIn("var(--gcc-timeline-track-min-width)", canvas_rule)

    def test_scale_visuals_and_dialogue_share_exactly_one_horizontal_scroller(self):
        marker = 'className="gcc-dual-timeline__scroller"'
        self.assertEqual(self.timeline.count(marker), 1)
        scroller = _jsx_div(self.timeline, marker)

        expected_children = (
            "gcc-dual-timeline__canvas",
            "gcc-dual-timeline__scale",
            "gcc-dual-timeline__track--visual",
            "gcc-dual-timeline__track--dialogue",
        )
        positions = [scroller.index(child) for child in expected_children]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn("gcc-dual-timeline__reviews", scroller)

        scroller_rule = _css_rule(self.styles, ".gcc-dual-timeline__scroller")
        self.assertIn("overflow-x: auto", scroller_rule)
        self.assertIn("overflow-y: hidden", scroller_rule)
        track_rule = _css_rule(self.styles, ".gcc-dual-timeline__track")
        self.assertIn("overflow: hidden", track_rule)
        self.assertNotIn("overflow-x: auto", track_rule)

    def test_labels_stay_fixed_without_collapsing_to_a_mobile_single_column(self):
        sticky_rule = _css_rule(
            self.styles,
            ".gcc-dual-timeline__scale > span,\n.gcc-dual-timeline__label",
        )
        self.assertIn("position: sticky", sticky_rule)
        self.assertRegex(sticky_rule, r"left:\s*0")

        timeline_grid_rules = re.findall(
            r"\.gcc-dual-timeline__scale,\s*"
            r"\.gcc-dual-timeline__row\s*\{(?P<body>[^}]*)\}",
            self.styles,
        )
        self.assertGreaterEqual(len(timeline_grid_rules), 2)
        for rule in timeline_grid_rules:
            self.assertIn(
                "grid-template-columns: var(--gcc-timeline-label-width) minmax(0, 1fr)",
                rule,
            )

    def test_selecting_either_track_item_only_scrolls_the_shared_viewport(self):
        self.assertIn("const scrollerRef = useRef<HTMLDivElement | null>(null)", self.timeline)
        self.assertIn("const selectedItemRef = useRef<HTMLButtonElement | null>(null)", self.timeline)
        self.assertEqual(
            self.timeline.count(
                "ref={showEditor && selected ? selectedItemRef : undefined}"
            ),
            2,
        )
        self.assertIn("scroller.clientWidth", self.timeline)
        self.assertIn("scroller.scrollLeft", self.timeline)
        self.assertIn("scroller.scrollTo({", self.timeline)
        self.assertNotIn("scrollIntoView", self.timeline)

        # Long compact/read-only timelines remain keyboard-scrollable even when
        # their item buttons are disabled.
        self.assertIn("tabIndex={trackMinimumWidth ? 0 : undefined}", self.timeline)
        self.assertIn("onKeyDown={(event) => {", self.timeline)
        self.assertIn("aria-describedby={trackMinimumWidth ? scrollInstructionsId : undefined}", self.timeline)


class GroupBuyMaterialArrangementTimelineScrollContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.timeline = ARRANGEMENT_TIMELINE_PATH.read_text(encoding="utf-8")
        cls.styles = STYLES_PATH.read_text(encoding="utf-8")

    def test_all_arrangement_tracks_share_one_horizontal_scroller(self):
        marker = 'className="gcc-arrangement-timeline__scroller"'
        self.assertEqual(self.timeline.count(marker), 1)
        scroller = _jsx_div(self.timeline, marker)
        self.assertIn("gcc-arrangement-timeline__scale", scroller)
        self.assertEqual(scroller.count("gcc-arrangement-timeline__track"), 4)

        scroller_rule = _css_rule(
            self.styles,
            ".gcc-arrangement-timeline__scroller",
        )
        self.assertIn("overflow-x: auto", scroller_rule)
        self.assertIn("overflow-y: hidden", scroller_rule)

    def test_arrangement_scroller_supports_direction_keys_and_home_end(self):
        self.assertIn("tabIndex={0}", self.timeline)
        self.assertIn("onKeyDown={(event) => {", self.timeline)
        for key in ("ArrowLeft", "ArrowRight", "Home", "End"):
            self.assertIn(f"event.key === '{key}'", self.timeline)
        self.assertIn("scroller.scrollTo({", self.timeline)
        self.assertIn("prefers-reduced-motion: reduce", self.timeline)


if __name__ == "__main__":
    unittest.main()
