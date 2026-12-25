"""LLM katmanı. Gerçek Gemini'ye istek atılmaz; SDK'nın çağrısı yerine sahte nesne konur."""

from types import SimpleNamespace

import pytest
from google.genai import errors
from pydantic import BaseModel

from app.core.config import get_settings
from app.llm import factory
from app.llm.base import LLMError, LLMMessage
from app.llm.fake import FakeLLM
from app.llm.gemini import GeminiClient
from app.llm.prompt_loader import load_prompt


class Capture:
    """client.models.generate_content yerine geçer; çağrıyı kaydeder."""

    def __init__(self, text="Yanıt", error=None, finish_reason="STOP"):
        self.text, self.error, self.kwargs = text, error, None
        self.finish_reason = finish_reason

    def generate_content(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        candidate = SimpleNamespace(finish_reason=self.finish_reason)
        return SimpleNamespace(text=self.text, candidates=[candidate])


def gemini_with(capture: Capture) -> GeminiClient:
    client = GeminiClient(api_key="test-anahtari", model="gemini-test")
    client._client = SimpleNamespace(models=capture)
    return client


class Mood(BaseModel):
    emotion: str
    intensity: int


def test_gemini_without_api_key_fails_on_call_not_on_startup():
    client = GeminiClient(api_key="", model="gemini-test")

    with pytest.raises(LLMError, match="LLM_API_KEY"):
        client.generate("S", [LLMMessage("user", "x")])


def test_gemini_sends_system_prompt_and_maps_roles():
    capture = Capture(text="  Bunu biraz açar mısın?  ")
    history = [LLMMessage("user", "Merhaba"), LLMMessage("assistant", "Selam")]

    result = gemini_with(capture).generate("SİSTEM", history)

    assert result.text == "Bunu biraz açar mısın?"
    assert result.model == "gemini-test"
    assert capture.kwargs["config"].system_instruction == "SİSTEM"
    assert [c.role for c in capture.kwargs["contents"]] == ["user", "model"]


def test_gemini_api_error_becomes_llm_error_without_user_text():
    capture = Capture(error=errors.APIError(429, {"error": {"message": "kota"}}))

    with pytest.raises(LLMError) as exc_info:
        gemini_with(capture).generate("S", [LLMMessage("user", "çok özel bir sır")])

    assert "429" in str(exc_info.value)
    assert "kota" in str(exc_info.value)
    assert "sır" not in str(exc_info.value)


def test_gemini_uses_low_thinking_by_default_and_can_disable_it():
    capture = Capture()
    gemini_with(capture).generate("S", [LLMMessage("user", "x")])
    assert capture.kwargs["config"].thinking_config.thinking_level.value == "LOW"

    client = GeminiClient(api_key="k", model="gemini-test", thinking_level=None)
    client._client = SimpleNamespace(models=capture)
    client.generate("S", [LLMMessage("user", "x")])
    assert capture.kwargs["config"].thinking_config is None


def test_gemini_network_error_becomes_llm_error():
    capture = Capture(error=TimeoutError())

    with pytest.raises(LLMError):
        gemini_with(capture).generate("S", [LLMMessage("user", "x")])


def test_gemini_empty_response_is_an_error():
    with pytest.raises(LLMError):
        gemini_with(Capture(text="")).generate("S", [LLMMessage("user", "x")])


def test_gemini_structured_output_is_validated():
    capture = Capture(text='{"emotion": "kaygı", "intensity": 3}')

    mood = gemini_with(capture).generate_structured("S", [LLMMessage("user", "x")], Mood)

    assert mood == Mood(emotion="kaygı", intensity=3)
    assert capture.kwargs["config"].response_mime_type == "application/json"


def test_gemini_structured_output_rejects_wrong_shape():
    with pytest.raises(LLMError):
        gemini_with(Capture(text='{"emotion": 5}')).generate_structured(
            "S", [LLMMessage("user", "x")], Mood
        )


def test_fake_llm_returns_queued_replies_and_records_calls():
    fake = FakeLLM(replies=["bir", "iki"])

    assert fake.generate("S", []).text == "bir"
    assert fake.generate("S", []).text == "iki"
    assert len(fake.calls) == 2


@pytest.fixture
def settings_env(monkeypatch):
    def apply(**env):
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        get_settings.cache_clear()
        factory.get_llm_client.cache_clear()

    yield apply
    get_settings.cache_clear()
    factory.get_llm_client.cache_clear()


def test_factory_builds_gemini_from_settings(settings_env):
    settings_env(LLM_PROVIDER="gemini", LLM_API_KEY="anahtar", LLM_MODEL="gemini-x")

    client = factory.get_llm_client()

    assert isinstance(client, GeminiClient)
    assert client.model == "gemini-x"


def test_factory_rejects_unknown_provider(settings_env):
    settings_env(LLM_PROVIDER="bilinmeyen")

    with pytest.raises(ValueError):
        factory.get_llm_client()


def test_system_prompt_states_boundaries():
    prompt = load_prompt("system_tr")

    for phrase in ("yapay zekâ", "Tanı koymazsın", "romantik", "Acil yardım", "karar vermezsin"):
        assert phrase in prompt


def test_reply_cut_at_token_limit_is_trimmed_to_last_full_sentence():
    capture = Capture(
        text="Sürekli ağlamak çok yorucu olmalı. Bu durum seni hem", finish_reason="MAX_TOKENS"
    )

    result = gemini_with(capture).generate("S", [LLMMessage("user", "x")])

    assert result.text == "Sürekli ağlamak çok yorucu olmalı."


def test_reply_cut_without_full_sentence_becomes_error():
    capture = Capture(text="Bu durum seni hem", finish_reason="FinishReason.MAX_TOKENS")

    with pytest.raises(LLMError, match="kesildi"):
        gemini_with(capture).generate("S", [LLMMessage("user", "x")])


def test_complete_reply_is_not_trimmed():
    capture = Capture(text="Bunu biraz açar mısın")

    assert gemini_with(capture).generate("S", [LLMMessage("user", "x")]).text == (
        "Bunu biraz açar mısın"
    )


def test_trim_keeps_question_mark_and_quotes():
    from app.llm.text_utils import trim_to_last_sentence

    assert trim_to_last_sentence('Ne dersin?" Sonra da') == 'Ne dersin?"'
