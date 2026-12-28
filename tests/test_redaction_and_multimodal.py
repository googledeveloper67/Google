"""Tests for BoundaryRedactor and transport-agnostic multimodal I/O adapters."""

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
    AsyncSpeechSynthesisAdapter,
    BidiLiveSessionAdapter,
    BoundaryRedactor,
    CancellationToken,
    FixtureReplayStreamTransport,
    InteractionCancelledError,
    MultimodalDisabledError,
    MultimodalTransportError,
    SpeechTranslationAdapter,
    UnsupportedLocaleError,
    load_multimodal_config,
    load_runtime_config,
)


class _TransientDropBidiTransport:
    """Drops first turn with recoverable WebSocket 1011, succeeds on resumed session."""

    def __init__(self) -> None:
        self.open_tokens: list[str | None] = []
        self._failed_once = False

    def open_session(self, *, resumption_token: str | None = None) -> dict[str, Any]:
        self.open_tokens.append(resumption_token)
        return {"session_id": f"sess-{len(self.open_tokens)}", "resumption_token": "res-tok-77"}

    def send_bidi_turn(
        self,
        *,
        prompt_text: str,
        audio_b64: str | None,
        resumption_token: str | None,
    ) -> list[dict[str, Any]]:
        del audio_b64
        if not self._failed_once:
            self._failed_once = True
            raise MultimodalTransportError("WebSocket 1011 internal error", close_code=1011)
        return [
            {
                "seq": 1,
                "event_type": "server_transcript",
                "transcript": f"Resumed({resumption_token}): {prompt_text}",
                "audio_b64": "",
                "latency_ms": 140.0,
            }
        ]

    def send_interrupt(self, *, session_id: str) -> dict[str, Any]:
        return {"session_id": session_id, "interrupted": True}

    def translate_speech(self, **kwargs: Any) -> dict[str, Any]:
        return kwargs

    def synthesize_speech(self, **kwargs: Any) -> dict[str, Any]:
        return kwargs


class TestBoundaryRedactionAndMultimodalAdapters(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_runtime_config({"REFOLD_ENV": "dev"}, workspace_root=REPO_ROOT)
        self.mm_cfg = load_multimodal_config(self.cfg)
        self.redactor = BoundaryRedactor.from_configs(self.cfg)
        self.replay_transport = FixtureReplayStreamTransport(
            REPO_ROOT / "evals" / "fixtures" / "phase3_multimodal_replay.json"
        )

    def test_boundary_redactor_scrubs_secrets_and_pii_across_text_and_nested_payloads(self) -> None:
        fake_gkey = "AIza" + "B" * 35
        fake_oauth = "ya29." + "a0AfH6SM_fake_token_value_12345"
        raw = {
            "api_key": "plain-secret-val",
            "note": (
                f"Key={fake_gkey}, OAuth={fake_oauth}, "
                "SA=runner@my-proj.iam.gserviceaccount.com, "
                "Contact=alice.smith@biolab.edu or +1 (415) 555-0199"
            ),
            "headers": {"Authorization": "Bearer super_secret_bearer_token"},
        }
        scrubbed = self.redactor.scrub_payload(raw)
        serialized = str(scrubbed.data)
        self.assertGreaterEqual(scrubbed.redacted_count, 6)
        self.assertNotIn(fake_gkey, serialized)
        self.assertNotIn(fake_oauth, serialized)
        self.assertNotIn("runner@my-proj.iam.gserviceaccount.com", serialized)
        self.assertNotIn("alice.smith@biolab.edu", serialized)
        self.assertNotIn("555-0199", serialized)
        self.assertNotIn("super_secret_bearer_token", serialized)
        self.assertIn("[REDACTED_SECRET]", serialized)
        self.assertIn("[REDACTED_PII]", serialized)

    def test_bidi_live_session_reconnect_with_resumption_token_and_barge_in(self) -> None:
        sleeps: list[float] = []
        drop_transport = _TransientDropBidiTransport()
        bidi = BidiLiveSessionAdapter(
            self.cfg,
            self.mm_cfg,
            self.redactor,
            transport=drop_transport,
            sleep_fn=sleeps.append,
        )
        frames = bidi.send_turn(prompt_text="Ask pi@lab.org about status")
        self.assertEqual(len(frames), 1)
        self.assertEqual(bidi.reconnect_attempts, 1)
        self.assertEqual(drop_transport.open_tokens, [None, "res-tok-77"])
        self.assertEqual(sleeps, [0.1])
        self.assertNotIn("pi@lab.org", frames[0].caption_text)
        self.assertIn("[REDACTED_PII]", frames[0].caption_text)

        intr = bidi.barge_in_interrupt()
        self.assertTrue(intr["interrupted"])

    def test_fixture_replay_scrubs_egress_pii_and_capability_flags_gate_adapters(self) -> None:
        bidi = BidiLiveSessionAdapter(
            self.cfg,
            self.mm_cfg,
            self.redactor,
            transport=self.replay_transport,
        )
        frames = bidi.send_turn(prompt_text="Status check")
        self.assertNotIn("researcher@institute.org", frames[0].caption_text)
        self.assertGreaterEqual(frames[0].redacted_count, 1)

        # Disabled flag fails closed
        disabled_bidi = BidiLiveSessionAdapter(
            self.cfg,
            self.mm_cfg,
            self.redactor,
            transport=self.replay_transport,
            env={"REFOLD_AUDIO_BIDI_ENABLED": "false"},
        )
        with self.assertRaises(MultimodalDisabledError):
            disabled_bidi.connect()

    def test_speech_translation_locale_allowlist_and_latency_budget(self) -> None:
        s2s = SpeechTranslationAdapter(
            self.mm_cfg,
            self.redactor,
            transport=self.replay_transport,
        )
        ok = s2s.translate_turn(
            source_locale="en-US",
            target_locale="ja-JP",
            transcript="Candidate survived; email lead@lab.org",
        )
        self.assertTrue(ok.within_latency_budget)
        self.assertNotIn("lead@lab.org", ok.source_caption)
        self.assertTrue(ok.translated_caption)

        with self.assertRaises(UnsupportedLocaleError):
            s2s.translate_turn(
                source_locale="en-US",
                target_locale="tlh-KL",
                transcript="Unsupported Klingon locale",
            )

    def test_async_speech_synthesis_redacts_before_synthesis_and_honors_cancel(self) -> None:
        seen_inputs: list[str] = []

        class _InspectingTtsTransport(FixtureReplayStreamTransport):
            def synthesize_speech(self, *, sanitized_text: str, audio_encoding: str) -> dict[str, Any]:
                seen_inputs.append(sanitized_text)
                return super().synthesize_speech(
                    sanitized_text=sanitized_text, audio_encoding=audio_encoding
                )

        tts_transport = _InspectingTtsTransport(
            REPO_ROOT / "evals" / "fixtures" / "phase3_multimodal_replay.json"
        )
        tts = AsyncSpeechSynthesisAdapter(self.mm_cfg, self.redactor, transport=tts_transport)
        secret_key = "AIza" + "Z" * 35
        job = tts.synthesize(f"Read summary with {secret_key} and bob@corp.com")
        self.assertEqual(job.status, "completed")
        self.assertEqual(job.redacted_count, 2)
        self.assertNotIn(secret_key, seen_inputs[0])
        self.assertNotIn("bob@corp.com", seen_inputs[0])

        # Idempotent cache hit on identical sanitized text
        job2 = tts.synthesize(f"Read summary with {secret_key} and bob@corp.com")
        self.assertEqual(job.job_id, job2.job_id)
        self.assertEqual(len(seen_inputs), 1)

        tok = CancellationToken()
        tok.cancel()
        with self.assertRaises(InteractionCancelledError):
            tts.synthesize("Cancel me", cancel_token=tok)


if __name__ == "__main__":
    unittest.main()
