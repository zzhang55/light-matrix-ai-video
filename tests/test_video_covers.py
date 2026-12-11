import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services import video_pipeline_service
from tests._server_test_runtime import reset_server_state, server


class VideoCoverServiceTests(unittest.TestCase):
    def test_cover_uses_point_two_seconds_then_falls_back_to_first_frame(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.mp4"
            target = root / "cover.jpg"
            source.write_bytes(b"video")
            commands = []

            def fake_run(command, timeout=120):
                commands.append(command)
                if len(commands) == 1:
                    raise subprocess.CalledProcessError(1, command)
                Path(command[-1]).write_bytes(b"jpeg")
                return ""

            with patch.object(
                video_pipeline_service,
                "run",
                side_effect=fake_run,
            ):
                result = video_pipeline_service.generate_video_cover(
                    source,
                    target,
                )

            self.assertEqual(result, target)
            self.assertEqual(target.read_bytes(), b"jpeg")
            self.assertEqual(commands[0][commands[0].index("-ss") + 1], "0.200")
            self.assertEqual(commands[1][commands[1].index("-ss") + 1], "0.000")
            video_filter = commands[1][commands[1].index("-vf") + 1]
            self.assertIn(
                "scale=600:800:force_original_aspect_ratio=increase",
                video_filter,
            )
            self.assertIn("crop=600:800", video_filter)
            self.assertFalse(any(root.glob(".*.tmp.jpg")))

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "需要 FFmpeg",
    )
    def test_cover_is_a_real_three_by_four_image(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "landscape.mp4"
            target = root / "cover.jpg"
            subprocess.run(
                [
                    "ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi",
                    "-i", "color=c=blue:s=640x360:d=1",
                    "-pix_fmt", "yuv420p",
                    source,
                ],
                check=True,
            )

            video_pipeline_service.generate_video_cover(source, target)
            metadata = video_pipeline_service.media_metadata(target)

            self.assertEqual(metadata["width"], 600)
            self.assertEqual(metadata["height"], 800)


class VideoCoverPersistenceTests(unittest.TestCase):
    def setUp(self):
        reset_server_state()

    def test_enrich_job_prefers_persisted_cover_and_keeps_legacy_fallback(self):
        scene = {
            "id": 901,
            "store_id": 1,
            "kind": "scene",
            "name": "门店",
            "url": "/data/uploads/scene.jpg",
        }
        server.DB["assets"].append(scene)
        job = {
            "id": 1,
            "user_id": 2,
            "store_id": 1,
            "template_id": 1,
            "scene_asset_id": scene["id"],
            "cover_url": "/data/videos/job-1-cover.jpg",
        }
        handler = object.__new__(server.Handler)

        enriched = handler.enrich_job(job)
        legacy = handler.enrich_job({**job, "cover_url": None})

        self.assertEqual(
            enriched["cover_url"],
            "/data/videos/job-1-cover.jpg",
        )
        self.assertEqual(legacy["cover_url"], scene["url"])

    def test_backfill_continues_after_one_cover_failure(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            videos = Path(temp_dir)
            first_video = videos / "job-1.mp4"
            second_video = videos / "job-2.mp4"
            first_video.write_bytes(b"first")
            second_video.write_bytes(b"second")
            jobs = [
                {
                    "id": 1,
                    "status": "success",
                    "result_video_url": "/data/videos/job-1.mp4",
                },
                {
                    "id": 2,
                    "status": "success",
                    "result_video_url": "/data/videos/job-2.mp4",
                },
            ]
            server.DB["jobs"] = jobs

            def fake_generate(source, target):
                if Path(target).name == "job-1-cover.jpg":
                    raise RuntimeError("模拟封面失败")
                Path(target).write_bytes(b"cover")

            with patch.object(server, "VIDEOS", videos), \
                 patch.object(
                     server,
                     "generate_video_cover",
                     side_effect=fake_generate,
                 ), \
                 patch.object(server, "save_db") as save_db:
                server.backfill_success_job_covers()

            self.assertNotIn("cover_url", jobs[0])
            self.assertEqual(
                jobs[1]["cover_url"],
                "/data/videos/job-2-cover.jpg",
            )
            save_db.assert_called_once_with(server.DB)

    def test_cover_failure_does_not_turn_a_finished_video_into_failure(self):
        job = {
            "id": 77,
            "user_id": 2,
            "store_id": 1,
            "template_id": 1,
            "status": "composing",
            "started_at": server.now(),
            "plan_json": {"generation_mode": "single_task"},
            "shot_jobs": [{
                "order": 1,
                "status": "success",
                "result_url": "/data/videos/job-77-shot-1.mp4",
                "cost": 0,
            }],
        }
        server.DB["jobs"] = [job]

        with tempfile.TemporaryDirectory() as temp_dir:
            videos = Path(temp_dir)

            def fake_copy(source, target):
                Path(target).write_bytes(b"video" * 500)

            with patch.object(server, "VIDEOS", videos), \
                 patch.object(server.shutil, "copy2", side_effect=fake_copy), \
                 patch.object(
                     server,
                     "media_metadata",
                     return_value={
                         "duration": 15,
                         "width": 720,
                         "height": 1280,
                     },
                 ), \
                 patch.object(
                     server,
                     "create_job_cover",
                     side_effect=RuntimeError("模拟 FFmpeg 失败"),
                 ), \
                 patch.object(server, "save_db"):
                server.process_job(job["id"])

        self.assertEqual(job["status"], "success")
        self.assertEqual(
            job["result_video_url"],
            "/data/videos/job-77.mp4",
        )
        self.assertNotIn("cover_url", job)


if __name__ == "__main__":
    unittest.main()
