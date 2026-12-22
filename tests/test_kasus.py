"""Menjaga kasus uji di evals/kasus tetap konsisten. Tidak memanggil AI."""
import pytest

from evals.kasus import FOLDER, Kasus, muat, periksa
from evals.lembar_tinjauan import buat
from medasst.deid import Deidentifier
from medasst.evidence import _norm

KASUS = muat()


def test_jumlah_dan_id():
    assert len(KASUS) == 50
    assert [k.id for k in KASUS] == [p.stem for p in sorted(FOLDER.glob("*.toml"))]


def test_kasus_uji_akhir_terpisah_dari_sepuluh_pertama():
    assert all(k.bagian == "pengembangan" for k in KASUS[:10])
    assert 10 <= sum(k.bagian == "uji" for k in KASUS) <= 20


@pytest.mark.parametrize("kasus", KASUS, ids=lambda k: k.id)
def test_kunci_cocok_dengan_naskah(kasus: Kasus):
    assert periksa(kasus) == []


def test_pemeriksa_menemukan_kunci_yang_salah():
    rusak = KASUS[0].model_copy(deep=True)
    rusak.kunci.obat[0].bukti = "amoxicillin tiga kali sehari"
    rusak.kunci.diagnosis[0].bukti = "tenggorokan sakit kalau menelan"  # ucapan pasien
    rusak.kunci.identitas = ["Budi"]
    assert len(periksa(rusak)) == 3


def test_bukti_uji_tidak_bocor_ke_norm_kosong():
    assert all(_norm(b.bukti).strip() for k in KASUS for b in k.kunci.berbukti())


@pytest.mark.parametrize("kasus", KASUS, ids=lambda k: k.id)
def test_identitas_tersamar_dan_isi_klinis_utuh(kasus: Kasus):
    """Tanpa data formulir pasien, yaitu keadaan tersulit untuk penyamaran."""
    aman = [_norm(s["text"]) for s in Deidentifier().deidentify_segments(kasus.segmen())]
    for identitas in kasus.kunci.identitas:
        assert not any(_norm(identitas) in teks for teks in aman), identitas
    for b in kasus.kunci.berbukti():
        assert any(_norm(b.bukti) in teks for teks in aman), b.bukti


def test_lembar_tinjauan_memuat_semua_kunci():
    html = buat(KASUS[:10])
    assert html.count("<section>") == 10
    assert "TIDAK ADA: Alergi obat" in html
