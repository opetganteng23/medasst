"""De-identifikasi sebelum teks dikirim ke API Claude.

Prinsip: identitas pasien diganti token ([PASIEN], [NIK], ...), lalu dikembalikan
lagi secara lokal setelah hasil diterima. Ini lapisan perlindungan dasar, BUKAN jaminan:
nama yang tidak umum dan diucapkan tanpa sapaan atau perkenalan masih bisa lolos. Selalu tinjau
teks yang dikirim (ditampilkan di UI) dan gunakan akun API dengan zero data retention.

Angka klinis (tensi, dosis, tanggal mulai gejala) sengaja tidak disentuh. Karena itu angka hanya
disamarkan bila bentuknya khas identitas, ada kata petunjuknya, atau cocok dengan formulir pasien.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import vocab
from .deid_names import NAMES

# ---------- Angka ----------
_DIGIT_WORDS = {"0": ("nol", "kosong"), "1": ("satu",), "2": ("dua",), "3": ("tiga",), "4": ("empat",),
                "5": ("lima",), "6": ("enam",), "7": ("tujuh",), "8": ("delapan",), "9": ("sembilan",)}
_WORD = "(?:" + "|".join(w for ws in _DIGIT_WORDS.values() for w in ws) + ")"
_SEP = r"[\s.,-]{0,3}"
_ID_CUE = (r"\b(?:NIK|KTP|nomor induk(?: kependudukan)?|BPJS|rekam medis|RM"
           r"|(?:no\.?|nomor) (?:hp|telepon|telpon|wa|whatsapp|rm|peserta))\b")

# ---------- Tanggal ----------
_MONTHS = ("januari", "februari", "maret", "april", "mei", "juni", "juli", "agustus", "september", "oktober",
           "november", "desember")
_MONTH = "(?:" + "|".join(m if len(m) <= 4 else f"{m[:3]}(?:{m[3:]})?" for m in _MONTHS) + ")"
_NUM_WORD = r"(?:se(?:puluh|belas|ratus|ribu)|" + _WORD[3:-1] + r"|belas|puluh|ratus|ribu)"
_SPOKEN_NUM = rf"{_NUM_WORD}(?:\s+{_NUM_WORD})*"
_DATE = (rf"(?:(?:\d{{1,2}}|{_SPOKEN_NUM})\s+{_MONTH}\b(?:\s+(?:tahun\s+)?(?:\d{{2,4}}\b|{_SPOKEN_NUM}))?"
         r"|\d{1,2}\s*[/-]\s*\d{1,2}\s*[/-]\s*\d{2,4}\b|\d{4}-\d{2}-\d{2}\b"
         rf"|tahun\s+(?:(?:19|20)\d{{2}}\b|(?:seribu|dua ribu)(?:\s+{_NUM_WORD})*))")

PATTERNS: list[tuple[str, re.Pattern]] = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("ALAMAT", re.compile(
        r"\b(?:(?:Jl\.?|Jln\.?|Gg\.?)\s+[A-Z0-9]|(?:Jalan|Gang|Perum(?:ahan)?|Kompleks?)\s+[A-Z])[\w.'-]*"
        r"(?:\s+(?:No\.?\s*)?[A-Z0-9][\w.'/-]*){0,5}(?:,?\s*RT\s*\d+\s*/\s*RW\s*\d+)?")),
    ("ALAMAT", re.compile(r"\bRT\s*\d{1,3}\s*/?\s*RW\s*\d{1,3}\b", re.I)),
    # Kelompok minimal 4 digit, supaya deretan tanda vital ("120 80 92 ...") tidak terbaca sebagai NIK.
    ("NIK", re.compile(r"(?<!\d)(?:\d{16}|(?=(?:\d[ .-]?){16}(?!\d))\d{4,}(?:[ .-]\d{4,}){1,3})(?!\d)")),
    ("TELEPON", re.compile(r"(?:\+62|\b62|\b0)[\s-]?8\d{1,3}[\s-]?\d{3,4}[\s-]?\d{3,5}\b")),
    ("BPJS", re.compile(r"\b000\d{10}\b")),
    ("NO_RM", re.compile(r"\b(?:RM|No\.?\s*RM|rekam medis)[\s:.#-]*\d[\d.-]{3,}\b", re.I)),
    # Delapan kata digit atau lebih berturut-turut hanya masuk akal sebagai nomor identitas.
    ("NOMOR", re.compile(rf"\b{_WORD}(?:{_SEP}\b{_WORD}\b){{7,}}", re.I)),
]
# Setelah kata petunjuk, deret angka yang lebih pendek pun disamarkan.
_CUED_NUMBER = re.compile(rf"({_ID_CUE}\D{{0,25}}?)((?:\d|\b{_WORD}\b)(?:{_SEP}(?:\d|\b{_WORD}\b)){{4,}})", re.I)
_CUED_BIRTH = re.compile(rf"(\b(?:lahir\w*|kelahiran)\b(?:\W+[^\W\d]+){{0,4}}?\W+)({_DATE})", re.I)

# ---------- Nama ----------
_NOT_NAME = {"dokter", "dok", "dokternya", "perawat", "suster", "sus", "bidan", "ada", "sudah", "saya", "ibu", "bapak",
             "pak", "bu", "anak", "ini", "itu", "umur", "usia", "tidak", "belum", "silakan", "coba", "bagaimana",
             "apa", "kalau", "dan", "yang", "sakit", "pasien", "siapa", "keluhan", "demam", "batuk", "nyeri",
             "nanti", "tolong", "terima", "boleh", "masih", "obat", "obatnya", "hamil", "rumah", "kandung"}
_NOT_NAME |= {w.lower() for t in vocab.PROMPT_TERMS for w in re.findall(r"[^\W\d]{3,}", t)}
_HONORIFIC = (r"(?:Pak|Bapak|Bu|Ibu|Mas|Mbak|Dik|Adik|Dek|Kak|Mbah|Kakek|Nenek|Kek|Nek"
              r"|Sdr\.?|Sdri\.?|Tn\.?|Ny\.?|Nn\.?|An\.?)")
_CAP = r"[A-Z][a-z]{2,}"
_AFTER_HONORIFIC = re.compile(rf"\b({_HONORIFIC})\s+({_CAP}(?:\s+{_CAP}){{0,2}})")
# Setelah sapaan huruf kecil atau "namanya", hanya nama dari daftar yang disamarkan: obat juga "namanya ...".
_AFTER_HONORIFIC_ANY_CASE = re.compile(r"\b(pak|bapak|bu|ibu|mas|mbak|dik|adik|dek|kak|mbah|dokter|dr\.?|namanya)\s+"
                                       r"([a-z]{2,}(?:\s+[a-z]{2,}){0,2})\b", re.I)
_PERSON = r"(?:saya|aku|pasien(?:nya)?|suami|istri|anak|ibu|bapak|ayah|kakak|adik|orang tua)"
_INTRODUCTION = re.compile(rf"\b((?:nama\s+(?:lengkap\s+)?{_PERSON}(?:\s+(?:saya|ini))?"
                           rf"|{_PERSON}(?:\s+(?:saya|kami|ini))?\s+(?:ber)?nama(?:nya)?)(?:\s+(?:adalah|itu))?\s+)"
                           r"([a-z]{2,}(?:\s+[a-z]{2,}){0,2})\b", re.I)
# "Dewi Kartikasari, lahir ..." atau "Dafa, umurnya ...": keterangan sesudahnya menandai nama.
_BEFORE_DETAIL = re.compile(rf"\b({_CAP}(?:\s+{_CAP}){{0,3}})(?=,?\s+(?:lahir|umur|usia|tinggal|alamat))")
_MID_SENTENCE_NAME = re.compile(rf"(?<=[a-z,] )({_CAP})((?:\s+{_CAP}){{0,2}})")


def _is_name(word: str) -> bool:
    return word.lower() in NAMES


def _spoken_digits(value: str) -> str:
    """Pola untuk nomor yang ditulis dengan pemisah apa pun atau dieja sebagai kata."""
    parts = [rf"(?:{d}|\b(?:{'|'.join(_DIGIT_WORDS[d])})\b)" for d in re.sub(r"\D", "", value)]
    return r"(?<!\d)" + _SEP.join(parts) + r"(?!\d)"


def _known_birth_date(value: str) -> str | None:
    m = re.fullmatch(r"\s*(\d{1,4})[\s/.-]+(\d{1,2}|[A-Za-z]+)[\s/.-]+(\d{1,4})\s*", value)
    if not m:
        return None
    day, month, year = m.group(1), m.group(2).lower(), m.group(3)
    if len(day) == 4:
        day, year = year, day
    n = int(month) if month.isdigit() else next((i for i, x in enumerate(_MONTHS, 1) if x[:3] == month[:3]), 0)
    if not 1 <= n <= 12 or len(year) != 4:
        return None
    name = _MONTHS[n - 1]
    return (rf"\b0?{int(day)}(?:\s*[/.-]\s*0?{n}\s*[/.-]\s*|\s+{name[:3]}(?:{name[3:]})?\s+)(?:{year}|{year[2:]})\b"
            rf"|\b{year}-0?{n}-0?{int(day)}\b")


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
            if orig.lower() == original.lower() and re.fullmatch(rf"\[{kind}(?:_\d+)?\]", tok):
                return tok
        n = self._counter.get(kind, 0) + 1
        self._counter[kind] = n
        tok = f"[{kind}]" if n == 1 else f"[{kind}_{n}]"
        self.mapping[tok] = original
        return tok

    def _known(self, text: str) -> str:
        """Nilai identitas yang diketahui dari formulir (paling andal)."""
        def get(key: str) -> str:
            return str(self.identity.get(key) or "").strip()

        rules: list[tuple[str, str]] = []
        for kind, key in (("NIK", "nik"), ("NO_RM", "no_rm"), ("TELEPON", "telepon")):
            value = get(key)
            digits = re.sub(r"\D", "", value)
            if len(digits) >= 5 and not re.search(r"[A-Za-z]", value):
                rules.append((kind, _spoken_digits(value)))
            elif len(value) >= 5:   # nomor yang sangat pendek bisa sama dengan angka klinis
                rules.append((kind, rf"(?<!\w){re.escape(value)}(?!\w)"))
        if len(get("alamat")) >= 5:
            rules.append(("ALAMAT", re.escape(get("alamat"))))
        if get("tgl_lahir"):
            rules.append(("TGL_LAHIR", _known_birth_date(get("tgl_lahir")) or re.escape(get("tgl_lahir"))))
        if len(get("nama")) >= 2:
            rules.append(("PASIEN", rf"\b{re.escape(get('nama'))}\b"))
            # Bagian nama, mis. nama panggilan "Budi" dari "Budi Santoso".
            rules += [("PASIEN", rf"\b{re.escape(p)}\b") for p in get("nama").split() if len(p) >= 3]
        for kind, pattern in rules:
            text = re.sub(pattern, lambda m, k=kind: self._token(k, m.group(0)), text, flags=re.I)
        return text

    def _names(self, text: str) -> str:
        def mask(words: list[str], keep: int) -> str:
            rest = " ".join(words[keep:])
            return self._token("NAMA", " ".join(words[:keep])) + (f" {rest}" if rest else "")

        def capitalised(m: re.Match) -> str:
            words = m.group(2).split()
            keep = next((i for i, w in enumerate(words) if w.lower() in _NOT_NAME), len(words))
            return f"{m.group(1)} {mask(words, keep)}" if keep else m.group(0)

        def listed(m: re.Match) -> str:
            words = m.group(2).split()
            keep = next((i for i, w in enumerate(words) if not _is_name(w)), len(words))
            return f"{m.group(1)} {mask(words, keep)}" if keep else m.group(0)

        def introduced(m: re.Match) -> str:
            # Setelah perkenalan, kata pertama hampir pasti nama walau tidak ada di daftar.
            words = m.group(2).split()
            if words[0].lower() in _NOT_NAME:
                return m.group(0)
            keep = 1
            while keep < len(words) and words[keep].lower() not in _NOT_NAME and (
                    _is_name(words[keep]) or (words[0][0].isupper() and words[keep][0].isupper())):
                keep += 1
            return m.group(1) + mask(words, keep)

        def mid_sentence(m: re.Match) -> str:
            if not _is_name(m.group(1)):
                return m.group(0)
            words = m.group(0).split()
            keep = next((i for i, w in enumerate(words) if w.lower() in _NOT_NAME), len(words))
            return mask(words, keep) if keep else m.group(0)

        def before_detail(m: re.Match) -> str:
            words = m.group(1).split()
            return m.group(0) if any(w.lower() in _NOT_NAME for w in words) else mask(words, len(words))

        text = _INTRODUCTION.sub(introduced, text)
        text = _BEFORE_DETAIL.sub(before_detail, text)
        text = _AFTER_HONORIFIC.sub(capitalised, text)
        text = _AFTER_HONORIFIC_ANY_CASE.sub(listed, text)
        return _MID_SENTENCE_NAME.sub(mid_sentence, text)

    def deidentify(self, text: str) -> str:
        if not text:
            return text
        out = self._known(text)
        out = _CUED_BIRTH.sub(lambda m: m.group(1) + self._token("TGL_LAHIR", m.group(2)), out)
        for kind, pat in PATTERNS:
            out = pat.sub(lambda m, k=kind: self._token(k, m.group(0)), out)
        out = _CUED_NUMBER.sub(lambda m: m.group(1) + self._token("NOMOR", m.group(2)), out)
        return self._names(out)

    def deidentify_segments(self, segments: list[dict]) -> list[dict]:
        return [{**s, "text": self.deidentify(s["text"])} for s in segments]

    def deidentify_values(self, obj):
        """Samarkan semua teks di dalam struktur JSON; nama kunci tidak diubah."""
        return self._walk(obj, self.deidentify)

    def reidentify(self, obj):
        """Kembalikan token ke nilai asli di dalam struktur JSON (dict/list/str)."""
        def restore(text: str) -> str:
            for tok in sorted(self.mapping, key=len, reverse=True):
                text = text.replace(tok, self.mapping[tok])
            return text
        return self._walk(obj, restore)

    def _walk(self, obj, fn):
        if isinstance(obj, str):
            return fn(obj)
        if isinstance(obj, list):
            return [self._walk(x, fn) for x in obj]
        if isinstance(obj, dict):
            return {k: self._walk(v, fn) for k, v in obj.items()}
        return obj
