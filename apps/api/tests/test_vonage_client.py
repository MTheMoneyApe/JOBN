import ast
import inspect
import json
import os
from pathlib import Path

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from jobn_api.matching_models import EligibilityState
from jobn_api.voice_briefing import (
    MatchBriefingData,
    VoiceBriefing,
    VoiceBriefingMetadata,
    build_match_briefing,
)
from jobn_api.vonage_client import (
    VONAGE_VOICE_API_URL,
    VonageAuthError,
    VonageAuthorizationError,
    VonageClientError,
    VonageConfigurationError,
    VonageNetworkError,
    VonageProviderError,
    VonageRateLimitError,
    VonageResponseError,
    VonageValidationError,
    VonageVoiceClient,
)

TEST_APP_ID = "11111111-2222-3333-4444-555555555555"
TEST_VIRTUAL_NUMBER = "+447700900000"
TEST_TO_NUMBER = "+34600123456"
TEST_CALL_UUID = "63f61863-4a51-4f6b-86e1-46edebcf9356"
TEST_CONV_UUID = "CON-f972836a-550f-45fa-956c-12a2ab5b7d22"


@pytest.fixture(scope="module")
def ephemeral_rsa_keypair() -> tuple[str, str]:
    """Generate an ephemeral 2048-bit RSA keypair in memory for RS256 JWT tests."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    return private_pem, public_pem


def _sample_briefing(language: str = "es") -> VoiceBriefing:
    return build_match_briefing(
        MatchBriefingData(
            role_title="Senior Python Engineer",
            company="Acme Cloud",
            compatibility_score=86.0,
            evidence_coverage=80.0,
            verified_skills=["Python", "FastAPI"],
            skill_gaps=["Kubernetes"],
            eligibility_state=EligibilityState.eligible,
        ),
        language=language,  # type: ignore[arg-type]
    )


def test_default_client_is_unconfigured_and_masks_secrets(ephemeral_rsa_keypair):
    private_pem, _ = ephemeral_rsa_keypair

    unconfigured = VonageVoiceClient()
    assert unconfigured.is_configured is False
    assert unconfigured.endpoint_url == "https://api.nexmo.com/v1/calls"
    assert "configured=False" in repr(unconfigured)

    # Confirm no URL override parameter exists on constructor
    sig = inspect.signature(VonageVoiceClient.__init__)
    assert "base_url" not in sig.parameters
    assert "endpoint_url" not in sig.parameters
    assert "url" not in sig.parameters

    configured = VonageVoiceClient(
        application_id=TEST_APP_ID,
        private_key=private_pem,
        virtual_number=TEST_VIRTUAL_NUMBER,
    )
    assert configured.is_configured is True
    rendered = repr(configured)
    assert TEST_APP_ID not in rendered
    assert TEST_VIRTUAL_NUMBER not in rendered
    assert "447700900000" not in rendered
    assert "PRIVATE KEY" not in rendered
    assert private_pem[:32] not in rendered


def test_single_line_escaped_pem_private_key_is_accepted(ephemeral_rsa_keypair):
    private_pem, _ = ephemeral_rsa_keypair
    escaped_pem = private_pem.replace("\n", "\\n")
    client = VonageVoiceClient(
        application_id=TEST_APP_ID,
        private_key=escaped_pem,
        virtual_number="447700900000",
    )
    assert client.is_configured is True


def test_invalid_configuration_rejected_without_leaking_secrets():
    with pytest.raises(VonageConfigurationError) as exc_app:
        VonageVoiceClient(application_id="not-a-uuid")
    assert exc_app.value.code == "invalid_application_id"

    bad_key_secret = "-----BEGIN PRIVATE KEY-----\nSECRET_BROKEN_KEY_MATERIAL_999\n-----END PRIVATE KEY-----"
    with pytest.raises(VonageConfigurationError) as exc_key:
        VonageVoiceClient(private_key=bad_key_secret)
    assert exc_key.value.code == "invalid_private_key"
    assert "SECRET_BROKEN_KEY_MATERIAL_999" not in str(exc_key.value)

    # Non-RSA key (EC) rejected cleanly
    ec_pem = (
        ec.generate_private_key(ec.SECP256R1())
        .private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        .decode("ascii")
    )
    with pytest.raises(VonageConfigurationError) as exc_ec:
        VonageVoiceClient(private_key=ec_pem)
    assert exc_ec.value.code == "invalid_private_key"

    with pytest.raises(VonageConfigurationError) as exc_num:
        VonageVoiceClient(virtual_number="bad-number")
    assert exc_num.value.code == "invalid_virtual_number"

    with pytest.raises(VonageConfigurationError) as exc_ttl:
        VonageVoiceClient(jwt_ttl_seconds=10)
    assert exc_ttl.value.code == "invalid_jwt_ttl"

    with pytest.raises(VonageConfigurationError) as exc_timeout:
        VonageVoiceClient(read_timeout=0)
    assert exc_timeout.value.code == "invalid_timeout"


@pytest.mark.asyncio
async def test_place_call_success_verifies_method_host_jwt_to_from_inline_talk_ncco(
    ephemeral_rsa_keypair,
):
    private_pem, public_pem = ephemeral_rsa_keypair
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            201,
            json={
                "uuid": TEST_CALL_UUID,
                "status": "started",
                "direction": "outbound",
                "conversation_uuid": TEST_CONV_UUID,
            },
        )

    client = VonageVoiceClient(
        application_id=TEST_APP_ID,
        private_key=private_pem,
        virtual_number=TEST_VIRTUAL_NUMBER,
        transport=httpx.MockTransport(handler),
    )

    for lang, expected_bcp47 in (("en", "en-US"), ("es", "es-ES"), ("zh", "zh-CN")):
        captured.clear()
        briefing = _sample_briefing(lang)
        result = await client.place_briefing_call(
            briefing,
            to_number=TEST_TO_NUMBER,
            explicit_user_authorization=True,
        )
        assert len(captured) == 1
        req = captured[0]
        assert req.method == "POST"
        assert str(req.url) == VONAGE_VOICE_API_URL
        assert req.url.scheme == "https"
        assert req.url.host == "api.nexmo.com"
        assert req.url.path == "/v1/calls"

        auth_header = req.headers.get("authorization", "")
        assert auth_header.startswith("Bearer ")
        raw_token = auth_header.removeprefix("Bearer ")
        decoded = jwt.decode(raw_token, public_pem, algorithms=["RS256"])
        assert decoded["application_id"] == TEST_APP_ID
        assert isinstance(decoded["iat"], int)
        assert isinstance(decoded["exp"], int)
        assert decoded["exp"] - decoded["iat"] == 120
        assert isinstance(decoded["jti"], str) and len(decoded["jti"]) >= 16

        body = json.loads(req.content.decode("utf-8"))
        assert set(body.keys()) == {"to", "from", "ncco"}
        assert body["to"] == [{"type": "phone", "number": "34600123456"}]
        assert body["from"] == {"type": "phone", "number": "447700900000"}
        assert body["ncco"] == [
            {
                "action": "talk",
                "text": briefing.transcript,
                "language": expected_bcp47,
            }
        ]
        assert "answer_url" not in body
        assert "event_url" not in body

        assert result.call_uuid == TEST_CALL_UUID
        assert result.provider_status == "started"
        assert result.direction == "outbound"
        assert result.conversation_uuid == TEST_CONV_UUID
        assert result.language == lang
        assert result.vonage_language == expected_bcp47
        assert result.character_count == len(briefing.transcript)
        # Never echoes phone numbers or transcript inside result serialization
        dumped_result = result.model_dump_json()
        assert "34600123456" not in dumped_result
        assert "447700900000" not in dumped_result
        assert briefing.transcript not in dumped_result


@pytest.mark.asyncio
async def test_authorization_gate_and_missing_credentials_make_zero_network_calls(
    ephemeral_rsa_keypair,
):
    private_pem, _ = ephemeral_rsa_keypair
    calls = 0

    def fail_transport(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise AssertionError("No outbound HTTP call allowed")

    client = VonageVoiceClient(
        application_id=TEST_APP_ID,
        private_key=private_pem,
        virtual_number=TEST_VIRTUAL_NUMBER,
        transport=httpx.MockTransport(fail_transport),
    )
    with pytest.raises(VonageAuthorizationError) as exc_auth:
        await client.place_briefing_call(
            _sample_briefing("es"),
            to_number=TEST_TO_NUMBER,
            explicit_user_authorization=False,
        )
    assert exc_auth.value.code == "explicit_authorization_required"
    assert calls == 0

    unconfigured = VonageVoiceClient(transport=httpx.MockTransport(fail_transport))
    with pytest.raises(VonageConfigurationError) as exc_cfg:
        await unconfigured.place_briefing_call(
            _sample_briefing("es"),
            to_number=TEST_TO_NUMBER,
            explicit_user_authorization=True,
        )
    assert exc_cfg.value.code == "missing_credentials"
    assert calls == 0


@pytest.mark.asyncio
async def test_transcript_over_1500_chars_and_bad_phone_blocked_before_network(
    ephemeral_rsa_keypair,
):
    private_pem, _ = ephemeral_rsa_keypair
    calls = 0

    def fail_transport(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise AssertionError("No outbound HTTP call allowed")

    client = VonageVoiceClient(
        application_id=TEST_APP_ID,
        private_key=private_pem,
        virtual_number=TEST_VIRTUAL_NUMBER,
        transport=httpx.MockTransport(fail_transport),
    )

    over_text = "A" * 1501
    long_briefing = VoiceBriefing(
        kind="match",
        language="en",
        transcript=over_text,
        character_count=len(over_text),
        contains_sensitive_data=False,
        metadata=VoiceBriefingMetadata(
            truncated=False,
            pii_redacted=False,
        ),
    )
    with pytest.raises(VonageValidationError) as exc_len:
        await client.place_briefing_call(
            long_briefing,
            to_number=TEST_TO_NUMBER,
            explicit_user_authorization=True,
        )
    assert exc_len.value.code == "phone_briefing_too_long"
    assert calls == 0

    with pytest.raises(VonageValidationError) as exc_phone:
        await client.place_briefing_call(
            _sample_briefing("en"),
            to_number="+34600123456\nInjected",
            explicit_user_authorization=True,
        )
    assert exc_phone.value.code == "invalid_phone_number"
    assert "Injected" not in str(exc_phone.value)
    assert calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "expected_exc", "expected_code"),
    [
        (302, VonageProviderError, "redirect_blocked"),
        (401, VonageAuthError, "provider_auth_failed"),
        (403, VonageAuthError, "provider_forbidden"),
        (404, VonageProviderError, "provider_resource_not_found"),
        (422, VonageProviderError, "provider_validation_error"),
        (429, VonageRateLimitError, "provider_rate_limited"),
        (500, VonageProviderError, "provider_unavailable"),
        (503, VonageProviderError, "provider_unavailable"),
        (418, VonageProviderError, "provider_unexpected_status"),
    ],
)
async def test_http_error_statuses_single_attempt_and_sanitized(
    ephemeral_rsa_keypair,
    status_code: int,
    expected_exc: type[VonageClientError],
    expected_code: str,
):
    private_pem, _ = ephemeral_rsa_keypair
    attempts = 0
    secret_canary = "CANARY_RAW_VONAGE_ERROR_BODY_SECRET_999"

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        headers = {"Location": "https://evil.example/steal"} if status_code == 302 else {}
        return httpx.Response(status_code, text=secret_canary, headers=headers)

    client = VonageVoiceClient(
        application_id=TEST_APP_ID,
        private_key=private_pem,
        virtual_number=TEST_VIRTUAL_NUMBER,
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(expected_exc) as exc_info:
        await client.place_briefing_call(
            _sample_briefing("es"),
            to_number=TEST_TO_NUMBER,
            explicit_user_authorization=True,
        )
    assert attempts == 1  # zero automatic retries
    assert exc_info.value.code == expected_code
    assert exc_info.value.status_code == status_code
    assert secret_canary not in str(exc_info.value)
    assert secret_canary not in repr(exc_info.value)
    assert TEST_TO_NUMBER not in str(exc_info.value)
    assert TEST_APP_ID not in str(exc_info.value)


@pytest.mark.asyncio
async def test_timeouts_connection_errors_and_invalid_json_responses(ephemeral_rsa_keypair):
    private_pem, _ = ephemeral_rsa_keypair
    attempts = 0

    def timeout_handler(req: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("timed out", request=req)

    client_timeout = VonageVoiceClient(
        application_id=TEST_APP_ID,
        private_key=private_pem,
        virtual_number=TEST_VIRTUAL_NUMBER,
        transport=httpx.MockTransport(timeout_handler),
    )
    with pytest.raises(VonageNetworkError) as exc_to:
        await client_timeout.place_briefing_call(
            _sample_briefing("en"),
            to_number=TEST_TO_NUMBER,
            explicit_user_authorization=True,
        )
    assert attempts == 1
    assert exc_to.value.code == "provider_timeout"

    def conn_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    client_conn = VonageVoiceClient(
        application_id=TEST_APP_ID,
        private_key=private_pem,
        virtual_number=TEST_VIRTUAL_NUMBER,
        transport=httpx.MockTransport(conn_handler),
    )
    with pytest.raises(VonageNetworkError) as exc_conn:
        await client_conn.place_briefing_call(
            _sample_briefing("en"),
            to_number=TEST_TO_NUMBER,
            explicit_user_authorization=True,
        )
    assert exc_conn.value.code == "provider_connection_error"

    for bad_body in (b"{not-json", b"[]", b"{}", b'{"status":"started"}', b""):
        client_bad = VonageVoiceClient(
            application_id=TEST_APP_ID,
            private_key=private_pem,
            virtual_number=TEST_VIRTUAL_NUMBER,
            transport=httpx.MockTransport(lambda _r, b=bad_body: httpx.Response(201, content=b)),
        )
        with pytest.raises(VonageResponseError) as exc_resp:
            await client_bad.place_briefing_call(
                _sample_briefing("en"),
                to_number=TEST_TO_NUMBER,
                explicit_user_authorization=True,
            )
        assert exc_resp.value.code == "invalid_provider_response"


def test_vonage_client_module_has_zero_logging_or_filesystem_or_sms_usage():
    source_path = Path(__file__).resolve().parents[1] / "jobn_api" / "vonage_client.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id != "print"
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                assert root not in {"logging", "pathlib", "os", "subprocess", "sqlite3", "sqlcipher3"}
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".")[0]
            assert root not in {"logging", "pathlib", "os", "subprocess", "sqlite3", "sqlcipher3"}
    assert "messages" not in source.lower()
    assert "whatsapp" not in source.lower() or "never uses" in source.lower()


@pytest.mark.asyncio
@pytest.mark.skipif(
    not (
        os.environ.get("RUN_VONAGE_INTEGRATION") == "1"
        and os.environ.get("VONAGE_LIVE_AUTHORIZED") == "1"
        and os.environ.get("VONAGE_APPLICATION_ID")
        and os.environ.get("VONAGE_PRIVATE_KEY")
        and os.environ.get("VONAGE_VIRTUAL_NUMBER")
        and os.environ.get("VONAGE_TEST_TO_NUMBER")
    ),
    reason=(
        "Opt-in live Vonage test requires RUN_VONAGE_INTEGRATION=1, "
        "VONAGE_LIVE_AUTHORIZED=1, VONAGE_APPLICATION_ID, VONAGE_PRIVATE_KEY, "
        "VONAGE_VIRTUAL_NUMBER, and VONAGE_TEST_TO_NUMBER."
    ),
)
async def test_live_vonage_voice_call_opt_in():
    """Explicitly opt-in live Vonage Voice API smoke test (skipped by default)."""
    client = VonageVoiceClient(
        application_id=os.environ["VONAGE_APPLICATION_ID"],
        private_key=os.environ["VONAGE_PRIVATE_KEY"],
        virtual_number=os.environ["VONAGE_VIRTUAL_NUMBER"],
    )
    result = await client.place_briefing_call(
        _sample_briefing("en"),
        to_number=os.environ["VONAGE_TEST_TO_NUMBER"],
        explicit_user_authorization=True,
    )
    assert result.call_uuid
    assert result.direction == "outbound"
