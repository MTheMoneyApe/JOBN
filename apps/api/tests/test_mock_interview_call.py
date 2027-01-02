import json
import logging

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from test_mock_interview import STRONG_EN, _answer, _setup, _start

from jobn_api import mock_interview_call
from jobn_api.config import Settings
from jobn_api.main import create_app
from jobn_api.vonage_client import MAX_INTERVIEW_CALL_CHARS, VonageVoiceClient

APP_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
SOURCE = "447700900123"
GLOBAL_SOURCE = "447700900456"
PHONE = "+34600111222"
CALL_ID = "63f61863-4a51-4f6b-86e1-46edebcf9356"
STATUS = "/api/v1/mock-interviews/call-status"
OK = {"to_phone_e164": PHONE, "consent_external_call": True}
PEM = (
    rsa.generate_private_key(public_exponent=65537, key_size=2048)
    .private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    .decode()
)
SECRETS = (APP_ID, SOURCE, GLOBAL_SOURCE, PEM.splitlines()[5], PHONE[1:])


def _assert_clean(text):
    for secret in SECRETS:
        assert secret not in text


class Provider:
    def __init__(self):
        self.calls = []
        self.fail = None

    def __call__(self, request):
        self.calls.append(json.loads(request.content))
        leak = f"{APP_ID} {SOURCE} {PHONE} {PEM}"
        if self.fail == "timeout":
            raise httpx.ReadTimeout(leak)
        if self.fail:
            return httpx.Response(self.fail, text=leak)
        return httpx.Response(201, json={"uuid": CALL_ID, "status": "started"})

    def client(self, **kwargs):
        kwargs["transport"] = httpx.MockTransport(self)
        return VonageVoiceClient(**kwargs)


@pytest.fixture
def provider(monkeypatch):
    fake = Provider()
    monkeypatch.setattr(mock_interview_call, "VonageVoiceClient", fake.client)
    monkeypatch.setattr("jobn_api.main.VonageVoiceClient", fake.client)
    return fake


def _login(client):
    client.headers["X-JOBN-Session"] = client.get("/api/session").json()["token"]


@pytest.fixture
def env(tmp_path, provider):
    app = create_app(Settings(data_dir=tmp_path, vonage_enabled=False))
    with TestClient(app) as client:
        _login(client)
        profile_id, app_id = _setup(client, app.state.storage)
        yield client, app.state.storage, profile_id, _start(client, app_id, "es")


def _configure(client, profile_id, **extra):
    body = {"application_id": APP_ID, "private_key": PEM, "virtual_number": f"+{SOURCE}"}
    response = client.put(
        f"/api/v1/profiles/{profile_id}/comms-providers/vonage", json=extra or body
    )
    assert response.status_code == 200, response.text


def _url(session, index=0):
    return f"/api/v1/mock-interviews/{session['id']}/turns/{index}/call"


def _call(client, session, index=0, **body):
    return client.post(_url(session, index), json=body)


def _code(response):
    return response.json()["detail"]["error"]["code"]


def test_status_and_call(env, provider, caplog):
    client, storage, profile_id, session = env
    caplog.set_level(logging.DEBUG)
    _configure(client, profile_id)
    status = client.get(STATUS, params={"profile_id": profile_id})
    assert status.json() == {"configured": True, "provider": "vonage"}
    assert status.headers["cache-control"] == "no-store"
    assert provider.calls == []
    response = _call(client, session, profile_id=profile_id, **OK)
    assert response.status_code == 200
    assert response.json() == {"status": "initiated", "provider": "vonage", "call_uuid": CALL_ID}
    assert response.headers["cache-control"] == "no-store"
    assert provider.calls == [
        {
            "to": [{"type": "phone", "number": PHONE[1:]}],
            "from": {"type": "phone", "number": SOURCE},
            "ncco": [
                {
                    "action": "talk",
                    "text": session["turns"][0]["question_text"],
                    "language": "es-ES",
                }
            ],
        }
    ]
    _assert_clean(status.text + response.text + str(response.headers) + caplog.text)
    c = storage.connection
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    for table in tables:
        assert PHONE[1:] not in repr([tuple(r) for r in c.execute(f'SELECT * FROM "{table}"')])
    again = _call(client, session, **OK)
    assert again.status_code == 409 and _code(again) == "call_in_progress"
    assert len(provider.calls) == 1


def test_only_capped_current_question_is_sent(env, provider):
    client, storage, profile_id, session = env
    _configure(client, profile_id)
    assert _answer(client, session["id"], 0, STRONG_EN).status_code == 200
    assert _code(_call(client, session, 0, **OK)) == "turn_not_current"
    with storage.transaction() as c:
        c.execute(
            "UPDATE mock_interview_turns SET question_text=? WHERE id=?",
            ("Tell Ada at a@example.com " + "about Python " * 100, session["turns"][1]["id"]),
        )
    assert _call(client, session, 1, **OK).status_code == 200
    text = provider.calls[0]["ncco"][0]["text"]
    assert len(text) <= MAX_INTERVIEW_CALL_CHARS
    assert "Ada" not in text and "example.com" not in text and "Globex" not in text


def test_consent_and_phone_validation(env, provider, caplog):
    client, _, profile_id, session = env
    caplog.set_level(logging.DEBUG)
    _configure(client, profile_id)
    for extra in ({}, {"consent_external_call": False}, {"consent_external_call": "true"}):
        response = _call(client, session, to_phone_e164=PHONE, **extra)
        assert response.status_code == 400 and _code(response) == "consent_required"
    assert client.post(_url(session)).status_code == 400
    for phone in (None, 34600111222, PHONE[1:], "+034600111222", "+34 600111222",
                  PHONE + "\n", "+3460", "+3460011122233333", "+34600abc222"):
        response = _call(client, session, to_phone_e164=phone, consent_external_call=True)
        assert response.status_code == 400 and _code(response) == "invalid_phone_number"
        _assert_clean(response.text)
    for raw in (json.dumps([PHONE]), json.dumps({**OK, "extra": 1}), f'{{"x": "{PHONE}'):
        response = client.post(_url(session), content=raw)
        assert response.status_code == 400 and _code(response) == "invalid_request"
        _assert_clean(response.text)
    assert client.post(_url(session), content="x" * 5000).status_code == 413
    _assert_clean(caplog.text)
    assert provider.calls == []


def test_not_configured(env, provider):
    client, storage, profile_id, session = env
    other, _ = _setup(client, storage, "Other")
    _configure(client, other)
    _configure(client, profile_id, api_key="abcd1234", api_secret="secret-value")
    assert client.get(STATUS, params={"profile_id": profile_id}).json()["configured"] is False
    response = _call(client, session, **OK)
    assert response.status_code == 503 and _code(response) == "call_not_configured"
    assert provider.calls == []


@pytest.mark.parametrize("failure", [401, 429, 500, "timeout"])
def test_provider_failure_keeps_session(env, provider, caplog, failure):
    client, _, profile_id, session = env
    caplog.set_level(logging.DEBUG)
    _configure(client, profile_id)
    provider.fail = failure
    response = _call(client, session, **OK)
    assert response.status_code == 502 and _code(response) == "call_provider_error"
    _assert_clean(response.text + caplog.text)
    assert client.get(f"/api/v1/mock-interviews/{session['id']}").json() == session
    assert _answer(client, session["id"], 0, STRONG_EN).status_code == 200


def test_not_found_and_locked(env, provider):
    client, storage, profile_id, session = env
    _configure(client, profile_id)
    other, _ = _setup(client, storage, "Other")
    assert _call(client, {"id": "missing"}, **OK).status_code == 404
    assert _call(client, session, 99, **OK).status_code == 404
    assert _call(client, session, profile_id=other, **OK).status_code == 404
    assert client.post(_url(session), params={"profile_id": other}, json=OK).status_code == 404
    assert client.get(STATUS, params={"profile_id": "missing"}).status_code == 404
    storage.lock()
    assert client.get(STATUS).status_code == 423
    assert _call(client, session, **OK).status_code == 423
    assert provider.calls == []


def test_global_fallback(tmp_path, provider):
    app = create_app(
        Settings(
            data_dir=tmp_path,
            vonage_enabled=True,
            vonage_application_id=APP_ID,
            vonage_private_key=PEM,
            vonage_virtual_number=GLOBAL_SOURCE,
        )
    )
    with TestClient(app) as client:
        _login(client)
        profile_id, app_id = _setup(client, app.state.storage)
        session = _start(client, app_id, "en")
        assert client.get(STATUS).json()["configured"] is True
        assert _call(client, session, **OK).status_code == 200
        _configure(client, profile_id)
        assert _answer(client, session["id"], 0, STRONG_EN).status_code == 200
        assert _call(client, session, 1, **OK).status_code == 200
    assert [c["from"]["number"] for c in provider.calls] == [GLOBAL_SOURCE, SOURCE]
    assert provider.calls[0]["ncco"][0]["language"] == "en-US"
