import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { api } from "../api/client";
import type { AllergyStatus, Encounter, Patient, Triage, TriageField, VitalKey } from "../api/types";
import { useAction, useFeature } from "../app/session";
import { AiStatus, ConsentPanel, JobFailed, JobSteps, STOPPED, Recorder, useJob } from "../components/recorder";
import { Badge, Button, Field, Load, Notice, PatientBar, ReasonDialog, useToast } from "../components/ui";
import { HoldButton, ResumeButton } from "./flow";
import { VITALS, formatNumber, parseNumber, vitalOutOfRange } from "../lib/vitals";

export function TriagePage() {
  const { id } = useParams();
  const q = useQuery({ queryKey: ["encounter", id], queryFn: () => api.get<Encounter>(`/encounters/${id}`) });
  const go = useNavigate(), toast = useToast();
  const [skip, setSkip] = useState(false);
  const move = useAction((b: { to: string; reason?: string }) => api.post(`/encounters/${id}/transitions`, b),
    (_, b) => { if (b.to === "MENUNGGU_DOKTER") { toast("Triase dilewati. Pasien masuk antrean dokter."); go("/"); } });
  return <Load q={q}>{(e) => (<>
    <PatientBar e={e}><HoldButton e={e} /></PatientBar>
    {["TERDAFTAR", "MENUNGGU_TRIASE"].includes(e.status) ? (
      <div className="card max-w-2xl space-y-4">
        <h1>Mulai triase</h1><p>Cocokkan nama dan tanggal lahir dengan pasien di depan Anda.</p>
        <div className="flex flex-wrap gap-2"><Button variant="primary" disabled={move.isPending} onClick={() => move.mutate({ to: "TRIASE" })}>Identitas cocok, mulai triase</Button>
          <Button onClick={() => setSkip(true)}>Lewati triase</Button></div>
        <ReasonDialog title="Lewati triase?" action="Lewati triase" open={skip} onClose={() => setSkip(false)} onSubmit={(reason) => move.mutateAsync({ to: "MENUNGGU_DOKTER", reason })} />
      </div>
    ) : e.status === "TRIASE" ? <TriageForm e={e} /> : e.status === "DITUNDA" ? <Notice tone="ai" action={<ResumeButton e={e} />}>Kunjungan ini sedang ditunda.</Notice> : <Notice tone="ok">Triase kunjungan ini sudah selesai.</Notice>}
  </>)}</Load>;
}

type Row = { text: string; source: "AI" | "MANUAL"; quote?: string; confirm: boolean };
const EMPTY: Row = { text: "", source: "MANUAL", confirm: false };
const toRow = <T extends string | number>(f: TriageField<T> | null | undefined): Row =>
  f ? { text: typeof f.value === "number" ? formatNumber(f.value) : String(f.value), source: f.source, quote: f.quote ?? undefined, confirm: !!f.needs_confirmation } : EMPTY;

const SourceNote = ({ row }: { row: Row }) => row.text ? (
  <span className="mt-1 flex flex-wrap items-center gap-2 text-sm">{row.source === "AI" ? <Badge tone="ai">Diisi AI</Badge> : <span className="text-soft">Diisi manual</span>}
    {row.quote && <span className="text-soft">“{row.quote}”</span>}</span>) : null;

function TriageForm({ e }: { e: Encounter }) {
  const go = useNavigate(), toast = useToast();
  const voice = useFeature(e.unit.id, "scribe.triage");
  const patient = useQuery({ queryKey: ["patient", e.patient.id], queryFn: () => api.get<Patient>(`/patients/${e.patient.id}`) });
  const [vit, setVit] = useState(() => Object.fromEntries(VITALS.map((v) => [v.key, toRow(e.triage?.vitals[v.key])])) as Record<VitalKey, Row>);
  const [complaint, setComplaint] = useState(() => toRow(e.triage?.chief_complaint));
  const [notes, setNotes] = useState(e.triage?.notes ?? "");
  const [allergy, setAllergy] = useState<AllergyStatus | "">("");
  const [allergies, setAllergies] = useState<{ substance: string; reaction: string }[]>([]);
  const [job, setJob] = useState<string | null>(e.triage ? null : e.job_id);     // proses yang berjalan dilanjutkan setelah halaman dimuat ulang
  const jobQ = useJob(job);
  const known = patient.data?.allergies ?? [];

  const fill = useAction((rec: string) => api.get<Triage>(`/recordings/${rec}/triage-draft`), (t) => {
    // Isian yang sudah diketik perawat tidak ditimpa hasil suara.
    setVit((old) => Object.fromEntries(VITALS.map((v) => [v.key, old[v.key].text ? old[v.key] : toRow(t.vitals[v.key])])) as Record<VitalKey, Row>);
    setComplaint((old) => (old.text ? old : toRow(t.chief_complaint)));
    setJob(null); toast("Isian dari suara siap. Periksa setiap angka.");
  });
  const ready = jobQ.data?.status === "READY_FOR_REVIEW";
  const { mutate } = fill;
  const recordingId = jobQ.data?.recording_id;
  useEffect(() => { if (ready && recordingId) mutate(recordingId); }, [ready, recordingId, mutate]);

  const errors = Object.fromEntries(VITALS.map((v) => [v.key, vit[v.key].text && parseNumber(vit[v.key].text) == null ? "Tulis angka saja." : ""])) as Record<VitalKey, string>;
  const pending = [...Object.values(vit), complaint].filter((r) => r.text && r.confirm).length;
  const problem = !complaint.text.trim() ? "Keluhan utama belum diisi." : Object.values(errors).some(Boolean) ? "Ada tanda vital yang bukan angka."
    : pending ? `${pending} isian masih perlu dipastikan.` : !allergy && !known.length ? "Tanyakan alergi pasien."
    : allergy === "present" && !allergies.some((a) => a.substance.trim()) && !known.length ? "Tulis nama zat atau obat pemicu alergi." : "";

  const save = useAction(async () => {
    const field = <T,>(row: Row, value: T): TriageField<T> => ({ value, source: row.source, quote: row.quote, needs_confirmation: row.confirm });
    const body: Triage = {
      vitals: Object.fromEntries(VITALS.filter((v) => vit[v.key].text).map((v) => [v.key, field(vit[v.key], parseNumber(vit[v.key].text)!)])),
      chief_complaint: field(complaint, complaint.text.trim()), notes, confirmed_at: null, confirmed_by: null,
      allergy_status: known.length ? "present" : allergy || "unknown", allergies: [...known.map(({ substance, reaction }) => ({ substance, reaction })), ...allergies.filter((a) => a.substance.trim())],
    };
    await api.put(`/encounters/${e.id}/triage`, body);
    return api.post<Encounter>(`/encounters/${e.id}/triage/confirm`);
  }, () => { toast(`Triase ${e.queue_no} selesai. Pasien masuk antrean dokter.`); go("/"); });

  const setVital = (k: VitalKey, text: string) => {
    const n = parseNumber(text);
    setVit((o) => ({ ...o, [k]: { text, source: "MANUAL", confirm: n != null && vitalOutOfRange(k, n) } }));
  };
  return (
    <div className="space-y-5">
      <h1>Triase</h1>
      {voice && <section className="card space-y-4"><h2>Isi dengan suara</h2><AiStatus /><ConsentPanel e={e} />
        {e.consent === "granted" && (job && jobQ.data && STOPPED.includes(jobQ.data.status) ? <JobFailed job={jobQ.data} onReset={() => setJob(null)} />
          : job && !ready ? <JobSteps status={jobQ.data?.status ?? "QUEUED"} steps={["QUEUED", "TRANSCRIBING", "EXTRACTING"]} />
          : <Recorder encounterId={e.id} purpose="triage" onDone={setJob} />)}</section>}
      <section className="card">
        <h2>Keluhan utama</h2>
        <label className="mt-2 block"><span className="sr-only">Keluhan utama</span><textarea rows={2} className="field" value={complaint.text} onChange={(x) => setComplaint({ ...EMPTY, text: x.target.value })} /></label>
        <SourceNote row={complaint} />
      </section>
      <section className="card">
        <h2>Tanda vital</h2><p className="text-sm text-soft">Kosongkan yang tidak diukur.</p>
        <div className="mt-3 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {VITALS.map((v) => { const r = vit[v.key]; return (
            <div key={v.key}>
              <Field label={`${v.label} (${v.unit})`} error={errors[v.key]}><input className="field" inputMode="decimal" autoComplete="off" value={r.text} onChange={(x) => setVital(v.key, x.target.value)} /></Field>
              <SourceNote row={r} />
              {r.confirm && <label className="mt-1 flex min-h-11 items-center gap-2 rounded-lg bg-ai-tint px-3 text-sm text-ai"><input type="checkbox" checked={false} onChange={() => setVit({ ...vit, [v.key]: { ...r, confirm: false } })} />
                {r.source === "AI" ? "Terdengar ragu. Pastikan angkanya benar." : "Di luar rentang umum. Pastikan angkanya benar."}</label>}
            </div>); })}
        </div>
      </section>
      <section className="card">
        <h2>Alergi</h2>
        {known.length > 0 && <div className="mt-2"><Notice tone="bad"><b>Alergi tercatat:</b> {known.map((a) => `${a.substance} (${a.reaction || "reaksi tidak dicatat"})`).join(", ")}</Notice></div>}
        {!known.length && <div className="mt-2 flex flex-wrap gap-x-6">{([["none", "Tidak ada alergi"], ["present", "Ada alergi"], ["unknown", "Pasien tidak tahu"]] as const).map(([v, l]) =>
          <label key={v} className="flex min-h-11 items-center gap-2"><input type="radio" name="alergi" checked={allergy === v} onChange={() => { setAllergy(v); setAllergies(v === "present" ? [{ substance: "", reaction: "" }] : []); }} />{l}</label>)}</div>}
        {allergies.map((a, i) => <div key={i} className="mt-2 grid gap-3 sm:grid-cols-2">
          <Field label="Obat atau zat"><input className="field" value={a.substance} onChange={(x) => setAllergies(allergies.map((y, j) => (j === i ? { ...y, substance: x.target.value } : y)))} /></Field>
          <Field label="Reaksi"><input className="field" value={a.reaction} onChange={(x) => setAllergies(allergies.map((y, j) => (j === i ? { ...y, reaction: x.target.value } : y)))} /></Field></div>)}
        {(known.length > 0 || allergy === "present") && <Button variant="quiet" className="mt-2" onClick={() => setAllergies([...allergies, { substance: "", reaction: "" }])}>Tambah alergi</Button>}
      </section>
      <section className="card"><Field label="Catatan perawat"><textarea rows={2} className="field" value={notes} onChange={(x) => setNotes(x.target.value)} /></Field></section>
      <div className="flex flex-wrap items-center justify-end gap-4"><span className="text-soft">{problem}</span>
        <Button variant="primary" disabled={!!problem || save.isPending} onClick={() => save.mutate(undefined)}>Konfirmasi triase</Button></div>
    </div>
  );
}
