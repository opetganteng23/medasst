import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { AdminUser, AuditEntry, Facility, FacilityPackage, Page, Ref, Role, Security, SecurityAlert, Unit, Usage } from "../api/types";
import { useAction, useSession } from "../app/session";
import { Bars, Daily } from "../components/charts";
import { Badge, Button, ButtonLink, Dialog, Empty, Field, Load, Notice, PageHead, ReasonDialog, type Tone, useToast } from "../components/ui";
import { FEATURE, JOB, ROLE, date, dateTime, rupiah, time } from "../lib/labels";

const usePackage = () => { const { facilityId } = useSession(); return useQuery({ queryKey: ["package", facilityId], queryFn: () => api.get<FacilityPackage>(`/facilities/${facilityId}/features`) }); };

/** Peringatan paket mulai 30 hari sebelum habis (MTS 12.5). Fitur yang habis di hari yang sama digabung. */
function ExpiryNotice({ pkg }: { pkg: FacilityPackage }) {
  const near = pkg.features.filter((f) => f.days_left <= 30);
  if (!near.length) return null;
  const min = Math.min(...near.map((f) => f.days_left));
  const names = near.filter((f) => f.days_left === min).map((f) => FEATURE[f.feature]).join(", ");
  return <Notice tone={min <= 7 ? "bad" : "ai"}><b>{min < 0 ? `Paket sudah berakhir ${-min} hari lalu` : min === 0 ? "Paket berakhir hari ini" : `Paket berakhir ${min} hari lagi`}:</b> {names}. Hubungi admin Medasst untuk memperpanjang. Isian manual dan data lama tetap bisa dipakai.</Notice>;
}

const Stat = ({ label, value }: { label: string; value: string | number }) => <div className="p-4"><dd className="text-3xl font-bold tabular-nums">{value}</dd><dt className="text-sm text-soft">{label}</dt></div>;
const Stats = ({ items }: { items: [string, string | number][] }) => <dl className="grid grid-cols-2 rounded-xl border border-line bg-white sm:grid-cols-4">{items.map(([l, v]) => <Stat key={l} label={l} value={v} />)}</dl>;

export function FacilityHome() {
  const { me, facilityId } = useSession();
  const pkg = usePackage();
  const sec = useQuery({ queryKey: ["security", facilityId], queryFn: () => api.get<Security>(`/facilities/${facilityId}/security`) });
  const usage = useQuery({ queryKey: ["usage", facilityId, "", 14], queryFn: () => api.get<Usage>(`/facilities/${facilityId}/usage?days=14`) });
  return (<>
    <PageHead title={me.organization?.name ?? "Beranda"} sub={me.user.full_name} />
    <div className="space-y-5">
      {pkg.data && <ExpiryNotice pkg={pkg.data} />}
      <Load q={sec}>{(s) => { const n = s.alerts.filter((a) => a.status === "new").length; return n ? <Notice tone="ai" action={<ButtonLink to="/admin/keamanan">Periksa</ButtonLink>}><b>{n} peringatan keamanan baru</b></Notice> : null; }}</Load>
      <Load q={usage}>{(u) => <>
        <Stats items={[["Kunjungan, 14 hari", u.registered], ["Kunjungan selesai", u.completed], ["Pengguna aktif", u.active_users], ["Proses AI gagal", u.failed_jobs]]} />
        <section className="card"><h2>Kunjungan per hari</h2><Daily rows={u.daily} unit="kunjungan" /></section></>}</Load>
    </div>
  </>);
}

export function UsagePage({ all = false }: { all?: boolean }) {
  const { facilityId, units } = useSession();
  const [days, setDays] = useState(14);
  const [scope, setScope] = useState("");
  const fac = useQuery({ queryKey: ["admin-facilities"], enabled: all, queryFn: () => api.get<Page<Ref>>("/admin/facilities") });
  const q = useQuery({ queryKey: ["usage", all ? "all" : facilityId, scope, days], placeholderData: (d) => d,
    queryFn: () => api.get<Usage>(all ? `/admin/usage?days=${days}${scope && `&facility_id=${scope}`}` : `/facilities/${facilityId}/usage?days=${days}${scope && `&unit_id=${scope}`}`) });
  const options = all ? fac.data?.items ?? [] : units;
  return (<>
    <PageHead title={all ? "Penggunaan semua RS" : "Penggunaan fitur"} sub="Hanya angka gabungan, tanpa data pasien." />
    <div className="mb-5 grid max-w-xl gap-4 sm:grid-cols-2">
      <Field label={all ? "Fasilitas" : "Poli"}><select className="field" value={scope} onChange={(e) => setScope(e.target.value)}><option value="">{all ? "Semua fasilitas" : "Semua poli"}</option>{options.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></Field>
      <Field label="Periode"><select className="field" value={days} onChange={(e) => setDays(Number(e.target.value))}>{[7, 14, 30].map((d) => <option key={d} value={d}>{d} hari terakhir</option>)}</select></Field>
    </div>
    <Load q={q}>{(u) => (
      <div className="space-y-5">
        <Stats items={[["Kunjungan", u.registered], ["Selesai", u.completed], ["Pengguna aktif", u.active_users], u.cost_idr != null ? ["Biaya AI", rupiah(u.cost_idr)] : ["Proses AI gagal", u.failed_jobs]]} />
        <section className="card"><h2>Kunjungan per hari</h2><Daily rows={u.daily} unit="kunjungan" /></section>
        {u.features.map((f) => <section key={f.feature} className="card"><h2 className="mb-3">{FEATURE[f.feature]}</h2><Bars rows={f.stages.map((s) => ({ key: s.key, label: s.label, value: s.count }))} /></section>)}
        <section className="card overflow-x-auto"><h2>Per poli</h2>
          <table className="mt-2 w-full tabular-nums"><thead><tr className="border-b border-line"><th className="th">Poli</th><th className="th text-right!">Kunjungan</th><th className="th text-right!">SOAP AI disetujui</th><th className="th text-right!">Gagal</th>{all && <th className="th text-right!">Biaya</th>}</tr></thead>
            <tbody>{u.by_unit.map((r) => <tr key={r.unit.id} className="border-b border-line last:border-0"><td className="td">{r.unit.name}{all && <span className="block text-sm text-soft">{r.facility.name}</span>}</td><td className="td text-right">{r.encounters}</td><td className="td text-right">{r.ai_notes}</td><td className="td text-right">{r.failed}</td>{all && <td className="td text-right">{rupiah(r.cost_idr ?? 0)}</td>}</tr>)}</tbody></table></section>
        {u.errors && u.errors.length > 0 && <section className="card"><h2>Galat</h2><ul>{u.errors.map((e) => <li key={e.code} className="py-1"><code>{e.code}</code> di tahap {JOB[e.stage].toLowerCase()}: {e.count} kali</li>)}</ul></section>}
        <p className="text-sm text-soft">Diperbarui pukul {time(u.updated_at)}</p>
      </div>)}</Load>
  </>);
}

export function PackagePage() {
  const q = usePackage();
  const toggle = useAction((b: { unit: string; feature: string; enabled: boolean }) => api.patch(`/units/${b.unit}/features`, { feature: b.feature, enabled: b.enabled }));
  return (<>
    <PageHead title="Paket dan fitur" sub="Nyalakan atau matikan fitur paket Anda untuk tiap poli." />
    <Load q={q}>{(p) => (
      <div className="space-y-5"><ExpiryNotice pkg={p} />
        <section className="card"><h2>Kuota konsultasi AI bulan ini</h2><p className="mt-1"><b className="text-2xl tabular-nums">{p.quota.used}</b> dari {p.quota.limit}</p>
          <div className="mt-2 h-3 overflow-hidden rounded-full bg-[#e8eef1]"><div className="h-full rounded-full bg-brand" style={{ width: `${Math.min(100, (p.quota.used / p.quota.limit) * 100)}%` }} /></div></section>
        {!p.features.length && <Empty>Paket Anda berisi pencatatan manual. Hubungi admin Medasst untuk menambah fitur.</Empty>}
        {p.features.map((f) => <section key={f.feature} className="card"><div className="flex flex-wrap justify-between gap-2"><h2>{FEATURE[f.feature]}</h2><span className="text-soft">Berlaku sampai {date(f.ends_on)}</span></div>
          <div className="mt-2 divide-y divide-line">{f.units.map((u) => <label key={u.unit.id} className="flex min-h-12 items-center justify-between gap-3">{u.unit.name}
            <span className="flex items-center gap-2 text-sm">{u.enabled ? "Aktif" : "Mati"}<input type="checkbox" checked={u.enabled} disabled={toggle.isPending} onChange={(e) => toggle.mutate({ unit: u.unit.id, feature: f.feature, enabled: e.target.checked })} /></span></label>)}</div></section>)}
        <p className="text-soft">Peringatan keselamatan, log aktivitas, dan ekspor data milik fasilitas selalu aktif.</p>
      </div>)}</Load>
  </>);
}

const ASSIGNABLE: Role[] = ["registration", "nurse", "doctor", "facility_admin"];
export function Users() {
  const { units } = useSession();
  const toast = useToast();
  const q = useQuery({ queryKey: ["users"], queryFn: () => api.get<Page<AdminUser>>("/users") });
  const [open, setOpen] = useState(false);
  const empty = { full_name: "", email: "", role: "nurse" as Role, unit_id: "" };
  const [f, setF] = useState(empty);
  const perUnit = f.role === "nurse" || f.role === "doctor";
  const invite = useAction(() => api.post<AdminUser>("/users", { ...f, unit_id: perUnit ? f.unit_id : null }), (u) => { setOpen(false); setF(empty); toast(`Undangan untuk ${u.full_name} dibuat.`); });
  const set = useAction((b: { id: string; status: string }) => api.patch(`/users/${b.id}`, { status: b.status }));
  const STATE = { active: ["Aktif", "ok"], invited: ["Diundang", "ai"], disabled: ["Nonaktif", "neutral"] } as const;
  return (<>
    <PageHead title="Pengguna dan role" action={<Button variant="primary" onClick={() => setOpen(true)}>Undang pengguna</Button>} />
    <Load q={q}>{(d) => <ul className="divide-y divide-line rounded-xl border border-line bg-white">{d.items.map((u) => (
      <li key={u.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <div className="min-w-0 flex-1 basis-56"><div className="font-semibold">{u.full_name}</div><div className="break-all text-sm text-soft">{u.email}</div></div>
        <div className="basis-52 text-sm">{u.roles.map((r, i) => <div key={i}>{ROLE[r.role]}{r.unit && `, ${r.unit.name}`}</div>)}</div>
        <div className="flex gap-2"><Badge tone={STATE[u.status][1]}>{STATE[u.status][0]}</Badge>{!u.mfa && <Badge>Tanpa MFA</Badge>}</div>
        <Button variant="quiet" className="ml-auto" disabled={set.isPending} onClick={() => set.mutate({ id: u.id, status: u.status === "disabled" ? "active" : "disabled" })}>{u.status === "disabled" ? "Aktifkan" : "Nonaktifkan"}</Button>
      </li>))}</ul>}</Load>
    <Dialog open={open} onClose={() => setOpen(false)} title="Undang pengguna">
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); invite.mutate(undefined); }}>
        <Field label="Nama lengkap"><input required className="field" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="Email"><input required type="email" className="field" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        <Field label="Role"><select className="field" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value as Role })}>{ASSIGNABLE.map((r) => <option key={r} value={r}>{ROLE[r]}</option>)}</select></Field>
        {perUnit && <Field label="Poli"><select required className="field" value={f.unit_id} onChange={(e) => setF({ ...f, unit_id: e.target.value })}><option value="" disabled>Pilih poli</option>{units.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></Field>}
        <div className="flex justify-end gap-2"><Button onClick={() => setOpen(false)}>Batal</Button><Button type="submit" variant="primary" disabled={invite.isPending}>Undang</Button></div>
      </form>
    </Dialog>
  </>);
}

export function FacilitySettings() {
  const { facilityId } = useSession();
  const f = useQuery({ queryKey: ["facility", facilityId], queryFn: () => api.get<Facility>(`/facilities/${facilityId}`) });
  const u = useQuery({ queryKey: ["units"], queryFn: () => api.get<Page<Unit>>("/units") });
  return (<>
    <PageHead title="Fasilitas dan poli" />
    <div className="max-w-3xl space-y-5">
      <Load q={f}>{(x) => <FacilityForm key={x.consent_version} f={x} />}</Load>
      <Load q={u}>{(d) => d.items.map((x) => <section key={x.id} className="card"><h2>{x.name}</h2>{x.doctors.map((k) => <div key={k.id} className="mt-2">{k.full_name}<span className="block text-sm text-soft">{k.schedule}</span></div>)}{!x.doctors.length && <p className="text-soft">Belum ada dokter.</p>}</section>)}</Load>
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
      <Field label={`Teks persetujuan rekaman (${f.consent_version})`} hint="Mengubah teks membuat versi baru. Persetujuan lama tetap memakai versi lamanya."><textarea required rows={3} className="field" value={v.consent_text} onChange={(e) => setV({ ...v, consent_text: e.target.value })} /></Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Simpan audio (hari)" hint="Dihitung sejak catatan disetujui, maksimal 30."><input type="number" min={1} max={30} required className="field" value={v.audio_days} onChange={(e) => setV({ ...v, audio_days: Number(e.target.value) })} /></Field>
        <Field label="Simpan transkrip (hari)" hint="Maksimal 90."><input type="number" min={1} max={90} required className="field" value={v.transcript_days} onChange={(e) => setV({ ...v, transcript_days: Number(e.target.value) })} /></Field>
      </div>
      <div className="flex justify-end"><Button type="submit" variant="primary" disabled={save.isPending}>Simpan pengaturan</Button></div>
    </form>
  );
}

const ALERT: Record<SecurityAlert["status"], [string, Tone]> = { new: ["Baru", "bad"], checking: ["Diperiksa", "ai"], resolved: ["Selesai", "ok"], not_an_issue: ["Bukan masalah", "neutral"] };
export function SecurityPage({ all = false }: { all?: boolean }) {
  const { facilityId } = useSession();
  const q = useQuery({ queryKey: ["security", all ? "all" : facilityId], queryFn: () => api.get<Security>(all ? "/admin/security" : `/facilities/${facilityId}/security`) });
  const [closing, setClosing] = useState<{ a: SecurityAlert; status: "resolved" | "not_an_issue" } | null>(null);
  const set = useAction((b: { id: string; status: string; note?: string }) => api.patch(`/security-alerts/${b.id}`, b));
  return (<>
    <PageHead title={all ? "Keamanan semua RS" : "Keamanan"} />
    <Load q={q}>{(s) => (
      <div className="space-y-5"><Stats items={[["Login gagal", s.failed_logins], ["Akses ditolak", s.denied], ["Akun tanpa MFA", s.without_mfa], ["Perubahan pengguna", s.role_changes]]} />
        <h2>Peringatan</h2>
        {s.alerts.length ? <ul className="divide-y divide-line rounded-xl border border-line bg-white">{s.alerts.map((a) => (
          <li key={a.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3"><b className="w-16">{a.severity}</b>
            <div className="min-w-0 flex-1 basis-60">{a.title}<div className="text-sm text-soft">{dateTime(a.at)}{all && `, ${a.facility?.name ?? "Platform"}`}{a.note && `. ${a.note}`}</div></div>
            <Badge tone={ALERT[a.status][1]}>{ALERT[a.status][0]}</Badge>
            <span className="flex">{a.status === "new" && <Button variant="quiet" onClick={() => set.mutate({ id: a.id, status: "checking" })}>Periksa</Button>}
              {["new", "checking"].includes(a.status) && <><Button variant="quiet" onClick={() => setClosing({ a, status: "resolved" })}>Selesai</Button><Button variant="quiet" onClick={() => setClosing({ a, status: "not_an_issue" })}>Bukan masalah</Button></>}</span>
          </li>))}</ul> : <Empty>Tidak ada peringatan.</Empty>}
      </div>)}</Load>
    <ReasonDialog title="Tutup peringatan" action="Tutup peringatan" open={!!closing} onClose={() => setClosing(null)} onSubmit={(note) => set.mutateAsync({ id: closing!.a.id, status: closing!.status, note })} />
  </>);
}

export function AuditLog() {
  const q = useQuery({ queryKey: ["audit"], queryFn: () => api.get<Page<AuditEntry>>("/audit-logs") });
  const [text, setText] = useState("");
  return (<>
    <PageHead title="Log aktivitas" sub="Hanya bisa ditambah, tidak bisa diubah atau dihapus. Isi rekam medis tidak dicatat di sini." />
    <div className="mb-4 max-w-md"><Field label="Saring nama, tindakan, atau sasaran"><input type="search" className="field" value={text} onChange={(e) => setText(e.target.value)} /></Field></div>
    <Load q={q}>{(d) => { const rows = d.items.filter((a) => `${a.actor} ${a.action} ${a.target}`.toLowerCase().includes(text.toLowerCase())); return rows.length ? (
      <div className="overflow-x-auto rounded-xl border border-line bg-white"><table className="w-full"><thead><tr className="border-b border-line">{["Waktu", "Pelaku", "Tindakan", "Sasaran", "Hasil"].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
        <tbody>{rows.map((a) => <tr key={a.id} className="border-b border-line last:border-0"><td className="td whitespace-nowrap tabular-nums">{dateTime(a.at)}</td><td className="td">{a.actor}</td><td className="td"><code className="text-sm">{a.action}</code></td><td className="td">{a.target}</td><td className="td"><Badge tone={a.result === "ok" ? "ok" : "bad"}>{a.result === "ok" ? "Berhasil" : "Ditolak"}</Badge></td></tr>)}</tbody></table></div>) : <Empty>Belum ada aktivitas yang cocok.</Empty>; }}</Load>
  </>);
}
