from medasst import llm
from medasst.providers import CallRecord


class FakeLLM:
    def __init__(self, result):
        self.result, self.sent = result, None

    def generate_structured(self, **kw):
        self.sent = kw
        return kw["schema"].model_validate(self.result), CallRecord(kw["task"], "uji", kw["model"])


def test_usulan_peran_untuk_setiap_pembicara(monkeypatch):
    fake = FakeLLM({"peran": [{"speaker": "S0", "peran": "dokter", "alasan": ""},
                              {"speaker": "S9", "peran": "pasien", "alasan": ""}]})
    monkeypatch.setattr(llm, "get_llm", lambda: fake)
    assert llm.suggest_roles("x", ["S0", "S1"])[0] == {"S0": "dokter", "S1": "SPEAKER_UNKNOWN"}


def test_versi_prompt_berubah_bila_isinya_berubah():
    a = llm._prompt_version("soap", "satu", llm.SOAPNote)
    assert a.startswith("soap-id-v") and a != llm._prompt_version("soap", "dua", llm.SOAPNote)


def test_contoh_demo_sesuai_skema():
    llm.SOAPNote.model_validate(llm._demo("soap", "soap_demo.json")[0])
    llm.TriaseResult.model_validate(llm._demo("triase", "triase_demo.json")[0])
