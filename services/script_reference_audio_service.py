"""Validate per-script reference audio without pretending models consume it."""

from __future__ import annotations

import base64
import binascii
import re


MAX_REFERENCE_AUDIO_BYTES = 15 * 1024 * 1024
REFERENCE_AUDIO_PURPOSES = {"voice_style", "music_mood", "rhythm"}

_MIME_FORMATS = {
    "audio/mpeg": ("mp3", "audio/mpeg"),
    "audio/mp3": ("mp3", "audio/mpeg"),
    "audio/wav": ("wav", "audio/wav"),
    "audio/x-wav": ("wav", "audio/wav"),
    "audio/wave": ("wav", "audio/wav"),
    "audio/mp4": ("m4a", "audio/mp4"),
    "audio/x-m4a": ("m4a", "audio/mp4"),
    "audio/m4a": ("m4a", "audio/mp4"),
    "audio/aac": ("aac", "audio/aac"),
    "audio/x-aac": ("aac", "audio/aac"),
}
_DATA_URL_RE = re.compile(
    r"^data:(?P<mime>audio/[A-Za-z0-9.+-]+);base64,(?P<data>.+)$",
    re.DOTALL,
)


def _looks_like_audio(raw: bytes, extension: str) -> bool:
    if extension == "wav":
        return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"
    if extension == "mp3":
        return raw.startswith(b"ID3") or (
            len(raw) >= 2 and raw[0] == 0xFF and raw[1] & 0xE0 == 0xE0
        )
    if extension == "m4a":
        return len(raw) >= 12 and raw[4:8] == b"ftyp"
    if extension == "aac":
        return len(raw) >= 2 and raw[0] == 0xFF and raw[1] & 0xF6 == 0xF0
    return False


def decode_reference_audio(data_url, *, max_bytes=MAX_REFERENCE_AUDIO_BYTES):
    """Return validated bytes, extension, and canonical MIME type."""
    match = _DATA_URL_RE.match(str(data_url or "").strip())
    if not match:
        raise ValueError("参考音频仅支持 MP3、WAV、M4A 或 AAC")
    mime = match.group("mime").lower()
    audio_format = _MIME_FORMATS.get(mime)
    if not audio_format:
        raise ValueError("参考音频仅支持 MP3、WAV、M4A 或 AAC")
    try:
        raw = base64.b64decode(match.group("data"), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("参考音频内容无法读取") from exc
    if not raw:
        raise ValueError("参考音频不能为空")
    if len(raw) > max_bytes:
        raise ValueError(
            f"单段参考音频不能超过 {max_bytes // 1024 // 1024}MB"
        )
    extension, canonical_mime = audio_format
    if not _looks_like_audio(raw, extension):
        raise ValueError("参考音频格式与文件内容不一致")
    return raw, extension, canonical_mime


def normalize_reference_audio(value):
    if value in (None, ""):
        return None
    if not isinstance(value, dict):
        raise ValueError("参考音频格式无效")
    data_url = str(value.get("data_url") or value.get("audio_data") or "").strip()
    if not data_url:
        return None
    purpose = str(value.get("purpose") or "voice_style").strip().lower()
    if purpose not in REFERENCE_AUDIO_PURPOSES:
        raise ValueError("请选择有效的参考音频用途")
    name = str(value.get("name") or "参考音频").strip()[:160] or "参考音频"
    raw, extension, mime_type = decode_reference_audio(data_url)
    return {
        "name": name,
        "purpose": purpose,
        "mime_type": mime_type,
        "extension": extension,
        "size_bytes": len(raw),
        "raw": raw,
    }

