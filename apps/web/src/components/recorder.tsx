import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useBlocker } from "react-router";
import { DEMO, api } from "../api/client";
import type { ConsentStatus, Encounter, Job, JobStatus, Recording } from "../api/types";
import { pollMs, useAction, useSession } from "../app/session";
import { type Take, Upload, dropTake, listenLevel, openMicrophone, pendingTakes, recordingType } from "../lib/audio";
import { CONSENT, JOB, dateTime } from "../lib/labels";
import { Button, Dialog, Field, Notice, useToast } from "./ui";

const clock = (s: number) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;

interface RecorderProps { encounterId: string; purpose: Recording["purpose"]; onDone: (jobId: string) => void }
export const Recorder = (p: RecorderProps) => (DEMO ? <DemoRecorder {...p} /> : <LiveRecorder {...p} />);

/** DEMO_MODE di server mengabaikan suara asli dan mengeluarkan percakapan contoh. Ini harus selalu terlihat. */
export function AiStatus() {
  const q = useQuery({ queryKey: ["ai-status"], enabled: !DEMO, staleTime: 60_000, queryFn: async () => (await fetch("/api/status")).json() as Promise<{ demo: boolean; stt_ready: boolean; llm_ready: boolean }> });
  if (q.data?.demo) return <Notice tone="ai"><b>Server ini memakai hasil contoh.</b> Suara Anda tidak diproses. Transkrip dan draf yang muncul bukan dari pasien ini.</Notice>;
  if (q.data && !(q.data.stt_ready && q.data.llm_ready)) return <Notice tone="bad">Kunci layanan suara atau AI belum dipasang di server, jadi rekaman tidak bisa diproses. Gunakan isian manual.</Notice>;
  return null;
}

const CHUNK_MS = 5000, QUIET_S = 12, LIMIT_S = 60 * 60;

/** Perekam sungguhan. Suara dikirim bertahap selama merekam dan juga disimpan di perangkat sampai server memastikan semuanya utuh. */
function LiveRecorder({ encounterId, purpose, onDone }: RecorderProps) {
  const { me } = useSession();
  const toast = useToast();
  const [state, setState] = useState<"idle" | "on" | "paused" | "sending">("idle");
  const [sec, setSec] = useState(0), [level, setLevel] = useState(0), [quiet, setQuiet] = useState(0);
  const [net, setNet] = useState({ offline: false, left: 0 });
  const [dropping, setDropping] = useState(false);
  const upload = useRef<Upload | null>(null), media = useRef<MediaRecorder | null>(null), cleanup = useRef(() => {}), seconds = useRef(0);
  const left = useQuery({ queryKey: ["takes", encounterId, purpose], queryFn: () => pendingTakes(me.user.id, encounterId, purpose) });
  const active = state !== "idle";

  useEffect(() => () => { if (media.current?.state !== "inactive") media.current?.stop(); cleanup.current(); }, []);
  useEffect(() => {
    if (state !== "on") return;
    const t = setInterval(() => { seconds.current += 1; setSec(seconds.current); setQuiet((q) => q + 1); }, 1000);
    return () => clearInterval(t);
  }, [state]);
  useEffect(() => {
    if (!active) return;
    const warn = (ev: BeforeUnloadEvent) => ev.preventDefault();
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, [active]);
  const blocker = useBlocker(active);

  const start = useAction(async () => {
    const stream = await openMicrophone();
    try {
      const mime = recordingType();
      const r = await api.post<Recording>(`/encounters/${encounterId}/recordings`, { purpose, mime: mime.split(";")[0] });
      const up = new Upload({ id: r.id, encounter_id: encounterId, purpose, user_id: me.user.id, started_at: Date.now(), seconds: 0 }, setNet);
      const rec = new MediaRecorder(stream, { ...(mime && { mimeType: mime }), audioBitsPerSecond: 48000 });
      rec.ondataavailable = (ev) => up.add(ev.data, Math.max(1, seconds.current));
      const stopLevel = listenLevel(stream, (v) => { setLevel(v); if (v > 0.03) setQuiet(0); });
      cleanup.current = () => { stopLevel(); stream.getTracks().forEach((t) => t.stop()); cleanup.current = () => {}; };
      stream.getTracks()[0].onended = () => { if (rec.state === "recording") rec.pause(); setState("paused"); toast("Mikrofon terputus. Rekaman yang sudah ada tetap aman, tekan Selesai dan proses.", true); };
      rec.start(CHUNK_MS);
      upload.current = up; media.current = rec; seconds.current = 0;
    } catch (e) { stream.getTracks().forEach((t) => t.stop()); throw e; }
  }, () => { setSec(0); setQuiet(0); setNet({ offline: false, left: 0 }); setState("on"); });

  const finish = useAction(async () => {
    const rec = media.current!;
    setState("sending");
    if (rec.state !== "inactive") await new Promise<void>((ok) => { rec.addEventListener("stop", () => ok(), { once: true }); rec.stop(); });
    cleanup.current();
    return upload.current!.complete();
  }, (j) => { setState("idle"); onDone(j.id); });
  const { mutate: send, isPending: sending } = finish;
  useEffect(() => { if (state === "on" && sec >= LIMIT_S) { toast("Rekaman mencapai batas 60 menit dan langsung diproses."); send(undefined); } }, [state, sec, send, toast]);

  const resend = useAction(async (t: Take) => { setState("sending"); return (await Upload.restore(t, setNet)).complete().finally(() => setState("idle")); }, (j) => onDone(j.id));
  const drop = useAction((t: Take) => dropTake(t.id), () => setDropping(false));
  const old = state === "idle" ? left.data?.at(-1) : undefined;
  const toggle = () => {
    const rec = media.current!;
    if (state === "on") { rec.pause(); setState("paused"); } else { rec.resume(); setQuiet(0); setState("on"); }
  };
  if (old) return (<>
    <Notice tone="ai" action={<span className="flex flex-wrap gap-2"><Button onClick={() => setDropping(true)}>Buang</Button><Button variant="primary" disabled={resend.isPending} onClick={() => resend.mutate(old)}>Kirim dan proses</Button></span>}>
      Ada rekaman {clock(old.seconds)} dari {dateTime(new Date(old.started_at).toISOString())} yang belum terkirim. Rekamannya masih tersimpan di perangkat ini.</Notice>
    <Dialog open={dropping} onClose={() => setDropping(false)} title="Buang rekaman ini?"><p className="mb-4">Rekaman {clock(old.seconds)} akan dihapus dari perangkat ini dan tidak bisa dikembalikan.</p>
      <div className="flex justify-end gap-2"><Button onClick={() => setDropping(false)}>Batal</Button><Button variant="danger" onClick={() => drop.mutate(old)}>Buang rekaman</Button></div></Dialog>
  </>);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        {state === "idle" ? <Button variant="primary" disabled={start.isPending} onClick={() => start.mutate(undefined)}><Dot />Mulai rekam</Button>
          : state === "sending" ? (sending || resend.isPending ? <span role="status" className="font-semibold">{net.left ? `Mengirim rekaman, ${net.left} bagian lagi…` : "Memeriksa rekaman…"}</span>
            : <Button variant="primary" onClick={() => send(undefined)}>Kirim lagi</Button>)
          : <>
            <span role="timer" className="flex items-center gap-2 text-2xl font-bold tabular-nums"><span className={state === "on" ? "animate-pulse text-bad" : "text-soft"}><Dot /></span>{clock(sec)}</span>
            <meter aria-label="Kekuatan suara" className="h-3 w-28" min={0} max={1} value={state === "on" ? level : 0} />
            <Button onClick={toggle}>{state === "on" ? "Jeda" : "Lanjutkan"}</Button>
            <Button variant="primary" onClick={() => send(undefined)}>Selesai dan proses</Button>
          </>}
      </div>
      {state === "on" && quiet >= QUIET_S && <Notice tone="bad">Tidak ada suara yang tertangkap. Periksa mikrofonnya.</Notice>}
      {state === "on" && sec >= LIMIT_S - 300 && <Notice tone="ai">Rekaman berhenti otomatis pada menit ke-60.</Notice>}
      {active && net.offline && <Notice tone="ai">Jaringan terputus. Rekaman tetap berjalan dan tersimpan di perangkat ini, lalu dikirim saat jaringan kembali.</Notice>}
      <Dialog open={blocker.state === "blocked"} onClose={() => blocker.reset?.()} title="Rekaman masih berjalan">
        <p className="mb-4">Bila pindah halaman, rekaman berhenti. Bagian yang sudah direkam tetap tersimpan dan bisa dikirim nanti dari kunjungan ini.</p>
        <div className="flex justify-end gap-2"><Button onClick={() => blocker.proceed?.()}>Hentikan dan pindah</Button><Button variant="primary" onClick={() => blocker.reset?.()}>Tetap merekam</Button></div>
      </Dialog>
    </div>
  );
}

/** Mode demo tidak membuka mikrofon: hasil contoh dari suara asli akan tampak seperti hasil sungguhan. */
function DemoRecorder({ encounterId, purpose, onDone }: RecorderProps) {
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
      <span className="text-sm text-soft">Rekaman simulasi. Mikrofon tidak dipakai, hasilnya percakapan contoh.</span>
    </div>
  );
}
const Dot = () => <span aria-hidden="true" className="inline-block size-3 rounded-full bg-current" />;

export const useJob = (id: string | null) => useQuery({
  queryKey: ["job", id], enabled: !!id, queryFn: () => api.get<Job>(`/ai/jobs/${id}`),
  refetchInterval: (q) => (q.state.data && ["READY_FOR_REVIEW", "AWAITING_SPEAKERS", "FAILED", "CANCELLED", "EXPIRED"].includes(q.state.data.status) ? false : pollMs),
});

export const STOPPED: JobStatus[] = ["FAILED", "CANCELLED", "EXPIRED"];
/** Pekerjaan yang berhenti: diulang dari rekaman yang sama, atau ditinggalkan supaya bisa merekam ulang. */
export function JobFailed({ job, onReset }: { job: Job; onReset: () => void }) {
  const retry = useAction(() => api.post<Job>(`/ai/jobs/${job.id}/retry`));
  return (<Notice tone="bad" action={<span className="flex flex-wrap gap-2">
    {job.retryable && <Button disabled={retry.isPending} onClick={() => retry.mutate(undefined)}>Proses lagi</Button>}
    <Button onClick={onReset}>Rekam ulang</Button></span>}>
    Rekaman gagal diproses. Anda tetap bisa memakai isian manual.</Notice>);
}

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
