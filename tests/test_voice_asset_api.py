import base64
import unittest
from unittest.mock import patch

from tests._server_test_runtime import reset_server_state, server


def wav_data_url(payload=b"\x00" * 24):
    raw = b"RIFF" + (b"\x00" * 4) + b"WAVE" + payload
    return "data:audio/wav;base64," + base64.b64encode(raw).decode()


class FakeVoiceStorage:
    provider = "tos"

    def __init__(self):
        self.uploaded = []
        self.deleted = []

    def upload_bytes(self, raw, object_key, content_type):
        self.uploaded.append((object_key, bytes(raw), content_type))
        return {
            "key": object_key,
            "size": len(raw),
            "content_type": content_type,
            "etag": "voice-etag",
        }

    def delete_object(self, object_key):
        self.deleted.append(object_key)
        return True

    def sign_get_url(self, object_key, *, expires=None):
        return f"https://private.example.test/{object_key}?expires={expires}"


class VoiceAssetApiTests(unittest.TestCase):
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
        self.handler = server._InternalWorkflowHandler(self.user)
        self.storage = FakeVoiceStorage()

    def upload(self, name="店长参考声音"):
        with (
            patch.object(server, "create_voice_asset_storage", return_value=self.storage),
            patch.object(server, "save_db", lambda db: None),
        ):
            return self.handler.api_post("/api/voice-assets", {
                "store_id": self.store["id"],
                "name": name,
                "audio_data": wav_data_url(),
                "consent_confirmed": True,
            })

    def test_upload_list_and_play_hide_private_storage_key(self):
        created = self.upload()
        self.assertEqual(created["name"], "店长参考声音")
        self.assertNotIn("storage_key", created)
        self.assertEqual(len(server.DB["voice_assets"]), 1)

        listed = self.handler.api_get(
            "/api/voice-assets",
            {"store_id": [str(self.store["id"])]},
        )
        self.assertEqual(listed["items"][0]["id"], created["id"])
        self.assertNotIn("storage_key", listed["items"][0])

        with patch.object(
            server,
            "create_voice_asset_storage",
            return_value=self.storage,
        ):
            playback = self.handler.api_get(
                f"/api/voice-assets/{created['id']}/play",
                {},
            )
        self.assertTrue(playback["url"].startswith("https://"))
        self.assertEqual(playback["expires_in"], 900)

    def test_play_can_target_an_owned_non_active_session_store(self):
        session_store = {
            "id": server.next_id(server.DB["stores"]),
            "user_id": self.user["id"],
            "name": "旧会话门店",
            "status": "active",
            "created_at": server.now(),
            "updated_at": server.now(),
        }
        server.DB["stores"].append(session_store)
        with (
            patch.object(
                server, "create_voice_asset_storage",
                return_value=self.storage,
            ),
            patch.object(server, "save_db", lambda db: None),
        ):
            created = self.handler.api_post("/api/voice-assets", {
                "store_id": session_store["id"],
                "name": "旧会话声音",
                "audio_data": wav_data_url(),
                "consent_confirmed": True,
            })

        with patch.object(
            server, "create_voice_asset_storage", return_value=self.storage,
        ):
            playback = self.handler.api_get(
                f"/api/voice-assets/{created['id']}/play",
                {"store_id": [str(session_store["id"])]},
            )
        self.assertTrue(playback["url"].startswith("https://"))

        foreign_store = {
            "id": server.next_id(server.DB["stores"]),
            "user_id": 999,
            "name": "其他商家的门店",
        }
        server.DB["stores"].append(foreign_store)
        with (
            patch.object(
                server, "create_voice_asset_storage",
                return_value=self.storage,
            ),
            self.assertRaises(server.CreationRunStageError) as raised,
        ):
            self.handler.api_get(
                f"/api/voice-assets/{created['id']}/play",
                {"store_id": [str(foreign_store["id"])]},
            )
        self.assertEqual(raised.exception.status, 404)

    def test_upload_requires_explicit_consent_and_active_store_ownership(self):
        with (
            patch.object(server, "create_voice_asset_storage", return_value=self.storage),
            patch.object(server, "save_db", lambda db: None),
            self.assertRaises(server.CreationRunStageError) as raised,
        ):
            self.handler.api_post("/api/voice-assets", {
                "store_id": self.store["id"],
                "name": "未授权声音",
                "audio_data": wav_data_url(),
                "consent_confirmed": False,
            })
        self.assertIn("授权", str(raised.exception))
        self.assertEqual(self.storage.uploaded, [])

        other = {
            "id": 999,
            "user_id": 999,
            "name": "其他商家的门店",
        }
        server.DB["stores"].append(other)
        with (
            patch.object(server, "create_voice_asset_storage", return_value=self.storage),
            patch.object(server, "save_db", lambda db: None),
            self.assertRaises(server.CreationRunStageError) as raised,
        ):
            self.handler.api_post("/api/voice-assets", {
                "store_id": other["id"],
                "name": "越权声音",
                "audio_data": wav_data_url(),
                "consent_confirmed": True,
            })
        self.assertIn("不属于当前用户", str(raised.exception))

    def test_duplicate_upload_reuses_existing_record_and_cleans_new_object(self):
        first = self.upload()
        second = self.upload(name="同一段声音的新名字")

        self.assertEqual(second["id"], first["id"])
        self.assertTrue(second["reused_existing"])
        self.assertEqual(len(server.DB["voice_assets"]), 1)
        self.assertEqual(len(self.storage.deleted), 1)

    def test_rename_and_soft_delete_are_scoped_to_active_store(self):
        created = self.upload()
        with patch.object(server, "save_db", lambda db: None):
            renamed = self.handler.api_put(
                f"/api/voice-assets/{created['id']}",
                {"name": "新的声音名称"},
            )
            self.handler.path = f"/api/voice-assets/{created['id']}"
            deleted = self.handler.do_DELETE()
        self.assertEqual(renamed["name"], "新的声音名称")
        self.assertTrue(deleted["ok"])
        self.assertEqual(deleted["voice_asset"]["status"], "deleted")
        self.assertEqual(
            self.handler.api_get(
                "/api/voice-assets",
                {"store_id": [str(self.store["id"])]},
            )["items"],
            [],
        )
        self.assertNotIn("storage_key", renamed)


if __name__ == "__main__":
    unittest.main()
