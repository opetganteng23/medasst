/* Aturan keselamatan untuk server tiruan, disalin sederhana dari medasst/validators.py dan evidence.py.
   Di aplikasi sebenarnya pemeriksaan ini berjalan di server; browser hanya menampilkan hasilnya. */
import type { AllergyStatus, AnyItem, Finding, Segment, Soap, Triage } from "../api/types";
import { itemTitle, listItems } from "./soap";

const norm = (t: string) => ` ${(t.normalize("NFKC").toLowerCase().match(/[\p{L}\p{N}_]+/gu) ?? []).join(" ")} `;
const mmss = (ms: number | null) =>
  ms == null ? "" : `${String(Math.floor(ms / 60000)).padStart(2, "0")}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;

export function attachEvidence(soap: Soap, segments: Segment[]): Soap {
  const copy = structuredClone(soap);
  for (const { item } of listItems(copy)) {
    if (item.source_type === "MANUAL") Object.assign(item, { source_id: "", bukti: "", bukti_valid: null, waktu: "" });
    else if (item.source_type === "TRIAGE") Object.assign(item, { bukti_valid: true, waktu: "" });
    else {
      const quote = norm(item.bukti);
      const seg = quote.trim() ? segments.find((s) => norm(s.text).includes(quote)) : undefined;
      Object.assign(item, { bukti_valid: !!seg, source_id: seg?.id ?? item.source_id, waktu: mmss(seg?.start_ms ?? null) });
    }
  }
  return copy;
}

const PENICILLIN = ["amoxicillin", "amoksisilin", "ampicillin", "ampisilin", "penicillin", "penisilin", "co-amoxiclav"];
const NSAID = ["ibuprofen", "asam mefenamat", "diklofenak", "diclofenac", "aspirin", "ketoprofen", "meloxicam"];
const conflicts = (drug: string, substance: string) => {
  const d = drug.toLowerCase(), s = substance.toLowerCase();
  return (s.length > 3 && d.includes(s)) || [PENICILLIN, NSAID].some((g) => g.some((x) => s.includes(x)) && g.some((x) => d.includes(x)));
};

interface Context { triage: Triage | null; allergy_status: AllergyStatus; allergies: { substance: string }[] }

export function checkSoap(soap: Soap, ctx: Context): Omit<Finding, "resolution">[] {
  const out: Omit<Finding, "resolution">[] = [];
  const add = (rule: string, severity: Finding["severity"], path: string, item: AnyItem | null, message: string, blocking: boolean, bypassable = true) =>
    out.push({ id: `${rule}|${path}|${item ? itemTitle(item) : ""}`, rule, severity, path, message, blocking, bypassable });

  const seen = new Set<string>();
  for (const { path, item } of listItems(soap)) {
    if (item.source_type !== "MANUAL" && !item.bukti_valid)
      add("SAF-001", "high", path, item, `${itemTitle(item)}: buktinya tidak ditemukan di transkrip. Hapus, atau tandai sebagai isian manual.`, true, false);
    if ("icd10_kode" in item) {
      if (!item.diucapkan_dokter) add("SAF-002", "high", path, item, `Diagnosis "${item.nama}" tidak diucapkan dokter. Konfirmasi dulu.`, true);
      const code = item.icd10_kode.trim().toUpperCase();
      if (code && !/^[A-Z]\d{2}(\.\d{1,2})?$/.test(code)) add("SAF-013", "high", path, item, `Format kode ICD-10 "${code}" tidak valid.`, true, false);
      if (!code) add("SAF-010", "warning", path, item, `Diagnosis "${item.nama}" belum punya kode ICD-10.`, false);
    }
    if ("nama_obat" in item) {
      const missing = [!item.kekuatan && "kekuatan", !item.dosis && "dosis", !item.frekuensi && "frekuensi"].filter(Boolean).join(", ");
      if (missing) add("SAF-003", "high", path, item, `${item.nama_obat || "Resep"}: ${missing} belum diisi.`, true);
      for (const a of ctx.allergies.filter((x) => conflicts(item.nama_obat, x.substance)))
        add("SAF-004", "critical", path, item, `${item.nama_obat} mungkin bertentangan dengan alergi ${a.substance} yang tercatat pada pasien ini.`, true);
      const name = item.nama_obat.trim().toLowerCase();
      if (name && seen.has(name)) add("SAF-008", "warning", path, item, `${item.nama_obat} tertulis lebih dari sekali.`, false);
      seen.add(name);
    }
  }
  if (!soap.subjective.keluhan_utama?.nilai) add("SAF-010", "high", "subjective.keluhan_utama", null, "Keluhan utama belum diisi.", true, false);
  if (!soap.assessment.diagnosis.length) add("SAF-010", "high", "assessment.diagnosis", null, "Diagnosis belum diisi.", true);
  if (ctx.allergy_status === "unknown") add("SAF-007", "warning", "subjective.alergi", null, "Status alergi pasien belum diketahui.", false);
  return out;
}
