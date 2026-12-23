"""OpenAI istemcisi. Gerçek API'ye istek atılmaz; HTTP katmanı sahte sunucuyla değiştirilir."""

import json

import httpx
import openai
import pytest
from pydantic import BaseModel

from app.analysis.analyzer import MessageAnalysis
from app.core.config import get_settings
from app.llm import factory
from app.llm.base import LLMError, LLMMessage
from app.llm.openai_client import OpenAIClient, strict_schema
from app.safety.risk.classifier import RiskAssessment

USER = [LLMMessage("user", "çok özel bir sır")]


class Mood(BaseModel):
    emotion: str
    intensity: int


def body(text="Yanıt", status="completed", reason=None, content=None):
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": "gpt-test",
        "status": status,
        "incomplete_details": {"reason": reason} if reason else None,
        "output": [
            {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "status": status,
                "content": content or [{"type": "output_text", "text": text, "annotations": []}],
            }
        ],
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
    }


def client_with(payload=None, status_code=200, error=None, **kwargs):
    """Gerçek SDK + sahte ağ. Gönderilen istek gövdeleri `sent` listesine yazılır."""
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        if error:
            raise error
        return httpx.Response(status_code, json=payload if payload is not None else body())

    client = OpenAIClient(api_key="test-anahtari", model="gpt-test", **kwargs)
    client._client = openai.OpenAI(
        api_key="test-anahtari",
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    return client, sent


def test_missing_key_fails_on_call_not_on_startup():
    client = OpenAIClient(api_key="", model="gpt-test")

    with pytest.raises(LLMError, match="LLM_API_KEY"):
        client.generate("S", USER)


def test_sends_system_prompt_roles_and_does_not_store():
    client, sent = client_with(body("  Bunu biraz açar mısın?  "))

    result = client.generate(
        "SİSTEM", [LLMMessage("user", "Merhaba"), LLMMessage("assistant", "Selam")]
    )

    assert result.text == "Bunu biraz açar mısın?"
    assert result.model == "gpt-test"
    assert sent[0]["instructions"] == "SİSTEM"
    assert [m["role"] for m in sent[0]["input"]] == ["user", "assistant"]
    assert sent[0]["store"] is False


def test_temperature_is_sent_only_when_reasoning_is_off():
    client, sent = client_with()
    client.generate("S", USER)
    assert sent[0]["reasoning"] == {"effort": "low"}
    assert "temperature" not in sent[0]

    client, sent = client_with(reasoning_effort="none", temperature=0.7)
    client.generate("S", USER)
    assert sent[0]["temperature"] == 0.7

    client, sent = client_with(reasoning_effort=None)
    client.generate("S", USER)
    assert "reasoning" not in sent[0]


def test_structured_output_is_requested_as_strict_schema_and_validated():
    client, sent = client_with(body('{"emotion": "kaygı", "intensity": 3}'))

    assert client.generate_structured("S", USER, Mood) == Mood(emotion="kaygı", intensity=3)
    output_format = sent[0]["text"]["format"]
    assert output_format["type"] == "json_schema"
    assert output_format["strict"] is True


@pytest.mark.parametrize(
    "payload",
    [
        body('{"emotion": 5}'),
        body('{"emotion": "ka', status="incomplete", reason="max_output_tokens"),
        body(content=[{"type": "refusal", "refusal": "Yardımcı olamam."}]),
    ],
)
def test_unusable_structured_output_is_an_error(payload):
    client, _ = client_with(payload)

    with pytest.raises(LLMError):
        client.generate_structured("S", USER, Mood)


def test_truncated_reply_is_trimmed_to_last_full_sentence():
    client, _ = client_with(
        body("Çok yorucu olmalı. Bu seni", status="incomplete", reason="max_output_tokens")
    )
    assert client.generate("S", USER).text == "Çok yorucu olmalı."

    client, _ = client_with(body("Bu seni", status="incomplete", reason="max_output_tokens"))
    with pytest.raises(LLMError, match="kesildi"):
        client.generate("S", USER)


@pytest.mark.parametrize(
    "payload",
    [
        body(""),
        body("Yarım. ", status="incomplete", reason="content_filter"),
        body("x", status="failed"),
    ],
)
def test_empty_or_unfinished_reply_is_an_error(payload):
    client, _ = client_with(payload)

    with pytest.raises(LLMError):
        client.generate("S", USER)


@pytest.mark.parametrize(
    ("status_code", "code", "expected"),
    [
        (401, "invalid_api_key", "anahtarı geçersiz"),
        (404, "model_not_found", "LLM_MODEL"),
        (429, "insufficient_quota", "kredi"),
        (429, "rate_limit_exceeded", "rate_limit_exceeded"),
        (500, None, "HTTP 500"),
    ],
)
def test_api_errors_are_explained_without_leaking_text_or_key(status_code, code, expected):
    error = {"error": {"message": "çok özel bir sır sk-abc", "code": code, "type": "x"}}
    client, _ = client_with(error, status_code=status_code)

    with pytest.raises(LLMError) as exc_info:
        client.generate("S", USER)

    message = str(exc_info.value)
    assert f"HTTP {status_code}" in message
    assert expected in message
    assert "sır" not in message and "sk-abc" not in message


def test_network_error_becomes_llm_error():
    client, _ = client_with(error=httpx.ConnectTimeout("süre doldu"))

    with pytest.raises(LLMError, match="ulaşılamadı"):
        client.generate("S", USER)


def walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


@pytest.mark.parametrize("schema", [RiskAssessment, MessageAnalysis])
def test_project_schemas_become_strict(schema):
    strict = strict_schema(schema)

    assert set(strict["required"]) == set(schema.model_fields)
    for node in walk(strict):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
        assert "default" not in node
        assert "maxLength" not in node
        if "$ref" in node:
            assert list(node) == ["$ref"]
    # Şemadan çıkarılan uzunluk sınırı modele yine söylenir; aşılırsa yanıt reddedilir.
    assert "300 karakter" in json.dumps(strict, ensure_ascii=False)


def test_field_named_title_is_kept():
    class Note(BaseModel):
        title: str

    assert "title" in strict_schema(Note)["properties"]


def test_factory_builds_openai_from_settings(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_API_KEY", "anahtar")
    monkeypatch.setenv("LLM_MODEL", "gpt-x")
    get_settings.cache_clear()
    factory.get_llm_client.cache_clear()
    try:
        client = factory.get_llm_client()
    finally:
        get_settings.cache_clear()
        factory.get_llm_client.cache_clear()

    assert isinstance(client, OpenAIClient)
    assert client.model == "gpt-x"
