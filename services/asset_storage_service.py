"""Single application boundary for scene/product storage providers.

HTTP handlers and video-delivery code should depend on this service instead of
knowing TOS configuration, object-key rules, or SDK details.
"""

from __future__ import annotations

import os
from typing import Callable, Mapping

from services.tos_storage import (
    TOSConfig,
    TOSStorage,
    TOSStorageError,
    build_object_key,
    is_configured as tos_is_configured,
    sdk_is_available as tos_sdk_is_available,
)


PUBLIC_ASSET_KINDS = {"scene", "product"}
IMAGE_CONTENT_TYPES = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}


class AssetStorageError(RuntimeError):
    """A provider-neutral storage failure safe to return to the caller."""

    def __init__(self, message: str, *, cleanup_key: str | None = None):
        super().__init__(message)
        self.cleanup_key = cleanup_key


def configured_asset_storage_provider(
    environ: Mapping[str, str] | None = None,
) -> str:
    """Resolve the active provider without contacting any external service."""
    env = os.environ if environ is None else environ
    provider = str(env.get("ASSET_STORAGE_PROVIDER", "auto")).strip().lower() or "auto"
    if provider == "auto":
        return "tos" if tos_is_configured(env) else "local_only"
    if provider == "tunnel":
        return "local_tunnel"
    return provider


class AssetStorageService:
    """Provider-neutral operations needed by the current asset workflow."""

    def __init__(
        self,
        *,
        environ: Mapping[str, str] | None = None,
        tos_storage_factory: Callable[[], object] | None = None,
    ):
        self._environ = environ
        self._tos_storage_factory = tos_storage_factory
        self._tos_storage_instance: object | None = None

    @property
    def mode(self) -> str:
        return configured_asset_storage_provider(self._environ)

    def _tos_storage(self):
        if self._tos_storage_instance is None:
            try:
                self._tos_storage_instance = (
                    self._tos_storage_factory()
                    if self._tos_storage_factory is not None
                    else TOSStorage(environ=self._environ)
                )
            except TOSStorageError as exc:
                raise AssetStorageError(
                    str(exc),
                    cleanup_key=getattr(exc, "cleanup_key", None),
                ) from exc
        return self._tos_storage_instance

    @staticmethod
    def _raise_provider_error(exc: Exception):
        if isinstance(exc, AssetStorageError):
            raise exc
        if isinstance(exc, TOSStorageError):
            raise AssetStorageError(
                str(exc),
                cleanup_key=getattr(exc, "cleanup_key", None),
            ) from exc
        raise exc

    def health(self, *, live: bool = False) -> dict:
        """Return the public storage readiness shape used by the app."""
        mode = self.mode
        env = os.environ if self._environ is None else self._environ
        if mode == "tos":
            try:
                config = TOSConfig.from_env(env)
                missing = config.missing_fields()
            except TOSStorageError as exc:
                return {
                    "mode": mode,
                    "configured": False,
                    "ready": False,
                    "message": str(exc),
                    "check": "configuration",
                }
            if missing:
                return {
                    "mode": mode,
                    "configured": False,
                    "ready": False,
                    "message": "TOS 配置不完整，缺少：" + "、".join(missing),
                    "check": "configuration",
                }
            if (
                self._tos_storage_factory is None
                and not tos_sdk_is_available()
            ):
                return {
                    "mode": mode,
                    "configured": True,
                    "ready": False,
                    "message": (
                        "当前 Python 缺少官方 TOS SDK，请使用项目 .venv "
                        "或安装 tos==2.9.0"
                    ),
                    "check": "runtime",
                }
            if live:
                try:
                    checked = self._tos_storage().health_check()
                except (AssetStorageError, TOSStorageError) as exc:
                    return {
                        "mode": mode,
                        "configured": True,
                        "ready": False,
                        "message": str(exc),
                        "check": "cloud",
                    }
                return {
                    "mode": mode,
                    "configured": True,
                    "ready": bool(checked.get("ok")),
                    "message": checked.get("message", "TOS 健康检查完成"),
                    "check": "cloud",
                }
            return {
                "mode": mode,
                "configured": True,
                "ready": True,
                "message": "TOS 配置已就绪，上传时将验证私有桶",
                "check": "configuration",
            }
        if mode == "local_tunnel":
            ready = str(env.get("VOLCENGINE_ASSET_BASE_URL", "")).strip().startswith("https://")
            return {
                "mode": mode,
                "configured": ready,
                "ready": ready,
                "message": "临时素材隧道已就绪" if ready else "临时素材隧道尚未启动",
                "check": "runtime",
            }
        if mode == "local_only":
            return {
                "mode": mode,
                "configured": True,
                "ready": False,
                "message": "本机安全模式已启动；未开启公网素材交付，真实视频生成前请配置 TOS",
                "check": "configuration",
            }
        return {
            "mode": mode,
            "configured": False,
            "ready": False,
            "message": f"无法识别的素材存储模式：{mode}",
            "check": "configuration",
        }

    def upload_public_image(
        self,
        raw: bytes,
        *,
        store_id: int,
        kind: str,
        extension: str,
    ) -> dict:
        """Upload a scene/product image and return provider-neutral metadata."""
        normalized_kind = str(kind or "").strip().lower()
        normalized_extension = str(extension or "").strip().lower().lstrip(".")
        if normalized_extension == "jpeg":
            normalized_extension = "jpg"
        if normalized_kind not in PUBLIC_ASSET_KINDS:
            raise AssetStorageError("云端素材存储只接收场景图和产品图")
        if self.mode != "tos":
            raise AssetStorageError(f"素材存储模式 {self.mode} 未启用云端上传")
        content_type = IMAGE_CONTENT_TYPES.get(normalized_extension)
        if not content_type:
            raise AssetStorageError("云端图片只支持 JPG、PNG 或 WebP")
        try:
            object_key = build_object_key(
                store_id,
                normalized_kind,
                normalized_extension,
                environ=self._environ,
            )
            metadata = self._tos_storage().upload_bytes(raw, object_key, content_type)
        except (TOSStorageError, AssetStorageError) as exc:
            self._raise_provider_error(exc)
        return {
            "storage_provider": "tos",
            "storage_status": "ready",
            "storage_key": metadata["key"],
            "storage_etag": metadata.get("etag", ""),
            "storage_size": metadata.get("size", len(raw)),
            "storage_content_type": metadata.get("content_type", content_type),
        }

    def signed_reference_for_asset(self, asset: dict) -> str | None:
        """Create a fresh temporary reference for a ready TOS asset."""
        if asset.get("storage_provider") != "tos":
            return None
        object_key = str(asset.get("storage_key", "") or "").strip()
        if not object_key:
            raise AssetStorageError("云端素材标识缺失，无法生成临时地址")
        try:
            return self._tos_storage().sign_get_url(object_key)
        except (TOSStorageError, AssetStorageError) as exc:
            self._raise_provider_error(exc)

    def delete_asset(self, asset: dict) -> bool:
        """Delete the cloud copy for an asset; local deletion stays with the app."""
        if asset.get("storage_provider") != "tos":
            return False
        object_key = str(asset.get("storage_key", "") or "").strip()
        if not object_key:
            raise AssetStorageError("云端素材标识缺失，无法确认删除")
        try:
            self._tos_storage().delete_object(object_key)
        except (TOSStorageError, AssetStorageError) as exc:
            self._raise_provider_error(exc)
        return True


def signed_reference_for_asset(asset: dict) -> str | None:
    """Default runtime signing entry used by the delivery layer."""
    return AssetStorageService().signed_reference_for_asset(asset)
