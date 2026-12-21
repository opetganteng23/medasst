"""De-identifikasi sederhana sebelum teks dikirim ke API Claude.

Prinsip: identitas pasien diganti token ([PASIEN], [NIK], ...), lalu dikembalikan
lagi secara lokal setelah hasil diterima. Ini lapisan perlindungan dasar, BUKAN jaminan:
selalu tinjau teks yang dikirim (ditampilkan di UI) dan gunakan akun API dengan
zero data retention untuk penggunaan nyata.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

HONORIFIC = r"(?:Pak|Bapak|Bu|Ibu|Mas|Mbak|Dik|Adik|Sdr\.?|Sdri\.?|Tn\.?|Ny\.?|Nn\.?|An\.?)"

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("ALAMAT", re.compile(r"\b(?:Jl\.?|Jln\.?|Jalan|Gg\.?|Gang|Perum(?:ahan)?|Komplek|Kompleks)\s+[A-Z0-9][\w.'-]*"
                          r"(?:\s+(?:No\.?\s*)?[A-Z0-9][\w.'/-]*){0,5}(?:,?\s*RT\s*\d+\s*/\s*RW\s*\d+)?")),
    ("ALAMAT", re.compile(r"\bRT\s*\d{1,3}\s*/?\s*RW\s*\d{1,3}\b", re.I)),
    ("NIK", re.compile(r"\b\d{16}\b")),
    ("TELEPON", re.compile(r"(?:\+62|\b62|\b0)8\d{1,3}[\s-]?\d{3,4}[\s-]?\d{3,5}\b")),
    ("NO_RM", re.compile(r"\b(?:RM|No\.?\s*RM|rekam medis)[\s:.#-]*\d[\d.-]{3,}\b", re.I)),
    ("BPJS", re.compile(r"\b000\d{10}\b")),
]


@dataclass
class Deidentifier:
    identity: dict = field(default_factory=dict)
    mapping: dict[str, str] = field(default_factory=dict)  # token -> original
    _counter: dict[str, int] = field(default_factory=dict)

    def __post_init__(self):
        for tok in self.mapping:  # lanjutkan penomoran bila mapping dipulihkan
            kind = tok.strip("[]").rsplit("_", 1)
            k, n = (kind[0], int(kind[1])) if len(kind) == 2 and kind[1].isdigit() else (tok.strip("[]"), 1)
            self._counter[k] = max(self._counter.get(k, 0), n)

    def _token(self, kind: str, original: str) -> str:
        for tok, orig in self.mapping.items():
            if orig.lower() == original.lower() and tok.startswith(f"[{kind}"):
                return tok
        n = self._counter.get(kind, 0) + 1
        self._counter[kind] = n
        tok = f"[{kind}]" if n == 1 else f"[{kind}_{n}]"
        self.mapping[tok] = original
        return tok

    def deidentify(self, text: str) -> str:
        if not text:
            return text
        out = text
        # 1. Nilai identitas yang diketahui dari formulir (paling andal).
        known = [
            ("PASIEN", self.identity.get("nama")),
            ("NIK", self.identity.get("nik")),
            ("NO_RM", self.identity.get("no_rm")),
            ("TELEPON", self.identity.get("telepon")),
            ("ALAMAT", self.identity.get("alamat")),
            ("TGL_LAHIR", self.identity.get("tgl_lahir")),
        ]
        for kind, value in known:
            value = (value or "").strip()
            if len(value) >= 3:
                out = re.sub(re.escape(value), lambda m, k=kind: self._token(k, m.group(0)), out, flags=re.I)
        # Bagian nama (mis. nama panggilan "Budi" dari "Budi Santoso").
        for part in (self.identity.get("nama") or "").split():
            if len(part) >= 3:
                out = re.sub(rf"\b{re.escape(part)}\b", lambda m: self._token("PASIEN", m.group(0)), out, flags=re.I)
        # 2. Pola umum (NIK, telepon, email, no. RM).
        for kind, pat in PATTERNS:
            out = pat.sub(lambda m, k=kind: self._token(k, m.group(0)), out)
        # 3. Nama orang setelah sapaan ("Pak Joko", "Bu Sri").
        out = re.sub(
            rf"\b({HONORIFIC})\s+([A-Z][a-z]{{2,}}(?:\s+[A-Z][a-z]{{2,}})?)",
            lambda m: f"{m.group(1)} {self._token('NAMA', m.group(2))}", out)
        return out

    def reidentify(self, obj):
        """Kembalikan token ke nilai asli di dalam struktur JSON (dict/list/str)."""
        if isinstance(obj, str):
            for tok in sorted(self.mapping, key=len, reverse=True):
                obj = obj.replace(tok, self.mapping[tok])
            return obj
        if isinstance(obj, list):
            return [self.reidentify(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self.reidentify(v) for k, v in obj.items()}
        return obj
