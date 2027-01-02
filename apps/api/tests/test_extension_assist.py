from fastapi.testclient import TestClient
from test_application_storage import _create_doc
from test_burst_queue import _job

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
from jobn_api.config import Settings
from jobn_api.document_evidence import collect_candidate_evidence, collect_job_requirements
from jobn_api.document_models import DocumentType
from jobn_api.document_repository import DocumentRepository
from jobn_api.extension_models import FormAssistRequest, InspectedFormField
from jobn_api.extension_service import ExtensionAssistService
from jobn_api.job_models import JobResponse
from jobn_api.job_repository import JobRepository
from jobn_api.models import FactCreate, ProfileCreate, ReviewState
from jobn_api.quest_service import CheckboxRuleUpdate, QuestService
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


def _real_service(tmp_path, **profile_fields):
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    repository = Repository(storage)
    profile = repository.create_profile(
        ProfileCreate(name="Grace Hopper", email="grace@example.com", **profile_fields)
    )
    packet = _packet().model_copy(update={"profile_id": profile.id, "questions": []})
    service = ExtensionAssistService(
        _FakeApplications(packet),  # type: ignore[arg-type]
        _FakeJobs(),  # type: ignore[arg-type]
        repository,
    )
    return service, repository, QuestService(storage, repository), profile.id


def _assist(service, *fields):
    result = service.suggest_fields(
        FormAssistRequest(
            application_id="app-1",
            fields=[
                InspectedFormField(field_id=str(i), label=label, input_type=kind, name=name)
                for i, (label, kind, name) in enumerate(fields)
            ],
        )
    )
    assert result.auto_submit is False
    assert result.submission_mode == SubmissionMode.manual_only
    return result.fields


def test_form_assist_suggests_basic_profile_fields(tmp_path):
    service, *_ = _real_service(
        tmp_path,
        phone="+34 600 000 000",
        location="Madrid, Spain",
        portfolio="https://grace.example.com/",
        professional_links=["https://www.linkedin.com/in/grace"],
    )
    fields = _assist(
        service,
        ("Full name", "text", None),
        ("Email address", "email", None),
        ("Current location", "text", None),
        ("Phone", "tel", None),
        ("LinkedIn profile", "url", None),
        ("Portfolio", "url", None),
        ("Company name", "text", None),
        ("Reference email", "email", None),
    )
    assert [f.suggested_value for f in fields] == [
        "Grace Hopper",
        "grace@example.com",
        "Madrid, Spain",
        "+34 600 000 000",
        "https://www.linkedin.com/in/grace",
        "https://grace.example.com/",
        None,
        None,
    ]
    assert all(f.source == "profile" for f in fields[:6])


def test_form_assist_uses_only_confirmed_facts_of_the_same_profile(tmp_path):
    service, repository, _, profile_id = _real_service(tmp_path)
    other = repository.create_profile(ProfileCreate(name="Other", email="o@example.com"))

    def fact(owner, kind, text, state):
        created = repository.create_fact(owner, FactCreate(fact_type=kind, value={"text": text}))
        repository.set_fact_state(created.id, state)

    fact(profile_id, "certification", "CKA", ReviewState.confirmed)
    fact(profile_id, "certification", "Pending cert", ReviewState.pending)
    fact(profile_id, "headline", "Pending headline", ReviewState.pending)
    fact(profile_id, "education", "Rejected degree", ReviewState.rejected)
    fact(other.id, "certification", "Foreign cert", ReviewState.confirmed)
    fact(profile_id, "salary_bounds", "50000", ReviewState.confirmed)

    fields = _assist(
        service,
        ("Certifications", "text", None),
        ("Headline", "text", None),
        ("Education", "text", None),
        ("Salary bounds", "text", None),
    )
    assert [f.suggested_value for f in fields] == ["CKA", None, None, None]
    assert fields[0].source == "confirmed_fact"
    assert fields[3].policy == "never_auto"


def test_form_assist_default_checkbox_rules_are_never_auto_fill(tmp_path):
    service, *_ = _real_service(tmp_path)
    visa, legal, work, relocation = _assist(
        service,
        ("Will you require visa sponsorship?", "radio", None),
        ("I agree to the terms and conditions", "checkbox", None),
        ("Yes", "checkbox", "work_auth"),
        ("Are you willing to relocate?", "checkbox", None),
    )
    assert (visa.rule_pattern, visa.policy) == ("visa_sponsorship", "ask_first")
    assert (legal.rule_pattern, legal.policy) == ("legal_declaration", "never_auto")
    assert (work.rule_pattern, work.policy) == ("work_auth", "ask_first")
    assert (relocation.rule_pattern, relocation.policy) == ("relocation", "ask_first")
    assert all(f.suggested_value is None for f in (visa, legal, work, relocation))


def test_form_assist_resolves_policies_from_checkbox_rules(tmp_path):
    service, _, quests, profile_id = _real_service(tmp_path)

    def rule(pattern, policy, value=None, confirm=False):
        quests.put_checkbox_rule(
            profile_id,
            pattern,
            CheckboxRuleUpdate(policy=policy, default_value=value, confirm_auto_fill=confirm),
        )

    rule("job_alerts", "auto_fill", True)
    rule("talent_pool", "ask_first", False)
    rule("newsletter", "never_auto", True)
    rule("visa_sponsorship", "auto_fill", False, confirm=True)
    rule("relocation", "ask_first", True)

    auto, ask, never, unknown, visa, negated = _assist(
        service,
        ("Send me job alerts", "checkbox", "job_alerts"),
        ("Join our talent pool", "checkbox", None),
        ("Subscribe to newsletter", "checkbox", None),
        ("Open source contributor", "checkbox", None),
        ("Do you require visa sponsorship?", "radio", None),
        ("I am unable to relocate", "checkbox", None),
    )
    assert (auto.policy, auto.suggested_value) == ("auto_fill", "true")
    assert (ask.policy, ask.suggested_value) == ("ask_first", "false")
    assert (never.policy, never.suggested_value, never.manual_only) == ("never_auto", None, True)
    assert (unknown.policy, unknown.suggested_value) == ("ask_first", None)
    assert (visa.policy, visa.suggested_value) == ("ask_first", "false")
    assert negated.suggested_value is None


def test_form_assist_route_returns_policy(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    with TestClient(main.app) as client:
        profile = main.repository.create_profile(
            ProfileCreate(name="Grace Hopper", email="grace@example.com")
        )
        packet = _packet().model_copy(update={"profile_id": profile.id})
        monkeypatch.setattr(main.application_service, "get_application", lambda _id: packet)
        token = client.get("/api/session").json()["token"]
        body = client.post(
            "/api/v1/extension/form-assist",
            headers={"X-JOBN-Session": token},
            json={
                "application_id": "app-1",
                "fields": [
                    {"field_id": "a", "label": "Email", "input_type": "email"},
                    {"field_id": "b", "label": "Visa sponsorship", "input_type": "checkbox"},
                ],
            },
        ).json()
    assert body["auto_submit"] is False
    assert body["fields"][0]["suggested_value"] == "grace@example.com"
    assert body["fields"][1]["policy"] == "ask_first"


def test_form_assist_returns_reason_codes(tmp_path):
    service, repository, quests, profile_id = _real_service(tmp_path)
    service.application_service.packet = _packet().model_copy(
        update={"profile_id": profile_id}
    )
    fact = repository.create_fact(
        profile_id, FactCreate(fact_type="certification", value={"text": "CKA"})
    )
    repository.set_fact_state(fact.id, ReviewState.confirmed)
    for pattern, policy, value in (
        ("job_alerts", "auto_fill", True),
        ("talent_pool", "ask_first", False),
        ("newsletter", "never_auto", True),
        ("visa_sponsorship", "ask_first", False),
    ):
        quests.put_checkbox_rule(
            profile_id, pattern, CheckboxRuleUpdate(policy=policy, default_value=value)
        )

    cases = [
        ("Full name", "text", "package_answer"),
        ("Email", "email", "profile_field"),
        ("Certifications", "text", "confirmed_fact"),
        ("Send me job alerts", "checkbox", "checkbox_rule_auto"),
        ("Join our talent pool", "checkbox", "checkbox_rule_ask_first"),
        ("Do you require visa sponsorship?", "radio", "checkbox_rule_ask_first"),
        ("Subscribe to newsletter", "checkbox", "checkbox_rule_manual"),
        ("What are your salary expectations?", "text", "sensitive_field_manual"),
        ("Are you willing to relocate?", "checkbox", "sensitive_field_manual"),
        ("I am unable to relocate", "checkbox", "sensitive_negative_question"),
        ("Visa and relocation", "checkbox", "sensitive_mixed_question"),
        ("Favourite colour", "text", "no_answer_available"),
        ("Open source contributor", "checkbox", "no_answer_available"),
        ("Resume upload", "file", "skipped_control"),
    ]
    fields = _assist(service, *((label, kind, None) for label, kind, _ in cases))
    assert [(f.label, f.reason_code) for f in fields] == [
        (label, code) for label, _, code in cases
    ]
    assert all(f.reason for f in fields)


def test_extension_mark_submitted_requires_confirmation_and_updates_quota(tmp_path):
    app = main.create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        client.headers["X-JOBN-Session"] = client.get("/api/session").json()["token"]
        storage = app.state.storage
        profile_id = Repository(storage).create_profile(
            ProfileCreate(name="Grace Hopper", email="grace@example.com")
        ).id
        _job(storage, profile_id, "job-1", 90)
        evidence = collect_candidate_evidence(storage, profile_id)
        resume_id = _create_doc(
            DocumentRepository(storage),
            profile_id=profile_id,
            job_id="job-1",
            match_id=None,
            document_type=DocumentType.resume,
            profile_hash=evidence.source_profile_hash,
            job_hash=collect_job_requirements(storage, "job-1", evidence).source_job_hash,
            plain_text="Engineer",
        )
        base = f"/api/v1/profiles/{profile_id}"
        created = client.post(
            f"{base}/jobs/job-1/applications", json={"resume_document_id": resume_id}
        )
        assert created.status_code == 201
        app_id = created.json()["id"]
        url = f"/api/v1/extension/applications/{app_id}/mark-submitted"
        confirmed = {"confirmed_by_user": True}

        assert client.post(url, json=confirmed).status_code == 409
        assert client.post(f"/api/v1/applications/{app_id}/prepare-review").status_code == 200
        approved = client.post(
            f"/api/v1/applications/{app_id}/approve", json={"explicit_confirmation": True}
        )
        assert approved.status_code == 200

        for body in ({}, {"confirmed_by_user": False}, {"confirmed_by_user": "true"},
                     {"confirmed_by_user": 1}, {**confirmed, "state": "submitted"}):
            assert client.post(url, json=body).status_code == 422
        assert client.get(f"{base}/burst-queue").json()["submitted_today"] == 0
        assert client.get(f"/api/v1/applications/{app_id}").json()["state"] == "approved"

        missing = "/api/v1/extension/applications/missing/mark-submitted"
        assert client.post(missing, json=confirmed).status_code == 404

        response = client.post(url, json=confirmed)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["state"] == "submitted"
        assert body["submission_mode"] == "manual_only"
        assert body["submitted_at"]
        queue = client.get(f"{base}/burst-queue").json()
        assert (queue["submitted_today"], queue["remaining_today"], queue["items"]) == (1, 19, [])
        assert client.post(url, json=confirmed).status_code == 409


def test_extension_mark_submitted_requires_session_and_unlocked_storage(tmp_path, monkeypatch):
    storage = configure(tmp_path, monkeypatch)
    url = "/api/v1/extension/applications/any/mark-submitted"
    with TestClient(main.app) as client:
        assert client.post(url, json={"confirmed_by_user": True}).status_code == 401
        headers = {"X-JOBN-Session": client.get("/api/session").json()["token"]}
        storage.lock()
        response = client.post(url, headers=headers, json={"confirmed_by_user": True})
        assert response.status_code == 423
