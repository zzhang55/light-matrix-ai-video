import json
import unittest
from unittest.mock import patch

from tests._server_test_runtime import server
from services.video_quality_service import subtitle_detection_result


def detection(frame, text, *, confidence=0.9, y=0.2, width=0.5, height=0.04):
    return json.dumps({
        "frame": frame,
        "text": text,
        "confidence": confidence,
        "x": 0.2,
        "y": y,
        "width": width,
        "height": height,
    }, ensure_ascii=False)


class VideoQualityServiceTests(unittest.TestCase):
    def test_selected_interior_scene_explicitly_forbids_fake_storefronts(self):
        rule = server.selected_scene_evidence_rule({"name": "护理室"})

        self.assertIn("只选择了“护理室”", rule)
        self.assertIn("严禁生成门头", rule)
        self.assertIn("虚构店名文字", rule)

    def test_repeated_lower_third_text_is_rejected_as_burned_subtitles(self):
        result = subtitle_detection_result([
            detection("frame-001.jpg", "最近肩颈发沉"),
            detection("frame-002.jpg", "武汉沐光推拿"),
        ], 8)

        self.assertFalse(result["passed"])
        self.assertEqual(result["subtitle_frame_count"], 2)
        self.assertIn("持续字幕", result["reason"])

    def test_one_uncertain_text_frame_does_not_block_delivery(self):
        result = subtitle_detection_result([
            detection("frame-001.jpg", "短暂误识别", confidence=0.3),
            detection(
                "frame-002.jpg", "墙面装饰",
                confidence=0.9, y=0.6, width=0.2, height=0.2,
            ),
        ], 8)

        self.assertTrue(result["passed"])
        self.assertEqual(result["subtitle_frame_count"], 1)

    def test_seedance_shot_is_generated_once_without_quality_gate(self):
        shot = {
            "order": 1,
            "prompt": "原始无字画面提示",
        }
        job = {
            "id": 9001,
            "model_profile_json": {"provider": "seedance"},
        }
        provider_result = {
            "provider_job_id": "only-provider-task",
            "result_path": "/tmp/generated-once.mp4",
            "result_url": "/data/videos/generated-once.mp4",
        }

        with (
            patch.object(server, "provider_for_job") as provider_factory,
        ):
            provider_factory.return_value.generate_shot.return_value = (
                provider_result
            )
            result = server.generate_job_shot_once(job, shot)

        self.assertEqual(result["provider_job_id"], "only-provider-task")
        provider_factory.return_value.generate_shot.assert_called_once_with(
            job, shot,
        )
        self.assertNotIn("quality_retry_count", shot)
        self.assertNotIn("quality_checks", shot)


if __name__ == "__main__":
    unittest.main()
