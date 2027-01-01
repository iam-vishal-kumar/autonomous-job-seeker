"""Domain errors. Services raise these; the API and MCP layers translate them for their callers."""


class AppError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, *, code: str | None = None, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.code = code or type(self).code
        self.details = details or {}


class NotFound(AppError):
    status_code = 404
    code = "not_found"


class Conflict(AppError):
    status_code = 409
    code = "conflict"


class Forbidden(AppError):
    status_code = 403
    code = "forbidden"


class Unauthorized(AppError):
    status_code = 401
    code = "unauthorized"


class Invalid(AppError):
    status_code = 422
    code = "invalid"


class NotConfigured(AppError):
    """A feature needs credentials that have not been supplied."""

    status_code = 503
    code = "not_configured"


class UpstreamError(AppError):
    """An external service failed or answered with something unusable."""

    status_code = 502
    code = "upstream_error"
