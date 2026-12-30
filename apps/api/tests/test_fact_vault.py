"""Unit & integration tests for Fact Vault, checkbox traffic-light rules, and daily quests."""

from datetime import date

from fastapi.testclient import TestClient

from jobn_api import main
from jobn_api.application_service import ApplicationService
from jobn_api.config import Settings
from jobn_api.document_models import DocumentType
from jobn_api.document_service import DocumentService
from jobn_api.extension_models import FormAssistRequest, InspectedFormField
from jobn_api.extension_service import ExtensionAssistService
from jobn_api.fact_vault_service import (
    CheckboxPolicy,
    CompleteQuestRequest,
    FactSource,
    FactStatus,
    FactVaultService,
    UpsertCheckboxRuleRequest,
    UpsertFactRequest,
)
from jobn_api.job_capture import JobCaptureRequest
from jobn_api.job_repository import JobRepository
from jobn_api.models import ProfileCreate
from jobn_api.repository import NotFoundError, Repository
from jobn_api.storage import EncryptedStorage


def _setup(tmp_path, monkeypatch):
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    repo = Repository(storage)
    jobs = JobRepository(storage)
    vault = FactVaultService(storage)
    settings = Settings(data_dir=tmp_path)
    monkeypatch.setattr(main, "storage", storage)
    monkeypatch.setattr(main, "repository", repo)
    monkeypatch.setattr(main, "job_repository", jobs)
    monkeypatch.setattr(main, "fact_vault_service", vault)
    monkeypatch.setattr(main, "settings", settings)
    return storage, repo, jobs, vault


def test_profile_isolation_for_facts_checkbox_rules_and_quests(tmp_path, monkeypatch):
    _storage, repo, _jobs, vault = _setup(tmp_path, monkeypatch)
    p1 = repo.create_profile(
        ProfileCreate(name="Alice One", email="alice@example.com", headline="Backend Engineer")
    )
    p2 = repo.create_profile(
        ProfileCreate(name="Bob Two", email="bob@example.com", headline="Product Designer")
    )

    vault.upsert_fact(
        p1.id,
        "salary_expectation",
        UpsertFactRequest(
            fact_value="95k-110k EUR",
            status=FactStatus.confirmed,
            source=FactSource.user_edit,
        ),
    )
    vault.upsert_checkbox_rule(
        p1.id,
        "remote_only",
        UpsertCheckboxRuleRequest(policy=CheckboxPolicy.auto_fill, default_value="true"),
    )

    p1_facts = vault.list_facts(p1.id)
    p2_facts = vault.list_facts(p2.id)
    assert len(p1_facts) == 1
    assert p1_facts[0].fact_key == "salary_expectation"
    assert p2_facts == []

    p1_rules = {r.field_pattern: r for r in vault.list_checkbox_rules(p1.id)}
    p2_rules = {r.field_pattern: r for r in vault.list_checkbox_rules(p2.id)}
    assert p1_rules["remote_only"].policy == CheckboxPolicy.auto_fill
    assert p2_rules["remote_only"].policy == CheckboxPolicy.ask_first

    q1 = vault.get_today_quests(p1.id)
    q2 = vault.get_today_quests(p2.id)
    assert len(q1.quests) > 0
    assert len(q2.quests) > 0
    # Completing p1's quest using p2's profile_id must raise NotFoundError.
    try:
        vault.complete_quest(p2.id, q1.quests[0].id, CompleteQuestRequest(answer_value="2 weeks"))
        raise AssertionError("Expected NotFoundError for cross-profile quest completion")
    except NotFoundError:
        pass


def test_safe_checkbox_defaults_never_auto_fill_visa_or_legal(tmp_path, monkeypatch):
    _storage, repo, _jobs, vault = _setup(tmp_path, monkeypatch)
    profile = repo.create_profile(
        ProfileCreate(name="Marco", email="marco@example.com", headline="Community Manager")
    )

    rules = {r.field_pattern: r for r in vault.list_checkbox_rules(profile.id)}
    assert rules["visa_sponsorship"].policy == CheckboxPolicy.ask_first
    assert rules["work_auth_*"].policy == CheckboxPolicy.ask_first
    assert rules["legal_declaration"].policy == CheckboxPolicy.never_auto
    assert rules["relocation"].policy == CheckboxPolicy.ask_first

    # Even if visa_sponsorship fact is confirmed, evaluation must NOT return auto_fill or suggested_value
    # until the user explicitly changes the rule policy to auto_fill.
    vault.upsert_fact(
        profile.id,
        "visa_sponsorship",
        UpsertFactRequest(fact_value="false", status=FactStatus.confirmed, source=FactSource.user_edit),
    )
    eval_visa = vault.evaluate_checkbox_field(
        profile.id,
        label="Will you now or in the future require visa sponsorship?",
        name="visa_sponsorship",
    )
    assert eval_visa.policy == CheckboxPolicy.ask_first
    assert eval_visa.suggested_value is None

    eval_legal = vault.evaluate_checkbox_field(
        profile.id,
        label="I certify and declare that all information provided is true.",
        name="legal_attestation",
    )
    assert eval_legal.policy == CheckboxPolicy.never_auto
    assert eval_legal.suggested_value is None


def test_completing_quests_persists_fact_adds_xp_and_tracks_streak(tmp_path, monkeypatch):
    _storage, repo, _jobs, vault = _setup(tmp_path, monkeypatch)
    profile = repo.create_profile(
        ProfileCreate(name="Elena", email="elena@example.com", headline="Frontend Engineer")
    )

    day1 = date(2026, 12, 28)
    day2 = date(2026, 12, 29)

    today_1 = vault.get_today_quests(profile.id, today=day1)
    assert 1 <= len(today_1.quests) <= 3
    first_quest = today_1.quests[0]

    res1 = vault.complete_quest(
        profile.id,
        first_quest.id,
        CompleteQuestRequest(answer_value="15 días"),
        today=day1,
    )
    assert res1.quest.status.value == "completed"
    assert res1.fact.fact_key == first_quest.fact_key
    assert res1.fact.fact_value == "15 días"
    assert res1.fact.status == FactStatus.confirmed
    assert res1.fact.source == FactSource.quest
    assert res1.stats.total_xp == 20
    assert res1.stats.streak_days == 1
    assert res1.stats.completed_count == 1

    # Re-completing same quest is idempotent and does not double-award XP.
    res1_again = vault.complete_quest(
        profile.id,
        first_quest.id,
        CompleteQuestRequest(answer_value="15 días"),
        today=day1,
    )
    assert res1_again.stats.total_xp == 20
    assert res1_again.stats.streak_days == 1

    # Next consecutive day increments streak to 2 and adds +20 XP.
    today_2 = vault.get_today_quests(profile.id, today=day2)
    assert len(today_2.quests) >= 1
    res2 = vault.complete_quest(
        profile.id,
        today_2.quests[0].id,
        CompleteQuestRequest(answer_value="50k-60k EUR"),
        today=day2,
    )
    assert res2.stats.total_xp == 40
    assert res2.stats.streak_days == 2
    assert res2.stats.completed_count == 2


def test_extension_form_assist_respects_checkbox_traffic_light(tmp_path, monkeypatch):
    storage, repo, jobs, vault = _setup(tmp_path, monkeypatch)
    profile = repo.create_profile(
        ProfileCreate(
            name="Sofia",
            email="sofia@example.com",
            headline="Systems Engineer",
            summary="Systems engineer focused on Python.",
            technical_skills=["Python"],
        )
    )
    job, _created, _dedup = jobs.capture_browser_job(
        JobCaptureRequest(
            title="Python Engineer",
            company="Acme",
            description="Python backend role.",
            url="https://jobs.example.com/jobs/1",
            application_url="https://jobs.example.com/apply/1",
        )
    )
    doc_service = DocumentService(storage)
    generated = doc_service.generate_and_save_draft(
        profile_id=profile.id,
        job_id=job.id,
        document_type=DocumentType.resume,
    )
    doc_service.approve_document(generated.id)

    app_service = ApplicationService(storage)
    packet = app_service.create_application_packet(
        profile_id=profile.id,
        job_id=job.id,
        resume_document_id=generated.id,
    )
    app_service.prepare_for_review(packet.id)
    app_service.approve_application(packet.id, explicit_confirmation=True)

    # Confirm a non-sensitive remote_only fact and explicitly set rule to auto_fill.
    vault.upsert_fact(
        profile.id,
        "remote_preference",
        UpsertFactRequest(fact_value="true", status=FactStatus.confirmed, source=FactSource.user_edit),
    )
    vault.upsert_checkbox_rule(
        profile.id,
        "remote_only",
        UpsertCheckboxRuleRequest(policy=CheckboxPolicy.auto_fill, fact_key="remote_preference"),
    )

    assist = ExtensionAssistService(app_service, jobs, repo, fact_vault_service=vault)
    result = assist.suggest_fields(
        FormAssistRequest(
            application_id=packet.id,
            page_url="https://jobs.example.com/apply/1",
            fields=[
                InspectedFormField(
                    field_id="cb-legal",
                    label="I certify and declare all information is accurate",
                    name="legal_declaration",
                    input_type="checkbox",
                ),
                InspectedFormField(
                    field_id="cb-visa",
                    label="Do you require visa sponsorship?",
                    name="visa_sponsorship",
                    input_type="checkbox",
                ),
                InspectedFormField(
                    field_id="cb-remote",
                    label="Open to remote-only work?",
                    name="remote_only",
                    input_type="checkbox",
                ),
            ],
        )
    )
    by_id = {f.field_id: f for f in result.fields}
    assert by_id["cb-legal"].policy == "never_auto"
    assert by_id["cb-legal"].suggested_value is None
    assert by_id["cb-legal"].manual_only is True

    assert by_id["cb-visa"].policy == "ask_first"
    assert by_id["cb-visa"].suggested_value is None
    assert by_id["cb-visa"].manual_only is True

    assert by_id["cb-remote"].policy == "auto_fill"
    assert by_id["cb-remote"].suggested_value == "true"
    assert by_id["cb-remote"].manual_only is False


def test_fact_vault_http_endpoints_and_skip(tmp_path, monkeypatch):
    _storage, repo, _jobs, _vault = _setup(tmp_path, monkeypatch)
    profile = repo.create_profile(
        ProfileCreate(name="Lucas", email="lucas@example.com", headline="DevOps Engineer")
    )

    with TestClient(main.app) as client:
        token = client.get("/api/session").json()["token"]
        headers = {"X-JOBN-Session": token}

        # PUT + GET facts
        put_fact = client.put(
            f"/api/v1/profiles/{profile.id}/facts/notice_period",
            headers=headers,
            json={"fact_value": "30 days", "status": "confirmed", "source": "user_edit"},
        )
        assert put_fact.status_code == 200
        assert put_fact.json()["fact_value"] == "30 days"

        facts = client.get(f"/api/v1/profiles/{profile.id}/vault/facts", headers=headers).json()
        assert len(facts) == 1

        # GET + PUT checkbox rules
        rules = client.get(f"/api/v1/profiles/{profile.id}/checkbox-rules", headers=headers).json()
        assert any(r["field_pattern"] == "visa_sponsorship" and r["policy"] == "ask_first" for r in rules)

        put_rule = client.put(
            f"/api/v1/profiles/{profile.id}/checkbox-rules/relocation",
            headers=headers,
            json={"policy": "never_auto"},
        )
        assert put_rule.status_code == 200
        assert put_rule.json()["policy"] == "never_auto"

        # GET today quests + complete + skip
        today_resp = client.get(f"/api/v1/profiles/{profile.id}/quests/today", headers=headers)
        assert today_resp.status_code == 200
        quests = today_resp.json()["quests"]
        assert len(quests) >= 2

        comp = client.post(
            f"/api/v1/profiles/{profile.id}/quests/{quests[0]['id']}/complete",
            headers=headers,
            json={"answer_value": "60k-70k EUR"},
        )
        assert comp.status_code == 200
        assert comp.json()["stats"]["total_xp"] == 20

        skipped = client.post(
            f"/api/v1/profiles/{profile.id}/quests/{quests[1]['id']}/skip",
            headers=headers,
        )
        assert skipped.status_code == 200
        assert skipped.json()["status"] == "skipped"
