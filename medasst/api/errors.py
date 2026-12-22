"""Bentuk galat seragam untuk /api/v1 (MTS 14.1)."""
from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

PREFIX = "/api/v1"


@dataclass(frozen=True)
class RequestInfo:
    correlation_id: UUID = field(default_factory=uuid4)
    ip: str = ""
    user_agent: str = ""


REQUEST: ContextVar[RequestInfo | None] = ContextVar("request", default=None)


def request_info() -> RequestInfo:
    return REQUEST.get() or RequestInfo()


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None,
                 fields: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.headers, self.fields = status, code, message, headers, fields


def not_found(apa: str = "Data") -> ApiError:
    return ApiError(404, "NOT_FOUND", f"{apa} tidak ditemukan.")


def _envelope(status: int, code: str, message: str, fields: dict | None = None, headers: dict | None = None):
    return JSONResponse({"error": {"code": code, "message": message, "fields": jsonable_encoder(fields or {}),
                                   "correlation_id": str(request_info().correlation_id)}}, status, headers=headers)


def install(app: FastAPI) -> None:
    from .core import audit_denied

    @app.exception_handler(ApiError)
    def api_error(request: Request, e: ApiError):
        if e.status in (403, 404):
            audit_denied(request, e.code)
        return _envelope(e.status, e.code, e.message, e.fields, e.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, e: RequestValidationError):
        if not request.url.path.startswith(PREFIX):
            return await request_validation_exception_handler(request, e)
        # Jawaban bawaan FastAPI mengulang isian pengguna, termasuk password. Di sini hanya nama kolomnya.
        fields = {".".join(map(str, x["loc"][1:])) or "body": x["type"] for x in e.errors()}
        return _envelope(422, "VALIDATION_ERROR", "Ada isian yang belum benar.", fields)
