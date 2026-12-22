from medasst import stt


def test_parser_dengan_dan_tanpa_waktu():
    segs = stt.parse_text_transcript("[01:07] S1: Demam, Dok.\nlanjutan\nS0: Sejak kapan?\n\n")
    assert segs == [
        {"id": "seg-1", "speaker": "S1", "text": "Demam, Dok. lanjutan", "start_ms": 67000, "end_ms": 67000},
        {"id": "seg-2", "speaker": "S0", "text": "Sejak kapan?", "start_ms": None, "end_ms": None},
    ]


def test_teks_untuk_ai_tidak_menebak_peran():
    segs = stt.parse_text_transcript("[00:01] S0: a\nS1: b")
    assert stt.to_text(segs, {"S0": "dokter"}) == "[seg-1] [00:01] DOKTER (S0): a\n[seg-2] SPEAKER_UNKNOWN (S1): b"


def test_gabung_hanya_pembicara_sama_dengan_jeda_pendek():
    def seg(speaker, start, end):
        return {"speaker": speaker, "text": "x", "start_ms": start, "end_ms": end}
    merged = stt._merge([seg("S0", 0, 1000), seg("S0", 1500, 2000), seg("S0", 9000, 9500), seg("S1", 9600, 9900)])
    assert [(m["speaker"], m["text"], m["start_ms"], m["end_ms"]) for m in merged] == [
        ("S0", "x x", 0, 2000), ("S0", "x", 9000, 9500), ("S1", "x", 9600, 9900)]
