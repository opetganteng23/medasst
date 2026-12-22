import { Navigate, Outlet, type RouteObject, useRouteError } from "react-router";
import { DEMO } from "../api/client";
import type { Role } from "../api/types";
import { Button, Load, Notice } from "../components/ui";
import { AuditLog, PackagePage, SecurityPage, UsagePage } from "../features/admin";
import { DevFeatures } from "../features/developer";
import { Consultation } from "../features/consultation";
import { Documents, ExportRecords } from "../features/documents";
import { Home } from "../features/home";
import { DoctorQueue, QueueBoard, TriageQueue } from "../features/queues";
import { EditPatient, NewEncounter, NewPatient, Patients } from "../features/registration";
import { MergePatient, PaperForm } from "../features/flow";
import { FacilitySettings } from "../features/facility";
import { Review } from "../features/review";
import { TriagePage } from "../features/triage";
import { Users } from "../features/users";
import { Forgot, Mfa, NewPassword, Profile } from "./account";
import { Login } from "./Login";
import { SessionProvider, useMe, useSession } from "./session";
import { Shell } from "./Shell";

function Private() {
  const q = useMe();
  return <Load q={q}>{(me) => (me ? me.mfa !== "ok" ? <Mfa enroll={me.mfa === "enroll"} /> : <SessionProvider me={me}><Shell /></SessionProvider> : <Navigate to="/masuk" replace />)}</Load>;
}
/** Menyembunyikan layar dari role lain. Penolakan yang sebenarnya tetap dilakukan server. */
function Only({ roles }: { roles: (Role | "platform_admin")[] }) {
  const { me, is } = useSession();
  return roles.some((r) => (r === "platform_admin" ? me.platform_admin : is(r))) ? <Outlet /> : <Notice tone="bad">Halaman ini tidak tersedia untuk akun Anda.</Notice>;
}
function Crash() {
  console.error(useRouteError());
  return <main className="p-6"><Notice tone="bad" action={<Button onClick={() => location.reload()}>Muat ulang</Button>}>Halaman ini gagal dibuka. Muat ulang untuk mencoba lagi.</Notice></main>;
}

export const routes: RouteObject[] = [
  { path: "/masuk", element: <Login /> },
  ...(DEMO ? [] : [{ path: "/lupa-password", element: <Forgot /> }, { path: "/password-baru", element: <NewPassword /> }]),
  { element: <Private />, errorElement: <Crash />, children: [
    { path: "/", element: <Home /> },
    ...(DEMO ? [] : [{ path: "/profil", element: <Profile /> }]),
    { element: <Only roles={["registration", "medical_records"]} />, children: [
      { path: "/pasien", element: <Patients /> }, { path: "/pasien/baru", element: <NewPatient /> }, { path: "/pasien/:patientId/ubah", element: <EditPatient /> },
    ] },
    ...(DEMO ? [] : [{ element: <Only roles={["medical_records"]} />, children: [{ path: "/ekspor", element: <ExportRecords /> }, { path: "/pasien/:patientId/gabung", element: <MergePatient /> }] }]),
    { element: <Only roles={["registration", "nurse", "doctor"]} />, children: [{ path: "/formulir-kertas", element: <PaperForm /> }] },
    { element: <Only roles={["registration"]} />, children: [
      { path: "/kunjungan/baru/:patientId", element: <NewEncounter /> }, { path: "/antrean", element: <QueueBoard /> },
    ] },
    { element: <Only roles={["nurse"]} />, children: [{ path: "/triase", element: <TriageQueue /> }, { path: "/triase/:id", element: <TriagePage /> }] },
    { element: <Only roles={["doctor"]} />, children: [
      { path: "/dokter", element: <DoctorQueue /> }, { path: "/konsultasi/:id", element: <Consultation /> },
      { path: "/catatan/:id", element: <Review /> }, { path: "/dokumen/:id", element: <Documents /> },
    ] },
    { element: <Only roles={["facility_admin", "auditor"]} />, children: [{ path: "/admin/log", element: <AuditLog /> }, { path: "/admin/keamanan", element: <SecurityPage key="rs" /> }] },
    { element: <Only roles={["facility_admin", "manager", "auditor"]} />, children: [{ path: "/admin/penggunaan", element: <UsagePage key="rs" /> }] },
    { element: <Only roles={["facility_admin"]} />, children: [
      { path: "/admin/paket", element: <PackagePage /> },
      { path: "/admin/pengguna", element: <Users /> }, { path: "/admin/fasilitas", element: <FacilitySettings /> },
    ] },
    { element: <Only roles={["platform_admin"]} />, children: [
      { path: "/dev/fitur", element: <DevFeatures /> }, { path: "/dev/penggunaan", element: <UsagePage key="dev" all /> },
      { path: "/dev/keamanan", element: <SecurityPage key="dev" all /> },
    ] },
    { path: "*", element: <Notice>Halaman tidak ditemukan.</Notice> },
  ] },
];
