import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests._server_test_runtime import reset_server_state, server


def wav_audio(name="voice.wav"):
    raw = b"RIFF" + (b"\x00" * 4) + b"WAVE" + (b"\x00" * 24)
    return {
        "name": name,
        "mime_type": "audio/wav",
        "size_bytes": len(raw),
        "data_url": (
            "data:audio/wav;base64,"
            + base64.b64encode(raw).decode()
        ),
        "consent_confirmed": True,
    }


class CreationRoleReferenceTests(unittest.TestCase):
    def setUp(self):
        reset_server_state()
        self.user = next(
            item for item in server.DB["users"]
            if item["account"] == "meili001"
        )
        self.store = server.DB["stores"][0]
        self.staff = {
            "id": 9601,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "kind": "person",
            "name": "店长",
            "status": "normal",
        }
        self.customer = {
            "id": 9602,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "kind": "person",
            "name": "顾客",
            "status": "normal",
        }
        server.DB["assets"].extend([self.staff, self.customer])
        self.script = {
            "script_json": {
                "dialogue_segments": [
                    {
                        "segment_id": "staff_line",
                        "speaker_role": "店员",
                        "visibility": "on_screen",
                        "exact_text": "这里为你介绍一下。",
                    },
                    {
                        "segment_id": "customer_line",
                        "speaker_role": "顾客",
                        "visibility": "on_screen",
                        "exact_text": "好的。",
                    },
                ],
                "visual_beats": [
                    {
                        "beat_id": "staff_beat",
                        "dialogue_segment_ids": ["staff_line"],
                    },
                    {
                        "beat_id": "customer_beat",
                        "dialogue_segment_ids": ["customer_line"],
                    },
                ],
                "asset_requirements": {
                    "requirements": [
                        {
                            "requirement_id": "reference_person",
                            "label": "出镜店员",
                            "allowed_asset_kinds": ["person"],
                            "count": 1,
                            "required": True,
                        }
                    ]
                },
            }
        }

    def test_second_visible_speaker_gets_optional_person_slot(self):
        plan = server._creation_asset_plan_for_selection({
            "script_json": self.script["script_json"],
            "asset_plan": {"generation_mode": "single_task"},
        })
        customer = next(
            item for item in plan["requirements"]
            if item["requirement_id"] == "reference_character_2"
        )
        self.assertFalse(customer["required"])
        self.assertEqual(customer["allowed_asset_kinds"], ["person"])
        self.assertEqual(customer["used_by_visual_beats"], ["customer_beat"])

    def test_audio_record_is_saved_under_its_role_without_raw_data(self):
        run = {
            "id": 9603,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "selected_script_snapshot": self.script,
        }
        bindings = {
            "bindings": [
                {"kind": "person", "asset_id": self.staff["id"]},
                {"kind": "person", "asset_id": self.customer["id"]},
            ]
        }
        prepared = server._prepare_creation_role_references(
            run,
            {
                "roles": [
                    {
                        "role_id": "staff",
                        "person_asset_id": self.staff["id"],
                        "voice_reference": wav_audio("staff.wav"),
                    },
                    {
                        "role_id": "customer",
                        "person_asset_id": self.customer["id"],
                    },
                ]
            },
            bindings,
        )
        with tempfile.TemporaryDirectory() as directory, patch.object(
            server, "SCRIPT_REFERENCE_AUDIO", Path(directory)
        ):
            with server.LOCK:
                snapshot, records, targets = (
                    server._materialize_creation_role_references(
                        run, self.user, prepared
                    )
                )
            try:
                staff, customer = snapshot["roles"]
                self.assertEqual(staff["role_id"], "staff")
                self.assertEqual(
                    staff["voice_reference"]["model_delivery"],
                    "pending_seedance_reference_audio",
                )
                self.assertNotIn("data_url", staff["voice_reference"])
                self.assertIsNone(customer["voice_reference"])
                self.assertEqual(records[0]["role_id"], "staff")
                self.assertTrue(targets[0].is_file())
            finally:
                for record in records:
                    server.DB["script_reference_audio"].remove(record)

    def test_seedance_submits_bound_voice_in_the_same_video_task(self):
        record = {
            "id": 9604,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "status": "normal",
            "purpose": "voice_style",
            "consent_confirmed": True,
            "model_delivery": "pending_seedance_reference_audio",
        }
        server.DB["script_reference_audio"].append(record)
        snapshot = {"version": 1, "roles": [{
            "role_id": "staff",
            "role_label": "店长",
            "voice_mode": "reference",
            "voice_reference": {"id": record["id"]},
        }]}
        job = {
            "id": 9605,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "presenter_mode": "none",
            "asset_plan": {"version": 1},
            "plan_json": {"role_references_snapshot": snapshot},
        }
        shot = {
            "order": 1,
            "duration": 15,
            "prompt": "按锁定台词生成完整视频。",
            "prompt_compiler": "seedance-2.0",
            "dialogue": "这是最终锁定台词。",
            "reference_assets": [],
            "reference_roles": [],
            "person_strategy": "no_people",
            "product_requirement": "unused",
        }
        submitted = []

        def fake_request(_url, payload=None, timeout=90):
            if payload is not None:
                submitted.append(payload)
                return {"id": "seedance-task-with-voice"}
            return {
                "status": "succeeded",
                "content": {"video_url": "https://video.example.test/result.mp4"},
            }

        provider = server.SeedanceVideoProvider({"model": "seedance-test"})
        with patch.object(
            server,
            "deliver_voice_reference",
            return_value={
                "record_id": record["id"],
                "object_key": "trial-assets/store-1/voice/test.mp3",
                "signed_url": "https://audio.example.test/test.mp3?signature=secret",
                "content_type": "audio/mpeg",
                "size": 100,
            },
        ), patch.object(
            provider, "_json_request", side_effect=fake_request,
        ), patch.object(provider, "_download"):
            result = provider.generate_shot(job, shot)

        audio_items = [
            item for item in submitted[0]["content"]
            if item.get("type") == "audio_url"
        ]
        self.assertEqual(len(audio_items), 1)
        self.assertEqual(audio_items[0]["role"], "reference_audio")
        self.assertIn(
            "忽略参考音频中的原台词内容",
            submitted[0]["content"][0]["text"],
        )
        self.assertEqual(
            result["reference_audio_delivery"]["mode"],
            "seedance_reference_audio",
        )
        self.assertEqual(record["model_delivery"], "seedance_reference_audio")

    def test_seedance_poll_tls_eof_keeps_existing_task_and_continues(self):
        job = {
            "id": 9606,
            "user_id": self.user["id"],
            "store_id": self.store["id"],
            "presenter_mode": "none",
            "asset_plan": {"version": 1},
            "plan_json": {},
        }
        shot = {
            "order": 1,
            "duration": 15,
            "provider_job_id": "existing-provider-task",
            "prompt": "生成一次完整视频。",
            "prompt_compiler": "seedance-2.0",
            "dialogue": "锁定台词。",
            "reference_assets": [],
            "reference_roles": [],
            "person_strategy": "no_people",
            "product_requirement": "unused",
        }
        submitted = []
        polls = 0

        def fake_request(_url, payload=None, timeout=90):
            nonlocal polls
            if payload is not None:
                submitted.append(payload)
                return {"id": "existing-provider-task"}
            polls += 1
            if polls == 1:
                raise server.SeedanceTransientConnectionError(
                    "无法连接 Seedance 接口：SSL EOF"
                )
            return {
                "status": "succeeded",
                "content": {"video_url": "https://video.example.test/result.mp4"},
            }

        provider = server.SeedanceVideoProvider({"model": "seedance-test"})
        with patch.object(
            provider, "_json_request", side_effect=fake_request,
        ), patch.object(provider, "_download"), patch.object(
            server.time, "sleep"
        ) as sleep:
            result = provider.generate_shot(job, shot)

        self.assertEqual(len(submitted), 0)
        self.assertEqual(polls, 2)
        self.assertEqual(result["provider_job_id"], "existing-provider-task")
        self.assertEqual(shot["provider_task_status"], "network_retry")
        sleep.assert_called_once_with(provider.poll_seconds)


if __name__ == "__main__":
    unittest.main()
