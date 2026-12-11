import base64
import unittest

from services.voice_asset_service import VoiceAssetError, VoiceAssetService


def wav_data_url(payload=b"\x00" * 24):
    raw = b"RIFF" + (b"\x00" * 4) + b"WAVE" + payload
    return "data:audio/wav;base64," + base64.b64encode(raw).decode()


class FakePrivateStorage:
    provider = "tos"

    def __init__(self):
        self.uploads = []
        self.deleted = []
        self.error = None

    def upload_bytes(self, raw, object_key, content_type):
        if self.error:
            raise self.error
        self.uploads.append((bytes(raw), object_key, content_type))
        return {
            "key": object_key,
            "size": len(raw),
            "content_type": content_type,
            "etag": "voice-etag",
        }

    def delete_object(self, object_key):
        self.deleted.append(object_key)
        return True


class VoiceAssetServiceTests(unittest.TestCase):
    def setUp(self):
        self.db = {
            "stores": [
                {"id": 11, "user_id": 2, "name": "一店"},
                {"id": 12, "user_id": 2, "name": "二店"},
                {"id": 21, "user_id": 3, "name": "他人门店"},
            ]
        }
        self.storage = FakePrivateStorage()
        self.service = VoiceAssetService(
            self.db,
            storage=self.storage,
            clock=lambda: "2026-08-11T10:00:00+08:00",
            object_key_builder=(
                lambda store_id, kind, extension:
                f"voice-library/store-{store_id}/{kind}/fixed.{extension}"
            ),
        )

    def upload(self, *, store_id=11, name="店长声音"):
        return self.service.upload_voice_asset(
            user_id=2,
            store_id=store_id,
            name=name,
            audio_data=wav_data_url(),
            consent_confirmed=True,
        )

    def test_upload_validates_and_records_private_storage_metadata(self):
        result = self.upload()

        self.assertEqual(result["user_id"], 2)
        self.assertEqual(result["store_id"], 11)
        self.assertEqual(result["purpose"], "voice_style")
        self.assertTrue(result["consent_confirmed"])
        self.assertEqual(result["storage_provider"], "tos")
        self.assertEqual(result["storage_status"], "ready")
        self.assertIn("/voice/", result["storage_key"])
        self.assertEqual(self.storage.uploads[0][2], "audio/wav")
        self.assertEqual(self.db["voice_assets"][0]["id"], result["id"])

    def test_upload_requires_explicit_consent_before_storage_is_called(self):
        with self.assertRaisesRegex(VoiceAssetError, "授权"):
            self.service.upload_voice_asset(
                user_id=2,
                store_id=11,
                name="未授权声音",
                audio_data=wav_data_url(),
                consent_confirmed=False,
            )
        self.assertEqual(self.storage.uploads, [])
        self.assertEqual(self.db["voice_assets"], [])

    def test_upload_reuses_audio_format_validation(self):
        invalid = "data:audio/wav;base64," + base64.b64encode(
            b"not-a-wave-file"
        ).decode()
        with self.assertRaisesRegex(VoiceAssetError, "格式与文件内容不一致"):
            self.service.upload_voice_asset(
                user_id=2,
                store_id=11,
                name="损坏文件",
                audio_data=invalid,
                consent_confirmed=True,
            )
        self.assertEqual(self.storage.uploads, [])

    def test_store_ownership_is_enforced_for_every_operation(self):
        with self.assertRaisesRegex(VoiceAssetError, "不属于当前用户"):
            self.service.upload_voice_asset(
                user_id=2,
                store_id=21,
                name="越权声音",
                audio_data=wav_data_url(),
                consent_confirmed=True,
            )

        record = self.upload(store_id=11)
        with self.assertRaisesRegex(VoiceAssetError, "不存在或已删除"):
            self.service.select_voice_asset(
                user_id=2,
                store_id=12,
                voice_asset_id=record["id"],
            )

    def test_list_rename_select_and_soft_delete_are_store_scoped(self):
        first = self.upload(store_id=11, name="旧名称")
        self.upload(store_id=12, name="二店声音")

        listed = self.service.list_voice_assets(user_id=2, store_id=11)
        self.assertEqual([item["id"] for item in listed], [first["id"]])

        renamed = self.service.rename_voice_asset(
            user_id=2,
            store_id=11,
            voice_asset_id=first["id"],
            name="店长默认声音",
        )
        self.assertEqual(renamed["name"], "店长默认声音")
        selected = self.service.select_voice_asset(
            user_id=2,
            store_id=11,
            voice_asset_id=first["id"],
        )
        self.assertEqual(selected["storage_key"], first["storage_key"])

        deleted = self.service.soft_delete_voice_asset(
            user_id=2,
            store_id=11,
            voice_asset_id=first["id"],
        )
        self.assertEqual(deleted["status"], "deleted")
        self.assertEqual(self.storage.deleted, [])
        self.assertEqual(
            self.service.list_voice_assets(user_id=2, store_id=11), []
        )
        history = self.service.list_voice_assets(
            user_id=2,
            store_id=11,
            include_deleted=True,
        )
        self.assertEqual(history[0]["id"], first["id"])
        with self.assertRaisesRegex(VoiceAssetError, "已删除"):
            self.service.select_voice_asset(
                user_id=2,
                store_id=11,
                voice_asset_id=first["id"],
            )

    def test_storage_failure_does_not_create_a_library_record(self):
        self.storage.error = RuntimeError("cloud unavailable")
        with self.assertRaisesRegex(VoiceAssetError, "声音上传失败"):
            self.upload()
        self.assertEqual(self.db["voice_assets"], [])


if __name__ == "__main__":
    unittest.main()
