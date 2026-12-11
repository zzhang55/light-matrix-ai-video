import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services import video_pipeline_service as video_pipeline


class ArchitectureCleanupTests(unittest.TestCase):
    def test_formal_runtime_skills_are_removed(self):
        root = Path(__file__).resolve().parents[1]
        self.assertFalse(
            (root / "skills/massage-local-life-script-factory").exists()
        )
        self.assertFalse(
            (root / "skills/seedance20-store-ad-prompt").exists()
        )
        self.assertTrue(
            (root / "services/massage_script_contract.json").is_file()
        )

    def test_composition_uses_the_current_png_caption_path(self):
        self.assertFalse(hasattr(video_pipeline, "split_script"))
        self.assertFalse(hasattr(video_pipeline, "write_ass"))
        self.assertFalse(hasattr(video_pipeline, "ass_timestamp"))
        self.assertFalse(hasattr(video_pipeline, "ass_escape"))

        shots = [
            {"duration": 5, "dialogue": "第一镜"},
            {"duration": 5, "dialogue": "第二镜"},
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output = root / "result.mp4"
            shot_paths = [root / "shot-1.mp4", root / "shot-2.mp4"]

            def fake_run(command, timeout=120):
                Path(command[-1]).write_bytes(b"0" * 2048)
                return ""

            with patch.object(video_pipeline, "render_caption_png") as render_caption, \
                 patch.object(video_pipeline, "has_audio", return_value=False), \
                 patch.object(video_pipeline, "run", side_effect=fake_run) as run_command, \
                 patch.object(
                     video_pipeline,
                     "media_metadata",
                     return_value={"duration": 10, "width": 720, "height": 1280},
                 ):
                metadata = video_pipeline.compose_shots(
                    shot_paths,
                    shots,
                    output,
                    "测试门店",
                )

        self.assertEqual(metadata["width"], 720)
        self.assertEqual(render_caption.call_count, 3)
        self.assertEqual(render_caption.call_args_list[-1].args[-1], "cta")
        command = run_command.call_args.args[0]
        self.assertIn("overlay=(W-w)/2:H-h-105", ";".join(command))
        self.assertNotIn("ass=", ";".join(command))


if __name__ == "__main__":
    unittest.main()
