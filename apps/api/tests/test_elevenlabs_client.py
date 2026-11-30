import ast
import json
import logging
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from jobn_api.application_models import ApplicationState
from jobn_api.elevenlabs_client import (
    DEFAULT_ELEVENLABS_BASE_URL,
    DEFAULT_ELEVENLABS_MODEL_ID,
    DEFAULT_OUTPUT_FORMAT,
    HARD_MAX_AUDIO_BYTES,
    ElevenLabsAudioResult,
    ElevenLabsAuthError,
    ElevenLabsAuthorizationError,
    ElevenLabsClient,
    ElevenLabsConfigurationError,
    ElevenLabsNetworkError,
    ElevenLabsNotFoundError,
    ElevenLabsRateLimitError,
    ElevenLabsRequestRejectedError,
    ElevenLabsResponseError,
    ElevenLabsUpstreamError,
    ElevenLabsValidationError,
    build_tts_payload,
    validate_elevenlabs_base_url,
    validate_voice_id,
)
from jobn_api.matching_models import EligibilityState
from jobn_api.voice_briefing import (
    MAX_TRANSCRIPT_CHARS,
    ApplicationBriefingData,
    MatchBriefingData,
    VoiceBriefing,
    VoiceBriefingMetadata,
    build_voice_briefing,
)

CLIENT_SOURCE_PATH = Path(__file__).resolve().parents[1] / "jobn_api" / "elevenlabs_client.py"
TEST_API_KEY = "sk_test_super_secret_elevenlabs_key_987654321"
TEST_VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"
FAKE_MP3_BYTES = b"ID3\x03\x00\x00\x00\x00\x00\x0fFAKE_MP3_AUDIO_PAYLOAD_BYTES"


def _sample_match_briefing(language: str = "en") -> VoiceBriefing:
    return build_voice_briefing(
        MatchBriefingData(
            role_title="Systems Software Engineer",
            company="Northstar Labs",
            compatibility_score=86.0,
            evidence_coverage=90.0,
            verified_skills=["Rust", "Python"],
            skill_gaps=["Kubernetes"],
            unknowns=["Security clearance"],
            hard_constraint_conflicts=[],
            eligibility_state=EligibilityState.eligible,
        ),
        language=language,  # type: ignore[arg-type]
    )


def _sample_application_briefing(language: str = "en") -> VoiceBriefing:
    return build_voice_briefing(
        ApplicationBriefingData(
            role_title="Backend Engineer",
            company="Northstar Labs",
            state=ApplicationState.approved,
            resume_approved=True,
            cover_letter_attached=False,
            cover_letter_approved=False,
            required_question_count=2,
            confirmed_question_count=2,
            questions_needing_input_count=0,
            outstanding_sensitive_count=0,
            is_stale=False,
            is_ready=False,
        ),
        language=language,  # type: ignore[arg-type]
    )


class _CountingAsyncByteStream(httpx.AsyncByteStream):
    """Test stream that tracks exactly how many chunks were consumed by the client."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks
        self.chunks_yielded = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            self.chunks_yielded += 1
            yield chunk


def _recording_transport(
    handler_fn,
) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    recorded: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        recorded.append(request)
        return handler_fn(request)

    return httpx.MockTransport(_handler), recorded


# ---------------------------------------------------------------------------
# 1. Success Path & Official ElevenLabs API Contract
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["en", "es", "zh"])
async def test_synthesize_briefing_success_multilingual_default_model(
    language: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.chdir(tmp_path)
    briefing = _sample_match_briefing(language)

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "content-type": "audio/mpeg",
                "request-id": "req_elevenlabs_12345",
            },
            content=FAKE_MP3_BYTES,
        )

    transport, requests = _recording_transport(_ok_handler)
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=transport,
    )
    assert client.is_configured is True

    result = await client.synthesize_briefing(
        briefing,
        explicit_user_authorization=True,
    )

    assert isinstance(result, ElevenLabsAudioResult)
    assert result.audio_bytes == FAKE_MP3_BYTES
    assert result.byte_length == len(FAKE_MP3_BYTES)
    assert result.content_type == "audio/mpeg"
    assert result.model_id == DEFAULT_ELEVENLABS_MODEL_ID
    assert result.output_format == DEFAULT_OUTPUT_FORMAT
    assert result.language == language
    assert result.kind == "match"
    assert result.character_count == briefing.character_count
    assert result.request_id == "req_elevenlabs_12345"

    # Zero temporary audio files persisted to disk
    assert list(tmp_path.iterdir()) == []

    # Exact ElevenLabs HTTP contract verification
    assert len(requests) == 1
    req = requests[0]
    assert req.method == "POST"
    assert req.url.scheme == "https"
    assert req.url.host == "api.elevenlabs.io"
    assert req.url.path == f"/v1/text-to-speech/{TEST_VOICE_ID}"
    assert dict(req.url.params) == {"output_format": "mp3_44100_128"}
    assert req.headers["xi-api-key"] == TEST_API_KEY
    assert req.headers["content-type"] == "application/json"
    assert req.headers["accept"] == "audio/mpeg"

    body = json.loads(req.content.decode("utf-8"))
    # Per official ElevenLabs API docs, eleven_multilingual_v2 does NOT support language_code
    assert body == {
        "text": briefing.transcript,
        "model_id": "eleven_multilingual_v2",
    }
    assert "language_code" not in body


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("model_id", "language"),
    [
        ("eleven_flash_v2_5", "en"),
        ("eleven_flash_v2_5", "es"),
        ("eleven_flash_v2_5", "zh"),
        ("eleven_turbo_v2_5", "es"),
        ("eleven_v3", "zh"),
        ("eleven_v4", "en"),
    ],
)
async def test_synthesize_briefing_sends_language_code_for_supported_models(
    model_id: str,
    language: str,
):
    briefing = _sample_application_briefing(language)
    override_voice = "21m00Tcm4TlvDq8ikWAM"

    transport, requests = _recording_transport(
        lambda _req: httpx.Response(
            200,
            headers={
                "content-type": "audio/mpeg; charset=binary",
                "request-id": "unsafe header with spaces\r\n",
            },
            content=FAKE_MP3_BYTES,
        )
    )
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        model_id=model_id,
        output_format="mp3_22050_32",
        transport=transport,
    )

    result = await client.synthesize_briefing(
        briefing,
        explicit_user_authorization=True,
        voice_id=override_voice,
    )

    assert result.kind == "application"
    assert result.language == language
    assert result.model_id == model_id
    assert result.output_format == "mp3_22050_32"
    assert result.content_type == "audio/mpeg"
    assert result.request_id is None  # Malformed upstream request-id ignored safely

    assert len(requests) == 1
    req = requests[0]
    assert req.url.path == f"/v1/text-to-speech/{override_voice}"
    assert dict(req.url.params) == {"output_format": "mp3_22050_32"}
    body = json.loads(req.content.decode("utf-8"))
    assert body == {
        "text": briefing.transcript,
        "model_id": model_id,
        "language_code": language,
    }
    assert build_tts_payload(briefing, model_id=model_id) == body


# ---------------------------------------------------------------------------
# 2. Optionality, Missing Credentials & Explicit Authorization Gate
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("api_key", "voice_id"),
    [
        (None, None),
        ("", ""),
        ("   ", "   "),
        (TEST_API_KEY, None),
        (TEST_API_KEY, "   "),
        (None, TEST_VOICE_ID),
    ],
)
async def test_missing_credentials_graceful_and_zero_http_calls(
    api_key: str | None,
    voice_id: str | None,
):
    briefing = _sample_match_briefing("en")
    transport, requests = _recording_transport(
        lambda _req: pytest.fail("Transport must not be called when credentials are missing")
    )
    client = ElevenLabsClient(api_key=api_key, voice_id=voice_id, transport=transport)
    assert client.is_configured is False

    with pytest.raises(ElevenLabsConfigurationError) as exc_info:
        await client.synthesize_briefing(briefing, explicit_user_authorization=True)

    assert exc_info.value.code == "missing_credentials"
    assert requests == []
    # Deterministic voice briefings continue working completely offline
    assert build_voice_briefing(
        MatchBriefingData(
            role_title="Engineer",
            company="Acme",
            compatibility_score=75.0,
        )
    ).transcript


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_consent", [False, 0, 1, "yes", None])
async def test_requires_explicit_user_authorization_before_any_call(bad_consent: Any):
    briefing = _sample_match_briefing("en")
    transport, requests = _recording_transport(
        lambda _req: pytest.fail("Transport must not be called without explicit authorization")
    )
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=transport,
    )

    with pytest.raises(ElevenLabsAuthorizationError) as exc_info:
        await client.synthesize_briefing(
            briefing,
            explicit_user_authorization=bad_consent,
        )

    assert exc_info.value.code == "explicit_authorization_required"
    assert requests == []


@pytest.mark.asyncio
async def test_default_explicit_user_authorization_is_false():
    briefing = _sample_match_briefing("en")
    transport, requests = _recording_transport(
        lambda _req: pytest.fail("Default call must block without explicit authorization")
    )
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=transport,
    )

    with pytest.raises(ElevenLabsAuthorizationError) as exc_info:
        await client.synthesize_briefing(briefing)

    assert exc_info.value.code == "explicit_authorization_required"
    assert requests == []


# ---------------------------------------------------------------------------
# 3. Briefing Validation, Length Bounds & Defense-in-Depth Privacy Gate
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rejects_empty_whitespace_oversized_tampered_and_non_briefing_inputs():
    transport, requests = _recording_transport(
        lambda _req: pytest.fail("Invalid briefings must be rejected before any HTTP call")
    )
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=transport,
    )

    # Non-VoiceBriefing objects
    for invalid in ("plain string", {"transcript": "hi"}, None):
        with pytest.raises(ElevenLabsValidationError) as exc_info:
            await client.synthesize_briefing(
                invalid,  # type: ignore[arg-type]
                explicit_user_authorization=True,
            )
        assert exc_info.value.code == "invalid_briefing"

    # Empty and whitespace transcripts
    for blank in ("", "   \t  "):
        blank_briefing = VoiceBriefing.model_construct(
            kind="match",
            language="en",
            transcript=blank,
            character_count=len(blank),
            contains_sensitive_data=False,
            metadata=VoiceBriefingMetadata(),
        )
        with pytest.raises(ElevenLabsValidationError) as exc_info:
            await client.synthesize_briefing(blank_briefing, explicit_user_authorization=True)
        assert exc_info.value.code == "empty_transcript"

    # Oversized transcript (> MAX_TRANSCRIPT_CHARS)
    oversized_text = "A" * (MAX_TRANSCRIPT_CHARS + 1)
    oversized = VoiceBriefing.model_construct(
        kind="match",
        language="en",
        transcript=oversized_text,
        character_count=len(oversized_text),
        contains_sensitive_data=False,
        metadata=VoiceBriefingMetadata(),
    )
    with pytest.raises(ElevenLabsValidationError) as exc_info:
        await client.synthesize_briefing(oversized, explicit_user_authorization=True)
    assert exc_info.value.code == "transcript_too_long"

    # Mismatched character_count
    mismatch = VoiceBriefing.model_construct(
        kind="match",
        language="en",
        transcript="Valid short text.",
        character_count=99,
        contains_sensitive_data=False,
        metadata=VoiceBriefingMetadata(),
    )
    with pytest.raises(ElevenLabsValidationError) as exc_info:
        await client.synthesize_briefing(mismatch, explicit_user_authorization=True)
    assert exc_info.value.code == "invalid_briefing"

    # Tampered missing metadata
    bad_meta = VoiceBriefing.model_construct(
        kind="match",
        language="en",
        transcript="Valid short text.",
        character_count=len("Valid short text."),
        contains_sensitive_data=False,
        metadata=None,
    )
    with pytest.raises(ElevenLabsValidationError) as exc_info:
        await client.synthesize_briefing(bad_meta, explicit_user_authorization=True)
    assert exc_info.value.code == "invalid_briefing"

    # Control characters in transcript
    ctrl_text = "Hello\x00world"
    ctrl_briefing = VoiceBriefing.model_construct(
        kind="match",
        language="en",
        transcript=ctrl_text,
        character_count=len(ctrl_text),
        contains_sensitive_data=False,
        metadata=VoiceBriefingMetadata(),
    )
    with pytest.raises(ElevenLabsValidationError) as exc_info:
        await client.synthesize_briefing(ctrl_briefing, explicit_user_authorization=True)
    assert exc_info.value.code == "invalid_transcript"

    assert requests == []


@pytest.mark.asyncio
async def test_blocks_sensitive_flags_and_defense_in_depth_pii_leaks():
    transport, requests = _recording_transport(
        lambda _req: pytest.fail("Sensitive briefings must never leave the machine")
    )
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=transport,
    )

    flagged = VoiceBriefing(
        kind="application",
        language="en",
        transcript="Safe looking text.",
        character_count=len("Safe looking text."),
        contains_sensitive_data=True,
        metadata=VoiceBriefingMetadata(sensitive_content_included=False),
    )
    with pytest.raises(ElevenLabsValidationError) as exc_info:
        await client.synthesize_briefing(flagged, explicit_user_authorization=True)
    assert exc_info.value.code == "sensitive_data_blocked"

    meta_flagged = VoiceBriefing(
        kind="application",
        language="en",
        transcript="Safe looking text.",
        character_count=len("Safe looking text."),
        contains_sensitive_data=False,
        metadata=VoiceBriefingMetadata(sensitive_content_included=True),
    )
    with pytest.raises(ElevenLabsValidationError) as exc_info:
        await client.synthesize_briefing(meta_flagged, explicit_user_authorization=True)
    assert exc_info.value.code == "sensitive_data_blocked"

    # Manually crafted VoiceBriefing attempting to smuggle email, phone, URL, or address
    pii_payloads = [
        "Contact jane.doe@example.com about this role.",
        "Call +1-555-867-5309 for details.",
        "Portfolio at https://example.org/private-cv.",
        "Home office at 742 Evergreen Terrace.",
    ]
    for leaked in pii_payloads:
        crafted = VoiceBriefing(
            kind="match",
            language="en",
            transcript=leaked,
            character_count=len(leaked),
            contains_sensitive_data=False,
            metadata=VoiceBriefingMetadata(),
        )
        with pytest.raises(ElevenLabsValidationError) as exc_info:
            await client.synthesize_briefing(crafted, explicit_user_authorization=True)
        assert exc_info.value.code == "sensitive_data_blocked"
        assert leaked not in str(exc_info.value)

    assert requests == []


# ---------------------------------------------------------------------------
# 4. Configuration, Destination, Voice ID & Model Security Validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "",
        "http://api.elevenlabs.io",
        "https://evil.example.com",
        "https://api.elevenlabs.io.evil.com",
        "https://127.0.0.1",
        "https://localhost",
        "https://user:pass@api.elevenlabs.io",
        "https://api.elevenlabs.io:8443",
        "https://api.elevenlabs.io/v1/text-to-speech",
        "https://api.elevenlabs.io?foo=bar",
        "https://api.elevenlabs.io#frag",
        " https://api.elevenlabs.io ",
        "https://api.elevenlabs.io\r\n",
    ],
)
def test_rejects_unsafe_destinations(unsafe_url: str):
    with pytest.raises(ElevenLabsConfigurationError) as exc_info:
        validate_elevenlabs_base_url(unsafe_url)
    assert exc_info.value.code == "unsafe_destination"

    with pytest.raises(ElevenLabsConfigurationError) as init_exc:
        ElevenLabsClient(api_key=TEST_API_KEY, voice_id=TEST_VOICE_ID, base_url=unsafe_url)
    assert init_exc.value.code == "unsafe_destination"


@pytest.mark.parametrize(
    "valid_url",
    [
        DEFAULT_ELEVENLABS_BASE_URL,
        "https://api.elevenlabs.io/",
        "https://API.ELEVENLABS.IO:443",
    ],
)
def test_accepts_canonical_trusted_elevenlabs_urls(valid_url: str):
    assert validate_elevenlabs_base_url(valid_url) == "https://api.elevenlabs.io"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_voice_id",
    [
        "../voices",
        "voice/nested123",
        "voiceid?foo=bar",
        "voiceid#anchor",
        "voice id 1234",
        "short",
        "a" * 65,
        "voice\r\n123456",
    ],
)
async def test_rejects_invalid_voice_id_in_init_and_override(bad_voice_id: str):
    with pytest.raises(ElevenLabsConfigurationError) as exc_info:
        validate_voice_id(bad_voice_id)
    assert exc_info.value.code == "invalid_voice_id"

    with pytest.raises(ElevenLabsConfigurationError) as init_exc:
        ElevenLabsClient(api_key=TEST_API_KEY, voice_id=bad_voice_id)
    assert init_exc.value.code == "invalid_voice_id"

    transport, requests = _recording_transport(
        lambda _req: pytest.fail("Invalid voice_id override must block before HTTP")
    )
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=transport,
    )
    with pytest.raises(ElevenLabsConfigurationError) as call_exc:
        await client.synthesize_briefing(
            _sample_match_briefing("en"),
            explicit_user_authorization=True,
            voice_id=bad_voice_id,
        )
    assert call_exc.value.code == "invalid_voice_id"
    assert requests == []


def test_rejects_disallowed_models_formats_keys_and_limits():
    for bad_model in ("eleven_flash_v2", "eleven_turbo_v2", "eleven_monolingual_v1", "custom"):
        with pytest.raises(ElevenLabsConfigurationError) as exc_info:
            ElevenLabsClient(model_id=bad_model)
        assert exc_info.value.code == "invalid_model_id"

    for bad_format in ("pcm_44100", "wav", "mp3_44100_192", "../bad"):
        with pytest.raises(ElevenLabsConfigurationError) as exc_info:
            ElevenLabsClient(output_format=bad_format)
        assert exc_info.value.code == "invalid_output_format"

    bad_key = "sk_secret_injected_12345\r\nX-Injected: evil"
    with pytest.raises(ElevenLabsConfigurationError) as key_exc:
        ElevenLabsClient(api_key=bad_key)
    assert key_exc.value.code == "invalid_api_key"
    assert "sk_secret_injected_12345" not in str(key_exc.value)
    assert "X-Injected" not in str(key_exc.value)

    for bad_timeout in (0, -1.0, float("nan"), float("inf"), 999.0, True):
        with pytest.raises(ElevenLabsConfigurationError) as t_exc:
            ElevenLabsClient(read_timeout=bad_timeout)  # type: ignore[arg-type]
        assert t_exc.value.code == "invalid_configuration"

    for bad_limit in (0, -10, True, HARD_MAX_AUDIO_BYTES + 1):
        with pytest.raises(ElevenLabsConfigurationError) as l_exc:
            ElevenLabsClient(max_audio_bytes=bad_limit)  # type: ignore[arg-type]
        assert l_exc.value.code == "invalid_configuration"


# ---------------------------------------------------------------------------
# 5. Provider Error Mapping, Redirect Blocking, Timeouts & No Automatic Retries
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "expected_cls", "expected_code", "expected_retryable"),
    [
        (301, ElevenLabsUpstreamError, "redirect_blocked", False),
        (302, ElevenLabsUpstreamError, "redirect_blocked", False),
        (307, ElevenLabsUpstreamError, "redirect_blocked", False),
        (401, ElevenLabsAuthError, "provider_auth_failed", False),
        (403, ElevenLabsAuthError, "provider_forbidden", False),
        (404, ElevenLabsNotFoundError, "voice_or_resource_not_found", False),
        (400, ElevenLabsRequestRejectedError, "provider_validation_error", False),
        (422, ElevenLabsRequestRejectedError, "provider_validation_error", False),
        (429, ElevenLabsRateLimitError, "provider_rate_limited", True),
        (500, ElevenLabsUpstreamError, "provider_unavailable", True),
        (502, ElevenLabsUpstreamError, "provider_unavailable", True),
        (503, ElevenLabsUpstreamError, "provider_unavailable", True),
        (418, ElevenLabsUpstreamError, "provider_unexpected_status", False),
    ],
)
async def test_provider_http_errors_sanitized_and_never_retried(
    status_code: int,
    expected_cls: type[Exception],
    expected_code: str,
    expected_retryable: bool,
    caplog: pytest.LogCaptureFixture,
):
    briefing = _sample_match_briefing("en")
    raw_secret_body = (
        f'{{"detail":"RAW_PROVIDER_LEAK_MARKER api_key={TEST_API_KEY} '
        f'text={briefing.transcript}"}}'
    )
    headers = {"content-type": "application/json"}
    if 300 <= status_code < 400:
        headers["location"] = "https://evil.example.com/steal-api-key"

    transport, requests = _recording_transport(
        lambda _req: httpx.Response(status_code, headers=headers, text=raw_secret_body)
    )
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=transport,
    )

    with caplog.at_level(logging.DEBUG), pytest.raises(expected_cls) as exc_info:
        await client.synthesize_briefing(briefing, explicit_user_authorization=True)

    err = exc_info.value
    assert err.code == expected_code  # type: ignore[attr-defined]
    assert err.status_code == status_code  # type: ignore[attr-defined]
    assert err.retryable is expected_retryable  # type: ignore[attr-defined]

    # Single attempt ONLY — zero automatic retries and zero redirect hops
    assert len(requests) == 1

    # Secret, transcript, and raw provider body must NEVER leak
    combined_output = f"{err!s} {err!r} {caplog.text}"
    assert TEST_API_KEY not in combined_output
    assert briefing.transcript not in combined_output
    assert "RAW_PROVIDER_LEAK_MARKER" not in combined_output
    assert "evil.example.com" not in combined_output


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("transport_exc_factory", "expected_code"),
    [
        (lambda req: httpx.ConnectTimeout("connect timed out", request=req), "provider_timeout"),
        (lambda req: httpx.ReadTimeout("read timed out", request=req), "provider_timeout"),
        (lambda req: httpx.ConnectError("connection refused", request=req), "provider_connection_error"),
        (
            lambda req: httpx.RemoteProtocolError("protocol broken", request=req),
            "provider_connection_error",
        ),
    ],
)
async def test_network_and_timeout_errors_sanitized_single_attempt_no_cause_leak(
    transport_exc_factory,
    expected_code: str,
    caplog: pytest.LogCaptureFixture,
):
    briefing = _sample_match_briefing("en")

    def _failing_handler(request: httpx.Request) -> httpx.Response:
        raise transport_exc_factory(request)

    transport, requests = _recording_transport(_failing_handler)
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=transport,
    )

    with caplog.at_level(logging.DEBUG), pytest.raises(ElevenLabsNetworkError) as exc_info:
        await client.synthesize_briefing(briefing, explicit_user_authorization=True)

    err = exc_info.value
    assert err.code == expected_code
    assert err.status_code is None
    assert err.retryable is True
    assert err.__cause__ is None
    assert err.__suppress_context__ is True

    # Strictly 1 attempt (zero automatic retries)
    assert len(requests) == 1

    combined_output = f"{err!s} {err!r} {caplog.text}"
    assert TEST_API_KEY not in combined_output
    assert briefing.transcript not in combined_output


# ---------------------------------------------------------------------------
# 6. Audio Response Validation & Bounded Streaming Cap
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_content_type",
    [
        "",
        "application/json",
        "text/html",
        "text/plain",
        "application/octet-stream",
    ],
)
async def test_rejects_unexpected_content_type(bad_content_type: str):
    headers = {"content-type": bad_content_type} if bad_content_type else {}
    transport, requests = _recording_transport(
        lambda _req: httpx.Response(200, headers=headers, content=FAKE_MP3_BYTES)
    )
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=transport,
    )

    with pytest.raises(ElevenLabsResponseError) as exc_info:
        await client.synthesize_briefing(
            _sample_match_briefing("en"),
            explicit_user_authorization=True,
        )

    assert exc_info.value.code == "invalid_content_type"
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_rejects_empty_audio_body():
    transport, requests = _recording_transport(
        lambda _req: httpx.Response(200, headers={"content-type": "audio/mpeg"}, content=b"")
    )
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=transport,
    )

    with pytest.raises(ElevenLabsResponseError) as exc_info:
        await client.synthesize_briefing(
            _sample_match_briefing("en"),
            explicit_user_authorization=True,
        )

    assert exc_info.value.code == "empty_audio_response"
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_rejects_oversized_audio_via_content_length_without_consuming_stream():
    stream = _CountingAsyncByteStream([b"x" * 32 for _ in range(10)])
    transport, requests = _recording_transport(
        lambda _req: httpx.Response(
            200,
            headers={
                "content-type": "audio/mpeg",
                "content-length": "999999",
            },
            stream=stream,
        )
    )
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        max_audio_bytes=64,
        transport=transport,
    )

    with pytest.raises(ElevenLabsResponseError) as exc_info:
        await client.synthesize_briefing(
            _sample_match_briefing("en"),
            explicit_user_authorization=True,
        )

    assert exc_info.value.code == "audio_response_too_large"
    assert len(requests) == 1
    assert stream.chunks_yielded == 0


@pytest.mark.asyncio
async def test_rejects_oversized_chunked_stream_and_aborts_early():
    # No Content-Length header; 10 chunks of 32 bytes each, cap = 64 bytes -> aborts on chunk 3
    stream = _CountingAsyncByteStream([b"A" * 32 for _ in range(10)])
    transport, requests = _recording_transport(
        lambda _req: httpx.Response(
            200,
            headers={"content-type": "audio/mpeg"},
            stream=stream,
        )
    )
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        max_audio_bytes=64,
        transport=transport,
    )

    with pytest.raises(ElevenLabsResponseError) as exc_info:
        await client.synthesize_briefing(
            _sample_match_briefing("en"),
            explicit_user_authorization=True,
        )

    assert exc_info.value.code == "audio_response_too_large"
    assert len(requests) == 1
    assert stream.chunks_yielded == 3


# ---------------------------------------------------------------------------
# 7. Secret Leakage Guard, Zero Network on Init & Static Isolation Guard
# ---------------------------------------------------------------------------


def test_repr_never_exposes_api_key_or_audio_bytes():
    client = ElevenLabsClient(api_key=TEST_API_KEY, voice_id=TEST_VOICE_ID)
    client_repr = repr(client)
    assert TEST_API_KEY not in client_repr
    assert "sk_test_" not in client_repr
    assert "configured=True" in client_repr

    result = ElevenLabsAudioResult(
        audio_bytes=FAKE_MP3_BYTES,
        content_type="audio/mpeg",
        byte_length=len(FAKE_MP3_BYTES),
        model_id=DEFAULT_ELEVENLABS_MODEL_ID,
        output_format=DEFAULT_OUTPUT_FORMAT,
        language="en",
        kind="match",
        character_count=42,
    )
    result_repr = repr(result)
    assert "FAKE_MP3_AUDIO_PAYLOAD_BYTES" not in result_repr
    assert "byte_length=38" in result_repr


def test_instantiation_performs_zero_network_calls():
    transport, requests = _recording_transport(
        lambda _req: pytest.fail("Instantiation must never perform network calls")
    )
    client = ElevenLabsClient(
        api_key=TEST_API_KEY,
        voice_id=TEST_VOICE_ID,
        transport=transport,
    )
    assert client.is_configured is True
    assert requests == []


def test_explicit_constructor_injection_ignores_ambient_env_vars(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("ELEVENLABS_API_KEY", TEST_API_KEY)
    monkeypatch.setenv("JOBN_ELEVENLABS_API_KEY", TEST_API_KEY)
    monkeypatch.setenv("JOBN_ELEVENLABS_VOICE_ID", TEST_VOICE_ID)
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", TEST_VOICE_ID)

    client = ElevenLabsClient()
    assert client.is_configured is False


def test_client_module_has_no_sdk_vonage_or_filesystem_imports():
    tree = ast.parse(CLIENT_SOURCE_PATH.read_text(encoding="utf-8"))
    forbidden_roots = {
        "elevenlabs",
        "vonage",
        "os",
        "pathlib",
        "tempfile",
        "shutil",
        "subprocess",
        "urllib3",
        "requests",
    }
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    assert imported.isdisjoint(forbidden_roots), (
        f"Unexpected forbidden imports in elevenlabs_client.py: {imported & forbidden_roots}"
    )


# ---------------------------------------------------------------------------
# 8. Opt-In Live External Verification (PENDING_EXTERNAL_VERIFICATION)
# ---------------------------------------------------------------------------


_LIVE_API_KEY = os.getenv("ELEVENLABS_API_KEY") or os.getenv("JOBN_ELEVENLABS_API_KEY")
_LIVE_VOICE_ID = os.getenv("JOBN_ELEVENLABS_VOICE_ID") or os.getenv("ELEVENLABS_VOICE_ID")
_LIVE_ENABLED = (
    os.getenv("RUN_ELEVENLABS_INTEGRATION") == "1"
    and os.getenv("ELEVENLABS_LIVE_AUTHORIZED") == "1"
    and bool(_LIVE_API_KEY)
    and bool(_LIVE_VOICE_ID)
)


@pytest.mark.asyncio
@pytest.mark.skipif(
    not _LIVE_ENABLED,
    reason=(
        "Opt-in live ElevenLabs external verification test "
        "(PENDING_EXTERNAL_VERIFICATION; requires RUN_ELEVENLABS_INTEGRATION=1, "
        "ELEVENLABS_LIVE_AUTHORIZED=1, ELEVENLABS_API_KEY, and JOBN_ELEVENLABS_VOICE_ID)"
    ),
)
async def test_live_elevenlabs_tts_synthesis_opt_in():
    briefing = build_voice_briefing(
        MatchBriefingData(
            role_title="Software Engineer",
            company="Northstar Labs",
            compatibility_score=85.0,
            verified_skills=["Python"],
        ),
        language="en",
    )
    client = ElevenLabsClient(
        api_key=_LIVE_API_KEY,
        voice_id=_LIVE_VOICE_ID,
    )
    result = await client.synthesize_briefing(
        briefing,
        explicit_user_authorization=True,
    )
    assert result.content_type in ("audio/mpeg", "audio/mp3")
    assert result.byte_length > 100
    assert len(result.audio_bytes) == result.byte_length
