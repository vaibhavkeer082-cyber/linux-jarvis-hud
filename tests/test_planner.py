"""Tests for LLM planning, JSON extraction, and fallback behavior."""

import json

import pytest
import requests

from jarvis_hud.actions import ActionValidationError
from jarvis_hud.config import Settings
from jarvis_hud.planner import (
    BackendError,
    Planner,
    build_system_prompt,
    extract_json,
    parse_plan_payload,
)


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text or (json.dumps(payload) if payload is not None else "")

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, *, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def gemini_response(plan):
    return FakeResponse(
        200,
        {
            "candidates": [
                {
                    "content": {
                        "parts": [{"text": json.dumps(plan)}],
                        "role": "model",
                    }
                }
            ]
        },
    )


def openrouter_response(plan, *, fenced=False):
    content = json.dumps(plan)
    if fenced:
        content = f"```json\n{content}\n```"
    return FakeResponse(
        200,
        {"choices": [{"message": {"role": "assistant", "content": content}}]},
    )


def test_system_prompt_contains_schema_and_context():
    prompt = build_system_prompt()
    for action in ("open_app", "open_url", "youtube_play", "create_structure", "run_command"):
        assert action in prompt
    assert "Return ONLY one JSON object" in prompt
    assert "never" in prompt.lower()
    assert "home directory" in prompt.lower()


def test_gemini_success_and_request_shape():
    plan = {
        "message": "Opening Firefox.",
        "actions": [{"action": "open_app", "app": "firefox"}],
    }
    session = FakeSession([gemini_response(plan)])
    settings = Settings(backend="gemini", gemini_api_key="gem-secret")
    result = Planner(settings, session=session).plan("open firefox")

    assert result.backend == "gemini"
    assert result.backend_label == "GEMINI"
    assert result.message == "Opening Firefox."
    assert [a.kind for a in result.actions] == ["open_app"]
    assert result.notice == ""
    assert not result.needs_confirmation

    call = session.calls[0]
    assert "models/gemini-3-flash-preview:generateContent" in call["url"]
    assert "key=" not in call["url"]
    assert call["headers"]["x-goog-api-key"] == "gem-secret"
    assert call["json"]["contents"][0]["parts"][0]["text"] == "open firefox"
    assert call["json"]["generationConfig"]["responseMimeType"] == "application/json"
    assert "system_instruction" in call["json"]
    assert call["timeout"] == 30.0


def test_gemini_ignores_thought_parts_and_reads_json():
    payload = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"text": "internal reasoning", "thought": True},
                        {"text": '{"message":"Opening.","actions":[{"action":"open_url","url":"example.com"}]}'},
                    ]
                }
            }
        ]
    }
    session = FakeSession([FakeResponse(200, payload)])
    settings = Settings(backend="gemini", gemini_api_key="k")
    result = Planner(settings, session=session).plan("open example.com")
    assert result.actions[0].params["url"] == "https://example.com"


def test_openrouter_success_when_only_openrouter_key_is_set():
    plan = {
        "message": "Cueing it up.",
        "actions": [{"action": "youtube_play", "query": "lofi hip hop"}],
    }
    session = FakeSession([openrouter_response(plan, fenced=True)])
    settings = Settings(backend="auto", openrouter_api_key="or-secret")
    result = Planner(settings, session=session).plan("play lofi hip hop on youtube")

    assert result.backend == "openrouter"
    assert result.backend_label == "OPENROUTER"
    assert result.actions[0].params["query"] == "lofi hip hop"
    call = session.calls[0]
    assert call["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer or-secret"
    assert call["headers"]["X-Title"] == "JarvisHUD"
    assert call["json"]["model"] == "openrouter/free"
    assert call["json"]["response_format"] == {"type": "json_object"}
    assert call["json"]["messages"][0]["role"] == "system"


def test_openrouter_retries_without_response_format_on_400():
    plan = {"message": "Done.", "actions": [{"action": "open_app", "app": "code"}]}
    first = FakeResponse(400, {"error": {"message": "response_format is not supported"}})
    second = openrouter_response(plan)
    session = FakeSession([first, second])
    settings = Settings(backend="openrouter", openrouter_api_key="or-secret")
    result = Planner(settings, session=session).plan("open code")

    assert result.backend == "openrouter"
    assert len(session.calls) == 2
    assert "response_format" in session.calls[0]["json"]
    assert "response_format" not in session.calls[1]["json"]


def test_gemini_429_falls_back_to_offline_with_notice():
    response = FakeResponse(
        429,
        {"error": {"message": "Quota exceeded for model gemini-3-flash-preview"}},
    )
    # 429 is retried on each fallback model before giving up on Gemini.
    session = FakeSession([response, response, response, response])
    settings = Settings(backend="auto", gemini_api_key="gem-secret")
    result = Planner(settings, session=session).plan("open firefox")

    assert result.backend == "offline"
    assert result.backend_label == "OFFLINE"
    assert result.actions[0].kind == "open_app"
    assert result.actions[0].params["app"] == "firefox"
    assert "Gemini unavailable" in result.notice
    assert "rate limit or free quota reached" in result.notice
    assert "offline parser" in result.notice
    assert "gem-secret" not in result.notice
    urls = [call["url"] for call in session.calls]
    assert len(urls) == 4
    assert "gemini-3-flash-preview" in urls[0]
    assert "gemini-flash-lite-latest" in urls[1]
    assert "gemini-3.6-flash" in urls[2]
    assert "gemini-flash-latest" in urls[3]


def test_gemini_overloaded_model_falls_back_to_next_model():
    plan = {
        "message": "Opening Firefox.",
        "actions": [{"action": "open_app", "app": "firefox"}],
    }
    session = FakeSession(
        [
            FakeResponse(503, {"error": {"message": "This model is currently experiencing high demand."}}),
            gemini_response(plan),
        ]
    )
    settings = Settings(backend="gemini", gemini_api_key="gem-secret")
    result = Planner(settings, session=session).plan("open firefox")

    assert result.backend == "gemini"
    assert result.backend_label == "GEMINI"
    assert result.message == "Opening Firefox."
    assert [a.kind for a in result.actions] == ["open_app"]
    assert "Gemini model gemini-3-flash-preview unavailable" in result.notice
    assert "used gemini-flash-lite-latest instead" in result.notice
    assert "gem-secret" not in result.notice
    assert len(session.calls) == 2
    assert "gemini-3-flash-preview" in session.calls[0]["url"]
    assert "gemini-flash-lite-latest" in session.calls[1]["url"]


def test_gemini_auth_error_does_not_try_fallback_models():
    session = FakeSession(
        [FakeResponse(401, {"error": {"message": "API key not valid"}})]
    )
    settings = Settings(backend="gemini", gemini_api_key="bad-key")
    result = Planner(settings, session=session).plan("open firefox")

    assert result.backend == "offline"
    assert result.actions[0].params["app"] == "firefox"
    assert "invalid API key or access denied" in result.notice
    assert len(session.calls) == 1


def test_gemini_fallback_models_skip_configured_model():
    settings = Settings(backend="gemini", gemini_api_key="k", gemini_model="gemini-3.6-flash")
    assert Planner(settings, session=FakeSession([]))._gemini_models() == [
        "gemini-3.6-flash",
        "gemini-flash-lite-latest",
        "gemini-flash-latest",
    ]


def test_invalid_json_falls_back_to_offline():
    bad = FakeResponse(200, {"candidates": [{"content": {"parts": [{"text": "not json"}]}}]})
    session = FakeSession([bad])
    settings = Settings(backend="gemini", gemini_api_key="k")
    result = Planner(settings, session=session).plan("play lofi on youtube")
    assert result.backend == "offline"
    assert result.actions[0].params["query"] == "lofi"
    assert "not valid JSON" in result.notice


def test_invalid_action_shape_falls_back_to_offline():
    bad_plan = {"message": "Hacking.", "actions": [{"action": "format_disk"}]}
    session = FakeSession([gemini_response(bad_plan)])
    settings = Settings(backend="gemini", gemini_api_key="k")
    result = Planner(settings, session=session).plan("open firefox")
    assert result.backend == "offline"
    assert result.actions[0].kind == "open_app"
    assert "unusable plan" in result.notice


def test_timeout_falls_back_to_offline():
    session = FakeSession([requests.Timeout("slow")])
    settings = Settings(backend="gemini", gemini_api_key="k", timeout=5)
    result = Planner(settings, session=session).plan("open github.com")
    assert result.backend == "offline"
    assert result.actions[0].params["url"] == "https://github.com"
    assert "timed out" in result.notice


def test_network_error_falls_back_to_offline():
    session = FakeSession([requests.ConnectionError("offline")])
    settings = Settings(backend="gemini", gemini_api_key="k")
    result = Planner(settings, session=session).plan("open firefox")
    assert result.backend == "offline"
    assert "network error" in result.notice


def test_gemini_failure_then_openrouter_success():
    plan = {"message": "Opening.", "actions": [{"action": "open_url", "url": "https://github.com"}]}
    overloaded = FakeResponse(503, {"error": {"message": "overloaded"}})
    session = FakeSession(
        [
            overloaded,
            overloaded,
            overloaded,
            overloaded,
            openrouter_response(plan),
        ]
    )
    settings = Settings(backend="auto", gemini_api_key="g", openrouter_api_key="o")
    result = Planner(settings, session=session).plan("open github.com")
    assert result.backend == "openrouter"
    assert "Gemini unavailable" in result.notice
    assert "used OpenRouter instead" in result.notice


def test_all_backends_fail_then_offline():
    boom = FakeResponse(500, {"error": {"message": "boom"}})
    session = FakeSession(
        [
            boom,
            boom,
            boom,
            boom,
            FakeResponse(401, {"error": {"message": "bad key"}}),
        ]
    )
    settings = Settings(backend="auto", gemini_api_key="g", openrouter_api_key="o")
    result = Planner(settings, session=session).plan("open firefox")
    assert result.backend == "offline"
    assert result.actions[0].params["app"] == "firefox"
    assert "Gemini unavailable" in result.notice
    assert "OpenRouter unavailable" in result.notice


def test_chit_chat_uses_llm_message_without_actions():
    plan = {"message": "Hello! I'm Jarvis, try asking me to open an app.", "actions": []}
    session = FakeSession([gemini_response(plan)])
    settings = Settings(backend="gemini", gemini_api_key="k")
    result = Planner(settings, session=session).plan("who are you?")
    assert result.backend == "gemini"
    assert result.actions == []
    assert result.message.startswith("Hello!")


def test_empty_llm_actions_are_enriched_by_offline_parser():
    plan = {"message": "Sure, opening Firefox.", "actions": []}
    session = FakeSession([gemini_response(plan)])
    settings = Settings(backend="gemini", gemini_api_key="k")
    result = Planner(settings, session=session).plan("open firefox")
    assert result.backend == "gemini"
    assert result.message == "Sure, opening Firefox."
    assert result.actions[0].kind == "open_app"


def test_forced_backend_without_key_uses_offline_and_explains():
    session = FakeSession([])
    settings = Settings(backend="gemini", gemini_api_key="")
    result = Planner(settings, session=session).plan("open firefox")
    assert result.backend == "offline"
    assert result.actions[0].params["app"] == "firefox"
    assert result.notice == "GEMINI_API_KEY is not set — using the offline parser"
    assert session.calls == []


def test_no_keys_offline_has_no_notice():
    session = FakeSession([])
    result = Planner(Settings(backend="auto"), session=session).plan("open firefox")
    assert result.backend == "offline"
    assert result.notice == ""
    assert session.calls == []


def test_unknown_prompt_without_llm_returns_help_message():
    session = FakeSession([])
    result = Planner(Settings(backend="auto"), session=session).plan("tell me a joke")
    assert result.backend == "offline"
    assert result.actions == []
    assert "couldn't map that" in result.message
    assert "GEMINI_API_KEY" in result.message


def test_unknown_prompt_after_llm_failure_mentions_failure():
    down = FakeResponse(503, {"error": {"message": "down"}})
    session = FakeSession([down, down, down, down])
    settings = Settings(backend="gemini", gemini_api_key="k")
    result = Planner(settings, session=session).plan("tell me a joke")
    assert result.actions == []
    assert "Gemini unavailable" in result.notice


def test_http_error_redacts_api_key():
    response = FakeResponse(401, {"error": {"message": "API key sk-secret-123 was rejected"}})
    session = FakeSession([response])
    settings = Settings(backend="gemini", gemini_api_key="sk-secret-123")
    result = Planner(settings, session=session).plan("open firefox")
    assert "sk-secret-123" not in result.notice
    assert "invalid API key or access denied" in result.notice


@pytest.mark.parametrize(
    ("status", "fragment"),
    [
        (404, "model not found"),
        (402, "credit or billing limit"),
        (500, "service temporarily unavailable"),
        (418, "HTTP 418"),
    ],
)
def test_http_error_messages(status, fragment):
    response = FakeResponse(status, {"error": {"message": "detail"}})
    message = Planner._http_error(response, "key")
    assert fragment in message


@pytest.mark.parametrize(
    "text",
    [
        '{"message":"hi","actions":[]}',
        '```json\n{"message":"hi","actions":[]}\n```',
        'Here is the plan:\n{"message":"hi","actions":[]}\nHope that helps!',
        'prefix ```\n{"message":"hi","actions":[]}\n``` suffix',
    ],
)
def test_extract_json_handles_wrappers(text):
    assert extract_json(text)["message"] == "hi"


def test_extract_json_array():
    assert extract_json('noise [{"action":"open_app","app":"code"}] trailing') == [
        {"action": "open_app", "app": "code"}
    ]


@pytest.mark.parametrize("text", ["", "   ", "no json here", "{broken"])
def test_extract_json_rejects_non_json(text):
    with pytest.raises(BackendError):
        extract_json(text)


def test_parse_plan_payload_variants():
    message, actions = parse_plan_payload(
        {"message": "Opening.", "actions": [{"action": "open_app", "app": "code"}]}
    )
    assert message == "Opening." and actions[0].kind == "open_app"

    message, actions = parse_plan_payload([{"action": "open_url", "url": "example.com"}])
    assert message == "" and actions[0].params["url"] == "https://example.com"

    message, actions = parse_plan_payload({"action": "open_app", "app": "code"})
    assert message == "" and len(actions) == 1

    message, actions = parse_plan_payload({"message": "Just chatting.", "actions": []})
    assert message == "Just chatting." and actions == []


def test_parse_plan_payload_rejects_bad_shapes():
    with pytest.raises(ActionValidationError):
        parse_plan_payload("string")
    with pytest.raises(ActionValidationError):
        parse_plan_payload({"actions": "nope"})
    with pytest.raises(ActionValidationError):
        parse_plan_payload({"actions": []})
    with pytest.raises(ActionValidationError):
        parse_plan_payload({"actions": [{"action": "open_app", "app": "x"}] * 7})


def test_plan_needs_confirmation_only_for_risky_commands():
    session = FakeSession(
        [
            gemini_response(
                {
                    "message": "Installing.",
                    "actions": [
                        {"action": "open_app", "app": "firefox"},
                        {"action": "run_command", "command": "sudo apt-get install -y htop"},
                    ],
                }
            )
        ]
    )
    settings = Settings(backend="gemini", gemini_api_key="k")
    result = Planner(settings, session=session).plan("open firefox and install htop")
    assert result.needs_confirmation is True

    session = FakeSession(
        [
            gemini_response(
                {
                    "message": "Running.",
                    "actions": [{"action": "run_command", "command": "echo hello"}],
                }
            )
        ]
    )
    result = Planner(settings, session=session).plan("run echo hello")
    assert result.needs_confirmation is False
