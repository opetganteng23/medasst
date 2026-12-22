import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "react-router";
import { DEMO, api } from "../api/client";
import { ApiError } from "../api/errors";
import type { AnyItem, Encounter, Finding, Note, Page, Patient, Soap, Transcript } from "../api/types";
import { useAction } from "../app/session";
import { AiStatus, STOPPED, useJob } from "../components/recorder";
import { Badge, Button, ButtonLink, Dialog, Field, Load, Notice, PatientBar, ReasonDialog, useToast } from "../components/ui";
import { date, dateTime } from "../lib/labels";
import { type Group, type ItemType, SOAP_LAYOUT, blankItem, fillEmpty, getAt, itemText, listItems, setAt, soapToText } from "../lib/soap";
import { roleName } from "./consultation";
import { AllergyNotice } from "./overview";

export function Review() {
  const { id } = useParams();
  const enc = useQuery({ queryKey: ["encounter", id], queryFn: () => api.get<Encounter>(`/encounters/${id}`) });
  const noteId = enc.data?.note_id;
  const note = useQuery({ queryKey: ["note", noteId], enabled: !!noteId, refetchOnWindowFocus: false, queryFn: () => api.get<Note>(`/notes/${noteId}`) });
  return <Load q={enc}>{(e) => (<>
    <PatientBar e={e} />
    {!e.note_id ? <Notice action={<ButtonLink to={`/konsultasi/${e.id}`} variant="primary">Buka konsultasi</ButtonLink>}>Kunjungan ini belum punya catatan.</Notice>
      : <Load q={note}>{(n) => (["DRAFT", "IN_REVIEW"].includes(n.status) ? <Editor key={n.id} e={e} initial={n} /> : <Approved e={e} n={n} />)}</Load>}
  </>)}</Load>;
}

const useTranscript = (e: Encounter) => useQuery({ queryKey: ["transcript", e.recording_id], enabled: !!e.recording_id, queryFn: () => api.get<Transcript>(`/recordings/${e.recording_id}/transcript`) });

function TranscriptPane({ e, active }: { e: Encounter; active: string | null }) {
  const q = useTranscript(e);
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => { if (active) ref.current?.scrollIntoView({ block: "center", behavior: "smooth" }); }, [active]);
  return (
    <aside className="card lg:sticky lg:top-24 lg:max-h-[calc(100dvh-8rem)] lg:overflow-y-auto">
      <h2 className="mb-3">Transkrip</h2>
      <Load q={q}>{(t) => <ul className="space-y-3">{t.segments.map((s) => (
        <li key={s.id} ref={s.id === active ? ref : undefined} className={`rounded-lg px-3 py-2 ${s.id === active ? "bg-ai-tint ring-2 ring-ai" : ""}`}>
          <div className="text-sm font-semibold text-soft">{roleName(t.confirmed_roles, s.speaker)}{s.start_ms != null && `, ${Math.floor(s.start_ms / 60000)}:${String(Math.floor(s.start_ms / 1000) % 60).padStart(2, "0")}`}</div>{s.text}
        </li>))}</ul>}</Load>
    </aside>
  );
}

// ---------- draf yang sedang diperiksa ----------
type SaveState = "saved" | "saving" | "conflict" | "error";
const UNSURE = ["SAF-016"];       // sama dengan centang "AI tidak yakin" di isiannya, jadi tidak ditampilkan dua kali

/** Menyimpan otomatis satu per satu, supaya versi catatan tidak saling mendahului. */
function useDraft(initial: Note) {
  const [soap, setSoap] = useState(initial.soap);
  const [server, setServer] = useState(initial);
  const [state, setState] = useState<SaveState>("saved");
  const [problem, setProblem] = useState("");
  const latest = useRef(initial.soap), version = useRef(initial.version), busy = useRef(false), dirty = useRef(false), timer = useRef(0);
  const flush = useCallback(async () => {
    clearTimeout(timer.current);
    if (busy.current || !dirty.current) return;
    busy.current = true;
    try {
      while (dirty.current) {
        dirty.current = false;
        const n = await api.patch<Note>(`/notes/${initial.id}`, { version: version.current, soap: latest.current });
        version.current = n.version; setServer(n);
      }
      setState("saved");
    } catch (e) {
      dirty.current = true;
      setProblem((e as Error).message);
      setState(e instanceof ApiError && e.code === "NOTE_VERSION_CONFLICT" ? "conflict" : "error");
    } finally { busy.current = false; }
  }, [initial.id]);
  const change = (next: Soap) => {
    latest.current = next; dirty.current = true; setSoap(next);
    if (state === "conflict") return;
    setState("saving"); clearTimeout(timer.current); timer.current = window.setTimeout(flush, 500);
  };
  useEffect(() => () => { void flush(); }, [flush]);
  return { soap, server, setServer, state, problem, change, flush };
}

function Editor({ e, initial }: { e: Encounter; initial: Note }) {
  const { soap, server, setServer, state, problem, change, flush } = useDraft(initial);
  const [active, setActive] = useState<string | null>(null);
  const [approving, setApproving] = useState(false);
  const patient = useQuery({ queryKey: ["patient", e.patient.id], queryFn: () => api.get<Patient>(`/patients/${e.patient.id}`) });
  const unconfirmed = listItems(soap).filter((i) => i.item.perlu_konfirmasi).length;
  const open = server.findings.filter((f) => !f.resolution && !UNSURE.includes(f.rule));
  const blocking = open.filter((f) => f.blocking).length;
  const [suggestion, setSuggestion] = useState(initial.ai_suggestion ?? null);
  const hasTranscript = !!e.recording_id && (server.origin === "AI" || !!suggestion);
  const wait = state === "conflict" ? "Catatan berubah di tab lain." : state === "error" ? "Perubahan belum tersimpan." : state === "saving" ? "Menyimpan…"
    : blocking || unconfirmed ? [blocking && `${blocking} peringatan harus diselesaikan`, unconfirmed && `${unconfirmed} isian perlu dipastikan`].filter(Boolean).join(", ") + "." : "Siap disetujui.";
  return (<>
    <div className="mb-5 space-y-3">
      <div><h1>{server.previous_id ? "Koreksi catatan" : "Periksa catatan"}</h1>
        <p className="text-soft">{server.origin === "AI" ? "Draf ini disusun AI dari rekaman, dan belum menjadi catatan medis sampai Anda menyetujuinya." : "Catatan manual."}{server.amend_reason && ` Alasan koreksi: ${server.amend_reason}`}</p></div>
      {(server.origin === "AI" || suggestion) && <AiStatus />}
      {state === "conflict" && <Notice tone="bad" action={<Button onClick={() => location.reload()}>Muat ulang</Button>}>Catatan ini sudah diubah di tab lain. Perubahan terakhir di tab ini belum tersimpan, salin dulu bila masih diperlukan.</Notice>}
      {state === "error" && <Notice tone="bad" action={<Button onClick={() => flush()}>Simpan lagi</Button>}>{problem} Perubahan belum tersimpan. Jangan tutup halaman ini.</Notice>}
      <Load q={patient}>{(p) => <AllergyNotice p={p} />}</Load>
      {open.length > 0 && <FindingList noteId={server.id} findings={open} onResolved={setServer} settled={state === "saved"} />}
      {server.origin === "MANUAL" && <Suggestion e={e} soap={soap} draft={suggestion} noteId={server.id} onDraft={setSuggestion} onUse={change} />}
      {soap.bagian_tidak_jelas.length > 0 && <Notice tone="ai"><b>Tidak jelas di rekaman:</b> {soap.bagian_tidak_jelas.join(" ")}</Notice>}
    </div>
    <div className={hasTranscript ? "grid items-start gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]" : "max-w-3xl"}>
      {hasTranscript && <div className="order-2 lg:order-1"><TranscriptPane e={e} active={active} /></div>}
      <div className="order-1 space-y-5 lg:order-2">
        {SOAP_LAYOUT.map((s) => (
          <section key={s.title} className="card"><h2 className="text-lg font-bold text-brand">{s.title}</h2>
            {s.groups.map((g) => <GroupEditor key={g.path} g={g} soap={soap} onChange={change} findings={open} onEvidence={(seg) => { setActive(null); requestAnimationFrame(() => setActive(seg)); }} />)}
          </section>))}
      </div>
    </div>
    <div className="no-print sticky bottom-0 z-10 -mx-4 mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-line bg-white px-4 py-3 sm:-mx-8 sm:px-8">
      <span role="status" className={`flex-1 font-semibold ${blocking || unconfirmed ? "" : "text-ok"}`}>{wait}</span>
      <VoidButton n={server} />
      <Button variant="primary" disabled={state !== "saved" || blocking + unconfirmed > 0} onClick={() => setApproving(true)}>Setujui catatan</Button>
    </div>
    <ApproveDialog e={e} note={server} open={approving} onClose={() => setApproving(false)} />
  </>);
}

/** Rekaman yang selesai diproses setelah dokter menulis sendiri. Drafnya hanya ditawarkan. */
function Suggestion({ e, soap, draft, noteId, onDraft, onUse }: { e: Encounter; soap: Soap; draft: Soap | null; noteId: string; onDraft: (s: Soap | null) => void; onUse: (s: Soap) => void }) {
  const [open, setOpen] = useState(false), [used, setUsed] = useState(false);
  const status = useJob(draft ? null : e.job_id).data?.status;
  useEffect(() => { if (status === "READY_FOR_REVIEW") void api.get<Note>(`/notes/${noteId}`).then((n) => onDraft(n.ai_suggestion ?? null)).catch(() => null); }, [status, noteId, onDraft]);
  if (used) return null;
  if (!draft) return status && status !== "READY_FOR_REVIEW" && !STOPPED.includes(status)
    ? <Notice action={status === "AWAITING_SPEAKERS" && <ButtonLink to={`/konsultasi/${e.id}`}>Pastikan pembicara</ButtonLink>}>{status === "AWAITING_SPEAKERS" ? "Transkrip rekaman sudah siap. Pastikan siapa yang berbicara supaya draf AI bisa dibuat." : "Rekaman masih diproses. Drafnya ditawarkan di sini saat siap."}</Notice> : null;
  return (<>
    <Notice tone="ai" action={<Button onClick={() => setOpen(true)}>Lihat draf AI</Button>}>Draf AI dari rekaman sudah siap. Tulisan Anda tidak berubah.</Notice>
    <Dialog open={open} onClose={() => setOpen(false)} title="Draf AI dari rekaman">
      <pre className="whitespace-pre-wrap font-sans">{soapToText(draft)}</pre>
      <div className="mt-4 flex flex-wrap justify-end gap-2"><Button onClick={() => setOpen(false)}>Tutup</Button>
        <Button variant="primary" onClick={() => { onUse(fillEmpty(soap, draft)); setUsed(true); setOpen(false); }}>Isi bagian yang masih kosong</Button></div>
    </Dialog></>);
}

function FindingList({ noteId, findings, onResolved, settled }: { noteId: string; findings: Finding[]; onResolved: (n: Note) => void; settled: boolean }) {
  const [picked, setPicked] = useState<Finding | null>(null);
  const resolve = (f: Finding, reason: string) => api.post<Note>(`/safety-findings/${encodeURIComponent(f.id)}/resolve`, { note_id: noteId, reason }).then(onResolved);
  const seen = useAction((f: Finding) => resolve(f, "Sudah dilihat"));
  return (
    <section className="card"><h2>Peringatan keselamatan</h2>
      <ul className="mt-2 divide-y divide-line">{[...findings].sort((a, b) => Number(b.blocking) - Number(a.blocking)).map((f) => (
        <li key={f.id} className="flex flex-wrap items-center gap-3 py-2.5">
          <Badge tone={f.blocking ? "bad" : "neutral"}>{f.severity === "critical" ? "Kritis" : f.blocking ? "Harus diselesaikan" : "Perhatian"}</Badge>
          <span className="min-w-0 flex-1 basis-60">{f.message}</span>
          {f.blocking && f.bypassable && <Button variant="quiet" disabled={!settled} onClick={() => setPicked(f)}>Lanjut dengan alasan</Button>}
          {!f.blocking && <Button variant="quiet" disabled={!settled || seen.isPending} onClick={() => seen.mutate(f)}>Sudah dilihat</Button>}
        </li>))}</ul>
      <ReasonDialog title="Lanjut walau ada peringatan?" label="Alasan klinis (tercatat atas nama Anda)" action="Simpan alasan" open={!!picked} onClose={() => setPicked(null)} onSubmit={(r) => resolve(picked!, r)} />
    </section>
  );
}

const SPEC: Record<ItemType, [string, string, string[]?][]> = {
  isian: [["label", "Label"], ["nilai", "Isi"]],
  diagnosis: [["nama", "Diagnosis"], ["jenis", "Jenis", ["kerja", "banding"]], ["icd10_kode", "Kode ICD-10"], ["icd10_nama", "Nama ICD-10"]],
  resep: [["nama_obat", "Obat"], ["kekuatan", "Kekuatan"], ["dosis", "Dosis"], ["frekuensi", "Frekuensi"], ["rute", "Rute"], ["durasi", "Durasi"], ["jumlah", "Jumlah"], ["instruksi", "Instruksi"]],
  order: [["pemeriksaan", "Pemeriksaan"], ["alasan", "Alasan"]],
};

function GroupEditor({ g, soap, onChange, findings, onEvidence }: { g: Group; soap: Soap; onChange: (s: Soap) => void; findings: Finding[]; onEvidence: (seg: string) => void }) {
  const [editing, setEditing] = useState<number | null>(null);
  const v = getAt(soap, g.path);
  const items: AnyItem[] = Array.isArray(v) ? v : v ? [v] : [];
  const put = (next: AnyItem[]) => onChange(setAt(soap, g.path, g.single ? next[0] ?? null : next));
  const replace = (i: number, patch: Partial<AnyItem>) => put(items.map((x, j) => (j === i ? ({ ...x, ...patch } as AnyItem) : x)));
  return (
    <div className="mt-4">
      <h3 className="text-sm font-semibold text-soft">{g.label}</h3>
      {items.map((item, i) => {
        const path = g.single ? g.path : `${g.path}[${i}]`;
        const bad = findings.some((f) => f.path === path && f.blocking);
        if (editing === i) return <ItemForm key={i} item={item} type={g.type} onCancel={() => { setEditing(null); if (!itemText(item, g.label).trim()) put(items.filter((_, j) => j !== i)); }}
          onSave={(patch) => { replace(i, { ...patch, source_type: "MANUAL", source_id: "", bukti: "", bukti_valid: null, waktu: "", perlu_konfirmasi: false,
            ...(item.source_type !== "MANUAL" && { diubah_dokter: true }), ...(g.type === "diagnosis" && { diucapkan_dokter: true }) } as Partial<AnyItem>); setEditing(null); }} />;
        const source = item.diubah_dokter ? <Badge tone="ok">Dikoreksi dokter</Badge> : item.source_type === "MANUAL" ? <Badge>Manual</Badge>
          : item.source_type === "TRIAGE" ? <Badge tone="brand">Dari triase</Badge> : <Badge tone="ai">Diisi AI</Badge>;
        return (
          <div key={i} className={`mt-2 rounded-lg border p-3 ${bad ? "border-bad" : "border-line"}`}>
            <p className="font-medium">{itemText(item, g.label)}</p>
            <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1">
              {source}
              {item.bukti && item.bukti_valid && <button type="button" className="min-h-8 text-left text-sm text-brand underline underline-offset-2" onClick={() => onEvidence(item.source_id)}>“{item.bukti}” {item.waktu}</button>}
              {item.bukti_valid === false && <span className="text-sm font-semibold text-bad">Bukti tidak ditemukan di transkrip</span>}
              <span className="ml-auto flex">
                {item.bukti_valid === false && <Button variant="quiet" onClick={() => replace(i, { source_type: "MANUAL", source_id: "", bukti: "", bukti_valid: null, waktu: "", perlu_konfirmasi: false, diubah_dokter: true })}>Tandai manual</Button>}
                <Button variant="quiet" aria-label={`Ubah ${itemText(item)}`} onClick={() => setEditing(i)}>Ubah</Button>
                <Button variant="quiet" aria-label={`Hapus ${itemText(item)}`} onClick={() => put(items.filter((_, j) => j !== i))}>Hapus</Button>
              </span>
            </div>
            {"diucapkan_dokter" in item && !item.diucapkan_dokter && <Button className="mt-2" onClick={() => replace(i, { diucapkan_dokter: true, source_type: "MANUAL", source_id: "", bukti: "", bukti_valid: null, waktu: "", perlu_konfirmasi: false, diubah_dokter: true })}>Benar, ini diagnosis saya</Button>}
            {item.perlu_konfirmasi && <label className="mt-2 flex min-h-11 items-center gap-2 rounded-lg bg-ai-tint px-3 text-ai"><input type="checkbox" checked={false} onChange={() => replace(i, { perlu_konfirmasi: false })} />AI tidak yakin. Centang bila isian ini sudah benar.</label>}
          </div>);
      })}
      {!items.length && <span className="mr-2">Tidak dibahas.</span>}
      {(!g.single || !items.length) && editing == null && <Button variant="quiet" className="-ml-2" aria-label={`Tambah ${g.label}`} onClick={() => { put([...items, blankItem(g.type, g.type === "isian" ? g.label : "")]); setEditing(items.length); }}>Tambah</Button>}
    </div>
  );
}

function ItemForm({ item, type, onSave, onCancel }: { item: AnyItem; type: ItemType; onSave: (patch: Record<string, string>) => void; onCancel: () => void }) {
  const src = item as unknown as Record<string, string | null>;
  const [v, setV] = useState(() => Object.fromEntries(SPEC[type].map(([k]) => [k, src[k] ?? ""])));
  const main = type === "isian" ? "nilai" : SPEC[type][0][0];
  return (
    <form className="mt-2 rounded-lg border-2 border-brand p-3" onSubmit={(ev) => { ev.preventDefault(); onSave(v); }}>
      <div className="grid gap-3 sm:grid-cols-2">{SPEC[type].map(([k, label, options]) => (
        <Field key={k} label={label}>{options ? <select className="field" value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })}>{options.map((o) => <option key={o}>{o}</option>)}</select>
          : <input className="field" autoFocus={k === main} required={k === main} value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} />}</Field>))}</div>
      {type === "diagnosis" && !DEMO && <IcdSearch name={v.nama} onPick={(code, name) => setV({ ...v, icd10_kode: code, icd10_nama: name })} />}
      <div className="mt-3 flex justify-end gap-2"><Button onClick={onCancel}>Batal</Button><Button type="submit" variant="primary">Simpan isian</Button></div>
    </form>
  );
}

/** Saran kode dari daftar yang terpasang di server, dicari memakai nama diagnosis yang diketik. */
function IcdSearch({ name, onPick }: { name: string; onPick: (code: string, name: string) => void }) {
  const [text, setText] = useState("");
  const term = (text || name).trim();
  const q = useQuery({ queryKey: ["icd10", term], enabled: term.length > 1, placeholderData: (d) => d, queryFn: () => api.get<Page<{ code: string; name: string }>>(`/terminology/icd10?q=${encodeURIComponent(term)}`) });
  return (
    <div className="mt-3 rounded-lg bg-ground p-3"><Field label="Cari kode ICD-10"><input type="search" className="field" value={text} placeholder={name} onChange={(e) => setText(e.target.value)} /></Field>
      <div className="mt-2 flex max-h-44 flex-wrap gap-2 overflow-y-auto">{q.data?.items.map((x) => <button key={x.code} type="button" className="min-h-11 rounded-lg border border-line bg-white px-3 text-left hover:bg-brand-tint" onClick={() => onPick(x.code, x.name)}><b>{x.code}</b> {x.name}</button>)}
        {q.data?.items.length === 0 && <span className="text-sm text-soft">Tidak ada di daftar yang terpasang. Kodenya tetap bisa diketik sendiri.</span>}</div></div>
  );
}

/** Untuk catatan yang tertulis di pasien yang salah. Isinya tetap tersimpan, hanya tidak berlaku lagi. */
function VoidButton({ n }: { n: Note }) {
  const [open, setOpen] = useState(false), toast = useToast();
  const run = useAction((reason: string) => api.post<Note>(`/notes/${n.id}/void`, { reason }), () => toast("Catatan dibatalkan."));
  if (DEMO) return null;
  return (<><Button variant="danger" onClick={() => setOpen(true)}>Batalkan catatan</Button>
    <ReasonDialog title="Batalkan catatan ini?" label="Alasan pembatalan" action="Batalkan catatan" open={open} onClose={() => setOpen(false)} onSubmit={(r) => run.mutateAsync(r)} /></>);
}

const Identity = ({ e }: { e: Encounter }) => (
  <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 rounded-lg bg-ground p-4"><dt className="text-soft">Nama</dt><dd className="font-bold">{e.patient.full_name}</dd>
    <dt className="text-soft">Lahir</dt><dd className="font-bold">{date(e.patient.birth_date)}</dd><dt className="text-soft">No. RM</dt><dd className="font-bold tabular-nums">{e.patient.mrn}</dd></dl>
);

function ApproveDialog({ e, note, open, onClose }: { e: Encounter; note: Note; open: boolean; onClose: () => void }) {
  const [password, setPassword] = useState("");
  const qc = useQueryClient(), toast = useToast();
  const approve = useAction(() => api.post<Note>(`/notes/${note.id}/approve`, { version: note.version, password }), (n) => { qc.setQueryData(["note", n.id], n); toast("Catatan disetujui dan dikunci."); });
  return (
    <Dialog open={open} onClose={onClose} title="Setujui catatan medis">
      <form className="space-y-4" onSubmit={(ev) => { ev.preventDefault(); approve.mutate(undefined); }}>
        <p>Pastikan catatan ini milik pasien yang benar. Setelah disetujui, perubahan hanya bisa lewat koreksi.</p>
        <Identity e={e} />
        <Field label="Password Anda" hint={DEMO ? "Password demo: demo1234" : undefined}><input type="password" autoComplete="current-password" required className="field" value={password} onChange={(x) => setPassword(x.target.value)} /></Field>
        <div className="flex justify-end gap-2"><Button onClick={onClose}>Batal</Button><Button type="submit" variant="primary" disabled={approve.isPending}>Setujui</Button></div>
      </form>
    </Dialog>
  );
}

// ---------- catatan final ----------
export function SoapView({ soap }: { soap: Soap }): ReactNode {
  return SOAP_LAYOUT.map((s) => (
    <section key={s.title} className="card"><h2 className="text-lg font-bold text-brand">{s.title}</h2>
      {s.groups.map((g) => { const v = getAt(soap, g.path); const items = Array.isArray(v) ? v : v ? [v] : [];
        return items.length > 0 && <div key={g.path} className="mt-3"><h3 className="text-sm font-semibold text-soft">{g.label}</h3><ul>{items.map((i, n) => <li key={n}>{itemText(i, g.label)}</li>)}</ul></div>; })}
    </section>));
}

function Approved({ e, n }: { e: Encounter; n: Note }) {
  const [copying, setCopying] = useState(false);
  const [amending, setAmending] = useState(false);
  const toast = useToast();
  const previous = useQuery({ queryKey: ["note", n.previous_id], enabled: !!n.previous_id, queryFn: () => api.get<Note>(`/notes/${n.previous_id}`) });
  const copyText = useQuery({ queryKey: ["copy-text", n.id], enabled: copying, queryFn: () => api.get<{ text: string }>(`/notes/${n.id}/copy-text`) });
  const text = copyText.data?.text ?? "";
  const copy = useAction(async () => { await navigator.clipboard.writeText(text); await api.post(`/notes/${n.id}/copied`); }, () => { setCopying(false); toast("SOAP tersalin. Tempel di rekam medis pasien yang sama."); });
  const amend = useAction((reason: string) => api.post<Note>(`/notes/${n.id}/amend`, { reason }));
  return (<>
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3"><div><h1>Catatan medis</h1><p className="text-soft">Disetujui {n.approved_by}, {n.approved_at && dateTime(n.approved_at)}</p></div>
      <div className="no-print flex flex-wrap gap-2"><Button variant="primary" onClick={() => setCopying(true)}>Salin untuk SIMRS</Button><ButtonLink to={`/dokumen/${e.id}`}>Surat dan dokumen</ButtonLink><Button onClick={() => setAmending(true)}>Buat koreksi</Button><VoidButton n={n} /></div></div>
    <div className="max-w-3xl space-y-5">
      {n.simrs_outdated && <Notice tone="ai">Versi sebelum koreksi sudah pernah disalin. Perbarui juga catatan di SIMRS.</Notice>}
      <SoapView soap={n.soap} />
      {previous.data && <details className="card"><summary className="font-semibold">Versi sebelum koreksi ({n.amend_reason})</summary><pre className="mt-3 whitespace-pre-wrap font-sans">{soapToText(previous.data.soap)}</pre></details>}
    </div>
    <Dialog open={copying} onClose={() => setCopying(false)} title="Salin untuk SIMRS">
      <div className="space-y-4"><p>Buka pasien ini di SIMRS, lalu cocokkan nama dan No. RM sebelum menempel.</p><Identity e={e} />
        <Field label="Teks yang disalin"><textarea readOnly rows={6} className="field max-h-60 text-sm" value={text} onFocus={(x) => x.target.select()} /></Field>
        <div className="flex justify-end gap-2"><Button onClick={() => setCopying(false)}>Batal</Button><Button variant="primary" disabled={copy.isPending || !text} onClick={() => copy.mutate(undefined)}>Pasien cocok, salin</Button></div></div>
    </Dialog>
    <ReasonDialog title="Buat koreksi" label="Alasan koreksi" action="Buat koreksi" open={amending} onClose={() => setAmending(false)} onSubmit={(r) => amend.mutateAsync(r)} />
  </>);
}
