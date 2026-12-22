import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { DEMO, api } from "../api/client";
import type { AdminUser, Role } from "../api/types";
import { useAction, useSession } from "../app/session";
import { Badge, Button, Dialog, Field, Load, PageHead, useToast } from "../components/ui";
import { ROLE } from "../lib/labels";

const ASSIGNABLE: Role[] = ["registration", "nurse", "doctor", "medical_records", "manager", "facility_admin"];
const STATE = { active: ["Aktif", "ok"], invited: ["Diundang", "ai"], disabled: ["Nonaktif", "neutral"] } as const;
interface RoleForm { role: Role; unit_id: string }
const needsUnit = (r: Role) => r === "nurse" || r === "doctor";
/** Server menolak unit_id kosong, dan role selain perawat dan dokter berlaku untuk seluruh RS. */
const roleBody = (f: RoleForm) => ({ role: f.role, unit_id: needsUnit(f.role) ? f.unit_id : null });

function RoleFields({ f, onChange }: { f: RoleForm; onChange: (f: RoleForm) => void }) {
  const { units } = useSession();
  return (<>
    <Field label="Role"><select className="field" value={f.role} onChange={(e) => onChange({ ...f, role: e.target.value as Role })}>{ASSIGNABLE.map((r) => <option key={r} value={r}>{ROLE[r]}</option>)}</select></Field>
    {needsUnit(f.role) && <Field label="Poli"><select required className="field" value={f.unit_id} onChange={(e) => onChange({ ...f, unit_id: e.target.value })}><option value="" disabled>Pilih poli</option>{units.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></Field>}
  </>);
}

export function Users() {
  const { me, facilityId } = useSession(), toast = useToast();
  const q = useQuery({ queryKey: ["users"], queryFn: () => api.all<AdminUser>("/users") });
  const [open, setOpen] = useState(false);
  const [managing, setManaging] = useState<string | null>(null);
  const [link, setLink] = useState<{ name: string; url: string } | null>(null);
  const empty = { full_name: "", email: "", role: "nurse" as Role, unit_id: "" };
  const [f, setF] = useState(empty);
  const showLink = (name: string, url?: string | null) => (url ? setLink({ name, url }) : toast(`Undangan untuk ${name} dibuat.`));
  const invite = useAction(() => api.post<AdminUser & { invite_link?: string | null }>("/users", { full_name: f.full_name, email: f.email, ...roleBody(f), facility_id: facilityId }), (u) => { setOpen(false); setF(empty); showLink(u.full_name, u.invite_link); });
  return (<>
    <PageHead title="Pengguna dan role" action={<Button variant="primary" onClick={() => setOpen(true)}>Undang pengguna</Button>} />
    <Load q={q}>{(d) => { const now = d.items.find((u) => u.id === managing); return (<>
      <ul className="divide-y divide-line rounded-xl border border-line bg-white">{d.items.map((u) => (
        <li key={u.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
          <div className="min-w-0 flex-1 basis-56"><div className="font-semibold">{u.full_name}</div><div className="break-all text-sm text-soft">{u.email}</div></div>
          <div className="basis-52 text-sm">{u.roles.map((r) => <div key={r.id}>{ROLE[r.role]}{r.unit && `, ${r.unit.name}`}</div>)}</div>
          <div className="flex gap-2"><Badge tone={STATE[u.status][1]}>{STATE[u.status][0]}</Badge>{!u.mfa && <Badge>Tanpa MFA</Badge>}</div>
          {u.id === me.user.id ? <span className="ml-auto text-sm text-soft">Akun Anda</span> : <Button variant="quiet" className="ml-auto" onClick={() => setManaging(u.id)}>Atur</Button>}
        </li>))}</ul>
      <Dialog open={!!now} onClose={() => setManaging(null)} title={now?.full_name ?? ""}>{now && <Manage u={now} onLink={(url) => { setManaging(null); showLink(now.full_name, url); }} />}</Dialog>
    </>); }}</Load>
    <Dialog open={open} onClose={() => setOpen(false)} title="Undang pengguna">
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); invite.mutate(undefined); }}>
        <Field label="Nama lengkap"><input required minLength={2} className="field" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="Email"><input required type="email" className="field" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        <RoleFields f={f} onChange={(r) => setF({ ...f, ...r })} />
        <div className="flex justify-end gap-2"><Button onClick={() => setOpen(false)}>Batal</Button><Button type="submit" variant="primary" disabled={invite.isPending}>Undang</Button></div>
      </form>
    </Dialog>
    <Dialog open={!!link} onClose={() => setLink(null)} title={`Tautan undangan ${link?.name ?? ""}`}>
      <p className="mb-3">Email belum diatur di server, jadi berikan tautan ini langsung kepada orangnya. Tautan berlaku sekali.</p>
      <input readOnly aria-label="Tautan undangan" className="field" value={link?.url ?? ""} onFocus={(e) => e.target.select()} />
      <div className="mt-4 flex justify-end gap-2"><Button onClick={() => setLink(null)}>Tutup</Button>
        <Button variant="primary" onClick={() => navigator.clipboard.writeText(link!.url).then(() => toast("Tautan disalin."), () => toast("Browser menolak menyalin. Salin dari kotaknya.", true))}>Salin tautan</Button></div>
    </Dialog>
  </>);
}

function Manage({ u, onLink }: { u: AdminUser; onLink: (url: string | null) => void }) {
  const { facilityId } = useSession(), toast = useToast();
  const [f, setF] = useState<RoleForm>({ role: "nurse", unit_id: "" });
  const [sure, setSure] = useState(false);
  const status = useAction((s: string) => api.patch(`/users/${u.id}`, { status: s }), () => toast("Status pengguna diubah."));
  const add = useAction(() => api.post(`/users/${u.id}/roles`, { ...roleBody(f), facility_id: facilityId }), () => toast("Role ditambahkan."));
  const remove = useAction((id: string) => api.del(`/users/${u.id}/roles/${id}`), () => toast("Role dihapus."));
  const resend = useAction(() => api.post<{ invite_link: string | null }>(`/users/${u.id}/invite`), (r) => onLink(r.invite_link));
  const mfa = useAction(() => api.post(`/users/${u.id}/mfa/reset`), () => { setSure(false); toast("Verifikasi dua langkah dihapus. Pengguna memasangnya lagi saat masuk."); });
  return (
    <div className="space-y-5">
      <ul className="divide-y divide-line rounded-lg border border-line">{u.roles.map((r) => <li key={r.id} className="flex min-h-12 items-center justify-between gap-3 px-3">{ROLE[r.role]}{r.unit && `, ${r.unit.name}`}
        {!DEMO && <Button variant="quiet" disabled={remove.isPending} onClick={() => remove.mutate(r.id)}>Hapus role</Button>}</li>)}{!u.roles.length && <li className="p-3 text-soft">Belum punya role.</li>}</ul>
      {!DEMO && <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); add.mutate(undefined); }}><RoleFields f={f} onChange={setF} /><Button type="submit" disabled={add.isPending}>Tambah role</Button></form>}
      <div className="flex flex-wrap gap-2 border-t border-line pt-4">
        {u.status === "invited" ? !DEMO && <Button disabled={resend.isPending} onClick={() => resend.mutate(undefined)}>Buat ulang undangan</Button>
          : <Button variant={u.status === "active" ? "danger" : "plain"} disabled={status.isPending} onClick={() => status.mutate(u.status === "active" ? "disabled" : "active")}>{u.status === "active" ? "Nonaktifkan" : "Aktifkan"}</Button>}
        {!DEMO && u.mfa && !sure && <Button onClick={() => setSure(true)}>Ponsel hilang</Button>}
      </div>
      {sure && <div className="rounded-lg bg-ai-tint p-4"><p>Verifikasi dua langkah akun ini dihapus dan semua perangkatnya dikeluarkan. Pastikan yang meminta benar orangnya.</p>
        <div className="mt-3 flex gap-2"><Button onClick={() => setSure(false)}>Batal</Button><Button variant="danger" disabled={mfa.isPending} onClick={() => mfa.mutate(undefined)}>Hapus verifikasi</Button></div></div>}
    </div>
  );
}
