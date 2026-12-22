import { beforeEach, describe, expect, it } from "vitest";
import type { Encounter, FacilityPackage, Note, Page, EncounterSummary, Usage } from "../types";
import { resetDb, setSession } from "./db";
import { handle } from "./server";

const as = (mail: string) => handle("POST", "/auth/login", { email: `${mail}@contoh.id`, password: "demo1234" });
const code = (p: Promise<unknown>) => p.then(() => "ok", (e: { code: string }) => e.code);
beforeEach(() => { resetDb(); setSession(null); });

describe("izin", () => {
  it("menolak tanpa sesi", async () => expect(await code(handle("GET", "/patients"))).toBe("NOT_AUTHENTICATED"));
  it("menyembunyikan isi klinis dari pendaftaran", async () => {
    await as("pendaftaran");
    expect(await handle("GET", "/encounters/enc-2")).toMatchObject({ triage: null, note_id: null });
    expect(await code(handle("GET", "/notes/note-2"))).toBe("FORBIDDEN");
  });
  it("melarang admin RS dan developer membaca pasien", async () => {
    for (const u of ["admin", "developer"]) { await as(u); expect(await code(handle("GET", "/patients/pat-1"))).toBe("FORBIDDEN"); }
  });
  it("melarang perawat membaca catatan yang belum disetujui", async () => {
    await as("perawat");
    expect(await code(handle("GET", "/notes/note-2"))).toBe("FORBIDDEN");
    expect(await code(handle("GET", "/notes/note-1"))).toBe("ok");
  });
  it("melarang admin RS melihat RS lain dan biaya", async () => {
    await as("admin");
    expect(await code(handle("GET", "/facilities/fac-klinik/usage"))).toBe("FORBIDDEN");
    expect(await handle("GET", "/facilities/fac-rs/usage") as Usage).not.toHaveProperty("cost_idr");
  });
});

describe("alur", () => {
  it("tidak memberi data alergi ke pendaftaran, dan tidak meloloskan NIK yang sama", async () => {
    await as("pendaftaran");
    expect(await handle("GET", "/patients/pat-2")).toMatchObject({ allergy_status: null, allergies: [] });
    const b = { full_name: "Orang Lain", birth_date: "1980-01-01", sex: "male", nik: "3273010000000003", duplicate_confirmed: true };
    expect(await code(handle("POST", "/patients", b))).toBe("DUPLICATE_NIK");
  });
  it("mendeteksi pasien yang mungkin sama", async () => {
    await as("pendaftaran");
    const b = { full_name: "siti rahmawati", birth_date: "1992-05-14", sex: "female" };
    expect(await code(handle("POST", "/patients", b))).toBe("POSSIBLE_DUPLICATE");
    expect(await code(handle("POST", "/patients", { ...b, duplicate_confirmed: true }))).toBe("ok");
  });
  it("menolak rekaman tanpa persetujuan aktif", async () => {
    await as("dokter");
    await handle("POST", "/encounters/enc-3/transitions", { to: "KONSULTASI" });
    await handle("POST", "/encounters/enc-3/consents", { status: "withdrawn", given_by: "Siti", relationship: "Pasien sendiri", text_version: "v1" });
    expect(await code(handle("POST", "/encounters/enc-3/recordings", { purpose: "consultation" }))).toBe("CONSENT_REQUIRED");
  });
  it("menolak rekaman di poli tanpa hak fitur, tetapi isian manual tetap bisa", async () => {
    await as("dokter.anak");
    await handle("POST", "/encounters/enc-5/transitions", { to: "KONSULTASI" });
    expect(await code(handle("POST", "/encounters/enc-5/recordings", { purpose: "consultation" }))).toBe("FEATURE_NOT_ENTITLED");
    expect(await code(handle("POST", "/encounters/enc-5/notes"))).toBe("ok");
  });
  it("menahan persetujuan sampai pemblokir selesai, lalu mengunci catatan", async () => {
    await as("dokter");
    let n = await handle("GET", "/notes/note-2") as Note;
    const approve = () => handle("POST", "/notes/note-2/approve", { version: n.version, password: "demo1234" });
    expect(await code(approve())).toBe("NOTE_BLOCKED");
    const [noEvidence, allergy] = ["SAF-001", "SAF-004"].map((r) => n.findings.find((f) => f.rule === r)!);
    expect(await code(handle("POST", `/safety-findings/${encodeURIComponent(noEvidence.id)}/resolve`, { note_id: n.id, reason: "alasan panjang" }))).toBe("NOT_BYPASSABLE");
    n.soap.subjective.riwayat_penyakit_sekarang.pop();
    n = await handle("PATCH", "/notes/note-2", { version: n.version, soap: n.soap }) as Note;
    expect(await code(handle("PATCH", "/notes/note-2", { version: n.version - 1, soap: n.soap }))).toBe("NOTE_VERSION_CONFLICT");
    await handle("POST", `/safety-findings/${encodeURIComponent(allergy.id)}/resolve`, { note_id: n.id, reason: "alasan panjang" });
    expect(await code(approve())).toBe("ok");
    expect(await code(handle("PATCH", "/notes/note-2", { version: n.version, soap: n.soap }))).toBe("NOTE_LOCKED");
    const amended = await handle("POST", "/notes/note-2/amend", { reason: "salah ketik" }) as Note;
    expect(amended).toMatchObject({ previous_id: "note-2", status: "IN_REVIEW" });
    expect((await handle("GET", "/encounters/enc-2") as Encounter).note_id).toBe(amended.id);
  });
});

describe("hak fitur", () => {
  it("admin RS hanya bisa mengatur fitur dalam paketnya", async () => {
    await as("admin");
    const p = await handle("PATCH", "/units/unit-umum/features", { feature: "scribe.soap", enabled: false }) as FacilityPackage;
    expect(p.features.find((f) => f.feature === "scribe.soap")!.units[0].enabled).toBe(false);
    expect(await code(handle("PATCH", "/units/unit-anak/features", { feature: "scribe.soap", enabled: true }))).toBe("FEATURE_NOT_ENTITLED");
    expect(await code(handle("POST", "/admin/entitlements", {}))).toBe("FORBIDDEN");
  });
  it("developer tidak bisa membuka fitur yang belum rilis", async () => {
    await as("developer");
    expect(await code(handle("POST", "/admin/entitlements", { feature: "scribe.live", facility_id: "fac-rs", unit_id: null, starts_on: "2026-01-01", ends_on: "2030-01-01", reason: "coba" }))).toBe("FEATURE_NOT_RELEASED");
  });
});

it("papan antrean hanya memuat kunjungan hari ini di fasilitas sendiri", async () => {
  await as("pendaftaran");
  expect((await handle("GET", "/encounters") as Page<EncounterSummary>).items).toHaveLength(5);
});
