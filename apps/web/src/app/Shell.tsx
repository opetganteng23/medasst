import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { DEMO, api } from "../api/client";
import type { Role } from "../api/types";
import { useToast } from "../components/ui";
import { ROLE } from "../lib/labels";
import { Logo } from "./Login";
import { setMe, useSession } from "./session";

const MENU: { to: string; label: string; roles: (Role | "platform_admin")[]; ready?: boolean }[] = [
  { to: "/", label: "Beranda", roles: ["registration", "nurse", "doctor", "facility_admin", "medical_records", "manager", "auditor"] },
  { to: "/pasien", label: "Pasien", roles: ["registration", "medical_records"] },
  { to: "/ekspor", label: "Ekspor rekam medis", roles: ["medical_records"], ready: !DEMO },
  { to: "/antrean", label: "Papan antrean", roles: ["registration"] },
  { to: "/triase", label: "Antrean triase", roles: ["nurse"] },
  { to: "/dokter", label: "Antrean dokter", roles: ["doctor"] },
  { to: "/formulir-kertas", label: "Formulir kertas", roles: ["registration", "nurse", "doctor"] },
  { to: "/admin/penggunaan", label: "Penggunaan", roles: ["facility_admin", "manager", "auditor"] },
  { to: "/admin/paket", label: "Paket dan fitur", roles: ["facility_admin"] },
  { to: "/admin/pengguna", label: "Pengguna dan role", roles: ["facility_admin"] },
  { to: "/admin/fasilitas", label: "Fasilitas dan poli", roles: ["facility_admin"] },
  { to: "/admin/keamanan", label: "Keamanan", roles: ["facility_admin", "auditor"] },
  { to: "/admin/log", label: "Log aktivitas", roles: ["facility_admin", "auditor"] },
  { to: "/dev/fitur", label: "Hak fitur", roles: ["platform_admin"] },
  { to: "/dev/penggunaan", label: "Penggunaan semua RS", roles: ["platform_admin"] },
  { to: "/dev/keamanan", label: "Keamanan", roles: ["platform_admin"] },
];

export function Shell() {
  const { me, units, unitId, setUnitId, is } = useSession();
  const [open, setOpen] = useState(false);
  const qc = useQueryClient(), go = useNavigate(), loc = useLocation(), toast = useToast();
  useEffect(() => { setOpen(false); window.scrollTo(0, 0); }, [loc.pathname]);
  const menu = MENU.filter((m) => m.ready !== false && m.roles.some((r) => (r === "platform_admin" ? me.platform_admin : is(r))));
  const role = me.platform_admin ? ROLE.platform_admin : ROLE[me.memberships[0]?.role];

  async function logout() {
    try { await api.post("/auth/logout"); } catch (e) { return toast((e as Error).message, true); }
    setMe(qc, null); go("/masuk", { replace: true });
  }
  async function reset() {
    (await import("../api/demo/db")).resetDb();
    await qc.invalidateQueries(); go("/"); toast("Data demo kembali seperti awal.");
  }
  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[250px_minmax(0,1fr)]">
      <aside className="no-print bg-brand-deep text-white lg:sticky lg:top-0 lg:flex lg:h-dvh lg:flex-col">
        <div className="flex items-center justify-between p-4">
          <div className="flex items-center gap-3 text-lg font-bold"><Logo />Medasst</div>
          <button type="button" className="min-h-11 rounded-lg px-4 font-semibold ring-1 ring-white/40 lg:hidden" aria-expanded={open} onClick={() => setOpen(!open)}>Menu</button>
        </div>
        <div className={`${open ? "flex" : "hidden"} flex-1 flex-col gap-1 px-3 pb-4 lg:flex lg:overflow-y-auto`}>
          <nav aria-label="Menu utama" className="flex flex-col gap-1">
            {menu.map((m) => <NavLink key={m.to} to={m.to} end={m.to === "/"} className={({ isActive }) =>
              `flex min-h-11 items-center rounded-lg px-3 font-medium ${isActive ? "bg-white text-brand-deep" : "text-white/90 hover:bg-white/10"}`}>{m.label}</NavLink>)}
          </nav>
          <div className="mt-4 border-t border-white/20 px-3 pt-4 text-sm lg:mt-auto">
            {units.length > 1 && (is("nurse") || is("doctor")) && (
              <label className="mb-3 block"><span className="mb-1 block text-white/80">Poli aktif</span>
                <select className="field" value={unitId ?? ""} onChange={(e) => { setUnitId(e.target.value); go("/"); }}>
                  {units.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
                </select></label>
            )}
            <div className="font-semibold">{me.user.full_name}</div>
            <div className="text-white/80">{role}{me.organization && `, ${me.organization.name}`}</div>
            {!DEMO && <Link to="/profil" className="mr-5 inline-flex min-h-11 items-center font-semibold underline underline-offset-4">Akun saya</Link>}
            <button type="button" onClick={logout} className="mt-2 min-h-11 font-semibold underline underline-offset-4">Keluar</button>
          </div>
        </div>
      </aside>
      <div className="min-w-0">
        {DEMO && (
          <div className="no-print flex flex-wrap items-center justify-between gap-x-4 bg-ai-tint px-4 py-1.5 text-sm text-ai sm:px-8">
            <span><b>Mode demo.</b> Pasien fiktif dan hasil AI contoh. Jangan isi data pasien asli.</span>
            <button type="button" className="min-h-8 font-semibold underline underline-offset-4" onClick={reset}>Ulangi dari awal</button>
          </div>
        )}
        <main className="mx-auto max-w-6xl px-4 pb-24 pt-5 sm:px-8"><Outlet /></main>
      </div>
    </div>
  );
}
