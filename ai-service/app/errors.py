"""RFC 7807 Problem Details errors aligned with CivicSignal API-CONTRACTS.md."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

PROBLEM_MEDIA_TYPE = "application/problem+json"


class AIProblemError(Exception):
    """Structured safe API error that never leaks stack traces, paths, or credentials."""

    def __init__(
        self,
        *,
        status: int,
        code: str,
        title: str,
        detail: str,
        violations: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status = int(status)
        self.code = code
        self.title = title
        self.detail = detail
        self.violations = violations


def problem_response(
    *,
    request: Request | None,
    status: int,
    code: str,
    title: str,
    detail: str,
    violations: list[dict[str, str]] | None = None,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    """Build an RFC 7807 ``application/problem+json`` response."""
    instance = str(request.url.path) if request is not None else "/ai"
    trace_id = (
        (request.headers.get("X-Correlation-Id") or request.headers.get("X-Request-Id") or "").strip()
        if request is not None
        else ""
    ) or str(uuid.uuid4())

    payload: dict[str, Any] = {
        "type": f"https://civicsignal.example/problems/{code.lower().replace('_', '-')}",
        "title": title,
        "status": int(status),
        "detail": detail,
        "instance": instance,
        "code": code,
        "traceId": trace_id,
    }
    if violations:
        payload["violations"] = violations
    if extra:
        payload.update(extra)

    return JSONResponse(status_code=int(status), content=payload, media_type=PROBLEM_MEDIA_TYPE)
