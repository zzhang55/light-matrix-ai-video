"""Shared sanitising for errors returned by external providers."""

from __future__ import annotations

import re
from urllib.parse import quote, urlsplit, urlunsplit


_URL = re.compile(r"https?://[^\s\"'<>\\]+", re.I)
_SIGNED_QUERY_VALUE = re.compile(
    r"(?i)((?:X-Tos-(?:Algorithm|Credential|Date|Expires|SignedHeaders|Signature|Security-Token)|"
    r"Signature|Credential|SecurityToken)=)[^&\s\"']+"
)
_SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)(?:[\"']?(?:x[-_]tos[-_][a-z0-9_-]+|x[-_]amz[-_][a-z0-9_-]+|"
    r"signature|credential|security[-_]?token|session[-_]?token|access[-_]?key(?:[-_]?id)?|"
    r"secret[-_]?key|api[-_]?key|authorization|auth[-_]?token)[\"']?\s*[:=]\s*)"
    r"(?:[\"'][^\"']*[\"']|[^&\s,;}\]]+)"
)
_BEARER_TOKEN = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")


def sanitize_provider_error(
    error: object,
    *,
    secrets_to_hide: tuple[str, ...] = (),
    fallback: str = "供应商请求失败",
    max_length: int = 400,
) -> str:
    """Return a persistable provider error without URLs or credentials."""
    message = str(error or fallback)

    def strip_url_query(match: re.Match[str]) -> str:
        raw = match.group(0)
        try:
            parsed = urlsplit(raw)
            return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
        except ValueError:
            return raw.split("?", 1)[0]

    message = _URL.sub(strip_url_query, message)
    message = _SIGNED_QUERY_VALUE.sub("<redacted>", message)
    message = _BEARER_TOKEN.sub("Bearer <redacted>", message)
    message = _SENSITIVE_ASSIGNMENT.sub("<redacted>", message)
    for secret in sorted((item for item in secrets_to_hide if item), key=len, reverse=True):
        message = message.replace(secret, "<redacted>")
        message = message.replace(quote(secret, safe=""), "<redacted>")
    message = " ".join(message.replace("\x00", "").split())
    return (message or fallback)[:max(1, int(max_length))]
