from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import tools.migrate_assets_to_tos as migration
from tools.migrate_assets_to_tos import pending_cleanup_assets, selected_assets


class MigrateAssetsToTOSTests(unittest.TestCase):
    def test_explicit_cleanup_retry_deletes_object_and_archives_only_matching_manifest(self):
        class FakeStorage:
            def __init__(self):
                self.deleted = []
                self.config = SimpleNamespace(object_prefix="trial-assets")

            def health_check(self):
                return {"ok": True}

            def delete_object(self, object_key):
                self.deleted.append(object_key)
                return True

        storage = FakeStorage()
        args = SimpleNamespace(store_id=None, asset_id=None, force=True)
        with tempfile.TemporaryDirectory() as temp_dir:
            backups = Path(temp_dir)
            pending = backups / "tos-cleanup-pending-9-20260720.json"
            pending.write_text(
                '{"asset_id": 9, "store_id": 3, "kind": "scene", '
                '"storage_key": "trial-assets/store-3/scene/orphan.png"}',
                "utf-8",
            )
            unrelated = backups / "do-not-touch.json"
            unrelated.write_text('{"storage_key": "unrelated"}', "utf-8")

            output = io.StringIO()
            with patch.object(migration, "BACKUPS", backups), \
                 patch.object(migration, "load_local_env"), \
                 patch.object(migration, "website_is_running", return_value=False), \
                 patch.object(migration, "TOSStorage", return_value=storage), \
                 redirect_stdout(output):
                exit_code = migration.retry_cleanup_manifests(args)

            self.assertEqual(exit_code, 0)
            self.assertEqual(storage.deleted, ["trial-assets/store-3/scene/orphan.png"])
            self.assertFalse(pending.exists())
            completed = list(backups.glob("tos-cleanup-completed-*.json"))
            self.assertEqual(len(completed), 1)
            completed_payload = migration.json.loads(completed[0].read_text("utf-8"))
            self.assertEqual(completed_payload["cleanup_status"], "completed")
            self.assertIn("cleanup_completed_at", completed_payload)
            self.assertEqual(unrelated.read_text("utf-8"), '{"storage_key": "unrelated"}')

    def test_failed_cleanup_retry_keeps_pending_manifest_for_next_attempt(self):
        class FailingStorage:
            config = SimpleNamespace(object_prefix="trial-assets")

            def health_check(self):
                return {"ok": True}

            def delete_object(self, _object_key):
                raise migration.TOSStorageError("temporary delete outage")

        args = SimpleNamespace(store_id=None, asset_id=None, force=True)
        with tempfile.TemporaryDirectory() as temp_dir:
            backups = Path(temp_dir)
            pending = backups / "tos-cleanup-pending-9-20260720.json"
            pending.write_text(
                '{"asset_id": 9, "store_id": 3, "kind": "scene", '
                '"storage_key": "trial-assets/store-3/scene/orphan.png"}',
                "utf-8",
            )

            with patch.object(migration, "BACKUPS", backups), \
                 patch.object(migration, "load_local_env"), \
                 patch.object(migration, "website_is_running", return_value=False), \
                 patch.object(migration, "TOSStorage", return_value=FailingStorage()):
                exit_code = migration.retry_cleanup_manifests(args)

            self.assertEqual(exit_code, 1)
            self.assertTrue(pending.exists())
            payload = migration.json.loads(pending.read_text("utf-8"))
            self.assertEqual(payload["cleanup_status"], "pending")
            self.assertEqual(payload["cleanup_retry_count"], 1)
            self.assertIn("cleanup_last_attempt_at", payload)
            self.assertEqual(list(backups.glob("tos-cleanup-completed-*.json")), [])

    def test_cleanup_retry_never_deletes_an_object_outside_manifest_store_scope(self):
        class FakeStorage:
            config = SimpleNamespace(object_prefix="trial-assets")

            def __init__(self):
                self.deleted = []

            def health_check(self):
                return {"ok": True}

            def delete_object(self, object_key):
                self.deleted.append(object_key)

        storage = FakeStorage()
        args = SimpleNamespace(store_id=None, asset_id=None, force=True)
        with tempfile.TemporaryDirectory() as temp_dir:
            backups = Path(temp_dir)
            pending = backups / "tos-cleanup-pending-9-unsafe.json"
            pending.write_text(
                '{"asset_id": 9, "store_id": 3, "kind": "scene", '
                '"storage_key": "other-prefix/private/important.png"}',
                "utf-8",
            )

            with patch.object(migration, "BACKUPS", backups), \
                 patch.object(migration, "load_local_env"), \
                 patch.object(migration, "website_is_running", return_value=False), \
                 patch.object(migration, "TOSStorage", return_value=storage):
                exit_code = migration.retry_cleanup_manifests(args)

            self.assertEqual(exit_code, 1)
            self.assertEqual(storage.deleted, [])
            self.assertTrue(pending.exists())

    def test_delete_pending_object_is_never_selected_for_reupload(self):
        data = {
            "assets": [
                {
                    "id": 1,
                    "store_id": 7,
                    "kind": "scene",
                    "name": "待迁移场景",
                    "url": "/data/uploads/scene.png",
                },
                {
                    "id": 2,
                    "store_id": 7,
                    "kind": "product",
                    "name": "待清理产品",
                    "url": "/data/uploads/product.png",
                    "status": "delete_pending",
                    "storage_provider": "tos",
                    "storage_status": "delete_pending",
                    "storage_key": "trial-assets/store-7/product/original.png",
                },
                {
                    "id": 3,
                    "store_id": 7,
                    "kind": "scene",
                    "name": "已迁移场景",
                    "storage_provider": "tos",
                    "storage_status": "ready",
                },
            ],
        }

        self.assertEqual([item["id"] for item in selected_assets(data, 7, None)], [1])
        pending = pending_cleanup_assets(data, 7, None)
        self.assertEqual([item["id"] for item in pending], [2])
        self.assertEqual(
            pending[0]["storage_key"],
            "trial-assets/store-7/product/original.png",
        )

        args = SimpleNamespace(store_id=7, asset_id=2, dry_run=False, force=False)
        output = io.StringIO()
        with patch.object(migration, "load_local_env"), \
             patch.object(migration, "read_db", return_value=data), \
             patch.object(migration, "TOSStorage", side_effect=AssertionError("must not upload")), \
             redirect_stdout(output):
            exit_code = migration.migrate(args)
        self.assertEqual(exit_code, 3)
        self.assertIn("仍有 1 个云端对象待清理", output.getvalue())

    def test_force_migration_rechecks_delete_pending_before_upload(self):
        initial = {
            "assets": [{
                "id": 9,
                "store_id": 3,
                "kind": "scene",
                "name": "并发变化场景",
                "url": "/data/uploads/concurrent.png",
            }],
        }
        changed = {
            "assets": [{
                **initial["assets"][0],
                "status": "delete_pending",
                "storage_provider": "tos",
                "storage_status": "delete_pending",
                "storage_key": "trial-assets/store-3/scene/original.png",
            }],
        }

        class StorageThatMustNotUpload:
            def health_check(self):
                return {"ok": True}

            def upload_bytes(self, *_args, **_kwargs):
                raise AssertionError("delete_pending object must not be overwritten")

        args = SimpleNamespace(store_id=3, asset_id=None, dry_run=False, force=True)
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as temp_dir, \
             patch.object(migration, "load_local_env"), \
             patch.object(migration, "read_db", side_effect=[initial, changed]), \
             patch.object(migration, "TOSStorage", return_value=StorageThatMustNotUpload()), \
             patch.object(migration, "BACKUPS", Path(temp_dir)), \
             patch.object(migration.shutil, "copy2"), \
             redirect_stdout(output):
            exit_code = migration.migrate(args)

        self.assertEqual(exit_code, 3)
        self.assertIn("不能重新上传覆盖原 storage_key", output.getvalue())


if __name__ == "__main__":
    unittest.main()
