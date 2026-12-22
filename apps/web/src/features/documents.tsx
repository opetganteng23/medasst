import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useParams } from "react-router";
import { PREVIEW, api } from "../api/client";
import type { ClinicalDocument, DocumentKind, Encounter, Note, Page } from "../api/types";
import { useAction, useFeature } from "../app/session";
import { Button, ButtonLink, Dialog, Empty, Field, Load, Notice, PageHead, PatientBar } from "../components/ui";
import { dateTime, today } from "../lib/labels";

export function Documents() {
  const { id } = useParams();
  const enc = useQuery({ queryKey: ["encounter", id], queryFn: () => api.get<Encounter>(`/encounters/${id}`) });
  return <Load q={enc}>{(e) => <><PatientBar e={e} />{e.note_id ? <Center e={e} noteId={e.note_id} /> : <Notice>Dokumen dibuat dari catatan yang sudah disetujui.</Notice>}</>}</Load>;
}

function Center({ e, noteId }: { e: Encounter; noteId: string }) {
  const letters = useFeature(e.unit.id, "docs.letters");
  const note = useQuery({ queryKey: ["note", noteId], queryFn: () => api.get<Note>(`/notes/${noteId}`) });
  const docs = useQuery({ queryKey: ["documents", e.id], queryFn: () => api.get<Page<ClinicalDocument>>(`/encounters/${e.id}/documents`) });
  const [asking, setAsking] = useState<"sick_leave" | "referral" | null>(null);
  const [shown, setShown] = useState<ClinicalDocument | null>(null);
  const [f, setF] = useState({ days: "2", start: today(), destination: "", reason: "" });
  const create = useAction((kind: DocumentKind) => api.post<ClinicalDocument>(`/encounters/${e.id}/documents`, { kind, fields: f }), (d) => { setAsking(null); setShown(d); });
  if (note.data && note.data.status !== "APPROVED") return <Notice action={<ButtonLink to={`/catatan/${e.id}`} variant="primary">Periksa catatan</ButtonLink>}>Dokumen dibuat dari catatan yang sudah disetujui.</Notice>;
  if (shown) return (
    <div className="max-w-2xl">
      <div className="no-print mb-4 flex justify-between gap-2"><Button onClick={() => setShown(null)}>Kembali</Button>{!PREVIEW && <Button variant="primary" onClick={() => window.print()}>Cetak</Button>}</div>
      <article className="card min-h-96"><h1 className="mb-6 text-center">{shown.title}</h1><p className="whitespace-pre-wrap">{shown.body}</p><p className="mt-12 text-right">{dateTime(shown.created_at)}<br /><br /><br /><b>{shown.created_by}</b></p></article>
    </div>);
  return (<>
    <PageHead title="Surat dan dokumen" action={<ButtonLink to={`/catatan/${e.id}`}>Kembali ke catatan</ButtonLink>} />
    <div className="mb-6 flex flex-wrap gap-2">
      {letters && <Button onClick={() => setAsking("sick_leave")}>Surat sakit</Button>}
      {letters && <Button onClick={() => setAsking("referral")}>Surat rujukan</Button>}
      <Button disabled={create.isPending} onClick={() => create.mutate("prescription")}>Resep</Button>
      <Button disabled={create.isPending} onClick={() => create.mutate("soap")}>Cetak SOAP</Button>
    </div>
    <Load q={docs}>{(d) => d.items.length ? <ul className="divide-y divide-line rounded-xl border border-line bg-white">{d.items.map((x) => <li key={x.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
      <div><div className="font-semibold">{x.title}</div><div className="text-sm text-soft">{dateTime(x.created_at)}, {x.created_by}</div></div><Button onClick={() => setShown(x)}>Buka</Button></li>)}</ul> : <Empty>Belum ada dokumen untuk kunjungan ini.</Empty>}</Load>
    <Dialog open={!!asking} onClose={() => setAsking(null)} title={asking === "referral" ? "Surat rujukan" : "Surat keterangan sakit"}>
      <form className="space-y-4" onSubmit={(ev) => { ev.preventDefault(); create.mutate(asking!); }}>
        {asking === "sick_leave" ? <><Field label="Lama istirahat (hari)"><input type="number" min={1} max={30} required className="field" value={f.days} onChange={(x) => setF({ ...f, days: x.target.value })} /></Field>
          <Field label="Mulai tanggal"><input type="date" required className="field" value={f.start} onChange={(x) => setF({ ...f, start: x.target.value })} /></Field></>
          : <><Field label="Tujuan rujukan"><input required className="field" value={f.destination} onChange={(x) => setF({ ...f, destination: x.target.value })} /></Field>
            <Field label="Alasan rujukan"><textarea required rows={3} className="field" value={f.reason} onChange={(x) => setF({ ...f, reason: x.target.value })} /></Field></>}
        <div className="flex justify-end gap-2"><Button onClick={() => setAsking(null)}>Batal</Button><Button type="submit" variant="primary" disabled={create.isPending}>Buat surat</Button></div>
      </form>
    </Dialog>
  </>);
}
