import json
import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.status import HTTP_401_UNAUTHORIZED, HTTP_403_FORBIDDEN


logger = logging.getLogger("uvicorn.error")
error_event = "livefolio_request_error"


def record_server_error(request: Request, code: int) -> str:
    request_id = uuid4().hex
    # Use the registered route template to avoid putting path parameters in logs.
    route = getattr(request.scope.get("route"), "path", None)
    logger.error(json.dumps({"level": "ERROR", "event": error_event, "route": route,
                             "requestId": request_id, "status": code}))
    return request_id


async def trace_server_errors(request: Request, call_next):
    response = await call_next(request)
    if response.status_code >= 500:
        response.headers["X-Request-ID"] = record_server_error(request, response.status_code)
    return response


def error_response(status: int, code: str, message: str, headers=None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message}},
        headers=headers,
    )


def install_error_handlers(app: FastAPI) -> None:
    app.middleware("http")(trace_server_errors)

    @app.exception_handler(HTTPException)
    async def handle_http_error(_request: Request, exc: HTTPException) -> JSONResponse:
        code, message = {
            HTTP_401_UNAUTHORIZED: ("unauthorized", "A valid access token is required."),
            HTTP_403_FORBIDDEN: ("forbidden", "You do not have permission for this action."),
            404: ("not_found", "The requested resource was not found."),
            405: ("method_not_allowed", "This HTTP method is not allowed."),
            409: ("conflict", "The requested value is unavailable."),
            503: ("service_unavailable", "The service is temporarily unavailable."),
        }.get(exc.status_code, ("request_failed", "The request could not be completed."))
        return error_response(exc.status_code, code, message, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, _exc: RequestValidationError
    ) -> JSONResponse:
        return error_response(422, "validation_error", "The request contains invalid data.")

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, _exc: Exception) -> JSONResponse:
        return error_response(500, "internal_error", "The request could not be completed.",
                              {"X-Request-ID": record_server_error(request, 500)})
