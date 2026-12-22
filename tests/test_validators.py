import pytest

from medasst import validators


def note(**plan_or_assessment):
    return {"subjective": {"alergi": plan_or_assessment.get("alergi", [])},
            "assessment": {"diagnosis": plan_or_assessment.get("diagnosis", [])},
            "plan": {"resep": plan_or_assessment.get("resep", [])}}


def rx(**kw):
    return {"nama_obat": "Paracetamol", "kekuatan": "500 mg", "frekuensi": "3x sehari", **kw}


def kinds(soap, triase=None):
    return [(c["jenis"], c["tingkat"]) for c in validators.check(soap, triase)]


def test_resep_lengkap_tanpa_temuan():
    assert kinds(note(resep=[rx()])) == []


def test_kekuatan_dan_frekuensi_kosong():
    assert kinds(note(resep=[rx(kekuatan=None, frekuensi=None)])) == [("dosis", "peringatan")] * 2


@pytest.mark.parametrize("sebutan", ["penisilin", "Penicillin", "ampisilin", "amoxicillin"])
def test_alergi_dari_triase_terhadap_obat_sekelas(sebutan):
    triase = {"alergi": [{"label": "Alergi obat", "nilai": sebutan}]}
    assert ("alergi", "bahaya") in kinds(note(resep=[rx(nama_obat="Amoxicillin")]), triase)
    assert kinds(note(resep=[rx()]), triase) == []


def test_alergi_disangkal_bukan_konflik():
    alergi = [{"label": "Alergi obat", "nilai": "Tidak ada"}]
    assert kinds(note(resep=[rx(nama_obat="Amoxicillin")], alergi=alergi)) == []


def test_icd10_dan_diagnosis_tidak_diucapkan():
    dx = {"nama": "X", "icd10_kode": "J2.9", "diucapkan_dokter": False}
    assert kinds(note(diagnosis=[dx])) == [("icd10", "bahaya"), ("diagnosis", "peringatan")]
    assert kinds(note(diagnosis=[{"nama": "Faringitis", "icd10_kode": "J02.9", "diucapkan_dokter": True}])) == []
