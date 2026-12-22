import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { api } from "../api/client";
import type { EncounterStatus, EncounterSummary } from "../api/types";
import { useSession } from "../app/session";
import { AiBadge, Badge, ButtonLink, Empty, Load, PageHead, StatusBadge } from "../components/ui";
import { person, time, today } from "../lib/labels";
import { DayPicker, ResumeButton } from "./flow";

/** `day` kosong atau hari ini berarti hari ini menurut zona waktu fasilitas, dihitung server. */
export const useQueue = (unitId: string | null, day = "") => {
  const qs = new URLSearchParams({ ...(unitId && { unit_id: unitId }), ...(day && day !== today() && { date: day }) }).toString();
  return useQuery({ queryKey: ["encounters", qs], refetchInterval: 5000, queryFn: () => api.all<EncounterSummary>(`/encounters${qs && `?${qs}`}`) });
};

/** Kunjungan yang masih di tangan perawat. Server memulai kunjungan baru dari TERDAFTAR. */
export const BEFORE_DOCTOR: EncounterStatus[] = ["TERDAFTAR", "MENUNGGU_TRIASE", "TRIASE"];
export const nurseAction = (e: EncounterSummary) =>
  BEFORE_DOCTOR.includes(e.status)
    ? <ButtonLink to={`/triase/${e.id}`} variant="primary">{e.status === "TRIASE" ? "Lanjutkan" : "Mulai triase"}</ButtonLink> : <ResumeButton e={e} />;

export function doctorAction(e: EncounterSummary) {
  if (e.status === "MENUNGGU_DOKTER") return <ButtonLink to={`/konsultasi/${e.id}`} variant="primary">Buka pasien</ButtonLink>;
  if (e.status === "KONSULTASI") return <ButtonLink to={`/konsultasi/${e.id}`} variant="primary">Lanjutkan</ButtonLink>;
  if (e.status === "MENUNGGU_REVIEW") return <ButtonLink to={`/catatan/${e.id}`} variant="primary">Periksa catatan</ButtonLink>;
  if (e.status === "SELESAI") return <ButtonLink to={`/catatan/${e.id}`}>Lihat catatan</ButtonLink>;
  return <ResumeButton e={e} />;
}

export function QueueList({ items, action, empty }: { items: EncounterSummary[]; action: (e: EncounterSummary) => ReactNode; empty: string }) {
  if (!items.length) return <Empty>{empty}</Empty>;
  return (
    <ul className="divide-y divide-line rounded-xl border border-line bg-white">
      {items.map((e) => (
        <li key={e.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
          <span className="w-16 text-lg font-bold tabular-nums text-brand">{e.queue_no}</span>
          <div className="min-w-0 flex-1 basis-48">
            <div className="font-semibold">{e.patient.full_name}</div>
            <div className="text-sm text-soft">{person(e.patient)}, No. RM {e.patient.mrn}, datang {time(e.registered_at)}</div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {e.consent && e.consent !== "granted" && <Badge>Tanpa rekaman</Badge>}
            {e.ai_status && e.status !== "SELESAI" && <AiBadge status={e.ai_status} />}
            <StatusBadge status={e.status} />
          </div>
          <div className="ml-auto">{action(e)}</div>
        </li>
      ))}
    </ul>
  );
}

const ORDER: EncounterStatus[] = ["KONSULTASI", "MENUNGGU_REVIEW", "TRIASE", "MENUNGGU_DOKTER", "MENUNGGU_TRIASE", "TERDAFTAR", "DITUNDA", "SELESAI", "BATAL"];
export const byProgress = (a: EncounterSummary, b: EncounterSummary) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status) || a.queue_no.localeCompare(b.queue_no);

export function TriageQueue() {
  const { unitId, units } = useSession();
  const [day, setDay] = useState(today());
  const q = useQueue(unitId, day);
  return (<>
    <PageHead title="Antrean triase" sub={units.find((u) => u.id === unitId)?.name} action={<DayPicker day={day} onChange={setDay} />} />
    <Load q={q}>{(d) => <QueueList items={d.items.filter((e) => BEFORE_DOCTOR.includes(e.status) || e.status === "DITUNDA").sort(byProgress)} action={nurseAction}
      empty="Tidak ada pasien yang menunggu triase." />}</Load>
  </>);
}

export function DoctorQueue() {
  const { unitId, units, me } = useSession();
  const [day, setDay] = useState(today());
  const q = useQueue(unitId, day);
  return (<>
    <PageHead title="Antrean dokter" sub={units.find((u) => u.id === unitId)?.name} action={<DayPicker day={day} onChange={setDay} />} />
    <Load q={q}>{(d) => {
      const mine = d.items.filter((e) => e.doctor.id === me.user.id).sort(byProgress);
      const others = d.items.filter((e) => e.doctor.id !== me.user.id && e.status === "MENUNGGU_DOKTER");
      return (<>
        <QueueList items={mine.filter((e) => !["SELESAI", "BATAL"].includes(e.status))} action={doctorAction} empty="Belum ada pasien yang menunggu." />
        {others.length > 0 && <><h2 className="mb-2 mt-8">Menunggu dokter lain di poli ini</h2>
          <QueueList items={others} empty="" action={(e) => <><span className="mr-3 text-sm text-soft">{e.doctor.full_name}</span><ButtonLink to={`/konsultasi/${e.id}`}>Lihat</ButtonLink></>} /></>}
        <h2 className="mb-2 mt-8">{day === today() ? "Selesai hari ini" : "Selesai"}</h2>
        <QueueList items={mine.filter((e) => e.status === "SELESAI")} action={doctorAction} empty="Belum ada kunjungan yang selesai." />
      </>);
    }}</Load>
  </>);
}

const maskName = (name: string) => name.split(" ").map((w, i) => (i ? `${w[0]}.` : w)).join(" ");

/** Untuk layar ruang tunggu: nama disingkat, tanpa keluhan, diagnosis, atau No. RM. */
export function QueueBoard() {
  const q = useQueue(null);
  return (<>
    <PageHead title="Papan antrean" sub="Untuk layar ruang tunggu. Nama disingkat, tanpa keluhan dan diagnosis." />
    <Load q={q}>{(d) => {
      const units = [...new Map(d.items.map((e) => [e.unit.id, e.unit.name]))];
      if (!units.length) return <Empty>Belum ada antrean hari ini.</Empty>;
      return <div className="grid gap-5 md:grid-cols-2">{units.map(([id, name]) => {
        const list = d.items.filter((e) => e.unit.id === id && !["SELESAI", "BATAL", "DITUNDA"].includes(e.status)).sort(byProgress);
        const called = list.filter((e) => ["TRIASE", "KONSULTASI"].includes(e.status));
        const rest = list.filter((e) => !called.includes(e));
        return (
          <section key={id} className="overflow-hidden rounded-xl border border-line bg-white">
            <h2 className="bg-brand-deep px-5 py-3 text-lg text-white">{name}</h2>
            <div className="p-5">
              <div className="text-soft">Sedang dilayani</div>
              {called.length ? called.map((e) => <div key={e.id} className="flex items-baseline gap-4"><b className="text-5xl tabular-nums text-brand">{e.queue_no}</b>
                <span>{maskName(e.patient.full_name)}, {e.status === "TRIASE" ? "triase" : "dokter"}</span></div>) : <div className="py-2 text-2xl font-bold">Belum ada</div>}
              <div className="mt-5 text-soft">Berikutnya</div>
              <ul className="mt-1 space-y-1">{rest.map((e) => <li key={e.id} className="flex gap-4 text-lg"><b className="w-16 tabular-nums">{e.queue_no}</b>{maskName(e.patient.full_name)}</li>)}
                {!rest.length && <li>Tidak ada</li>}</ul>
            </div>
          </section>);
      })}</div>;
    }}</Load>
  </>);
}
