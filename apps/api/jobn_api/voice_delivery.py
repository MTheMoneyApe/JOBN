"""
Deterministic phone voice-delivery contract and validation for MISSION-07B (Checkpoint A).

Core guarantees:
- 100% deterministic: zero network calls, zero Vonage SDK imports, zero filesystem I/O,
  zero database writes, zero randomness, and zero wall-clock timestamps.
- Strict E.164 destination phone validation (`+` followed by 7-15 ASCII digits, no leading 0).
- Deterministic M07A language mapping (`en` -> `en-US`, `es` -> `es-ES`, `zh` -> `zh-CN`).
- Strict 1500-character limit for Vonage inline `talk` NCCO without silent truncation or
  alteration of the reviewed M07A transcript digest.
- Inline NCCO builder strictly restricted to a single `talk` action (no `record`, `input`,
  `connect`, `stream`, `conversation`, IVR, STT, SMS, or WhatsApp).
- Sanitized exceptions that never expose user phone numbers or briefing transcripts.
"""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .voice_briefing import (
    _CONTROL_CHAR_RE,
    BriefingKind,
    BriefingLanguage,
    VoiceBriefing,
    _strip_pii_patterns,
)

MAX_PHONE_BRIEFING_CHARS = 1500
MIN_E164_DIGITS = 7
MAX_E164_DIGITS = 15
MAX_E164_CHARS = MAX_E164_DIGITS + 1  # leading '+' plus up to 15 ASCII digits

VonageTalkLanguage = Literal["en-US", "es-ES", "zh-CN"]
PhoneLengthStatus = Literal["within_limit", "too_long"]

VONAGE_LANGUAGE_MAP: dict[BriefingLanguage, VonageTalkLanguage] = {
    "en": "en-US",
    "es": "es-ES",
    "zh": "zh-CN",
}

VONAGE_PROVIDER_DISCLOSURE = (
    "Placing a phone call transfers the phone number you entered and this minimized briefing "
    "transcript to Vonage over HTTPS. JOBN does not save your phone number and minimizes text "
    "before transfer, but cannot guarantee external zero retention or zero external processing "
    "by the third-party provider."
)

PHONE_DELIVERY_HUMAN_BOUNDARY_NOTICE = (
    "JOBN prepares. The user decides and submits. Phone voice delivery is strictly read-only "
    "and never approves documents, approves applications, contacts employers, or submits "
    "applications."
)

PHONE_BRIEFING_TOO_LONG_MESSAGE = (
    "This briefing exceeds the 1500-character limit for phone calls. "
    "In-app audio in JOBN remains available."
)

# Use \A and \Z with re.ASCII so trailing newlines and non-ASCII digits are always rejected.
_STRICT_E164_RE = re.compile(r"\A\+[1-9][0-9]{6,14}\Z", re.ASCII)
_VONAGE_CALLER_ID_DIGITS_RE = re.compile(r"\A[1-9][0-9]{6,14}\Z", re.ASCII)
_SHA256_HEX_RE = re.compile(r"\A[0-9a-f]{64}\Z", re.ASCII)


class VoiceDeliveryValidationError(ValueError):
    """Sanitized validation error for phone delivery (never echoes phone numbers or transcripts)."""

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.code = code

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(code={self.code!r})"


def validate_e164_phone_number(phone_number: object) -> str:
    """
    Validate a destination phone number strictly in E.164 format (`+[1-9][0-9]{6,14}`).

    Rejects whitespace, letters, extensions, URLs, multiple numbers, non-ASCII digits,
    leading `+0`, control characters, and newline injection. Never echoes the input value
    in exception messages.
    """
    if not isinstance(phone_number, str):
        raise VoiceDeliveryValidationError(
            "Phone number must be a valid E.164 string starting with '+' and 7 to 15 digits.",
            code="invalid_phone_number",
        )
    if len(phone_number) > MAX_E164_CHARS or not _STRICT_E164_RE.fullmatch(phone_number):
        raise VoiceDeliveryValidationError(
            "Phone number must be in strict E.164 format starting with '+' and 7 to 15 digits.",
            code="invalid_phone_number",
        )
    return phone_number


def normalize_vonage_virtual_number(number: object) -> str:
    """
    Validate a server-configured Vonage caller ID / virtual number and return the digits-only
    wire representation expected by Vonage Voice API (`7` to `15` ASCII digits, no leading `+`).

    Accepts either strict E.164 (`+447700900000`) or Vonage's digits-only format
    (`447700900000` / trial test caller ID `123456789`).
    """
    if not isinstance(number, str):
        raise VoiceDeliveryValidationError(
            "Vonage virtual number must be a valid E.164 or digits-only phone number.",
            code="invalid_virtual_number",
        )
    if _STRICT_E164_RE.fullmatch(number):
        return number[1:]
    if _VONAGE_CALLER_ID_DIGITS_RE.fullmatch(number):
        return number
    raise VoiceDeliveryValidationError(
        "Vonage virtual number must be a valid E.164 or 7-15 digit caller number.",
        code="invalid_virtual_number",
    )


def e164_to_vonage_wire_number(phone_number: str) -> str:
    """Validate strict E.164 destination number and return Vonage's digits-only wire value."""
    validated = validate_e164_phone_number(phone_number)
    return validated[1:]


def map_briefing_language_to_bcp47(language: object) -> VonageTalkLanguage:
    """Deterministically map an M07A briefing language (`en`/`es`/`zh`) to Vonage BCP-47."""
    if not isinstance(language, str) or language not in VONAGE_LANGUAGE_MAP:
        raise VoiceDeliveryValidationError(
            "Unsupported briefing language for phone voice delivery.",
            code="invalid_language",
        )
    return VONAGE_LANGUAGE_MAP[language]  # type: ignore[index]


def validate_transcript_digest(digest: object) -> str:
    """Validate a canonical lowercase 64-character SHA-256 M07A briefing digest."""
    if not isinstance(digest, str) or not _SHA256_HEX_RE.fullmatch(digest):
        raise VoiceDeliveryValidationError(
            "Reviewed transcript digest must be a valid 64-character SHA-256 hex string.",
            code="invalid_digest",
        )
    return digest


def validate_phone_briefing_transcript(transcript: object) -> str:
    """
    Validate a reviewed M07A briefing transcript for Vonage `talk` phone delivery.

    Guarantees:
    - Never silently truncates or mutates a reviewed transcript.
    - Rejects transcripts exceeding `MAX_PHONE_BRIEFING_CHARS` (1500) with
      `code="phone_briefing_too_long"`.
    - Rejects empty text, control characters, or unexpected PII patterns (defense in depth).
    """
    if not isinstance(transcript, str):
        raise VoiceDeliveryValidationError(
            "Phone briefing transcript must be a non-empty string.",
            code="invalid_transcript",
        )
    if not transcript or not transcript.strip():
        raise VoiceDeliveryValidationError(
            "Phone briefing transcript must not be empty.",
            code="invalid_transcript",
        )
    if _CONTROL_CHAR_RE.search(transcript):
        raise VoiceDeliveryValidationError(
            "Phone briefing transcript contains disallowed control characters.",
            code="invalid_transcript",
        )
    if len(transcript) > MAX_PHONE_BRIEFING_CHARS:
        raise VoiceDeliveryValidationError(
            PHONE_BRIEFING_TOO_LONG_MESSAGE,
            code="phone_briefing_too_long",
        )
    _, pii_detected = _strip_pii_patterns(transcript)
    if pii_detected:
        raise VoiceDeliveryValidationError(
            "Phone briefing transcript failed privacy minimization validation.",
            code="invalid_transcript",
        )
    return transcript


class VonageTalkAction(BaseModel):
    """Single inline NCCO `talk` action (all interactive/recording actions excluded)."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["talk"] = "talk"
    text: str = Field(min_length=1, max_length=MAX_PHONE_BRIEFING_CHARS)
    language: VonageTalkLanguage


class PhoneDeliveryTarget(BaseModel):
    """Digest-compatible M07A target descriptor for phone voice delivery."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: BriefingKind
    job_id: str | None = Field(default=None, min_length=1, max_length=128)
    application_id: str | None = Field(default=None, min_length=1, max_length=128)
    language: BriefingLanguage = "en"
    reviewed_transcript_digest: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-f]{64}$",
    )

    @model_validator(mode="after")
    def _validate_target_identifier(self) -> "PhoneDeliveryTarget":
        if self.kind == "match":
            if self.job_id is None or self.application_id is not None:
                raise ValueError("Match phone delivery requires job_id and forbids application_id.")
        elif self.application_id is None or self.job_id is not None:
            raise ValueError(
                "Application phone delivery requires application_id and forbids job_id."
            )
        return self


class PhoneDeliveryPreview(BaseModel):
    """
    100% local phone delivery preview preserving the exact M07A transcript and digest.

    Never truncates transcripts > 1500 chars; explicitly surfaces `exceeds_max_length`
    and `length_status="too_long"` so the user knows in-app audio remains available.
    """

    model_config = ConfigDict(extra="forbid")

    kind: BriefingKind
    language: BriefingLanguage
    vonage_language: VonageTalkLanguage
    profile_id: str = Field(min_length=1, max_length=128)
    job_id: str | None = None
    application_id: str | None = None
    transcript: str = Field(min_length=1)
    character_count: int = Field(ge=1)
    max_characters: int = MAX_PHONE_BRIEFING_CHARS
    exceeds_max_length: bool
    length_status: PhoneLengthStatus
    transcript_digest: str = Field(min_length=64, max_length=64)
    contains_sensitive_data: Literal[False] = False
    phone_delivery_available: bool
    can_place_call: bool
    provider_disclosure: str = VONAGE_PROVIDER_DISCLOSURE
    human_boundary_notice: str = PHONE_DELIVERY_HUMAN_BOUNDARY_NOTICE
    length_notice: str | None = None


def build_vonage_talk_ncco(
    transcript: str,
    language: BriefingLanguage,
) -> list[VonageTalkAction]:
    """
    Build the exact inline Vonage NCCO payload containing strictly one `talk` action.

    Validates `len(transcript) <= 1500` without truncating and maps language deterministically.
    """
    validated_transcript = validate_phone_briefing_transcript(transcript)
    bcp47 = map_briefing_language_to_bcp47(language)
    return [
        VonageTalkAction(
            action="talk",
            text=validated_transcript,
            language=bcp47,
        )
    ]


def build_phone_delivery_preview(
    *,
    kind: BriefingKind,
    profile_id: str,
    job_id: str | None,
    application_id: str | None,
    language: BriefingLanguage,
    transcript: str,
    transcript_digest: str,
    phone_delivery_available: bool,
) -> PhoneDeliveryPreview:
    """
    Construct a deterministic local `PhoneDeliveryPreview` without altering the reviewed
    M07A transcript or its canonical SHA-256 digest.
    """
    bcp47 = map_briefing_language_to_bcp47(language)
    validated_digest = validate_transcript_digest(transcript_digest)
    if not isinstance(transcript, str) or not transcript.strip():
        raise VoiceDeliveryValidationError(
            "Phone briefing transcript must not be empty.",
            code="invalid_transcript",
        )
    if _CONTROL_CHAR_RE.search(transcript):
        raise VoiceDeliveryValidationError(
            "Phone briefing transcript contains disallowed control characters.",
            code="invalid_transcript",
        )
    _, pii_detected = _strip_pii_patterns(transcript)
    if pii_detected:
        raise VoiceDeliveryValidationError(
            "Phone briefing transcript failed privacy minimization validation.",
            code="invalid_transcript",
        )

    char_count = len(transcript)
    exceeds = char_count > MAX_PHONE_BRIEFING_CHARS
    length_status: PhoneLengthStatus = "too_long" if exceeds else "within_limit"

    return PhoneDeliveryPreview(
        kind=kind,
        language=language,
        vonage_language=bcp47,
        profile_id=profile_id,
        job_id=job_id,
        application_id=application_id,
        transcript=transcript,
        character_count=char_count,
        max_characters=MAX_PHONE_BRIEFING_CHARS,
        exceeds_max_length=exceeds,
        length_status=length_status,
        transcript_digest=validated_digest,
        contains_sensitive_data=False,
        phone_delivery_available=phone_delivery_available,
        can_place_call=phone_delivery_available and not exceeds,
        provider_disclosure=VONAGE_PROVIDER_DISCLOSURE,
        human_boundary_notice=PHONE_DELIVERY_HUMAN_BOUNDARY_NOTICE,
        length_notice=PHONE_BRIEFING_TOO_LONG_MESSAGE if exceeds else None,
    )


def build_phone_delivery_preview_from_briefing(
    briefing: VoiceBriefing,
    *,
    profile_id: str,
    job_id: str | None,
    application_id: str | None,
    transcript_digest: str,
    phone_delivery_available: bool,
) -> PhoneDeliveryPreview:
    """Build a `PhoneDeliveryPreview` directly from a validated M07A `VoiceBriefing`."""
    if not isinstance(briefing, VoiceBriefing):
        raise VoiceDeliveryValidationError(
            "Expected a validated M07A VoiceBriefing instance.",
            code="invalid_transcript",
        )
    if briefing.contains_sensitive_data is not False:
        raise VoiceDeliveryValidationError(
            "Briefing must not contain sensitive data.",
            code="invalid_transcript",
        )
    return build_phone_delivery_preview(
        kind=briefing.kind,
        profile_id=profile_id,
        job_id=job_id,
        application_id=application_id,
        language=briefing.language,
        transcript=briefing.transcript,
        transcript_digest=transcript_digest,
        phone_delivery_available=phone_delivery_available,
    )
