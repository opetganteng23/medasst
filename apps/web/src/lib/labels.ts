import type { ConsentStatus, Count, EncounterStatus, Feature, JobStatus, Role } from "../api/types";

export const ROLE: Record<Role | "platform_admin", string> = {
  organization_admin: "Admin organisasi", facility_admin: "Admin RS", manager: "Manajer", auditor: "Auditor", registration: "Pendaftaran",
  nurse: "Perawat", doctor: "Dokter", medical_records: "Rekam medis", pharmacist: "Farmasi", lab_radiology: "Lab dan radiologi",
  billing: "Kasir", other_clinician: "Tenaga kesehatan lain", platform_admin: "Developer",
};
export const STATUS: Record<EncounterStatus, string> = {
  TERDAFTAR: "Terdaftar", MENUNGGU_TRIASE: "Menunggu triase", TRIASE: "Sedang triase", MENUNGGU_DOKTER: "Menunggu dokter",
  KONSULTASI: "Konsultasi", MENUNGGU_REVIEW: "Menunggu persetujuan", SELESAI: "Selesai", BATAL: "Batal", DITUNDA: "Ditunda",
};
export const JOB: Record<JobStatus, string> = {
  QUEUED: "Menunggu giliran", TRANSCRIBING: "Membuat transkrip", AWAITING_SPEAKERS: "Menunggu konfirmasi pembicara",
  DEIDENTIFYING: "Menyamarkan identitas", EXTRACTING: "Memilah isi percakapan", DRAFTING: "Menyusun SOAP", VALIDATING: "Memeriksa draf",
  READY_FOR_REVIEW: "Draf siap diperiksa", FAILED: "Gagal", CANCELLED: "Dibatalkan", EXPIRED: "Kedaluwarsa",
};
export const CONSENT: Record<ConsentStatus, string> = { granted: "Setuju direkam", refused: "Menolak direkam", withdrawn: "Persetujuan dicabut" };
export const FEATURE: Record<Feature, string> = {
  "core.records": "Pasien, kunjungan, dan isian manual", "core.safety": "Peringatan keselamatan", "core.audit": "Log aktivitas",
  "core.export": "Ekspor data klinik", "scribe.triage": "Triase dengan suara", "scribe.soap": "Konsultasi menjadi draf SOAP",
  "docs.letters": "Surat sakit dan rujukan", "templates.specialty": "Templat bidang khusus", "intelligence.timeline": "Timeline dan ringkasan pasien",
  "analytics.operational": "Analytics klinis dan operasional", "workflow.automation": "Tugas dan pengingat", "scribe.live": "Transkrip langsung",
  "org.multifacility": "Banyak cabang", "integration.simrs": "Koneksi SIMRS", "integration.sso": "SSO",
};

const fmt = (o: Intl.DateTimeFormatOptions) => (iso: string) => new Intl.DateTimeFormat("id-ID", o).format(new Date(iso.length === 10 ? `${iso}T00:00` : iso));
export const date = fmt({ day: "numeric", month: "short", year: "numeric" });
export const time = fmt({ hour: "2-digit", minute: "2-digit" });
export const dateTime = fmt({ day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
/** "*" dari server berarti 5 atau lebih yang nilainya ditutup. */
export const countText = (n: Count) => (n === "*" ? "5+" : typeof n === "number" ? n.toLocaleString("id-ID") : n);
export const usd = (n: number) => `US$ ${n.toLocaleString("id-ID", { maximumFractionDigits: n < 1 ? 3 : 2 })}`;
export const cost = (x: { cost_idr?: number | null; cost_usd?: number }) => x.cost_idr != null ? rupiah(x.cost_idr) : usd(x.cost_usd ?? 0);
export const rupiah = (n: number) => new Intl.NumberFormat("id-ID", { style: "currency", currency: "IDR", maximumFractionDigits: 0 }).format(n);
export const daysAgo = (n: number) => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000 - n * 86400000).toISOString().slice(0, 10); };
export const today = () => daysAgo(0);
export function age(birth: string): string {
  const [y, m, d] = birth.split("-").map(Number), n = new Date();
  const months = (n.getFullYear() - y) * 12 + n.getMonth() + 1 - m - (n.getDate() < d ? 1 : 0);
  return months < 24 ? `${months} bulan` : `${Math.floor(months / 12)} tahun`;
}
export const person = (p: { sex: string; birth_date: string }) => `${p.sex === "female" ? "Perempuan" : "Laki-laki"}, ${age(p.birth_date)}`;
