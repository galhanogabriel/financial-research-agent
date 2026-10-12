"""Typed errors used across the project.

Why typed errors instead of generic exceptions: each kind of failure needs a different
reaction. A per-minute rate limit is worth retrying; a daily quota is not; a missing
metric is a normal result to report, not a crash. Naming them makes those decisions
explicit and testable.
"""


class FraError(Exception):
    """Base class for all errors raised deliberately by this project."""


class ConfigError(FraError):
    """A required setting is missing or invalid."""


# --- HTTP / external service errors -------------------------------------------------

class HttpError(FraError):
    """Base class for failures talking to an external service."""

    def __init__(self, message: str, *, url: str | None = None, status: int | None = None,
                 body: str | None = None):
        super().__init__(message)
        self.url = url
        self.status = status
        self.body = body      # the response text, when a caller needs to read the service's own error


class HostNotAllowed(HttpError):
    """The URL's host is not in the allowlist (protects against unexpected requests)."""


class RateLimited(HttpError):
    """HTTP 429 that did not clear after the allowed retries."""


class QuotaExhausted(HttpError):
    """A daily/total quota is used up. Retrying now is pointless."""


class AuthError(HttpError):
    """HTTP 401/403: bad API key, or (for the SEC) missing/blocked User-Agent."""


class NotFound(HttpError):
    """HTTP 404: the resource does not exist."""


class InvalidRequest(HttpError):
    """HTTP 400-type error: our request was wrong. Never retried."""


class SourceUnavailable(HttpError):
    """5xx errors or network failures that persisted after retries."""


class RequestTimeout(HttpError):
    """The service did not answer within the timeout, even after retries."""


# --- Data and LLM output errors -------------------------------------------------------

class SourceFormatError(FraError):
    """A data source returned a shape we don't understand (it may have changed)."""


class LLMOutputError(FraError):
    """The model's output could not be parsed or validated, even after a repair attempt."""


class BudgetExceeded(FraError):
    """The run hit its cost or step limit."""
