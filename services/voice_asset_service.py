"""Store-scoped lifecycle service for reusable voice reference assets.

This module owns only the voice-asset library.  It deliberately does not
create ``CreationRun`` records or submit audio to a video provider; callers
select one active record and copy its identity into the existing creation
snapshot when appropriate.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from typing import Callable

from services.script_reference_audio_service import normalize_reference_audio
from services.tos_storage import TOSStorage, TOSStorageError, build_object_key


VOICE_ASSET_STATUS_ACTIVE = "active"
VOICE_ASSET_STATUS_DELETED = "deleted"
MAX_VOICE_ASSET_NAME_CHARS = 160


class VoiceAssetError(RuntimeError):
    """A safe, caller-displayable voice asset lifecycle failure."""

    def __init__(self, message: str, *, cleanup_key: str | None = None):
        super().__init__(message)
        self.cleanup_key = cleanup_key


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _positive_int(value, label: str) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise VoiceAssetError(f"{label}必须是正整数") from exc
    if isinstance(value, bool) or parsed <= 0:
        raise VoiceAssetError(f"{label}必须是正整数")
    return parsed


def _voice_name(value) -> str:
    if isinstance(value, (dict, list)):
        raise VoiceAssetError("声音名称必须是文本")
    name = str(value or "").strip()
    if not name:
        raise VoiceAssetError("请填写声音名称")
    if len(name) > MAX_VOICE_ASSET_NAME_CHARS:
        raise VoiceAssetError(
            f"声音名称不能超过 {MAX_VOICE_ASSET_NAME_CHARS} 个字"
        )
    return name


class VoiceAssetService:
    """Manage one private, reusable voice library in ``db['voice_assets']``."""

    def __init__(
        self,
        db: dict,
        *,
        storage=None,
        clock: Callable[[], str] | None = None,
        object_key_builder: Callable[..., str] = build_object_key,
    ):
        if not isinstance(db, dict):
            raise VoiceAssetError("声音素材数据库格式无效")
        records = db.setdefault("voice_assets", [])
        if not isinstance(records, list):
            raise VoiceAssetError("声音素材库格式无效")
        self.db = db
        self._storage = storage
        self._clock = clock or _now
        self._object_key_builder = object_key_builder

    @property
    def records(self) -> list[dict]:
        return self.db["voice_assets"]

    def _storage_adapter(self):
        if self._storage is None:
            # TOS imports its SDK lazily, so local tests can instantiate this
            # service without the SDK as long as they inject storage on upload.
            try:
                self._storage = TOSStorage()
            except TOSStorageError as exc:
                raise VoiceAssetError(str(exc)) from exc
        return self._storage

    def _owned_store(self, user_id, store_id) -> dict:
        owner_id = _positive_int(user_id, "用户 ID")
        normalized_store_id = _positive_int(store_id, "门店 ID")
        store = next(
            (
                item
                for item in self.db.get("stores", [])
                if isinstance(item, dict)
                and item.get("id") == normalized_store_id
                and item.get("user_id") == owner_id
            ),
            None,
        )
        if not store:
            raise VoiceAssetError("门店不存在或不属于当前用户")
        return store

    def _owned_record(
        self,
        user_id,
        store_id,
        voice_asset_id,
        *,
        include_deleted: bool = False,
    ) -> dict:
        store = self._owned_store(user_id, store_id)
        asset_id = _positive_int(voice_asset_id, "声音素材 ID")
        record = next(
            (
                item
                for item in self.records
                if isinstance(item, dict)
                and item.get("id") == asset_id
                and item.get("user_id") == store.get("user_id")
                and item.get("store_id") == store.get("id")
            ),
            None,
        )
        if not record or (
            not include_deleted
            and record.get("status", VOICE_ASSET_STATUS_ACTIVE)
            != VOICE_ASSET_STATUS_ACTIVE
        ):
            raise VoiceAssetError("声音素材不存在或已删除")
        return record

    def _next_id(self) -> int:
        identifiers = []
        for item in self.records:
            try:
                identifiers.append(int((item or {}).get("id") or 0))
            except (TypeError, ValueError, AttributeError):
                continue
        return max(identifiers, default=0) + 1

    def upload_voice_asset(
        self,
        *,
        user_id,
        store_id,
        name,
        audio_data,
        consent_confirmed,
    ) -> dict:
        """Validate and upload one authorized voice into private object storage."""
        store = self._owned_store(user_id, store_id)
        normalized_name = _voice_name(name)
        if consent_confirmed is not True:
            raise VoiceAssetError("请先确认已获得声音本人的使用授权")
        try:
            normalized = normalize_reference_audio({
                "name": normalized_name,
                "purpose": "voice_style",
                "data_url": audio_data,
            })
        except ValueError as exc:
            raise VoiceAssetError(str(exc)) from exc
        if not normalized:
            raise VoiceAssetError("请选择要上传的声音文件")

        raw = normalized.pop("raw")
        try:
            object_key = self._object_key_builder(
                store["id"],
                "voice",
                normalized["extension"],
            )
            metadata = self._storage_adapter().upload_bytes(
                raw,
                object_key,
                normalized["mime_type"],
            )
        except TOSStorageError as exc:
            raise VoiceAssetError(
                str(exc),
                cleanup_key=getattr(exc, "cleanup_key", None),
            ) from exc
        except VoiceAssetError:
            raise
        except Exception as exc:
            raise VoiceAssetError(f"声音上传失败：{str(exc)[:180]}") from exc

        stored_key = str((metadata or {}).get("key") or object_key).strip()
        if not stored_key:
            raise VoiceAssetError("声音上传失败：云端未返回对象标识")
        try:
            stored_size = int((metadata or {}).get("size", len(raw)))
        except (TypeError, ValueError) as exc:
            raise VoiceAssetError("声音上传失败：云端文件大小无效") from exc
        stored_content_type = str(
            (metadata or {}).get("content_type") or normalized["mime_type"]
        ).split(";", 1)[0].strip().lower()
        if stored_size != len(raw) or stored_content_type != normalized["mime_type"]:
            raise VoiceAssetError("声音上传失败：云端文件校验不一致")

        timestamp = self._clock()
        provider = str(
            getattr(self._storage_adapter(), "provider", "tos") or "tos"
        ).strip().lower()
        record = {
            "id": self._next_id(),
            "user_id": store["user_id"],
            "store_id": store["id"],
            "name": normalized_name,
            "purpose": "voice_style",
            "mime_type": normalized["mime_type"],
            "extension": normalized["extension"],
            "size_bytes": len(raw),
            "fingerprint": hashlib.sha256(raw).hexdigest(),
            "consent_confirmed": True,
            "consent_confirmed_at": timestamp,
            "storage_provider": provider,
            "storage_status": "ready",
            "storage_key": stored_key,
            "storage_etag": str((metadata or {}).get("etag") or ""),
            "storage_size": stored_size,
            "storage_content_type": stored_content_type,
            "status": VOICE_ASSET_STATUS_ACTIVE,
            "created_at": timestamp,
            "updated_at": timestamp,
            "deleted_at": None,
        }
        self.records.append(record)
        return deepcopy(record)

    def list_voice_assets(
        self,
        *,
        user_id,
        store_id,
        include_deleted: bool = False,
    ) -> list[dict]:
        """List only records owned by the requested merchant and store."""
        store = self._owned_store(user_id, store_id)
        items = [
            item
            for item in self.records
            if isinstance(item, dict)
            and item.get("user_id") == store.get("user_id")
            and item.get("store_id") == store.get("id")
            and (
                include_deleted
                or item.get("status", VOICE_ASSET_STATUS_ACTIVE)
                == VOICE_ASSET_STATUS_ACTIVE
            )
        ]
        return deepcopy(list(reversed(items)))

    def rename_voice_asset(
        self,
        *,
        user_id,
        store_id,
        voice_asset_id,
        name,
    ) -> dict:
        record = self._owned_record(user_id, store_id, voice_asset_id)
        record["name"] = _voice_name(name)
        record["updated_at"] = self._clock()
        return deepcopy(record)

    def soft_delete_voice_asset(
        self,
        *,
        user_id,
        store_id,
        voice_asset_id,
    ) -> dict:
        """Hide an asset without deleting its private object or history."""
        record = self._owned_record(user_id, store_id, voice_asset_id)
        timestamp = self._clock()
        record["status"] = VOICE_ASSET_STATUS_DELETED
        if str(record.get("storage_key") or "").strip():
            record["storage_status"] = "delete_pending"
        record["deleted_at"] = timestamp
        record["updated_at"] = timestamp
        return deepcopy(record)

    def select_voice_asset(
        self,
        *,
        user_id,
        store_id,
        voice_asset_id,
    ) -> dict:
        """Return one usable record for an existing creation flow to snapshot."""
        record = self._owned_record(user_id, store_id, voice_asset_id)
        if record.get("consent_confirmed") is not True:
            raise VoiceAssetError("声音素材缺少有效授权，不能用于创作")
        if record.get("storage_status") != "ready" or not str(
            record.get("storage_key") or ""
        ).strip():
            raise VoiceAssetError("声音素材尚未准备好，请重新上传")
        return deepcopy(record)
