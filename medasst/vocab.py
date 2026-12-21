"""Kosakata medis campuran Indonesia / Inggris / Latin.

Dipakai dua cara:
1. Sebagai "keyterm" untuk STT (Deepgram nova-3), supaya istilah ini lebih sering ditangkap benar.
2. Sebagai petunjuk di prompt Claude, supaya ejaan salah dari STT bisa dikenali
   (mis. "parasetamol" / "paracetamol", "amoksisilin" / "amoxicillin").

Tambahkan istilah yang sering dipakai di klinik Anda di file vocab_custom.txt (satu istilah per baris).
"""
from pathlib import Path

# Istilah yang paling bernilai dijadikan keyterm STT (Deepgram menyarankan daftar pendek).
KEYTERMS = [
    "paracetamol", "amoxicillin", "cefadroxil", "ciprofloxacin", "metformin", "amlodipine",
    "captopril", "omeprazole", "lansoprazole", "ranitidine", "ibuprofen", "asam mefenamat",
    "cetirizine", "loratadine", "salbutamol", "ambroxol", "dexamethasone", "methylprednisolone",
    "glibenclamide", "simvastatin", "atorvastatin", "furosemide", "antasida", "domperidone",
    "ondansetron", "oralit", "zinc", "ISPA", "dispepsia", "gastritis", "hipertensi",
    "diabetes melitus", "febris", "cephalgia", "vertigo", "dyspnea", "faringitis",
    "tonsilofaringitis", "GERD", "demam berdarah", "tifoid", "saturasi", "sistolik", "diastolik",
]

# Daftar lebih panjang untuk prompt Claude (tidak ada batas ketat).
PROMPT_TERMS = KEYTERMS + [
    "anamnesis", "keluhan utama", "RPS", "RPD", "RPK", "auskultasi", "palpasi", "perkusi",
    "vesikuler", "ronki", "wheezing", "murmur", "nyeri tekan epigastrium", "Murphy sign",
    "konjungtiva anemis", "sklera ikterik", "turgor", "CRT", "GCS", "compos mentis",
    "nausea", "vomitus", "diare", "konstipasi", "melena", "hematemesis", "disuria", "poliuria",
    "polidipsia", "edema", "pruritus", "rhinorrhea", "batuk berdahak", "batuk kering",
    "darah lengkap", "DL", "hemoglobin", "leukosit", "trombosit", "hematokrit", "GDS", "GDP",
    "HbA1c", "kolesterol", "asam urat", "SGOT", "SGPT", "ureum", "kreatinin", "urinalisis",
    "NS1", "Widal", "rontgen thorax", "EKG", "USG abdomen",
    # singkatan resep (Latin)
    "s.d.d. / sdd (sekali sehari)", "b.d.d. / bdd (2x sehari)", "t.d.d. / tdd (3x sehari)",
    "q.d.d. / qdd (4x sehari)", "p.r.n. (bila perlu)", "a.c. (sebelum makan)",
    "p.c. (sesudah makan)", "h.s. (sebelum tidur)", "p.o. (per oral)",
]


def load_custom() -> list[str]:
    path = Path(__file__).resolve().parent.parent / "vocab_custom.txt"
    if not path.exists():
        return []
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith("#")]


def keyterms() -> list[str]:
    return (load_custom() + KEYTERMS)[:80]


def prompt_terms() -> str:
    return ", ".join(load_custom() + PROMPT_TERMS)
