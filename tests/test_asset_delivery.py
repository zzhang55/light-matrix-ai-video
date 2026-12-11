import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.asset_delivery import (
    delivery_for_asset,
    preflight_reference,
    resolve_public_asset_path,
    validate_image_bytes,
)


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"test-image-bytes"


class FakeImageResponse:
    status = 200
    headers = {"Content-Type": "image/png"}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _size=-1):
        return PNG_BYTES


class AssetDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.uploads = self.root / "data" / "uploads"
        self.uploads.mkdir(parents=True)
        self.db_file = self.root / "data" / "db.json"

    def tearDown(self):
        self.temp.cleanup()

    def write_db(self, assets):
        self.db_file.write_text(json.dumps({"assets": assets}), "utf-8")

    def test_dynamic_allowlist_only_serves_active_scene_and_product(self):
        image = self.uploads / "scene.png"
        image.write_bytes(PNG_BYTES)
        scene = {
            "id": 1,
            "store_id": 1,
            "kind": "scene",
            "status": "normal",
            "url": "/data/uploads/scene.png",
        }
        self.write_db([])
        self.assertIsNone(resolve_public_asset_path(scene["url"], self.db_file, self.uploads))

        self.write_db([scene])
        self.assertEqual(resolve_public_asset_path(scene["url"], self.db_file, self.uploads), image.resolve())

        self.write_db([{**scene, "kind": "person"}])
        self.assertIsNone(resolve_public_asset_path(scene["url"], self.db_file, self.uploads))

        self.write_db([{**scene, "status": "deleted"}])
        self.assertIsNone(resolve_public_asset_path(scene["url"], self.db_file, self.uploads))

    def test_path_traversal_and_non_image_content_are_rejected(self):
        outside = self.root / "data" / "secret.png"
        outside.write_bytes(PNG_BYTES)
        unsafe = {
            "id": 2,
            "store_id": 1,
            "kind": "product",
            "status": "normal",
            "url": "/data/uploads/../secret.png",
        }
        self.write_db([unsafe])
        self.assertIsNone(resolve_public_asset_path(unsafe["url"], self.db_file, self.uploads))
        with self.assertRaises(ValueError):
            validate_image_bytes(b"this-is-not-an-image", "png")

    def test_live_preflight_checks_https_content_type_and_magic_bytes(self):
        with patch("services.asset_delivery.urllib.request.urlopen", return_value=FakeImageResponse()):
            checked = preflight_reference("https://assets.example.test/data/uploads/scene.png", use_cache=False)
        self.assertTrue(checked["ready"])
        self.assertEqual(checked["content_type"], "image/png")

    def test_delivery_requires_local_file_and_tunnel(self):
        asset = {
            "id": 3,
            "kind": "scene",
            "url": "/data/uploads/missing.png",
            "status": "normal",
        }
        status = delivery_for_asset(asset, "https://assets.example.test", self.uploads)
        self.assertFalse(status["ready"])
        self.assertIn("本地图片文件不存在", status["message"])

    def test_tos_asset_uses_fresh_signed_url_without_requiring_local_file(self):
        asset = {
            "id": 4,
            "kind": "product",
            "url": "/data/uploads/local-copy.png",
            "storage_provider": "tos",
            "storage_status": "ready",
            "storage_key": "trial-assets/store-1/product/object.png",
        }
        signed = "https://bucket.tos-cn-beijing.volces.com/object.png?X-Tos-Signature=fresh"
        with patch("services.asset_delivery.signed_reference_for_asset", return_value=signed) as signer:
            status = delivery_for_asset(asset, "", self.uploads)
        self.assertTrue(status["ready"])
        self.assertEqual(status["method"], "tos_private")
        self.assertEqual(status["reference"], signed)
        signer.assert_called_once_with(asset)

    def test_tos_error_and_delete_pending_never_fall_back_to_tunnel(self):
        base = {
            "id": 5,
            "kind": "scene",
            "url": "/data/uploads/scene.png",
            "storage_provider": "tos",
            "storage_key": "trial-assets/store-1/scene/object.png",
        }
        (self.uploads / "scene.png").write_bytes(PNG_BYTES)
        for storage_status in ("error", "delete_pending"):
            with self.subTest(storage_status=storage_status):
                asset = {**base, "storage_status": storage_status, "storage_error": "云端上传失败"}
                with patch("services.asset_delivery.signed_reference_for_asset") as signer:
                    status = delivery_for_asset(asset, "https://fallback.example.test", self.uploads)
                self.assertFalse(status["ready"])
                self.assertEqual(status["method"], "tos_private")
                self.assertIsNone(status["reference"])
                signer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
