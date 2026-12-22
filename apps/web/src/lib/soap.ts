import type { AnyItem, Isian, Soap } from "../api/types";

export type ItemType = "isian" | "diagnosis" | "resep" | "order";
export interface Group { path: string; label: string; type: ItemType; single?: boolean }

export const SOAP_LAYOUT: { title: string; groups: Group[] }[] = [
  { title: "Subjective", groups: [
    { path: "subjective.keluhan_utama", label: "Keluhan utama", type: "isian", single: true },
    { path: "subjective.riwayat_penyakit_sekarang", label: "Riwayat penyakit sekarang", type: "isian" },
    { path: "subjective.riwayat_penyakit_dahulu", label: "Riwayat penyakit dahulu", type: "isian" },
    { path: "subjective.riwayat_obat", label: "Riwayat obat", type: "isian" },
    { path: "subjective.alergi", label: "Alergi", type: "isian" },
    { path: "subjective.riwayat_keluarga_sosial", label: "Riwayat keluarga dan sosial", type: "isian" },
  ] },
  { title: "Objective", groups: [
    { path: "objective.tanda_vital", label: "Tanda vital", type: "isian" },
    { path: "objective.pemeriksaan_fisik", label: "Pemeriksaan fisik", type: "isian" },
  ] },
  { title: "Assessment", groups: [{ path: "assessment.diagnosis", label: "Diagnosis", type: "diagnosis" }] },
  { title: "Plan", groups: [
    { path: "plan.resep", label: "Resep", type: "resep" },
    { path: "plan.order_lab_penunjang", label: "Order lab dan penunjang", type: "order" },
    { path: "plan.tindakan", label: "Tindakan", type: "isian" },
    { path: "plan.edukasi", label: "Edukasi", type: "isian" },
    { path: "plan.tindak_lanjut", label: "Tindak lanjut", type: "isian" },
    { path: "plan.rujukan", label: "Rujukan", type: "isian", single: true },
  ] },
];

export const emptySoap = (): Soap => ({
  subjective: { keluhan_utama: null, riwayat_penyakit_sekarang: [], riwayat_penyakit_dahulu: [], riwayat_obat: [],
    alergi: [], riwayat_keluarga_sosial: [] },
  objective: { tanda_vital: [], pemeriksaan_fisik: [] },
  assessment: { diagnosis: [] },
  plan: { resep: [], order_lab_penunjang: [], tindakan: [], edukasi: [], tindak_lanjut: [], rujukan: null },
  bagian_tidak_jelas: [], ringkasan_singkat: "",
});

const MANUAL = { source_type: "MANUAL", source_id: "", bukti: "", bukti_valid: null, waktu: "", perlu_konfirmasi: false } as const;

export function blankItem(type: ItemType, label = ""): AnyItem {
  if (type === "diagnosis") return { ...MANUAL, nama: "", jenis: "kerja", diucapkan_dokter: true, icd10_kode: "", icd10_nama: "" };
  if (type === "resep") return { ...MANUAL, nama_obat: "", kekuatan: "", dosis: "", frekuensi: "", rute: "", durasi: "", jumlah: "", instruksi: "" };
  if (type === "order") return { ...MANUAL, pemeriksaan: "", alasan: "" };
  return { ...MANUAL, label, nilai: "" } satisfies Isian;
}

type Node = Record<string, unknown>;
export function getAt(soap: Soap, path: string): AnyItem[] | AnyItem | null {
  return path.split(".").reduce<unknown>((o, k) => (o as Node)?.[k], soap) as AnyItem[] | AnyItem | null;
}
/** Salinan baru dengan nilai di `path` diganti. */
export function setAt(soap: Soap, path: string, value: unknown): Soap {
  const [section, field] = path.split(".") as [keyof Soap, string];
  return { ...soap, [section]: { ...(soap[section] as object), [field]: value } };
}

/** Hanya mengisi kelompok yang masih kosong. Tulisan dokter tidak pernah ditimpa. */
export function fillEmpty(soap: Soap, draft: Soap): Soap {
  const empty = (v: unknown) => !v || (Array.isArray(v) && !v.length);
  const next = SOAP_LAYOUT.flatMap((s) => s.groups).reduce((s, g) => (empty(getAt(s, g.path)) ? setAt(s, g.path, getAt(draft, g.path)) : s), soap);
  return { ...next, bagian_tidak_jelas: [...new Set([...soap.bagian_tidak_jelas, ...draft.bagian_tidak_jelas])], ringkasan_singkat: soap.ringkasan_singkat || draft.ringkasan_singkat };
}

/** Semua isian beserta lokasinya, misalnya "plan.resep[0]". */
export function listItems(soap: Soap): { path: string; group: Group; item: AnyItem }[] {
  return SOAP_LAYOUT.flatMap((s) => s.groups).flatMap((group) => {
    const v = getAt(soap, group.path);
    if (!v) return [];
    return Array.isArray(v) ? v.map((item, i) => ({ path: `${group.path}[${i}]`, group, item })) : [{ path: group.path, group, item: v }];
  });
}

export function itemTitle(item: AnyItem): string {
  if ("nama_obat" in item) return item.nama_obat;
  if ("icd10_kode" in item) return item.nama;
  if ("pemeriksaan" in item) return item.pemeriksaan;
  return item.label;
}

/** `heading` adalah judul kelompoknya; label yang sama tidak diulang. */
export function itemText(item: AnyItem, heading = ""): string {
  if ("nama_obat" in item) {
    const d = [item.kekuatan, item.dosis, item.frekuensi, item.rute, item.durasi, item.jumlah && `jumlah ${item.jumlah}`, item.instruksi];
    return [item.nama_obat, ...d].filter(Boolean).join(", ");
  }
  if ("icd10_kode" in item) return `${item.nama} (${item.jenis})${item.icd10_kode ? `, ICD-10 ${item.icd10_kode}` : ""}`;
  if ("pemeriksaan" in item) return [item.pemeriksaan, item.alasan].filter(Boolean).join(", ");
  return item.label && item.label !== heading ? `${item.label}: ${item.nilai}` : item.nilai;
}

/** Teks polos untuk disalin ke SIMRS, dicetak, dan dokumen SOAP. */
export function soapToText(soap: Soap): string {
  return SOAP_LAYOUT.map((s) => {
    const lines = s.groups.flatMap((g) => {
      const v = getAt(soap, g.path);
      const items = Array.isArray(v) ? v : v ? [v] : [];
      return items.length ? [`${g.label}:`, ...items.map((i) => `- ${itemText(i, g.label)}`)] : [];
    });
    return [s.title.toUpperCase(), ...(lines.length ? lines : ["-"])].join("\n");
  }).join("\n\n");
}
