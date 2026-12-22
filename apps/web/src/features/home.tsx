import { type ReactNode, useState } from "react";
import { Navigate } from "react-router";
import type { EncounterStatus, EncounterSummary } from "../api/types";
import { useSession } from "../app/session";
import { ButtonLink, Load, PageHead } from "../components/ui";
import { today } from "../lib/labels";
import { FacilityHome } from "./admin";
import { DayPicker, HoldButton, ResumeButton } from "./flow";
import { BEFORE_DOCTOR, QueueList, byProgress, doctorAction, nurseAction, useQueue } from "./queues";
import { CancelButton } from "./registration";

const Counts = ({ items }: { items: [string, number][] }) => (
  <dl className="mb-6 grid grid-cols-2 overflow-hidden rounded-xl border border-line bg-white sm:grid-cols-4">
    {items.map(([label, n]) => <div key={label} className="border-line p-4 odd:border-r sm:border-r sm:last:border-r-0">
      <dd className="text-3xl font-bold tabular-nums">{n}</dd><dt className="text-sm text-soft">{label}</dt></div>)}
  </dl>
);

export function Home() {
  const { me, is } = useSession();
  if (me.platform_admin) return <Navigate to="/dev/fitur" replace />;
  if (is("facility_admin")) return <FacilityHome />;
  if (is("registration")) return <ClinicHome title="Pendaftaran" unit={false} action={<ButtonLink to="/pasien" variant="primary">Daftarkan kunjungan</ButtonLink>}
    pick={() => true} row={(e) => <span className="flex flex-wrap"><ResumeButton e={e} /><HoldButton e={e} /><CancelButton e={e} /></span>} heading="Antrean" empty="Belum ada pasien hari ini. Mulai dari Daftarkan kunjungan." />;
  if (is("nurse")) return <ClinicHome title="Triase hari ini" pick={(e) => BEFORE_DOCTOR.includes(e.status) || e.status === "DITUNDA"} row={nurseAction}
    heading="Pasien berikutnya" empty="Tidak ada pasien yang menunggu triase." />;
  if (!is("doctor")) return <PageHead title={me.user.full_name} sub={me.organization?.name} action={is("medical_records") ? <ButtonLink to="/pasien" variant="primary">Cari pasien</ButtonLink> : is("manager") ? <ButtonLink to="/admin/penggunaan" variant="primary">Buka penggunaan</ButtonLink> : is("auditor") && <ButtonLink to="/admin/log" variant="primary">Buka log aktivitas</ButtonLink>} />;
  return <ClinicHome title="Praktik hari ini" pick={(e) => e.doctor.id === me.user.id && ["KONSULTASI", "MENUNGGU_REVIEW", "MENUNGGU_DOKTER", "DITUNDA"].includes(e.status)}
    row={doctorAction} heading="Perlu Anda kerjakan" empty="Belum ada pasien yang menunggu." />;
}

function ClinicHome({ title, unit = true, action, pick, row, heading, empty }:
  { title: string; unit?: boolean; action?: ReactNode; pick: (e: EncounterSummary) => boolean; row: (e: EncounterSummary) => ReactNode; heading: string; empty: string }) {
  const { me, unitId, units } = useSession();
  const [day, setDay] = useState(today());
  const q = useQueue(unit ? unitId : null, day);
  const place = unit ? units.find((u) => u.id === unitId)?.name : me.organization?.name;
  return (<>
    <PageHead title={title} sub={`${me.user.full_name}, ${place}`} action={<span className="flex flex-wrap items-center gap-3"><DayPicker day={day} onChange={setDay} />{action}</span>} />
    <Load q={q}>{(d) => {
      const n = (...s: EncounterStatus[]) => d.items.filter((e) => s.includes(e.status)).length;
      return (<>
        <Counts items={[["Menunggu triase", n(...BEFORE_DOCTOR)], ["Menunggu dokter", n("MENUNGGU_DOKTER")],
          ["Konsultasi dan catatan", n("KONSULTASI", "MENUNGGU_REVIEW")], ["Selesai", n("SELESAI")]]} />
        <h2 className="mb-2">{heading}</h2>
        <QueueList items={d.items.filter(pick).sort(byProgress)} action={row} empty={empty} />
      </>);
    }}</Load>
  </>);
}
