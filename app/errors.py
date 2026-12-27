import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from pydantic import BaseModel
logger = logging.getLogger(__name__)


ERROR_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORISED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMIT_EXCEEDED",
    500: "INTERNAL_ERROR",
    503: "SERVICE_UNAVAILABLE"
}

class ErrorItem(BaseModel):
    field: str
    message: str


class ErrorResponse(BaseModel):
    code: str
    detail: str
    errors: list[ErrorItem]


ERROR_RESPONSES = {
    status: {
        "model": ErrorResponse,
        "description": code
    }
    for status, code in ERROR_CODES.items()
}

def register_error_handlers(app: FastAPI):

    # Handle expected HTTP errors
    @app.exception_handler(HTTPException)
    async def http_error_handler(
        request: Request,
        exc: HTTPException
    ):
        return JSONResponse(
            status_code=exc.status_code,
            headers=exc.headers,
            content={
                "code": ERROR_CODES.get(
                    exc.status_code, "HTTP_ERROR"
                ),
                "detail": str(exc.detail),
                "errors": []
            }
        )

    # Handle invalid request data
    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request,
        exc: RequestValidationError
    ):
        return JSONResponse(
            status_code=422,
            content={
                "code": "VALIDATION_ERROR",
                "detail": "Request validation failed",
                "errors": [
                    {
                        "field": ".".join(
                            map(str, error["loc"])
                        ),
                        "message": error["msg"]
                    }
                    for error in exc.errors()
                ]
            }
        )

    # Handle unexpected backend failures
    @app.exception_handler(Exception)
    async def unexpected_error_handler(
        request: Request,
        exc: Exception
    ):

        logger.error(
            "Unhandled API error: %s",
            type(exc).__name__
        )

        return JSONResponse(
            status_code=500,
            content={
                "code": "INTERNAL_ERROR",
                "detail": "An unexpected error occurred",
                "errors": []
            }
        )