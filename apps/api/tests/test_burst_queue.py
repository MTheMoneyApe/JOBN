import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlcipher3 import dbapi2 as sqlcipher

from jobn_api.config import Settings
from jobn_api.main import create_app

TS = "2026-12-01T00:00:00+00:00"


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        client.headers["X-JOBN-Session"] = client.get("/api/session").json()["token"]
        yield client, app.state.storage


def _profile(client, name="Ada"):
    response = client.post("/api/v1/profiles", json={"name": name, "email": "a@example.com"})
    return response.json()["id"]


def _match(storage, profile_id, job_id, score, *, state="eligible", at=TS):
    with storage.transaction() as c:
        c.execute(
            "INSERT INTO job_matches(id,profile_id,job_id,score,evidence_coverage,"
            "eligibility_state,hard_constraints_json,matched_skills_json,skill_gaps_json,"
            "unknowns_json,explanation_json,profile_content_hash,job_content_hash,"
            "embedding_model_identity,algorithm_version,computed_at) "
            "VALUES(?,?,?,?,90,?,'{}','[]','[]','[]','{}',?,'j','e','v1',?)",
            (str(uuid.uuid4()), profile_id, job_id, score, state, str(uuid.uuid4()), at),
        )


def _job(storage, profile_id, job_id, score, company="Acme", status="open"):
    with storage.transaction() as c:
        c.execute(
            "INSERT INTO jobs(id,title,company,first_seen,last_seen,last_verified,status,"
            "content_hash,provenance_state,created_at,updated_at) "
            "VALUES(?,'Engineer',?,?,?,?,?,'j','direct_ats_verified',?,?)",
            (job_id, company, TS, TS, TS, status, TS, TS),
        )
    _match(storage, profile_id, job_id, score)


def _application(storage, profile_id, job_id, state, at=TS):
    app_id = str(uuid.uuid4())
    with storage.transaction() as c:
        c.execute(
            "INSERT INTO applications(id,profile_id,job_id,state,source_profile_hash,"
            "source_job_hash,created_at,updated_at,submitted_at) VALUES(?,?,?,?,'p','j',?,?,?)",
            (app_id, profile_id, job_id, state, at, at, at if state == "submitted" else None),
        )
    return app_id


def _url(profile_id, path="burst-queue"):
    return f"/api/v1/profiles/{profile_id}/{path}"


def _ids(client, profile_id):
    return [item["job_id"] for item in client.get(_url(profile_id)).json()["items"]]


def test_migration_0014_creates_constrained_table(env):
    client, storage = env
    profile_id = _profile(client)
    c = storage.connection
    assert c.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0014"
    c.execute(
        "INSERT INTO burst_queue_settings(profile_id, updated_at) VALUES(?,?)", (profile_id, TS)
    )
    row = c.execute(
        "SELECT min_match_score, daily_limit, excluded_companies_json FROM burst_queue_settings"
    ).fetchone()
    assert tuple(row) == (75, 20, "[]")
    for column, value in (("min_match_score", 101), ("min_match_score", -1),
                          ("daily_limit", 0), ("daily_limit", 101)):
        with pytest.raises(sqlcipher.IntegrityError):
            c.execute(f"UPDATE burst_queue_settings SET {column}=?", (value,))
    with pytest.raises(sqlcipher.IntegrityError):
        c.execute(
            "INSERT INTO burst_queue_settings(profile_id, updated_at) VALUES('ghost',?)", (TS,)
        )
    c.rollback()


def test_settings_defaults_validation_and_normalization(env):
    client, _ = env
    url = _url(_profile(client), "burst-settings")
    response = client.get(url)
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert (body["min_match_score"], body["daily_limit"]) == (75, 20)
    assert body["excluded_companies"] == [] and body["updated_at"] is None

    for invalid in ({"min_match_score": 101}, {"daily_limit": 0}, {"unknown": 1}):
        assert client.put(url, json=invalid).status_code == 422

    saved = client.put(
        url,
        json={
            "min_match_score": 60,
            "daily_limit": 5,
            "excluded_companies": [" Acme ", "", "ACME", "  ", "Globex"],
        },
    ).json()
    assert saved["excluded_companies"] == ["Acme", "Globex"]
    assert client.get(url).json() == saved
    assert client.get(_url("missing")).status_code == 404
    assert client.get(_url("missing", "burst-settings")).status_code == 404


def test_queue_filters_by_latest_score_and_sorts_descending(env):
    client, storage = env
    profile_id = _profile(client)
    _job(storage, profile_id, "edge", 75)
    _job(storage, profile_id, "top", 96.5)
    _job(storage, profile_id, "low", 74.9)
    _job(storage, profile_id, "closed", 99, status="closed")
    _job(storage, profile_id, "dropped", 90)
    _match(storage, profile_id, "dropped", 50, at="2026-12-02T00:00:00+00:00")
    _job(storage, profile_id, "blocked", 90)
    _match(storage, profile_id, "blocked", 95, state="blocked", at="2026-12-02T00:00:00+00:00")
    assert _ids(client, profile_id) == ["top", "edge"]


def test_queue_excludes_companies_case_insensitively(env):
    client, storage = env
    profile_id = _profile(client)
    _job(storage, profile_id, "a", 90, company="ACME Corp")
    _job(storage, profile_id, "b", 85, company="Globex")
    client.put(_url(profile_id, "burst-settings"), json={"excluded_companies": ["acme corp"]})
    assert _ids(client, profile_id) == ["b"]


def test_queue_excludes_submitted_and_withdrawn(env):
    client, storage = env
    profile_id = _profile(client)
    for job_id in ("sent", "dropped", "draft", "fresh"):
        _job(storage, profile_id, job_id, 80)
    _application(storage, profile_id, "sent", "submitted")
    _application(storage, profile_id, "dropped", "withdrawn")
    draft = _application(storage, profile_id, "draft", "draft")
    items = {i["job_id"]: i for i in client.get(_url(profile_id)).json()["items"]}
    assert set(items) == {"draft", "fresh"}
    assert items["draft"]["application_id"] == draft
    assert items["fresh"]["application_id"] is None


def test_daily_quota(env):
    client, storage = env
    profile_id = _profile(client)
    now = datetime.now(UTC)
    client.put(_url(profile_id, "burst-settings"), json={"daily_limit": 2})
    for job_id in ("old", "one", "two", "three"):
        _job(storage, profile_id, job_id, 80)
    _application(storage, profile_id, "old", "submitted", (now - timedelta(days=1)).isoformat())

    def quota():
        body = client.get(_url(profile_id)).json()
        assert body["submission_mode"] == "manual_only"
        return (body["submitted_today"], body["daily_limit"], body["remaining_today"],
                body["limit_reached"])

    assert quota() == (0, 2, 2, False)
    _application(storage, profile_id, "one", "submitted", now.isoformat())
    assert quota() == (1, 2, 1, False)
    _application(storage, profile_id, "two", "submitted", now.isoformat())
    assert quota() == (2, 2, 0, True)
    _application(storage, profile_id, "three", "submitted", now.isoformat())
    assert quota() == (3, 2, 0, True)


def test_profile_isolation(env):
    client, storage = env
    first, second = _profile(client, "One"), _profile(client, "Two")
    _job(storage, first, "shared", 90)
    _job(storage, first, "private", 90)
    _match(storage, second, "shared", 80)
    _application(storage, first, "shared", "submitted", datetime.now(UTC).isoformat())
    client.put(_url(first, "burst-settings"), json={"daily_limit": 1})

    body = client.get(_url(second)).json()
    assert [i["job_id"] for i in body["items"]] == ["shared"]
    assert body["items"][0]["score"] == 80
    assert (body["submitted_today"], body["daily_limit"]) == (0, 20)
    assert client.get(_url(second, "burst-settings")).json()["updated_at"] is None


def test_routes_require_session(env):
    client, _ = env
    profile_id = _profile(client)
    del client.headers["X-JOBN-Session"]
    assert client.get(_url(profile_id)).status_code == 401
    assert client.put(_url(profile_id, "burst-settings"), json={}).status_code == 401
