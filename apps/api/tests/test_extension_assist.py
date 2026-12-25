from fastapi.testclient import TestClient

from jobn_api import main
from jobn_api.application_models import (
    AnswerGenerationMode,
    AnswerStatus,
    ApplicationAnswer,
    ApplicationPacket,
    ApplicationQuestion,
    ApplicationState,
    QuestionSensitivity,
    QuestionSource,
    QuestionType,
    SubmissionMode,
)
from jobn_api.application_repository import ApplicationRepository
from jobn_api.extension_models import FormAssistRequest, InspectedFormField
from jobn_api.extension_service import ExtensionAssistService
from jobn_api.job_models import JobResponse
from jobn_api.job_repository import JobRepository
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage


class _FakeProfiles:
    def list_profiles(self):
        return []


class _FakeJobs:
    def get_job(self, job_id: str) -> JobResponse:
        raise AssertionError("job lookup should not run in field suggestion tests")


class _FakeApplications:
    def __init__(self, packet: ApplicationPacket):
        self.packet = packet

    def get_application(self, application_id: str) -> ApplicationPacket:
        if application_id != self.packet.id:
            from jobn_api.application_repository import ApplicationNotFoundError

            raise ApplicationNotFoundError("missing")
        return self.packet

    def list_applications(self, profile_id: str, **_kwargs):
        return [self.packet]


def _packet(*, state: ApplicationState = ApplicationState.approved) -> ApplicationPacket:
    now = "2026-12-25T00:00:00+00:00"
    questions = [
        ApplicationQuestion(
            id="q-name",
            application_id="app-1",
            prompt="Full name",
            question_type=QuestionType.short_text,
            source=QuestionSource.manual,
            sensitivity=QuestionSensitivity.standard,
            created_at=now,
            updated_at=now,
            answer=ApplicationAnswer(
                id="a-name",
                question_id="q-name",
                status=AnswerStatus.user_confirmed,
                generation_mode=AnswerGenerationMode.manual,
                answer_text="Ada Example",
                created_at=now,
                updated_at=now,
            ),
        ),
        ApplicationQuestion(
            id="q-sponsor",
            application_id="app-1",
            prompt="Will you now or in the future require visa sponsorship?",
            question_type=QuestionType.yes_no,
            source=QuestionSource.manual,
            sensitivity=QuestionSensitivity.manual_only,
            created_at=now,
            updated_at=now,
            answer=ApplicationAnswer(
                id="a-sponsor",
                question_id="q-sponsor",
                status=AnswerStatus.manual_only,
                generation_mode=AnswerGenerationMode.manual,
                answer_text=None,
                created_at=now,
                updated_at=now,
            ),
        ),
        ApplicationQuestion(
            id="q-salary",
            application_id="app-1",
            prompt="What are your salary expectations?",
            question_type=QuestionType.short_text,
            source=QuestionSource.manual,
            sensitivity=QuestionSensitivity.requires_user_confirmation,
            created_at=now,
            updated_at=now,
            answer=ApplicationAnswer(
                id="a-salary",
                question_id="q-salary",
                status=AnswerStatus.user_confirmed,
                generation_mode=AnswerGenerationMode.manual,
                answer_text="90000 EUR",
                created_at=now,
                updated_at=now,
            ),
        ),
    ]
    return ApplicationPacket(
        id="app-1",
        profile_id="profile-1",
        job_id="job-1",
        state=state,
        submission_mode=SubmissionMode.manual_only,
        source_profile_hash="p",
        source_job_hash="j",
        created_at=now,
        updated_at=now,
        questions=questions,
    )


def test_form_assist_matches_standard_fields_and_gates_sensitive_ones():
    service = ExtensionAssistService(
        _FakeApplications(_packet()),  # type: ignore[arg-type]
        _FakeJobs(),  # type: ignore[arg-type]
        _FakeProfiles(),  # type: ignore[arg-type]
    )
    result = service.suggest_fields(
        FormAssistRequest(
            application_id="app-1",
            fields=[
                InspectedFormField(field_id="f1", label="Full name", input_type="text"),
                InspectedFormField(
                    field_id="f2",
                    label="Will you now or in the future require visa sponsorship?",
                    input_type="text",
                ),
                InspectedFormField(
                    field_id="f3",
                    label="What are your salary expectations?",
                    input_type="text",
                ),
                InspectedFormField(
                    field_id="f4",
                    label="Submit application",
                    input_type="submit",
                    tag="button",
                ),
            ],
        )
    )
    assert result.auto_submit is False
    assert result.submission_mode == SubmissionMode.manual_only
    by_id = {item.field_id: item for item in result.fields}
    assert by_id["f1"].suggested_value == "Ada Example"
    assert by_id["f1"].action == "copy_or_confirm_fill"
    assert by_id["f1"].manual_only is False
    assert by_id["f2"].manual_only is True
    assert by_id["f2"].suggested_value is None
    assert by_id["f3"].manual_only is True
    assert by_id["f3"].suggested_value is None
    assert by_id["f4"].manual_only is True
    assert by_id["f4"].suggested_value is None


def test_form_assist_rejects_unapproved_packages():
    service = ExtensionAssistService(
        _FakeApplications(_packet(state=ApplicationState.draft)),  # type: ignore[arg-type]
        _FakeJobs(),  # type: ignore[arg-type]
        _FakeProfiles(),  # type: ignore[arg-type]
    )
    try:
        service.suggest_fields(
            FormAssistRequest(
                application_id="app-1",
                fields=[InspectedFormField(field_id="f1", label="Full name")],
            )
        )
    except PermissionError:
        return
    raise AssertionError("draft packages must not be used for form assist")


def configure(tmp_path, monkeypatch):
    storage = EncryptedStorage(tmp_path)
    monkeypatch.setattr(main, "storage", storage)
    monkeypatch.setattr(main, "repository", Repository(storage))
    monkeypatch.setattr(main, "job_repository", JobRepository(storage))
    monkeypatch.setattr(main.application_service, "storage", storage)
    monkeypatch.setattr(
        main.application_service, "repository", ApplicationRepository(storage)
    )
    return storage


def test_extension_routes_require_session_and_unlocked_storage(tmp_path, monkeypatch):
    storage = configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        assert client.get("/api/v1/extension/applications").status_code == 401
        assert (
            client.post(
                "/api/v1/extension/form-assist",
                json={"application_id": "missing", "fields": []},
            ).status_code
            == 401
        )
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}
        storage.lock()
        assert client.get("/api/v1/extension/applications", headers=headers).status_code == 423
        locked = client.post(
            "/api/v1/extension/form-assist",
            headers=headers,
            json={"application_id": "missing", "fields": []},
        )
        assert locked.status_code == 423


def test_form_assist_unknown_application_is_404(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        token = client.get("/api/session").json()["token"]
        response = client.post(
            "/api/v1/extension/form-assist",
            headers={"X-JOBN-Session": token},
            json={
                "application_id": "does-not-exist",
                "fields": [{"field_id": "f1", "label": "Full name"}],
            },
        )
        assert response.status_code == 404


def test_cors_allows_chrome_extension_origin_and_rejects_pages(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    extension_origin = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    with TestClient(main.app) as client:
        allowed = client.options(
            "/api/v1/jobs/capture",
            headers={
                "Origin": extension_origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "x-jobn-session,content-type",
            },
        )
        assert allowed.status_code == 200
        assert allowed.headers["access-control-allow-origin"] == extension_origin

        blocked = client.options(
            "/api/v1/jobs/capture",
            headers={
                "Origin": "https://www.linkedin.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert blocked.status_code == 400
        assert "access-control-allow-origin" not in blocked.headers
