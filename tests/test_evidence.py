import pytest

from medasst import evidence, stt

SEGS = stt.parse_text_transcript("[00:05] S1: Demam tiga hari, Dok.\n[00:09] S0: Parasetamol 1,5 tablet.")


def item(**kw):
    return {"label": "X", "nilai": "x", "bukti": "", "source_type": "TRANSCRIPT_SEGMENT", "source_id": "seg-1",
            "perlu_konfirmasi": False, **kw}


def check(it, triase=None):
    note = {"plan": {"tindakan": [it]}}
    evidence.attach(note, SEGS, triase)
    return it, evidence.findings(note)


def test_kutipan_cocok_mendapat_waktu_dari_segmen():
    it, found = check(item(bukti="demam TIGA hari dok"))
    assert (it["bukti_valid"], it["start_ms"], it["waktu"], found) == (True, 5000, "00:05", [])


def test_id_segmen_yang_keliru_diperbaiki():
    it, _ = check(item(bukti="Parasetamol 1,5 tablet", source_id="seg-9"))
    assert (it["source_id"], it["waktu"]) == ("seg-2", "00:09")


@pytest.mark.parametrize("quote", ["", "...", "demam lima hari", "Parasetamol 15 tablet", "mam tiga"])
def test_kutipan_karangan_menjadi_saf_001(quote):
    it, found = check(item(bukti=quote, waktu="00:05"))
    assert it["bukti_valid"] is False and it["waktu"] == ""
    assert (found[0]["kode"], found[0]["memblokir"], found[0]["lokasi"]) == ("SAF-001", True, "plan.tindakan[0]")


@pytest.mark.parametrize("nilai, triase, valid", [
    ("92 x/menit", {"nadi": {"nilai": "92 x/menit"}}, True),
    ("95 x/menit", {"nadi": {"nilai": "92 x/menit"}}, False),
    ("92 x/menit", {"nadi": None}, False),
    ("92 x/menit", None, False),
])
def test_bukti_dari_triase(nilai, triase, valid):
    it, _ = check(item(nilai=nilai, source_type="TRIAGE", source_id="nadi"), triase)
    assert it["bukti_valid"] is valid


def test_isian_manual_tidak_butuh_kutipan():
    it, found = check(item(source_type="MANUAL"))
    assert it["bukti_valid"] is None and found == []
