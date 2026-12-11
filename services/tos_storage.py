"""Small, testable wrapper around the official Volcengine TOS Python SDK.

The SDK is imported lazily so the rest of the application can still start in
local-tunnel mode, and unit tests can use a fake client without installing the
third-party package.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib
import os
import re
import secrets
from typing import Callable, Mapping

from services.provider_errors import sanitize_provider_error as sanitize_error


DEFAULT_OBJECT_PREFIX = "trial-assets"
DEFAULT_SIGNED_URL_TTL_SECONDS = 24 * 60 * 60
MIN_SIGNED_URL_TTL_SECONDS = 60
MAX_SIGNED_URL_TTL_SECONDS = 7 * 24 * 60 * 60
SUPPORTED_IMAGE_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
SUPPORTED_IMAGE_EXTENSIONS = {"jpg", "png", "webp"}
SUPPORTED_AUDIO_CONTENT_TYPES = {
    "audio/mpeg", "audio/wav", "audio/mp4", "audio/aac",
}
SUPPORTED_AUDIO_EXTENSIONS = {"mp3", "wav", "m4a", "aac"}
SUPPORTED_MEDIA_CONTENT_TYPES = (
    SUPPORTED_IMAGE_CONTENT_TYPES | SUPPORTED_AUDIO_CONTENT_TYPES
)

_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


class TOSStorageError(RuntimeError):
    """A safe, user-displayable TOS storage failure."""

    def __init__(self, message: str, *, cleanup_key: str | None = None):
        super().__init__(message)
        # When upload succeeded but rollback deletion did not, callers need the
        # stable object key so they can persist a delete_pending record.  This
        # is never a signed URL or credential.
        self.cleanup_key = cleanup_key


@dataclass(frozen=True)
class TOSConfig:
    endpoint: str
    region: str
    bucket: str
    access_key: str = field(repr=False)
    secret_key: str = field(repr=False)
    object_prefix: str = DEFAULT_OBJECT_PREFIX
    signed_url_ttl_seconds: int = DEFAULT_SIGNED_URL_TTL_SECONDS

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "TOSConfig":
        env = os.environ if environ is None else environ
        ttl_raw = str(env.get("TOS_SIGNED_URL_TTL_SECONDS", DEFAULT_SIGNED_URL_TTL_SECONDS)).strip()
        try:
            ttl = int(ttl_raw)
        except (TypeError, ValueError) as exc:
            raise TOSStorageError("TOS_SIGNED_URL_TTL_SECONDS 必须是整数秒数") from exc
        if not MIN_SIGNED_URL_TTL_SECONDS <= ttl <= MAX_SIGNED_URL_TTL_SECONDS:
            raise TOSStorageError(
                f"TOS_SIGNED_URL_TTL_SECONDS 必须在 {MIN_SIGNED_URL_TTL_SECONDS} 到 "
                f"{MAX_SIGNED_URL_TTL_SECONDS} 秒之间"
            )
        return cls(
            endpoint=str(env.get("TOS_ENDPOINT", "")).strip().rstrip("/"),
            region=str(env.get("TOS_REGION", "")).strip(),
            bucket=str(env.get("TOS_BUCKET", "")).strip(),
            access_key=str(env.get("TOS_ACCESS_KEY", "")).strip(),
            secret_key=str(env.get("TOS_SECRET_KEY", "")).strip(),
            object_prefix=_normalize_prefix(str(env.get("TOS_OBJECT_PREFIX", DEFAULT_OBJECT_PREFIX))),
            signed_url_ttl_seconds=ttl,
        )

    def missing_fields(self) -> list[str]:
        fields = {
            "TOS_ENDPOINT": self.endpoint,
            "TOS_REGION": self.region,
            "TOS_BUCKET": self.bucket,
            "TOS_ACCESS_KEY": self.access_key,
            "TOS_SECRET_KEY": self.secret_key,
        }
        return [name for name, value in fields.items() if not value]

    def require_complete(self) -> None:
        missing = self.missing_fields()
        if missing:
            raise TOSStorageError("TOS 配置不完整，缺少：" + "、".join(missing))


def _normalize_prefix(value: str) -> str:
    prefix = str(value or DEFAULT_OBJECT_PREFIX).strip().strip("/")
    parts = prefix.split("/") if prefix else []
    if not parts or any(part in (".", "..") or not _SAFE_SEGMENT.fullmatch(part) for part in parts):
        raise TOSStorageError("TOS_OBJECT_PREFIX 只能包含安全的字母、数字、点、下划线、连字符和目录分隔符")
    return "/".join(parts)


def is_configured(environ: Mapping[str, str] | None = None) -> bool:
    """Return whether every required TOS setting is present and valid."""
    try:
        return not TOSConfig.from_env(environ).missing_fields()
    except TOSStorageError:
        return False


def sdk_is_available() -> bool:
    """Return whether the active Python interpreter can load the TOS SDK."""
    try:
        importlib.import_module("tos")
    except ImportError:
        return False
    return True


def build_object_key(
    store_id: int,
    kind: str,
    extension: str,
    *,
    prefix: str | None = None,
    token: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """Build a random, store-scoped object key for supported reference media."""
    try:
        normalized_store_id = int(store_id)
    except (TypeError, ValueError) as exc:
        raise TOSStorageError("门店 ID 必须是正整数") from exc
    if isinstance(store_id, bool) or normalized_store_id <= 0:
        raise TOSStorageError("门店 ID 必须是正整数")

    normalized_kind = str(kind or "").strip().lower()
    if normalized_kind not in {"scene", "product", "voice"}:
        raise TOSStorageError("TOS 只接收场景图、产品图和参考声音")

    normalized_extension = str(extension or "").strip().lower().lstrip(".")
    if normalized_extension == "jpeg":
        normalized_extension = "jpg"
    allowed_extensions = (
        SUPPORTED_AUDIO_EXTENSIONS
        if normalized_kind == "voice" else
        SUPPORTED_IMAGE_EXTENSIONS
    )
    if normalized_extension not in allowed_extensions:
        message = (
            "TOS 参考声音只支持 MP3、WAV、M4A 或 AAC"
            if normalized_kind == "voice" else
            "TOS 图片只支持 JPG、PNG 或 WebP"
        )
        raise TOSStorageError(message)

    env = os.environ if environ is None else environ
    normalized_prefix = _normalize_prefix(
        prefix if prefix is not None else str(env.get("TOS_OBJECT_PREFIX", DEFAULT_OBJECT_PREFIX))
    )
    object_token = token or secrets.token_hex(16)
    if not _SAFE_TOKEN.fullmatch(object_token):
        raise TOSStorageError("TOS 对象随机标识格式不正确")
    return (
        f"{normalized_prefix}/store-{normalized_store_id}/{normalized_kind}/"
        f"{object_token}.{normalized_extension}"
    )


def _attribute(output: object, *names: str):
    for name in names:
        if isinstance(output, Mapping) and name in output:
            return output[name]
        if hasattr(output, name):
            return getattr(output, name)
    return None


def _validate_object_key(object_key: str) -> str:
    key = str(object_key or "").strip()
    if not key or key.startswith("/") or "\\" in key:
        raise TOSStorageError("TOS 对象标识格式不正确")
    if any(part in ("", ".", "..") for part in key.split("/")):
        raise TOSStorageError("TOS 对象标识格式不正确")
    return key


class TOSStorage:
    """Lazy official-SDK adapter used by the asset-delivery boundary."""

    def __init__(
        self,
        config: TOSConfig | None = None,
        *,
        environ: Mapping[str, str] | None = None,
        client_factory: Callable[[TOSConfig], object] | None = None,
        http_method_get: object | None = None,
    ):
        self.config = config or TOSConfig.from_env(environ)
        self._client_factory = client_factory
        self._http_method_get = http_method_get
        self._client_instance: object | None = None

    def _safe_message(self, error: object) -> str:
        return sanitize_error(
            error,
            secrets_to_hide=(self.config.access_key, self.config.secret_key),
        )

    def _default_client(self) -> object:
        try:
            tos = importlib.import_module("tos")
        except ImportError as exc:
            raise TOSStorageError("缺少官方 TOS Python SDK，请先安装 tos==2.9.0") from exc
        if self._http_method_get is None:
            self._http_method_get = tos.HttpMethodType.Http_Method_Get
        return tos.TosClientV2(
            self.config.access_key,
            self.config.secret_key,
            self.config.endpoint,
            self.config.region,
            max_retry_count=2,
            connection_time=10,
            socket_timeout=30,
            enable_crc=True,
        )

    def _client(self) -> object:
        self.config.require_complete()
        if self._client_instance is None:
            try:
                self._client_instance = (
                    self._client_factory(self.config)
                    if self._client_factory is not None
                    else self._default_client()
                )
            except TOSStorageError:
                raise
            except Exception as exc:
                raise TOSStorageError("TOS 客户端初始化失败：" + self._safe_message(exc)) from exc
        return self._client_instance

    def head_object(self, object_key: str) -> dict:
        key = _validate_object_key(object_key)
        try:
            output = self._client().head_object(bucket=self.config.bucket, key=key)
        except Exception as exc:
            if isinstance(exc, TOSStorageError):
                raise
            raise TOSStorageError("TOS 对象检查失败：" + self._safe_message(exc)) from exc
        content_length = _attribute(output, "content_length", "contentLength", "size")
        content_type = str(_attribute(output, "content_type", "contentType") or "").split(";", 1)[0].strip().lower()
        etag = str(_attribute(output, "etag", "e_tag", "ETag") or "").strip().strip('"')
        try:
            size = int(content_length)
        except (TypeError, ValueError) as exc:
            raise TOSStorageError("TOS 对象检查失败：云端未返回有效文件大小") from exc
        return {"key": key, "size": size, "content_type": content_type, "etag": etag}

    def upload_bytes(self, raw: bytes, object_key: str, content_type: str) -> dict:
        if not isinstance(raw, (bytes, bytearray, memoryview)) or not raw:
            raise TOSStorageError("待上传的素材内容为空或格式不正确")
        body = bytes(raw)
        key = _validate_object_key(object_key)
        normalized_content_type = str(content_type or "").split(";", 1)[0].strip().lower()
        if normalized_content_type not in SUPPORTED_MEDIA_CONTENT_TYPES:
            raise TOSStorageError(
                "TOS 素材 Content-Type 只支持 JPG、PNG、WebP、"
                "MP3、WAV、M4A 或 AAC"
            )

        # Once put_object has been invoked its result is uncertain until the
        # response is received.  A timeout can happen after TOS has already
        # persisted the object, so every exception after invocation must try
        # an idempotent delete instead of assuming that no object exists.
        upload_attempted = False
        try:
            client = self._client()
            upload_attempted = True
            client.put_object(
                bucket=self.config.bucket,
                key=key,
                content=body,
                content_type=normalized_content_type,
            )
            metadata = self.head_object(key)
            if metadata["size"] != len(body):
                raise TOSStorageError("TOS 上传校验失败：云端文件大小不一致")
            if metadata["content_type"] != normalized_content_type:
                raise TOSStorageError("TOS 上传校验失败：云端素材类型不一致")
            if not metadata["etag"]:
                raise TOSStorageError("TOS 上传校验失败：云端未返回对象 ETag")
            return metadata
        except TOSStorageError as exc:
            if upload_attempted:
                cleanup_error = self._rollback_delete_error(key)
                if cleanup_error:
                    raise TOSStorageError(
                        f"{exc}；云端回滚删除失败，已转入待清理状态：{cleanup_error}",
                        cleanup_key=key,
                    ) from exc
            raise
        except Exception as exc:
            if upload_attempted:
                cleanup_error = self._rollback_delete_error(key)
                if cleanup_error:
                    raise TOSStorageError(
                        "TOS 上传失败：" + self._safe_message(exc)
                        + "；云端回滚删除失败，已转入待清理状态：" + cleanup_error,
                        cleanup_key=key,
                    ) from exc
            raise TOSStorageError("TOS 上传失败：" + self._safe_message(exc)) from exc

    def _rollback_delete_error(self, object_key: str) -> str:
        try:
            self._client().delete_object(bucket=self.config.bucket, key=object_key)
            return ""
        except Exception as exc:
            return self._safe_message(exc)

    def sign_get_url(self, object_key: str, *, expires: int | None = None) -> str:
        key = _validate_object_key(object_key)
        ttl = self.config.signed_url_ttl_seconds if expires is None else int(expires)
        if not MIN_SIGNED_URL_TTL_SECONDS <= ttl <= MAX_SIGNED_URL_TTL_SECONDS:
            raise TOSStorageError(
                f"签名地址有效期必须在 {MIN_SIGNED_URL_TTL_SECONDS} 到 "
                f"{MAX_SIGNED_URL_TTL_SECONDS} 秒之间"
            )
        client = self._client()
        http_method = self._http_method_get
        if http_method is None:
            # Fake clients do not need the SDK enum. The official client path
            # sets this value while lazily importing the SDK.
            http_method = "GET"
        try:
            output = client.pre_signed_url(
                http_method=http_method,
                bucket=self.config.bucket,
                key=key,
                expires=ttl,
            )
            signed_url = str(_attribute(output, "signed_url", "url") or "").strip()
        except Exception as exc:
            raise TOSStorageError("TOS 签名地址生成失败：" + self._safe_message(exc)) from exc
        if not signed_url.startswith("https://"):
            raise TOSStorageError("TOS 签名地址生成失败：未返回有效的 HTTPS 地址")
        return signed_url

    def delete_object(self, object_key: str) -> bool:
        key = _validate_object_key(object_key)
        try:
            self._client().delete_object(bucket=self.config.bucket, key=key)
            return True
        except Exception as exc:
            if isinstance(exc, TOSStorageError):
                raise
            raise TOSStorageError("TOS 对象删除失败：" + self._safe_message(exc)) from exc

    def health_check(self) -> dict:
        if self.config.missing_fields():
            return {
                "ok": False,
                "provider": "tos",
                "message": "TOS 配置不完整，缺少：" + "、".join(self.config.missing_fields()),
            }
        try:
            self._client().head_bucket(bucket=self.config.bucket)
            return {"ok": True, "provider": "tos", "message": "TOS 私有桶连接正常"}
        except Exception as exc:
            return {
                "ok": False,
                "provider": "tos",
                "message": "TOS 健康检查失败：" + self._safe_message(exc),
            }


def upload_bytes(
    raw: bytes,
    object_key: str,
    content_type: str,
    *,
    environ: Mapping[str, str] | None = None,
    client_factory: Callable[[TOSConfig], object] | None = None,
) -> dict:
    return TOSStorage(environ=environ, client_factory=client_factory).upload_bytes(raw, object_key, content_type)


def sign_get_url(
    object_key: str,
    *,
    expires: int | None = None,
    environ: Mapping[str, str] | None = None,
    client_factory: Callable[[TOSConfig], object] | None = None,
    http_method_get: object | None = None,
) -> str:
    return TOSStorage(
        environ=environ,
        client_factory=client_factory,
        http_method_get=http_method_get,
    ).sign_get_url(object_key, expires=expires)


def delete_object(
    object_key: str,
    *,
    environ: Mapping[str, str] | None = None,
    client_factory: Callable[[TOSConfig], object] | None = None,
) -> bool:
    return TOSStorage(environ=environ, client_factory=client_factory).delete_object(object_key)


def health_check(
    *,
    environ: Mapping[str, str] | None = None,
    client_factory: Callable[[TOSConfig], object] | None = None,
) -> dict:
    try:
        storage = TOSStorage(environ=environ, client_factory=client_factory)
    except TOSStorageError as exc:
        return {"ok": False, "provider": "tos", "message": sanitize_error(exc)}
    return storage.health_check()
