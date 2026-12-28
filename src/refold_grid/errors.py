"""Typed exceptions for ReFold-Grid runtime validation, routing, and provenance."""

from __future__ import annotations


class RefoldGridError(Exception):
    """Base error for ReFold-Grid runtime failures."""


class RefoldConfigError(RefoldGridError, ValueError):
    """Raised on malformed declarative config or invalid environment overrides."""


class MissingCredentialOrScopeError(RefoldGridError, PermissionError):
    """Raised fail-closed when required secrets or scopes are absent."""


class DeprecationViolationError(RefoldConfigError):
    """Raised when a deprecated model, SDK, or forbidden API revision is requested."""


class InteractionContractError(RefoldGridError):
    """Raised when an Interactions API call or response violates contract rules."""


class InteractionCancelledError(RefoldGridError):
    """Raised when an asynchronous background interaction is cancelled."""


class InteractionTimeoutError(RefoldGridError, TimeoutError):
    """Raised when background polling exceeds configured max_polls."""


class ConcurrencyCapExceededError(RefoldGridError):
    """Raised when a capability tier's bounded concurrency semaphore is saturated."""


class TokenCeilingExceededError(RefoldGridError, ValueError):
    """Raised fail-closed when estimated input or requested output tokens exceed tier ceilings."""


class ProvenanceValidationError(RefoldGridError, ValueError):
    """Raised when a claim lacks valid structured evidence references."""


class RetryableTransportError(RefoldGridError):
    """Transport error carrying an HTTP/RPC status code eligible for policy evaluation."""

    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class ArtifactOwnershipError(RefoldGridError, PermissionError):
    """Raised when a stage attempts to write outside its non-overlapping owned_artifacts."""


class StageTimeoutError(RefoldGridError, TimeoutError):
    """Raised when a pipeline stage exceeds its configured wall-clock timeout."""


class PipelineExecutionError(RefoldGridError):
    """Raised when a pipeline stage fails closed."""


class MultimodalDisabledError(RefoldGridError, PermissionError):
    """Raised when a disabled multimodal capability adapter is invoked."""


class MultimodalTransportError(RefoldGridError):
    """Raised on unrecoverable WebSocket/stream transport failure."""

    def __init__(self, message: str, *, close_code: int = 1006) -> None:
        super().__init__(message)
        self.close_code = close_code


class UnsupportedLocaleError(RefoldConfigError):
    """Raised when a speech translation locale is outside configured supported_locales."""
