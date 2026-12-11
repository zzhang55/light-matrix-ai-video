#!/usr/bin/env python3
"""Safely migrate existing scene/product uploads to the configured private TOS bucket."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import sys
import urllib.error
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from services.asset_delivery import local_upload_path, validate_image_bytes  # noqa: E402
from services.tos_storage import (  # noqa: E402
    TOSStorage,
    TOSStorageError,
    build_object_key,
    sanitize_error,
)


DB_FILE = ROOT / "data" / "db.json"
UPLOADS = ROOT / "data" / "uploads"
BACKUPS = ROOT / "backups"
CONTENT_TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
PENDING_MANIFEST_NAME = re.compile(r"^tos-cleanup-pending-[A-Za-z0-9._-]+\.json$")
MANAGED_OBJECT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,255}\.(?:jpg|png|webp)$", re.I)


def load_local_env() -> None:
    env_file = ROOT / ".env"
    if not env_file.is_file():
        return
    for raw_line in env_file.read_text("utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip('"').strip("'")


def website_is_running() -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8787/api/health", timeout=0.5) as response:
            return response.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def read_db() -> dict:
    return json.loads(DB_FILE.read_text("utf-8"))


def save_db(data: dict) -> None:
    temp = DB_FILE.with_suffix(".json.migrating")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    temp.replace(DB_FILE)


def write_cleanup_manifest(asset: dict, object_key: str, error: object) -> Path:
    """Last-resort durable pointer when DB update and cloud rollback both fail."""
    BACKUPS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    path = BACKUPS / f"tos-cleanup-pending-{asset.get('id', 'unknown')}-{stamp}.json"
    path.write_text(json.dumps({
        "asset_id": asset.get("id"),
        "store_id": asset.get("store_id"),
        "kind": asset.get("kind"),
        "storage_key": object_key,
        "local_url": asset.get("url"),
        "error": str(error)[:300],
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
    }, ensure_ascii=False, indent=2), "utf-8")
    return path


def cleanup_manifest_paths() -> list[Path]:
    """Return only regular, explicitly named pending-cleanup manifests."""
    if not BACKUPS.is_dir():
        return []
    paths = []
    for path in BACKUPS.iterdir():
        if not PENDING_MANIFEST_NAME.fullmatch(path.name):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        paths.append(path)
    return sorted(paths, key=lambda item: item.name)


def _write_manifest(path: Path, payload: dict) -> None:
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), "utf-8")
    temp.replace(path)


def _completed_manifest_path(path: Path) -> Path:
    completed_name = path.name.replace("tos-cleanup-pending-", "tos-cleanup-completed-", 1)
    completed = path.with_name(completed_name)
    if completed.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        completed = path.with_name(f"{completed.stem}-{stamp}{completed.suffix}")
    return completed


def _managed_manifest_object_key(payload: dict, storage: TOSStorage) -> str:
    """Only allow deletion inside the store/kind namespace we create."""
    object_key = payload.get("storage_key")
    kind = str(payload.get("kind") or "").strip().lower()
    try:
        store_id = int(payload.get("store_id"))
    except (TypeError, ValueError) as exc:
        raise ValueError("缺少有效的 store_id") from exc
    if store_id <= 0 or kind not in {"scene", "product"}:
        raise ValueError("清理记录的门店或素材类型不正确")
    prefix = str(storage.config.object_prefix).strip("/")
    expected_prefix = f"{prefix}/store-{store_id}/{kind}/"
    if not isinstance(object_key, str) or not object_key.startswith(expected_prefix):
        raise ValueError("storage_key 不在该门店的受管目录内")
    object_name = object_key[len(expected_prefix):]
    if not MANAGED_OBJECT_NAME.fullmatch(object_name):
        raise ValueError("storage_key 不是受管图片对象")
    return object_key


def retry_cleanup_manifests(args: argparse.Namespace) -> int:
    """Explicitly retry orphan-object deletion recorded by fallback manifests."""
    load_local_env()
    paths = cleanup_manifest_paths()
    if not paths:
        print("没有待重试的 TOS 清理记录。")
        return 0
    if website_is_running() and not args.force:
        print("清理已停止：请先双击“QUIT”，避免网站运行时同时修改素材。")
        print("确认没有其他人操作后，也可使用 --force 继续。")
        return 2

    storage = TOSStorage()
    health = storage.health_check()
    if not health.get("ok"):
        print("清理已停止：" + str(health.get("message") or "TOS 未就绪"))
        return 2

    successes = 0
    failures = 0
    skipped = 0
    for path in paths:
        try:
            if path.stat().st_size > 64 * 1024:
                raise ValueError("清理记录文件过大")
            payload = json.loads(path.read_text("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("清理记录格式不正确")
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            print(f"跳过 {path.name}：{sanitize_error(exc, fallback='无法读取清理记录')}")
            failures += 1
            continue

        if payload.get("cleanup_status") == "completed":
            completed = _completed_manifest_path(path)
            path.replace(completed)
            print(f"归档 {path.name}：该对象已经标记为清理完成。")
            skipped += 1
            continue

        asset_id = payload.get("asset_id")
        store_id = payload.get("store_id")
        if args.asset_id is not None and asset_id != args.asset_id:
            skipped += 1
            continue
        if args.store_id is not None and store_id != args.store_id:
            skipped += 1
            continue
        try:
            object_key = _managed_manifest_object_key(payload, storage)
        except ValueError as exc:
            print(f"跳过 {path.name}：{exc}。")
            failures += 1
            continue

        attempted_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        try:
            storage.delete_object(object_key)
        except TOSStorageError as exc:
            payload["cleanup_status"] = "pending"
            payload["cleanup_retry_count"] = int(payload.get("cleanup_retry_count") or 0) + 1
            payload["cleanup_last_attempt_at"] = attempted_at
            payload["cleanup_last_error"] = sanitize_error(exc)
            try:
                _write_manifest(path, payload)
            except OSError as write_error:
                print(
                    f"失败 {path.name}：云端删除失败，且重试状态无法写回："
                    f"{sanitize_error(write_error)}"
                )
            else:
                print(f"失败 {path.name}：{sanitize_error(exc)}；清理记录已保留。")
            failures += 1
            continue

        payload["cleanup_status"] = "completed"
        payload["cleanup_completed_at"] = attempted_at
        payload.pop("cleanup_last_error", None)
        _write_manifest(path, payload)
        completed = _completed_manifest_path(path)
        path.replace(completed)
        print(f"完成 {path.name}：云端对象已删除，记录已归档为 {completed.name}。")
        successes += 1

    print(f"清理结束：成功 {successes}，失败 {failures}，跳过 {skipped}。")
    return 1 if failures else 0


def selected_assets(data: dict, store_id: int | None, asset_id: int | None) -> list[dict]:
    items = []
    for asset in data.get("assets", []):
        if asset.get("kind") not in {"scene", "product"}:
            continue
        if store_id and asset.get("store_id") != store_id:
            continue
        if asset_id and asset.get("id") != asset_id:
            continue
        if asset.get("status") == "delete_pending" or asset.get("storage_status") == "delete_pending":
            # This record already points at a cloud object whose cleanup did
            # not finish. Re-uploading would overwrite storage_key and orphan
            # the original object permanently.
            continue
        if asset.get("storage_provider") == "tos" and asset.get("storage_status") == "ready":
            continue
        items.append(asset)
    return items


def pending_cleanup_assets(data: dict, store_id: int | None, asset_id: int | None) -> list[dict]:
    items = []
    for asset in data.get("assets", []):
        if asset.get("kind") not in {"scene", "product"}:
            continue
        if store_id and asset.get("store_id") != store_id:
            continue
        if asset_id and asset.get("id") != asset_id:
            continue
        if asset.get("status") == "delete_pending" or asset.get("storage_status") == "delete_pending":
            items.append(asset)
    return items


def migrate(args: argparse.Namespace) -> int:
    load_local_env()
    data = read_db()
    pending_cleanup = pending_cleanup_assets(data, args.store_id, args.asset_id)
    if pending_cleanup:
        print("发现待清理的 TOS 对象，本次不会重新上传，以免丢失原云端对象的追踪信息：")
        for asset in pending_cleanup:
            print(f"- #{asset.get('id')} {asset.get('kind')} {asset.get('name', '')}：请先在素材管理中再次删除，完成云端清理后再重新上传。")
    candidates = selected_assets(data, args.store_id, args.asset_id)
    if not candidates:
        print("没有需要迁移的场景图或产品图。")
        if pending_cleanup:
            print(f"迁移尚未完成：仍有 {len(pending_cleanup)} 个云端对象待清理。")
            return 0 if args.dry_run else 3
        return 0
    print(f"找到 {len(candidates)} 个待迁移素材。")
    if args.dry_run:
        for asset in candidates:
            print(f"- #{asset.get('id')} {asset.get('kind')} {asset.get('name', '')}")
        return 0
    if website_is_running() and not args.force:
        print("迁移已停止：请先双击“QUIT”，避免迁移时网站同时写入数据库。")
        print("确认没有其他人操作后，也可使用 --force 继续。")
        return 2

    storage = TOSStorage()
    health = storage.health_check()
    if not health.get("ok"):
        print("迁移已停止：" + str(health.get("message") or "TOS 未就绪"))
        return 2

    BACKUPS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = BACKUPS / f"db-before-tos-{stamp}.json"
    shutil.copy2(DB_FILE, backup)
    print(f"数据库备份：{backup}")

    failures = 0
    successes = 0
    skipped = 0
    cleanup_required_ids = {asset.get("id") for asset in pending_cleanup}
    for snapshot in candidates:
        asset_id = snapshot.get("id")
        data = read_db()
        asset = next((item for item in data.get("assets", []) if item.get("id") == asset_id), None)
        if not asset:
            print(f"跳过 #{asset_id}：数据库记录已不存在。")
            skipped += 1
            continue
        if asset.get("status") == "delete_pending" or asset.get("storage_status") == "delete_pending":
            print(f"跳过 #{asset_id}：云端对象正等待清理，不能重新上传覆盖原 storage_key。")
            cleanup_required_ids.add(asset_id)
            skipped += 1
            continue
        if asset.get("storage_provider") == "tos" and asset.get("storage_status") == "ready":
            print(f"跳过 #{asset_id}：已经迁移完成。")
            skipped += 1
            continue
        path = local_upload_path(asset.get("url", ""), UPLOADS)
        if not path or not path.is_file():
            print(f"失败 #{asset_id}：本地图片不存在，原记录未修改。")
            failures += 1
            continue
        object_key = ""
        try:
            raw = path.read_bytes()
            extension = validate_image_bytes(raw, path.suffix)
            object_key = build_object_key(asset.get("store_id"), asset.get("kind"), extension)
            metadata = storage.upload_bytes(raw, object_key, CONTENT_TYPES[extension])
            asset.update({
                "storage_provider": "tos",
                "storage_status": "ready",
                "storage_key": metadata["key"],
                "storage_etag": metadata.get("etag", ""),
                "storage_size": metadata.get("size", len(raw)),
                "storage_content_type": metadata.get("content_type", CONTENT_TYPES[extension]),
                "storage_uploaded_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            })
            asset.pop("storage_error", None)
            try:
                save_db(data)
            except Exception as save_error:
                try:
                    storage.delete_object(object_key)
                except TOSStorageError as cleanup_error:
                    asset.update({
                        "status": "delete_pending",
                        "storage_provider": "tos",
                        "storage_status": "delete_pending",
                        "storage_key": object_key,
                        "storage_error": f"迁移记录保存失败；云端回滚删除失败：{cleanup_error}"[:300],
                    })
                    try:
                        save_db(data)
                    except Exception as retry_error:
                        manifest = write_cleanup_manifest(asset, object_key, retry_error)
                        raise TOSStorageError(f"云端对象待清理，已记录到 {manifest.name}") from cleanup_error
                    raise TOSStorageError("迁移记录保存失败，云端对象已标记为待清理") from cleanup_error
                raise save_error
            print(f"完成 #{asset_id}：{asset.get('name', '')}")
            successes += 1
        except Exception as exc:
            cleanup_key = getattr(exc, "cleanup_key", None)
            if cleanup_key:
                asset.update({
                    "status": "delete_pending",
                    "storage_provider": "tos",
                    "storage_status": "delete_pending",
                    "storage_key": cleanup_key,
                    "storage_error": str(exc)[:300],
                })
                try:
                    save_db(data)
                except Exception as save_error:
                    manifest = write_cleanup_manifest(asset, cleanup_key, save_error)
                    print(f"待清理对象已记录：{manifest}")
            print(f"失败 #{asset_id}：{str(exc)[:240]}；原记录和本地文件保留。")
            failures += 1
    summary = f"迁移结束：成功 {successes}，失败 {failures}，跳过 {skipped}"
    if cleanup_required_ids:
        summary += f"，另有 {len(cleanup_required_ids)} 个云端对象待清理"
    print(summary + "。")
    if failures:
        return 1
    return 3 if cleanup_required_ids else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="把已有场景图/产品图迁移到火山 TOS 私有桶")
    parser.add_argument("--dry-run", action="store_true", help="只列出待迁移素材，不访问 TOS")
    parser.add_argument(
        "--retry-cleanup-manifests",
        action="store_true",
        help="仅重试 backups/tos-cleanup-pending-*.json 中记录的云端删除，不执行迁移",
    )
    parser.add_argument("--store-id", type=int, help="只迁移指定门店")
    parser.add_argument("--asset-id", type=int, help="只迁移指定素材")
    parser.add_argument("--force", action="store_true", help="确认网站无人操作时允许继续")
    args = parser.parse_args()
    if args.retry_cleanup_manifests:
        return retry_cleanup_manifests(args)
    return migrate(args)


if __name__ == "__main__":
    raise SystemExit(main())
