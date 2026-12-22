import type {
  Allergy, AllergyStatus, AuditEntry, ClinicalDocument, Consent, EncounterStatus, Facility, Feature, Membership, Note, Ref,
  SecurityAlert, Segment, Sex, Soap, SpeakerRole, Triage, Unit,
} from "../types";
import { attachEvidence } from "../../lib/checks";
import { randomKey } from "../../lib/id";
import { emptySoap } from "../../lib/soap";
import { SCENARIOS, draftFor } from "./scenarios";

export interface DbUser {
  id: string; full_name: string; email: string; status: "invited" | "active" | "disabled"; mfa: boolean;
  last_login_at: string | null; platform_admin: boolean; organization: Ref | null; memberships: Membership[];
}
export interface DbPatient {
  id: string; organization_id: string; mrn: string; full_name: string; birth_date: string; sex: Sex; nik: string | null;
  phone: string | null; address: string | null; allergy_status: AllergyStatus; allergies: Allergy[];
}
export interface DbEncounter {
  id: string; facility_id: string; unit_id: string; patient_id: string; doctor_id: string; payer: string; queue_no: string;
  status: EncounterStatus; registered_at: string; consents: Consent[]; triage: Triage | null;
  recording_id: string | null; note_id: string | null; triage_skipped_reason: string | null;
}
export interface DbRecording {
  id: string; encounter_id: string; purpose: "triage" | "consultation"; status: "CREATED" | "VERIFIED"; segments: Segment[];
  soap: Soap | null; roles: Record<string, SpeakerRole> | null; completed_at: number | null; roles_at: number | null;
}
export interface DbEntitlement {
  id: string; feature: Feature; facility_id: string; unit_id: string | null; starts_on: string; ends_on: string;
  reason: string; contract_no: string | null; revoked: boolean;
}
export interface DbFacility extends Facility { organization: Ref; units: Unit[] }
export interface DbDocument extends ClinicalDocument { encounter_id: string }
export interface UsageEvent { feature: Feature; stage: string; facility_id: string; unit_id: string; at: string; key: string }

export interface Db {
  schema: number; users: DbUser[]; facilities: DbFacility[]; patients: DbPatient[]; encounters: DbEncounter[];
  recordings: DbRecording[]; notes: Note[]; documents: DbDocument[]; entitlements: DbEntitlement[];
  disabled: Record<string, Feature[]>;      // fitur yang dimatikan admin RS, per poli
  audit: (AuditEntry & { facility_id: string | null })[]; alerts: SecurityAlert[]; usage: UsageEvent[];
}

const SCHEMA = 1;
const KEY = "medasst-demo";
export const DEMO_PASSWORD = "demo1234";

export const localDate = (d = new Date()) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
export const addDays = (n: number, from = new Date()) => localDate(new Date(from.getFullYear(), from.getMonth(), from.getDate() + n));
export const newId = (prefix: string) => `${prefix}-${randomKey().slice(0, 8)}`;

const RS: Ref = { id: "org-rs", name: "RS Contoh Sehat" };
const KL: Ref = { id: "org-klinik", name: "Klinik Contoh Medika" };
const UMUM: Ref = { id: "unit-umum", name: "Poli Umum" };
const ANAK: Ref = { id: "unit-anak", name: "Poli Anak" };

function seed(): Db {
  const minutesAgo = (m: number) => new Date(Date.now() - m * 60000).toISOString();
  const rs = { id: "fac-rs", name: RS.name };
  const user = (id: string, full_name: string, email: string, organization: Ref | null, memberships: Membership[], extra: Partial<DbUser> = {}): DbUser =>
    ({ id, full_name, email, organization, memberships, status: "active", mfa: false, last_login_at: minutesAgo(1500), platform_admin: false, ...extra });
  const triage = (over: Partial<Triage>, vit: Record<string, number>, complaint: string): Triage => ({
    vitals: Object.fromEntries(Object.entries(vit).map(([k, value]) => [k, { value, source: "MANUAL" }])),
    chief_complaint: { value: complaint, source: "MANUAL" }, notes: "", allergy_status: "none", allergies: [],
    confirmed_at: minutesAgo(30), confirmed_by: "Ns. Dewi Lestari", ...over,
  });
  const consent = (given_by: string): Consent => ({ status: "granted", given_by, relationship: "Pasien sendiri", text_version: "v1", at: minutesAgo(60) });
  const amox: Allergy = { id: "alg-1", substance: "Amoxicillin", reaction: "Bentol-bentol", recorded_at: addDays(-420), recorded_by: "Ns. Dewi Lestari" };
  const patient = (n: number, full_name: string, birth_date: string, sex: Sex, over: Partial<DbPatient> = {}): DbPatient => ({
    id: `pat-${n}`, organization_id: RS.id, mrn: `00-12-${String(40 + n).padStart(2, "0")}`, full_name, birth_date, sex,
    nik: `327301000000000${n}`, phone: `08120000000${n}`, address: "Alamat contoh", allergy_status: "none", allergies: [], ...over,
  });
  const enc = (n: number, unit_id: string, queue_no: string, status: EncounterStatus, over: Partial<DbEncounter> = {}): DbEncounter => ({
    id: `enc-${n}`, facility_id: rs.id, unit_id, patient_id: `pat-${n}`, doctor_id: unit_id === UMUM.id ? "u-dokter" : "u-anak", payer: "Umum",
    queue_no, status, registered_at: minutesAgo(80 - n * 9), consents: [], triage: null, recording_id: null, note_id: null, triage_skipped_reason: null, ...over,
  });

  const sc = SCENARIOS.alergi;
  const intanTriage = triage({ allergy_status: "present", allergies: [{ substance: "Amoxicillin", reaction: "Bentol-bentol" }] },
    { systolic: 110, diastolic: 70, pulse: 104, temperature: 38.9, respiratory_rate: 20, spo2: 98, weight: 52, height: 160 }, "Nyeri menelan, demam");
  const manual = { source_type: "MANUAL", source_id: "", bukti: "", bukti_valid: null, waktu: "", perlu_konfirmasi: false } as const;
  const done: Soap = { ...emptySoap(),
    subjective: { ...emptySoap().subjective, keluhan_utama: { ...manual, label: "Keluhan utama", nilai: "Kontrol tekanan darah, tanpa keluhan" } },
    objective: { tanda_vital: [{ ...manual, label: "Tekanan darah", nilai: "148/92 mmHg" }], pemeriksaan_fisik: [] },
    assessment: { diagnosis: [{ ...manual, nama: "Hipertensi esensial", jenis: "kerja", diucapkan_dokter: true, icd10_kode: "I10", icd10_nama: "Hipertensi esensial" }] },
    plan: { ...emptySoap().plan,
      resep: [{ ...manual, nama_obat: "Amlodipine", kekuatan: "5 mg", dosis: "1 tablet", frekuensi: "1x sehari", rute: "oral", durasi: "30 hari", jumlah: "30", instruksi: "malam" }],
      tindak_lanjut: [{ ...manual, label: "Kontrol", nilai: "Kembali 30 hari lagi" }] } };
  const note = (id: string, encounter_id: string, soap: Soap, over: Partial<Note>): Note => ({
    id, encounter_id, status: "IN_REVIEW", version: 1, origin: "AI", soap, findings: [], approved_by: null, approved_at: null, void_reason: null, simrs_outdated: false, copied_at: null,
    amend_reason: null, previous_id: null, next_id: null, ...over,
  });
  const grant = (id: string, feature: Feature, facility_id: string, unit_id: string | null, days: number, reason: string): DbEntitlement =>
    ({ id, feature, facility_id, unit_id, starts_on: addDays(days - 90), ends_on: addDays(days), reason, contract_no: null, revoked: false });

  // Riwayat 14 hari supaya dashboard tidak kosong. Angkanya buatan.
  const usage: UsageEvent[] = [];
  for (let day = 14; day >= 1; day--) {
    const at = new Date(Date.now() - day * 86400000).toISOString();
    const n = new Date(at).getDay() === 0 ? 0 : 7 + ((day * 5) % 6);
    for (let i = 0; i < n; i++) {
      const key = `h${day}-${i}`;
      const push = (feature: Feature, stage: string, unit_id = UMUM.id) => usage.push({ feature, stage, unit_id, facility_id: rs.id, at, key });
      const inUmum = i % 4 !== 3;
      push("core.records", "registered", inUmum ? UMUM.id : ANAK.id);
      push("core.records", "completed", inUmum ? UMUM.id : ANAK.id);
      if (!inUmum) continue;
      ["started", "transcribed", "filled"].forEach((s) => push("scribe.triage", s));
      if (i % 5) push("scribe.triage", "saved");
      if (i % 7 === 6) continue;
      push("scribe.soap", "consented"); push("scribe.soap", "recorded");
      if (i % 9 === 8) { push("scribe.soap", "failed"); continue; }
      ["transcribed", "drafted", "reviewed"].forEach((s) => push("scribe.soap", s));
      push("scribe.soap", "approved");
      if (i % 3) push("scribe.soap", "copied");
      if (i % 4 === 0) push("docs.letters", "printed");
    }
  }

  for (let n = 1; n <= 5; n++) {
    const today = { feature: "core.records" as const, facility_id: rs.id, unit_id: n === 5 ? ANAK.id : UMUM.id, at: minutesAgo(80 - n * 9), key: `enc-${n}` };
    usage.push({ ...today, stage: "registered" });
    if (n === 1) usage.push({ ...today, stage: "completed" });
  }

  return {
    schema: SCHEMA,
    users: [
      user("u-daftar", "Rina Wulandari", "pendaftaran@contoh.id", RS, [{ role: "registration", facility: rs, unit: null }]),
      user("u-perawat", "Ns. Dewi Lestari", "perawat@contoh.id", RS, [{ role: "nurse", facility: rs, unit: UMUM }, { role: "nurse", facility: rs, unit: ANAK }]),
      user("u-dokter", "dr. Andi Pratama", "dokter@contoh.id", RS, [{ role: "doctor", facility: rs, unit: UMUM }]),
      user("u-anak", "dr. Maya Putri, Sp.A", "dokter.anak@contoh.id", RS, [{ role: "doctor", facility: rs, unit: ANAK }]),
      user("u-admin", "Budi Santoso", "admin@contoh.id", RS, [{ role: "facility_admin", facility: rs, unit: null }], { mfa: true }),
      user("u-dev", "Admin Medasst", "developer@contoh.id", null, [], { platform_admin: true, mfa: true }),
    ],
    facilities: [
      { ...rs, organization: RS, consent_version: "v1", audio_days: 7, transcript_days: 90,
        consent_text: "Percakapan dengan dokter akan direkam untuk membantu menyusun catatan medis. Pasien boleh menolak, dan pelayanan tetap berjalan seperti biasa.",
        units: [
          { ...UMUM, status: "active", doctors: [{ id: "u-dokter", full_name: "dr. Andi Pratama", schedule: "Senin sampai Sabtu, 08.00 sampai 14.00" }] },
          { ...ANAK, status: "active", doctors: [{ id: "u-anak", full_name: "dr. Maya Putri, Sp.A", schedule: "Senin sampai Jumat, 09.00 sampai 13.00" }] },
        ] },
      { id: "fac-klinik", name: KL.name, organization: KL, consent_text: "", consent_version: "v1", audio_days: 7, transcript_days: 90,
        units: [{ id: "unit-klinik", name: "Poli Umum", status: "active", doctors: [] }] },
    ],
    patients: [
      patient(1, "Joko Susilo", "1965-03-12", "male"),
      patient(2, "Intan Permata", "1997-08-21", "female", { allergy_status: "present", allergies: [amox] }),
      patient(3, "Siti Rahmawati", "1992-05-14", "female"),
      patient(4, "Maria Ulfa", "1988-11-02", "female", { allergy_status: "unknown", nik: null }),
      patient(5, "Ahmad Fauzi", "2019-01-30", "male"),
    ],
    encounters: [
      enc(1, UMUM.id, "A-001", "SELESAI", { note_id: "note-1", triage: triage({}, { systolic: 148, diastolic: 92, pulse: 80 }, "Kontrol tekanan darah") }),
      enc(2, UMUM.id, "A-002", "MENUNGGU_REVIEW", { note_id: "note-2", recording_id: "rec-2", triage: intanTriage, consents: [consent("Intan Permata")] }),
      enc(3, UMUM.id, "A-003", "MENUNGGU_DOKTER", { consents: [consent("Siti Rahmawati")],
        triage: triage({}, { systolic: 120, diastolic: 80, pulse: 92, temperature: 38.4, respiratory_rate: 20, spo2: 98, weight: 56, height: 158 }, "Demam 3 hari, nyeri menelan") }),
      enc(4, UMUM.id, "A-004", "MENUNGGU_TRIASE", { consents: [consent("Maria Ulfa")] }),
      enc(5, ANAK.id, "B-001", "MENUNGGU_DOKTER", { triage: triage({}, { temperature: 37.9, weight: 21, height: 114 }, "Batuk pilek 2 hari") }),
    ],
    recordings: [{ id: "rec-2", encounter_id: "enc-2", purpose: "consultation", status: "VERIFIED", segments: sc.segments, soap: sc.soap,
      roles: { S0: "dokter", S1: "pasien" }, completed_at: 0, roles_at: 0 }],
    notes: [
      note("note-1", "enc-1", done, { status: "APPROVED", origin: "MANUAL", approved_by: "dr. Andi Pratama", approved_at: minutesAgo(40) }),
      note("note-2", "enc-2", attachEvidence(draftFor(sc, intanTriage), sc.segments), {}),
    ],
    documents: [],
    entitlements: [
      grant("ent-1", "scribe.triage", rs.id, UMUM.id, 6, "Pilot poli umum"),
      grant("ent-2", "scribe.soap", rs.id, UMUM.id, 6, "Pilot poli umum"),
      grant("ent-3", "docs.letters", rs.id, UMUM.id, 6, "Pilot poli umum"),
      grant("ent-4", "scribe.soap", "fac-klinik", null, 75, "Clinic Starter"),
    ],
    disabled: {},
    audit: [], usage,
    alerts: [
      { id: "al-1", at: minutesAgo(190), severity: "SEV-3", title: "5 kali login gagal untuk akun pendaftaran@contoh.id", facility: rs, status: "new", note: null },
      { id: "al-2", at: minutesAgo(1700), severity: "SEV-4", title: "Akun baru belum memakai MFA", facility: rs, status: "checking", note: null },
      { id: "al-3", at: minutesAgo(300), severity: "SEV-3", title: "Permintaan API melebihi batas dari satu alamat IP", facility: null, status: "new", note: null },
    ],
  };
}

// Penyimpanan browser bisa ditolak (mode privat, bingkai tertutup). Saat itu data hanya hidup selama halaman terbuka.
let memory: Db | null = null;
const attempt = <T,>(fn: () => T): T | null => { try { return fn(); } catch { return null; } };

export function loadDb(): Db {
  const raw = attempt(() => localStorage.getItem(KEY));
  const stored = raw ? attempt(() => JSON.parse(raw) as Db) : null;
  if (stored?.schema === SCHEMA) return stored;
  if (!memory) { memory = seed(); saveDb(memory); }
  return structuredClone(memory);     // perubahan baru berlaku lewat saveDb
}
export function saveDb(db: Db) { memory = db; attempt(() => localStorage.setItem(KEY, JSON.stringify(db))); }
export function resetDb() { memory = null; attempt(() => localStorage.removeItem(KEY)); }
/** Perubahan dari tab lain, supaya dua peran bisa dicoba berdampingan. */
export const onOtherTab = (fn: () => void) => window.addEventListener("storage", (e) => e.key === KEY && fn());

let sessionUser: string | null = null;     // per tab
export const getSession = () => sessionUser ?? (sessionUser = attempt(() => sessionStorage.getItem(KEY)));
export function setSession(id: string | null) {
  sessionUser = id;
  attempt(() => (id ? sessionStorage.setItem(KEY, id) : sessionStorage.removeItem(KEY)));
}
