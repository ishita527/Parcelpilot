"""The agent must never show a rupee amount that no tool returned."""
import pytest
from google.genai import types

from app import agent


def _content(*parts):
    return types.Content(role="model", parts=list(parts))


def _tool_result(result):
    part = types.Part.from_function_response(name="query_account_data", response={"result": result})
    return types.Content(role="user", parts=[part])


@pytest.mark.parametrize("reply, unsupported", [
    ("You are eligible for INR 480.", True),
    ("You are eligible for 480 INR.", True),
    ("You are eligible for \u20b9480.", True),
    ("The shipment fee was INR 2,400.", False),
    ("There is no fee (INR 0).", False),
    ("Your pickup was 3 hours late.", False),
])
def test_amount_detection(reply, unsupported):
    history = [_tool_result({"shipment_fee_inr": 2400.0})]
    assert agent._has_unsupported_amount(reply, history) is unsupported


def _run(monkeypatch, replies):
    replies, configs = iter(replies), []

    def fake(contents, config, deadline):
        configs.append(config)
        return types.GenerateContentResponse(candidates=[types.Candidate(content=next(replies))])

    monkeypatch.setattr(agent, "_generate_content", fake)
    messages = []
    return agent.run_agent("ACCT-002", messages, "Do I get a credit?"), configs, messages


def test_made_up_amount_forces_the_calculator(monkeypatch):
    call = types.Part.from_function_call(
        name="calculate_cancellation_or_credit",
        args={"calculation": "service_credit", "order_id": "ORD-2002"},
    )
    result, configs, messages = _run(monkeypatch, [
        _content(types.Part.from_text(text="You get INR 480.")),
        _content(call),
        _content(types.Part.from_text(text="You are eligible for INR 300.")),
    ])
    assert configs[1].tool_config.function_calling_config.mode == "ANY"
    assert configs[2].tool_config is None
    assert result["reply"] == "You are eligible for INR 300."
    assert "480" not in str(messages)


def test_gives_up_safely_if_the_amount_is_still_made_up(monkeypatch):
    bad = _content(types.Part.from_text(text="You get INR 480."))
    result, _, messages = _run(monkeypatch, [bad, bad])
    assert "480" not in result["reply"]
    assert [m.role for m in messages] == ["user", "model"]
