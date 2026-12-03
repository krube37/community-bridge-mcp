"""Structured business errors (SPEC §4, REQ-14).

Every failure the business expects is an AppError with a code from the spec. The MCP layer turns it into a tool error whose
text is JSON {"code", "message", "details"?}. Raising it inside a write transaction rolls the transaction back, so a failed
call never changes state.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel

UNAUTHENTICATED = "UNAUTHENTICATED"
FORBIDDEN = "FORBIDDEN"
VALIDATION_ERROR = "VALIDATION_ERROR"
NOT_FOUND = "NOT_FOUND"
INVALID_TRANSITION = "INVALID_TRANSITION"
INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"


class ErrorBody(BaseModel):
    """The JSON text of every business error (documented in docs/tool_schemas.json)."""

    code: Literal["UNAUTHENTICATED", "FORBIDDEN", "VALIDATION_ERROR", "NOT_FOUND", "INVALID_TRANSITION",
                  "INSUFFICIENT_FUNDS", "IDEMPOTENCY_CONFLICT"]
    message: str
    details: dict[str, str] | None = None


class AppError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            out["details"] = self.details
        return out

    def to_json(self) -> str:
        return json.dumps(self.to_dict())
