import ast
from pathlib import Path

import pytest
from pydantic import ValidationError

from jobn_api.application_models import ApplicationState
from jobn_api.matching_models import EligibilityState
from jobn_api.voice_briefing import (
    ApplicationBriefingData,
    MatchBriefingData,
    build_application_briefing,
    build_match_briefing,
)
from jobn_api.voice_delivery import (
    MAX_PHONE_BRIEFING_CHARS,
    PHONE_BRIEFING_TOO_LONG_MESSAGE,
    PHONE_DELIVERY_HUMAN_BOUNDARY_NOTICE,
    VONAGE_LANGUAGE_MAP,
    VONAGE_PROVIDER_DISCLOSURE,
    PhoneDeliveryTarget,
    VoiceDeliveryValidationError,
    VonageTalkAction,
    build_phone_delivery_preview,
    build_phone_delivery_preview_from_briefing,
    build_vonage_talk_ncco,
    e164_to_vonage_wire_number,
    map_briefing_language_to_bcp47,
    normalize_vonage_virtual_number,
    validate_e164_phone_number,
    validate_phone_briefing_transcript,
    validate_transcript_digest,
)

SAMPLE_DIGEST = "a" * 64


@pytest.mark.parametrize(
    ("raw", "expected_wire"),
    [
        ("+34600123456", "34600123456"),
        ("+14155552671", "14155552671"),
        ("+8613800138000", "8613800138000"),
        ("+6831234", "6831234"),  # 7-digit minimum
        ("+123456789012345", "123456789012345"),  # 15-digit E.164 maximum
    ],
)
def test_validate_e164_accepts_strict_international_numbers(raw: str, expected_wire: str):
    assert validate_e164_phone_number(raw) == raw
    assert e164_to_vonage_wire_number(raw) == expected_wire


@pytest.mark.parametrize(
    "bad_phone",
    [
        "",
        "   ",
        "34600123456",  # missing leading '+'
        "+034600123456",  # leading 0 after '+'
        "+123456",  # too short (6 digits)
        "+1234567890123456",  # too long (16 digits)
        "+34 600 123 456",  # spaces
        "+34-600-123-456",  # dashes
        "+3460012345a",  # letters
        "+34600123456 ext 101",  # extension
        "+34600123456x101",  # extension shorthand
        "+34600123456;123",  # DTMF/extension pause
        "https://api.nexmo.com/v1/calls",  # URL
        "tel:+34600123456",  # URI scheme
        "+34600123456,+34600123457",  # multiple numbers
        "+34600123456\n",  # trailing newline injection
        "+34600123456\r\nX-Injected: 1",  # CRLF header injection
        "\n+34600123456",  # leading newline
        "+34600123456\x00",  # null byte
        "+\u0663\u0664\u0666\u0660\u0660\u0661\u0662\u0663\u0664\u0665\u0666",  # Arabic-Indic
        None,
        34600123456,
    ],
)
def test_validate_e164_rejects_malformed_and_injected_numbers_without_echoing(bad_phone):
    with pytest.raises(VoiceDeliveryValidationError) as exc_info:
        validate_e164_phone_number(bad_phone)
    assert exc_info.value.code == "invalid_phone_number"
    if isinstance(bad_phone, str) and len(bad_phone) >= 6:
        assert bad_phone not in str(exc_info.value)
        assert bad_phone not in repr(exc_info.value)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+447700900000", "447700900000"),
        ("447700900000", "447700900000"),
        ("123456789", "123456789"),
    ],
)
def test_normalize_vonage_virtual_number_valid(raw: str, expected: str):
    assert normalize_vonage_virtual_number(raw) == expected


@pytest.mark.parametrize("bad", ["", "+01234567", "01234567", "123456", "abc1234567", "447700900000\n"])
def test_normalize_vonage_virtual_number_invalid(bad: str):
    with pytest.raises(VoiceDeliveryValidationError) as exc_info:
        normalize_vonage_virtual_number(bad)
    assert exc_info.value.code == "invalid_virtual_number"


def test_deterministic_language_mapping():
    assert VONAGE_LANGUAGE_MAP == {"en": "en-US", "es": "es-ES", "zh": "zh-CN"}
    assert map_briefing_language_to_bcp47("en") == "en-US"
    assert map_briefing_language_to_bcp47("es") == "es-ES"
    assert map_briefing_language_to_bcp47("zh") == "zh-CN"

    for invalid in ("fr", "es-ES", "en-US", "zh-CN", "", None):
        with pytest.raises(VoiceDeliveryValidationError) as exc_info:
            map_briefing_language_to_bcp47(invalid)
        assert exc_info.value.code == "invalid_language"


def test_transcript_length_boundary_1500_chars_exact_and_no_truncation():
    exact_1500 = "A" * MAX_PHONE_BRIEFING_CHARS
    assert validate_phone_briefing_transcript(exact_1500) == exact_1500

    ncco = build_vonage_talk_ncco(exact_1500, "en")
    assert len(ncco) == 1
    assert ncco[0].action == "talk"
    assert ncco[0].language == "en-US"
    assert ncco[0].text == exact_1500
    assert len(ncco[0].text) == 1500

    over_1500 = "A" * (MAX_PHONE_BRIEFING_CHARS + 1)
    with pytest.raises(VoiceDeliveryValidationError) as exc_info:
        validate_phone_briefing_transcript(over_1500)
    assert exc_info.value.code == "phone_briefing_too_long"
    assert "1500" in str(exc_info.value)
    assert over_1500 not in str(exc_info.value)

    with pytest.raises(VoiceDeliveryValidationError) as ncco_exc:
        build_vonage_talk_ncco(over_1500, "es")
    assert ncco_exc.value.code == "phone_briefing_too_long"


def test_transcript_validation_rejects_empty_control_chars_and_pii():
    for bad in ("", "   ", "Hello\x00world", "Hello\nworld", "Reach me at alice@example.com"):
        with pytest.raises(VoiceDeliveryValidationError) as exc_info:
            validate_phone_briefing_transcript(bad)
        assert exc_info.value.code == "invalid_transcript"


def test_ncco_is_strictly_talk_only_and_forbids_other_actions():
    ncco = build_vonage_talk_ncco("Resumen de prueba verificado por JOBN.", "es")
    dumped = [item.model_dump() for item in ncco]
    assert dumped == [
        {
            "action": "talk",
            "text": "Resumen de prueba verificado por JOBN.",
            "language": "es-ES",
        }
    ]
    for forbidden in ("record", "input", "connect", "stream", "conversation"):
        with pytest.raises(ValidationError):
            VonageTalkAction(action=forbidden, text="hello", language="en-US")  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        VonageTalkAction(
            action="talk",
            text="hello",
            language="en-US",
            bargeIn=True,  # type: ignore[call-arg]
        )


def test_preview_preserves_exact_m07a_briefing_and_flags_overlength_without_truncation():
    over_text = "Resumen verificado. " * 80  # 1600 chars (> 1500, <= 2000)
    assert len(over_text) == 1600

    preview = build_phone_delivery_preview(
        kind="match",
        profile_id="prof-1",
        job_id="job-1",
        application_id=None,
        language="es",
        transcript=over_text,
        transcript_digest=SAMPLE_DIGEST,
        phone_delivery_available=True,
    )
    assert preview.transcript == over_text
    assert preview.transcript_digest == SAMPLE_DIGEST
    assert preview.character_count == 1600
    assert preview.max_characters == 1500
    assert preview.exceeds_max_length is True
    assert preview.length_status == "too_long"
    assert preview.phone_delivery_available is True
    assert preview.can_place_call is False
    assert preview.length_notice == PHONE_BRIEFING_TOO_LONG_MESSAGE
    assert preview.vonage_language == "es-ES"
    assert preview.provider_disclosure == VONAGE_PROVIDER_DISCLOSURE
    assert preview.human_boundary_notice == PHONE_DELIVERY_HUMAN_BOUNDARY_NOTICE


def test_preview_from_real_m07a_match_and_application_briefings_all_languages():
    match_data = MatchBriefingData(
        role_title="Senior Python Engineer",
        company="Acme Cloud",
        compatibility_score=84.5,
        evidence_coverage=78.0,
        verified_skills=["Python", "FastAPI"],
        skill_gaps=["Kubernetes"],
        eligibility_state=EligibilityState.eligible,
    )
    app_data = ApplicationBriefingData(
        role_title="Senior Python Engineer",
        company="Acme Cloud",
        state=ApplicationState.approved,
        resume_approved=True,
        required_question_count=2,
        confirmed_question_count=2,
        questions_needing_input_count=0,
        outstanding_sensitive_count=0,
        is_stale=False,
        is_ready=True,
    )

    for lang, expected_bcp47 in (("en", "en-US"), ("es", "es-ES"), ("zh", "zh-CN")):
        m_briefing = build_match_briefing(match_data, language=lang)
        m_preview = build_phone_delivery_preview_from_briefing(
            m_briefing,
            profile_id="prof-1",
            job_id="job-1",
            application_id=None,
            transcript_digest=SAMPLE_DIGEST,
            phone_delivery_available=True,
        )
        assert m_preview.transcript == m_briefing.transcript
        assert m_preview.vonage_language == expected_bcp47
        assert m_preview.exceeds_max_length is False
        assert m_preview.length_status == "within_limit"
        assert m_preview.can_place_call is True
        assert m_preview.contains_sensitive_data is False

        a_briefing = build_application_briefing(app_data, language=lang)
        a_preview = build_phone_delivery_preview_from_briefing(
            a_briefing,
            profile_id="prof-1",
            job_id="job-1",
            application_id="app-1",
            transcript_digest=SAMPLE_DIGEST,
            phone_delivery_available=False,
        )
        assert a_preview.transcript == a_briefing.transcript
        assert a_preview.vonage_language == expected_bcp47
        assert a_preview.phone_delivery_available is False
        assert a_preview.can_place_call is False


def test_phone_delivery_target_digest_and_exclusive_ids():
    valid_match = PhoneDeliveryTarget(
        kind="match",
        job_id="job-1",
        language="es",
        reviewed_transcript_digest=SAMPLE_DIGEST,
    )
    assert valid_match.job_id == "job-1"
    assert valid_match.application_id is None

    valid_app = PhoneDeliveryTarget(
        kind="application",
        application_id="app-1",
        language="zh",
        reviewed_transcript_digest=SAMPLE_DIGEST,
    )
    assert valid_app.application_id == "app-1"
    assert valid_app.job_id is None

    with pytest.raises(ValidationError):
        PhoneDeliveryTarget(
            kind="match",
            application_id="app-1",
            reviewed_transcript_digest=SAMPLE_DIGEST,
        )
    with pytest.raises(ValidationError):
        PhoneDeliveryTarget(
            kind="match",
            job_id="job-1",
            application_id="app-1",
            reviewed_transcript_digest=SAMPLE_DIGEST,
        )
    with pytest.raises(ValidationError):
        PhoneDeliveryTarget(
            kind="application",
            job_id="job-1",
            reviewed_transcript_digest=SAMPLE_DIGEST,
        )
    with pytest.raises(ValidationError):
        PhoneDeliveryTarget(
            kind="match",
            job_id="job-1",
            reviewed_transcript_digest="not-a-sha256",
        )
    with pytest.raises(ValidationError):
        PhoneDeliveryTarget(
            kind="match",
            job_id="job-1",
            reviewed_transcript_digest=SAMPLE_DIGEST,
            extra_field="forbidden",  # type: ignore[call-arg]
        )


def test_validate_transcript_digest_rejects_bad_values():
    assert validate_transcript_digest(SAMPLE_DIGEST) == SAMPLE_DIGEST
    for bad in ("", "A" * 64, "g" * 64, "a" * 63, "a" * 65, f"{SAMPLE_DIGEST}\n", None):
        with pytest.raises(VoiceDeliveryValidationError) as exc_info:
            validate_transcript_digest(bad)
        assert exc_info.value.code == "invalid_digest"


def test_voice_delivery_module_has_zero_network_sdk_or_filesystem_imports():
    source_path = Path(__file__).resolve().parents[1] / "jobn_api" / "voice_delivery.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    forbidden = {
        "httpx",
        "urllib",
        "requests",
        "aiohttp",
        "socket",
        "vonage",
        "nexmo",
        "jwt",
        "cryptography",
        "sqlite3",
        "sqlcipher3",
        "os",
        "pathlib",
        "subprocess",
        "fastapi",
    }
    assert imported.isdisjoint(forbidden), f"Unexpected imports in voice_delivery.py: {imported & forbidden}"
