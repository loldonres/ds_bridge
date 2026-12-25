from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse


class OpenAIError(Exception):
    """Error rendered in the OpenAI API error envelope."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        type: str = "invalid_request_error",
        code: str | None = None,
        param: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.type = type
        self.code = code
        self.param = param
        self.headers = headers or {}

    def payload(self) -> dict[str, Any]:
        return {
            "error": {
                "message": self.message,
                "type": self.type,
                "param": self.param,
                "code": self.code,
            }
        }

    def to_response(self) -> JSONResponse:
        return JSONResponse(status_code=self.status_code, content=self.payload(), headers=self.headers)


def openai_error_response(
    message: str,
    *,
    status_code: int = 400,
    type: str = "invalid_request_error",
    code: str | None = None,
    param: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return OpenAIError(
        message, status_code=status_code, type=type, code=code, param=param, headers=headers
    ).to_response()


# Frequently used errors -----------------------------------------------------
def invalid_api_key_error() -> OpenAIError:
    return OpenAIError(
        "Incorrect API key provided.",
        status_code=401,
        type="invalid_request_error",
        code="invalid_api_key",
    )


def model_not_found_error(model: str) -> OpenAIError:
    return OpenAIError(
        f"The model '{model}' does not exist.",
        status_code=404,
        type="invalid_request_error",
        code="model_not_found",
        param="model",
    )


def session_needs_attention_error(detail: str = "DeepSeek session requires manual login or verification.") -> OpenAIError:
    return OpenAIError(detail, status_code=503, type="bridge_error", code="session_needs_attention")


def queue_full_error() -> OpenAIError:
    return OpenAIError(
        "Bridge queue is full. Retry later.",
        status_code=429,
        type="bridge_error",
        code="queue_full",
        headers={"Retry-After": "5"},
    )


def queue_timeout_error() -> OpenAIError:
    return OpenAIError(
        "Timed out while waiting for a free DeepSeek session worker.",
        status_code=503,
        type="bridge_error",
        code="queue_timeout",
    )
