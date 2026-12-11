import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services import video_pipeline_service as video_pipeline
from services.edit_plan_service import (
    EDIT_PLAN_VERSION,
    build_edit_plan,
    split_caption_cues,
    validate_edit_plan,
)


class EditPlanTests(unittest.TestCase):
    def setUp(self):
        self.shots = [
            {
                "order": 1,
                "duration": 5,
                "dialogue": "武汉上班的朋友，肩颈是不是总觉得紧？",
            },
            {
                "order": 2,
                "duration": 5,
                "dialogue": "团购价格和服务内容，现在一次讲清楚。",
            },
            {
                "order": 3,
                "duration": 5,
                "dialogue": "点开视频下方团购链接看详情。",
            },
        ]
        self.postprocess = {
            "cta": "点开视频下方团购链接看详情。",
            "music_mood": "轻柔治愈",
        }
        self.offer = {
            "name": "50分钟传统推拿",
            "original_price": "298.00",
            "deal_price": "99.00",
            "validity_text": "具体以团购页为准",
        }

    def test_split_caption_cues_preserves_every_character(self):
        text = "第一句很短。第二句比较长，需要继续拆开但一个字都不能丢！最后一句。"
        cues = split_caption_cues(text, 6, max_chars=8)

        self.assertGreater(len(cues), 3)
        self.assertEqual("".join(item["text"] for item in cues), text)
        self.assertTrue(all(len(item["text"]) <= 8 for item in cues))
        self.assertGreaterEqual(cues[0]["start"], 0)
        self.assertLessEqual(cues[-1]["end"], 6)
        self.assertTrue(all(
            current["end"] <= following["start"]
            for current, following in zip(cues, cues[1:])
        ))

    def test_build_edit_plan_uses_only_locked_price_and_supplied_cta(self):
        plan = build_edit_plan(
            self.shots,
            self.postprocess,
            self.offer,
        )

        self.assertEqual(plan["version"], EDIT_PLAN_VERSION)
        price = plan["shots"][1]["overlays"][0]
        self.assertEqual(price["title"], self.offer["name"])
        self.assertEqual(price["original_price"], self.offer["original_price"])
        self.assertEqual(price["deal_price"], self.offer["deal_price"])
        self.assertEqual(price["disclaimer"], self.offer["validity_text"])
        self.assertEqual(plan["cta"]["text"], self.postprocess["cta"])
        self.assertEqual(plan["cta"]["title"], self.offer["name"])
        self.assertIsNone(plan["audio"]["bgm_track_id"])
        self.assertEqual(plan["audio"]["bgm_status"], "not_configured")

    def test_missing_price_or_cta_does_not_invent_a_card(self):
        plan = build_edit_plan(
            self.shots,
            {"music_mood": "轻柔"},
            {"name": "50分钟传统推拿", "original_price": "298.00"},
        )

        self.assertTrue(all(not row["overlays"] for row in plan["shots"]))
        self.assertIsNone(plan["cta"])

    def test_no_text_mode_removes_captions_price_and_cta_overlays(self):
        postprocess = {
            **self.postprocess,
            "subtitles": False,
            "text_overlays": False,
        }
        plan = build_edit_plan(self.shots, postprocess, self.offer)

        self.assertTrue(all(
            not row["caption_cues"] and not row["overlays"]
            for row in plan["shots"]
        ))
        self.assertIsNone(plan["cta"])
        self.assertEqual(plan["features"], {
            "subtitles_enabled": False,
            "text_overlays_enabled": False,
        })
        # The composer validates the persisted snapshot without receiving the
        # original script postprocess dictionary again.
        validate_edit_plan(plan, self.shots)

    def test_illegal_bgm_id_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "授权白名单"):
            build_edit_plan(
                self.shots,
                {**self.postprocess, "bgm_track_id": "../../private.mp3"},
                self.offer,
            )

    def test_validation_rejects_tampered_price_and_cta(self):
        plan = build_edit_plan(self.shots, self.postprocess, self.offer)
        plan["shots"][1]["overlays"][0]["deal_price"] = "9.90"
        with self.assertRaisesRegex(ValueError, "锁定团购事实"):
            validate_edit_plan(
                plan,
                self.shots,
                postprocess=self.postprocess,
                offer_snapshot=self.offer,
            )

        plan = build_edit_plan(self.shots, self.postprocess, self.offer)
        plan["cta"]["text"] = "系统已经自动挂好链接"
        with self.assertRaisesRegex(ValueError, "后期文案"):
            validate_edit_plan(
                plan,
                self.shots,
                postprocess=self.postprocess,
                offer_snapshot=self.offer,
            )

    @unittest.skipUnless(sys.platform == "darwin", "CoreText renderer only runs on macOS")
    def test_renderer_wrap_does_not_silently_truncate(self):
        from tools.render_caption import wrap_text

        text = "这是一段明显超过三行的字幕内容，用来确认渲染工具不会再把第四行及后续内容静默丢掉。"
        self.assertEqual("".join(wrap_text(text, width=8)), text)


class ComposeShotsTests(unittest.TestCase):
    @staticmethod
    def _fake_run(command, timeout=120):
        Path(command[-1]).write_bytes(b"0" * 4096)
        return ""

    @staticmethod
    def _metadata(duration):
        return {
            "duration": duration,
            "width": 720,
            "height": 1280,
            "fps": "30/1",
            "video_codec": "h264",
            "audio_codec": "aac",
            "has_audio": True,
        }

    def test_new_plan_uses_hard_cuts_short_captions_and_silent_audio_fill(self):
        shots = [
            {"order": 1, "duration": 5, "dialogue": "第一镜是一句短台词。"},
            {"order": 2, "duration": 5, "dialogue": "第二镜继续说明团购内容。"},
        ]
        plan = build_edit_plan(
            shots,
            {"cta": "点开团购链接看详情"},
            {"name": "体验项目", "deal_price": "99.00"},
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output = root / "result.mp4"
            paths = [root / "shot-1.mp4", root / "shot-2.mp4"]
            with patch.object(
                video_pipeline,
                "render_caption_png",
            ) as render_caption, patch.object(
                video_pipeline,
                "has_audio",
                side_effect=[True, False],
            ), patch.object(
                video_pipeline,
                "run",
                side_effect=self._fake_run,
            ) as run_command, patch.object(
                video_pipeline,
                "media_metadata",
                return_value=self._metadata(10),
            ):
                metadata = video_pipeline.compose_shots(
                    paths,
                    shots,
                    output,
                    "测试门店",
                    edit_plan=plan,
                )

            command = run_command.call_args.args[0]
            filter_graph = command[command.index("-filter_complex") + 1]
            self.assertIn("concat=n=2:v=1:a=0", filter_graph)
            self.assertNotIn("xfade=", filter_graph)
            self.assertIn("anullsrc=r=48000:cl=stereo", filter_graph)
            self.assertIn("loudnorm=I=-14.0:TP=-1.5", filter_graph)
            self.assertEqual(metadata["edit_plan_version"], EDIT_PLAN_VERSION)
            self.assertEqual(metadata["transition_type"], "cut")
            self.assertTrue(output.is_file())
            self.assertFalse((root / "result.part.mp4").exists())
            rendered_kinds = [call.args[2] for call in render_caption.call_args_list]
            self.assertIn("caption", rendered_kinds)
            self.assertIn("price", rendered_kinds)
            self.assertIn("cta", rendered_kinds)

    def test_bgm_path_adds_ducking_mix_and_loudness_filters(self):
        shots = [{"order": 1, "duration": 5, "dialogue": "本镜有清楚的人声。"}]
        plan = build_edit_plan(
            shots,
            {"bgm_track_id": "healing_soft_01"},
            {},
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output = root / "result.mp4"
            bgm = root / "licensed-test-bgm.wav"
            bgm.write_bytes(b"controlled caller path")
            with patch.object(video_pipeline, "render_caption_png"), patch.object(
                video_pipeline,
                "has_audio",
                return_value=True,
            ), patch.object(
                video_pipeline,
                "run",
                side_effect=self._fake_run,
            ) as run_command, patch.object(
                video_pipeline,
                "media_metadata",
                return_value=self._metadata(5),
            ):
                metadata = video_pipeline.compose_shots(
                    [root / "shot-1.mp4"],
                    shots,
                    output,
                    "测试门店",
                    edit_plan=plan,
                    bgm_path=bgm,
                )

            command = run_command.call_args.args[0]
            filter_graph = command[command.index("-filter_complex") + 1]
            self.assertIn("sidechaincompress=", filter_graph)
            self.assertIn("amix=inputs=2", filter_graph)
            self.assertIn("loudnorm=", filter_graph)
            self.assertIn("-stream_loop", command)
            self.assertTrue(metadata["bgm_applied"])
            self.assertEqual(metadata["bgm_track_id"], "healing_soft_01")

    def test_bgm_file_without_allowlisted_plan_id_is_rejected(self):
        shots = [{"order": 1, "duration": 5, "dialogue": "测试"}]
        plan = build_edit_plan(shots, {}, {})
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bgm = root / "unexpected.wav"
            bgm.write_bytes(b"not selected")
            with patch.object(video_pipeline, "has_audio", return_value=False):
                with self.assertRaisesRegex(ValueError, "授权白名单"):
                    video_pipeline.compose_shots(
                        [root / "shot-1.mp4"],
                        shots,
                        root / "result.mp4",
                        "测试门店",
                        edit_plan=plan,
                        bgm_path=bgm,
                    )

    def test_allowlisted_bgm_id_requires_a_caller_controlled_file(self):
        shots = [{"order": 1, "duration": 5, "dialogue": "测试"}]
        plan = build_edit_plan(
            shots,
            {"bgm_track_id": "healing_soft_01"},
            {},
        )
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            video_pipeline,
            "has_audio",
            return_value=False,
        ):
            root = Path(temp_dir)
            with self.assertRaisesRegex(ValueError, "受控本地文件"):
                video_pipeline.compose_shots(
                    [root / "shot-1.mp4"],
                    shots,
                    root / "result.mp4",
                    "测试门店",
                    edit_plan=plan,
                )

    def test_legacy_call_keeps_fade_and_hardcoded_cta(self):
        shots = [
            {"duration": 5, "dialogue": "第一镜"},
            {"duration": 5, "dialogue": "第二镜"},
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output = root / "legacy.mp4"
            with patch.object(
                video_pipeline,
                "render_caption_png",
            ) as render_caption, patch.object(
                video_pipeline,
                "has_audio",
                return_value=False,
            ), patch.object(
                video_pipeline,
                "run",
                side_effect=self._fake_run,
            ) as run_command, patch.object(
                video_pipeline,
                "media_metadata",
                return_value=self._metadata(9.8),
            ):
                metadata = video_pipeline.compose_shots(
                    [root / "shot-1.mp4", root / "shot-2.mp4"],
                    shots,
                    output,
                    "旧门店",
                )

            command = run_command.call_args.args[0]
            filter_graph = command[command.index("-filter_complex") + 1]
            self.assertIn("xfade=transition=fade:duration=0.2", filter_graph)
            self.assertIn("acrossfade=d=0.2", filter_graph)
            self.assertIn("anullsrc=r=48000:cl=stereo", filter_graph)
            self.assertIsNone(metadata["edit_plan_version"])
            self.assertEqual(render_caption.call_count, 3)
            self.assertEqual(
                render_caption.call_args_list[-1].args[1],
                "旧门店 · 欢迎预约到店咨询",
            )

    def test_failure_removes_part_file_and_rendered_overlays(self):
        shots = [{"order": 1, "duration": 5, "dialogue": "失败清理测试。"}]
        plan = build_edit_plan(shots, {}, {})
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output = root / "failed.mp4"

            def fake_render(path, text, kind):
                Path(path).write_bytes(b"png")

            def fail_after_part(command, timeout=120):
                Path(command[-1]).write_bytes(b"partial")
                raise subprocess.CalledProcessError(1, command)

            with patch.object(
                video_pipeline,
                "render_caption_png",
                side_effect=fake_render,
            ), patch.object(
                video_pipeline,
                "has_audio",
                return_value=False,
            ), patch.object(
                video_pipeline,
                "run",
                side_effect=fail_after_part,
            ):
                with self.assertRaises(subprocess.CalledProcessError):
                    video_pipeline.compose_shots(
                        [root / "shot-1.mp4"],
                        shots,
                        output,
                        "测试门店",
                        edit_plan=plan,
                    )

            self.assertFalse((root / "failed.part.mp4").exists())
            self.assertFalse(any(root.glob("failed-overlay-*.png")))
            self.assertFalse(output.exists())

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required")
    @unittest.skipUnless(sys.platform == "darwin", "CoreText renderer only runs on macOS")
    def test_tiny_real_ffmpeg_composition_keeps_audio_when_one_shot_is_silent(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            shot_one = root / "shot-1.mp4"
            shot_two = root / "shot-2.mp4"
            bgm = root / "synthetic-test-bgm.wav"
            output = root / "result.mp4"
            subprocess.run([
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", "color=c=0x334455:s=360x640:d=1.2:r=30",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2",
                "-t", "1.2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", str(shot_one),
            ], check=True)
            subprocess.run([
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", "color=c=0x775544:s=360x640:d=1.2:r=30",
                "-t", "1.2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                str(shot_two),
            ], check=True)
            subprocess.run([
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", "sine=frequency=220:duration=2.4",
                "-c:a", "pcm_s16le", str(bgm),
            ], check=True)
            shots = [
                {"order": 1, "duration": 1.2, "dialogue": "第一镜。"},
                {"order": 2, "duration": 1.2, "dialogue": "第二镜。"},
            ]
            plan = build_edit_plan(
                shots,
                {"bgm_track_id": "healing_soft_01"},
                {},
            )

            metadata = video_pipeline.compose_shots(
                [shot_one, shot_two],
                shots,
                output,
                "测试门店",
                edit_plan=plan,
                bgm_path=bgm,
            )

            self.assertTrue(output.is_file())
            self.assertEqual(metadata["width"], 720)
            self.assertEqual(metadata["height"], 1280)
            self.assertEqual(metadata["video_codec"], "h264")
            self.assertTrue(metadata["has_audio"])
            self.assertTrue(metadata["bgm_applied"])
            self.assertAlmostEqual(metadata["duration"], 2.4, delta=0.2)


if __name__ == "__main__":
    unittest.main()
