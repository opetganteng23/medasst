import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate, useParams } from "react-router";
import { z } from "zod";
import { DEMO, api } from "../api/client";
import { ApiError } from "../api/errors";
import type { Encounter, EncounterInput, EncounterSummary, Facility, Page, Patient, PatientInput, Sex, Unit } from "../api/types";
import { useAction, useSession } from "../app/session";
import { Button, ButtonLink, Empty, Field, Load, Notice, PageHead, ReasonDialog, useToast } from "../components/ui";
import { date, person, today } from "../lib/labels";

export function CancelButton({ e }: { e: EncounterSummary }) {
  const [open, setOpen] = useState(false);
  const cancel = useAction((reason: string) => api.post(`/encounters/${e.id}/transitions`, { to: "BATAL", reason }));
  if (![...(DEMO ? [] : ["DITUNDA"]), "TERDAFTAR", "MENUNGGU_TRIASE", "TRIASE", "MENUNGGU_DOKTER"].includes(e.status)) return null;
  return (<>
    <Button variant="quiet" onClick={() => setOpen(true)}>Batalkan</Button>
    <ReasonDialog title={`Batalkan kunjungan ${e.queue_no}?`} action="Batalkan kunjungan" open={open} onClose={() => setOpen(false)} onSubmit={(r) => cancel.mutateAsync(r)} />
  </>);
}

const PatientRow = ({ p }: { p: Patient }) => { const { is } = useSession(); return (
  <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
    <div className="min-w-0 flex-1 basis-52">
      <div className="font-semibold">{p.full_name}</div>
      <div className="text-sm text-soft">{person(p)}, lahir {date(p.birth_date)}, No. RM {p.mrn}{p.nik_masked && `, NIK ${p.nik_masked}`}</div>
    </div>
    <ButtonLink to={`/pasien/${p.id}/ubah`} variant="quiet">Ubah data</ButtonLink>
    {is("medical_records") && !DEMO && <ButtonLink to={`/pasien/${p.id}/gabung`} variant="quiet">Gabungkan data ganda</ButtonLink>}
    {is("registration") && <ButtonLink to={`/kunjungan/baru/${p.id}`} variant="primary">Daftarkan kunjungan</ButtonLink>}
  </li>
); };

export function Patients() {
  const [text, setText] = useState("");
  const [term, setTerm] = useState("");
  // Tiap pencarian tercatat di log aktivitas, jadi ditunggu sampai petugas berhenti mengetik.
  useEffect(() => { const t = setTimeout(() => setTerm(text.trim()), 300); return () => clearTimeout(t); }, [text]);
  const q = useQuery({ queryKey: ["patients", term], enabled: term.length > 1, queryFn: () => api.get<Page<Patient>>(`/patients?q=${encodeURIComponent(term)}`), placeholderData: (d) => d });
  return (<>
    <PageHead title="Pasien" sub="Cari dulu sebelum membuat pasien baru." action={<ButtonLink to="/pasien/baru">Pasien baru</ButtonLink>} />
    <Field label="Cari nama, No. RM, NIK, atau tanggal lahir" hint="Tanggal lahir ditulis seperti 31-12-1990."><input type="search" className="field" autoFocus value={text} onChange={(e) => setText(e.target.value)} /></Field>
    <div className="mt-4">{term.length < 2 ? <Empty>Ketik minimal 2 huruf untuk mencari.</Empty> : <Load q={q}>{(d) => d.items.length
      ? <ul className="divide-y divide-line rounded-xl border border-line bg-white">{d.items.map((p) => <PatientRow key={p.id} p={p} />)}</ul>
      : <Empty>Tidak ada pasien yang cocok. Periksa ejaannya, atau buat pasien baru.</Empty>}</Load>}</div>
  </>);
}

const patientSchema = z.object({
  full_name: z.string().trim().min(2, "Isi nama lengkap."),
  birth_date: z.string().min(1, "Isi tanggal lahir.").refine((d) => d <= today(), "Tanggal lahir tidak boleh di masa depan."),
  sex: z.enum(["female", "male"], "Pilih jenis kelamin."),
  nik: z.string().trim().regex(/^(\d{16})?$/, "NIK harus 16 angka, atau kosongkan."),
  phone: z.string().trim().regex(/^(\+?[\d\s-]{8,16})?$/, "Nomor telepon tidak valid."),
  address: z.string().trim(),
});

type PatientForm = z.infer<typeof patientSchema>;

/** NIK tersimpan tidak pernah dikirim utuh ke browser, jadi kolomnya kosong dan hanya dikirim bila diisi lagi. */
export function EditPatient() {
  const { patientId } = useParams(), go = useNavigate(), toast = useToast();
  const q = useQuery({ queryKey: ["patient", patientId], queryFn: () => api.get<Patient>(`/patients/${patientId}`) });
  const save = useAction(({ nik, ...v }: PatientForm) => api.patch<Patient>(`/patients/${patientId}`, { ...v, ...(nik && { nik }) }), (p) => { toast(`Data ${p.full_name} tersimpan.`); go("/pasien"); });
  return (<>
    <PageHead title="Ubah data pasien" />
    <Load q={q}>{(p) => <PatientFields value={{ full_name: p.full_name, birth_date: p.birth_date, sex: p.sex, nik: "", phone: p.phone ?? "", address: p.address ?? "" }}
      nikHint={p.nik_masked ? `Tersimpan: ${p.nik_masked}. Isi hanya bila ingin menggantinya.` : undefined} action="Simpan perubahan" busy={save.isPending} onSave={(v) => save.mutate(v)} />}</Load>
  </>);
}

export function NewPatient() {
  const go = useNavigate(), toast = useToast();
  // sameNik: NIK yang sama tidak bisa dilewati, karena pasti orang yang sama atau NIK salah ketik.
  const [same, setSame] = useState<{ list: Patient[]; sameNik: boolean; input: PatientInput } | null>(null);
  const [busy, setBusy] = useState(false);
  async function save(v: PatientInput) {
    setBusy(true);
    try {
      const p = await api.post<Patient>("/patients", v);
      toast(`${p.full_name} tersimpan dengan No. RM ${p.mrn}.`); go(`/kunjungan/baru/${p.id}`, { replace: true });
    } catch (e) {
      if (e instanceof ApiError && ["POSSIBLE_DUPLICATE", "DUPLICATE_NIK"].includes(e.code)) setSame({ list: e.fields.candidates as Patient[], sameNik: e.code === "DUPLICATE_NIK", input: v });
      else toast((e as Error).message, true);
    } finally { setBusy(false); }
  }
  return (<>
    <PageHead title="Pasien baru" />
    <PatientFields value={{ full_name: "", birth_date: "", sex: "" as Sex, nik: "", phone: "", address: "" }} nikHint="Boleh kosong bila pasien tidak membawa KTP."
      action="Simpan pasien" busy={busy || !!same} onSave={save} onChange={() => setSame(null)}>
      {same && (
        <div className="mt-5 rounded-lg bg-ai-tint p-4" role="alert">
          <h2>{same.sameNik ? "NIK ini sudah terdaftar" : "Pasien ini mungkin sudah terdaftar"}</h2>
          <ul className="my-3 divide-y divide-line rounded-lg bg-white">{same.list.map((p) => <PatientRow key={p.id} p={p} />)}</ul>
          {same.sameNik ? <p>Pakai data di atas, atau periksa lagi NIK yang diketik.</p>
            : <Button disabled={busy} onClick={() => save({ ...same.input, duplicate_confirmed: true })}>Bukan orang yang sama, simpan pasien baru</Button>}
        </div>
      )}
    </PatientFields>
  </>);
}

function PatientFields({ value, nikHint, action, busy, onSave, onChange, children }:
  { value: PatientForm; nikHint?: string; action: string; busy: boolean; onSave: (v: PatientForm) => void; onChange?: () => void; children?: ReactNode }) {
  const { register, handleSubmit, formState: { errors } } = useForm<PatientForm>({ resolver: zodResolver(patientSchema), defaultValues: value });
  return (
    <form className="card max-w-3xl" noValidate onSubmit={handleSubmit(onSave)} onChange={onChange}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Nama lengkap" error={errors.full_name?.message}><input className="field" autoComplete="off" {...register("full_name")} /></Field>
        <Field label="Tanggal lahir" error={errors.birth_date?.message}><input type="date" className="field" max={today()} {...register("birth_date")} /></Field>
        <Field label="Jenis kelamin" error={errors.sex?.message}><select className="field" {...register("sex")}><option value="" disabled>Pilih</option>
          <option value="female">Perempuan</option><option value="male">Laki-laki</option></select></Field>
        <Field label="NIK" hint={nikHint} error={errors.nik?.message}><input className="field" inputMode="numeric" autoComplete="off" {...register("nik")} /></Field>
        <Field label="Telepon" error={errors.phone?.message}><input className="field" inputMode="tel" autoComplete="off" {...register("phone")} /></Field>
        <Field label="Alamat"><input className="field" autoComplete="off" {...register("address")} /></Field>
      </div>
      {children}
      <div className="mt-5 flex justify-end gap-2"><ButtonLink to="/pasien">Batal</ButtonLink><Button type="submit" variant="primary" disabled={busy}>{action}</Button></div>
    </form>
  );
}

export function NewEncounter() {
  const { patientId } = useParams();
  const patient = useQuery({ queryKey: ["patient", patientId], queryFn: () => api.get<Patient>(`/patients/${patientId}`) });
  const units = useQuery({ queryKey: ["units"], queryFn: () => api.get<Page<Unit>>("/units") });
  return (<>
    <PageHead title="Daftarkan kunjungan" />
    <Load q={patient}>{(p) => <Load q={units}>{(u) => <EncounterForm patient={p} units={u.items.filter((x) => x.status === "active" && x.doctors.length > 0)} />}</Load>}</Load>
  </>);
}

function EncounterForm({ patient, units }: { patient: Patient; units: Unit[] }) {
  const go = useNavigate(), toast = useToast();
  const { facilityId } = useSession();
  const facility = useQuery({ queryKey: ["facility", facilityId], enabled: !!facilityId, queryFn: () => api.get<Facility>(`/facilities/${facilityId}`) });
  const [unitId, setUnitId] = useState("");
  const [doctorId, setDoctorId] = useState("");
  const [payer, setPayer] = useState("Umum");
  const [consent, setConsent] = useState<"granted" | "refused" | "later">("later");
  const [by, setBy] = useState({ given_by: patient.full_name, relationship: "Pasien sendiri" });
  const [late, setLate] = useState<string | null>(null);         // waktu kejadian dari formulir kertas
  const doctors = units.find((u) => u.id === unitId)?.doctors ?? [];
  const save = useAction((b: EncounterInput) => api.post<Encounter>("/encounters", b), (e) => { toast(`${patient.full_name} masuk antrean ${e.queue_no}.${late ? " Pilih tanggal kejadiannya di antrean untuk membukanya." : ""}`); go("/"); });
  return (
    <form className="max-w-3xl space-y-5" onSubmit={(ev) => { ev.preventDefault();
      save.mutate({ patient_id: patient.id, unit_id: unitId, doctor_id: doctorId, payer, ...(late && { occurred_at: new Date(late).toISOString() }),
        ...(consent !== "later" && { consent: { status: consent, ...by, text_version: facility.data?.consent_version ?? "" } }) },
        { onError: () => void facility.refetch() }); }}>
      <div className="card"><div className="text-lg font-bold">{patient.full_name}</div>
        <div className="text-soft">{person(patient)}, lahir {date(patient.birth_date)}, No. RM {patient.mrn}</div></div>
      <div className="card grid gap-4 sm:grid-cols-3">
        <Field label="Poli"><select required className="field" value={unitId} onChange={(e) => { setUnitId(e.target.value); const d = units.find((u) => u.id === e.target.value)?.doctors ?? []; setDoctorId(d.length === 1 ? d[0].id : ""); }}>
          <option value="" disabled>Pilih poli</option>{units.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></Field>
        <Field label="Dokter" hint={doctors.find((d) => d.id === doctorId)?.schedule || undefined}><select required className="field" value={doctorId} onChange={(e) => setDoctorId(e.target.value)}>
          <option value="" disabled>Pilih dokter</option>{doctors.map((d) => <option key={d.id} value={d.id}>{d.full_name}</option>)}</select></Field>
        <Field label="Penjamin"><select className="field" value={payer} onChange={(e) => setPayer(e.target.value)}>{["Umum", "BPJS Kesehatan", "Asuransi", "Perusahaan"].map((x) => <option key={x}>{x}</option>)}</select></Field>
      </div>
      {!DEMO && <section className="card"><label className="flex min-h-11 items-center gap-3"><input type="checkbox" checked={late != null} onChange={(e) => setLate(e.target.checked ? "" : null)} />Kunjungan ini sudah terjadi dan dimasukkan dari formulir kertas</label>
        {late != null && <div className="max-w-xs"><Field label="Waktu kejadian"><input type="datetime-local" required className="field" max={`${today()}T23:59`} value={late} onChange={(e) => setLate(e.target.value)} /></Field></div>}</section>}
      <fieldset className="card">
        <legend className="float-left mb-2 w-full font-semibold">Persetujuan rekaman suara</legend>
        <p className="clear-both text-soft">{facility.data?.consent_text}</p>
        <div className="mt-3 space-y-1">
          {([["granted", "Pasien setuju direkam"], ["refused", "Pasien menolak direkam"], ["later", "Tanyakan nanti di ruang dokter"]] as const).map(([v, l]) =>
            <label key={v} className="flex min-h-11 items-center gap-3"><input type="radio" name="consent" checked={consent === v} onChange={() => setConsent(v)} />{l}</label>)}
        </div>
        {consent !== "later" && <div className="mt-3 grid gap-4 sm:grid-cols-2">
          <Field label="Yang memberi jawaban"><input required className="field" value={by.given_by} onChange={(e) => setBy({ ...by, given_by: e.target.value })} /></Field>
          <Field label="Hubungan"><select className="field" value={by.relationship} onChange={(e) => setBy({ ...by, relationship: e.target.value })}>{["Pasien sendiri", "Orang tua", "Suami atau istri", "Anak", "Wali"].map((x) => <option key={x}>{x}</option>)}</select></Field>
        </div>}
      </fieldset>
      {facility.isError && <Notice tone="bad">Teks persetujuan gagal dimuat.</Notice>}
      <div className="flex justify-end gap-2"><ButtonLink to="/pasien">Batal</ButtonLink><Button type="submit" variant="primary" disabled={save.isPending || !facility.data}>Masukkan ke antrean</Button></div>
    </form>
  );
}
