/* Kontrak API R1 dari sisi web (MTS v0.5 bagian 14). Penjelasannya di docs/KONTRAK_API.md.
   Setelah server menerbitkan OpenAPI, tipe di sini diganti hasil generate. */

export type Role =
  | "organization_admin" | "facility_admin" | "manager" | "auditor" | "registration" | "nurse"
  | "doctor" | "medical_records" | "pharmacist" | "lab_radiology" | "billing" | "other_clinician";

export interface Ref { id: string; name: string }
export interface Membership { role: Role; facility: Ref | null; unit: Ref | null }

export interface Me {
  user: { id: string; full_name: string; email: string };
  organization: Ref | null;
  mfa: "ok" | "verify" | "enroll";   // selain "ok", server menolak semua alamat di luar /auth
  platform_admin: boolean;           // admin aplikasi/developer Medasst; tidak punya akses isi klinis
  memberships: Membership[];
  csrf_token: string;
}

export interface MfaSetup { secret: string; otpauth_uri: string; qr_svg: string }
export interface AuthSession { id: string; created_at: string; last_seen_at: string; ip: string; user_agent: string; current: boolean }

export interface Page<T> { items: T[]; next_cursor: string | null }

export type Feature =
  | "core.records" | "core.safety" | "core.audit" | "core.export"
  | "scribe.triage" | "scribe.soap" | "docs.letters"
  | "templates.specialty" | "intelligence.timeline" | "analytics.operational" | "workflow.automation"
  | "scribe.live" | "org.multifacility" | "integration.simrs" | "integration.sso";

// ---------- pasien ----------
export type Sex = "female" | "male";
export type AllergyStatus = "unknown" | "none" | "present";   // "belum diketahui" berbeda dari "tidak ada"
export interface Allergy { id: string; substance: string; reaction: string; recorded_at: string; recorded_by: string }
export interface Patient {
  id: string; mrn: string; full_name: string; birth_date: string; sex: Sex;
  nik_masked: string | null; phone: string | null; address: string | null;
  allergy_status: AllergyStatus | null;   // null = role ini tidak boleh melihat, bukan "tidak ada"
  allergies: Allergy[];
}
export interface PatientInput {
  full_name: string; birth_date: string; sex: Sex; nik?: string; phone?: string; address?: string;
  duplicate_confirmed?: boolean;
}
export interface HistoryItem { encounter_id: string; date: string; unit: string; doctor: string; diagnoses: string[]; medications: string[] }

// ---------- kunjungan ----------
export type EncounterStatus =
  | "TERDAFTAR" | "MENUNGGU_TRIASE" | "TRIASE" | "MENUNGGU_DOKTER" | "KONSULTASI" | "MENUNGGU_REVIEW"
  | "SELESAI" | "BATAL" | "DITUNDA";
export type ConsentStatus = "granted" | "refused" | "withdrawn";
export interface Consent { status: ConsentStatus; given_by: string; relationship: string; text_version: string; at: string }
export interface EncounterSummary {
  id: string; queue_no: string; status: EncounterStatus; registered_at: string;
  patient: Pick<Patient, "id" | "mrn" | "full_name" | "birth_date" | "sex">;
  unit: Ref; doctor: { id: string; full_name: string }; payer: string;
  consent: ConsentStatus | null;
  ai_status: JobStatus | null;       // terpisah dari status kunjungan
}
export interface Encounter extends EncounterSummary {
  consents: Consent[]; triage: Triage | null; recording_id: string | null; job_id: string | null; note_id: string | null;
  triage_skipped_reason: string | null; held_from?: EncounterStatus | null; occurred_at?: string | null;
}
export interface EncounterInput {
  patient_id: string; unit_id: string; doctor_id: string; payer: string;
  occurred_at?: string;              // dari formulir kertas saat sistem mati
  consent?: { status: "granted" | "refused"; given_by: string; relationship: string; text_version: string };
}

// ---------- triase ----------
export type VitalKey =
  | "systolic" | "diastolic" | "pulse" | "temperature" | "respiratory_rate" | "spo2"
  | "weight" | "height" | "glucose" | "pain";
export type FieldSource = "AI" | "MANUAL";
export interface TriageField<T> { value: T; source: FieldSource; quote?: string | null; needs_confirmation?: boolean }
export interface Triage {
  vitals: Partial<Record<VitalKey, TriageField<number>>>;   // satuan tetap per isian, lihat lib/vitals.ts
  chief_complaint: TriageField<string> | null;
  notes: string;
  allergy_status: AllergyStatus;
  allergies: { substance: string; reaction: string }[];
  confirmed_at: string | null; confirmed_by: string | null;
}

// ---------- rekaman dan pekerjaan AI ----------
export type JobStatus =
  | "QUEUED" | "TRANSCRIBING" | "AWAITING_SPEAKERS" | "DEIDENTIFYING" | "EXTRACTING" | "DRAFTING" | "VALIDATING"
  | "READY_FOR_REVIEW" | "FAILED" | "CANCELLED" | "EXPIRED";
export interface Job { id: string; encounter_id: string; status: JobStatus; error_code: string | null; retryable: boolean; recording_id: string; attempts: number }
export interface Recording { id: string; purpose: "triage" | "consultation"; status: "CREATED" | "UPLOADING" | "UPLOADED" | "VERIFIED" | "DELETED"; received?: number[] }
export type SpeakerRole = "dokter" | "pasien" | "pendamping" | "perawat" | "lainnya" | "SPEAKER_UNKNOWN";
export interface Segment { id: string; speaker: string; text: string; start_ms: number | null; end_ms: number | null }
export interface Transcript {
  segments: Segment[];
  suggested_roles: Record<string, SpeakerRole>;
  confirmed_roles: Record<string, SpeakerRole> | null;      // null = belum dikonfirmasi, SOAP belum boleh dibuat
}

// ---------- catatan. Isi SOAP memakai skema prototipe (medasst/schemas.py) ----------
export interface Sumber {
  source_type: "TRANSCRIPT_SEGMENT" | "TRIAGE" | "MANUAL"; source_id: string; bukti: string;
  bukti_valid: boolean | null; waktu: string; perlu_konfirmasi: boolean;
  diubah_dokter?: boolean;
}
export interface Isian extends Sumber { label: string; nilai: string }
export interface Diagnosis extends Sumber {
  nama: string; jenis: "kerja" | "banding"; diucapkan_dokter: boolean; icd10_kode: string; icd10_nama: string;
}
export interface Resep extends Sumber {
  nama_obat: string; kekuatan: string | null; dosis: string | null; frekuensi: string | null; rute: string | null;
  durasi: string | null; jumlah: string | null; instruksi: string | null;
}
export interface Order extends Sumber { pemeriksaan: string; alasan: string | null }
export type AnyItem = Isian | Diagnosis | Resep | Order;
export interface Soap {
  subjective: {
    keluhan_utama: Isian | null; riwayat_penyakit_sekarang: Isian[]; riwayat_penyakit_dahulu: Isian[];
    riwayat_obat: Isian[]; alergi: Isian[]; riwayat_keluarga_sosial: Isian[];
  };
  objective: { tanda_vital: Isian[]; pemeriksaan_fisik: Isian[] };
  assessment: { diagnosis: Diagnosis[] };
  plan: {
    resep: Resep[]; order_lab_penunjang: Order[]; tindakan: Isian[]; edukasi: Isian[]; tindak_lanjut: Isian[];
    rujukan: Isian | null;
  };
  bagian_tidak_jelas: string[]; ringkasan_singkat: string;
}
export type NoteStatus = "DRAFT" | "IN_REVIEW" | "APPROVED" | "AMENDED" | "VOIDED";
export interface Finding {
  id: string; rule: string; title?: string; severity: "info" | "warning" | "high" | "critical"; path: string; message: string;
  blocking: boolean; bypassable: boolean;
  resolution: { reason: string; by: string; at: string } | null;
}
export interface Note {
  id: string; encounter_id: string; status: NoteStatus; version: number; origin: "AI" | "MANUAL";
  soap: Soap; findings: Finding[];
  approved_by: string | null; approved_at: string | null; void_reason: string | null;
  ai_suggestion?: Soap | null;       // draf AI yang selesai setelah dokter menulis sendiri
  simrs_outdated: boolean;           // versi sebelum koreksi sudah disalin, versi ini belum
  copied_at: string | null;          // terakhir disalin untuk SIMRS
  amend_reason: string | null; previous_id: string | null; next_id: string | null;
}

export type DocumentKind = "sick_leave" | "referral" | "prescription" | "soap";
export interface ClinicalDocument { id: string; kind: DocumentKind; created_at: string; created_by: string; body: string; title: string }

// ---------- admin ----------
export interface AdminUser {
  id: string; full_name: string; email: string; status: "invited" | "active" | "disabled";
  mfa: boolean; last_login_at: string | null; roles: { id: string; role: Role; facility: Ref | null; unit: Ref | null }[];
}
export interface Schedule { id: string; unit_id: string; doctor_id: string; weekday: number; starts: string; ends: string }   // 1 = Senin
export interface Unit { id: string; name: string; status: "active" | "inactive"; doctors: { id: string; full_name: string; schedule: string }[] }
export interface Facility { id: string; name: string; consent_text: string; consent_version: string; audio_days: number; transcript_days: number }

export type EntitlementState = "active" | "expiring" | "grace" | "expired" | "scheduled" | "revoked";
export interface Entitlement {
  id: string; feature: Feature; organization: Ref; facility: Ref | null; unit: Ref | null;   // null = semua fasilitas atau semua poli
  starts_on: string; ends_on: string; state: EntitlementState; days_left: number;
  reason: string; contract_no: string | null;
}
export interface FacilityFeature {
  feature: Feature; ends_on: string; days_left: number; state: EntitlementState;
  units: { unit: Ref; enabled: boolean }[];
}
export interface FacilityPackage { features: FacilityFeature[]; quota: { used: number; limit: number | null } }     // null = tanpa batas
export interface CatalogItem { feature: Feature; released: boolean; always_on: boolean }

/** Jumlah 1 sampai 4 dikirim server sebagai "<5" supaya pasien tidak bisa dikenali dari angka kecil (MTS 10.6).
    "*" berarti 5 atau lebih, tetapi ditutup supaya "<5" di dekatnya tidak bisa dihitung dari jumlahnya. */
export type Count = number | "<5" | "*";
export interface UsageStage { key: string; label: string; count: Count }
export interface UsageFeature { feature: Feature; stages: UsageStage[] }
export interface Usage {
  updated_at: string; active_users: Count; registered: Count; completed: Count;
  review_minutes: number | null; edited_percent: number | null; failed_jobs: Count;
  features: UsageFeature[]; daily: { date: string; count: Count }[];
  by_unit: { unit: Ref; facility: Ref; encounters: Count; ai_notes: Count; failed: Count; cost_idr?: number | null; cost_usd?: number }[];
  cost_usd?: number;                 // hanya untuk admin aplikasi
  cost_idr?: number | null;          // null bila kurs belum diisi di server
  cost_per_encounter_usd?: number | null;
  errors?: { code: string; stage?: JobStatus; reason?: string; count: number }[];     // stage untuk admin aplikasi, reason untuk RS
  // Hanya dari server sebenarnya.
  recordings?: Count; ai_notes?: Count; processing_minutes?: number | null;
  traffic?: { by_hour: Count[]; by_weekday: Count[] };
  highlights?: string[]; recommendations?: { action: string; basis: string }[];
}
export interface Report { id: string; status: string; filename: string; download_url: string; expires_at: string }
export interface AuditEntry { id: string; at: string; actor: string; role: string; action: string; target: string; result: "ok" | "denied" | "failed" }
export interface SecurityAlert {
  id: string; at: string; severity: "SEV-1" | "SEV-2" | "SEV-3" | "SEV-4"; title: string; facility: Ref | null;
  status: "new" | "checking" | "resolved" | "not_an_issue"; note: string | null;
}
export interface Security { failed_logins: number; denied: number; without_mfa: number; role_changes: number; indicators?: { key: string; label: string; count: number }[]; alerts: SecurityAlert[] }

export interface ApiErrorBody { error: { code: string; message: string; fields?: Record<string, unknown>; correlation_id?: string } }
