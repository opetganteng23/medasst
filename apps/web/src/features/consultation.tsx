import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { READY, api } from "../api/client";
import type { Encounter, Facility, Job, SpeakerRole, Transcript } from "../api/types";
import { useAction, useFeature, useSession } from "../app/session";
import { ConsentPanel, JobSteps, Recorder, useJob } from "../components/recorder";
import { Button, ButtonLink, Load, Notice, PatientBar, ReasonDialog } from "../components/ui";
import { Overview } from "./overview";

export function Consultation() {
  const { id } = useParams();
  const go = useNavigate();
  const q = useQuery({ queryKey: ["encounter", id], queryFn: () => api.get<Encounter>(`/encounters/${id}`) });
  const { me } = useSession();
  const [taking, setTaking] = useState(false);
  const start = useAction((reason?: string) => api.post(`/encounters/${id}/transitions`, { to: "KONSULTASI", reason }));
  const manual = useAction(() => api.post(`/encounters/${id}/notes`), () => go(`/catatan/${id}`));
  return <Load q={q}>{(e) => (<>
    <PatientBar e={e} />
    <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <Overview e={e} />
      <div className="space-y-5">
        {e.status === "MENUNGGU_DOKTER" && <div className="card space-y-3"><h2>Mulai konsultasi</h2><p>Cocokkan nama dan tanggal lahir dengan pasien di depan Anda.</p>
          {e.doctor.id === me.user.id ? <Button variant="primary" disabled={start.isPending} onClick={() => start.mutate(undefined)}>Identitas cocok, mulai konsultasi</Button>
            : <><Notice tone="ai">Pasien ini terdaftar untuk <b>{e.doctor.full_name}</b>.</Notice><Button onClick={() => setTaking(true)}>Ambil alih pasien ini</Button></>}
          <ReasonDialog title={`Ambil alih dari ${e.doctor.full_name}?`} label="Alasan mengambil alih" action="Ambil alih dan mulai konsultasi" open={taking} onClose={() => setTaking(false)} onSubmit={(r) => start.mutateAsync(r)} /></div>}
        {e.status === "KONSULTASI" && !READY.notes && <Notice tone="ai">Konsultasi sudah dimulai. Menulis catatan SOAP belum tersambung ke server di versi ini.</Notice>}
        {READY.ai && e.status === "KONSULTASI" && <Capture e={e} />}
        {READY.notes && e.status === "KONSULTASI" && !e.recording_id && <div className="card space-y-3"><h2>Tulis manual</h2><p>Keluhan dan tanda vital dari triase sudah terisi.</p>
          <Button disabled={manual.isPending} onClick={() => manual.mutate(undefined)}>Tulis catatan sendiri</Button></div>}
        {READY.notes && ["MENUNGGU_REVIEW", "SELESAI"].includes(e.status) && <Notice tone="ok" action={<ButtonLink to={`/catatan/${e.id}`} variant="primary">Buka catatan</ButtonLink>}>Catatan kunjungan ini sudah ada.</Notice>}
      </div>
    </div>
  </>)}</Load>;
}

function Capture({ e }: { e: Encounter }) {
  const go = useNavigate();
  const enabled = useFeature(e.unit.id, "scribe.soap");
  const { facilityId } = useSession();
  const facility = useQuery({ queryKey: ["facility", facilityId], queryFn: () => api.get<Facility>(`/facilities/${facilityId}`) });
  const [started, setStarted] = useState<string | null>(null);
  const jobId = started ?? e.job_id;
  const job = useJob(jobId);
  const ready = job.data?.status === "READY_FOR_REVIEW";
  useEffect(() => { if (ready) go(`/catatan/${e.id}`, { replace: true }); }, [ready, e.id, go]);
  // Kunjungan yang rekamannya sudah berjalan tetap dilanjutkan walau hak fiturnya baru dicabut.
  if (!enabled && !jobId) return null;
  return (
    <section className="card space-y-4">
      <h2>Rekam konsultasi</h2>
      {!jobId && <ConsentPanel e={e} textVersion={facility.data?.consent_version} />}
      {!jobId && e.consent === "granted" && <Recorder encounterId={e.id} purpose="consultation" onDone={setStarted} />}
      {jobId && <Load q={job}>{(j) => j.status === "AWAITING_SPEAKERS" ? <Speakers jobId={jobId} onDone={() => job.refetch()} />
        : j.status === "FAILED" ? <Notice tone="bad">Rekaman gagal diproses. Gunakan isian manual, rekamannya tetap tersimpan.</Notice>
        : <JobSteps status={j.status} steps={["QUEUED", "TRANSCRIBING", "AWAITING_SPEAKERS", "DEIDENTIFYING", "EXTRACTING", "DRAFTING", "VALIDATING"]} />}</Load>}
    </section>
  );
}

const ROLES: [SpeakerRole, string][] = [["dokter", "Dokter"], ["pasien", "Pasien"], ["pendamping", "Pendamping"], ["perawat", "Perawat"], ["lainnya", "Lainnya"], ["SPEAKER_UNKNOWN", "Tidak diketahui"]];
export const roleName = (roles: Record<string, SpeakerRole> | null, sp: string) => ROLES.find(([r]) => r === roles?.[sp] && r !== "SPEAKER_UNKNOWN")?.[1] ?? `Pembicara ${sp}`;

function Speakers({ jobId, onDone }: { jobId: string; onDone: () => void }) {
  const q = useQuery({ queryKey: ["transcript", jobId], queryFn: () => api.get<Transcript>(`/recordings/${jobId}/transcript`) });
  return <Load q={q}>{(t) => <SpeakerForm t={t} jobId={jobId} onDone={onDone} />}</Load>;
}
function SpeakerForm({ t, jobId, onDone }: { t: Transcript; jobId: string; onDone: () => void }) {
  const [roles, setRoles] = useState<Record<string, SpeakerRole>>(t.suggested_roles);
  const save = useAction(() => api.patch<Job>(`/recordings/${jobId}/speakers`, { roles }), onDone);
  const hasDoctor = Object.values(roles).includes("dokter");
  return (
    <div className="space-y-4">
      <Notice tone="ai"><b>Siapa yang berbicara?</b> Pilihan di bawah adalah usulan AI. SOAP dibuat setelah Anda memastikannya.</Notice>
      <div className="space-y-3">{Object.keys(t.suggested_roles).map((sp) => (
        <label key={sp} className="grid gap-1 sm:grid-cols-[180px_1fr] sm:items-center sm:gap-4">
          <select aria-label={`Peran pembicara ${sp}`} className="field" value={roles[sp]} onChange={(x) => setRoles({ ...roles, [sp]: x.target.value as SpeakerRole })}>{ROLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          <span className="text-soft">“{t.segments.find((s) => s.speaker === sp)?.text}”</span>
        </label>))}</div>
      <details><summary className="min-h-11 py-2 font-semibold text-brand">Baca transkrip</summary>
        <ul className="space-y-2">{t.segments.map((s) => <li key={s.id}><b>{roleName(roles, s.speaker)}:</b> {s.text}</li>)}</ul></details>
      {!hasDoctor && <p className="text-bad">Tandai pembicara yang menjadi dokter.</p>}
      <Button variant="primary" disabled={!hasDoctor || save.isPending} onClick={() => save.mutate(undefined)}>Benar, buat draf SOAP</Button>
    </div>
  );
}
