"""Policy-driven model router for ReFold-Grid.

Routes `task_class` requests using externalized `config/capabilities.json` rules:
- Zero `if/else` model-name literals
- Per-tier `BoundedSemaphore` concurrency enforcement
- Pre-flight input & output token ceiling enforcement
- Declarative retry backoff on configured retryable status codes + automatic
  promotion to `fallback_model` when `fallback_on_exhaustion` is enabled
- Optional provenance envelope enforcement via `ProvenanceValidator`
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

from .config import ResolvedModelTier, RuntimeConfig
from .errors import (
    ConcurrencyCapExceededError,
    RefoldConfigError,
    RetryableTransportError,
    TokenCeilingExceededError,
)
from .interactions import (
    CancellationToken,
    InteractionsClientWrapper,
    InteractionTimeline,
    InteractionTurnRequest,
)
from .provenance import ClaimEnvelope, ProvenanceValidator


@dataclass(frozen=True)
class RoutedExecutionResult:
    """Outcome of a policy-routed ReFold-Grid turn."""

    task_class: str
    capability_tier: str
    selected_model: str
    used_fallback: bool
    attempts: int
    timeline: InteractionTimeline
    provenance: ClaimEnvelope | None = None


class ModelRouter:
    """Executes task-class turns under declarative concurrency, token, and retry policies."""

    def __init__(
        self,
        runtime_config: RuntimeConfig,
        interactions_client: InteractionsClientWrapper,
        *,
        provenance_validator: ProvenanceValidator | None = None,
        semaphore_timeout_seconds: float = 0.05,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._cfg = runtime_config
        self._client = interactions_client
        self._provenance = provenance_validator
        self._sem_timeout = semaphore_timeout_seconds
        self._sleep = sleep_fn
        self._semaphores: dict[str, threading.BoundedSemaphore] = {
            tier_name: threading.BoundedSemaphore(spec.concurrency_cap)
            for tier_name, spec in runtime_config.model_tiers.items()
        }

    def resolve_tier_for_task(self, task_class: str) -> ResolvedModelTier:
        """Map a declarative `task_class` to its resolved `ResolvedModelTier`."""
        tier_name = self._cfg.task_class_bindings.get(task_class)
        if tier_name is None:
            known = ", ".join(sorted(self._cfg.task_class_bindings))
            raise RefoldConfigError(f"Unknown task_class {task_class!r}; declared: {known}")
        tier = self._cfg.model_tiers.get(tier_name)
        if tier is None:
            raise RefoldConfigError(
                f"Task class {task_class!r} maps to non-Interactions tier {tier_name!r}"
            )
        return tier

    def estimate_input_tokens(self, text: str, system_instruction: str) -> int:
        divisor = max(1, self._cfg.token_estimation_chars_per_token)
        total_chars = len(text) + len(system_instruction)
        return max(1, math.ceil(total_chars / divisor))

    @contextmanager
    def _acquire_concurrency_slot(self, tier: ResolvedModelTier) -> Iterator[None]:
        sem = self._semaphores[tier.tier_name]
        acquired = sem.acquire(timeout=self._sem_timeout)
        if not acquired:
            raise ConcurrencyCapExceededError(
                f"Concurrency cap ({tier.concurrency_cap}) saturated for tier {tier.tier_name!r}"
            )
        try:
            yield
        finally:
            sem.release()

    def dispatch(
        self,
        *,
        task_class: str,
        user_input: str,
        system_instruction: str,
        previous_interaction_id: str | None = None,
        requested_output_tokens: int | None = None,
        background_override: bool | None = None,
        require_provenance: bool = False,
        tools: Sequence[Mapping[str, Any]] = (),
        cancel_token: CancellationToken | None = None,
    ) -> RoutedExecutionResult:
        """Route and execute a turn according to `config/capabilities.json` policies."""
        tier = self.resolve_tier_for_task(task_class)

        est_in_tokens = self.estimate_input_tokens(user_input, system_instruction)
        if est_in_tokens > tier.input_token_ceiling:
            raise TokenCeilingExceededError(
                f"Estimated input tokens ({est_in_tokens}) exceed ceiling "
                f"({tier.input_token_ceiling}) for tier {tier.tier_name!r}"
            )

        out_tokens = tier.max_output_tokens if requested_output_tokens is None else requested_output_tokens
        if out_tokens < 1 or out_tokens > tier.max_output_tokens:
            raise TokenCeilingExceededError(
                f"Requested output tokens ({out_tokens}) exceed ceiling "
                f"({tier.max_output_tokens}) for tier {tier.tier_name!r}"
            )

        response_format: Mapping[str, Any] | None = None
        if require_provenance:
            if self._provenance is None:
                raise RefoldConfigError(
                    "require_provenance=True requested, but no ProvenanceValidator configured"
                )
            response_format = self._provenance.build_polymorphic_response_format()

        use_background = tier.background if background_override is None else background_override

        with self._acquire_concurrency_slot(tier):
            timeline, selected_model, used_fallback, attempts = self._execute_with_retry_and_fallback(
                tier=tier,
                user_input=user_input,
                system_instruction=system_instruction,
                previous_interaction_id=previous_interaction_id,
                max_output_tokens=out_tokens,
                background=use_background,
                response_format=response_format,
                tools=tools,
                cancel_token=cancel_token,
            )

        envelope: ClaimEnvelope | None = None
        if require_provenance and self._provenance is not None:
            envelope = self._provenance.validate_envelope(timeline.output_text)

        return RoutedExecutionResult(
            task_class=task_class,
            capability_tier=tier.tier_name,
            selected_model=selected_model,
            used_fallback=used_fallback,
            attempts=attempts,
            timeline=timeline,
            provenance=envelope,
        )

    def _execute_with_retry_and_fallback(
        self,
        *,
        tier: ResolvedModelTier,
        user_input: str,
        system_instruction: str,
        previous_interaction_id: str | None,
        max_output_tokens: int,
        background: bool,
        response_format: Mapping[str, Any] | None,
        tools: Sequence[Mapping[str, Any]],
        cancel_token: CancellationToken | None,
    ) -> tuple[InteractionTimeline, str, bool, int]:
        retry = self._cfg.retry_policy
        delay = retry.initial_backoff_seconds
        last_exc: RetryableTransportError | None = None
        total_attempts = 0

        for _ in range(retry.max_attempts):
            total_attempts += 1
            req = InteractionTurnRequest(
                model=tier.primary_model,
                user_input=user_input,
                system_instruction=system_instruction,
                thinking_level=tier.thinking_level,
                max_output_tokens=max_output_tokens,
                previous_interaction_id=previous_interaction_id,
                background=background,
                store=tier.store_state,
                response_format=response_format,
                tools=tools,
            )
            try:
                timeline = self._client.execute_turn(req, cancel_token=cancel_token)
                return timeline, tier.primary_model, False, total_attempts
            except RetryableTransportError as exc:
                if exc.status_code not in retry.retryable_status_codes:
                    raise
                last_exc = exc
                if total_attempts < retry.max_attempts and delay > 0:
                    self._sleep(delay)
                    delay = min(delay * retry.backoff_multiplier, retry.max_backoff_seconds)

        if retry.fallback_on_exhaustion and tier.fallback_model != tier.primary_model:
            total_attempts += 1
            fallback_req = InteractionTurnRequest(
                model=tier.fallback_model,
                user_input=user_input,
                system_instruction=system_instruction,
                thinking_level=tier.thinking_level,
                max_output_tokens=max_output_tokens,
                previous_interaction_id=previous_interaction_id,
                background=background,
                store=tier.store_state,
                response_format=response_format,
                tools=tools,
            )
            timeline = self._client.execute_turn(fallback_req, cancel_token=cancel_token)
            return timeline, tier.fallback_model, True, total_attempts

        assert last_exc is not None
        raise last_exc
