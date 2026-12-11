"""Deliver one authorized role voice to Seedance as reference audio.

The service deliberately does not claim voice cloning.  Seedance receives the
audio in the same video task as ``role=reference_audio``; no second video task
is created and signed TOS URLs are never persisted.
"""

from __future__ import annotations

from pathlib import Path

from services.tos_storage import TOSStorage, TOSStorageError, build_object_key


class VoiceReferenceDeliveryError(RuntimeError):
    pass


def selected_voice_reference(role_references_snapshot):
    """Return the primary uploaded voice without guessing a second speaker."""
    snapshot = (
        role_references_snapshot
        if isinstance(role_references_snapshot, dict) else {}
    )
    for role in snapshot.get("roles") or []:
        if not isinstance(role, dict):
            continue
        voice = role.get("voice_reference")
        if not isinstance(voice, dict) or not voice.get("id"):
            continue
        asset_type = str(
            voice.get("asset_type") or "script_reference_audio"
        ).strip()
        return {
            "record_id": int(voice["id"]),
            "asset_type": asset_type,
            "role_id": str(role.get("role_id") or "staff"),
            "role_label": str(role.get("role_label") or "主要说话人"),
        }
    return None


def deliver_voice_reference(record, *, project_root, storage=None):
    """Upload once to private TOS and return an ephemeral signed input URL."""
    if not isinstance(record, dict) or record.get("status", "normal") != "normal":
        raise VoiceReferenceDeliveryError("参考声音已失效，请重新上传")
    if str(record.get("purpose") or "") != "voice_style":
        raise VoiceReferenceDeliveryError("这段音频不是人物声音参考")
    if record.get("consent_confirmed") is not True:
        raise VoiceReferenceDeliveryError("参考声音缺少有效授权，请重新上传")

    root = Path(project_root).resolve()
    audio_root = (root / "data" / "script-reference-audio").resolve()
    relative_path = str(record.get("file_path") or "").strip()
    source = (root / relative_path).resolve()
    try:
        source.relative_to(audio_root)
    except ValueError as exc:
        raise VoiceReferenceDeliveryError("参考声音文件位置无效") from exc
    if not source.is_file() or source.stat().st_size < 1:
        raise VoiceReferenceDeliveryError("参考声音文件已失效，请重新上传")

    extension = str(record.get("extension") or source.suffix).lower().lstrip(".")
    content_type = str(record.get("mime_type") or "").strip().lower()
    fingerprint = str(record.get("fingerprint") or "").strip().lower()
    token = fingerprint[:32] if len(fingerprint) >= 8 else None
    object_key = str(record.get("tos_object_key") or "").strip()
    cloud = storage or TOSStorage()
    try:
        if not object_key:
            object_key = build_object_key(
                int(record.get("store_id") or 0),
                "voice",
                extension,
                token=token,
            )
            metadata = cloud.upload_bytes(
                source.read_bytes(), object_key, content_type,
            )
        else:
            metadata = cloud.head_object(object_key)
        signed_url = cloud.sign_get_url(object_key)
    except (OSError, TOSStorageError, ValueError) as exc:
        raise VoiceReferenceDeliveryError(
            f"参考声音暂时无法交给视频服务：{str(exc)[:180]}"
        ) from exc

    return {
        "record_id": int(record.get("id") or 0),
        "asset_type": "script_reference_audio",
        "object_key": object_key,
        "signed_url": signed_url,
        "content_type": metadata.get("content_type") or content_type,
        "size": int(metadata.get("size") or source.stat().st_size),
    }


def deliver_voice_asset(record, *, storage=None):
    """Sign a reusable private voice asset without re-uploading it."""
    if not isinstance(record, dict) or record.get("status") != "active":
        raise VoiceReferenceDeliveryError("参考声音已失效，请重新选择")
    if str(record.get("purpose") or "") != "voice_style":
        raise VoiceReferenceDeliveryError("这段音频不是人物声音参考")
    if record.get("consent_confirmed") is not True:
        raise VoiceReferenceDeliveryError("参考声音缺少有效授权，请重新选择")
    if record.get("storage_status") != "ready":
        raise VoiceReferenceDeliveryError("参考声音尚未准备好，请重新上传")
    object_key = str(record.get("storage_key") or "").strip()
    if not object_key:
        raise VoiceReferenceDeliveryError("参考声音云端对象已失效，请重新上传")
    cloud = storage or TOSStorage()
    try:
        metadata = cloud.head_object(object_key)
        signed_url = cloud.sign_get_url(object_key)
    except TOSStorageError as exc:
        raise VoiceReferenceDeliveryError(
            f"参考声音暂时无法交给视频服务：{str(exc)[:180]}"
        ) from exc
    return {
        "record_id": int(record.get("id") or 0),
        "asset_type": "voice_asset",
        "object_key": object_key,
        "signed_url": signed_url,
        "content_type": metadata.get("content_type") or record.get("mime_type"),
        "size": int(metadata.get("size") or record.get("size_bytes") or 0),
    }
