import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { DEMO, api } from "../api/client";
import type { Encounter, EncounterStatus, EncounterSummary, Page, Patient } from "../api/types";
import { useAction, useSession } from "../app/session";
import { Button, ButtonLink, Empty, Field, Load, Notice, PageHead, useToast, ReasonDialog } from "../components/ui";
import { date, person, today } from "../lib/labels";
import { VITALS } from "../lib/vitals";

const OPEN: EncounterStatus[] = ["TERDAFTAR", "MENUNGGU_TRIASE", "TRIASE", "MENUNGGU_DOKTER"];

/** Pasien yang pergi sebentar, misalnya ke laboratorium. Kunjungannya dilanjutkan dari tahap yang sama. */
export function HoldButton({ e }: { e: EncounterSummary }) {
  const { is } = useSession();
  const [open, setOpen] = useState(false), toast = useToast();
  const hold = useAction((reason: string) => api.post(`/encounters/${e.id}/transitions`, { to: "DITUNDA", reason }), () => toast(`Kunjungan ${e.queue_no} ditunda.`));
  if (DEMO || !(OPEN.includes(e.status) || (is("doctor") && ["KONSULTASI", "MENUNGGU_REVIEW"].includes(e.status)))) return null;
  return (<><Button variant="quiet" onClick={() => setOpen(true)}>Tunda</Button>
    <ReasonDialog title={`Tunda kunjungan ${e.queue_no}?`} label="Alasan menunda" action="Tunda kunjungan" open={open} onClose={() => setOpen(false)} onSubmit={(r) => hold.mutateAsync(r)} /></>);
}

export function ResumeButton({ e }: { e: EncounterSummary }) {
  const toast = useToast();
  const resume = useAction(async () => {
    const { held_from } = await api.get<Encounter>(`/encounters/${e.id}`);
    return api.post(`/encounters/${e.id}/transitions`, { to: held_from });
  }, () => toast(`Kunjungan ${e.queue_no} dilanjutkan.`));
  if (e.status !== "DITUNDA") return null;
  return <Button disabled={resume.isPending} onClick={() => resume.mutate(undefined)}>Lanjutkan kunjungan</Button>;
}

/** Kunjungan yang belum selesai kemarin, atau yang dimasukkan dari formulir kertas, dibuka lewat tanggalnya. */
export function DayPicker({ day, onChange }: { day: string; onChange: (d: string) => void }) {
  if (DEMO) return null;
  return <label className="flex items-center gap-2 text-sm text-soft">Tanggal<input type="date" className="field w-auto!" max={today()} value={day} onChange={(x) => onChange(x.target.value || today())} /></label>;
}

/** Data ganda diarahkan ke pasien yang benar. Data asalnya tidak dihapus. */
export function MergePatient() {
  const { patientId } = useParams(), go = useNavigate(), toast = useToast();
  const [term, setTerm] = useState(""), [target, setTarget] = useState<Patient | null>(null);
  const from = useQuery({ queryKey: ["patient", patientId], queryFn: () => api.get<Patient>(`/patients/${patientId}`) });
  const found = useQuery({ queryKey: ["patients", term], enabled: term.length > 1, queryFn: () => api.get<Page<Patient>>(`/patients?q=${encodeURIComponent(term)}`) });
  const merge = useAction((reason: string) => api.post<Patient>(`/patients/${patientId}/merge`, { into_id: target!.id, reason }), (p) => { toast(`Data digabung ke ${p.full_name}, No. RM ${p.mrn}.`); go("/pasien"); });
  const describe = (p: Patient) => `${person(p)}, lahir ${date(p.birth_date)}, No. RM ${p.mrn}${p.nik_masked ? `, NIK ${p.nik_masked}` : ""}`;
  return (<>
    <PageHead title="Gabungkan data ganda" sub="Untuk satu orang yang terdaftar dua kali." />
    <Load q={from}>{(p) => (
      <div className="max-w-3xl space-y-5">
        <section className="card"><h2>Data yang akan digabung</h2><p className="mt-1 font-semibold">{p.full_name}</p><p className="text-soft">{describe(p)}</p></section>
        <section className="card"><h2>Pasien yang dipakai seterusnya</h2>
          <form className="mt-2 flex flex-wrap items-end gap-3" onSubmit={(ev) => { ev.preventDefault(); setTerm(String(new FormData(ev.currentTarget).get("q")).trim()); }}>
            <div className="flex-1 basis-60"><Field label="Cari nama, No. RM, atau NIK"><input name="q" type="search" className="field" defaultValue={p.full_name} /></Field></div><Button type="submit">Cari</Button></form>
          {term.length > 1 && <Load q={found}>{(d) => { const list = d.items.filter((x) => x.id !== p.id); return list.length ? <ul className="mt-3 divide-y divide-line">{list.map((x) => (
            <li key={x.id} className="flex flex-wrap items-center gap-3 py-3"><div className="min-w-0 flex-1 basis-52"><b>{x.full_name}</b><div className="text-sm text-soft">{describe(x)}</div></div>
              <Button onClick={() => setTarget(x)}>Gabungkan ke sini</Button></li>))}</ul> : <Empty>Tidak ada pasien lain yang cocok.</Empty>; }}</Load>}</section>
        <Notice tone="ai">Kunjungan dan alergi kedua data akan terbaca di satu pasien. Penggabungan tidak bisa dibatalkan dari layar ini, jadi cocokkan nama, tanggal lahir, dan NIK lebih dulu.</Notice>
        <ButtonLink to="/pasien">Kembali</ButtonLink>
        <ReasonDialog title={`Gabungkan No. RM ${p.mrn} ke No. RM ${target?.mrn}?`} label="Alasan penggabungan" action="Gabungkan" open={!!target} onClose={() => setTarget(null)} onSubmit={(r) => merge.mutateAsync(r)} />
      </div>)}</Load>
  </>);
}

const Blank = ({ label, lines = 1 }: { label: string; lines?: number }) => (
  <div className="break-inside-avoid"><div className="text-sm font-semibold print:text-xs">{label}</div>{Array.from({ length: lines }, (_, i) => <div key={i} className="h-8 border-b border-ink/40 print:h-6" />)}</div>
);
/** Formulir kosong untuk dicetak dan disimpan di poli, dipakai saat sistem atau jaringan mati (MTS 5.6). */
export function PaperForm() {
  const { me } = useSession();
  return (<>
    <div className="no-print"><PageHead title="Formulir saat sistem mati" sub="Cetak beberapa lembar dan simpan di poli. Saat sistem pulih, daftarkan kunjungannya dengan waktu kejadian yang tertulis di formulir." action={<Button variant="primary" onClick={() => window.print()}>Cetak</Button>} /></div>
    <article className="card max-w-3xl space-y-4 print:space-y-2.5">
      <div className="text-center"><div className="font-semibold">{me.memberships.find((m) => m.facility)?.facility?.name}</div><div className="text-lg font-bold">Formulir pelayanan saat sistem mati</div></div>
      <div className="grid grid-cols-2 gap-x-6 gap-y-2"><Blank label="Nama lengkap" /><Blank label="No. RM atau NIK" /><Blank label="Tanggal lahir" /><Blank label="Jenis kelamin" /><Blank label="Tanggal dan jam pelayanan" /><Blank label="Poli dan dokter" /></div>
      <Blank label="Alergi (tulis TIDAK ADA bila sudah ditanyakan)" />
      <Blank label="Keluhan utama" lines={2} />
      <div className="grid grid-cols-3 gap-x-4 gap-y-2 print:grid-cols-5">{VITALS.map((v) => <Blank key={v.key} label={`${v.label} (${v.unit})`} />)}</div>
      <Blank label="Riwayat dan pemeriksaan fisik" lines={4} />
      <Blank label="Diagnosis" lines={2} />
      <Blank label="Resep: obat, kekuatan, dosis, frekuensi, lama" lines={4} />
      <Blank label="Tindakan, edukasi, dan tindak lanjut" lines={2} />
      <div className="grid grid-cols-2 gap-x-6"><Blank label="Nama dan paraf perawat" /><Blank label="Nama dan paraf dokter" /></div>
      <p className="text-sm">Sudah dimasukkan ke sistem oleh ____________________ pada ____________________</p>
    </article>
  </>);
}
