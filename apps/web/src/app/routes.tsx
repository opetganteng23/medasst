import { Navigate, Outlet, type RouteObject, useRouteError } from "react-router";
import type { Role } from "../api/types";
import { Button, Load, Notice } from "../components/ui";
import { AuditLog, FacilitySettings, PackagePage, SecurityPage, UsagePage, Users } from "../features/admin";
import { DevFeatures } from "../features/developer";
import { Consultation } from "../features/consultation";
import { Documents } from "../features/documents";
import { Home } from "../features/home";
import { DoctorQueue, QueueBoard, TriageQueue } from "../features/queues";
import { NewEncounter, NewPatient, Patients } from "../features/registration";
import { Review } from "../features/review";
import { TriagePage } from "../features/triage";
import { Login } from "./Login";
import { SessionProvider, useMe, useSession } from "./session";
import { Shell } from "./Shell";

function Private() {
  const q = useMe();
  return <Load q={q}>{(me) => (me ? <SessionProvider me={me}><Shell /></SessionProvider> : <Navigate to="/masuk" replace />)}</Load>;
}
/** Menyembunyikan layar dari role lain. Penolakan yang sebenarnya tetap dilakukan server. */
function Only({ role }: { role: Role | "platform_admin" }) {
  const { me, is } = useSession();
  return (role === "platform_admin" ? me.platform_admin : is(role)) ? <Outlet /> : <Notice tone="bad">Halaman ini tidak tersedia untuk akun Anda.</Notice>;
}
function Crash() {
  console.error(useRouteError());
  return <main className="p-6"><Notice tone="bad" action={<Button onClick={() => location.reload()}>Muat ulang</Button>}>Halaman ini gagal dibuka. Muat ulang untuk mencoba lagi.</Notice></main>;
}

export const routes: RouteObject[] = [
  { path: "/masuk", element: <Login /> },
  { element: <Private />, errorElement: <Crash />, children: [
    { path: "/", element: <Home /> },
    { element: <Only role="registration" />, children: [
      { path: "/pasien", element: <Patients /> }, { path: "/pasien/baru", element: <NewPatient /> },
      { path: "/kunjungan/baru/:patientId", element: <NewEncounter /> }, { path: "/antrean", element: <QueueBoard /> },
    ] },
    { element: <Only role="nurse" />, children: [{ path: "/triase", element: <TriageQueue /> }, { path: "/triase/:id", element: <TriagePage /> }] },
    { element: <Only role="doctor" />, children: [
      { path: "/dokter", element: <DoctorQueue /> }, { path: "/konsultasi/:id", element: <Consultation /> },
      { path: "/catatan/:id", element: <Review /> }, { path: "/dokumen/:id", element: <Documents /> },
    ] },
    { element: <Only role="facility_admin" />, children: [
      { path: "/admin/penggunaan", element: <UsagePage key="rs" /> }, { path: "/admin/paket", element: <PackagePage /> },
      { path: "/admin/pengguna", element: <Users /> }, { path: "/admin/fasilitas", element: <FacilitySettings /> },
      { path: "/admin/keamanan", element: <SecurityPage key="rs" /> }, { path: "/admin/log", element: <AuditLog /> },
    ] },
    { element: <Only role="platform_admin" />, children: [
      { path: "/dev/fitur", element: <DevFeatures /> }, { path: "/dev/penggunaan", element: <UsagePage key="dev" all /> },
      { path: "/dev/keamanan", element: <SecurityPage key="dev" all /> },
    ] },
    { path: "*", element: <Notice>Halaman tidak ditemukan.</Notice> },
  ] },
];
