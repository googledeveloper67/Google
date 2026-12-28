"""Typed stateful Gemini Interactions API wrapper (`google-genai >= 2.0.0`).

Supports:
- Synchronous turns (`background=False`)
- Stateful multi-turn chaining via `previous_interaction_id` (resending turn-scoped
  `system_instruction`, `tools`, and `generation_config` for prefix cache reuse)
- Asynchronous `background=True` execution with exponential backoff polling,
  timeout enforcement, and cooperative `CancellationToken` + `interactions.cancel`
- `steps` timeline normalization (`NormalizedStep`, `InteractionTimeline`)
- Polymorphic `response_format` validated against configured `forbidden_legacy_fields`
"""

from __future__ import annotations

import importlib.metadata
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from .config import PollingPolicy, RuntimeConfig
from .errors import (
    DeprecationViolationError,
    InteractionCancelledError,
    InteractionContractError,
    InteractionTimeoutError,
)


def _semver_tuple(version_str: str) -> tuple[int, int, int]:
    parts: list[int] = []
    for seg in version_str.strip().split(".")[:3]:
        digits = "".join(c for c in seg if c.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2])


def verify_sdk_version(sdk_package: str, min_version: str) -> str:
    installed = importlib.metadata.version(sdk_package)
    if _semver_tuple(installed) < _semver_tuple(min_version):
        raise DeprecationViolationError(
            f"{sdk_package}=={installed} is below required minimum {min_version}"
        )
    return installed


class CancellationToken:
    """Thread-safe cooperative cancellation token for background polling."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()


@dataclass(frozen=True)
class NormalizedStep:
    """Immutable normalized representation of a single `Interaction` step."""

    index: int
    step_type: str
    text: str = ""
    thought_summary: str | None = None
    call_id: str | None = None
    tool_name: str | None = None
    tool_arguments: Mapping[str, Any] | None = None
    tool_result: Any = None


@dataclass(frozen=True)
class InteractionTimeline:
    """Normalized response returned by `InteractionsClientWrapper`."""

    interaction_id: str
    status: str
    model: str
    previous_interaction_id: str | None
    steps: tuple[NormalizedStep, ...]
    poll_count: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None

    @property
    def output_text(self) -> str:
        """Concatenate text strictly from normalized `model_output` steps."""
        return "\n".join(
            step.text for step in self.steps if step.step_type == "model_output" and step.text
        ).strip()

    @property
    def function_calls(self) -> tuple[NormalizedStep, ...]:
        return tuple(step for step in self.steps if step.step_type == "function_call")


@dataclass(frozen=True)
class InteractionTurnRequest:
    """Turn-scoped request parameters for `client.interactions.create`."""

    model: str
    user_input: str | Sequence[Mapping[str, Any]]
    system_instruction: str
    thinking_level: str
    max_output_tokens: int
    temperature: float = 0.0
    previous_interaction_id: str | None = None
    background: bool = False
    store: bool = True
    response_format: Mapping[str, Any] | None = None
    tools: Sequence[Mapping[str, Any]] = field(default_factory=tuple)


@runtime_checkable
class InteractionsTransport(Protocol):
    """Protocol abstracting `genai.Client().interactions` for deterministic tests."""

    def create(self, **kwargs: Any) -> Any: ...

    def get(self, id: str, **kwargs: Any) -> Any: ...


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def normalize_steps_timeline(
    raw_interaction: Any,
    *,
    requested_model: str,
    previous_interaction_id: str | None,
    poll_count: int,
    forbidden_legacy_fields: frozenset[str],
) -> InteractionTimeline:
    """Normalize `interaction.steps` into an immutable `InteractionTimeline`."""
    if isinstance(raw_interaction, Mapping):
        present_legacy = sorted(forbidden_legacy_fields.intersection(raw_interaction.keys()))
        if present_legacy:
            raise InteractionContractError(
                f"Legacy fields forbidden by Interactions contract present in payload: {present_legacy}"
            )

    interaction_id = str(_field(raw_interaction, "id") or "").strip()
    if not interaction_id:
        raise InteractionContractError("Interaction payload missing non-empty 'id'")

    status = str(_field(raw_interaction, "status") or "completed").strip().lower()
    model = str(_field(raw_interaction, "model") or requested_model).strip()
    prev_id = _field(raw_interaction, "previous_interaction_id", previous_interaction_id)

    raw_steps = _field(raw_interaction, "steps")
    if raw_steps is None:
        raise InteractionContractError("Interaction payload missing 'steps' timeline")

    normalized: list[NormalizedStep] = []
    for idx, step in enumerate(raw_steps):
        stype = str(_field(step, "type") or "unknown").strip()
        if stype in {"model_output", "user_input"}:
            contents = _field(step, "content") or []
            texts: list[str] = []
            for part in contents:
                if str(_field(part, "type") or "") == "text":
                    txt = _field(part, "text")
                    if txt:
                        texts.append(str(txt))
            normalized.append(NormalizedStep(index=idx, step_type=stype, text="\n".join(texts)))
        elif stype == "thought":
            summary = _field(step, "summary")
            normalized.append(
                NormalizedStep(
                    index=idx,
                    step_type=stype,
                    thought_summary=str(summary) if summary is not None else None,
                )
            )
        elif stype == "function_call":
            args = _field(step, "arguments")
            normalized.append(
                NormalizedStep(
                    index=idx,
                    step_type=stype,
                    call_id=str(_field(step, "id") or ""),
                    tool_name=str(_field(step, "name") or ""),
                    tool_arguments=dict(args) if isinstance(args, Mapping) else {},
                )
            )
        elif stype == "function_result":
            normalized.append(
                NormalizedStep(
                    index=idx,
                    step_type=stype,
                    call_id=str(_field(step, "call_id") or ""),
                    tool_name=str(_field(step, "name") or ""),
                    tool_result=_field(step, "result"),
                )
            )
        elif stype in {
            "google_search_call",
            "google_search_result",
            "code_execution_call",
            "code_execution_result",
            "url_context_call",
            "url_context_result",
        }:
            payload = _field(step, "arguments") or _field(step, "result")
            normalized.append(
                NormalizedStep(
                    index=idx,
                    step_type=stype,
                    call_id=str(_field(step, "id") or _field(step, "call_id") or ""),
                    tool_name=stype,
                    tool_result=payload,
                )
            )
        else:
            normalized.append(NormalizedStep(index=idx, step_type=stype))

    usage = _field(raw_interaction, "usage")
    in_tok = _field(usage, "initial_input_tokens") if usage is not None else None
    out_tok = _field(usage, "output_tokens") if usage is not None else None

    return InteractionTimeline(
        interaction_id=interaction_id,
        status=status,
        model=model,
        previous_interaction_id=str(prev_id) if prev_id else None,
        steps=tuple(normalized),
        poll_count=poll_count,
        input_tokens=int(in_tok) if isinstance(in_tok, int) else None,
        output_tokens=int(out_tok) if isinstance(out_tok, int) else None,
    )


class InteractionsClientWrapper:
    """Stateful wrapper over `client.interactions` enforcing ReFold-Grid contracts."""

    def __init__(
        self,
        runtime_config: RuntimeConfig,
        *,
        transport: InteractionsTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._cfg = runtime_config
        self._transport = transport
        self._sleep = sleep_fn

    def _get_transport(self) -> InteractionsTransport:
        if self._transport is not None:
            return self._transport
        verify_sdk_version(self._cfg.sdk_package, self._cfg.min_sdk_version)
        from google import genai

        http_options: dict[str, Any] = {"base_url": self._cfg.endpoint}
        if self._cfg.api_revision:
            http_options["headers"] = {self._cfg.api_revision_header: self._cfg.api_revision}

        if self._cfg.gemini_api_key:
            client = genai.Client(
                enterprise=True,
                api_key=self._cfg.gemini_api_key,
                http_options=http_options,
            )
        else:
            client = genai.Client(
                enterprise=True,
                project=self._cfg.gcp_project_id or None,
                location=self._cfg.location,
                http_options=http_options,
            )
        self._transport = client.interactions  # type: ignore[assignment]
        return self._transport  # type: ignore[return-value]

    def execute_turn(
        self,
        request: InteractionTurnRequest,
        *,
        cancel_token: CancellationToken | None = None,
        polling_override: PollingPolicy | None = None,
    ) -> InteractionTimeline:
        """Execute a single synchronous or background-polled Interactions turn."""
        if request.background and not request.store:
            raise InteractionContractError(
                "background=True requires store=True per Interactions API contract"
            )

        if request.response_format is not None:
            forbidden_hit = sorted(
                self._cfg.forbidden_legacy_fields.intersection(request.response_format.keys())
            )
            if forbidden_hit:
                raise InteractionContractError(
                    f"Legacy fields {forbidden_hit} forbidden; use polymorphic response_format with 'mime_type'"
                )
            if not request.response_format.get("type") or not request.response_format.get("schema"):
                raise InteractionContractError(
                    "Polymorphic response_format requires 'type' and 'schema'"
                )

        if isinstance(request.user_input, str):
            formatted_input: list[Mapping[str, Any]] = [
                {
                    "type": "user_input",
                    "content": [{"type": "text", "text": request.user_input}],
                }
            ]
        else:
            formatted_input = list(request.user_input)

        kwargs: dict[str, Any] = {
            "api_version": self._cfg.api_version,
            "model": request.model,
            "system_instruction": request.system_instruction,
            "input": formatted_input,
            "background": request.background,
            "store": request.store,
            "generation_config": {
                "thinking_level": request.thinking_level,
                "max_output_tokens": request.max_output_tokens,
                "temperature": request.temperature,
            },
        }
        if request.previous_interaction_id:
            kwargs["previous_interaction_id"] = request.previous_interaction_id
        if request.response_format is not None:
            kwargs["response_format"] = dict(request.response_format)
        if request.tools:
            kwargs["tools"] = [dict(t) for t in request.tools]
        if self._cfg.api_revision:
            kwargs["extra_headers"] = {self._cfg.api_revision_header: self._cfg.api_revision}

        transport = self._get_transport()
        raw = transport.create(**kwargs)
        poll_count = 0

        if request.background:
            raw, poll_count = self._poll_background(
                transport,
                raw,
                cancel_token=cancel_token,
                policy=polling_override or self._cfg.polling_policy,
            )

        timeline = normalize_steps_timeline(
            raw,
            requested_model=request.model,
            previous_interaction_id=request.previous_interaction_id,
            poll_count=poll_count,
            forbidden_legacy_fields=self._cfg.forbidden_legacy_fields,
        )
        if timeline.status in (polling_override or self._cfg.polling_policy).failure_statuses:
            raise InteractionContractError(
                f"Interaction {timeline.interaction_id} terminated with status={timeline.status!r}"
            )
        return timeline

    def _poll_background(
        self,
        transport: InteractionsTransport,
        initial_interaction: Any,
        *,
        cancel_token: CancellationToken | None,
        policy: PollingPolicy,
    ) -> tuple[Any, int]:
        current = initial_interaction
        interaction_id = str(_field(current, "id") or "").strip()
        if not interaction_id:
            raise InteractionContractError("Background interaction missing 'id' for polling")

        delay = policy.initial_interval_seconds
        polls = 0

        while True:
            if cancel_token is not None and cancel_token.is_cancelled:
                cancel_fn = getattr(transport, "cancel", None)
                if callable(cancel_fn):
                    cancel_fn(interaction_id, api_version=self._cfg.api_version)
                raise InteractionCancelledError(
                    f"Cancelled background interaction {interaction_id} after {polls} poll(s)"
                )

            status = str(_field(current, "status") or "").strip().lower()
            if status in policy.terminal_statuses:
                return current, polls

            if polls >= policy.max_polls:
                raise InteractionTimeoutError(
                    f"Interaction {interaction_id} exceeded max_polls={policy.max_polls} (last status={status!r})"
                )

            if delay > 0:
                self._sleep(delay)
            delay = min(delay * policy.backoff_multiplier, policy.max_interval_seconds)
            polls += 1
            current = transport.get(interaction_id, api_version=self._cfg.api_version)
