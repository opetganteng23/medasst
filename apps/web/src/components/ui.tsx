import * as RD from "@radix-ui/react-dialog";
import type { UseQueryResult } from "@tanstack/react-query";
import { type ButtonHTMLAttributes, type ReactNode, createContext, useCallback, useContext, useRef, useState } from "react";
import { Link } from "react-router";
import { ApiError } from "../api/errors";
import type { EncounterStatus, EncounterSummary, JobStatus } from "../api/types";
import { JOB, STATUS, date, person } from "../lib/labels";

const VARIANT = {
  primary: "bg-brand text-white hover:bg-[#0a6764] disabled:bg-[#8fa3a8]",
  plain: "bg-white text-ink border border-[#b9c6cf] hover:bg-brand-tint disabled:text-[#74838f]",
  danger: "bg-white text-bad border border-bad/50 hover:bg-bad-tint disabled:opacity-50",
  quiet: "text-brand hover:bg-brand-tint disabled:opacity-50",
};
type Variant = keyof typeof VARIANT;
const BTN = "inline-flex items-center justify-center gap-2 min-h-11 rounded-lg px-4 py-2 font-semibold text-center";
export const Button = ({ variant = "plain", className = "", type = "button", ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) =>
  <button type={type} className={`${BTN} ${VARIANT[variant]} ${className}`} {...p} />;
export const ButtonLink = ({ to, variant = "plain", children }: { to: string; variant?: Variant; children: ReactNode }) =>
  <Link to={to} className={`${BTN} ${VARIANT[variant]}`}>{children}</Link>;

export const Field = ({ label, hint, error, children }: { label: string; hint?: string; error?: string; children: ReactNode }) => (
  <label className="block">
    <span className="mb-1 block text-sm font-semibold">{label}</span>
    {children}
    {hint && !error && <span className="mt-1 block text-sm text-soft">{hint}</span>}
    {error && <span role="alert" className="mt-1 block text-sm font-medium text-bad">{error}</span>}
  </label>
);

const TONE = { neutral: "bg-[#e8eef1] text-ink", brand: "bg-brand-tint text-brand-deep", ai: "bg-ai-tint text-ai", ok: "bg-ok-tint text-ok", bad: "bg-bad-tint text-bad" };
export type Tone = keyof typeof TONE;
export const Badge = ({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) =>
  <span className={`inline-block rounded-md px-2 py-0.5 text-sm font-medium ${TONE[tone]}`}>{children}</span>;
export const Notice = ({ tone = "neutral", children, action }: { tone?: Tone; children: ReactNode; action?: ReactNode }) => (
  <div role={tone === "bad" ? "alert" : "status"} className={`flex flex-wrap items-center justify-between gap-3 rounded-lg px-4 py-3 ${TONE[tone]}`}>
    <div className="min-w-0 flex-1 basis-60">{children}</div>{action}
  </div>
);

const STATUS_TONE: Partial<Record<EncounterStatus, Tone>> = { SELESAI: "ok", BATAL: "bad", KONSULTASI: "brand", TRIASE: "brand" };
export const StatusBadge = ({ status }: { status: EncounterStatus }) => <Badge tone={STATUS_TONE[status]}>{STATUS[status]}</Badge>;
export const AiBadge = ({ status }: { status: JobStatus }) => <Badge tone={status === "FAILED" ? "bad" : "ai"}>AI: {JOB[status]}</Badge>;

export const PageHead = ({ title, sub, action }: { title: string; sub?: ReactNode; action?: ReactNode }) => (
  <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
    <div><h1>{title}</h1>{sub && <p className="mt-1 text-soft">{sub}</p>}</div>{action}
  </div>
);

export const Empty = ({ children }: { children: ReactNode }) => <p className="py-8 text-center text-soft">{children}</p>;

/** Keadaan memuat, galat, dan ditolak yang sama untuk semua layar. */
export function Load<T>({ q, children }: { q: UseQueryResult<T>; children: (data: T) => ReactNode }) {
  if (q.data !== undefined) return <>{children(q.data)}</>;
  if (q.isPending) return <p role="status" className="py-10 text-center text-soft">Memuat…</p>;
  const denied = q.error instanceof ApiError && q.error.status === 403;
  return <Notice tone="bad" action={!denied && <Button onClick={() => q.refetch()}>Coba lagi</Button>}>{q.error?.message}</Notice>;
}

/** Identitas pasien selalu terlihat di layar klinis. */
export function PatientBar({ e, children }: { e: EncounterSummary; children?: ReactNode }) {
  return (
    <div className="no-print sticky top-0 z-10 -mx-4 -mt-5 mb-5 flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-line bg-white px-4 py-3 sm:-mx-8 sm:px-8">
      <span className="rounded-lg bg-brand-deep px-3 py-1 text-lg font-bold text-white tabular-nums">{e.queue_no}</span>
      <div className="min-w-0 flex-1 basis-52">
        <div className="text-lg font-bold leading-tight">{e.patient.full_name}</div>
        <div className="text-sm text-soft">{person(e.patient)}, lahir {date(e.patient.birth_date)}, No. RM {e.patient.mrn}</div>
      </div>
      <div className="flex flex-wrap items-center gap-2"><Badge>{e.unit.name}</Badge><StatusBadge status={e.status} />{children}</div>
    </div>
  );
}

export function Dialog({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  return (
    <RD.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <RD.Portal>
        <RD.Overlay className="fixed inset-0 z-30 bg-ink/50" />
        <RD.Content aria-describedby={undefined} className="fixed inset-x-3 top-1/2 z-40 mx-auto max-h-[90dvh] max-w-lg -translate-y-1/2 overflow-y-auto rounded-xl bg-white p-5 shadow-xl">
          <RD.Title className="mb-4 text-lg font-bold">{title}</RD.Title>
          {children}
        </RD.Content>
      </RD.Portal>
    </RD.Root>
  );
}

/** Dialog yang meminta alasan tertulis sebelum tindakan. */
export function ReasonDialog({ title, label = "Alasan", action, open, onClose, onSubmit }:
  { title: string; label?: string; action: string; open: boolean; onClose: () => void; onSubmit: (reason: string) => Promise<unknown> }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  return (
    <Dialog open={open} onClose={onClose} title={title}>
      <form onSubmit={async (ev) => {
        ev.preventDefault(); setBusy(true);
        try { await onSubmit(reason); setReason(""); onClose(); } catch (e) { toast((e as Error).message, true); } finally { setBusy(false); }
      }}>
        <Field label={label}><textarea required minLength={5} rows={3} className="field" value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <div className="mt-4 flex justify-end gap-2"><Button onClick={onClose}>Batal</Button><Button type="submit" variant="primary" disabled={busy}>{action}</Button></div>
      </form>
    </Dialog>
  );
}

const Toast = createContext<(msg: string, bad?: boolean) => void>(() => {});
export const useToast = () => useContext(Toast);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [t, setT] = useState<{ msg: string; bad: boolean } | null>(null);
  const timer = useRef(0);
  const show = useCallback((msg: string, bad = false) => {
    setT({ msg, bad }); clearTimeout(timer.current); timer.current = window.setTimeout(() => setT(null), bad ? 8000 : 4000);
  }, []);
  return (
    <Toast.Provider value={show}>
      {children}
      <div role={t?.bad ? "alert" : "status"} aria-live="polite" className="fixed inset-x-4 bottom-4 z-50 mx-auto max-w-md">
        {t && <div className={`flex items-start justify-between gap-3 rounded-lg px-4 py-3 text-white shadow-lg ${t.bad ? "bg-bad" : "bg-brand-deep"}`}>
          {t.msg}<button type="button" aria-label="Tutup pesan" className="px-1 font-bold" onClick={() => setT(null)}>×</button></div>}
      </div>
    </Toast.Provider>
  );
}
