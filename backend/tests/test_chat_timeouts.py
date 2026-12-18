"""Chat failure handling, with the Gemini client faked out (no API key needed)."""
import threading

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import errors, types

from app import agent
from app.auth import issue_token
from app.main import app
from app.routers import chat
from app.tools import dispatch

client = TestClient(app)


def _post(account="ACCT-001", conversation_id=None):
    return client.post(
        "/chat",
        json={"message": "Hi", "conversation_id": conversation_id},
        headers={"Authorization": f"Bearer {issue_token(account)}"},
    )


def _reply(text):
    content = types.Content(role="model", parts=[types.Part.from_text(text=text)])
    return types.GenerateContentResponse(candidates=[types.Candidate(content=content)])


@pytest.fixture
def gemini(monkeypatch):
    """Serve every Gemini call from fn(model_name)."""
    def install(fn):
        class Models:
            def generate_content(self, model, contents, config):
                return fn(model)

        fake = type("Client", (), {"models": Models()})()
        monkeypatch.setattr(agent, "GEMINI_API_KEYS", ["fake"])
        monkeypatch.setattr(agent, "_MODELS", ["primary", "fallback"])
        monkeypatch.setattr(agent, "_current_key_index", 0)
        monkeypatch.setattr(agent, "_current_model_index", 0)
        monkeypatch.setattr(agent, "_get_client", lambda index: fake)
        monkeypatch.setattr(chat, "_conversations", {})
    return install


def _time_out(model):
    raise httpx.ReadTimeout("slow")


def test_timeout_falls_back_to_next_model(gemini):
    gemini(lambda model: _time_out(model) if model == "primary" else _reply("hello"))
    res = _post()
    assert res.status_code == 200
    assert res.json()["reply"] == "hello"


def _gemini_504(model):
    raise errors.ServerError(504, {"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "Deadline expired"}})


@pytest.mark.parametrize("slow", [_time_out, _gemini_504])
def test_timeout_skips_the_other_keys_on_that_model(gemini, monkeypatch, slow):
    calls = []

    def fn(model):
        calls.append(model)
        return slow(model) if model == "primary" else _reply("hello")

    gemini(fn)
    monkeypatch.setattr(agent, "GEMINI_API_KEYS", ["k1", "k2", "k3"])
    assert _post().status_code == 200
    assert calls == ["primary", "fallback"]


def test_missing_tool_argument_is_reported_not_raised():
    result = dispatch("create_escalation", {"kind": "escalation", "reason": "x"}, "ACCT-001")
    assert "proposed_action" in result["error"]


def test_all_models_timing_out_returns_504_and_clean_history(gemini):
    gemini(_time_out)
    assert _post(conversation_id="c1").status_code == 504
    assert chat._conversations["c1"]["messages"] == []


def test_total_deadline_is_enforced(gemini, monkeypatch):
    monkeypatch.setattr(agent, "CHAT_TOTAL_TIMEOUT", 0)
    gemini(lambda model: _reply("never reached"))
    assert _post().status_code == 504


def test_slow_conversation_does_not_block_another(gemini):
    release, started = threading.Event(), threading.Event()

    def fn(model):
        if not started.is_set():
            started.set()
            assert release.wait(10)
        return _reply("ok")

    gemini(fn)
    slow = threading.Thread(target=_post, kwargs={"conversation_id": "slow"})
    slow.start()
    try:
        assert started.wait(5)
        assert _post(account="ACCT-002", conversation_id="other").status_code == 200
        assert not release.is_set()
        assert _post(conversation_id="slow").status_code == 409
    finally:
        release.set()
        slow.join()
