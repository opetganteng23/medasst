import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { DEMO, api } from "../api/client";
import type { Facility, Page, Schedule, Unit } from "../api/types";
import { useAction, useSession } from "../app/session";
import { Badge, Button, Dialog, Field, Load, PageHead, useToast } from "../components/ui";

export function FacilitySettings() {
  const { facilityId } = useSession();
  const f = useQuery({ queryKey: ["facility", facilityId], enabled: !!facilityId, queryFn: () => api.get<Facility>(`/facilities/${facilityId}`) });
  const u = useQuery({ queryKey: ["units"], queryFn: () => api.get<Page<Unit>>("/units") });
  return (<>
    <PageHead title="Fasilitas dan poli" />
    <div className="max-w-3xl space-y-5">
      <Load q={f}>{(x) => <FacilityForm key={x.consent_version} f={x} />}</Load>
      <Load q={u}>{(d) => <>{d.items.map((x) => <UnitCard key={x.id} u={x} />)}</>}</Load>
      {!DEMO && facilityId && <><NewUnit facilityId={facilityId} /><Templates facilityId={facilityId} /><Vocab facilityId={facilityId} /></>}
    </div>
  </>);
}

function FacilityForm({ f }: { f: Facility }) {
  const toast = useToast();
  const [v, setV] = useState({ consent_text: f.consent_text, audio_days: f.audio_days, transcript_days: f.transcript_days });
  const save = useAction(() => api.patch<Facility>(`/facilities/${f.id}`, v), () => toast("Pengaturan tersimpan."));
  return (
    <form className="card space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(undefined); }}>
      <h2>{f.name}</h2>
      <Field label={`Teks persetujuan rekaman (versi ${f.consent_version.replace("v", "")})`} hint="Mengubah teks membuat versi baru. Persetujuan lama tetap memakai versi lamanya."><textarea required minLength={20} rows={4} className="field" value={v.consent_text} onChange={(e) => setV({ ...v, consent_text: e.target.value })} /></Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Simpan audio (hari)" hint="Dihitung sejak catatan disetujui, maksimal 30."><input type="number" min={1} max={30} required className="field" value={v.audio_days} onChange={(e) => setV({ ...v, audio_days: Number(e.target.value) })} /></Field>
        <Field label="Simpan transkrip (hari)" hint="Maksimal 90."><input type="number" min={1} max={90} required className="field" value={v.transcript_days} onChange={(e) => setV({ ...v, transcript_days: Number(e.target.value) })} /></Field>
      </div>
      <div className="flex justify-end"><Button type="submit" variant="primary" disabled={save.isPending}>Simpan pengaturan</Button></div>
    </form>
  );
}

function UnitCard({ u }: { u: Unit }) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const set = useAction((status: string) => api.patch(`/units/${u.id}`, { status }), () => toast("Status poli diubah."));
  return (
    <section className="card">
      <div className="flex flex-wrap items-center gap-3"><h2 className="flex-1">{u.name}</h2>{u.status === "inactive" && <Badge>Nonaktif</Badge>}
        {!DEMO && <><Button variant="quiet" onClick={() => setOpen(true)}>Atur jadwal</Button><Button variant="quiet" disabled={set.isPending} onClick={() => set.mutate(u.status === "active" ? "inactive" : "active")}>{u.status === "active" ? "Nonaktifkan" : "Aktifkan"}</Button></>}</div>
      {u.doctors.map((k) => <div key={k.id} className="mt-2">{k.full_name}<span className="block text-sm text-soft">{k.schedule || "Jadwal belum diisi"}</span></div>)}
      {!u.doctors.length && <p className="text-soft">Belum ada dokter. Undang dokternya di menu Pengguna dan role.</p>}
      <Dialog open={open} onClose={() => setOpen(false)} title={`Jadwal ${u.name}`}><Schedules u={u} /></Dialog>
    </section>
  );
}

const DAYS = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"];
function Schedules({ u }: { u: Unit }) {
  const q = useQuery({ queryKey: ["schedules", u.id], queryFn: () => api.get<Page<Schedule>>(`/schedules?unit_id=${u.id}`) });
  const [f, setF] = useState({ doctor_id: u.doctors.length === 1 ? u.doctors[0].id : "", weekday: 1, starts: "08:00", ends: "14:00" });
  const add = useAction(() => api.post("/schedules", { ...f, unit_id: u.id }));
  const remove = useAction((id: string) => api.del(`/schedules/${id}`));
  return (
    <div className="space-y-5">
      <Load q={q}>{(d) => <ul className="divide-y divide-line">{d.items.map((s) => <li key={s.id} className="flex items-center justify-between gap-3 py-1">
        <span>{DAYS[s.weekday - 1]}, {s.starts} sampai {s.ends}<span className="block text-sm text-soft">{u.doctors.find((x) => x.id === s.doctor_id)?.full_name}</span></span>
        <Button variant="quiet" disabled={remove.isPending} onClick={() => remove.mutate(s.id)}>Hapus</Button></li>)}{!d.items.length && <li className="text-soft">Belum ada jadwal.</li>}</ul>}</Load>
      {u.doctors.length > 0 && <form className="space-y-4 border-t border-line pt-4" onSubmit={(e) => { e.preventDefault(); add.mutate(undefined); }}>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Dokter"><select required className="field" value={f.doctor_id} onChange={(e) => setF({ ...f, doctor_id: e.target.value })}><option value="" disabled>Pilih dokter</option>{u.doctors.map((x) => <option key={x.id} value={x.id}>{x.full_name}</option>)}</select></Field>
          <Field label="Hari"><select className="field" value={f.weekday} onChange={(e) => setF({ ...f, weekday: Number(e.target.value) })}>{DAYS.map((x, i) => <option key={x} value={i + 1}>{x}</option>)}</select></Field>
          <Field label="Mulai"><input type="time" required className="field" value={f.starts} onChange={(e) => setF({ ...f, starts: e.target.value })} /></Field>
          <Field label="Selesai"><input type="time" required className="field" value={f.ends} onChange={(e) => setF({ ...f, ends: e.target.value })} /></Field></div>
        <div className="flex justify-end"><Button type="submit" variant="primary" disabled={add.isPending}>Tambah jadwal</Button></div></form>}
    </div>
  );
}

function NewUnit({ facilityId }: { facilityId: string }) {
  const [name, setName] = useState(""), toast = useToast();
  const add = useAction(() => api.post<Unit>("/units", { facility_id: facilityId, name }), (u) => { setName(""); toast(`${u.name} ditambahkan.`); });
  return <Adder title="Tambah poli" busy={add.isPending} onAdd={() => add.mutate(undefined)}><Field label="Nama poli"><input required minLength={2} className="field" value={name} onChange={(e) => setName(e.target.value)} /></Field></Adder>;
}
const Adder = ({ title, sub, list, children, busy, onAdd }: { title: string; sub?: string; list?: ReactNode; children: ReactNode; busy: boolean; onAdd: () => void }) => (
  <section className="card"><h2>{title}</h2>{sub && <p className="text-sm text-soft">{sub}</p>}{list}
    <form className="mt-3 space-y-3" onSubmit={(e) => { e.preventDefault(); onAdd(); }}>{children}<div className="flex justify-end"><Button type="submit" disabled={busy}>Tambah</Button></div></form></section>
);

function Templates({ facilityId }: { facilityId: string }) {
  const q = useQuery({ queryKey: ["templates", facilityId], queryFn: () => api.get<Page<{ id: string; name: string; body: string }>>(`/facilities/${facilityId}/note-templates`) });
  const [f, setF] = useState({ name: "", body: "" });
  const add = useAction(() => api.post(`/facilities/${facilityId}/note-templates`, f), () => setF({ name: "", body: "" }));
  const remove = useAction((id: string) => api.del(`/note-templates/${id}`));
  return (
    <Adder title="Templat catatan" sub="Teks siap pakai untuk dokter saat menulis catatan." busy={add.isPending} onAdd={() => add.mutate(undefined)}
      list={<Load q={q}>{(d) => <ul className="mt-2 divide-y divide-line">{d.items.map((x) => <li key={x.id} className="flex items-center justify-between gap-3 py-1"><span className="min-w-0"><b>{x.name}</b><span className="block truncate text-sm text-soft">{x.body}</span></span><Button variant="quiet" disabled={remove.isPending} onClick={() => remove.mutate(x.id)}>Hapus</Button></li>)}</ul>}</Load>}>
      <Field label="Nama templat"><input required minLength={2} className="field" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
      <Field label="Isi"><textarea required rows={3} className="field" value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} /></Field>
    </Adder>
  );
}

function Vocab({ facilityId }: { facilityId: string }) {
  const q = useQuery({ queryKey: ["vocab", facilityId], queryFn: () => api.get<Page<{ id: string; term: string }>>(`/facilities/${facilityId}/vocab-terms`) });
  const [term, setTerm] = useState("");
  const add = useAction(() => api.post(`/facilities/${facilityId}/vocab-terms`, { term }), () => setTerm(""));
  const remove = useAction((id: string) => api.del(`/vocab-terms/${id}`));
  return (
    <Adder title="Kosakata rekaman" sub="Nama obat atau istilah lokal yang sering salah ditulis dari suara." busy={add.isPending} onAdd={() => add.mutate(undefined)}
      list={<Load q={q}>{(d) => <ul className="mt-2 flex flex-wrap gap-2">{d.items.map((x) => <li key={x.id} className="flex items-center rounded-lg bg-brand-tint pl-3">{x.term}<button type="button" aria-label={`Hapus ${x.term}`} className="min-h-11 px-3 font-bold" disabled={remove.isPending} onClick={() => remove.mutate(x.id)}>×</button></li>)}</ul>}</Load>}>
      <Field label="Istilah"><input required minLength={2} maxLength={100} className="field" value={term} onChange={(e) => setTerm(e.target.value)} /></Field>
    </Adder>
  );
}
