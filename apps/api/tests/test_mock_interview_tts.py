import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient
from test_mock_interview import STRONG_EN, _answer, _setup, _start

from jobn_api import mock_interview_tts
from jobn_api.config import Settings
from jobn_api.elevenlabs_client import MAX_INTERVIEW_QUESTION_CHARS, ElevenLabsClient
from jobn_api.main import create_app

KEY = "sk_test_profile_secret_123"
GLOBAL_KEY = "sk_test_global_secret_456"
VOICE = "21m00Tcm4TlvDq8ikWAM"
AUDIO = b"ID3fake-mp3"
STATUS = "/api/v1/mock-interviews/tts-status"


class Provider:
    def __init__(self):
        self.calls = []
        self.fail = None

    def __call__(self, request):
        self.calls.append(request)
        if self.fail == "timeout":
            raise httpx.ReadTimeout(f"boom {KEY}")
        if self.fail:
            return httpx.Response(self.fail, text=f"bad key {KEY}")
        return httpx.Response(200, content=AUDIO, headers={"content-type": "audio/mpeg"})

    def client(self, **kwargs):
        kwargs["transport"] = httpx.MockTransport(self)
        return ElevenLabsClient(**kwargs)


@pytest.fixture
def provider(monkeypatch):
    fake = Provider()
    monkeypatch.setattr(mock_interview_tts, "ElevenLabsClient", fake.client)
    monkeypatch.setattr("jobn_api.main.ElevenLabsClient", fake.client)
    return fake


def _open(tmp_path, **settings):
    app = create_app(Settings(data_dir=tmp_path, **settings))
    return app, TestClient(app)


@pytest.fixture
def env(tmp_path, provider):
    app, client = _open(tmp_path, elevenlabs_enabled=False)
    with client:
        client.headers["X-JOBN-Session"] = client.get("/api/session").json()["token"]
        profile_id, app_id = _setup(client, app.state.storage)
        yield client, app.state.storage, profile_id, _start(client, app_id)


def _configure(client, profile_id):
    response = client.put(
        f"/api/v1/profiles/{profile_id}/comms-providers/elevenlabs",
        json={"api_key": KEY, "voice_id": VOICE},
    )
    assert response.status_code == 200, response.text


def _audio(client, session, index=0, **body):
    return client.post(f"/api/v1/mock-interviews/{session['id']}/turns/{index}/audio", json=body)


def _code(response):
    return response.json()["detail"]["error"]["code"]


def test_status_and_synthesis(env, provider, caplog):
    client, _, profile_id, session = env
    caplog.set_level(logging.DEBUG)
    _configure(client, profile_id)
    status = client.get(STATUS, params={"profile_id": profile_id})
    assert status.json() == {"configured": True, "provider": "elevenlabs"}
    assert status.headers["cache-control"] == "no-store"
    assert provider.calls == []
    response = _audio(client, session, consent_external_tts=True, profile_id=profile_id)
    assert response.status_code == 200
    assert response.content == AUDIO
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.headers["cache-control"] == "no-store"
    (call,) = provider.calls
    assert call.headers["xi-api-key"] == KEY
    assert json.loads(call.content) == {
        "text": session["turns"][0]["question_text"],
        "model_id": "eleven_multilingual_v2",
    }
    assert KEY not in status.text + str(response.headers) + caplog.text


def test_only_capped_question_is_sent(env, provider):
    client, storage, profile_id, session = env
    _configure(client, profile_id)
    assert _answer(client, session["id"], 0, STRONG_EN).status_code == 200
    with storage.transaction() as c:
        c.execute(
            "UPDATE mock_interview_turns SET question_text=? WHERE id=?",
            ("Tell Ada at a@example.com " + "about Python " * 100, session["turns"][0]["id"]),
        )
    assert _audio(client, session, consent_external_tts=True).status_code == 200
    text = json.loads(provider.calls[0].content)["text"]
    assert len(text) <= MAX_INTERVIEW_QUESTION_CHARS
    assert "Ada" not in text and "example.com" not in text and "Globex" not in text


@pytest.mark.parametrize("body", [{}, {"consent_external_tts": False},
                                  {"consent_external_tts": "true"}])
def test_consent_required(env, provider, body):
    client, _, profile_id, session = env
    _configure(client, profile_id)
    response = _audio(client, session, **body)
    assert response.status_code == 400 and _code(response) == "consent_required"
    url = f"/api/v1/mock-interviews/{session['id']}/turns/0/audio"
    assert client.post(url).status_code == 400
    assert provider.calls == []


def test_not_configured_and_profile_isolation(env, provider):
    client, storage, profile_id, session = env
    other, _ = _setup(client, storage, "Other")
    _configure(client, other)
    assert client.get(STATUS, params={"profile_id": profile_id}).json()["configured"] is False
    response = _audio(client, session, consent_external_tts=True)
    assert response.status_code == 503 and _code(response) == "tts_not_configured"
    assert provider.calls == []


@pytest.mark.parametrize("failure", [401, 429, 500, "timeout"])
def test_provider_failure_keeps_session(env, provider, caplog, failure):
    client, _, profile_id, session = env
    caplog.set_level(logging.DEBUG)
    _configure(client, profile_id)
    provider.fail = failure
    response = _audio(client, session, consent_external_tts=True)
    assert response.status_code == 502 and _code(response) == "tts_provider_error"
    assert KEY not in response.text + caplog.text
    assert client.get(f"/api/v1/mock-interviews/{session['id']}").json() == session
    assert _answer(client, session["id"], 0, STRONG_EN).status_code == 200


def test_not_found_and_locked(env, provider):
    client, storage, profile_id, session = env
    _configure(client, profile_id)
    other, _ = _setup(client, storage, "Other")
    ok = {"consent_external_tts": True}
    assert _audio(client, {"id": "missing"}, **ok).status_code == 404
    assert _audio(client, session, 99, **ok).status_code == 404
    assert _audio(client, session, -1, **ok).status_code == 404
    assert _audio(client, session, profile_id=other, **ok).status_code == 404
    url = f"/api/v1/mock-interviews/{session['id']}/turns/0/audio"
    assert client.post(url, params={"profile_id": other}, json=ok).status_code == 404
    assert client.get(STATUS, params={"profile_id": "missing"}).status_code == 404
    storage.lock()
    assert client.get(STATUS).status_code == 423
    assert _audio(client, session, **ok).status_code == 423
    assert provider.calls == []


def test_global_fallback(tmp_path, provider):
    app, client = _open(
        tmp_path, elevenlabs_enabled=True, elevenlabs_api_key=GLOBAL_KEY,
        elevenlabs_voice_id=VOICE,
    )
    with client:
        client.headers["X-JOBN-Session"] = client.get("/api/session").json()["token"]
        profile_id, app_id = _setup(client, app.state.storage)
        session = _start(client, app_id, "es")
        assert client.get(STATUS).json()["configured"] is True
        assert _audio(client, session, consent_external_tts=True).status_code == 200
        _configure(client, profile_id)
        assert _audio(client, session, consent_external_tts=True).status_code == 200
    assert [c.headers["xi-api-key"] for c in provider.calls] == [GLOBAL_KEY, KEY]
