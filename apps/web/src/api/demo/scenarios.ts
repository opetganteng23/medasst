import transcriptText from "../../../../../samples/konsultasi.txt?raw";
import triageText from "../../../../../samples/triase.txt?raw";
import soapSample from "../../../../../samples/soap_demo.json";
import type { Segment, Soap, SpeakerRole, Triage } from "../types";
import { VITALS, formatNumber } from "../../lib/vitals";
import { emptySoap } from "../../lib/soap";

function parse(text: string): Segment[] {
  return text.trim().split("\n").map((line, i) => {
    const m = /^\[(\d+):(\d+)\] (\w+): (.*)$/.exec(line.trim())!;
    const start = (Number(m[1]) * 60 + Number(m[2])) * 1000;
    return { id: `seg-${i + 1}`, speaker: m[3], text: m[4], start_ms: start, end_ms: null };
  });
}

export const ROLES: Record<string, SpeakerRole> = { S0: "dokter", S1: "pasien" };
export const TRIAGE_SEGMENTS = parse(triageText);

/* Percakapan kedua sengaja memuat resep yang bertabrakan dengan alergi dan satu isian tanpa bukti,
   supaya peringatan keselamatan bisa dicoba. */
const ALLERGY_TEXT = `
[00:03] S0: Keluhannya apa, Mbak?
[00:06] S1: Amandel saya bengkak lagi, Dok, sakit banget buat nelan. Demam juga dari kemarin.
[00:15] S0: Pernah alergi obat?
[00:17] S1: Pernah, Dok. Dulu minum amoxicillin badan saya bentol-bentol semua.
[01:20] S0: Suhu 38,9. Tonsil T3 T3, ada detritus.
[02:05] S0: Ini tonsilitis akut, kemungkinan bakteri.
[02:12] S0: Saya kasih amoxicillin 500 miligram, satu kapsul tiga kali sehari, tujuh hari.
[02:24] S0: Ditambah paracetamol 500 miligram, satu tablet tiga kali sehari kalau demam.
[02:40] S0: Kalau sesak atau bentol, stop obatnya dan ke IGD.`;

const ev = (n: number, bukti: string) => ({
  source_type: "TRANSCRIPT_SEGMENT" as const, source_id: `seg-${n}`, bukti, bukti_valid: null, waktu: "", perlu_konfirmasi: false,
});
const allergySoap: Soap = {
  ...emptySoap(),
  subjective: {
    ...emptySoap().subjective,
    keluhan_utama: { label: "Keluhan utama", nilai: "Nyeri menelan, amandel bengkak", ...ev(2, "Amandel saya bengkak lagi, Dok, sakit banget buat nelan") },
    riwayat_penyakit_sekarang: [
      { label: "Demam", nilai: "Demam sejak kemarin", ...ev(2, "Demam juga dari kemarin") },
      { label: "Batuk", nilai: "Batuk berdahak 2 hari", ...ev(2, "batuk berdahak dua hari") },
    ],
    alergi: [{ label: "Amoxicillin", nilai: "Reaksi bentol-bentol", ...ev(4, "Dulu minum amoxicillin badan saya bentol-bentol semua") }],
  },
  objective: {
    tanda_vital: [{ label: "Suhu", nilai: "38,9 °C", ...ev(5, "Suhu 38,9") }],
    pemeriksaan_fisik: [{ label: "Tonsil", nilai: "T3-T3 dengan detritus", ...ev(5, "Tonsil T3 T3, ada detritus") }],
  },
  assessment: { diagnosis: [{ nama: "Tonsilitis akut", jenis: "kerja", diucapkan_dokter: true, icd10_kode: "J03.9",
    icd10_nama: "Tonsilitis akut, tidak spesifik", ...ev(6, "Ini tonsilitis akut") }] },
  plan: {
    ...emptySoap().plan,
    resep: [
      { nama_obat: "Amoxicillin", kekuatan: "500 mg", dosis: "1 kapsul", frekuensi: "3x sehari", rute: "oral", durasi: "7 hari",
        jumlah: null, instruksi: null, ...ev(7, "Saya kasih amoxicillin 500 miligram, satu kapsul tiga kali sehari, tujuh hari") },
      { nama_obat: "Paracetamol", kekuatan: "500 mg", dosis: "1 tablet", frekuensi: "3x sehari", rute: "oral", durasi: null,
        jumlah: null, instruksi: "bila demam", ...ev(8, "paracetamol 500 miligram, satu tablet tiga kali sehari kalau demam") },
    ],
    edukasi: [{ label: "Tanda bahaya", nilai: "Hentikan obat dan ke IGD bila sesak atau bentol", ...ev(9, "stop obatnya dan ke IGD") }],
  },
  ringkasan_singkat: "Pasien dengan nyeri menelan dan demam sejak kemarin, didiagnosis tonsilitis akut.",
};

export interface Scenario { segments: Segment[]; soap: Soap }
export const SCENARIOS: Record<"umum" | "alergi", Scenario> = {
  umum: { segments: parse(transcriptText), soap: { ...(soapSample as unknown as Soap),
    ringkasan_singkat: soapSample.ringkasan_singkat.replace("Perempuan", "Pasien") } },
  alergi: { segments: parse(ALLERGY_TEXT), soap: allergySoap },
};

/** Isian bersumber triase diambil dari triase kunjungan ini, bukan dari contoh. */
export function draftFor(scenario: Scenario, triage: Triage | null): Soap {
  const soap = structuredClone(scenario.soap);
  soap.objective.tanda_vital = soap.objective.tanda_vital.filter((i) => i.source_type !== "TRIAGE");
  for (const v of VITALS) {
    const f = triage?.vitals[v.key];
    if (f && v.key !== "systolic" && v.key !== "diastolic" && !soap.objective.tanda_vital.some((i) => i.label === v.label))
      soap.objective.tanda_vital.push({ label: v.label, nilai: `${formatNumber(f.value)} ${v.unit}`, source_type: "TRIAGE", source_id: v.key,
        bukti: "", bukti_valid: null, waktu: "", perlu_konfirmasi: false });
  }
  return soap;
}

const ai = <T,>(value: T, quote: string, needs_confirmation = false) => ({ value, source: "AI" as const, quote, needs_confirmation });
export const triageDraft = (): Triage => ({
  vitals: {
    systolic: ai(120, "Tensi 120 per 80"), diastolic: ai(80, "Tensi 120 per 80"), pulse: ai(92, "nadi 92"),
    temperature: ai(38.4, "suhu 38,4"), respiratory_rate: ai(20, "napas 20"), spo2: ai(98, "saturasi 98 persen"),
    weight: ai(56, "Berat badan 56 kilo"), height: ai(158, "tinggi 158"), pain: ai(5, "Mungkin lima.", true),
  },
  chief_complaint: ai("Demam 3 hari, nyeri menelan", "Saya demam sudah tiga hari, Sus, tenggorokan sakit kalau menelan."),
  notes: "", allergy_status: "none", allergies: [], confirmed_at: null, confirmed_by: null,
});
