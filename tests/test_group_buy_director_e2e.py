"""Offline end-to-end coverage for the group-buy AI director pipeline.

The test keeps every production coordinator and API transition in place.  It
replaces only persistence, background-thread scheduling, the video provider,
and local composition so it cannot contact a paid service or write into the
runtime media directories.
"""

from __future__ import annotations

import copy
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from tests._server_test_runtime import reset_server_state, server


class _FakeSegmentProvider:
    def __init__(self, root: Path):
        self.root = root
        self.calls = []

    def generate_shot(self, job, shot):
        order = int(shot["order"])
        self.calls.append({
            "job_id": int(job["id"]),
            "order": order,
            "duration": int(shot["duration"]),
            "reference_assets": list(shot.get("reference_assets") or []),
        })
        result_url = f"/data/videos/director-e2e-{job['id']}-{order}.mp4"
        target = self.root / result_url.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((f"fake-segment-{order}".encode("utf-8")) * 256)
        return {
            "provider_job_id": f"fake-provider-{job['id']}-{order}",
            "result_url": result_url,
            "cost": 0,
            "usage": {"billable_seconds": int(shot["duration"])},
        }


class _FlakyLocalComposer:
    """Fail once after all segments exist, then simulate a local stitch."""

    def __init__(self):
        self.calls = []

    def __call__(
        self,
        paths,
        shots,
        output,
        _store_name,
        *,
        edit_plan=None,
    ):
        self.calls.append({
            "paths": [str(path) for path in paths],
            "orders": [int(shot["order"]) for shot in shots],
            "has_edit_plan": isinstance(edit_plan, dict),
        })
        if not all(Path(path).is_file() for path in paths):
            raise AssertionError("拼接前每个假供应商片段都应已落盘")
        if len(self.calls) == 1:
            raise RuntimeError("simulated local composition interruption")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"fake-composed-video" * 256)
        return {
            "mode": "simulated_local_stitch",
            "source_count": len(paths),
            "subtitles_added": False,
            "bgm_added": False,
            "metadata": {
                "duration": sum(int(shot["duration"]) for shot in shots),
                "width": 720,
                "height": 1280,
            },
        }


class GroupBuyDirectorE2ETests(unittest.TestCase):
    def setUp(self):
        reset_server_state()
        self.user = next(
            item for item in server.DB["users"]
            if item["account"] == "meili001"
        )
        self.store = next(
            item for item in server.DB["stores"]
            if item["user_id"] == self.user["id"]
        )
        self.store.update({
            "name": "光谷舒缓馆",
            "industry": "养生馆",
            "city": "武汉",
            "main_project": "肩颈舒缓",
            "description": "光谷附近的真实到店服务空间",
        })
        self.offer = {
            "id": server.next_id(server.DB["store_offers"]),
            "store_id": self.store["id"],
            "name": "肩颈舒缓到店团购",
            "source_text": "肩颈舒缓到店团购，具体内容以团购详情为准",
            "service_items": ["肩颈舒缓"],
            "platforms": ["douyin"],
            "version": 1,
            "status": "active",
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["store_offers"].append(self.offer)
        self.scene = {
            "id": 9101,
            "store_id": self.store["id"],
            "user_id": self.user["id"],
            "kind": "scene",
            "name": "真实护理室",
            "url": "/data/uploads/director-e2e-scene.png",
            "scene_role": "service_room",
            "status": "normal",
            "created_at": server.now(),
        }
        server.DB["assets"].append(self.scene)
        self.second_scene = {
            "id": 9103,
            "store_id": self.store["id"],
            "user_id": self.user["id"],
            "kind": "scene",
            "name": "真实前台",
            "url": "/data/uploads/director-e2e-front-desk.png",
            "scene_role": "front_desk",
            "status": "normal",
            "created_at": server.now(),
        }
        server.DB["assets"].append(self.second_scene)
        self.person = {
            "id": 9102,
            "store_id": self.store["id"],
            "kind": "person",
            "name": "测试店长",
            "url": "/data/uploads/director-e2e-person.png",
            "status": "normal",
            "consent_checked": True,
            "volcengine_asset_id": "asset-director-e2e-person",
            "is_platform_asset": True,
            "asset_origin": "volcengine_official_virtual",
            "created_at": server.now(),
        }
        server.DB["assets"].append(self.person)
        self.voice = {
            "id": server.next_id(server.DB["voice_assets"]),
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "name": "测试店长声音",
            "purpose": "voice_style",
            "mime_type": "audio/mpeg",
            "extension": "mp3",
            "size_bytes": 1024,
            "fingerprint": "d" * 64,
            "consent_confirmed": True,
            "storage_status": "ready",
            "storage_key": "test/director-e2e-voice.mp3",
            "status": "active",
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["voice_assets"].append(self.voice)
        server.DB["model_profiles"].append({
            "id": "local-director-e2e",
            "display_name": "离线导演 E2E",
            "enabled": True,
            "availability": "available",
            "provider": "local",
            "model": "fake-segment-provider",
            "max_reference_images": 9,
            "duration_options": list(range(4, 16)),
            "ratio": "9:16",
            "resolution": "720p",
            "supports_native_audio": True,
        })
        self.handler = server._InternalWorkflowHandler(self.user)

    @staticmethod
    def _director_planner(payload):
        if len(payload["script_draft"]["dialogue_segments"]) != 3:
            raise AssertionError("离线导演 E2E 固定验证三个生成片段")
        return {"execution_plan": {
            "rationale": "在两处已确认的静音空档切成三个十秒技术片段。",
            "total_duration_seconds": 30,
            "segment_count": 3,
            "segments": [
                {
                    "index": index,
                    "start_seconds": (index - 1) * 10,
                    "end_seconds": index * 10,
                    "duration_seconds": 10,
                    "transition": (
                        "natural_close" if index == 3 else "hard_cut"
                    ),
                    "reference_strategy": "locked_assets",
                }
                for index in range(1, 4)
            ],
            "required_asset_roles": ["store_scene"],
        }}

    def test_confirmed_director_plan_runs_three_segments_and_stitches_once(self):
        balance_before = int(self.user["coin_balance"])
        with tempfile.TemporaryDirectory(
            prefix="group-buy-director-e2e-",
        ) as temp_dir:
            temp_root = Path(temp_dir)
            uploads = temp_root / "data" / "uploads"
            videos = temp_root / "data" / "videos"
            uploads.mkdir(parents=True)
            videos.mkdir(parents=True)
            (uploads / "director-e2e-scene.png").write_bytes(b"fake-scene")
            (uploads / "director-e2e-front-desk.png").write_bytes(
                b"fake-front-desk"
            )
            provider = _FakeSegmentProvider(temp_root)
            composer = _FlakyLocalComposer()

            with (
                patch.dict(
                    os.environ,
                    {"DEFAULT_VIDEO_MODEL_ID": "local-director-e2e"},
                ),
                patch.object(server, "ROOT", temp_root),
                patch.object(server, "UPLOADS", uploads),
                patch.object(server, "VIDEOS", videos),
                patch.object(server, "save_db", lambda _db: None),
                patch.object(
                    server,
                    "build_group_buy_cocreate_generator",
                    return_value=server.deterministic_cocreate_generator,
                ),
                patch.object(
                    server,
                    "build_group_buy_director_planner",
                    return_value=self._director_planner,
                ),
                patch.object(server, "start_creation_run", return_value=False),
                patch.object(server.threading, "Thread"),
                patch.object(server, "provider_for_job", return_value=provider),
                patch.object(server, "compose_shots", side_effect=composer),
                patch.object(server, "create_job_cover", return_value=None),
            ):
                created = self.handler.api_post(
                    "/api/group-buy/co-creation-sessions",
                    {
                        "store_id": self.store["id"],
                        "offer_id": self.offer["id"],
                        "expected_offer_version": 1,
                        "request_id": "director_e2e_session_001",
                        "initial_message": "我没想法，帮我先写一版",
                    },
                )
                draft = copy.deepcopy(created["current_revision"]["draft"])
                draft.pop("total_duration", None)
                draft["target_duration"] = 30
                for row, (start, end) in zip(
                    draft["dialogue_segments"],
                    ((0, 8), (10, 18), (20, 28)),
                    strict=True,
                ):
                    row["start"], row["end"] = start, end
                for row, (start, end) in zip(
                    draft["visual_beats"],
                    ((0, 6), (6, 15), (15, 23), (23, 30)),
                    strict=True,
                ):
                    row["start"], row["end"] = start, end
                saved = self.handler.api_put(
                    (
                        "/api/group-buy/co-creation-sessions/"
                        f"{created['session']['id']}/draft"
                    ),
                    {
                        "request_id": "director_e2e_save_30s_001",
                        "base_revision": created["current_revision"]["revision"],
                        "session_version": created["session"]["session_version"],
                        "draft": draft,
                    },
                )
                revision = saved["current_revision"]
                script_confirmed = self.handler.api_post(
                    (
                        "/api/group-buy/co-creation-sessions/"
                        f"{created['session']['id']}/confirm-script"
                    ),
                    {
                        "request_id": "director_e2e_script_001",
                        "revision": revision["revision"],
                        "draft_hash": revision["draft_hash"],
                        "session_version": saved["session"][
                            "session_version"
                        ],
                    },
                )
                director = script_confirmed["director_plan"]
                execution = script_confirmed["execution_plan"]
                expected_scene_ids = [
                    self.scene["id"],
                    None,
                    self.scene["id"],
                ]
                production_quote = self.handler.api_post(
                    (
                        "/api/group-buy/co-creation-sessions/"
                        f"{created['session']['id']}/production/quote"
                    ),
                    {
                        "request_id": "director_e2e_quote_001",
                        "plan_id": director["id"],
                        "expected_version": director["version"],
                        "expected_plan_hash": execution["plan_hash"],
                        "material_selection": {
                            "person_asset_id": self.person["id"],
                            "voice_asset_id": self.voice["id"],
                            "bindings": [{
                                "requirement_id": "store_scene",
                                "asset_id": self.scene["id"],
                            }],
                            "segment_scene_assignments": [
                                {
                                    "segment_index": index,
                                    "use_scene_reference": (
                                        scene_asset_id is not None
                                    ),
                                    "scene_asset_id": scene_asset_id,
                                }
                                for index, scene_asset_id in enumerate(
                                    expected_scene_ids, 1
                                )
                            ],
                        },
                    },
                )
                self.handler.api_post(
                    (
                        "/api/group-buy/co-creation-sessions/"
                        f"{created['session']['id']}"
                        "/director-plan/confirm"
                    ),
                    {
                        "request_id": "director_e2e_confirm_001",
                        "plan_id": director["id"],
                        "expected_version": director["version"],
                        "expected_plan_hash": execution["plan_hash"],
                        "max_video_coin_cost": execution[
                            "estimated_coin_cost"
                        ],
                        "quote_hash": production_quote["quote"][
                            "quote_hash"
                        ],
                    },
                )

                run = server.DB["creation_runs"][0]
                server.process_creation_run(run["id"])
                self.assertEqual(run["status"], "submitted")
                self.assertEqual(
                    [
                        requirement["requirement_id"]
                        for requirement in run["asset_plan_snapshot"][
                            "requirements"
                        ]
                    ],
                    ["brand_person", "store_scene"],
                )
                self.assertEqual(len(server.DB["video_plans"]), 1)
                self.assertEqual(len(server.DB["jobs"]), 1)

                plan = server.DB["video_plans"][0]
                job = server.DB["jobs"][0]
                segment_count = int(execution["segment_count"])
                self.assertEqual(segment_count, 3)
                self.assertEqual(len(plan["shots"]), segment_count)
                self.assertEqual(len(job["shot_jobs"]), segment_count)
                self.assertEqual(
                    set(plan["scene_asset_ids"]),
                    {self.scene["id"]},
                )
                self.assertEqual(
                    [
                        next(
                            (
                                asset_id
                                for asset_id in shot["reference_assets"]
                                if asset_id in {
                                    self.scene["id"], self.second_scene["id"],
                                }
                            ),
                            None,
                        )
                        for shot in plan["shots"]
                    ],
                    expected_scene_ids,
                )
                self.assertEqual(
                    [
                        self.person["id"] in shot["reference_assets"]
                        for shot in plan["shots"]
                    ],
                    [True, True, True],
                )
                self.assertNotIn(
                    "scene", plan["shots"][1]["reference_roles"]
                )
                self.assertEqual(
                    plan["shots"][1]["scene_strategy"], "none"
                )
                self.assertEqual(
                    plan["shots"][1]["source_policy"], "generated_world"
                )
                self.assertNotIn(
                    "真实门店场景",
                    plan["shots"][1]["prompt"],
                )
                self.assertNotIn(
                    "场景证据硬约束",
                    plan["shots"][1]["prompt"],
                )
                self.assertEqual(
                    [
                        next(
                            (
                                asset_id
                                for asset_id in shot["reference_assets"]
                                if asset_id in {
                                    self.scene["id"], self.second_scene["id"],
                                }
                            ),
                            None,
                        )
                        for shot in job["shot_jobs"]
                    ],
                    expected_scene_ids,
                )
                self.assertEqual(
                    [
                        row["scene_asset_id"]
                        for row in run["group_buy_material_snapshot"][
                            "segment_scene_assignments"
                        ]
                    ],
                    expected_scene_ids,
                )
                self.assertEqual(
                    [shot["duration"] for shot in plan["shots"]],
                    [
                        segment["duration_seconds"]
                        for segment in execution["segments"]
                    ],
                )
                seedance_payloads = []

                def seedance_request(_url, payload=None, **_kwargs):
                    if payload is not None:
                        seedance_payloads.append(payload)
                        return {"id": "none-scene-provider-task"}
                    return {
                        "status": "succeeded",
                        "content": {"video_url": "https://video.test/2.mp4"},
                    }

                seedance = server.SeedanceVideoProvider({
                    "provider": "seedance",
                    "model": "test-model",
                    "max_reference_images": 3,
                })
                with (
                    patch.object(
                        seedance,
                        "_json_request",
                        side_effect=seedance_request,
                    ),
                    patch.object(
                        seedance,
                        "_asset_reference",
                        side_effect=lambda asset: (
                            f"https://asset.test/{asset['id']}.png"
                        ),
                    ),
                    patch.object(
                        seedance,
                        "_reference_audio",
                        return_value={
                            "record_id": self.voice["id"],
                            "asset_type": "voice_asset",
                            "role_id": "staff",
                            "role_label": "店长",
                            "signed_url": "https://audio.test/voice.mp3",
                        },
                    ),
                    patch.object(
                        seedance,
                        "_mark_reference_audio_submitted",
                        return_value=None,
                    ),
                    patch.object(
                        seedance,
                        "_download",
                        side_effect=lambda _url, target: target.write_bytes(
                            b"fake-video" * 256
                        ),
                    ),
                ):
                    seedance.generate_shot(
                        job, copy.deepcopy(job["shot_jobs"][1])
                    )
                provider_content = seedance_payloads[0]["content"]
                image_urls = [
                    item["image_url"]["url"]
                    for item in provider_content
                    if item.get("type") == "image_url"
                ]
                self.assertEqual(
                    image_urls,
                    [f"https://asset.test/{self.person['id']}.png"],
                )
                self.assertEqual(
                    [
                        item["audio_url"]["url"]
                        for item in provider_content
                        if item.get("type") == "audio_url"
                    ],
                    ["https://audio.test/voice.mp3"],
                )
                for shot_index, (shot, segment) in enumerate(zip(
                    plan["shots"], execution["segments"], strict=True,
                )):
                    self.assertEqual(
                        shot["prompt_compiler"],
                        "group-buy-director-seedance-2.0",
                    )
                    if shot_index == 1:
                        self.assertNotIn("素材绑定：", shot["prompt"])
                    else:
                        self.assertIn("素材绑定：", shot["prompt"])
                    self.assertEqual(
                        shot["prompt"].count(segment["dialogue"]), 1,
                    )
                    self.assertNotIn("--duration", shot["prompt"])

                # Replay the coordinator before work starts: it must reuse the
                # same plan/job and cannot charge a second time.
                server.process_creation_run(run["id"])
                self.assertEqual(len(server.DB["video_plans"]), 1)
                self.assertEqual(len(server.DB["jobs"]), 1)

                # Every provider segment succeeds, then local composition is
                # interrupted.  The retry must only compose again.
                server.process_job(job["id"])
                self.assertEqual(job["status"], "failed")
                self.assertEqual(job["failure_stage"], "composing")
                self.assertEqual(
                    [
                        next(
                            (
                                asset_id
                                for asset_id in call["reference_assets"]
                                if asset_id in {
                                    self.scene["id"], self.second_scene["id"],
                                }
                            ),
                            None,
                        )
                        for call in provider.calls
                    ],
                    expected_scene_ids,
                )
                self.assertEqual(
                    run["group_buy_material_snapshot"]["voice_asset_id"],
                    self.voice["id"],
                )
                self.assertEqual(
                    [shot["status"] for shot in job["shot_jobs"]],
                    ["success", "success", "success"],
                )
                server.sync_creation_run_with_job(run)
                self.assertEqual(run["status"], "failed")

                self.handler.api_post(
                    f"/api/creation-runs/{run['id']}/retry",
                    {},
                )
                server.process_job(job["id"])
                public_run = self.handler.api_get(
                    f"/api/creation-runs/{run['id']}",
                    {},
                )

                self.assertEqual(public_run["status"], "success")
                self.assertEqual(job["status"], "success")
                self.assertEqual(job["compose_metadata"]["source_count"], 3)
                self.assertEqual(len(composer.calls), 2)
                self.assertEqual(
                    Counter(call["order"] for call in provider.calls),
                    Counter({1: 1, 2: 1, 3: 1}),
                )
                self.assertEqual(
                    [call["duration"] for call in provider.calls],
                    [10, 10, 10],
                )
                self.assertEqual(
                    [
                        next(
                            (
                                asset_id
                                for asset_id in call["reference_assets"]
                                if asset_id in {
                                    self.scene["id"], self.second_scene["id"],
                                }
                            ),
                            None,
                        )
                        for call in provider.calls
                    ],
                    expected_scene_ids,
                )
                self.assertEqual(
                    [shot["retry_count"] for shot in job["shot_jobs"]],
                    [0, 0, 0],
                )

                charges = [
                    row for row in server.DB["coin_transactions"]
                    if row.get("related_type") == "video_job"
                    and row.get("related_id") == job["id"]
                ]
                self.assertEqual(len(charges), 1)
                self.assertFalse(job.get("coin_refunded"))
                self.assertEqual(
                    self.user["coin_balance"],
                    balance_before - int(job["coin_cost"]),
                )

                self.assertEqual(run["video_plan_id"], plan["id"])
                self.assertEqual(run["job_id"], job["id"])
                self.assertEqual(plan["creation_run_id"], run["id"])
                self.assertEqual(plan["job_id"], job["id"])
                self.assertEqual(job["creation_run_id"], run["id"])
                self.assertEqual(job["plan_id"], plan["id"])
                result_file = temp_root / job["result_video_url"].lstrip("/")
                self.assertTrue(result_file.is_file())
                self.assertGreater(result_file.stat().st_size, 1024)

                works = self.handler.api_get("/api/video-jobs", {})
                linked_work = next(
                    item for item in works["items"]
                    if item["id"] == job["id"]
                )
                self.assertEqual(linked_work["status"], "success")
                self.assertEqual(linked_work["creation_run_id"], run["id"])
                self.assertEqual(
                    linked_work["result_video_url"],
                    job["result_video_url"],
                )


if __name__ == "__main__":
    unittest.main()
