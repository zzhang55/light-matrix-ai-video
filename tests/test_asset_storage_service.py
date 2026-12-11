import unittest
from unittest.mock import patch

from services.asset_storage_service import (
    AssetStorageError,
    AssetStorageService,
    configured_asset_storage_provider,
)
from services.tos_storage import TOSStorageError


TOS_ENV = {
    "ASSET_STORAGE_PROVIDER": "auto",
    "TOS_ENDPOINT": "tos-cn-beijing.volces.com",
    "TOS_REGION": "cn-beijing",
    "TOS_BUCKET": "light-matrix-private",
    "TOS_ACCESS_KEY": "test-access-key",
    "TOS_SECRET_KEY": "test-secret-key",
    "TOS_OBJECT_PREFIX": "ai-video-mvp-v2",
    "TOS_SIGNED_URL_TTL_SECONDS": "86400",
}


class FakeTOSStorage:
    def __init__(self):
        self.uploaded = []
        self.deleted = []
        self.signed = []
        self.health = {"ok": True, "message": "TOS 私有桶连接正常"}
        self.upload_error = None

    def health_check(self):
        return dict(self.health)

    def upload_bytes(self, raw, object_key, content_type):
        if self.upload_error:
            raise self.upload_error
        self.uploaded.append((bytes(raw), object_key, content_type))
        return {
            "key": object_key,
            "size": len(raw),
            "content_type": content_type,
            "etag": "etag-1",
        }

    def sign_get_url(self, object_key):
        self.signed.append(object_key)
        return f"https://bucket.example/{object_key}?signature=test"

    def delete_object(self, object_key):
        self.deleted.append(object_key)
        return True


class AssetStorageServiceTests(unittest.TestCase):
    def test_auto_mode_uses_tos_only_when_configuration_is_complete(self):
        self.assertEqual(configured_asset_storage_provider(TOS_ENV), "tos")
        self.assertEqual(
            configured_asset_storage_provider({**TOS_ENV, "TOS_SECRET_KEY": ""}),
            "local_only",
        )
        self.assertEqual(
            configured_asset_storage_provider({"ASSET_STORAGE_PROVIDER": "tunnel"}),
            "local_tunnel",
        )

    def test_health_check_is_provider_neutral(self):
        fake = FakeTOSStorage()
        service = AssetStorageService(
            environ=TOS_ENV,
            tos_storage_factory=lambda: fake,
        )
        self.assertTrue(service.health(live=False)["ready"])
        live = service.health(live=True)
        self.assertTrue(live["ready"])
        self.assertEqual(live["check"], "cloud")

        local = AssetStorageService(
            environ={"ASSET_STORAGE_PROVIDER": "local_only"},
        ).health()
        self.assertFalse(local["ready"])
        self.assertEqual(local["mode"], "local_only")

    def test_health_reports_missing_sdk_before_upload(self):
        service = AssetStorageService(environ=TOS_ENV)
        with patch(
            "services.asset_storage_service.tos_sdk_is_available",
            return_value=False,
        ):
            health = service.health(live=False)
        self.assertTrue(health["configured"])
        self.assertFalse(health["ready"])
        self.assertEqual(health["check"], "runtime")
        self.assertIn("tos==2.9.0", health["message"])

    def test_upload_sign_and_delete_hide_tos_details_from_callers(self):
        fake = FakeTOSStorage()
        service = AssetStorageService(
            environ=TOS_ENV,
            tos_storage_factory=lambda: fake,
        )
        metadata = service.upload_public_image(
            b"image-bytes",
            store_id=7,
            kind="scene",
            extension="png",
        )
        self.assertEqual(metadata["storage_provider"], "tos")
        self.assertEqual(metadata["storage_status"], "ready")
        self.assertTrue(metadata["storage_key"].startswith("ai-video-mvp-v2/store-7/scene/"))
        self.assertEqual(fake.uploaded[0][2], "image/png")

        asset = {**metadata, "kind": "scene"}
        reference = service.signed_reference_for_asset(asset)
        self.assertTrue(reference.startswith("https://"))
        self.assertTrue(service.delete_asset(asset))
        self.assertEqual(fake.signed, [metadata["storage_key"]])
        self.assertEqual(fake.deleted, [metadata["storage_key"]])

    def test_provider_cleanup_key_survives_the_boundary(self):
        fake = FakeTOSStorage()
        cleanup_key = "ai-video-mvp-v2/store-7/scene/pending.png"
        fake.upload_error = TOSStorageError(
            "上传失败且待清理",
            cleanup_key=cleanup_key,
        )
        service = AssetStorageService(
            environ=TOS_ENV,
            tos_storage_factory=lambda: fake,
        )
        with self.assertRaises(AssetStorageError) as raised:
            service.upload_public_image(
                b"image-bytes",
                store_id=7,
                kind="scene",
                extension="png",
            )
        self.assertEqual(raised.exception.cleanup_key, cleanup_key)


if __name__ == "__main__":
    unittest.main()
