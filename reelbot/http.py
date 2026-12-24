"""HTTP with timeouts and retries. Errors never include URLs or headers, which can carry tokens."""
from __future__ import annotations

import time
from typing import Any

import requests

RETRYABLE = {429, 500, 502, 503, 504}


class ApiError(RuntimeError):
    pass


def request_json(method: str, url: str, *, service: str, **kwargs: Any) -> dict:
    try:
        body = _request(method, url, service=service, **kwargs).json()
    except ValueError:
        raise ApiError(f"{service}: response was not JSON") from None
    if not isinstance(body, dict):
        raise ApiError(f"{service}: unexpected response shape")
    return body


def request_text(method: str, url: str, *, service: str, **kwargs: Any) -> str:
    return _request(method, url, service=service, **kwargs).content.decode("utf-8", "replace")


def request_bytes(method: str, url: str, *, service: str, limit: int = 15_000_000, **kwargs: Any) -> bytes:
    content = _request(method, url, service=service, **kwargs).content
    if len(content) > limit:
        raise ApiError(f"{service}: file is too large")
    return content


def _request(method: str, url: str, *, service: str, attempts: int = 4, timeout: int = 90, **kwargs: Any) -> requests.Response:
    problem = "no attempt made"
    for attempt in range(attempts):
        if attempt:
            time.sleep(min(2 ** attempt * 3, 30))
        try:
            response = requests.request(method, url, timeout=timeout, **kwargs)
        except requests.RequestException as exc:
            problem = type(exc).__name__
            continue
        if response.ok:
            return response
        problem = f"HTTP {response.status_code}: {_message(response)}"
        if response.status_code not in RETRYABLE:
            break
    raise ApiError(f"{service}: {problem}")


def _message(response: requests.Response) -> str:
    try:
        body = response.json()
        error = body.get("error") or (body.get("errors") or [{}])[0]
        return str(error.get("message", ""))[:300] if isinstance(error, dict) else str(error)[:300]
    except (ValueError, AttributeError, IndexError, TypeError):
        return "no details"
