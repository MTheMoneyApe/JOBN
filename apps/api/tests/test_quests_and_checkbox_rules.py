from fastapi.testclient import TestClient

from jobn_api.config import Settings
from jobn_api.main import create_app
from jobn_api.models import FactCreate, ProfileCreate
from jobn_api.repository import Repository
from jobn_api.storage import EncryptedStorage


def _profile(name: str, email: str) -> ProfileCreate:
    return ProfileCreate(name=name, email=email)


def _client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    client = TestClient(app)
    client.__enter__()
    token = client.get("/api/session").json()["token"]
    return client, {"X-JOBN-Session": token}


def test_sqlcipher_migration_0013_creates_quest_tables(tmp_path):
    store = EncryptedStorage(tmp_path)
    connection = store.unlock()
    assert connection.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0013"
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert {"checkbox_rules", "daily_quests", "profile_quest_stats"} <= tables
    store.lock()


def test_checkbox_defaults_and_profile_isolation(tmp_path):
    client, headers = _client(tmp_path)
    try:
        first = client.post(
            "/api/v1/profiles",
            headers=headers,
            json={"name": "Ada Lovelace", "email": "ada@example.com"},
        ).json()
        second = client.post(
            "/api/v1/profiles",
            headers=headers,
            json={"name": "Grace Hopper", "email": "grace@example.com"},
        ).json()
        rules = client.get(
            f"/api/v1/profiles/{first['id']}/checkbox-rules", headers=headers
        ).json()
        by_pattern = {item["field_pattern"]: item for item in rules}
        assert by_pattern["visa_sponsorship"]["policy"] != "auto_fill"
        assert by_pattern["visa_sponsorship"]["policy"] in {"ask_first", "never_auto"}
        for pattern in (
            "visa_sponsorship",
            "work_auth",
            "relocation",
            "legal_declaration",
            "diversity_consent",
        ):
            assert by_pattern[pattern]["policy"] in {"ask_first", "never_auto"}

        denied = client.put(
            f"/api/v1/profiles/{first['id']}/checkbox-rules/visa_sponsorship",
            headers=headers,
            json={"policy": "auto_fill"},
        )
        assert denied.status_code == 422

        updated = client.put(
            f"/api/v1/profiles/{first['id']}/checkbox-rules/visa_sponsorship",
            headers=headers,
            json={"policy": "never_auto", "default_value": False},
        )
        assert updated.status_code == 200
        assert updated.json()["policy"] == "never_auto"

        other = client.get(
            f"/api/v1/profiles/{second['id']}/checkbox-rules", headers=headers
        ).json()
        other_visa = next(item for item in other if item["field_pattern"] == "visa_sponsorship")
        assert other_visa["policy"] == "ask_first"
        assert other_visa["profile_id"] == second["id"]
    finally:
        client.__exit__(None, None, None)


def test_complete_and_skip_quests_award_xp_and_persist_facts(tmp_path):
    storage = EncryptedStorage(tmp_path)
    storage.unlock()
    repository = Repository(storage)
    profile = repository.create_profile(_profile("Quest User", "quest@example.com"))
    pending = repository.create_fact(
        profile.id,
        FactCreate(fact_type="skill", value={"text": "Python"}),
    )
    storage.lock()

    client, headers = _client(tmp_path)
    try:
        today = client.get(
            f"/api/v1/profiles/{profile.id}/quests/today", headers=headers
        )
        assert today.status_code == 200
        body = today.json()
        assert body["xp_total"] == 0
        assert body["streak_days"] == 0
        assert 1 <= len(body["quests"]) <= 3
        pending_quest = next(
            quest for quest in body["quests"] if quest["quest_type"] == "confirm_pending_facts"
        )
        completed = client.post(
            f"/api/v1/profiles/{profile.id}/quests/{pending_quest['id']}/complete",
            headers=headers,
            json={"fact_id": pending.id},
        )
        assert completed.status_code == 200
        assert completed.json()["xp_total"] == 20
        assert completed.json()["streak_days"] == 1

        facts = client.get(f"/api/v1/profiles/{profile.id}/facts", headers=headers).json()
        confirmed = next(item for item in facts if item["id"] == pending.id)
        assert confirmed["review_state"] == "confirmed"

        remaining = [
            quest for quest in completed.json()["quests"] if quest["status"] == "pending"
        ]
        if remaining:
            skipped = client.post(
                f"/api/v1/profiles/{profile.id}/quests/{remaining[0]['id']}/skip",
                headers=headers,
            )
            assert skipped.status_code == 200
            skipped_quest = next(
                quest
                for quest in skipped.json()["quests"]
                if quest["id"] == remaining[0]["id"]
            )
            assert skipped_quest["status"] == "skipped"
            assert skipped.json()["xp_total"] == 20

        salary = next(
            (
                quest
                for quest in completed.json()["quests"]
                if quest["quest_type"] == "salary_bounds" and quest["status"] == "pending"
            ),
            None,
        )
        if salary:
            salary_done = client.post(
                f"/api/v1/profiles/{profile.id}/quests/{salary['id']}/complete",
                headers=headers,
                json={"answer": "65000 EUR"},
            )
            assert salary_done.status_code == 200
            assert salary_done.json()["xp_total"] == 40
            facts = client.get(
                f"/api/v1/profiles/{profile.id}/facts", headers=headers
            ).json()
            assert any(
                item["fact_type"] == "salary_bounds" and item["review_state"] == "confirmed"
                for item in facts
            )
    finally:
        client.__exit__(None, None, None)


def test_quest_complete_rejects_other_profile(tmp_path):
    client, headers = _client(tmp_path)
    try:
        first = client.post(
            "/api/v1/profiles",
            headers=headers,
            json={"name": "Ada Lovelace", "email": "ada@example.com"},
        ).json()
        second = client.post(
            "/api/v1/profiles",
            headers=headers,
            json={"name": "Grace Hopper", "email": "grace@example.com"},
        ).json()
        quests = client.get(
            f"/api/v1/profiles/{first['id']}/quests/today", headers=headers
        ).json()["quests"]
        stolen = client.post(
            f"/api/v1/profiles/{second['id']}/quests/{quests[0]['id']}/complete",
            headers=headers,
            json={"answer": "no"},
        )
        assert stolen.status_code == 404
    finally:
        client.__exit__(None, None, None)
