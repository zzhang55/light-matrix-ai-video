import importlib
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from services.tos_storage import (
    TOSConfig,
    TOSStorage,
    TOSStorageError,
    build_object_key,
    health_check,
    is_configured,
    sdk_is_available,
    sanitize_error,
)


CONFIG = {
    "TOS_ENDPOINT": "tos-cn-beijing.volces.com",
    "TOS_REGION": "cn-beijing",
    "TOS_BUCKET": "light-matrix-private",
    "TOS_ACCESS_KEY": "test-access-key",
    "TOS_SECRET_KEY": "test-secret-key",
    "TOS_OBJECT_PREFIX": "trial-assets",
    "TOS_SIGNED_URL_TTL_SECONDS": "86400",
}


class FakeTOSClient:
    def __init__(self, *, content_length=8, content_type="image/png", etag="etag-1"):
        self.content_length = content_length
        self.content_type = content_type
        self.etag = etag
        self.calls = []
        self.fail = {}

    def _record(self, name, kwargs):
        self.calls.append((name, kwargs))
        if name in self.fail:
            raise self.fail[name]

    def put_object(self, **kwargs):
        self._record("put_object", kwargs)
        return SimpleNamespace(etag=self.etag)

    def head_object(self, **kwargs):
        self._record("head_object", kwargs)
        return SimpleNamespace(
            content_length=self.content_length,
            content_type=self.content_type,
            etag=self.etag,
        )

    def pre_signed_url(self, **kwargs):
        self._record("pre_signed_url", kwargs)
        return SimpleNamespace(
            signed_url="https://light-matrix-private.tos-cn-beijing.volces.com/object.png?X-Tos-Signature=secret"
        )

    def delete_object(self, **kwargs):
        self._record("delete_object", kwargs)
        return SimpleNamespace(status_code=204)

    def head_bucket(self, **kwargs):
        self._record("head_bucket", kwargs)
        return SimpleNamespace(status_code=200)


class TOSStorageTests(unittest.TestCase):
    def storage(self, fake):
        return TOSStorage(
            config=TOSConfig.from_env(CONFIG),
            client_factory=lambda _config: fake,
            http_method_get="GET",
        )

    def test_configuration_check_is_local_and_requires_every_secret(self):
        with patch.object(importlib, "import_module", side_effect=AssertionError("SDK must stay lazy")):
            self.assertTrue(is_configured(CONFIG))
            self.assertFalse(is_configured({**CONFIG, "TOS_SECRET_KEY": ""}))
            self.assertFalse(is_configured({**CONFIG, "TOS_SIGNED_URL_TTL_SECONDS": "invalid"}))

        config = TOSConfig.from_env(CONFIG)
        self.assertNotIn("test-secret-key", repr(config))
        self.assertNotIn("test-access-key", repr(config))

    def test_sdk_availability_uses_the_active_python_interpreter(self):
        with patch(
            "services.tos_storage.importlib.import_module",
            side_effect=ImportError("missing"),
        ) as imported:
            self.assertFalse(sdk_is_available())
        imported.assert_called_once_with("tos")

    def test_build_object_key_is_scoped_and_rejects_unsafe_values(self):
        key = build_object_key(7, "scene", ".jpeg", prefix="trial-assets", token="deadbeef")
        self.assertEqual(key, "trial-assets/store-7/scene/deadbeef.jpg")

        with self.assertRaises(TOSStorageError):
            build_object_key(7, "person", "png", token="deadbeef")
        with self.assertRaises(TOSStorageError):
            build_object_key(7, "scene", "png", prefix="../private", token="deadbeef")

        voice_key = build_object_key(
            7, "voice", "mp3", prefix="trial-assets", token="feedbeef"
        )
        self.assertEqual(
            voice_key, "trial-assets/store-7/voice/feedbeef.mp3"
        )

    def test_upload_uses_content_type_and_validates_head_metadata(self):
        raw = b"12345678"
        fake = FakeTOSClient(content_length=len(raw), content_type="image/png", etag='"etag-1"')
        result = self.storage(fake).upload_bytes(
            raw,
            "trial-assets/store-1/scene/deadbeef.png",
            "image/png",
        )

        self.assertEqual(result, {
            "key": "trial-assets/store-1/scene/deadbeef.png",
            "size": len(raw),
            "content_type": "image/png",
            "etag": "etag-1",
        })
        put = fake.calls[0]
        self.assertEqual(put[0], "put_object")
        self.assertEqual(put[1]["bucket"], CONFIG["TOS_BUCKET"])
        self.assertEqual(put[1]["content"], raw)
        self.assertEqual(put[1]["content_type"], "image/png")
        self.assertEqual(fake.calls[1][0], "head_object")

    def test_upload_accepts_reference_audio(self):
        raw = b"ID3voice"
        fake = FakeTOSClient(
            content_length=len(raw), content_type="audio/mpeg", etag='"voice-etag"'
        )
        result = self.storage(fake).upload_bytes(
            raw,
            "trial-assets/store-1/voice/deadbeef.mp3",
            "audio/mpeg",
        )
        self.assertEqual(result["content_type"], "audio/mpeg")

    def test_failed_head_validation_rolls_back_uploaded_object(self):
        fake = FakeTOSClient(content_length=99, content_type="image/png")
        with self.assertRaisesRegex(TOSStorageError, "云端文件大小不一致"):
            self.storage(fake).upload_bytes(
                b"12345678",
                "trial-assets/store-1/product/deadbeef.png",
                "image/png",
            )
        self.assertEqual([name for name, _ in fake.calls], ["put_object", "head_object", "delete_object"])

        missing_etag = FakeTOSClient(content_length=8, content_type="image/png", etag="")
        with self.assertRaisesRegex(TOSStorageError, "ETag"):
            self.storage(missing_etag).upload_bytes(
                b"12345678",
                "trial-assets/store-1/product/deadbeef.png",
                "image/png",
            )
        self.assertEqual([name for name, _ in missing_etag.calls], ["put_object", "head_object", "delete_object"])

    def test_failed_validation_reports_object_key_when_rollback_delete_fails(self):
        key = "trial-assets/store-1/product/deadbeef.png"
        fake = FakeTOSClient(content_length=99, content_type="image/png")
        fake.fail["delete_object"] = RuntimeError("temporary delete outage")

        with self.assertRaises(TOSStorageError) as raised:
            self.storage(fake).upload_bytes(b"12345678", key, "image/png")

        self.assertEqual(raised.exception.cleanup_key, key)
        self.assertIn("云端回滚删除失败", str(raised.exception))
        self.assertEqual([name for name, _ in fake.calls], ["put_object", "head_object", "delete_object"])

    def test_uncertain_put_failure_attempts_delete_and_reports_no_cleanup_key_when_deleted(self):
        key = "trial-assets/store-1/product/uncertain.png"
        fake = FakeTOSClient()
        fake.fail["put_object"] = TimeoutError("response timed out after upload")

        with self.assertRaises(TOSStorageError) as raised:
            self.storage(fake).upload_bytes(b"12345678", key, "image/png")

        self.assertIsNone(raised.exception.cleanup_key)
        self.assertIn("TOS 上传失败", str(raised.exception))
        self.assertEqual([name for name, _ in fake.calls], ["put_object", "delete_object"])

    def test_uncertain_put_failure_reports_cleanup_key_when_delete_also_fails(self):
        key = "trial-assets/store-1/product/uncertain.png"
        fake = FakeTOSClient()
        fake.fail["put_object"] = TimeoutError("response timed out after upload")
        fake.fail["delete_object"] = RuntimeError("temporary delete outage")

        with self.assertRaises(TOSStorageError) as raised:
            self.storage(fake).upload_bytes(b"12345678", key, "image/png")

        self.assertEqual(raised.exception.cleanup_key, key)
        self.assertIn("云端回滚删除失败", str(raised.exception))
        self.assertEqual([name for name, _ in fake.calls], ["put_object", "delete_object"])

    def test_sign_delete_and_health_check_use_fake_client_only(self):
        fake = FakeTOSClient()
        storage = self.storage(fake)
        with patch.object(importlib, "import_module", side_effect=AssertionError("SDK must stay lazy")):
            url = storage.sign_get_url("trial-assets/store-1/scene/deadbeef.png", expires=3600)
            self.assertTrue(storage.delete_object("trial-assets/store-1/scene/deadbeef.png"))
            health = storage.health_check()

        self.assertTrue(url.startswith("https://"))
        self.assertTrue(health["ok"])
        signing = next(kwargs for name, kwargs in fake.calls if name == "pre_signed_url")
        self.assertEqual(signing["http_method"], "GET")
        self.assertEqual(signing["expires"], 3600)
        self.assertIn("delete_object", [name for name, _ in fake.calls])
        self.assertIn("head_bucket", [name for name, _ in fake.calls])

    def test_health_failure_and_error_sanitizer_hide_credentials(self):
        fake = FakeTOSClient()
        fake.fail["head_bucket"] = RuntimeError(
            "request https://bucket.example/object?X-Tos-Credential=test-access-key&X-Tos-Signature=abc "
            "secret=test-secret-key"
        )
        health = self.storage(fake).health_check()
        self.assertFalse(health["ok"])
        self.assertNotIn("test-access-key", health["message"])
        self.assertNotIn("test-secret-key", health["message"])
        self.assertNotIn("X-Tos-Signature", health["message"])

        clean = sanitize_error(
            "failed https://bucket.example/a.png?X-Tos-Signature=abc test-secret-key",
            secrets_to_hide=("test-secret-key",),
        )
        self.assertEqual(clean, "failed https://bucket.example/a.png <redacted>")

    def test_missing_sdk_is_reported_without_importing_it_until_needed(self):
        storage = TOSStorage(config=TOSConfig.from_env(CONFIG))
        with patch("services.tos_storage.importlib.import_module", side_effect=ImportError("missing")) as imported:
            health = storage.health_check()
            imported.assert_called_once_with("tos")
        self.assertFalse(health["ok"])
        self.assertIn("tos==2.9.0", health["message"])

    def test_module_health_check_reports_invalid_config_without_raising(self):
        result = health_check(environ={**CONFIG, "TOS_SIGNED_URL_TTL_SECONDS": "invalid"})
        self.assertFalse(result["ok"])
        self.assertIn("必须是整数", result["message"])


if __name__ == "__main__":
    unittest.main()
