import pytest

from medasst.deid import Deidentifier

IDENTITY = {"nama": "Siti Rahayu", "nik": "3271011203800001", "no_rm": "00123456", "telepon": "081234567890",
            "tgl_lahir": "12-03-1980", "alamat": "Jl. Melati No. 5"}


def deid(text, identity=None):
    return Deidentifier(identity=identity or {}).deidentify(text)


@pytest.mark.parametrize("text, leak", [
    ("nama saya siti rahayu", "siti"),
    ("Bu Siti, silakan", "Siti"),
    ("NIK 3271011203800001", "3271"),
    ("nik 3271 0112 0380 0001", "3271"),
    ("tiga dua tujuh satu nol satu satu dua nol tiga delapan nol nol nol nol satu", "tujuh"),
    ("nomor RM 00-12-34-56", "34"),
    ("rm nol nol satu dua tiga empat lima enam", "empat"),
    ("telepon 0812-3456-7890", "3456"),
    ("lahir 12 Maret 1980", "Maret"),
    ("tanggal 12/03/1980", "1980"),
    ("rumah di jl. melati no. 5", "melati"),
])
def test_identitas_dari_formulir(text, leak):
    assert leak not in deid(text, IDENTITY)


@pytest.mark.parametrize("text, leak", [
    ("saya dibawa pak joko", "joko"),
    ("Pak Joko Prasetyo datang", "Joko"),
    ("suami saya namanya Joko Prasetyo", "Joko"),
    ("suami saya namanya joko prasetyo", "prasetyo"),
    ("nama saya Xaverine, Dok", "Xaverine"),
    ("saya Wati, Dok", "Wati"),
    ("dirujuk dokter Anton", "Anton"),
    ("NIK saya tiga dua tujuh satu nol satu satu dua tiga empat", "tujuh"),
    ("NIK 32 71 01 12 34 56 00 01", "71"),
    ("3271 0112 3456 0001", "3271"),
    ("lahirnya tanggal 12 Maret 1980", "Maret"),
    ("lahir di Bandung 5 mei 1991", "1991"),
    ("tanggal lahir dua belas maret seribu sembilan ratus delapan puluh", "maret"),
    ("kelahiran tahun 1980", "1980"),
    ("hubungi budi@contoh.id", "contoh"),
])
def test_identitas_yang_tidak_ada_di_formulir(text, leak):
    assert leak not in deid(text)


@pytest.mark.parametrize("text", [
    "Tensi 120 per 80, nadi 92, suhu 38,4, napas 20, saturasi 98 persen.",
    "120 80 92 38 4 20 98 56 158",
    "tensinya seratus dua puluh per delapan puluh",
    "tensi satu dua nol per delapan nol nadi sembilan dua",
    "parasetamol 500, tiga kali sehari kalau demam",
    "amoxicillin 500 mg tiga kali satu selama lima hari",
    "demam sejak 12 Maret",
    "Jalan 5 menit sudah sesak, nyeri kalau jalan jauh",
    "ibu hamil 32 minggu, bu ada keluhan lain?",
    "Bu Dokter, saya sudah minum obat",
    "obat warung namanya paramex",
    "nama obat saya amlodipine 10 mg",
    "anaknya lahir 3 hari lalu berat 3200 gram",
    "GDS 210, HbA1c 8,2, kolesterol 240, asam urat 7,1",
    "Alergi Amoxicillin sejak kecil",
])
def test_isi_klinis_tidak_berubah(text):
    assert deid(text, {"nama": "Siti Rahayu", "no_rm": "120"}) == text


def test_keluhan_setelah_nama_tidak_ikut_tersamar():
    assert deid("nama saya joko demam sejak kemarin") == "nama saya [NAMA] demam sejak kemarin"


def test_kata_sifat_setelah_nama_tidak_ikut_tersamar():
    assert deid("hasil rontgen dr. Hasan bagus") == "hasil rontgen dr. [NAMA] bagus"


def test_bolak_balik_dan_token_stabil():
    d = Deidentifier(identity=IDENTITY)
    text = "Bu Siti Rahayu diantar Pak Joko, lalu Pak Joko pulang."
    safe = d.deidentify(text)
    assert safe == "Bu [PASIEN] diantar Pak [NAMA], lalu Pak [NAMA] pulang."
    assert d.reidentify({"x": [safe]}) == {"x": [text]}
    assert Deidentifier(identity=IDENTITY, mapping=dict(d.mapping)).deidentify(text) == safe


def test_struktur_json_tetap_utuh():
    d = Deidentifier(identity=IDENTITY)
    assert d.deidentify_values({"nama": ["Siti Rahayu", None, 5]}) == {"nama": ["[PASIEN]", None, 5]}


@pytest.mark.parametrize("teks, nama", [
    ("Dek Zafran batuk sejak kemarin", "Zafran"),
    ("Mbah Surip pusing", "Surip"),
    ("Empat bulan, Dok, namanya Kirana. Demam dari semalam", "Kirana"),
    ("Zubaidah Lestariningsih, lahir di Solo", "Zubaidah"),
    ("Anak saya, Dok, Zafran, umurnya empat tahun", "Zafran"),
])
def test_nama_setelah_sapaan_lain_dan_sebelum_keterangan(teks, nama):
    assert nama not in Deidentifier().deidentify(teks)


@pytest.mark.parametrize("teks", [
    "Demam, umurnya empat tahun", "Kak, sakitnya di mana", "Hipertensi sejak usia lima puluh"])
def test_kata_biasa_di_pola_nama_baru_tidak_tersamar(teks):
    assert Deidentifier().deidentify(teks) == teks
