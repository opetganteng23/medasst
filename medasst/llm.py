"""Panggilan ke Claude: ekstraksi triase, tebak peran pembicara, dan pembuatan SOAP."""
from __future__ import annotations

import json
from pathlib import Path

import anthropic
from pydantic import BaseModel

from . import vocab
from .config import settings
from .schemas import SOAPNote, TebakPeran, TriaseResult

SAMPLES = Path(__file__).resolve().parent.parent / "samples"

ATURAN_KESELAMATAN = """ATURAN WAJIB (keselamatan pasien):
1. Tulis HANYA apa yang benar-benar diucapkan di transkrip (atau tercantum di data triase). Jangan menambah,
   menyimpulkan, atau "melengkapi" informasi klinis.
2. Jangan pernah mengarang dosis, kekuatan obat, frekuensi, durasi, atau diagnosis. Jika obat disebut tanpa
   dosis/frekuensi, isi field itu dengan null dan set perlu_konfirmasi=true.
3. Bagian yang terdengar tidak jelas, ambigu, saling bertentangan, atau kemungkinan salah tangkap STT:
   tulis nilainya apa adanya lalu tambahkan "[perlu konfirmasi dokter]", set perlu_konfirmasi=true,
   dan catat juga di bagian_tidak_jelas.
4. Setiap isian wajib punya `bukti`: kutipan PERSIS (kata per kata) dari transkrip yang mendukungnya,
   dan `waktu`: tanda waktu [mm:ss] baris kutipan itu (kosong bila transkrip tidak punya waktu).
   Jika tidak ada kutipan yang mendukung, jangan buat isian itu.
5. Isian yang tidak dibahas: biarkan null / daftar kosong. Kosong lebih baik daripada menebak.
6. `nilai` boleh dirapikan ke bahasa medis baku (mis. "tenggorokan merah" -> "faring hiperemis",
   "amandel tidak bengkak" -> "tonsil tidak membesar") tanpa mengubah maknanya; `bukti` tetap kutipan asli.
   Istilah campuran Indonesia/Inggris/Latin dipahami apa adanya. Boleh memperbaiki ejaan yang jelas salah
   tangkap STT (mis. "para seta mol" -> "paracetamol") tetapi set perlu_konfirmasi=true.
7. Token seperti [PASIEN], [NIK], [NAMA] adalah identitas yang disamarkan. Biarkan apa adanya, jangan ditebak.
8. Tulis dalam Bahasa Indonesia klinis yang ringkas."""

KOSAKATA = ("Kosakata yang sering muncul (campuran Indonesia/Inggris/Latin, termasuk singkatan resep). "
            "Gunakan untuk mengenali ejaan yang salah tangkap:\n" + vocab.prompt_terms())

SYSTEM_TRIASE = f"""Anda adalah asisten pencatat triase untuk perawat di fasilitas kesehatan Indonesia.
Dari transkrip ucapan perawat (dan mungkin pasien), ekstrak tanda vital, keluhan utama, keluhan lain, alergi,
dan catatan perawat. Tanda vital: tulis angka dan satuannya seperti diucapkan (mis. "120/80 mmHg", "38,5 °C",
"SpO2 97%"). Angka yang tidak masuk akal secara fisiologis atau tidak jelas => perlu_konfirmasi=true.

{ATURAN_KESELAMATAN}

{KOSAKATA}"""

SYSTEM_PERAN = """Tentukan peran setiap label pembicara (S0, S1, ...) dalam transkrip konsultasi medis.
Dokter biasanya bertanya, memeriksa, menjelaskan diagnosis, dan meresepkan. Pasien menceritakan keluhan.
Pendamping (keluarga) berbicara tentang pasien sebagai orang ketiga. Jawab untuk setiap label yang muncul."""

SYSTEM_SOAP = f"""Anda adalah AI medical scribe untuk dokter di Indonesia. Tugas Anda menyusun DRAF catatan SOAP
dari transkrip konsultasi dokter-pasien (dan data triase perawat bila ada). Draf ini akan ditinjau, diedit,
dan disetujui dokter; Anda tidak membuat keputusan klinis.

Petunjuk per bagian:
- subjective: keluhan utama, riwayat penyakit sekarang (onset, durasi, karakter, faktor pemberat/peringan),
  riwayat dahulu, riwayat obat, alergi, riwayat keluarga/sosial — dari ucapan pasien/pendamping/dokter.
- objective: tanda vital (gabungkan data triase, beri bukti "" dan label sumber "(triase)" bila dari triase)
  dan temuan pemeriksaan fisik yang DIUCAPKAN dokter.
- assessment: diagnosis kerja/banding. diucapkan_dokter=true hanya bila dokter benar-benar menyebutnya.
  Jangan menambah diagnosis yang tidak disebut dokter. Berikan SARAN kode ICD-10 yang paling sesuai untuk
  diagnosis yang disebut (dokter akan memverifikasi); bila ragu antara beberapa kode, set perlu_konfirmasi=true.
- plan.resep: hanya obat yang disebut dokter untuk diresepkan. Field yang tidak diucapkan = null.
- plan.order_lab_penunjang: pemeriksaan lab/radiologi/penunjang yang diminta dokter.
- plan.tindakan, edukasi, tindak_lanjut (kontrol ulang, tanda bahaya untuk kembali).
- plan.rujukan: isi hanya bila dokter membahas rujukan (tujuan, alasan). Bila tidak dibahas: null.
- ringkasan_singkat: 1–2 kalimat ringkasan kunjungan.

{ATURAN_KESELAMATAN}

{KOSAKATA}"""


class LLMError(RuntimeError):
    pass


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=settings.anthropic_key or None)


def _parse(model: str, system: str, user: str, schema: type[BaseModel], effort: str, use_fallback: bool):
    kwargs = dict(
        model=model,
        max_tokens=16000,
        system=system,
        cache_control={"type": "ephemeral"},  # prompt sistem panjang & stabil -> di-cache
        output_config={"effort": effort},
        messages=[{"role": "user", "content": user}],
        output_format=schema,
    )
    try:
        if use_fallback:
            # Bila model utama menolak (refusal) karena filter keamanan, server otomatis mencoba model cadangan.
            resp = _client().beta.messages.parse(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
        else:
            resp = _client().messages.parse(**kwargs)
    except anthropic.AuthenticationError as e:
        raise LLMError("ANTHROPIC_API_KEY tidak valid.") from e
    except anthropic.RateLimitError as e:
        raise LLMError("Batas rate API Claude tercapai, coba lagi sebentar.") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"Claude API error {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise LLMError("Tidak bisa terhubung ke API Claude.") from e

    if resp.stop_reason == "refusal":
        raise LLMError("Claude menolak memproses permintaan ini (refusal). Periksa isi transkrip.")
    if resp.stop_reason == "max_tokens":
        raise LLMError("Keluaran terpotong (max_tokens). Coba transkrip yang lebih pendek.")
    if resp.parsed_output is None:
        raise LLMError("Keluaran Claude tidak sesuai skema.")
    return resp.parsed_output


def _demo(name: str) -> dict:
    return json.loads((SAMPLES / name).read_text(encoding="utf-8"))


def extract_triase(transcript: str) -> dict:
    if settings.demo_llm:
        return _demo("triase_demo.json")
    user = f"Transkrip triase:\n<transkrip>\n{transcript}\n</transkrip>"
    return _parse(settings.model_fast, SYSTEM_TRIASE, user, TriaseResult, "low", False).model_dump()


def guess_roles(transcript: str, speakers: list[str]) -> dict[str, str]:
    if settings.demo_llm or len(speakers) <= 1:
        return {s: ("dokter" if i == 0 else "pasien") for i, s in enumerate(speakers)}
    # Cukup beberapa ribu karakter awal untuk menebak peran.
    user = f"Label pembicara: {', '.join(speakers)}\n<transkrip>\n{transcript[:6000]}\n</transkrip>"
    res: TebakPeran = _parse(settings.model_fast, SYSTEM_PERAN, user, TebakPeran, "low", False)
    return {p.speaker: p.peran for p in res.peran if p.speaker in speakers}


def generate_soap(transcript: str, triase: dict | None) -> dict:
    if settings.demo_llm:
        return _demo("soap_demo.json")
    parts = []
    if triase:
        parts.append("Data triase perawat (sudah dikonfirmasi perawat):\n<triase>\n"
                     + json.dumps(triase, ensure_ascii=False, indent=1) + "\n</triase>")
    parts.append(f"Transkrip konsultasi (label = peran pembicara):\n<transkrip>\n{transcript}\n</transkrip>")
    use_fb = settings.model_main.startswith(("claude-sonnet-5-5", "claude-opus-5", "claude-fable"))
    return _parse(settings.model_main, SYSTEM_SOAP, "\n\n".join(parts), SOAPNote, "medium", use_fb).model_dump()
