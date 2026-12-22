import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { DEMO, api } from "../api/client";
import type { ConsentStatus, Encounter, Job, JobStatus, Recording } from "../api/types";
import { pollMs, useAction } from "../app/session";
import { CONSENT, JOB, dateTime } from "../lib/labels";
import { Button, Dialog, Field, Notice } from "./ui";

const clock = (s: number) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;

/* Perekam. Mode demo tidak membuka mikrofon: hasil contoh dari suara asli akan tampak seperti hasil sungguhan.
   Rekaman asli dan unggahan bertahap disambungkan bersama C-12. */
export function Recorder({ encounterId, purpose, onDone }: { encounterId: string; purpose: Recording["purpose"]; onDone: (jobId: string) => void }) {
  const [state, setState] = useState<"idle" | "on" | "paused">("idle");
  const [sec, setSec] = useState(0);
  const rec = useRef<string | null>(null);
  useEffect(() => {
    if (state !== "on") return;
    const t = setInterval(() => setSec((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [state]);
  const start = useAction(() => api.post<Recording>(`/encounters/${encounterId}/recordings`, { purpose }), (r) => { rec.current = r.id; setSec(0); setState("on"); });
  const finish = useAction(() => api.post<Job>(`/recordings/${rec.current}/complete`), (j) => { setState("idle"); onDone(j.id); });
  return (
    <div className="flex flex-wrap items-center gap-3">
      {state === "idle" ? <Button variant="primary" disabled={start.isPending} onClick={() => start.mutate(undefined)}><Dot />Mulai rekam</Button> : <>
        <span role="timer" className="flex items-center gap-2 text-2xl font-bold tabular-nums"><span className={state === "on" ? "animate-pulse text-bad" : "text-soft"}><Dot /></span>{clock(sec)}</span>
        <Button onClick={() => setState(state === "on" ? "paused" : "on")}>{state === "on" ? "Jeda" : "Lanjutkan"}</Button>
        <Button variant="primary" disabled={finish.isPending} onClick={() => finish.mutate(undefined)}>Selesai dan proses</Button>
      </>}
      {DEMO && <span className="text-sm text-soft">Rekaman simulasi. Mikrofon tidak dipakai, hasilnya percakapan contoh.</span>}
    </div>
  );
}
const Dot = () => <span aria-hidden="true" className="inline-block size-3 rounded-full bg-current" />;

export const useJob = (id: string | null) => useQuery({
  queryKey: ["job", id], enabled: !!id, queryFn: () => api.get<Job>(`/ai/jobs/${id}`),
  refetchInterval: (q) => (q.state.data && ["READY_FOR_REVIEW", "AWAITING_SPEAKERS", "FAILED", "CANCELLED", "EXPIRED"].includes(q.state.data.status) ? false : pollMs),
});

export function JobSteps({ status, steps }: { status: JobStatus; steps: JobStatus[] }) {
  const at = status === "READY_FOR_REVIEW" ? steps.length : steps.indexOf(status);
  return (
    <ol className="space-y-1" aria-live="polite">
      {steps.map((s, i) => <li key={s} className={`flex items-center gap-3 ${i > at ? "text-soft" : i === at ? "font-semibold" : ""}`}>
        <span aria-hidden="true" className={`grid size-6 place-items-center rounded-full text-sm font-bold ${i < at ? "bg-ok-tint text-ok" : i === at ? "animate-pulse bg-ai-tint text-ai" : "bg-[#e8eef1]"}`}>{i < at ? "✓" : i + 1}</span>
        {JOB[s]}{i === at && "…"}</li>)}
    </ol>
  );
}

export function ConsentPanel({ e, textVersion = "v1" }: { e: Encounter; textVersion?: string }) {
  const [open, setOpen] = useState(false);
  const last = e.consents.at(-1);
  const [by, setBy] = useState(last?.given_by ?? e.patient.full_name);
  const save = useAction((status: ConsentStatus) => api.post(`/encounters/${e.id}/consents`, { status, given_by: by, relationship: last?.relationship ?? "Pasien sendiri", text_version: textVersion }), () => setOpen(false));
  return (<>
    <Notice tone={last?.status === "granted" ? "ok" : "neutral"} action={last?.status === "granted"
      ? <Button variant="danger" disabled={save.isPending} onClick={() => save.mutate("withdrawn")}>Cabut persetujuan</Button>
      : <Button onClick={() => setOpen(true)}>Catat persetujuan</Button>}>
      {last ? <><b>{CONSENT[last.status]}</b> oleh {last.given_by}, {dateTime(last.at)}.</> : <b>Persetujuan rekaman belum ditanyakan.</b>}
      {last?.status !== "granted" && " Pelayanan tetap berjalan dengan isian manual."}
    </Notice>
    <Dialog open={open} onClose={() => setOpen(false)} title="Persetujuan rekaman suara">
      <p className="mb-4">Jelaskan bahwa percakapan akan direkam untuk menyusun catatan medis, dan pasien boleh menolak.</p>
      <Field label="Yang memberi jawaban"><input className="field" value={by} onChange={(x) => setBy(x.target.value)} /></Field>
      <div className="mt-4 flex flex-wrap justify-end gap-2"><Button disabled={save.isPending} onClick={() => save.mutate("refused")}>Menolak</Button>
        <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate("granted")}>Setuju direkam</Button></div>
    </Dialog>
  </>);
}
