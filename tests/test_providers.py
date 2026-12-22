import json
import logging
from types import SimpleNamespace

import httpx
import pytest
from pydantic import BaseModel

from medasst.providers.anthropic_llm import AnthropicLLM
from medasst.providers.base import ProviderError, STTOptions
from medasst.providers.deepgram_stt import DeepgramSTT
from medasst.providers.openai_stt import OpenAISTT


class Out(BaseModel):
    x: int


class FakeClaude:
    def __init__(self, stop="end_turn", text='{"x": 1}', model="claude-sonnet-5-5"):
        self.messages = self
        self.sent = None
        self.reply = SimpleNamespace(
            stop_reason=stop, model=model, content=[SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(input_tokens=1000, output_tokens=500, cache_read_input_tokens=2000,
                                  cache_creation_input_tokens=None))

    def create(self, **kw):
        self.sent = kw
        return self.reply


def ask(fake):
    return AnthropicLLM("k", client=fake).generate_structured(
        task="soap", model="claude-sonnet-5-5", prompt_version="v1", system="s", user="rahasia pasien",
        schema=Out, effort="low")


def test_claude_mencatat_model_token_dan_biaya(caplog):
    caplog.set_level(logging.INFO, "medasst.ai")
    fake = FakeClaude()
    out, call = ask(fake)
    assert out.x == 1
    assert (call.model_used, call.input_tokens, call.output_tokens, call.prompt_version) == (
        "claude-sonnet-5-5", 1000, 500, "v1")
    assert call.cost_usd == pytest.approx((1000 * 2 + 500 * 10 + 2000 * 0.1) / 1e6)
    assert "fallbacks" not in fake.sent and "betas" not in fake.sent
    assert "rahasia" not in caplog.text and json.loads(caplog.messages[0])["status"] == "ok"


def test_biaya_kosong_bila_tarif_model_tidak_dikenal():
    assert ask(FakeClaude(model="claude-lain"))[1].cost_usd is None


@pytest.mark.parametrize("stop, text, code", [
    ("refusal", "", "REFUSAL"),
    ("max_tokens", '{"x": 1}', "TRUNCATED"),
    ("schema_enforcement_failed", '{"x": 1}', "INVALID_OUTPUT"),
    ("end_turn", '{"x": "nyeri dada"}', "INVALID_OUTPUT"),
])
def test_hasil_tidak_utuh_ditolak_dan_tetap_dicatat(stop, text, code):
    with pytest.raises(ProviderError) as e:
        ask(FakeClaude(stop, text))
    assert e.value.code == e.value.call.status == code
    assert e.value.call.output_tokens == 500
    assert "nyeri" not in str(e.value) and e.value.__cause__ is None


def stt_with(cls, status, body):
    transport = httpx.MockTransport(lambda _: httpx.Response(status, json=body))
    return cls("k", transport).transcribe(b"a", "audio/webm", "a.webm", STTOptions(keyterms=["ISPA"]))


def test_deepgram():
    r = stt_with(DeepgramSTT, 200, {
        "metadata": {"duration": 60.0, "model_info": {"id": {"name": "general-nova-3"}}},
        "results": {"utterances": [{"speaker": 1, "transcript": "halo", "start": 1.25, "end": 2.0}]}})
    assert r.segments == [{"speaker": "S1", "text": "halo", "start_ms": 1250, "end_ms": 2000}]
    assert (r.call.model_used, r.call.audio_seconds, r.call.cost_usd) == ("general-nova-3", 60.0, 0.0081)


def test_openai():
    r = stt_with(OpenAISTT, 200, {
        "duration": 2.0, "segments": [{"speaker": "A", "text": "halo", "start": 0, "end": 1}]})
    assert r.segments == [{"speaker": "SA", "text": "halo", "start_ms": 0, "end_ms": 1000}]
    assert r.call.cost_usd is None


@pytest.mark.parametrize("cls", [DeepgramSTT, OpenAISTT])
@pytest.mark.parametrize("status, code", [
    (401, "AUTH"), (429, "RATE_LIMIT"), (500, "API_ERROR"), (200, "INVALID_OUTPUT")])
def test_galat_stt_tidak_membocorkan_balasan(cls, status, code):
    with pytest.raises(ProviderError) as e:
        stt_with(cls, status, {"err": "isi rahasia"})
    assert e.value.code == code and "rahasia" not in str(e.value)
