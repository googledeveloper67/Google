"""Tests for stateful Interactions wrapper: sync, chaining, background backoff/cancel, steps."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from refold_grid import (  # noqa: E402
    CancellationToken,
    InteractionCancelledError,
    InteractionContractError,
    InteractionsClientWrapper,
    InteractionTimeoutError,
    InteractionTurnRequest,
    PollingPolicy,
    load_runtime_config,
)


class _ScriptedTransport:
    def __init__(self, create_resp: dict[str, Any], get_resps: list[dict[str, Any]] | None = None) -> None:
        self._create_resp = create_resp
        self._get_resps = list(get_resps or [])
        self.create_calls: list[dict[str, Any]] = []
        self.get_calls: list[str] = []
        self.cancel_calls: list[str] = []

    def create(self, **kwargs: Any) -> dict[str, Any]:
        self.create_calls.append(kwargs)
        return self._create_resp

    def get(self, id: str, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        self.get_calls.append(id)
        if self._get_resps:
            return self._get_resps.pop(0)
        return self._create_resp

    def cancel(self, id: str, **kwargs: Any) -> None:
        del kwargs
        self.cancel_calls.append(id)


class TestInteractionsClientWrapper(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_runtime_config({"REFOLD_ENV": "dev"}, workspace_root=REPO_ROOT)
        self.model = self.cfg.model_tiers["interactive_coding"].primary_model

    def test_sync_turn_and_previous_interaction_id_chaining_with_steps_normalization(self) -> None:
        t1_resp = {
            "id": "inter-101",
            "status": "completed",
            "steps": [
                {"type": "thought", "summary": "Planning tool call"},
                {
                    "type": "function_call",
                    "id": "call-1",
                    "name": "lookup_uniprot",
                    "arguments": {"accession": "P0DOW4"},
                },
                {
                    "type": "model_output",
                    "content": [{"type": "text", "text": "Need tool output first."}],
                },
            ],
            "usage": {"initial_input_tokens": 42, "output_tokens": 11},
        }
        transport1 = _ScriptedTransport(t1_resp)
        wrapper1 = InteractionsClientWrapper(self.cfg, transport=transport1)
        tool_spec = [{"type": "function", "name": "lookup_uniprot", "parameters": {"type": "object"}}]

        turn1 = wrapper1.execute_turn(
            InteractionTurnRequest(
                model=self.model,
                user_input="Fetch P0DOW4",
                system_instruction="Use tools carefully.",
                thinking_level="medium",
                max_output_tokens=512,
                tools=tool_spec,
            )
        )
        self.assertEqual(turn1.interaction_id, "inter-101")
        self.assertEqual(len(turn1.function_calls), 1)
        self.assertEqual(turn1.function_calls[0].tool_name, "lookup_uniprot")
        self.assertEqual(turn1.output_text, "Need tool output first.")
        self.assertEqual(turn1.input_tokens, 42)

        t2_resp = {
            "id": "inter-102",
            "status": "completed",
            "previous_interaction_id": turn1.interaction_id,
            "steps": [
                {"type": "model_output", "content": [{"type": "text", "text": "Resolved P0DOW4."}]}
            ],
        }
        transport2 = _ScriptedTransport(t2_resp)
        wrapper2 = InteractionsClientWrapper(self.cfg, transport=transport2)
        turn2 = wrapper2.execute_turn(
            InteractionTurnRequest(
                model=self.model,
                user_input=[
                    {
                        "type": "function_result",
                        "call_id": "call-1",
                        "name": "lookup_uniprot",
                        "result": {"gene": "Dsup"},
                    }
                ],
                system_instruction="Use tools carefully.",
                thinking_level="medium",
                max_output_tokens=512,
                previous_interaction_id=turn1.interaction_id,
                tools=tool_spec,
            )
        )
        self.assertEqual(turn2.previous_interaction_id, "inter-101")
        self.assertEqual(transport2.create_calls[0]["previous_interaction_id"], "inter-101")
        self.assertEqual(transport2.create_calls[0]["tools"], tool_spec)

    def test_background_polling_exponential_backoff_and_cancellation(self) -> None:
        sleeps: list[float] = []
        transport = _ScriptedTransport(
            {"id": "bg-1", "status": "in_progress", "steps": []},
            [
                {"id": "bg-1", "status": "in_progress", "steps": []},
                {
                    "id": "bg-1",
                    "status": "completed",
                    "steps": [{"type": "model_output", "content": [{"type": "text", "text": "Done"}]}],
                },
            ],
        )
        wrapper = InteractionsClientWrapper(self.cfg, transport=transport, sleep_fn=sleeps.append)
        policy = PollingPolicy(
            initial_interval_seconds=0.2,
            backoff_multiplier=2.0,
            max_interval_seconds=0.5,
            max_polls=5,
            terminal_statuses=frozenset({"completed", "failed", "cancelled"}),
            failure_statuses=frozenset({"failed", "cancelled"}),
        )
        timeline = wrapper.execute_turn(
            InteractionTurnRequest(
                model=self.model,
                user_input="Run async check",
                system_instruction="Be thorough.",
                thinking_level="high",
                max_output_tokens=1024,
                background=True,
                store=True,
            ),
            polling_override=policy,
        )
        self.assertEqual(timeline.output_text, "Done")
        self.assertEqual(timeline.poll_count, 2)
        self.assertEqual(sleeps, [0.2, 0.4])

        # Verify cooperative cancellation calls transport.cancel()
        token = CancellationToken()
        token.cancel()
        cancel_transport = _ScriptedTransport({"id": "bg-cancel", "status": "in_progress", "steps": []})
        cancel_wrapper = InteractionsClientWrapper(
            self.cfg, transport=cancel_transport, sleep_fn=lambda _: None
        )
        with self.assertRaises(InteractionCancelledError):
            cancel_wrapper.execute_turn(
                InteractionTurnRequest(
                    model=self.model,
                    user_input="Cancel me",
                    system_instruction="Sys",
                    thinking_level="low",
                    max_output_tokens=128,
                    background=True,
                ),
                cancel_token=token,
                polling_override=policy,
            )
        self.assertEqual(cancel_transport.cancel_calls, ["bg-cancel"])

    def test_background_timeout_and_legacy_contract_violations_fail_closed(self) -> None:
        stuck = _ScriptedTransport(
            {"id": "bg-timeout", "status": "in_progress", "steps": []},
            [{"id": "bg-timeout", "status": "in_progress", "steps": []}] * 4,
        )
        wrapper = InteractionsClientWrapper(self.cfg, transport=stuck, sleep_fn=lambda _: None)
        short_policy = PollingPolicy(
            initial_interval_seconds=0.0,
            backoff_multiplier=1.0,
            max_interval_seconds=0.0,
            max_polls=2,
            terminal_statuses=frozenset({"completed"}),
            failure_statuses=frozenset({"failed"}),
        )
        with self.assertRaises(InteractionTimeoutError):
            wrapper.execute_turn(
                InteractionTurnRequest(
                    model=self.model,
                    user_input="Timeout test",
                    system_instruction="Sys",
                    thinking_level="low",
                    max_output_tokens=128,
                    background=True,
                ),
                polling_override=short_policy,
            )

        # Reject legacy `.outputs` in payload and `response_mime_type` in request
        legacy_transport = _ScriptedTransport({"id": "bad-1", "outputs": [], "steps": []})
        legacy_wrapper = InteractionsClientWrapper(self.cfg, transport=legacy_transport)
        with self.assertRaisesRegex(InteractionContractError, "outputs"):
            legacy_wrapper.execute_turn(
                InteractionTurnRequest(
                    model=self.model,
                    user_input="Hi",
                    system_instruction="Sys",
                    thinking_level="low",
                    max_output_tokens=64,
                )
            )

        with self.assertRaisesRegex(InteractionContractError, "response_mime_type"):
            legacy_wrapper.execute_turn(
                InteractionTurnRequest(
                    model=self.model,
                    user_input="Hi",
                    system_instruction="Sys",
                    thinking_level="low",
                    max_output_tokens=64,
                    response_format={"response_mime_type": "application/json"},
                )
            )


if __name__ == "__main__":
    unittest.main()
