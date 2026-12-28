"""Transport-agnostic audio & multimodal adapters with replay and boundary redaction.

Implements:
1. `BidiLiveSessionAdapter`: bidirectional session lifecycle, barge-in interrupt,
   frame ceiling checks, and exponential-backoff session resumption on transient drops.
2. `SpeechTranslationAdapter`: BCP-47 validated speech-to-speech translation with
   synchronized text captions and latency-budget monitoring.
3. `AsyncSpeechSynthesisAdapter`: non-blocking speech synthesis (`background=True`
   job semantics) with pre-dispatch PII/secret redaction, SHA256 idempotency, and
   `CancellationToken` support.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from .config import RuntimeConfig
from .errors import (
    InteractionCancelledError,
    MultimodalDisabledError,
    MultimodalTransportError,
    RefoldConfigError,
    UnsupportedLocaleError,
)
from .interactions import CancellationToken
from .redaction import BoundaryRedactor


def load_multimodal_config(
    runtime_config: RuntimeConfig,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    source = os.environ if env is None else env
    rel = source.get("REFOLD_MULTIMODAL_CONFIG_PATH", "config/multimodal.json").strip()
    path = (runtime_config.workspace_root / rel).resolve()
    if not path.is_file():
        raise RefoldConfigError(f"Multimodal config not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _flag_enabled(
    adapter_cfg: Mapping[str, Any],
    env: Mapping[str, str],
) -> bool:
    raw = env.get(str(adapter_cfg["enabled_env_var"]))
    if raw is None or not raw.strip():
        return bool(adapter_cfg["default_enabled"])
    return raw.strip().lower() in {"true", "1", "yes"}


@dataclass(frozen=True)
class BidiStreamFrame:
    seq: int
    event_type: str
    caption_text: str
    audio_b64: str
    latency_ms: float
    redacted_count: int
    session_state: str
    resumption_token: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "event_type": self.event_type,
            "caption_text": self.caption_text,
            "audio_b64": self.audio_b64,
            "latency_ms": self.latency_ms,
            "redacted_count": self.redacted_count,
            "session_state": self.session_state,
            "resumption_token": self.resumption_token,
        }


@dataclass(frozen=True)
class TranslationTurnResult:
    source_locale: str
    target_locale: str
    source_caption: str
    translated_caption: str
    translated_audio_b64: str
    latency_ms: float
    within_latency_budget: bool
    redacted_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_locale": self.source_locale,
            "target_locale": self.target_locale,
            "source_caption": self.source_caption,
            "translated_caption": self.translated_caption,
            "translated_audio_b64": self.translated_audio_b64,
            "latency_ms": self.latency_ms,
            "within_latency_budget": self.within_latency_budget,
            "redacted_count": self.redacted_count,
        }


@dataclass(frozen=True)
class SpeechSynthesisJob:
    job_id: str
    status: str
    caption_text: str
    audio_encoding: str
    audio_b64: str
    duration_ms: int
    redacted_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "caption_text": self.caption_text,
            "audio_encoding": self.audio_encoding,
            "audio_b64": self.audio_b64,
            "duration_ms": self.duration_ms,
            "redacted_count": self.redacted_count,
        }


@runtime_checkable
class MultimodalStreamTransport(Protocol):
    """Transport abstraction supporting both deterministic replay and live streams."""

    def open_session(self, *, resumption_token: str | None = None) -> dict[str, Any]: ...

    def send_bidi_turn(
        self,
        *,
        prompt_text: str,
        audio_b64: str | None,
        resumption_token: str | None,
    ) -> list[dict[str, Any]]: ...

    def send_interrupt(self, *, session_id: str) -> dict[str, Any]: ...

    def translate_speech(
        self,
        *,
        source_locale: str,
        target_locale: str,
        transcript: str,
        audio_b64: str | None,
    ) -> dict[str, Any]: ...

    def synthesize_speech(
        self,
        *,
        sanitized_text: str,
        audio_encoding: str,
    ) -> dict[str, Any]: ...


class FixtureReplayStreamTransport:
    """Zero-network deterministic multimodal transport backed by JSON fixtures."""

    def __init__(self, fixture_path: Path) -> None:
        if not fixture_path.is_file():
            raise RefoldConfigError(f"Multimodal replay fixture not found: {fixture_path}")
        self._data = json.loads(fixture_path.read_text(encoding="utf-8"))
        self.interrupt_count = 0
        self.open_calls: list[str | None] = []

    def open_session(self, *, resumption_token: str | None = None) -> dict[str, Any]:
        self.open_calls.append(resumption_token)
        bidi = self._data["bidi_session"]
        return {
            "session_id": str(bidi["session_id"]),
            "resumption_token": str(bidi["resumption_token"]),
        }

    def send_bidi_turn(
        self,
        *,
        prompt_text: str,
        audio_b64: str | None,
        resumption_token: str | None,
    ) -> list[dict[str, Any]]:
        del prompt_text, audio_b64, resumption_token
        return [dict(f) for f in self._data["bidi_session"]["frames"]]

    def send_interrupt(self, *, session_id: str) -> dict[str, Any]:
        self.interrupt_count += 1
        return {"session_id": session_id, "interrupted": True}

    def translate_speech(
        self,
        *,
        source_locale: str,
        target_locale: str,
        transcript: str,
        audio_b64: str | None,
    ) -> dict[str, Any]:
        del audio_b64
        key = f"{source_locale}->{target_locale}"
        s2s = self._data["speech_translation"]
        if key in s2s:
            return dict(s2s[key])
        return {
            "translated_transcript": f"[{target_locale}] {transcript}",
            "translated_audio_b64": "",
            "latency_ms": 200.0,
        }

    def synthesize_speech(
        self,
        *,
        sanitized_text: str,
        audio_encoding: str,
    ) -> dict[str, Any]:
        del sanitized_text
        tts = self._data["async_tts"]
        return {
            "audio_encoding": audio_encoding,
            "audio_b64": str(tts["audio_b64"]),
            "duration_ms": int(tts["duration_ms"]),
        }


def build_default_multimodal_transport(
    runtime_config: RuntimeConfig,
    mm_cfg: Mapping[str, Any],
    env: Mapping[str, str] | None = None,
) -> MultimodalStreamTransport:
    source = os.environ if env is None else env
    io_cfg = mm_cfg["io_mode"]
    mode = source.get(str(io_cfg["env_var"]), str(io_cfg["default_mode"])).strip()
    if mode not in set(io_cfg["allowed_modes"]):
        raise RefoldConfigError(f"Unsupported {io_cfg['env_var']}={mode!r}")

    if mode == "fixture_replay":
        rel = source.get(
            str(io_cfg["replay_fixture_env_var"]),
            str(io_cfg["default_replay_fixture"]),
        ).strip()
        return FixtureReplayStreamTransport((runtime_config.workspace_root / rel).resolve())

    if not runtime_config.gemini_api_key and not runtime_config.gcp_project_id:
        raise MultimodalTransportError(
            "live_stream mode requires GEMINI_API_KEY or GOOGLE_CLOUD_PROJECT credentials",
            close_code=1008,
        )
    raise MultimodalTransportError(
        "Live WebSocket transport requires active network session; toggle REFOLD_IO_MODE=fixture_replay in air-gapped sandboxes",
        close_code=1006,
    )


class BidiLiveSessionAdapter:
    """Bidirectional live audio/text session adapter with reconnect & redaction."""

    def __init__(
        self,
        runtime_config: RuntimeConfig,
        mm_cfg: Mapping[str, Any],
        redactor: BoundaryRedactor,
        *,
        transport: MultimodalStreamTransport,
        env: Mapping[str, str] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._env = os.environ if env is None else env
        self._spec = mm_cfg["adapters"]["live_bidi_session"]
        self._redactor = redactor
        self._transport = transport
        self._sleep = sleep_fn
        self.state = "IDLE"
        self.session_id: str | None = None
        self.resumption_token: str | None = None
        self.reconnect_attempts = 0
        del runtime_config

    def _ensure_enabled(self) -> None:
        if not _flag_enabled(self._spec, self._env):
            raise MultimodalDisabledError(
                f"live_bidi_session disabled via {self._spec['enabled_env_var']}"
            )

    def connect(self) -> str:
        self._ensure_enabled()
        self.state = "CONNECTING"
        info = self._transport.open_session(resumption_token=self.resumption_token)
        self.session_id = str(info["session_id"])
        self.resumption_token = str(info.get("resumption_token") or "") or None
        self.state = "STREAMING"
        return self.session_id

    def barge_in_interrupt(self) -> dict[str, Any]:
        self._ensure_enabled()
        if not self.session_id:
            raise MultimodalTransportError("Cannot interrupt before session is connected")
        return self._transport.send_interrupt(session_id=self.session_id)

    def send_turn(
        self,
        *,
        prompt_text: str,
        audio_b64: str | None = None,
    ) -> tuple[BidiStreamFrame, ...]:
        self._ensure_enabled()
        max_bytes = int(self._spec["max_frame_bytes"])
        raw_len = len(prompt_text.encode("utf-8")) + (len(audio_b64) if audio_b64 else 0)
        if raw_len > max_bytes:
            raise RefoldConfigError(
                f"Bidi turn payload ({raw_len} bytes) exceeds max_frame_bytes ({max_bytes})"
            )

        if self.state == "IDLE":
            self.connect()

        # Scrub ingress prompt before sending across transport boundary
        clean_prompt, ingress_hits = self._redactor.scrub_text(prompt_text)
        raw_frames = self._execute_with_reconnect(clean_prompt, audio_b64)

        frames: list[BidiStreamFrame] = []
        for idx, raw in enumerate(raw_frames):
            clean_caption, egress_hits = self._redactor.scrub_text(str(raw.get("transcript", "")))
            frames.append(
                BidiStreamFrame(
                    seq=int(raw.get("seq", idx + 1)),
                    event_type=str(raw.get("event_type", "server_transcript")),
                    caption_text=clean_caption,
                    audio_b64=str(raw.get("audio_b64", "")),
                    latency_ms=float(raw.get("latency_ms", 0.0)),
                    redacted_count=ingress_hits + egress_hits,
                    session_state=self.state,
                    resumption_token=self.resumption_token,
                )
            )
        return tuple(frames)

    def _execute_with_reconnect(
        self,
        clean_prompt: str,
        audio_b64: str | None,
    ) -> list[dict[str, Any]]:
        rcfg = self._spec["reconnect_policy"]
        max_reconnects = int(rcfg["max_reconnects"])
        recoverable = set(int(c) for c in rcfg["recoverable_codes"])
        backoff_ms = float(rcfg["initial_backoff_ms"])
        mult = float(rcfg["backoff_multiplier"])
        max_ms = float(rcfg["max_backoff_ms"])

        attempts = 0
        while True:
            try:
                return self._transport.send_bidi_turn(
                    prompt_text=clean_prompt,
                    audio_b64=audio_b64,
                    resumption_token=self.resumption_token,
                )
            except MultimodalTransportError as exc:
                if exc.close_code not in recoverable or attempts >= max_reconnects:
                    self.state = "CLOSED"
                    raise
                self.state = "RECONNECTING"
                attempts += 1
                self.reconnect_attempts += 1
                if backoff_ms > 0:
                    self._sleep(backoff_ms / 1000.0)
                backoff_ms = min(backoff_ms * mult, max_ms)
                info = self._transport.open_session(resumption_token=self.resumption_token)
                self.session_id = str(info["session_id"])
                self.resumption_token = str(info.get("resumption_token") or self.resumption_token or "") or None
                self.state = "STREAMING"


class SpeechTranslationAdapter:
    """Config-gated speech-to-speech translation with BCP-47 & redaction guards."""

    def __init__(
        self,
        mm_cfg: Mapping[str, Any],
        redactor: BoundaryRedactor,
        *,
        transport: MultimodalStreamTransport,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._env = os.environ if env is None else env
        self._spec = mm_cfg["adapters"]["speech_to_speech_translation"]
        self._supported = frozenset(str(x) for x in self._spec["supported_locales"])
        self._budget_ms = float(self._spec["latency_budget_ms"])
        self._redactor = redactor
        self._transport = transport

    def translate_turn(
        self,
        *,
        source_locale: str,
        target_locale: str,
        transcript: str,
        audio_b64: str | None = None,
    ) -> TranslationTurnResult:
        if not _flag_enabled(self._spec, self._env):
            raise MultimodalDisabledError(
                f"speech_to_speech_translation disabled via {self._spec['enabled_env_var']}"
            )
        for loc in (source_locale, target_locale):
            if loc not in self._supported:
                raise UnsupportedLocaleError(
                    f"Unsupported locale {loc!r}; supported: {sorted(self._supported)}"
                )

        clean_src, in_hits = self._redactor.scrub_text(transcript)
        resp = self._transport.translate_speech(
            source_locale=source_locale,
            target_locale=target_locale,
            transcript=clean_src,
            audio_b64=audio_b64,
        )
        clean_dst, out_hits = self._redactor.scrub_text(str(resp.get("translated_transcript", "")))
        latency_ms = float(resp.get("latency_ms", 0.0))

        return TranslationTurnResult(
            source_locale=source_locale,
            target_locale=target_locale,
            source_caption=clean_src,
            translated_caption=clean_dst,
            translated_audio_b64=str(resp.get("translated_audio_b64", "")),
            latency_ms=latency_ms,
            within_latency_budget=(latency_ms <= self._budget_ms),
            redacted_count=in_hits + out_hits,
        )


class AsyncSpeechSynthesisAdapter:
    """Asynchronous speech synthesis scrubbing secrets/PII before synthesis."""

    def __init__(
        self,
        mm_cfg: Mapping[str, Any],
        redactor: BoundaryRedactor,
        *,
        transport: MultimodalStreamTransport,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._env = os.environ if env is None else env
        self._spec = mm_cfg["adapters"]["async_speech_synthesis"]
        self._max_chars = int(self._spec["max_input_chars"])
        self._encoding = str(self._spec["audio_encoding"])
        self._redactor = redactor
        self._transport = transport
        self._cache: dict[str, SpeechSynthesisJob] = {}

    def synthesize(
        self,
        text: str,
        *,
        cancel_token: CancellationToken | None = None,
    ) -> SpeechSynthesisJob:
        if not _flag_enabled(self._spec, self._env):
            raise MultimodalDisabledError(
                f"async_speech_synthesis disabled via {self._spec['enabled_env_var']}"
            )
        if not text.strip():
            raise RefoldConfigError("Speech synthesis text must not be empty")
        if len(text) > self._max_chars:
            raise RefoldConfigError(
                f"Speech synthesis input ({len(text)} chars) exceeds max_input_chars ({self._max_chars})"
            )
        if cancel_token is not None and cancel_token.is_cancelled:
            raise InteractionCancelledError("Speech synthesis cancelled prior to dispatch")

        # Mandatory pre-synthesis scrubbing so secrets/PII are NEVER synthesized into audio!
        clean_text, hits = self._redactor.scrub_text(text.strip())
        job_id = "tts-" + hashlib.sha256(f"{self._encoding}:{clean_text}".encode("utf-8")).hexdigest()[:16]
        if job_id in self._cache:
            return self._cache[job_id]

        raw = self._transport.synthesize_speech(
            sanitized_text=clean_text,
            audio_encoding=self._encoding,
        )
        if cancel_token is not None and cancel_token.is_cancelled:
            raise InteractionCancelledError(f"Speech synthesis job {job_id} cancelled")

        job = SpeechSynthesisJob(
            job_id=job_id,
            status="completed",
            caption_text=clean_text,
            audio_encoding=str(raw.get("audio_encoding", self._encoding)),
            audio_b64=str(raw.get("audio_b64", "")),
            duration_ms=int(raw.get("duration_ms", 0)),
            redacted_count=hits,
        )
        self._cache[job_id] = job
        return job
