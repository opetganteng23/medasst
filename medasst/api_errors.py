"""Bentuk galat seragam untuk /api/v1 (MTS 14.1)."""
from __future__ import annotations

from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

PREFIX = "/api/v1"


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.headers = status, code, message, headers


def _envelope(status: int, code: str, message: str, fields: dict | None = None, headers: dict | None = None):
    cid = str(uuid4())
    return JSONResponse({"error": {"code": code, "message": message, "fields": fields or {}, "correlation_id": cid}},
                        status, headers={"X-Correlation-ID": cid, **(headers or {})})


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    def api_error(_: Request, e: ApiError):
        return _envelope(e.status, e.code, e.message, headers=e.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, e: RequestValidationError):
        if not request.url.path.startswith(PREFIX):
            return await request_validation_exception_handler(request, e)
        # Jawaban bawaan FastAPI mengulang isian pengguna, termasuk password. Di sini hanya nama kolomnya.
        fields = {".".join(map(str, x["loc"][1:])) or "body": x["type"] for x in e.errors()}
        return _envelope(422, "VALIDATION_ERROR", "Ada isian yang belum benar.", fields)
