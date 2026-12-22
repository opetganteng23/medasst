import type { VitalKey } from "../api/types";

/* Rentang di sini hanya menandai nilai yang mungkin salah ketik. Rentang akhir SAF-015 ditetapkan dokter
   penanggung jawab (MTS 8.2a). */
export const VITALS: { key: VitalKey; label: string; unit: string; min: number; max: number }[] = [
  { key: "systolic", label: "Sistolik", unit: "mmHg", min: 60, max: 250 },
  { key: "diastolic", label: "Diastolik", unit: "mmHg", min: 30, max: 150 },
  { key: "pulse", label: "Nadi", unit: "x/menit", min: 30, max: 220 },
  { key: "temperature", label: "Suhu", unit: "°C", min: 33, max: 43 },
  { key: "respiratory_rate", label: "Laju napas", unit: "x/menit", min: 5, max: 70 },
  { key: "spo2", label: "SpO2", unit: "%", min: 50, max: 100 },
  { key: "weight", label: "Berat badan", unit: "kg", min: 1, max: 300 },
  { key: "height", label: "Tinggi badan", unit: "cm", min: 30, max: 230 },
  { key: "glucose", label: "Gula darah", unit: "mg/dL", min: 20, max: 800 },
  { key: "pain", label: "Skala nyeri", unit: "/10", min: 0, max: 10 },
];

export const vitalOutOfRange = (key: VitalKey, value: number) => {
  const v = VITALS.find((x) => x.key === key)!;
  return value < v.min || value > v.max;
};

/** Angka Indonesia boleh memakai koma. Mengembalikan null bila bukan angka. */
export function parseNumber(text: string): number | null {
  const t = text.trim().replace(",", ".");
  return /^\d+(\.\d+)?$/.test(t) ? Number(t) : null;
}
export const formatNumber = (n: number) => String(n).replace(".", ",");
