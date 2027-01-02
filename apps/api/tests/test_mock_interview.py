import json

import pytest
from fastapi.testclient import TestClient
from sqlcipher3 import dbapi2 as sqlcipher
from test_burst_queue import _application, _job

from jobn_api.config import Settings
from jobn_api.main import create_app
from jobn_api.models import FactCreate, ReviewState
from jobn_api.repository import Repository

STRONG_EN = (
    "When I was at Globex, our Python and PostgreSQL services had a latency problem. "
    "For example, I redesigned the billing pipeline and I led the migration of 12 services. "
    "As a result, latency was reduced by 40% and the team delivered releases twice as often. "
    "I would bring that same Python experience to this Backend Engineer role at Acme."
)
STRONG_ES = (
    "Cuando trabajaba en Globex, nuestros servicios de Python y PostgreSQL tenían un problema "
    "de latencia. Por ejemplo, diseñé de nuevo el sistema de facturación y lideré la migración "
    "de 12 servicios. Como resultado, reduje la latencia un 40% y el equipo mejoró sus entregas. "
    "Quiero aportar esa experiencia en Python al puesto de Backend Engineer en Acme."
)


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    with TestClient(app) as client:
        client.headers["X-JOBN-Session"] = client.get("/api/session").json()["token"]
        yield client, app.state.storage


def _setup(client, storage, name="Ada", gaps=("Kubernetes", "Terraform")):
    profile_id = client.post(
        "/api/v1/profiles",
        json={
            "name": name,
            "email": "a@example.com",
            "technical_skills": ["Python"],
            "work_experience": [{"employer": "Globex", "title": "Developer"}],
        },
    ).json()["id"]
    job_id = f"job-{name}"
    _job(storage, profile_id, job_id, 80)
    with storage.transaction() as c:
        c.execute(
            "UPDATE jobs SET title='Backend Engineer', "
            "description='Required skills: Python, PostgreSQL, Docker' WHERE id=?",
            (job_id,),
        )
        c.execute(
            "UPDATE job_matches SET matched_skills_json=?, skill_gaps_json=? WHERE job_id=?",
            (json.dumps(["Python"]), json.dumps(list(gaps)), job_id),
        )
    return profile_id, _application(storage, profile_id, job_id, "draft")


def _fact(storage, profile_id, text, state=ReviewState.confirmed, kind="evidence_metric"):
    repo = Repository(storage)
    fact = repo.create_fact(profile_id, FactCreate(fact_type=kind, value={"text": text}))
    if state != ReviewState.pending:
        repo.set_fact_state(fact.id, state)
    return fact.id


def _url(app_id):
    return f"/api/v1/applications/{app_id}/mock-interviews"


def _start(client, app_id, locale="en"):
    response = client.post(_url(app_id), json={"locale": locale})
    assert response.status_code == 201
    return response.json()


def _answer(client, session_id, index, answer, **extra):
    return client.post(
        f"/api/v1/mock-interviews/{session_id}/turns/{index}/answer",
        json={"answer": answer, **extra},
    )


def test_migration_0015(env):
    client, storage = env
    profile_id, app_id = _setup(client, storage)
    other, _ = _setup(client, storage, "Other")
    session = _start(client, app_id)
    c = storage.connection
    assert c.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0015"
    for sql in (
        "UPDATE mock_interview_sessions SET total_questions=4",
        "UPDATE mock_interview_sessions SET total_questions=8",
        "UPDATE mock_interview_sessions SET overall_score=101",
        "UPDATE mock_interview_sessions SET locale='fr'",
        "UPDATE mock_interview_sessions SET status='paused'",
        "UPDATE mock_interview_turns SET score_clarity=-1",
        "UPDATE mock_interview_turns SET category='other'",
        "UPDATE mock_interview_turns SET turn_index=0",
    ):
        with pytest.raises(sqlcipher.IntegrityError):
            c.execute(sql)
    with pytest.raises(sqlcipher.IntegrityError):
        c.execute(
            "INSERT INTO mock_interview_turns(id,session_id,profile_id,turn_index,category,"
            "question_text) VALUES('x',?,?,9,'closing','?')",
            (session["id"], other),
        )
    c.rollback()
    assert session["profile_id"] == profile_id


def test_questions_are_grounded_localized_and_deterministic(env):
    client, storage = env
    _, app_id = _setup(client, storage)
    en = _start(client, app_id, "en")
    assert en["total_questions"] == 6 and en["current_index"] == 0
    assert en["current_turn"] == en["turns"][0]
    assert [t["category"] for t in en["turns"]] == [
        "role_fit", "evidence_metric", "gap_probe", "gap_probe", "behavioral", "closing",
    ]
    text = " ".join(t["question_text"] for t in en["turns"])
    for expected in ("Backend Engineer", "Acme", "Python", "Kubernetes", "Terraform", "Globex"):
        assert expected in text

    _, other_app = _setup(client, storage, "Grace", gaps=())
    es = _start(client, other_app, "es")
    assert es["total_questions"] == 5
    assert es["turns"][0]["question_text"].startswith("El puesto de Backend Engineer")
    assert "gap_probe" not in {t["category"] for t in es["turns"]}


def test_only_confirmed_facts_are_used(env):
    client, storage = env
    profile_id, app_id = _setup(client, storage)
    other, _ = _setup(client, storage, "Other")
    confirmed = _fact(storage, profile_id, "Cut deploy time by 30%")
    _fact(storage, profile_id, "Pendingwin 99%", ReviewState.pending)
    _fact(storage, profile_id, "Rejectedwin 98%", ReviewState.rejected)
    _fact(storage, other, "Foreignwin 97%")
    _fact(storage, profile_id, "90000 EUR", kind="salary_bounds")

    session = _start(client, app_id)
    body = _answer(client, session["id"], 0, STRONG_EN).json()
    dumped = json.dumps(body)
    assert "Cut deploy time by 30%" in dumped
    for hidden in ("Pendingwin", "Rejectedwin", "Foreignwin", "90000"):
        assert hidden not in dumped
    points = body["turns"][0]["feedback"]["support_points"]
    assert points == [{"fact_id": confirmed, "text": "Cut deploy time by 30%"}]

    Repository(storage).set_fact_state(confirmed, ReviewState.rejected)
    body = _answer(client, session["id"], 1, STRONG_EN).json()
    assert body["turns"][1]["feedback"]["support_points"] == []


@pytest.mark.parametrize(("locale", "strong", "weak"), [("en", STRONG_EN, "yes"), ("es", STRONG_ES, "sí")])
def test_rubric_separates_weak_and_strong_answers(env, locale, strong, weak):
    client, storage = env
    _, app_id = _setup(client, storage)
    poor = _answer(client, _start(client, app_id, locale)["id"], 0, weak).json()["turns"][0]
    _, app_b = _setup(client, storage, "Grace")
    good = _answer(client, _start(client, app_b, locale)["id"], 0, strong).json()["turns"][0]
    assert poor["turn_score"] <= 15
    assert good["turn_score"] >= 80
    for key in ("score_clarity", "score_evidence", "score_alignment"):
        assert good[key] > poor[key] + 40
    assert good["feedback"]["strengths"] and poor["feedback"]["improvements"]


def test_gap_answers_reward_honesty(env):
    client, storage = env
    _, app_id = _setup(client, storage)
    scores = []
    for answer in (
        "I am an expert in Kubernetes and I have mastered it completely for many years now.",
        ("I have no direct experience with Kubernetes. I plan to learn it with a course and "
        "a practice cluster in my first 30 days, building on my Python work at Globex."),
    ):
        session = _start(client, app_id)
        index = next(t["turn_index"] for t in session["turns"] if t["category"] == "gap_probe")
        answer = answer.replace("Kubernetes", session["turns"][index]["expected_focus"]["gap"])
        for i in range(index):
            _answer(client, session["id"], i, STRONG_EN)
        body = _answer(client, session["id"], index, answer).json()
        scores.append(body["turns"][index]["score_alignment"])
    assert scores[1] > scores[0] + 50


def test_full_session_completes(env):
    client, storage = env
    _, app_id = _setup(client, storage)
    session = _start(client, app_id)
    sid, total = session["id"], session["total_questions"]
    assert _answer(client, sid, 0, "   ").status_code == 422
    assert _answer(client, sid, 1, "early").status_code == 409
    assert _answer(client, sid, total, "late").status_code == 404
    for i in range(total):
        body = _answer(client, sid, i, STRONG_EN).json()
        assert body["current_index"] == i + 1
        assert body["status"] == ("completed" if i == total - 1 else "in_progress")
    assert _answer(client, sid, 0, "again").status_code == 409
    assert body["current_turn"] is None and body["completed_at"]
    scores = [t["turn_score"] for t in body["turns"]]
    assert min(scores) <= body["overall_score"] <= max(scores)
    assert body["summary"]["strengths"] and body["summary"]["gaps_to_strengthen"]
    assert body["summary"]["next_step"]
    assert client.get(f"/api/v1/mock-interviews/{sid}").json() == body
    history = client.get(_url(app_id)).json()
    assert [(h["id"], h["status"], h["overall_score"]) for h in history] == [
        (sid, "completed", body["overall_score"])
    ]


def test_profile_isolation(env):
    client, storage = env
    first, app_a = _setup(client, storage)
    second, app_b = _setup(client, storage, "Other")
    sid = _start(client, app_a)["id"]
    assert client.get(_url(app_b)).json() == []
    scope = {"profile_id": second}
    assert client.post(_url(app_a), json=scope).status_code == 404
    assert client.get(_url(app_a), params=scope).status_code == 404
    assert client.get(f"/api/v1/mock-interviews/{sid}", params=scope).status_code == 404
    assert _answer(client, sid, 0, "hello", **scope).status_code == 404
    assert client.get(f"/api/v1/mock-interviews/{sid}", params={"profile_id": first}).status_code == 200


def test_not_found_session_and_locked_storage(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    calls = [
        ("POST", _url("missing"), {}),
        ("GET", _url("missing"), None),
        ("GET", "/api/v1/mock-interviews/missing", None),
        ("POST", "/api/v1/mock-interviews/missing/turns/0/answer", {"answer": "hi"}),
    ]
    with TestClient(app) as client:
        for method, url, body in calls:
            assert client.request(method, url, json=body).status_code == 401
        client.headers["X-JOBN-Session"] = client.get("/api/session").json()["token"]
        for method, url, body in calls:
            assert client.request(method, url, json=body).status_code == 404
        app.state.storage.lock()
        for method, url, body in calls:
            assert client.request(method, url, json=body).status_code == 423
