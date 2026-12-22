/* Server tiruan di browser. Mengikuti docs/KONTRAK_API.md, termasuk pemeriksaan role, status, dan hak fitur,
   supaya layar tidak perlu diubah saat server sebenarnya siap. Bukan untuk data pasien asli. */
import type {
  AdminUser, CatalogItem, Encounter, EncounterInput, EncounterStatus, EncounterSummary, Entitlement, EntitlementState, FacilityPackage,
  Feature, HistoryItem, Job, JobStatus, Me, Note, Page, Patient, PatientInput, Role, Security, SecurityAlert, Soap, SpeakerRole,
  Triage, Usage, UsageStage,
} from "../types";
import { ApiError } from "../errors";
import { attachEvidence, checkSoap } from "../../lib/checks";
import { emptySoap, itemText, listItems, soapToText } from "../../lib/soap";
import {
  DEMO_PASSWORD, type Db, type DbEncounter, type DbEntitlement, type DbPatient, type DbRecording, type DbUser,
  addDays, getSession, loadDb, localDate, newId, saveDb, setSession,
} from "./db";
import { ROLES, SCENARIOS, TRIAGE_SEGMENTS, draftFor, triageDraft } from "./scenarios";

const RELEASED: Feature[] = ["scribe.triage", "scribe.soap", "docs.letters"];
const ALWAYS: Feature[] = ["core.records", "core.safety", "core.audit", "core.export"];
const PLANNED: Feature[] = ["templates.specialty", "intelligence.timeline", "analytics.operational", "workflow.automation",
  "scribe.live", "org.multifacility", "integration.simrs", "integration.sso"];
const GRACE_DAYS = 14;     // usulan D-9, belum diputuskan
const QUOTA = 300;

interface Ctx { db: Db; user: DbUser; params: string[]; query: URLSearchParams; body: Record<string, unknown> }
type Handler = (c: Ctx) => unknown;

const fail = (status: number, code: string, message: string, fields?: Record<string, unknown>): never => {
  throw new ApiError(status, code, message, fields);
};
const page = <T,>(items: T[]): Page<T> => ({ items, next_cursor: null });
const now = () => new Date().toISOString();
const find = <T extends { id: string }>(list: T[], id: string): T => list.find((x) => x.id === id) ?? fail(404, "NOT_FOUND", "Data tidak ditemukan.");
const text = (v: unknown) => String(v ?? "").trim();

// ---------- izin ----------
const hasRole = (u: DbUser, roles: Role[], unitId?: string) =>
  u.memberships.some((m) => roles.includes(m.role) && (!unitId || !m.unit || m.unit.id === unitId));
const deny = (): never => fail(403, "FORBIDDEN", "Anda tidak punya akses ke bagian ini.");
function need(u: DbUser, roles: Role[], unitId?: string) { if (!hasRole(u, roles, unitId)) deny(); }
const needPlatform = (u: DbUser) => { if (!u.platform_admin) deny(); };
const CLINICAL: Role[] = ["nurse", "doctor"];

function facilityOf(c: Ctx, id: string) {
  need(c.user, ["facility_admin"]);
  if (!c.user.memberships.some((m) => m.facility?.id === id)) deny();
  return find(c.db.facilities, id);
}
function patientOf(c: Ctx, id: string): DbPatient {
  need(c.user, ["registration", ...CLINICAL]);
  const p = find(c.db.patients, id);
  return p.organization_id === c.user.organization?.id ? p : fail(404, "NOT_FOUND", "Data tidak ditemukan.");
}
function encounterOf(c: Ctx, id: string, roles: Role[]): DbEncounter {
  const e = find(c.db.encounters, id);
  need(c.user, roles, e.unit_id);
  return e;
}
/** Hanya dokter yang menangani yang boleh menulis dan menyetujui catatan. */
function ownEncounter(c: Ctx, id: string): DbEncounter {
  const e = encounterOf(c, id, ["doctor"]);
  if (e.doctor_id !== c.user.id) fail(403, "NOT_ASSIGNED", "Kunjungan ini ditangani dokter lain.");
  return e;
}

// ---------- hak fitur ----------
function stateOf(e: DbEntitlement): { state: EntitlementState; days_left: number } {
  const days_left = Math.round((Date.parse(e.ends_on) - Date.parse(localDate())) / 86400000);
  const state = e.revoked ? "revoked" : e.starts_on > localDate() ? "scheduled" : days_left > 30 ? "active"
    : days_left >= 0 ? "expiring" : days_left >= -GRACE_DAYS ? "grace" : "expired";
  return { state, days_left };
}
const isLive = (e: DbEntitlement) => ["active", "expiring", "grace"].includes(stateOf(e).state);
function grantsFor(db: Db, unitId: string) {
  const fac = db.facilities.find((f) => f.units.some((u) => u.id === unitId));
  return db.entitlements.filter((e) => e.facility_id === fac?.id && (!e.unit_id || e.unit_id === unitId) && RELEASED.includes(e.feature) && isLive(e));
}
export const effectiveFeatures = (db: Db, unitId: string): Feature[] =>
  [...ALWAYS, ...RELEASED.filter((f) => grantsFor(db, unitId).some((g) => g.feature === f) && !db.disabled[unitId]?.includes(f))];
function needFeature(db: Db, unitId: string, feature: Feature) {
  if (!effectiveFeatures(db, unitId).includes(feature)) fail(403, "FEATURE_NOT_ENTITLED", "Fitur ini tidak aktif di poli ini. Isian manual tetap bisa dipakai.");
}

// ---------- pencatatan ----------
function audit(c: { db: Db; user: DbUser }, action: string, target: string, result: "ok" | "denied" = "ok") {
  c.db.audit.unshift({ id: newId("log"), at: now(), actor: c.user.full_name, role: c.user.platform_admin ? "platform_admin" : c.user.memberships[0]?.role ?? "-",
    action, target, result, facility_id: c.user.memberships[0]?.facility?.id ?? null });
}
function track(db: Db, e: DbEncounter, feature: Feature, stage: string) {
  if (!db.usage.some((u) => u.key === e.id && u.feature === feature && u.stage === stage))
    db.usage.push({ feature, stage, unit_id: e.unit_id, facility_id: e.facility_id, at: now(), key: e.id });
}

// ---------- pekerjaan AI: status dihitung dari waktu berjalan ----------
const BEFORE: JobStatus[] = ["QUEUED", "TRANSCRIBING"];
const AFTER: JobStatus[] = ["DEIDENTIFYING", "EXTRACTING", "DRAFTING", "VALIDATING"];
const STEP_MS = 900;
function jobStatus(r: DbRecording): JobStatus {
  const i = Math.floor((Date.now() - (r.completed_at ?? 0)) / STEP_MS);
  if (i < BEFORE.length) return BEFORE[i];
  if (r.purpose === "triage") return i < 4 ? "EXTRACTING" : "READY_FOR_REVIEW";
  if (r.roles_at == null) return "AWAITING_SPEAKERS";
  return AFTER[Math.floor((Date.now() - r.roles_at) / STEP_MS)] ?? "READY_FOR_REVIEW";
}
const jobOf = (r: DbRecording): Job => ({ id: r.id, encounter_id: r.encounter_id, status: jobStatus(r), error_code: null, retryable: false, recording_id: r.id, attempts: 1 });

/** Menyelesaikan pekerjaan yang waktunya sudah lewat, seperti worker di server. */
function runWorkers(db: Db) {
  for (const r of db.recordings) {
    if (r.completed_at == null) continue;
    const e = find(db.encounters, r.encounter_id);
    const st = jobStatus(r);
    const f: Feature = r.purpose === "triage" ? "scribe.triage" : "scribe.soap";
    if (r.completed_at > 0 && !BEFORE.includes(st)) track(db, e, f, "transcribed");
    if (st !== "READY_FOR_REVIEW") continue;
    if (r.purpose === "triage") track(db, e, f, "filled");
    else if (!e.note_id && r.soap) {
      const note = newNote(e.id, "AI", attachEvidence(draftFor({ segments: r.segments, soap: r.soap }, e.triage), r.segments));
      db.notes.push(note);
      e.note_id = note.id;
      if (e.status === "KONSULTASI") e.status = "MENUNGGU_REVIEW";
      track(db, e, f, "drafted");
    }
  }
}

// ---------- bentuk jawaban ----------
const toPatient = (u: DbUser, { nik, organization_id: _, ...p }: DbPatient): Patient => ({ ...p, nik_masked: nik ? `************${nik.slice(-4)}` : null,
  ...(!hasRole(u, CLINICAL) && { allergy_status: null, allergies: [] }) });
function toSummary(db: Db, e: DbEncounter): EncounterSummary {
  const p = find(db.patients, e.patient_id);
  const unit = db.facilities.flatMap((f) => f.units).find((u) => u.id === e.unit_id)!;
  const rec = db.recordings.find((r) => r.id === e.recording_id);
  return {
    id: e.id, queue_no: e.queue_no, status: e.status, registered_at: e.registered_at, payer: e.payer,
    patient: { id: p.id, mrn: p.mrn, full_name: p.full_name, birth_date: p.birth_date, sex: p.sex },
    unit: { id: unit.id, name: unit.name }, doctor: { id: e.doctor_id, full_name: find(db.users, e.doctor_id).full_name },
    consent: e.consents.at(-1)?.status ?? null, ai_status: rec?.completed_at != null ? jobStatus(rec) : null,
  };
}
function toEncounter(c: Ctx, e: DbEncounter): Encounter {
  const clinical = hasRole(c.user, CLINICAL, e.unit_id);
  return { ...toSummary(c.db, e), ...(!clinical && { ai_status: null }), consents: e.consents, triage: clinical ? e.triage : null, recording_id: clinical ? e.recording_id : null,
    job_id: clinical ? e.recording_id : null, note_id: clinical ? e.note_id : null, triage_skipped_reason: e.triage_skipped_reason };
}
function newNote(encounter_id: string, origin: "AI" | "MANUAL", soap: Soap): Note {
  return { id: newId("note"), encounter_id, status: "IN_REVIEW", version: 1, origin, soap, findings: [], approved_by: null, approved_at: null, void_reason: null, simrs_outdated: false, copied_at: null,
    amend_reason: null, previous_id: null, next_id: null };
}
function withFindings(db: Db, n: Note): Note {
  n.simrs_outdated = !!db.notes.find((x) => x.id === n.previous_id)?.copied_at && !n.copied_at;
  if (n.status !== "IN_REVIEW") return n;
  const e = find(db.encounters, n.encounter_id);
  const p = find(db.patients, e.patient_id);
  const old = new Map(n.findings.map((f) => [f.id, f.resolution]));
  n.findings = checkSoap(n.soap, { triage: e.triage, allergy_status: p.allergy_status, allergies: p.allergies })
    .map((f) => ({ ...f, resolution: f.bypassable ? old.get(f.id) ?? null : null }));
  return n;
}
function noteOf(c: Ctx, id: string, write: boolean): { note: Note; e: DbEncounter } {
  const note = find(c.db.notes, id);
  const e = write ? ownEncounter(c, note.encounter_id) : encounterOf(c, note.encounter_id, CLINICAL);
  // Perawat hanya membaca catatan yang sudah disetujui (MTS 3.2a).
  if (!hasRole(c.user, ["doctor"], e.unit_id) && note.status === "IN_REVIEW") deny();
  if (write && note.status !== "IN_REVIEW") fail(409, "NOTE_LOCKED", "Catatan sudah disetujui. Buat koreksi untuk mengubahnya.");
  return { note, e };
}
const toEntitlement = (db: Db, e: DbEntitlement): Entitlement => {
  const f = find(db.facilities, e.facility_id);
  const u = f.units.find((x) => x.id === e.unit_id);
  return { id: e.id, feature: e.feature, organization: f.organization, facility: { id: f.id, name: f.name }, unit: u ? { id: u.id, name: u.name } : null,
    starts_on: e.starts_on, ends_on: e.ends_on, reason: e.reason, contract_no: e.contract_no, ...stateOf(e) };
};
function facilityPackage(db: Db, facilityId: string): FacilityPackage {
  const f = find(db.facilities, facilityId);
  const features = RELEASED.flatMap((feature) => {
    const grants = db.entitlements.filter((e) => e.facility_id === facilityId && e.feature === feature && isLive(e));
    if (!grants.length) return [];
    const last = grants.reduce((a, b) => (a.ends_on > b.ends_on ? a : b));
    const units = f.units.filter((u) => grantsFor(db, u.id).some((g) => g.feature === feature))
      .map((u) => ({ unit: { id: u.id, name: u.name }, enabled: !db.disabled[u.id]?.includes(feature) }));
    return [{ feature, ends_on: last.ends_on, ...stateOf(last), units }];
  });
  const month = localDate().slice(0, 7);
  const used = db.usage.filter((u) => u.facility_id === facilityId && u.feature === "scribe.soap" && u.stage === "transcribed" && u.at.startsWith(month)).length;
  return { features, quota: { used, limit: QUOTA } };
}

const STAGES: Partial<Record<Feature, [string, string][]>> = {
  "scribe.triage": [["started", "Rekaman dimulai"], ["transcribed", "Transkrip jadi"], ["filled", "Isian terbentuk"], ["saved", "Dikonfirmasi perawat"]],
  "scribe.soap": [["consented", "Persetujuan rekaman"], ["recorded", "Rekaman selesai"], ["transcribed", "Transkrip jadi"], ["drafted", "Draf SOAP jadi"],
    ["reviewed", "Diperiksa dokter"], ["approved", "Disetujui"], ["copied", "Disalin ke SIMRS"]],
  "docs.letters": [["printed", "Surat dibuat"]],
};
const COST_IDR = 1450;    // angka buatan per konsultasi, hanya untuk mengisi tampilan
function usageOf(db: Db, q: URLSearchParams, facilityId: string | null, full: boolean): Usage {
  const days = Number(q.get("days") ?? 14), unitId = q.get("unit_id");
  const since = addDays(1 - days);
  const rows = db.usage.filter((u) => localDate(new Date(u.at)) >= since && (!facilityId || u.facility_id === facilityId) && (!unitId || u.unit_id === unitId));
  const count = (f: Feature, s: string, r = rows) => r.filter((u) => u.feature === f && u.stage === s).length;
  const scope = db.facilities.filter((f) => !facilityId || f.id === facilityId);
  const units = scope.flatMap((f) => f.units.map((u) => ({ f, u }))).filter(({ u }) => !unitId || u.id === unitId);
  const visible = RELEASED.filter((x) => full || units.some(({ u }) => grantsFor(db, u.id).some((g) => g.feature === x)));
  const failed = count("scribe.soap", "failed");
  return {
    updated_at: now(), active_users: db.users.filter((u) => u.status === "active" && u.memberships.some((m) => scope.some((f) => f.id === m.facility?.id))).length,
    registered: count("core.records", "registered"), completed: count("core.records", "completed"), failed_jobs: failed,
    review_minutes: null, edited_percent: null,
    features: visible.map((feature) => ({ feature, stages: STAGES[feature]!.map(([key, label]): UsageStage => ({ key, label, count: count(feature, key) })) })),
    daily: Array.from({ length: days }, (_, i) => { const date = addDays(i + 1 - days);
      return { date, count: rows.filter((u) => u.stage === "registered" && localDate(new Date(u.at)) === date).length }; }),
    by_unit: units.map(({ f, u }) => {
      const r = rows.filter((x) => x.unit_id === u.id);
      const ai = count("scribe.soap", "transcribed", r);
      return { unit: { id: u.id, name: u.name }, facility: { id: f.id, name: f.name }, encounters: count("core.records", "registered", r),
        ai_notes: count("scribe.soap", "approved", r), failed: count("scribe.soap", "failed", r), ...(full ? { cost_idr: ai * COST_IDR } : {}) };
    }),
    ...(full ? { cost_idr: count("scribe.soap", "transcribed") * COST_IDR,
      errors: failed ? [{ code: "STT_TIMEOUT", stage: "TRANSCRIBING" as const, count: failed }] : [] } : {}),
  };
}
function securityOf(db: Db, facilityId: string | null): Security {
  const log = db.audit.filter((a) => !facilityId || a.facility_id === facilityId);
  const users = db.users.filter((u) => !facilityId || u.memberships.some((m) => m.facility?.id === facilityId));
  return { failed_logins: 5 + log.filter((a) => a.action === "auth.login" && a.result === "denied").length,
    denied: log.filter((a) => a.result === "denied" && a.action !== "auth.login").length, without_mfa: users.filter((u) => !u.mfa && u.status === "active").length,
    role_changes: log.filter((a) => a.action.startsWith("user.")).length,
    alerts: db.alerts.filter((a) => !facilityId || a.facility?.id === facilityId) };
}

const meOf = (u: DbUser): Me => ({ user: { id: u.id, full_name: u.full_name, email: u.email }, organization: u.organization,
  mfa: "ok", platform_admin: u.platform_admin, memberships: u.memberships, csrf_token: "demo" });
const toAdminUser = (u: DbUser): AdminUser => ({ id: u.id, full_name: u.full_name, email: u.email, status: u.status, mfa: u.mfa,
  last_login_at: u.last_login_at, roles: u.memberships.map((m, i) => ({ id: `${u.id}-${i}`, ...m })) });

// ---------- perpindahan status yang boleh diminta langsung ----------
const TRANSITIONS: { from: EncounterStatus[]; to: EncounterStatus; roles: Role[]; reason?: boolean }[] = [
  { from: ["TERDAFTAR", "MENUNGGU_TRIASE"], to: "TRIASE", roles: ["nurse"] },
  { from: ["TERDAFTAR", "MENUNGGU_TRIASE"], to: "MENUNGGU_DOKTER", roles: ["nurse", "doctor"], reason: true },
  { from: ["MENUNGGU_DOKTER"], to: "KONSULTASI", roles: ["doctor"] },
  { from: ["TERDAFTAR", "MENUNGGU_TRIASE", "TRIASE", "MENUNGGU_DOKTER"], to: "BATAL", roles: ["registration"], reason: true },
];

const DOC_TITLES = { sick_leave: "Surat keterangan sakit", referral: "Surat rujukan", prescription: "Resep", soap: "Catatan medis (SOAP)" } as const;
function documentBody(db: Db, e: DbEncounter, n: Note, kind: keyof typeof DOC_TITLES, f: Record<string, string | number>): string {
  const p = find(db.patients, e.patient_id);
  const head = `Nama: ${p.full_name}\nNo. RM: ${p.mrn}\nTanggal lahir: ${p.birth_date}`;
  if (kind === "soap") return `${head}\n\n${soapToText(n.soap)}`;
  const dx = n.soap.assessment.diagnosis.map((x) => itemText(x)).join("; ");
  const body = kind === "sick_leave" ? `Yang bersangkutan perlu beristirahat selama ${f.days} hari, mulai ${f.starts_on}.`
    : kind === "referral" ? `Tujuan: ${f.to}\nDiagnosis: ${dx}\nAlasan rujukan: ${f.reason}`
    : n.soap.plan.resep.map((r) => `R/ ${itemText(r)}`).join("\n") || "Tidak ada resep.";
  return [find(db.facilities, e.facility_id).name, DOC_TITLES[kind].toUpperCase(), head, body, `${localDate()}\n${n.approved_by}`].join("\n\n");
}

// ---------- rute ----------
const routes: [string, RegExp, Handler][] = [];
const on = (method: string, path: string, fn: Handler) => routes.push([method, new RegExp(`^${path.replace(/\{\}/g, "([^/]+)")}$`), fn]);

on("GET", "/auth/me", ({ user }) => meOf(user));
on("POST", "/auth/logout", (c) => { audit(c, "auth.logout", "-"); setSession(null); });
on("GET", "/me/features", ({ db, query }) => ({ features: query.get("unit_id") ? effectiveFeatures(db, query.get("unit_id")!) : ALWAYS }));
on("GET", "/units", ({ db, user }) => page(db.facilities.filter((f) => f.organization.id === user.organization?.id).flatMap((f) => f.units)));
on("GET", "/facilities/{}", ({ db, user, params }) => {
  const f = find(db.facilities, params[0]);
  if (f.organization.id !== user.organization?.id) deny();
  const { units: _, organization: __, ...rest } = f;
  return rest;
});
on("PATCH", "/facilities/{}", (c) => {
  const f = facilityOf(c, c.params[0]);
  const { consent_text, audio_days, transcript_days } = c.body as Partial<typeof f>;
  if (audio_days != null && !(audio_days >= 1 && audio_days <= 30)) fail(422, "INVALID", "Masa simpan audio 1 sampai 30 hari.");
  if (transcript_days != null && !(transcript_days >= 1 && transcript_days <= 90)) fail(422, "INVALID", "Masa simpan transkrip 1 sampai 90 hari.");
  if (consent_text && consent_text !== f.consent_text) { f.consent_text = consent_text; f.consent_version = `v${Number(f.consent_version.slice(1)) + 1}`; }
  Object.assign(f, audio_days != null && { audio_days }, transcript_days != null && { transcript_days });
  audit(c, "facility.update", f.name);
  return f;
});

on("GET", "/patients", (c) => {
  need(c.user, ["registration", ...CLINICAL]);
  const q = (c.query.get("q") ?? "").toLowerCase().trim().replace(/^(\d\d)[-/](\d\d)[-/](\d{4})$/, "$3-$2-$1");
  if (q.length < 2) return page([]);
  return page(c.db.patients.filter((p) => p.organization_id === c.user.organization?.id
    && [p.full_name.toLowerCase(), p.mrn, p.birth_date].some((v) => v.includes(q))).slice(0, 50).map((p) => toPatient(c.user, p)));
});
on("POST", "/patients", (c) => {
  need(c.user, ["registration"]);
  const b = c.body as unknown as PatientInput;
  if (!text(b.full_name) || !b.birth_date) fail(422, "INVALID", "Nama dan tanggal lahir wajib diisi.");
  if (b.nik && !/^\d{16}$/.test(b.nik)) fail(422, "INVALID", "NIK harus 16 angka.", { nik: "NIK harus 16 angka." });
  const same = c.db.patients.filter((p) => p.organization_id === c.user.organization?.id
    && ((b.nik && p.nik === b.nik) || (p.birth_date === b.birth_date && p.full_name.toLowerCase() === text(b.full_name).toLowerCase())));
  const sameNik = same.filter((p) => b.nik && p.nik === b.nik);
  const candidates = (sameNik.length ? sameNik : same).map((p) => toPatient(c.user, p));
  if (sameNik.length) fail(409, "DUPLICATE_NIK", "NIK ini sudah terdaftar.", { candidates });
  if (same.length && !b.duplicate_confirmed) fail(409, "POSSIBLE_DUPLICATE", "Pasien ini mungkin sudah terdaftar.", { candidates });
  const p: DbPatient = { id: newId("pat"), organization_id: c.user.organization!.id, mrn: `00-12-${String(c.db.patients.length + 41).padStart(2, "0")}`,
    full_name: text(b.full_name), birth_date: b.birth_date, sex: b.sex, nik: b.nik || null, phone: b.phone || null, address: b.address || null,
    allergy_status: "unknown", allergies: [] };
  c.db.patients.push(p);
  audit(c, "patient.create", p.mrn);
  return toPatient(c.user, p);
});
on("PATCH", "/patients/{}", (c) => {
  need(c.user, ["registration"]);
  const p = patientOf(c, c.params[0]);
  const { full_name, birth_date, sex, nik, phone, address } = c.body as Partial<PatientInput>;
  if (nik && c.db.patients.some((x) => x.id !== p.id && x.organization_id === p.organization_id && x.nik === nik)) fail(409, "ALREADY_EXISTS", "No. RM atau NIK itu sudah dipakai pasien lain.");
  Object.assign(p, full_name && { full_name: text(full_name) }, birth_date && { birth_date }, sex && { sex }, nik && { nik },
    phone != null && { phone: phone || null }, address != null && { address: address || null });
  audit(c, "patient.update", p.mrn);
  return toPatient(c.user, p);
});
on("GET", "/patients/{}", (c) => { const p = patientOf(c, c.params[0]); audit(c, "patient.view", p.mrn); return toPatient(c.user, p); });
on("GET", "/patients/{}/history", (c) => {
  need(c.user, CLINICAL);
  const p = patientOf(c, c.params[0]);
  return page(c.db.encounters.filter((e) => e.patient_id === p.id && e.status === "SELESAI").map((e): HistoryItem => {
    const n = c.db.notes.findLast((x) => x.encounter_id === e.id && x.status === "APPROVED")!;
    const s = toSummary(c.db, e);
    return { encounter_id: e.id, date: e.registered_at, unit: s.unit.name, doctor: s.doctor.full_name,
      diagnoses: n.soap.assessment.diagnosis.map((d) => d.nama), medications: n.soap.plan.resep.map((x) => itemText(x)) };
  }));
});

on("GET", "/encounters", (c) => {
  need(c.user, ["registration", ...CLINICAL]);
  const unit = c.query.get("unit_id"), date = c.query.get("date") ?? localDate();
  return page(c.db.encounters.filter((e) => (!unit || e.unit_id === unit) && hasRole(c.user, ["registration", ...CLINICAL], e.unit_id)
    && c.user.memberships.some((m) => m.facility?.id === e.facility_id) && localDate(new Date(e.registered_at)) === date).map((e) => ({ ...toSummary(c.db, e), ...(!hasRole(c.user, CLINICAL, e.unit_id) && { ai_status: null }) })));
});
on("POST", "/encounters", (c) => {
  need(c.user, ["registration"]);
  const b = c.body as unknown as EncounterInput;
  const p = patientOf(c, b.patient_id);
  const f = c.db.facilities.find((x) => x.organization.id === c.user.organization?.id && x.units.some((u) => u.id === b.unit_id))
    ?? fail(422, "INVALID", "Pilih poli.");
  const i = f.units.findIndex((u) => u.id === b.unit_id);
  if (!f.units[i].doctors.some((d) => d.id === b.doctor_id)) fail(422, "INVALID", "Pilih dokter yang bertugas di poli ini.");
  const today = c.db.encounters.filter((e) => localDate(new Date(e.registered_at)) === localDate());
  if (today.some((e) => e.patient_id === p.id && e.unit_id === b.unit_id && !["SELESAI", "BATAL"].includes(e.status)))
    fail(409, "ALREADY_QUEUED", "Pasien ini masih berada di antrean poli yang sama.");
  const e: DbEncounter = { id: newId("enc"), facility_id: f.id, unit_id: b.unit_id, patient_id: p.id, doctor_id: b.doctor_id, payer: b.payer,
    queue_no: `${String.fromCharCode(65 + i)}-${String(today.filter((x) => x.unit_id === b.unit_id).length + 1).padStart(3, "0")}`,
    status: "TERDAFTAR", registered_at: now(), consents: b.consent ? [{ ...b.consent, at: now() }] : [], triage: null, recording_id: null,
    note_id: null, triage_skipped_reason: null };
  c.db.encounters.push(e);
  track(c.db, e, "core.records", "registered");
  if (b.consent?.status === "granted") track(c.db, e, "scribe.soap", "consented");
  audit(c, "encounter.create", e.queue_no);
  return toEncounter(c, e);
});
on("GET", "/encounters/{}", (c) => toEncounter(c, encounterOf(c, c.params[0], ["registration", ...CLINICAL])));
on("POST", "/encounters/{}/transitions", (c) => {
  const e = encounterOf(c, c.params[0], ["registration", ...CLINICAL]);
  const t = TRANSITIONS.find((x) => x.to === c.body.to && x.from.includes(e.status))
    ?? fail(409, "INVALID_TRANSITION", "Status kunjungan sudah berubah. Muat ulang halaman.");
  need(c.user, t.roles, e.unit_id);
  if (t.to === "KONSULTASI" && e.doctor_id !== c.user.id) {
    if (!text(c.body.reason)) fail(422, "REASON_REQUIRED", "Kunjungan ini milik dokter lain. Tulis alasan mengambil alih.");
    e.doctor_id = c.user.id;
    audit(c, "encounter.takeover", e.queue_no);
  }
  if (t.reason && !text(c.body.reason)) fail(422, "REASON_REQUIRED", "Tulis alasannya.");
  if (t.to === "MENUNGGU_DOKTER") e.triage_skipped_reason = text(c.body.reason);
  e.status = t.to;
  audit(c, `encounter.${t.to.toLowerCase()}`, e.queue_no);
  return toEncounter(c, e);
});
on("POST", "/encounters/{}/consents", (c) => {
  const e = encounterOf(c, c.params[0], ["registration", ...CLINICAL]);
  const { status, given_by, relationship, text_version } = c.body as unknown as DbEncounter["consents"][number];
  if (!text(given_by)) fail(422, "INVALID", "Tulis nama pemberi persetujuan.");
  e.consents.push({ status, given_by, relationship, text_version, at: now() });
  if (status === "granted") track(c.db, e, "scribe.soap", "consented");
  audit(c, `consent.${status}`, e.queue_no);
  return toEncounter(c, e);
});
on("PUT", "/encounters/{}/triage", (c) => {
  const e = encounterOf(c, c.params[0], ["nurse"]);
  if (e.status !== "TRIASE") fail(409, "INVALID_TRANSITION", "Triase kunjungan ini sudah selesai.");
  e.triage = { ...(c.body as unknown as Triage), confirmed_at: null, confirmed_by: null };
  return toEncounter(c, e);
});
on("POST", "/encounters/{}/triage/confirm", (c) => {
  const e = encounterOf(c, c.params[0], ["nurse"]);
  const t = e.triage;
  if (e.status !== "TRIASE" || !t) return fail(409, "INVALID_TRANSITION", "Triase kunjungan ini sudah selesai.");
  if (!t.chief_complaint?.value.trim()) fail(422, "INVALID", "Keluhan utama wajib diisi.");
  const bad = Object.values(t.vitals).some((v) => v.needs_confirmation) || t.chief_complaint?.needs_confirmation;
  if (bad) fail(422, "INVALID", "Masih ada isian yang perlu dikonfirmasi.");
  t.confirmed_at = now(); t.confirmed_by = c.user.full_name;
  const p = find(c.db.patients, e.patient_id);
  if (t.allergy_status === "present") {
    p.allergy_status = "present";
    for (const a of t.allergies) if (!p.allergies.some((x) => x.substance.toLowerCase() === a.substance.toLowerCase()))
      p.allergies.push({ id: newId("alg"), ...a, recorded_at: localDate(), recorded_by: c.user.full_name });
  } else if (t.allergy_status === "none" && !p.allergies.length) p.allergy_status = "none";   // alergi lama tidak pernah terhapus dari sini
  e.status = "MENUNGGU_DOKTER";
  if (c.db.recordings.some((r) => r.encounter_id === e.id && r.purpose === "triage")) track(c.db, e, "scribe.triage", "saved");
  audit(c, "triage.confirm", e.queue_no);
  return toEncounter(c, e);
});

on("POST", "/encounters/{}/recordings", (c) => {
  const purpose = c.body.purpose === "triage" ? "triage" as const : "consultation" as const;
  const e = purpose === "triage" ? encounterOf(c, c.params[0], ["nurse"]) : ownEncounter(c, c.params[0]);
  needFeature(c.db, e.unit_id, purpose === "triage" ? "scribe.triage" : "scribe.soap");
  if (e.status !== (purpose === "triage" ? "TRIASE" : "KONSULTASI")) fail(409, "INVALID_TRANSITION", "Kunjungan ini tidak sedang di tahap tersebut.");
  if (e.consents.at(-1)?.status !== "granted") fail(409, "CONSENT_REQUIRED", "Rekaman butuh persetujuan pasien.");
  const p = find(c.db.patients, e.patient_id);
  const sc = p.allergies.some((a) => /amox|penis/i.test(a.substance)) ? SCENARIOS.alergi : SCENARIOS.umum;
  const r: DbRecording = { id: newId("rec"), encounter_id: e.id, purpose, status: "CREATED", completed_at: null, roles_at: null, roles: null,
    segments: purpose === "triage" ? TRIAGE_SEGMENTS : sc.segments, soap: purpose === "triage" ? null : sc.soap };
  c.db.recordings.push(r);
  if (purpose === "triage") track(c.db, e, "scribe.triage", "started");
  audit(c, "recording.create", e.queue_no);
  return { id: r.id, purpose, status: r.status };
});
function recordingOf(c: Ctx) {
  const r = find(c.db.recordings, c.params[0]);
  const e = r.purpose === "triage" ? encounterOf(c, r.encounter_id, ["nurse"]) : ownEncounter(c, r.encounter_id);
  return { r, e };
}
on("POST", "/recordings/{}/complete", (c) => {
  const { r, e } = recordingOf(c);
  if (r.completed_at == null) {
    r.completed_at = Date.now(); r.status = "VERIFIED";
    if (r.purpose === "consultation") { e.recording_id = r.id; track(c.db, e, "scribe.soap", "recorded"); }
  }
  return jobOf(r);
});
on("GET", "/recordings/{}/transcript", (c) => {
  const { r } = recordingOf(c);
  if (BEFORE.includes(jobStatus(r))) fail(409, "NOT_READY", "Transkrip belum selesai.");
  return { segments: r.segments, suggested_roles: ROLES, confirmed_roles: r.roles };
});
on("GET", "/recordings/{}/triage-draft", (c) => {
  const { r } = recordingOf(c);
  return jobStatus(r) === "READY_FOR_REVIEW" ? triageDraft() : fail(409, "NOT_READY", "Isian belum selesai.");
});
on("PATCH", "/recordings/{}/speakers", (c) => {
  const { r } = recordingOf(c);
  const roles = c.body.roles as Record<string, SpeakerRole>;
  if (!Object.values(roles).includes("dokter")) fail(422, "INVALID", "Tandai pembicara yang menjadi dokter.");
  if (r.roles_at == null) { r.roles = roles; r.roles_at = Date.now(); audit(c, "transcript.confirm_speakers", r.id); }
  return jobOf(r);
});
on("GET", "/ai/jobs/{}", (c) => jobOf(recordingOf(c).r));

on("POST", "/encounters/{}/notes", (c) => {
  const e = ownEncounter(c, c.params[0]);
  if (e.note_id) return withFindings(c.db, find(c.db.notes, e.note_id));
  if (e.status !== "KONSULTASI") fail(409, "INVALID_TRANSITION", "Mulai konsultasi dulu.");
  const soap = emptySoap();
  const cc = e.triage?.chief_complaint?.value;
  if (cc) soap.subjective.keluhan_utama = { label: "Keluhan utama", nilai: cc, source_type: "TRIAGE", source_id: "chief_complaint", bukti: "", bukti_valid: true, waktu: "", perlu_konfirmasi: false };
  soap.objective.tanda_vital = draftFor({ segments: [], soap: emptySoap() }, e.triage).objective.tanda_vital.map((i) => ({ ...i, bukti_valid: true }));
  const n = newNote(e.id, "MANUAL", soap);
  c.db.notes.push(n);
  e.note_id = n.id; e.status = "MENUNGGU_REVIEW";
  audit(c, "note.create", e.queue_no);
  return withFindings(c.db, n);
});
on("GET", "/notes/{}", (c) => withFindings(c.db, noteOf(c, c.params[0], false).note));
on("PATCH", "/notes/{}", (c) => {
  const { note, e } = noteOf(c, c.params[0], true);
  if (c.body.version !== note.version) fail(409, "NOTE_VERSION_CONFLICT", "Catatan ini sudah diubah di tab lain. Muat ulang sebelum menyimpan.");
  note.soap = attachEvidence(c.body.soap as Soap, c.db.recordings.find((r) => r.id === e.recording_id)?.segments ?? []);
  note.version++;
  return withFindings(c.db, note);
});
on("POST", "/safety-findings/{}/resolve", (c) => {
  const { note, e } = noteOf(c, text(c.body.note_id), true);
  const f = withFindings(c.db, note).findings.find((x) => x.id === decodeURIComponent(c.params[0])) ?? fail(404, "NOT_FOUND", "Temuan sudah tidak ada.");
  if (!f.bypassable) fail(409, "NOT_BYPASSABLE", "Temuan ini harus diperbaiki, tidak bisa dilewati.");
  const reason = text(c.body.reason);
  if (f.blocking && reason.length < 5) fail(422, "REASON_REQUIRED", "Tulis alasannya.");
  f.resolution = { reason, by: c.user.full_name, at: now() };
  audit(c, "safety.resolve", `${e.queue_no} ${f.rule}`);
  return note;
});
on("POST", "/notes/{}/approve", (c) => {
  const { note, e } = noteOf(c, c.params[0], true);
  if (c.body.version !== note.version) fail(409, "NOTE_VERSION_CONFLICT", "Catatan ini sudah diubah di tab lain. Muat ulang dulu.");
  if (c.body.password !== DEMO_PASSWORD) fail(403, "WRONG_PASSWORD", "Password salah.");
  withFindings(c.db, note);
  if (note.findings.some((f) => f.blocking && !f.resolution) || listItems(note.soap).some((i) => i.item.perlu_konfirmasi))
    fail(409, "NOTE_BLOCKED", "Masih ada isian atau peringatan yang harus diselesaikan.");
  Object.assign(note, { status: "APPROVED", approved_by: c.user.full_name, approved_at: now() });
  if (note.previous_id) Object.assign(find(c.db.notes, note.previous_id), { status: "AMENDED", next_id: note.id });
  e.status = "SELESAI";
  track(c.db, e, "core.records", "completed");
  if (note.origin === "AI") { track(c.db, e, "scribe.soap", "reviewed"); track(c.db, e, "scribe.soap", "approved"); }
  audit(c, "note.approve", e.queue_no);
  return note;
});
on("POST", "/notes/{}/amend", (c) => {
  const old = find(c.db.notes, c.params[0]);
  const e = ownEncounter(c, old.encounter_id);
  if (old.status !== "APPROVED") fail(409, "INVALID", "Hanya catatan yang sudah disetujui yang bisa dikoreksi.");
  const reason = text(c.body.reason);
  if (!reason) fail(422, "REASON_REQUIRED", "Tulis alasan koreksi.");
  const open = c.db.notes.find((n) => n.previous_id === old.id && n.status === "IN_REVIEW");
  if (open) return withFindings(c.db, open);
  const n = { ...newNote(e.id, old.origin, structuredClone(old.soap)), previous_id: old.id, amend_reason: reason };
  c.db.notes.push(n);
  e.note_id = n.id; e.status = "MENUNGGU_REVIEW";
  audit(c, "note.amend", e.queue_no);
  return withFindings(c.db, n);
});
on("POST", "/notes/{}/copied", (c) => {
  const { note, e } = noteOf(c, c.params[0], false);
  if (note.status !== "APPROVED") fail(409, "INVALID", "Hanya catatan yang disetujui yang bisa disalin.");
  note.copied_at = now();
  if (note.origin === "AI") track(c.db, e, "scribe.soap", "copied");
  audit(c, "note.copy", e.queue_no);
});
on("GET", "/notes/{}/copy-text", (c) => { const { note, e } = noteOf(c, c.params[0], false); return { text: documentBody(c.db, e, note, "soap", {}) }; });
on("POST", "/documents/{}/printed", (c) => { audit(c, "document.print", find(c.db.documents, c.params[0]).title); });
on("GET", "/encounters/{}/documents", (c) => { const e = encounterOf(c, c.params[0], ["doctor"]); return page(c.db.documents.filter((d) => d.encounter_id === e.id)); });
on("POST", "/encounters/{}/documents", (c) => {
  const e = ownEncounter(c, c.params[0]);
  const kind = c.body.kind as keyof typeof DOC_TITLES;
  if (kind === "sick_leave" || kind === "referral") needFeature(c.db, e.unit_id, "docs.letters");
  const n = c.db.notes.find((x) => x.id === e.note_id);
  if (n?.status !== "APPROVED") return fail(409, "INVALID", "Dokumen dibuat dari catatan yang sudah disetujui.");
  const d = { id: newId("doc"), kind, title: DOC_TITLES[kind], created_at: now(), created_by: c.user.full_name, encounter_id: e.id,
    body: documentBody(c.db, e, n, kind, (c.body.fields ?? {}) as Record<string, string | number>) };
  c.db.documents.push(d);
  if (kind === "sick_leave" || kind === "referral") track(c.db, e, "docs.letters", "printed");
  audit(c, "document.create", `${e.queue_no} ${kind}`);
  return d;
});

// ---------- admin RS ----------
on("GET", "/users", (c) => { need(c.user, ["facility_admin"]); return page(c.db.users.filter((u) => u.organization?.id === c.user.organization?.id).map(toAdminUser)); });
on("POST", "/users", (c) => {
  need(c.user, ["facility_admin"]);
  const { full_name, email, role, unit_id } = c.body as { full_name: string; email: string; role: Role; unit_id: string | null };
  const mail = text(email).toLowerCase();
  if (!text(full_name) || !mail.includes("@")) fail(422, "INVALID", "Isi nama dan email yang benar.");
  if (c.db.users.some((u) => u.email === mail)) fail(409, "EMAIL_USED", "Email ini sudah dipakai.");
  const facility = c.user.memberships[0].facility!;
  const unit = find(c.db.facilities, facility.id).units.find((u) => u.id === unit_id);
  const u: DbUser = { id: newId("u"), full_name: text(full_name), email: mail, status: "invited", mfa: false, last_login_at: null, platform_admin: false,
    organization: c.user.organization, memberships: [{ role, facility, unit: unit ? { id: unit.id, name: unit.name } : null }] };
  c.db.users.push(u);
  audit(c, "user.invite", mail);
  return toAdminUser(u);
});
on("PATCH", "/users/{}", (c) => {
  need(c.user, ["facility_admin"]);
  const u = find(c.db.users, c.params[0]);
  if (u.organization?.id !== c.user.organization?.id) deny();
  if (u.id === c.user.id) fail(409, "INVALID", "Anda tidak bisa menonaktifkan akun sendiri.");
  u.status = c.body.status as DbUser["status"];
  audit(c, `user.${u.status}`, u.email);
  return toAdminUser(u);
});
on("GET", "/audit-logs", (c) => { need(c.user, ["facility_admin", "auditor"]);
  return page(c.db.audit.filter((a) => a.facility_id === c.user.memberships[0].facility?.id).slice(0, 200)); });
on("GET", "/facilities/{}/features", (c) => facilityPackage(c.db, facilityOf(c, c.params[0]).id));
on("PATCH", "/units/{}/features", (c) => {
  const f = c.db.facilities.find((x) => x.units.some((u) => u.id === c.params[0])) ?? fail(404, "NOT_FOUND", "Poli tidak ditemukan.");
  facilityOf(c, f.id);
  const feature = c.body.feature as Feature;
  if (!grantsFor(c.db, c.params[0]).some((g) => g.feature === feature)) fail(403, "FEATURE_NOT_ENTITLED", "Fitur ini tidak termasuk paket.");
  const off = (c.db.disabled[c.params[0]] ?? []).filter((x) => x !== feature);
  c.db.disabled[c.params[0]] = c.body.enabled ? off : [...off, feature];
  audit(c, c.body.enabled ? "feature.enable" : "feature.disable", `${feature} ${find(f.units, c.params[0]).name}`);
  return facilityPackage(c.db, f.id);
});
on("GET", "/facilities/{}/usage", (c) => usageOf(c.db, c.query, facilityOf(c, c.params[0]).id, false));
on("GET", "/facilities/{}/security", (c) => securityOf(c.db, facilityOf(c, c.params[0]).id));
on("PATCH", "/security-alerts/{}", (c) => {
  const a = find(c.db.alerts, c.params[0]);
  if (!c.user.platform_admin) { if (!a.facility) deny(); facilityOf(c, a.facility!.id); }
  const { status, note } = c.body as Pick<SecurityAlert, "status" | "note">;
  if (["resolved", "not_an_issue"].includes(status) && !text(note)) fail(422, "REASON_REQUIRED", "Tulis alasan penutupan.");
  Object.assign(a, { status, note: text(note) || a.note });
  audit(c, `security.${status}`, a.title);
  return a;
});

// ---------- admin aplikasi (developer) ----------
on("GET", "/admin/catalog", (c) => { needPlatform(c.user);
  return page([...ALWAYS, ...RELEASED, ...PLANNED].map((feature): CatalogItem => ({ feature, released: !PLANNED.includes(feature), always_on: ALWAYS.includes(feature) }))); });
on("GET", "/admin/facilities", (c) => { needPlatform(c.user);
  return page(c.db.facilities.map((f) => ({ id: f.id, name: f.name, organization: f.organization, units: f.units.map((u) => ({ id: u.id, name: u.name })) }))); });
on("GET", "/admin/entitlements", (c) => { needPlatform(c.user); return page(c.db.entitlements.map((e) => toEntitlement(c.db, e))); });
on("POST", "/admin/entitlements", (c) => {
  needPlatform(c.user);
  const b = c.body as unknown as DbEntitlement;
  if (!RELEASED.includes(b.feature)) fail(409, "FEATURE_NOT_RELEASED", "Fitur ini belum lolos rilis, jadi belum bisa dibuka.");
  if (!text(b.reason)) fail(422, "REASON_REQUIRED", "Tulis alasan membuka fitur.");
  if (!b.ends_on || b.ends_on < b.starts_on) fail(422, "INVALID", "Tanggal akhir harus setelah tanggal mulai.");
  const f = find(c.db.facilities, b.facility_id);
  if (b.unit_id) find(f.units, b.unit_id);
  const e: DbEntitlement = { id: newId("ent"), feature: b.feature, facility_id: f.id, unit_id: b.unit_id || null, starts_on: b.starts_on, ends_on: b.ends_on,
    reason: text(b.reason), contract_no: text(b.contract_no) || null, revoked: false };
  c.db.entitlements.push(e);
  audit(c, "entitlement.grant", `${b.feature} ${f.name}`);
  return toEntitlement(c.db, e);
});
on("PATCH", "/admin/entitlements/{}", (c) => {
  needPlatform(c.user);
  const e = find(c.db.entitlements, c.params[0]);
  if (!text(c.body.reason)) fail(422, "REASON_REQUIRED", "Tulis alasannya.");
  if (c.body.revoked) e.revoked = true;
  if (c.body.ends_on) e.ends_on = String(c.body.ends_on);
  e.reason = text(c.body.reason);
  audit(c, c.body.revoked ? "entitlement.revoke" : "entitlement.extend", `${e.feature} ${find(c.db.facilities, e.facility_id).name}`);
  return toEntitlement(c.db, e);
});
on("GET", "/admin/usage", (c) => { needPlatform(c.user); return usageOf(c.db, c.query, c.query.get("facility_id"), true); });
on("GET", "/admin/security", (c) => { needPlatform(c.user); return securityOf(c.db, null); });

function login(db: Db, body: Record<string, unknown>): Me {
  const user = db.users.find((u) => u.email === text(body.email).toLowerCase());
  if (!user || user.status !== "active" || body.password !== DEMO_PASSWORD) {
    if (user) audit({ db, user }, "auth.login", user.email, "denied");
    saveDb(db);
    return fail(401, "INVALID_CREDENTIALS", "Email atau password salah.");
  }
  user.last_login_at = now();
  setSession(user.id);
  audit({ db, user }, "auth.login", user.email);
  saveDb(db);
  return meOf(user);
}

export async function handle(method: string, url: string, body: unknown = {}): Promise<unknown> {
  await new Promise((r) => setTimeout(r, 60));
  const [path, qs] = url.split("?");
  const db = loadDb();
  if (method === "POST" && path === "/auth/login") return structuredClone(login(db, body as Record<string, unknown>));
  const user = db.users.find((u) => u.id === getSession() && u.status === "active");
  if (!user) return fail(401, "NOT_AUTHENTICATED", "Silakan masuk dulu.");
  runWorkers(db);
  const route = routes.find(([m, re]) => m === method && re.test(path)) ?? fail(404, "NOT_FOUND", "Alamat tidak ditemukan.");
  try {
    const result = route[2]({ db, user, params: route[1].exec(path)!.slice(1), query: new URLSearchParams(qs), body: structuredClone(body ?? {}) as Record<string, unknown> });
    saveDb(db);
    return result === undefined ? null : structuredClone(result);
  } catch (e) {
    if (e instanceof ApiError && e.status === 403) {   // penolakan dicatat, perubahan lain pada db dibuang
      const clean = loadDb();
      audit({ db: clean, user }, `${method} ${path.split("/")[1]}`, e.code, "denied");
      saveDb(clean);
    }
    throw e;
  }
}
