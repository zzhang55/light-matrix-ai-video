"""Reliable, observable OpenAI-compatible client for the text-generation flow."""

import json
import os
import random
import socket
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path


_LOCAL = threading.local()
_CIRCUIT_LOCK = threading.Lock()
_FAILURE_TIMESTAMPS = []
_CIRCUIT_OPEN_UNTIL = 0.0
_SEMAPHORE = None
_SEMAPHORE_LIMIT = None


class LLMCallError(RuntimeError):
    """A safe, user-displayable text-model failure with diagnostic metadata."""

    def __init__(self, message, category, retryable=False, metadata=None):
        super().__init__(message)
        self.category = category
        self.retryable = retryable
        self.metadata = metadata or {}


def _load_local_env():
    """Load local settings for direct `python3 server.py` launches."""
    env_file = Path(__file__).resolve().parents[1] / ".env"
    if not env_file.exists():
        return
    for raw_line in env_file.read_text("utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or key in os.environ:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ[key] = value


_load_local_env()


def _positive_int(name, default, minimum=1, maximum=None):
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError:
        value = default
    value = max(minimum, value)
    return min(value, maximum) if maximum else value


def config():
    """Return text-model settings without ever exposing the API key."""
    provider = os.environ.get("TEXT_LLM_PROVIDER", "volcengine").strip().lower() or "volcengine"
    api_key = os.environ.get("TEXT_LLM_API_KEY", "").strip()
    base_url = os.environ.get("TEXT_LLM_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3").strip()
    model = os.environ.get("TEXT_LLM_MODEL", "doubao-seed-2-0-lite-260215").strip()
    return {
        "provider": provider,
        "api_key": api_key,
        "base_url": base_url.rstrip("/"),
        "model": model,
        # Short-form marketing copy does not need the model's long reasoning path.
        "thinking_type": os.environ.get("TEXT_LLM_THINKING_TYPE", "disabled").strip().lower(),
        # This is deliberately much lower than the old 55-second silent wait.
        "timeout_seconds": _positive_int("TEXT_LLM_TIMEOUT_SECONDS", 12, 3, 60),
        "max_attempts": _positive_int("TEXT_LLM_MAX_ATTEMPTS", 2, 1, 2),
        "retry_base_delay_ms": _positive_int("TEXT_LLM_RETRY_BASE_DELAY_MS", 800, 100, 5000),
        "max_concurrency": _positive_int("TEXT_LLM_MAX_CONCURRENCY", 3, 1, 8),
        "circuit_failure_limit": _positive_int("TEXT_LLM_CIRCUIT_BREAKER_FAILURES", 3, 1, 10),
        "circuit_window_seconds": _positive_int("TEXT_LLM_CIRCUIT_BREAKER_WINDOW_SECONDS", 120, 10, 600),
        "circuit_open_seconds": _positive_int("TEXT_LLM_CIRCUIT_BREAKER_OPEN_SECONDS", 60, 10, 600),
    }


def _safe_settings(settings):
    return {key: settings[key] for key in ("provider", "base_url", "model", "thinking_type", "timeout_seconds", "max_attempts")}


def _semaphore(settings):
    global _SEMAPHORE, _SEMAPHORE_LIMIT
    with _CIRCUIT_LOCK:
        if _SEMAPHORE is None or _SEMAPHORE_LIMIT != settings["max_concurrency"]:
            _SEMAPHORE = threading.BoundedSemaphore(settings["max_concurrency"])
            _SEMAPHORE_LIMIT = settings["max_concurrency"]
        return _SEMAPHORE


def _circuit_open(settings):
    with _CIRCUIT_LOCK:
        return _CIRCUIT_OPEN_UNTIL > time.monotonic()


def _record_recoverable_failure(settings):
    global _CIRCUIT_OPEN_UNTIL
    now_monotonic = time.monotonic()
    with _CIRCUIT_LOCK:
        _FAILURE_TIMESTAMPS[:] = [item for item in _FAILURE_TIMESTAMPS if now_monotonic - item <= settings["circuit_window_seconds"]]
        _FAILURE_TIMESTAMPS.append(now_monotonic)
        if len(_FAILURE_TIMESTAMPS) >= settings["circuit_failure_limit"]:
            _CIRCUIT_OPEN_UNTIL = now_monotonic + settings["circuit_open_seconds"]


def _record_success():
    with _CIRCUIT_LOCK:
        _FAILURE_TIMESTAMPS.clear()


def last_call():
    """Return a copy of the latest call metadata for the current request thread."""
    return dict(getattr(_LOCAL, "last_call", {}) or {})


def _set_last_call(value):
    _LOCAL.last_call = dict(value or {})


def _provider_request_id(headers):
    for key in ("x-request-id", "x-tt-logid", "x-volc-request-id", "request-id"):
        value = headers.get(key)
        if value:
            return value
    return ""


def _error_from_exception(exc, metadata):
    if isinstance(exc, urllib.error.HTTPError):
        status = int(exc.code)
        headers = exc.headers or {}
        metadata.update({"http_status": status, "provider_request_id": _provider_request_id(headers)})
        if status == 429:
            return LLMCallError("AI 服务当前繁忙，请稍后重试", "rate_limited", True, metadata)
        if status in (401, 403):
            return LLMCallError("文本模型配置或权限异常，请联系管理员", "auth_error", False, metadata)
        if status == 404:
            return LLMCallError("文本模型或接入地址配置异常，请联系管理员", "model_not_found", False, metadata)
        if status in (502, 503, 504):
            return LLMCallError("AI 服务暂时不可用，请稍后重试", "provider_unavailable", True, metadata)
        return LLMCallError(f"文本模型请求失败（HTTP {status}）", "http_error", False, metadata)
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return LLMCallError("AI 服务响应超时，可稍后重试", "timeout", True, metadata)
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return LLMCallError("AI 服务响应超时，可稍后重试", "timeout", True, metadata)
        return LLMCallError("无法连接 AI 服务，请检查网络或稍后重试", "network_error", True, metadata)
    if isinstance(exc, (UnicodeDecodeError, json.JSONDecodeError)):
        return LLMCallError("AI 返回内容无法解析，可稍后重试", "invalid_response", True, metadata)
    return LLMCallError("AI 调用异常，请稍后重试", "unknown_error", True, metadata)


def _metadata(settings, request_id, attempt_id, attempt, started):
    return {
        **_safe_settings(settings),
        "request_id": request_id,
        "attempt_id": attempt_id,
        "attempt_count": attempt,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "http_status": None,
        "provider_request_id": "",
        "error_category": None,
        "retryable": False,
    }


def chat_json(
    messages,
    max_tokens=None,
    temperature=None,
    *,
    thinking_type=None,
    timeout_seconds=None,
    max_attempts=None,
    retry_categories=None,
    total_timeout_seconds=None,
    queue_timeout_seconds=None,
):
    """Call the configured model and retain safe diagnostics for this request thread."""
    settings = config()
    if thinking_type is not None:
        requested_thinking = str(thinking_type or "").strip().lower()
        if requested_thinking not in ("disabled", "enabled"):
            raise ValueError("thinking_type 只能是 disabled 或 enabled")
        settings["thinking_type"] = requested_thinking
    if not settings["api_key"]:
        metadata = {**_safe_settings(settings), "error_category": "missing_api_key", "retryable": False, "elapsed_ms": 0}
        _set_last_call(metadata)
        raise LLMCallError("未配置文本模型 API Key，请配置 TEXT_LLM_API_KEY", "missing_api_key", False, metadata)
    if timeout_seconds is not None:
        settings["timeout_seconds"] = max(1, int(timeout_seconds))
    if max_attempts is not None:
        settings["max_attempts"] = max(1, min(2, int(max_attempts)))
    request_id = uuid.uuid4().hex
    started = time.monotonic()
    deadline = (
        started + max(1, float(total_timeout_seconds))
        if total_timeout_seconds is not None
        else None
    )
    allowed_retry_categories = (
        {str(value) for value in retry_categories}
        if retry_categories is not None
        else None
    )
    if _circuit_open(settings):
        metadata = {**_safe_settings(settings), "request_id": request_id, "attempt_count": 0, "elapsed_ms": 0, "error_category": "circuit_open", "retryable": True}
        _set_last_call(metadata)
        raise LLMCallError("AI 服务暂时不可用，请 1 分钟后重试", "circuit_open", True, metadata)
    semaphore = _semaphore(settings)
    queue_timeout = (
        max(0.1, float(queue_timeout_seconds))
        if queue_timeout_seconds is not None
        else 1.0
    )
    if deadline is not None:
        queue_timeout = max(0, min(queue_timeout, deadline - time.monotonic()))
    if not semaphore.acquire(timeout=queue_timeout):
        metadata = {
            **_safe_settings(settings),
            "request_id": request_id,
            "attempt_count": 0,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "error_category": "queue_busy",
            "retryable": True,
        }
        _set_last_call(metadata)
        raise LLMCallError("AI 生成任务较多，请稍后重试", "queue_busy", True, metadata)
    payload = {"model": settings["model"], "messages": messages, "response_format": {"type": "json_object"}}
    if settings["thinking_type"] in ("disabled", "enabled"):
        payload["thinking"] = {"type": settings["thinking_type"]}
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    if temperature is not None:
        payload["temperature"] = temperature
    try:
        for attempt in range(1, settings["max_attempts"] + 1):
            attempt_id = f"{request_id}-{attempt}"
            metadata = _metadata(settings, request_id, attempt_id, attempt, started)
            request_timeout = settings["timeout_seconds"]
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    metadata.update({
                        "elapsed_ms": int((time.monotonic() - started) * 1000),
                        "error_category": "timeout",
                        "retryable": True,
                        "result_type": "fallback",
                    })
                    _set_last_call(metadata)
                    raise LLMCallError(
                        "AI 服务响应超时，可稍后重试",
                        "timeout",
                        True,
                        metadata,
                    )
                request_timeout = max(0.1, min(float(request_timeout), remaining))
            request = urllib.request.Request(
                f"{settings['base_url']}/chat/completions",
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Authorization": f"Bearer {settings['api_key']}", "Content-Type": "application/json", "X-Client-Request-Id": attempt_id},
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=request_timeout) as response:
                    metadata["http_status"] = int(response.status)
                    metadata["provider_request_id"] = _provider_request_id(response.headers)
                    body = json.loads(response.read().decode("utf-8"))
                content = (((body.get("choices") or [{}])[0].get("message") or {}).get("content"))
                if not content:
                    raise LLMCallError(
                        "AI 返回内容为空，可稍后重试",
                        "invalid_response",
                        True,
                        metadata,
                    )
                usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
                metadata.update({
                    "input_tokens": int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0),
                    "output_tokens": int(usage.get("completion_tokens") or usage.get("output_tokens") or 0),
                    "total_tokens": int(usage.get("total_tokens") or 0),
                })
                metadata["elapsed_ms"] = int((time.monotonic() - started) * 1000)
                metadata["result_type"] = "ai"
                _set_last_call(metadata)
                _record_success()
                return content, _safe_settings(settings)
            except Exception as exc:
                error = exc if isinstance(exc, LLMCallError) else _error_from_exception(exc, metadata)
                metadata = dict(error.metadata)
                metadata.update({"elapsed_ms": int((time.monotonic() - started) * 1000), "error_category": error.category, "retryable": error.retryable, "result_type": "fallback"})
                _set_last_call(metadata)
                retry_allowed = (
                    error.retryable
                    and attempt < settings["max_attempts"]
                    and (
                        allowed_retry_categories is None
                        or error.category in allowed_retry_categories
                    )
                )
                retry_delay = (
                    (settings["retry_base_delay_ms"] / 1000) * attempt
                    + random.uniform(0, 0.2)
                )
                if (
                    retry_allowed
                    and deadline is not None
                    and time.monotonic() + retry_delay >= deadline
                ):
                    retry_allowed = False
                if retry_allowed:
                    time.sleep(retry_delay)
                    continue
                if error.retryable:
                    _record_recoverable_failure(settings)
                error.metadata = metadata
                raise error
    finally:
        semaphore.release()


def diagnose():
    """Perform a small, non-business call using the current provider configuration."""
    try:
        content, _ = chat_json(
            [{"role": "user", "content": "只返回 JSON：{\"ok\":true}"}],
            max_tokens=32,
            temperature=0,
            timeout_seconds=10,
            max_attempts=1,
        )
        return {**last_call(), "status": "healthy", "sample_valid": '"ok"' in content}
    except LLMCallError as exc:
        return {**last_call(), "status": "failed", "error_category": exc.category, "retryable": exc.retryable}
