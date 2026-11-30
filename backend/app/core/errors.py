"""Stable API error codes.

Every error raised on purpose by the API carries a machine-readable ``code``
next to the human-readable ``detail``. The response body looks like::

    {"detail": "User not found", "code": "user_not_found"}

``detail`` is English text meant for people and may be reworded; clients must
key on ``code``. Use ``api_error(ErrorCode.X)`` to build the exception; the
HTTP status and default message of each code are defined once in ``_CATALOG``.

Codes (HTTP status):

Authentication and authorisation
    invalid_credentials (401), not_authenticated (401), permission_denied (403),
    too_many_login_attempts (429)
Users
    invalid_role (400), user_email_exists (409), user_not_found (404),
    cannot_deactivate_self (409), cannot_delete_self (409),
    last_admin_required (409)
Notifications
    notification_not_found (404)
Uploads (also used by /api/v1)
    upload_too_large (413), storage_quota_exceeded (413)

The codes of the removed legacy ``/studies`` and share-link endpoints are gone
(LEGACY-01); /api/v1 codes are listed in docs/api.md.
"""

from __future__ import annotations

from enum import Enum

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse


class ErrorCode(str, Enum):
    INVALID_CREDENTIALS = "invalid_credentials"
    TOO_MANY_LOGIN_ATTEMPTS = "too_many_login_attempts"
    NOT_AUTHENTICATED = "not_authenticated"
    PERMISSION_DENIED = "permission_denied"
    INVALID_ROLE = "invalid_role"
    USER_EMAIL_EXISTS = "user_email_exists"
    USER_NOT_FOUND = "user_not_found"
    CANNOT_DEACTIVATE_SELF = "cannot_deactivate_self"
    CANNOT_DELETE_SELF = "cannot_delete_self"
    LAST_ADMIN_REQUIRED = "last_admin_required"
    NOTIFICATION_NOT_FOUND = "notification_not_found"
    UPLOAD_TOO_LARGE = "upload_too_large"
    STORAGE_QUOTA_EXCEEDED = "storage_quota_exceeded"


# code -> (HTTP status, default English message)
_CATALOG: dict[ErrorCode, tuple[int, str]] = {
    ErrorCode.INVALID_CREDENTIALS: (401, "Invalid credentials"),
    ErrorCode.TOO_MANY_LOGIN_ATTEMPTS: (
        429,
        "Too many failed sign-in attempts for this account; try again later",
    ),
    ErrorCode.NOT_AUTHENTICATED: (401, "Not authenticated"),
    ErrorCode.PERMISSION_DENIED: (
        403,
        "You do not have permission to perform this operation",
    ),
    ErrorCode.INVALID_ROLE: (400, "Invalid role"),
    ErrorCode.USER_EMAIL_EXISTS: (409, "A user with this email address already exists"),
    ErrorCode.USER_NOT_FOUND: (404, "User not found"),
    ErrorCode.CANNOT_DEACTIVATE_SELF: (
        409,
        "You cannot deactivate your own administrator account",
    ),
    ErrorCode.CANNOT_DELETE_SELF: (
        409,
        "You cannot delete your own administrator account",
    ),
    ErrorCode.LAST_ADMIN_REQUIRED: (
        409,
        "At least one active administrator must remain",
    ),
    ErrorCode.NOTIFICATION_NOT_FOUND: (404, "Notification not found"),
    ErrorCode.UPLOAD_TOO_LARGE: (413, "The file exceeds the maximum allowed size"),
    ErrorCode.STORAGE_QUOTA_EXCEEDED: (
        413,
        "The upload exceeds the storage quota of the user",
    ),
}


class ApiError(HTTPException):
    """HTTPException that also carries a stable machine-readable ``code``."""

    def __init__(
        self,
        code: ErrorCode,
        detail: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        status_code, default_detail = _CATALOG[code]
        super().__init__(
            status_code=status_code, detail=detail or default_detail, headers=headers
        )
        self.code = code.value


def api_error(
    code: ErrorCode, detail: str | None = None, headers: dict[str, str] | None = None
) -> ApiError:
    return ApiError(code, detail, headers)


async def api_error_handler(_: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "code": exc.code},
        headers=exc.headers,
    )
