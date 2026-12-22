import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { DEMO, api } from "../api/client";
import type { AuditEntry, Count, FacilityPackage, Page, Ref, Report, Security, SecurityAlert, Usage } from "../api/types";
import { useAction, useSession } from "../app/session";
import { Bars, Columns, Daily } from "../components/charts";
import { Badge, Button, ButtonLink, Empty, Field, Load, Notice, PageHead, ReasonDialog, type Tone, useToast } from "../components/ui";
import { FEATURE, JOB, cost, countText, date, dateTime, daysAgo, time, today, usd } from "../lib/labels";

const usePackage = () => { const { facilityId } = useSession(); return useQuery({ queryKey: ["package", facilityId], enabled: !!facilityId, queryFn: () => api.get<FacilityPackage>(`/facilities/${facilityId}/features`) }); };

/** Peringatan paket mulai 30 hari sebelum habis (MTS 12.5). Fitur yang habis di hari yang sama digabung. */
function ExpiryNotice({ pkg }: { pkg: FacilityPackage }) {
  const near = pkg.features.filter((f) => f.days_left <= 30);
  if (!near.length) return null;
  const min = Math.min(...near.map((f) => f.days_left));
  const names = near.filter((f) => f.days_left === min).map((f) => FEATURE[f.feature]).join(", ");
  return <Notice tone={min <= 7 ? "bad" : "ai"}><b>{min < 0 ? `Paket sudah berakhir ${-min} hari lalu` : min === 0 ? "Paket berakhir hari ini" : `Paket berakhir ${min} hari lagi`}:</b> {names}. Hubungi admin Medasst untuk memperpanjang. Isian manual dan data lama tetap bisa dipakai.</Notice>;
}

const show = (v: Count | string | null | undefined, unit = "") => (v == null ? "Belum cukup data" : typeof v === "number" || v === "*" ? `${countText(v)}${unit}` : v);
const Stat = ({ label, value }: { label: string; value: string }) => <div className="p-4"><dd className={`font-bold tabular-nums ${value.length > 12 ? "text-lg leading-9" : "text-3xl"}`}>{value}</dd><dt className="text-sm text-soft">{label}</dt></div>;
const Stats = ({ items }: { items: [string, Count | string | null | undefined, string?][] }) => <dl className="grid grid-cols-2 rounded-xl border border-line bg-white sm:grid-cols-4">{items.map(([l, v, u]) => <Stat key={l} label={l} value={show(v, u)} />)}</dl>;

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

const DAYS = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"];
const FORMAT = { xlsx: "Unduh Excel", pptx: "Unduh PowerPoint" };
/** Laporan disusun server untuk pilihan yang sedang tampil. Mode demo tidak punya server, jadi tombolnya tidak ada di sana. */
function ReportButtons({ kind, formats, days, scope }: { kind: "usage" | "security"; formats: (keyof typeof FORMAT)[]; days: number; scope: Record<string, string | null | undefined> }) {
  const toast = useToast();
  const make = useAction((format: string) => api.post<Report>("/reports", { kind, format, date_from: daysAgo(days - 1), date_to: today(), ...Object.fromEntries(Object.entries(scope).filter(([, v]) => v)) }), (r) => {
    const a = document.createElement("a");
    a.href = r.download_url; a.download = r.filename; a.click();
    toast(`Laporan ${r.filename} diunduh.`);
  });
  if (DEMO) return null;
  return <span className="flex flex-wrap gap-2">{formats.map((f) => <Button key={f} disabled={make.isPending} onClick={() => make.mutate(f)}>{make.isPending && make.variables === f ? "Menyusun laporan…" : FORMAT[f]}</Button>)}</span>;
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
    <PageHead title={all ? "Penggunaan semua RS" : "Penggunaan fitur"} sub="Hanya angka gabungan, tanpa data pasien. Jumlah 1 sampai 4 ditulis <5, dan 5+ berarti angkanya ditutup supaya <5 di dekatnya tidak bisa dihitung."
      action={<ReportButtons kind="usage" formats={["xlsx", "pptx"]} days={days} scope={all ? { facility_id: scope } : { facility_id: facilityId, unit_id: scope }} />} />
    <div className="mb-5 grid max-w-xl gap-4 sm:grid-cols-2">
      <Field label={all ? "Fasilitas" : "Poli"}><select className="field" value={scope} onChange={(e) => setScope(e.target.value)}><option value="">{all ? "Semua fasilitas" : "Semua poli"}</option>{options.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></Field>
      <Field label="Periode"><select className="field" value={days} onChange={(e) => setDays(Number(e.target.value))}>{[7, 14, 30].map((d) => <option key={d} value={d}>{d} hari terakhir</option>)}</select></Field>
    </div>
    <Load q={q}>{(u) => (
      <div className="space-y-5">
        <Stats items={[["Kunjungan", u.registered], ["Selesai", u.completed], ["Pengguna aktif", u.active_users], all ? ["Biaya AI", cost(u)] : ["Proses AI gagal", u.failed_jobs]]} />
        {u.recordings !== undefined && <Stats items={[["Konsultasi direkam", u.recordings], ["Draf SOAP disetujui", u.ai_notes], ["Waktu menyetujui draf", u.review_minutes, " menit"], all ? ["Biaya per konsultasi", u.cost_per_encounter_usd == null ? null : usd(u.cost_per_encounter_usd)] : ["Isian AI yang diubah dokter", u.edited_percent, "%"]]} />}
        {!!u.highlights?.length && <section className="card"><h2>Poin utama</h2><ul className="mt-2 list-disc space-y-1 pl-5">{u.highlights.map((x) => <li key={x}>{x}</li>)}</ul>
          {!!u.recommendations?.length && <><h2 className="mt-5">Saran tindakan</h2><ul className="mt-2 divide-y divide-line">{u.recommendations.map((x) => <li key={x.action} className="py-2"><b>{x.action}.</b> <span className="text-soft">{x.basis}</span></li>)}</ul></>}</section>}
        <section className="card"><h2>Kunjungan per hari</h2><Daily rows={u.daily} unit="kunjungan" /></section>
        {u.traffic && <div className="grid gap-5 lg:grid-cols-2"><section className="card"><h2>Jam ramai</h2><Columns rows={u.traffic.by_hour.map((count, h) => ({ key: String(h), label: `pukul ${String(h).padStart(2, "0")}.00`, count }))} unit="kunjungan" per="jam" /></section>
          <section className="card"><h2 className="mb-3">Hari ramai</h2><Bars rows={u.traffic.by_weekday.map((value, i) => ({ key: String(i), label: DAYS[i], value }))} /></section></div>}
        {u.features.map((f) => <section key={f.feature} className="card"><h2 className="mb-3">{FEATURE[f.feature]}</h2><Bars rows={f.stages.map((s) => ({ key: s.key, label: s.label, value: s.count }))} /></section>)}
        <section className="card overflow-x-auto"><h2>Per poli</h2>
          <table className="mt-2 w-full tabular-nums"><thead><tr className="border-b border-line"><th className="th">Poli</th><th className="th text-right!">Kunjungan</th><th className="th text-right!">SOAP AI disetujui</th><th className="th text-right!">Gagal</th>{all && <th className="th text-right!">Biaya</th>}</tr></thead>
            <tbody>{u.by_unit.map((r) => <tr key={r.unit.id} className="border-b border-line last:border-0"><td className="td">{r.unit.name}{all && <span className="block text-sm text-soft">{r.facility.name}</span>}</td><td className="td text-right">{countText(r.encounters)}</td><td className="td text-right">{countText(r.ai_notes)}</td><td className="td text-right">{countText(r.failed)}</td>{all && <td className="td text-right">{cost(r)}</td>}</tr>)}</tbody></table></section>
        {u.errors && u.errors.length > 0 && <section className="card"><h2>Galat</h2><ul>{u.errors.map((e) => <li key={`${e.code}${e.stage}`} className="py-1">{e.stage ? <><code>{e.code}</code> di tahap {JOB[e.stage].toLowerCase()}</> : e.reason}: {e.count} kali</li>)}</ul></section>}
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
        <section className="card"><h2>Kuota konsultasi AI bulan ini</h2><p className="mt-1"><b className="text-2xl tabular-nums">{p.quota.used}</b> {p.quota.limit == null ? "konsultasi, tanpa batas" : `dari ${p.quota.limit}`}</p>
          {p.quota.limit != null && <div className="mt-2 h-3 overflow-hidden rounded-full bg-[#e8eef1]"><div className="h-full rounded-full bg-brand" style={{ width: `${Math.min(100, (p.quota.used / p.quota.limit) * 100)}%` }} /></div>}</section>
        {!p.features.length && <Empty>Paket Anda berisi pencatatan manual. Hubungi admin Medasst untuk menambah fitur.</Empty>}
        {p.features.map((f) => <section key={f.feature} className="card"><div className="flex flex-wrap justify-between gap-2"><h2>{FEATURE[f.feature]}</h2><span className="text-soft">Berlaku sampai {date(f.ends_on)}</span></div>
          <div className="mt-2 divide-y divide-line">{f.units.map((u) => <label key={u.unit.id} className="flex min-h-12 items-center justify-between gap-3">{u.unit.name}
            <span className="flex items-center gap-2 text-sm">{u.enabled ? "Aktif" : "Mati"}<input type="checkbox" checked={u.enabled} disabled={toggle.isPending} onChange={(e) => toggle.mutate({ unit: u.unit.id, feature: f.feature, enabled: e.target.checked })} /></span></label>)}</div></section>)}
        <p className="text-soft">Peringatan keselamatan, log aktivitas, dan ekspor data milik fasilitas selalu aktif.</p>
      </div>)}</Load>
  </>);
}

const ALERT: Record<SecurityAlert["status"], [string, Tone]> = { new: ["Baru", "bad"], checking: ["Diperiksa", "ai"], resolved: ["Selesai", "ok"], not_an_issue: ["Bukan masalah", "neutral"] };
export function SecurityPage({ all = false }: { all?: boolean }) {
  const { facilityId, is } = useSession();
  const manage = all || is("facility_admin");
  const q = useQuery({ queryKey: ["security", all ? "all" : facilityId], queryFn: () => api.get<Security>(all ? "/admin/security" : `/facilities/${facilityId}/security`) });
  const [closing, setClosing] = useState<{ a: SecurityAlert; status: "resolved" | "not_an_issue" } | null>(null);
  const set = useAction((b: { id: string; status: string; note?: string }) => api.patch(`/security-alerts/${b.id}`, b));
  return (<>
    <PageHead title={all ? "Keamanan semua RS" : "Keamanan"} action={<ReportButtons kind="security" formats={["xlsx"]} days={30} scope={{ facility_id: all ? "" : facilityId }} />} />
    <Load q={q}>{(s) => (
      <div className="space-y-5">{s.indicators ? <section className="card"><h2>30 hari terakhir</h2><dl className="mt-2 grid gap-x-8 sm:grid-cols-2">{s.indicators.map((x) => <div key={x.key} className="flex justify-between gap-4 border-b border-line py-2"><dt>{x.label}</dt><dd className="font-bold tabular-nums">{countText(x.count)}</dd></div>)}</dl></section> : <Stats items={[["Login gagal", s.failed_logins], ["Akses ditolak", s.denied], ["Akun tanpa MFA", s.without_mfa], ["Perubahan pengguna", s.role_changes]]} />}
        <h2>Peringatan</h2>
        {s.alerts.length ? <ul className="divide-y divide-line rounded-xl border border-line bg-white">{s.alerts.map((a) => (
          <li key={a.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3"><b className="w-16">{a.severity}</b>
            <div className="min-w-0 flex-1 basis-60">{a.title}<div className="text-sm text-soft">{dateTime(a.at)}{all && `, ${a.facility?.name ?? "Platform"}`}{a.note && `. ${a.note}`}</div></div>
            <Badge tone={ALERT[a.status][1]}>{ALERT[a.status][0]}</Badge>
            {manage && <span className="flex">{a.status === "new" && <Button variant="quiet" onClick={() => set.mutate({ id: a.id, status: "checking" })}>Periksa</Button>}
              {["new", "checking"].includes(a.status) && <><Button variant="quiet" onClick={() => setClosing({ a, status: "resolved" })}>Selesai</Button><Button variant="quiet" onClick={() => setClosing({ a, status: "not_an_issue" })}>Bukan masalah</Button></>}</span>}
          </li>))}</ul> : <Empty>Tidak ada peringatan.</Empty>}
      </div>)}</Load>
    <ReasonDialog title="Tutup peringatan" action="Tutup peringatan" open={!!closing} onClose={() => setClosing(null)} onSubmit={(note) => set.mutateAsync({ id: closing!.a.id, status: closing!.status, note })} />
  </>);
}

const RESULT: Record<AuditEntry["result"], [string, Tone]> = { ok: ["Berhasil", "ok"], denied: ["Ditolak", "bad"], failed: ["Gagal", "bad"] };
export function AuditLog() {
  const [f, setF] = useState({ result: "", date_from: "", date_to: "" });
  const [text, setText] = useState("");
  const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString();
  const q = useInfiniteQuery({ queryKey: ["audit", qs], initialPageParam: "", getNextPageParam: (p: Page<AuditEntry>) => p.next_cursor,
    queryFn: ({ pageParam }: { pageParam: string }) => api.get<Page<AuditEntry>>(`/audit-logs?${new URLSearchParams({ ...Object.fromEntries(new URLSearchParams(qs)), ...(pageParam && { cursor: pageParam }) })}`) });
  const rows = q.data?.pages.flatMap((p) => p.items).filter((a) => `${a.actor} ${a.action} ${a.target}`.toLowerCase().includes(text.toLowerCase())) ?? [];
  return (<>
    <PageHead title="Log aktivitas" sub="Hanya bisa ditambah, tidak bisa diubah atau dihapus. Isi rekam medis tidak dicatat di sini."
      action={!DEMO && <a className="inline-flex min-h-11 items-center rounded-lg border border-[#b9c6cf] bg-white px-4 font-semibold hover:bg-brand-tint" href={`/api/v1/audit-logs/export?${qs}`} download>Unduh CSV</a>} />
    <div className="mb-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <Field label="Saring nama, tindakan, atau sasaran"><input type="search" className="field" value={text} onChange={(e) => setText(e.target.value)} /></Field>
      {!DEMO && <><Field label="Hasil"><select className="field" value={f.result} onChange={(e) => setF({ ...f, result: e.target.value })}><option value="">Semua</option>{Object.entries(RESULT).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}</select></Field>
        <Field label="Dari tanggal"><input type="date" className="field" value={f.date_from} onChange={(e) => setF({ ...f, date_from: e.target.value })} /></Field>
        <Field label="Sampai tanggal"><input type="date" className="field" value={f.date_to} onChange={(e) => setF({ ...f, date_to: e.target.value })} /></Field></>}
    </div>
    <Load q={q}>{() => <>{rows.length ? (
      <div className="overflow-x-auto rounded-xl border border-line bg-white"><table className="w-full"><thead><tr className="border-b border-line">{["Waktu", "Pelaku", "Tindakan", "Sasaran", "Hasil"].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
        <tbody>{rows.map((a) => <tr key={a.id} className="border-b border-line last:border-0"><td className="td whitespace-nowrap tabular-nums">{dateTime(a.at)}</td><td className="td">{a.actor}</td><td className="td"><code className="text-sm">{a.action}</code></td><td className="td break-all">{a.target}</td><td className="td"><Badge tone={RESULT[a.result][1]}>{RESULT[a.result][0]}</Badge></td></tr>)}</tbody></table></div>) : <Empty>Belum ada aktivitas yang cocok.</Empty>}
      {q.hasNextPage && <div className="mt-4 text-center"><Button disabled={q.isFetchingNextPage} onClick={() => q.fetchNextPage()}>Tampilkan yang lebih lama</Button></div>}</>}</Load>
  </>);
}
