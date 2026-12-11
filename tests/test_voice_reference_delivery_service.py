from pathlib import Path
import tempfile
import unittest

from services.voice_reference_delivery_service import (
    VoiceReferenceDeliveryError,
    deliver_voice_asset,
    deliver_voice_reference,
    selected_voice_reference,
)


class FakeStorage:
    def __init__(self):
        self.uploads = []

    def upload_bytes(self, raw, object_key, content_type):
        self.uploads.append((raw, object_key, content_type))
        return {
            "key": object_key,
            "size": len(raw),
            "content_type": content_type,
            "etag": "voice-etag",
        }

    def head_object(self, object_key):
        return {
            "key": object_key,
            "size": 8,
            "content_type": "audio/mpeg",
            "etag": "voice-etag",
        }

    def sign_get_url(self, object_key):
        return f"https://audio.example.test/{Path(object_key).name}?signature=secret"


class VoiceReferenceDeliveryTests(unittest.TestCase):
    def test_selects_first_bound_role_voice(self):
        selected = selected_voice_reference({"roles": [
            {"role_id": "staff", "role_label": "店长", "voice_reference": {"id": 9}},
            {"role_id": "customer", "voice_reference": {"id": 10}},
        ]})
        self.assertEqual(selected["record_id"], 9)
        self.assertEqual(selected["role_id"], "staff")

    def test_uploads_private_audio_and_returns_only_ephemeral_url(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            audio_dir = root / "data" / "script-reference-audio"
            audio_dir.mkdir(parents=True)
            source = audio_dir / "voice.mp3"
            source.write_bytes(b"ID3voice")
            record = {
                "id": 9,
                "store_id": 2,
                "status": "normal",
                "purpose": "voice_style",
                "consent_confirmed": True,
                "file_path": "data/script-reference-audio/voice.mp3",
                "extension": "mp3",
                "mime_type": "audio/mpeg",
                "fingerprint": "a" * 64,
            }
            storage = FakeStorage()
            result = deliver_voice_reference(
                record, project_root=root, storage=storage,
            )
        self.assertEqual(result["record_id"], 9)
        self.assertEqual(len(storage.uploads), 1)
        self.assertIn("/voice/", result["object_key"])
        self.assertTrue(result["signed_url"].startswith("https://"))

    def test_rejects_paths_outside_controlled_audio_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            outside = root / "outside.mp3"
            outside.write_bytes(b"ID3voice")
            with self.assertRaisesRegex(
                VoiceReferenceDeliveryError, "位置无效"
            ):
                deliver_voice_reference({
                    "id": 9,
                    "store_id": 2,
                    "status": "normal",
                    "purpose": "voice_style",
                    "consent_confirmed": True,
                    "file_path": "outside.mp3",
                    "extension": "mp3",
                    "mime_type": "audio/mpeg",
                }, project_root=root, storage=FakeStorage())

    def test_rejects_legacy_audio_without_consent(self):
        with self.assertRaisesRegex(
            VoiceReferenceDeliveryError, "缺少有效授权"
        ):
            deliver_voice_reference({
                "id": 9,
                "store_id": 2,
                "status": "normal",
                "purpose": "voice_style",
            }, project_root=Path("."), storage=FakeStorage())

    def test_reusable_voice_asset_is_signed_without_reupload(self):
        storage = FakeStorage()
        result = deliver_voice_asset({
            "id": 15,
            "store_id": 2,
            "status": "active",
            "purpose": "voice_style",
            "consent_confirmed": True,
            "storage_status": "ready",
            "storage_key": "trial-assets/store-2/voice/reusable.mp3",
            "mime_type": "audio/mpeg",
            "size_bytes": 8,
        }, storage=storage)
        self.assertEqual(result["asset_type"], "voice_asset")
        self.assertEqual(result["record_id"], 15)
        self.assertEqual(storage.uploads, [])
        self.assertTrue(result["signed_url"].startswith("https://"))

    def test_selected_reusable_voice_keeps_its_asset_type(self):
        selected = selected_voice_reference({"roles": [{
            "role_id": "staff",
            "voice_reference": {"id": 15, "asset_type": "voice_asset"},
        }]})
        self.assertEqual(selected["record_id"], 15)
        self.assertEqual(selected["asset_type"], "voice_asset")


if __name__ == "__main__":
    unittest.main()
