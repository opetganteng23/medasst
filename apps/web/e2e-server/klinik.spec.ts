import { createHmac } from "node:crypto";
import { type Page, expect, test } from "@playwright/test";

const PASSWORD = "simulasi-e2e-1234";
const button = (p: Page, name: string | RegExp) => p.getByRole("button", { name });
const link = (p: Page, name: string | RegExp) => p.getByRole("link", { name });
const row = (p: Page, text: string) => p.getByRole("listitem").filter({ hasText: text });
const menu = (p: Page, name: string) => p.getByRole("navigation").getByRole("link", { name, exact: true }).click();

const crashes: string[] = [];
test.beforeEach(({ page }) => { crashes.length = 0; page.on("pageerror", (e) => crashes.push(e.message)); });
test.afterEach(() => expect(crashes).toEqual([]));

async function login(p: Page, mail: string, password = PASSWORD) {
  await p.goto("");
  if (await p.getByRole("button", { name: "Keluar" }).or(p.getByRole("heading", { name: "Masuk", exact: true })).first().innerText() === "Keluar") await button(p, "Keluar").click();
  await p.getByLabel("Email").fill(mail.includes("@") ? mail : `${mail}@simulasi.medasst.id`);
  await p.getByLabel("Password").fill(password);
  await button(p, "Masuk").click();
}
function totp(secret: string) {
  const bits = [...secret].map((c) => "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".indexOf(c).toString(2).padStart(5, "0")).join("");
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const step = Buffer.alloc(8); step.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
  const h = createHmac("sha1", key).update(step).digest(), i = h[19] & 15;
  return String((h.readUInt32BE(i) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}
/** Masuk pertama untuk akun yang wajib MFA. Mengembalikan satu kode cadangan untuk masuk berikutnya. */
async function firstLogin(p: Page, mail: string) {
  await login(p, mail);
  await expect(p.getByAltText("Kode QR untuk aplikasi autentikator")).toBeVisible();
  await p.getByLabel("Kode dari aplikasi").fill(totp(await p.locator("code").innerText()));
  await button(p, "Aktifkan").click();
  const spare = await p.getByRole("listitem").first().innerText();
  await p.getByLabel("Saya sudah menyimpan kode ini").check();
  await button(p, "Masuk ke Medasst").click();
  await expect(p.getByRole("navigation")).toBeVisible();
  return spare;
}

test("pasien baru sampai ruang dokter, tersimpan di database", async ({ page }) => {
  await login(page, "daftar", "password-yang-salah");
  await expect(page.getByRole("alert")).toBeVisible();
  await login(page, "daftar");
  await menu(page, "Pasien");
  await link(page, "Pasien baru").click();
  const fill = async (nama: string) => {
    await page.getByLabel("Nama lengkap").fill(nama);
    await page.getByLabel("Tanggal lahir").fill("1990-02-03");
    await page.getByLabel("Jenis kelamin").selectOption("female");
    await page.getByLabel("NIK").fill("3273010000000001");
    await button(page, "Simpan pasien").click();
  };
  await fill("Contoh Satu");
  await expect(page.getByRole("heading", { name: "Daftarkan kunjungan" })).toBeVisible();
  await page.getByLabel("Poli").selectOption({ label: "Poli Umum" });
  await page.getByLabel("Pasien setuju direkam").check();
  await button(page, "Masukkan ke antrean").click();
  await expect(row(page, "Contoh Satu")).toContainText("Terdaftar");

  await page.goto("#/pasien/baru");
  await fill("Orang Lain");
  await expect(page.getByText("NIK ini sudah terdaftar")).toBeVisible();
  await expect(button(page, /simpan pasien baru/)).toBeHidden();
  await row(page, "Contoh Satu").getByRole("link", { name: "Ubah data" }).click();
  await page.getByLabel("Telepon").fill("081200000001");
  await button(page, "Simpan perubahan").click();
  await page.getByLabel(/^Cari nama/).fill("contoh");
  await expect(row(page, "Contoh Satu")).toContainText("NIK ************0001");

  await login(page, "perawat");
  await row(page, "Contoh Satu").getByRole("link", { name: "Mulai triase" }).click();
  await button(page, "Identitas cocok, mulai triase").click();
  await page.getByLabel("Keluhan utama").fill("Demam 3 hari");
  await page.getByLabel("Suhu (°C)").fill("38,4");
  await page.getByLabel("Ada alergi", { exact: true }).check();
  await page.getByLabel("Obat atau zat").fill("Amoxicillin");
  await button(page, "Konfirmasi triase").click();
  await expect(page.getByText(/masuk antrean dokter/)).toBeVisible();

  await login(page, "dokter");
  await row(page, "Contoh Satu").getByRole("link", { name: "Buka pasien" }).click();
  await expect(page.getByRole("alert")).toContainText("Amoxicillin");
  await expect(page.getByText("38,4 °C")).toBeVisible();
  await button(page, "Identitas cocok, mulai konsultasi").click();
  await expect(page.getByText(/Konsultasi sudah dimulai/)).toBeVisible();
  await page.reload();
  await expect(page.getByText(/Konsultasi sudah dimulai/)).toBeVisible();
});

test("admin RS memasang MFA, mengundang dokter, dan mengatur poli", async ({ page }) => {
  const spare = await firstLogin(page, "admin");
  await menu(page, "Pengguna dan role");
  await button(page, "Undang pengguna").click();
  await page.getByLabel("Nama lengkap").fill("dr. Baru");
  await page.getByLabel("Email").fill("dr.baru@simulasi.medasst.id");
  await page.getByLabel("Role").selectOption({ label: "Dokter" });
  await page.getByLabel("Poli").selectOption({ label: "Poli Gigi" });
  await button(page, "Undang").last().click();
  const url = await page.getByRole("textbox", { name: "Tautan undangan" }).inputValue();
  await button(page, "Tutup").click();
  await row(page, "dr. Baru").getByRole("button", { name: "Atur" }).click();
  await page.getByLabel("Role").selectOption({ label: "Rekam medis" });
  await button(page, "Tambah role").click();
  await expect(page.getByRole("dialog").getByRole("listitem")).toHaveCount(2);
  await page.keyboard.press("Escape");

  await menu(page, "Fasilitas dan poli");
  await page.getByLabel("Nama poli").fill("Poli Mata");
  await button(page, "Tambah").first().click();
  await expect(page.getByRole("heading", { name: "Poli Mata" })).toBeVisible();
  await page.locator("section", { has: page.getByRole("heading", { name: "Poli Umum" }) }).getByRole("button", { name: "Atur jadwal" }).click();
  await button(page, "Tambah jadwal").click();
  await expect(page.getByRole("dialog").getByText("Senin, 08:00 sampai 14:00")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByLabel("Istilah").fill("Sanmol");
  await button(page, "Tambah").last().click();
  await expect(button(page, "Hapus Sanmol")).toBeVisible();
  await page.getByLabel(/^Teks persetujuan rekaman/).fill("Percakapan ini direkam untuk catatan medis. Pasien boleh menolak.");
  await button(page, "Simpan pengaturan").click();
  await expect(page.getByLabel("Teks persetujuan rekaman (versi 1)")).toBeVisible();

  await menu(page, "Paket dan fitur");
  await page.locator("section", { hasText: "Triase dengan suara" }).getByRole("checkbox").click();
  await expect(page.getByText("Mati")).toBeVisible();
  await menu(page, "Log aktivitas");
  await expect(page.getByRole("cell", { name: "feature.toggle" })).toBeVisible();
  await expect(page.getByRole("navigation").getByRole("link", { name: "Keamanan" })).toBeHidden();    // belum ada di server

  // Masuk lagi memakai kode cadangan, lalu undangan dibuka oleh dokternya.
  await login(page, "admin");
  await page.getByLabel("Kode dari aplikasi").fill(spare);
  await button(page, "Lanjutkan").click();
  await expect(page.getByRole("navigation")).toBeVisible();
  await button(page, "Keluar").click();
  await expect(page.getByRole("heading", { name: "Masuk", exact: true })).toBeVisible();
  await page.goto("about:blank");
  await page.goto(`#token=${url.split("#token=")[1]}`);
  await page.getByLabel(/^Password baru/).fill("sepeda biru di garasi");
  await page.getByLabel("Ulangi password baru").fill("sepeda biru di garasi");
  await button(page, "Simpan password").click();
  await expect(page.getByRole("heading", { name: "Masuk", exact: true })).toBeVisible();
  expect(page.url()).not.toContain("token");
  await login(page, "dr.baru@simulasi.medasst.id", "sepeda biru di garasi");
  await expect(page.getByRole("heading", { name: "Praktik hari ini" })).toBeVisible();
});

test("developer membuka dan menutup fitur", async ({ page }) => {
  await firstLogin(page, "developer");
  const gigi = page.locator("div").filter({ has: page.getByRole("heading", { name: "Poli Gigi", exact: true }) }).last();
  const soap = row(page, "Konsultasi menjadi draf SOAP").and(gigi.getByRole("listitem"));
  await soap.getByRole("button", { name: "Buka" }).click();
  await page.getByLabel("Kuota konsultasi per bulan").fill("50");
  await page.getByLabel("Alasan").fill("Uji coba poli gigi");
  await button(page, "Buka fitur").click();
  await soap.getByRole("button", { name: "Tutup" }).click();
  await page.getByLabel("Alasan").fill("Uji coba selesai");
  await button(page, "Tutup fitur").click();
  await expect(soap.getByRole("button", { name: "Buka" })).toBeVisible();
});

test("role lain, akun sendiri, dan sesi yang berakhir", async ({ page }) => {
  await login(page, "rekammedis");
  await expect(link(page, "Cari pasien")).toBeVisible();
  await login(page, "manajer");
  await expect(page.getByRole("heading", { name: "Manajer RS (contoh)" })).toBeVisible();
  await link(page, "Akun saya").click();
  await expect(page.getByText("Perangkat ini")).toBeVisible();
  await page.goto("#/pasien");
  await expect(page.getByText("Halaman ini tidak tersedia untuk akun Anda.")).toBeVisible();
  await page.context().clearCookies();
  await page.goto("#/profil");
  await expect(page.getByRole("heading", { name: "Masuk", exact: true })).toBeVisible();
  await link(page, "Lupa password").click();
  await expect(page.getByRole("heading", { name: "Lupa password" })).toBeVisible();
  await page.getByLabel("Email").fill("dokter@simulasi.medasst.id");
  await button(page, "Kirim tautan").click();
  await expect(page.getByText(/Pengiriman email belum diatur/)).toBeVisible();
});
