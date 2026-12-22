import { useQuery } from "@tanstack/react-query";
import { READY, api } from "../api/client";
import type { Encounter, HistoryItem, Page, Patient, Triage } from "../api/types";
import { Load, Notice } from "../components/ui";
import { date } from "../lib/labels";
import { VITALS, formatNumber } from "../lib/vitals";

export function AllergyNotice({ p }: { p: Patient }) {
  if (p.allergy_status === null) return <Notice>Role Anda tidak bisa melihat data alergi pasien ini.</Notice>;
  if (p.allergy_status === "present") return <Notice tone="bad"><b>Alergi:</b> {p.allergies.map((a) => `${a.substance}${a.reaction && `, ${a.reaction.toLowerCase()}`} (dicatat ${a.recorded_by}, ${date(a.recorded_at)})`).join("; ")}</Notice>;
  if (p.allergy_status === "none") return <Notice>Alergi: pasien menyatakan tidak ada.</Notice>;
  return <Notice tone="ai"><b>Alergi belum diketahui.</b> Tanyakan sebelum meresepkan obat.</Notice>;
}

export function TriageSummary({ t }: { t: Triage }) {
  const { systolic, diastolic } = t.vitals;
  const rows = VITALS.filter((v) => t.vitals[v.key] && v.key !== "systolic" && v.key !== "diastolic").map((v) => [v.label, `${formatNumber(t.vitals[v.key]!.value)} ${v.unit}`]);
  if (systolic || diastolic) rows.unshift(["Tekanan darah", `${systolic?.value ?? "?"}/${diastolic?.value ?? "?"} mmHg`]);
  return (<>
    <p className="text-lg font-semibold">{t.chief_complaint?.value}</p>
    <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">{rows.map(([k, v]) => <div key={k}><dt className="text-sm text-soft">{k}</dt><dd className="text-lg font-semibold tabular-nums">{v}</dd></div>)}</dl>
    {t.notes && <p className="mt-3">Catatan perawat: {t.notes}</p>}
    <p className="mt-3 text-sm text-soft">Dikonfirmasi {t.confirmed_by}</p>
  </>);
}

export function Overview({ e }: { e: Encounter }) {
  const p = useQuery({ queryKey: ["patient", e.patient.id], queryFn: () => api.get<Patient>(`/patients/${e.patient.id}`) });
  const h = useQuery({ queryKey: ["history", e.patient.id], enabled: READY.notes, queryFn: () => api.get<Page<HistoryItem>>(`/patients/${e.patient.id}/history`) });
  return (
    <div className="space-y-5">
      <Load q={p}>{(x) => <AllergyNotice p={x} />}</Load>
      <section className="card"><h2 className="mb-2">Triase</h2>{e.triage ? <TriageSummary t={e.triage} /> : <p className="text-soft">Triase dilewati. {e.triage_skipped_reason && `Alasan: ${e.triage_skipped_reason}`}</p>}</section>
      {READY.notes && <section className="card"><h2 className="mb-2">Riwayat kunjungan</h2>
        <Load q={h}>{(d) => d.items.length ? <ul className="divide-y divide-line">{d.items.map((x) => <li key={x.encounter_id} className="py-3">
          <div className="font-semibold">{x.diagnoses.join(", ") || "Tanpa diagnosis"}</div>
          <div className="text-sm text-soft">{date(x.date)}, {x.unit}, {x.doctor}</div>{x.medications.map((m) => <div key={m}>{m}</div>)}</li>)}</ul>
          : <p className="text-soft">Belum ada kunjungan sebelumnya di fasilitas ini.</p>}</Load></section>}
    </div>
  );
}
