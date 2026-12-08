"""One error format for every failure: ``{"error": {"code", "message", "details"?}}``."""

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

ERROR_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "too_many_requests",
}


def error_body(status: int, message: str, details: object | None = None) -> dict:
    error: dict[str, object] = {
        "code": ERROR_CODES.get(status, "http_error" if status < 500 else "internal_error"),
        "message": message,
    }
    if details is not None:
        error["details"] = details
    return {"error": error}


async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    message = exc.detail if isinstance(exc.detail, str) else "Request failed"
    details = None if isinstance(exc.detail, str) else exc.detail
    return JSONResponse(error_body(exc.status_code, message, details), status_code=exc.status_code, headers=exc.headers)


async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(error_body(422, "Request validation failed", jsonable_encoder(exc.errors())), status_code=422)


async def _unhandled_error(_: Request, __: Exception) -> JSONResponse:
    return JSONResponse(error_body(500, "Internal server error"), status_code=500)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _unhandled_error)
