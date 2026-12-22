import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { DEMO, api } from "../api/client";
import type { CatalogItem, Entitlement, EntitlementState, Feature, Page, Ref } from "../api/types";
import { useAction } from "../app/session";
import { Badge, Button, Dialog, Field, Load, Notice, PageHead, type Tone, useToast } from "../components/ui";
import { FEATURE, date, today } from "../lib/labels";

interface AdminFacility extends Ref { organization: Ref; units: Ref[] }
const STATE: Record<EntitlementState, [string, Tone]> = { active: ["Aktif", "ok"], expiring: ["Hampir habis", "ai"], grace: ["Masa tenggang", "bad"], expired: ["Habis", "neutral"], scheduled: ["Terjadwal", "neutral"], revoked: ["Ditutup", "neutral"] };
const live = (e: Entitlement) => ["active", "expiring", "grace"].includes(e.state);
const plus = (days: number, from: string) => { const [y, m, d] = from.split("-").map(Number); return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10); };

type Target = { mode: "grant"; feature: Feature; facility: AdminFacility; unit: Ref } | { mode: "extend" | "revoke"; e: Entitlement };

export function DevFeatures() {
  const catalog = useQuery({ queryKey: ["catalog"], queryFn: () => api.get<Page<CatalogItem>>("/admin/catalog") });
  const facilities = useQuery({ queryKey: ["admin-facilities"], queryFn: () => api.get<Page<AdminFacility>>("/admin/facilities") });
  const ents = useQuery({ queryKey: ["entitlements"], queryFn: () => api.get<Page<Entitlement>>("/admin/entitlements") });
  const [target, setTarget] = useState<Target | null>(null);
  return (<>
    <PageHead title="Hak fitur" sub="Fitur yang tidak dibuka tidak terlihat sama sekali oleh pengguna RS." />
    <Load q={catalog}>{(c) => <Load q={facilities}>{(f) => <Load q={ents}>{(e) => {
      const near = e.items.filter((x) => live(x) && x.days_left <= 30);
      return (
        <div className="space-y-6">
          {near.length > 0 && <Notice tone="ai"><b>{near.length} hak fitur berakhir dalam 30 hari.</b> Terdekat {date(near.reduce((a, b) => (a.ends_on < b.ends_on ? a : b)).ends_on)}, {near.reduce((a, b) => (a.ends_on < b.ends_on ? a : b)).facility?.name ?? "seluruh organisasi"}.</Notice>}
          {f.items.map((fac) => <section key={fac.id} className="card"><h2 className="text-lg">{fac.name}</h2>
            {fac.units.map((unit) => <div key={unit.id} className="mt-4"><h3 className="font-semibold text-brand">{unit.name}</h3>
              <ul className="divide-y divide-line">{c.items.filter((x) => x.released && !x.always_on).map(({ feature }) => {
                const own = e.items.find((x) => live(x) && x.feature === feature && x.organization.id === fac.organization.id && (!x.facility || x.facility.id === fac.id) && (!x.unit || x.unit.id === unit.id));
                return <li key={feature} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5"><span className="min-w-0 flex-1 basis-56">{FEATURE[feature]}
                  {own && <span className="block text-sm text-soft">Sampai {date(own.ends_on)}{own.unit ? "" : ", berlaku untuk semua poli"}. {own.reason}</span>}</span>
                  {own ? <><Badge tone={STATE[own.state][1]}>{STATE[own.state][0]}</Badge><Button variant="quiet" onClick={() => setTarget({ mode: "extend", e: own })}>Perpanjang</Button><Button variant="danger" onClick={() => setTarget({ mode: "revoke", e: own })}>Tutup</Button></>
                    : <Button onClick={() => setTarget({ mode: "grant", feature, facility: fac, unit })}>Buka</Button>}</li>; })}</ul></div>)}
          </section>)}
          <section className="card"><h2>Selalu ada di semua fasilitas</h2><p className="mt-1">{c.items.filter((x) => x.always_on).map((x) => FEATURE[x.feature]).join(", ")}.</p>
            <h2 className="mt-5">Belum dirilis</h2><p className="text-sm text-soft">Hanya terlihat di layar ini, dan belum bisa dibuka untuk siapa pun.</p><p className="mt-1">{c.items.filter((x) => !x.released).map((x) => FEATURE[x.feature]).join(", ")}.</p></section>
        </div>);
    }}</Load>}</Load>}</Load>
    <Dialog open={!!target} onClose={() => setTarget(null)} title={target ? { grant: "Buka fitur", extend: "Perpanjang fitur", revoke: "Tutup fitur" }[target.mode] : ""}>{target && <EntitlementForm t={target} onDone={() => setTarget(null)} />}</Dialog>
  </>);
}

function EntitlementForm({ t, onDone }: { t: Target; onDone: () => void }) {
  const toast = useToast();
  const [wide, setWide] = useState(false);
  const [start, setStart] = useState(today());
  const [end, setEnd] = useState(t.mode === "grant" ? plus(30, today()) : plus(30, t.e.ends_on > today() ? t.e.ends_on : today()));
  const [reason, setReason] = useState("");
  const [contract, setContract] = useState("");
  const [source, setSource] = useState("PLAN");
  const [quota, setQuota] = useState("");
  const feature = t.mode === "grant" ? t.feature : t.e.feature;
  const place = t.mode === "grant" ? `${t.facility.name}, ${wide ? "semua poli" : t.unit.name}` : `${t.e.facility?.name ?? t.e.organization.name}, ${t.e.unit?.name ?? "semua poli"}`;
  const save = useAction(() => t.mode === "grant"
    ? api.post("/admin/entitlements", { feature, facility_id: t.facility.id, unit_id: wide ? null : t.unit.id, starts_on: start, ends_on: end, reason, contract_no: contract || null, source, quota: quota ? Number(quota) : null })
    : api.patch(`/admin/entitlements/${t.e.id}`, t.mode === "revoke" ? { revoked: true, reason } : { ends_on: end, reason }),
  () => { toast({ grant: "Fitur dibuka.", extend: "Fitur diperpanjang.", revoke: "Fitur ditutup." }[t.mode]); onDone(); });
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(undefined); }}>
      <p><b>{FEATURE[feature]}</b><br />{place}</p>
      {t.mode === "revoke" && <p>Menu dan tombolnya hilang dari poli ini. Data dan catatan lama tetap ada, dan rekaman yang sedang diproses tetap diselesaikan.</p>}
      {t.mode === "grant" && t.facility.units.length > 1 && <label className="flex min-h-11 items-center gap-3"><input type="checkbox" checked={wide} onChange={(e) => setWide(e.target.checked)} />Berlaku untuk semua poli</label>}
      {t.mode !== "revoke" && <div className="grid gap-4 sm:grid-cols-2">{t.mode === "grant" && <Field label="Mulai"><input type="date" required className="field" value={start} onChange={(e) => setStart(e.target.value)} /></Field>}
        <Field label="Berakhir"><input type="date" required min={start} className="field" value={end} onChange={(e) => setEnd(e.target.value)} /></Field></div>}
      {t.mode === "grant" && !DEMO && <div className="grid gap-4 sm:grid-cols-2"><Field label="Jenis paket"><select className="field" value={source} onChange={(e) => setSource(e.target.value)}>{[["PLAN", "Paket"], ["ADDON", "Tambahan"], ["TRIAL", "Uji coba gratis"], ["PILOT", "Pilot"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>
        {feature === "scribe.soap" && <Field label="Kuota konsultasi per bulan" hint="Kosongkan bila tanpa batas."><input type="number" min={1} className="field" value={quota} onChange={(e) => setQuota(e.target.value)} /></Field>}</div>}
      {t.mode === "grant" && <Field label="Nomor kontrak (bila ada)"><input className="field" value={contract} onChange={(e) => setContract(e.target.value)} /></Field>}
      <Field label="Alasan" hint="Tercatat di log aktivitas."><input required minLength={5} className="field" value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
      <div className="flex justify-end gap-2"><Button onClick={onDone}>Batal</Button><Button type="submit" variant={t.mode === "revoke" ? "danger" : "primary"} disabled={save.isPending}>{{ grant: "Buka fitur", extend: "Perpanjang", revoke: "Tutup fitur" }[t.mode]}</Button></div>
    </form>
  );
}
