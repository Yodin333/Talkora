"""Shared HTTP, SSE parsing, error mapping, and secret redaction helpers."""

from __future__ import annotations

import logging
import re
from typing import Iterator, Sequence
from urllib.parse import urlparse

import httpx

from .base import (
    ProviderAuthError,
    ProviderConnectionError,
    ProviderError,
    ProviderModelNotFoundError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
)

logger = logging.getLogger(__name__)

_BEARER_RE = re.compile(r"(Bearer\s+)[^\s,;\"']+", re.IGNORECASE)
_QUERY_KEY_RE = re.compile(r"([?&](?:key|api_key|token)=)[^&\s\"']+", re.IGNORECASE)


def sanitize_error_text(text: str, secrets: Sequence[str] = ()) -> str:
    """Strip any secret values or auth tokens before surfacing an error message."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    for secret in secrets:
        token = (secret or "").strip()
        if token and len(token) >= 4:
            cleaned = cleaned.replace(token, "[REDACTED]")
    cleaned = _BEARER_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _QUERY_KEY_RE.sub(r"\1[REDACTED]", cleaned)
    if len(cleaned) > 280:
        cleaned = cleaned[:277].rstrip() + "..."
    return cleaned


def normalize_base_url(url: str) -> str:
    """Normalize an HTTP/HTTPS base URL by trimming whitespace and trailing slashes."""
    return (url or "").strip().rstrip("/")


def is_valid_http_url(url: str) -> bool:
    """Return True if ``url`` is a valid http:// or https:// URL with a host."""
    try:
        parsed = urlparse(normalize_base_url(url))
    except Exception:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def iter_sse_events(response: httpx.Response) -> Iterator[tuple[str, str]]:
    """Yield ``(event_name, data_str)`` tuples from a synchronous SSE stream."""
    event_name = ""
    data_lines: list[str] = []
    for raw_line in response.iter_lines():
        line = raw_line.rstrip("\r\n") if isinstance(raw_line, str) else ""
        if line == "":
            if data_lines:
                yield event_name, "\n".join(data_lines)
                event_name = ""
                data_lines.clear()
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    if data_lines:
        yield event_name, "\n".join(data_lines)


def extract_error_detail(response: httpx.Response, secrets: Sequence[str] = ()) -> str:
    """Extract a concise, secret-safe error message from an HTTP response."""
    detail = ""
    try:
        payload = response.json()
        if isinstance(payload, dict):
            err = payload.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or err.get("status") or "")
            elif isinstance(err, str):
                detail = err
            elif isinstance(payload.get("message"), str):
                detail = payload["message"]
            elif isinstance(payload.get("errors"), list) and payload["errors"]:
                first = payload["errors"][0]
                if isinstance(first, dict) and first.get("message"):
                    detail = str(first["message"])
                else:
                    detail = str(first)
        elif isinstance(payload, list) and payload:
            first = payload[0]
            if isinstance(first, dict):
                err = first.get("error")
                if isinstance(err, dict) and err.get("message"):
                    detail = str(err["message"])
    except Exception:
        pass
    if not detail:
        try:
            detail = response.text
        except Exception:
            detail = ""
    return sanitize_error_text(detail, secrets)


def map_http_status_error(
    status: int,
    detail: str,
    provider_label: str,
) -> ProviderError:
    """Convert an HTTP status code and safe detail into a typed ProviderError."""
    lower = (detail or "").lower()
    if status in (401, 403):
        return ProviderAuthError(
            f"{provider_label} rejected the credentials. Check the API key or permissions."
        )
    if status == 429:
        return ProviderRateLimitError(
            f"{provider_label} rate limit or quota exceeded. Please try again shortly."
        )
    if status == 404:
        if "model" in lower or "not found" in lower or "does not exist" in lower:
            return ProviderModelNotFoundError(
                f"Model not found on {provider_label}. Check the selected model ID."
            )
        return ProviderResponseError(
            f"{provider_label} endpoint was not found (HTTP 404). Check the base URL or model."
        )
    if status in (400, 422):
        if "model" in lower and (
            "not found" in lower
            or "does not exist" in lower
            or "unknown" in lower
            or "invalid" in lower
            or "unsupported" in lower
        ):
            return ProviderModelNotFoundError(
                f"Model unavailable on {provider_label}: {detail}"
            )
        if detail:
            return ProviderResponseError(f"{provider_label} rejected the request: {detail}")
        return ProviderResponseError(f"{provider_label} could not process this request.")
    if status >= 500:
        return ProviderResponseError(
            f"{provider_label} is having server trouble right now (HTTP {status})."
        )
    if detail:
        return ProviderResponseError(f"{provider_label} error (HTTP {status}): {detail}")
    return ProviderResponseError(f"{provider_label} returned HTTP {status}.")


def map_httpx_exception(
    exc: Exception,
    provider_label: str,
    secrets: Sequence[str] = (),
) -> ProviderError:
    """Convert an httpx exception into a typed, secret-safe ProviderError."""
    if isinstance(exc, httpx.TimeoutException):
        return ProviderTimeoutError(f"{provider_label} timed out. Check connection or increase timeout.")
    if isinstance(exc, httpx.InvalidURL):
        return ProviderResponseError(f"Invalid endpoint URL for {provider_label}.")
    if isinstance(exc, httpx.ConnectError):
        return ProviderConnectionError(
            f"Could not reach {provider_label}. Check the server address or internet connection."
        )
    if isinstance(exc, httpx.RequestError):
        return ProviderConnectionError(
            f"Network error talking to {provider_label}: "
            f"{sanitize_error_text(type(exc).__name__, secrets)}."
        )
    logger.warning("Unexpected %s error: %s", provider_label, type(exc).__name__)
    return ProviderResponseError(f"{provider_label} request failed ({type(exc).__name__}).")
