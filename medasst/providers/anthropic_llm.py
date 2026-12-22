"""Claude lewat SDK resmi Anthropic, dengan keluaran terstruktur."""
from __future__ import annotations

import anthropic
from pydantic import BaseModel, ValidationError

from .base import CallRecord, ProviderError, recorded
from .pricing import claude_cost

TIMEOUT_S = 180.0


class AnthropicLLM:
    name = "anthropic"

    def __init__(self, api_key: str, client: anthropic.Anthropic | None = None):
        self._key = api_key
        self._client = client

    def _get_client(self) -> anthropic.Anthropic:
        if self._client is None:
            if not self._key:
                raise ProviderError("NO_API_KEY", "ANTHROPIC_API_KEY belum diisi. Isi di file .env, "
                                                  "atau set DEMO_MODE=true untuk mencoba data contoh.")
            self._client = anthropic.Anthropic(api_key=self._key, timeout=TIMEOUT_S)
        return self._client

    def generate_structured(self, *, task: str, model: str, prompt_version: str, system: str, user: str,
                            schema: type[BaseModel], effort: str) -> tuple[BaseModel, CallRecord]:
        with recorded(CallRecord(task, self.name, model, prompt_version=prompt_version)) as call:
            client = self._get_client()
            try:
                # Sengaja tanpa `fallbacks`: model pengganti harus dievaluasi dulu (MTS 15.2).
                resp = client.messages.create(
                    model=model,
                    max_tokens=16000,
                    system=system,
                    cache_control={"type": "ephemeral"},  # prompt sistem panjang & stabil -> di-cache
                    output_config={"effort": effort, "format": {
                        "type": "json_schema", "schema": anthropic.transform_schema(schema)}},
                    messages=[{"role": "user", "content": user}],
                )
            except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
                raise ProviderError("AUTH", "ANTHROPIC_API_KEY ditolak.") from e
            except anthropic.RateLimitError as e:
                raise ProviderError("RATE_LIMIT", "Batas pemakaian API Claude tercapai, coba lagi sebentar.") from e
            except anthropic.APIStatusError as e:
                raise ProviderError("API_ERROR", f"API Claude mengembalikan galat {e.status_code}.") from e
            except anthropic.APITimeoutError as e:
                raise ProviderError("TIMEOUT", "API Claude terlalu lama menjawab, coba lagi.") from e
            except anthropic.APIConnectionError as e:
                raise ProviderError("CONNECTION", "Tidak bisa terhubung ke API Claude.") from e

            u = resp.usage
            call.model_used = resp.model
            call.input_tokens, call.output_tokens = u.input_tokens, u.output_tokens
            call.cache_read_tokens = u.cache_read_input_tokens or 0
            call.cache_write_tokens = u.cache_creation_input_tokens or 0
            call.cost_usd = claude_cost(resp.model, u.input_tokens, u.output_tokens,
                                        call.cache_read_tokens, call.cache_write_tokens)

            # Periksa stop_reason sebelum membaca isi: hasil sebagian tidak boleh dipakai.
            if resp.stop_reason == "refusal":
                raise ProviderError("REFUSAL", "Claude menolak memproses permintaan ini. "
                                               "Isi catatan secara manual atau periksa transkrip.")
            if resp.stop_reason == "max_tokens":
                raise ProviderError("TRUNCATED", "Keluaran Claude terpotong. Coba transkrip yang lebih pendek.")
            if resp.stop_reason != "end_turn":
                raise ProviderError("INVALID_OUTPUT", "Claude berhenti sebelum hasilnya lengkap. Coba lagi.")
            text = next((b.text for b in reversed(resp.content) if b.type == "text"), "")
            try:
                return schema.model_validate_json(text), call
            except ValidationError:
                # `from None`: pesan pydantic memuat potongan isi klinis.
                raise ProviderError("INVALID_OUTPUT", "Keluaran Claude tidak sesuai skema. Coba lagi.") from None
