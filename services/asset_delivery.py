"""Safe local asset delivery and Seedance reference preflight checks."""

from __future__ import annotations

import json
import mimetypes
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlparse

from services.asset_storage_service import (
    AssetStorageError,
    signed_reference_for_asset,
)


PUBLIC_KINDS = {"scene", "product"}
IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
_PREFLIGHT_CACHE = {}
_PREFLIGHT_LOCK = threading.Lock()
_PREFLIGHT_CACHE_SECONDS = 12


def detect_image_extension(raw: bytes) -> str | None:
    """Return a canonical image extension after checking the actual bytes."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return None


def validate_image_bytes(raw: bytes, declared_extension: str | None = None) -> str:
    """Validate image magic bytes and return the canonical extension."""
    actual = detect_image_extension(raw)
    if not actual:
        raise ValueError("图片文件已损坏，或实际内容不是 JPG、PNG、WebP")
    declared = str(declared_extension or "").lower().lstrip(".")
    if declared == "jpeg":
        declared = "jpg"
    if declared and declared != actual:
        raise ValueError("图片扩展名与实际内容不一致，请重新选择原始图片")
    return actual


def local_upload_path(asset_url: str, uploads_dir: Path) -> Path | None:
    """Resolve a stored upload URL without allowing nested or escaped paths."""
    path = urlparse(str(asset_url or "")).path
    prefix = "/data/uploads/"
    if not path.startswith(prefix):
        return None
    relative = path[len(prefix):]
    if not relative or "/" in relative or "\\" in relative:
        return None
    suffix = Path(relative).suffix.lower().lstrip(".")
    if suffix not in IMAGE_EXTENSIONS:
        return None
    base = uploads_dir.resolve()
    candidate = (base / relative).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        return None
    return candidate


def _read_assets(db_file: Path) -> list[dict]:
    try:
        data = json.loads(db_file.read_text("utf-8"))
    except (OSError, ValueError, TypeError):
        return []
    assets = data.get("assets", [])
    return assets if isinstance(assets, list) else []


def resolve_public_asset_path(request_path: str, db_file: Path, uploads_dir: Path) -> Path | None:
    """Resolve an HTTP path only when it belongs to an active scene/product record."""
    request_path = urlparse(str(request_path or "")).path
    for asset in _read_assets(db_file):
        if asset.get("kind") not in PUBLIC_KINDS:
            continue
        if asset.get("status", "normal") not in ("normal", "active"):
            continue
        if urlparse(str(asset.get("url", ""))).path != request_path:
            continue
        candidate = local_upload_path(asset.get("url", ""), uploads_dir)
        if candidate and candidate.is_file():
            return candidate
    return None


def remove_local_upload(asset: dict, uploads_dir: Path) -> bool:
    """Delete only a file proven to live directly inside data/uploads."""
    candidate = local_upload_path(asset.get("url", ""), uploads_dir)
    if not candidate:
        return False
    candidate.unlink(missing_ok=True)
    return True


def reference_for_asset(asset: dict | None, asset_base_url: str = "") -> str | None:
    """Build the cloud reference without persisting a temporary tunnel domain."""
    if not asset:
        return None
    asset_id = str(asset.get("volcengine_asset_id", "") or "").strip()
    if asset_id:
        return asset_id if asset_id.startswith("asset://") else f"asset://{asset_id}"
    if asset.get("kind") in PUBLIC_KINDS and asset.get("storage_provider") == "tos":
        if asset.get("storage_status") != "ready":
            return None
        return signed_reference_for_asset(asset)
    public_url = str(asset.get("public_url", "") or "").strip()
    if public_url.startswith("https://"):
        return public_url
    if asset.get("kind") not in PUBLIC_KINDS:
        return None
    base = str(asset_base_url or "").strip().rstrip("/")
    path = urlparse(str(asset.get("url", ""))).path
    if not base.startswith("https://") or not path.startswith("/data/uploads/"):
        return None
    return f"{base}/{quote(path.lstrip('/'), safe='/')}"


def _preflight_uncached(reference: str, timeout: float) -> dict:
    if reference.startswith("asset://"):
        return {"ready": True, "message": "火山素材已绑定", "content_type": "asset/id"}
    if not reference.startswith("https://"):
        return {"ready": False, "message": "公网素材地址必须使用 HTTPS", "content_type": ""}
    request = urllib.request.Request(
        reference,
        headers={"Range": "bytes=0-511", "User-Agent": "LightMatrix-Asset-Preflight/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200) or 200)
            content_type = str(response.headers.get("Content-Type", "")).split(";", 1)[0].strip().lower()
            raw = response.read(512)
        if status < 200 or status >= 300:
            return {"ready": False, "message": f"公网图片返回 HTTP {status}", "content_type": content_type}
        if not content_type.startswith("image/"):
            return {"ready": False, "message": "公网地址返回的不是图片", "content_type": content_type}
        if not detect_image_extension(raw):
            return {"ready": False, "message": "公网图片内容无法识别", "content_type": content_type}
        return {"ready": True, "message": "可用于视频生成", "content_type": content_type}
    except urllib.error.HTTPError as exc:
        return {"ready": False, "message": f"公网图片返回 HTTP {exc.code}", "content_type": ""}
    except (urllib.error.URLError, TimeoutError, OSError):
        return {"ready": False, "message": "公网图片通道不可用，请检查网络或重新启动系统", "content_type": ""}


def preflight_reference(reference: str, timeout: float = 4, use_cache: bool = True) -> dict:
    """Check that a cloud reference is reachable and contains real image bytes."""
    now = time.monotonic()
    if use_cache:
        with _PREFLIGHT_LOCK:
            cached = _PREFLIGHT_CACHE.get(reference)
            if cached and now - cached[0] < _PREFLIGHT_CACHE_SECONDS:
                return dict(cached[1])
    result = _preflight_uncached(reference, timeout)
    if use_cache:
        with _PREFLIGHT_LOCK:
            _PREFLIGHT_CACHE[reference] = (now, dict(result))
    return result


def clear_preflight_cache() -> None:
    with _PREFLIGHT_LOCK:
        _PREFLIGHT_CACHE.clear()


def delivery_for_asset(
    asset: dict | None,
    asset_base_url: str,
    uploads_dir: Path,
    *,
    live_check: bool = False,
    timeout: float = 4,
    resolve_reference: bool = True,
) -> dict:
    """Return the single delivery status shape used by API, billing checks, and UI."""
    if not asset:
        return {"method": "missing", "reference": None, "ready": False, "message": "素材不存在"}
    if asset.get("status", "normal") not in ("normal", "active"):
        return {"method": "unavailable", "reference": None, "ready": False, "message": "素材正在清理，暂时不能用于生成"}
    asset_id = str(asset.get("volcengine_asset_id", "") or "").strip()
    if asset_id:
        reference = asset_id if asset_id.startswith("asset://") else f"asset://{asset_id}"
        return {"method": "asset_id", "reference": reference, "ready": True, "message": "火山素材已绑定"}
    if asset.get("kind") == "person":
        return {"method": "portrait_verification", "reference": None, "ready": False, "message": "需要完成真人认证并绑定火山 Asset ID"}
    if asset.get("kind") not in PUBLIC_KINDS:
        return {"method": "unsupported", "reference": None, "ready": False, "message": "该素材类型不能作为视频参考图"}
    if asset.get("storage_provider") == "tos":
        status = str(asset.get("storage_status", "") or "").strip()
        if status != "ready":
            messages = {
                "uploading": "图片正在同步到云端，请稍候",
                "error": str(asset.get("storage_error", "") or "图片同步到云端失败，请重新上传"),
                "delete_pending": "图片正在清理，暂时不能用于生成",
            }
            return {
                "method": "tos_private",
                "reference": None,
                "ready": False,
                "message": messages.get(status, "云端图片尚未准备好"),
            }
        if not str(asset.get("storage_key", "") or "").strip():
            return {
                "method": "tos_private",
                "reference": None,
                "ready": False,
                "message": "云端图片标识缺失，请重新上传",
            }
        if not resolve_reference:
            return {
                "method": "tos_private",
                "reference": None,
                "ready": True,
                "message": "云端图片已就绪，生成时会创建临时访问地址",
            }
        try:
            reference = reference_for_asset(asset, asset_base_url)
        except AssetStorageError as exc:
            return {
                "method": "tos_private",
                "reference": None,
                "ready": False,
                "message": str(exc),
            }
        if not reference:
            return {
                "method": "tos_private",
                "reference": None,
                "ready": False,
                "message": "云端图片签名地址暂时无法生成",
            }
        if live_check:
            checked = preflight_reference(reference, timeout=timeout)
            if not checked.get("ready"):
                checked["message"] = "云端图片暂时无法读取：" + str(checked.get("message") or "请稍后重试")
            return {"method": "tos_private", "reference": reference, **checked}
        return {
            "method": "tos_private",
            "reference": reference,
            "ready": True,
            "message": "云端图片已就绪，生成前会再次检查",
        }
    reference = reference_for_asset(asset, asset_base_url)
    if not str(asset.get("public_url", "") or "").strip():
        local_path = local_upload_path(asset.get("url", ""), uploads_dir)
        if not local_path or not local_path.is_file():
            return {"method": "local_tunnel", "reference": reference, "ready": False, "message": "本地图片文件不存在"}
    method = "manual_https" if str(asset.get("public_url", "") or "").strip() else "local_tunnel"
    if not reference:
        return {"method": method, "reference": None, "ready": False, "message": "公网图片通道尚未启动"}
    if live_check:
        checked = preflight_reference(reference, timeout=timeout)
        return {"method": method, "reference": reference, **checked}
    return {"method": method, "reference": reference, "ready": True, "message": "已接入，生成前会再次检查"}


def delivery_for_asset_bindings(
    bindings,
    assets,
    *,
    store_id,
    asset_base_url,
    uploads_dir,
    live_check=False,
    timeout=4,
):
    """Check every ordered dynamic reference instead of one asset per kind."""
    rows = (
        bindings.get("bindings")
        if isinstance(bindings, dict)
        and isinstance(bindings.get("bindings"), list)
        else []
    )
    assets_by_id = {
        int(asset.get("id") or 0): asset
        for asset in assets
        if isinstance(asset, dict)
        and int(asset.get("store_id") or 0) == int(store_id)
    }
    checks = []
    for expected_index, row in enumerate(rows, 1):
        try:
            asset_id = int(row.get("asset_id") or 0)
            reference_index = int(
                row.get("reference_index") or expected_index
            )
        except (TypeError, ValueError):
            asset_id = 0
            reference_index = expected_index
        asset = assets_by_id.get(asset_id)
        delivery = delivery_for_asset(
            asset,
            asset_base_url,
            uploads_dir,
            live_check=live_check,
            timeout=timeout,
        )
        checks.append({
            "reference_index": reference_index,
            "requirement_id": str(
                row.get("requirement_id") or ""
            ).strip(),
            "kind": (asset or {}).get("kind") or row.get("kind") or "",
            "label": (
                str(row.get("label") or "").strip()
                or f"参考图 {reference_index}"
            ),
            "asset_id": asset_id or None,
            "asset_name": (asset or {}).get("name", ""),
            "ready": bool(delivery.get("ready")),
            "message": delivery.get("message", ""),
            "delivery_method": delivery.get("method", ""),
        })
    return {
        "ready": bool(checks) and all(
            item.get("ready") for item in checks
        ),
        "checks": checks,
    }


def content_type_for(path: Path) -> str:
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"
