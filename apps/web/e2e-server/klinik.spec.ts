import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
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

/** Mendaftarkan pasien baru ke Poli Umum dengan persetujuan rekaman. */
async function register(p: Page, name: string, born: string) {
  await login(p, "daftar");
  await menu(p, "Pasien");
  await link(p, "Pasien baru").click();
  await p.getByLabel("Nama lengkap").fill(name);
  await p.getByLabel("Tanggal lahir").fill(born);
  await p.getByLabel("Jenis kelamin").selectOption("female");
  await button(p, "Simpan pasien").click();
  await p.getByLabel("Poli").selectOption({ label: "Poli Umum" });
  await p.getByLabel("Pasien setuju direkam").check();
  await button(p, "Masukkan ke antrean").click();
  await expect(row(p, name)).toContainText("Terdaftar");
}

test("pasien baru sampai SOAP disetujui, dikoreksi, dan diekspor", async ({ page }) => {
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
  await button(page, "Tulis catatan sendiri").click();
  await expect(page.getByRole("heading", { name: "Periksa catatan" })).toBeVisible();
  await expect(page.getByText("Demam 3 hari")).toBeVisible();        // terisi dari triase
  await button(page, "Tambah Diagnosis").click();
  await page.getByLabel("Diagnosis", { exact: true }).fill("faringitis");
  await button(page, /^J02/).first().click();
  await button(page, "Simpan isian").click();
  await button(page, "Tambah Resep").click();
  for (const [k, v] of [["Obat", "Amoxicillin"], ["Kekuatan", "500 mg"], ["Dosis", "1 kapsul"], ["Frekuensi", "3x sehari"]]) await page.getByLabel(k, { exact: true }).fill(v);
  await button(page, "Simpan isian").click();
  await expect(page.getByText(/Amoxicillin mungkin bertentangan/)).toBeVisible();
  await expect(button(page, "Setujui catatan")).toBeDisabled();
  await button(page, "Lanjut dengan alasan").click();
  await page.getByLabel(/Alasan klinis/).fill("Alergi sudah diklarifikasi pasien");
  await button(page, "Simpan alasan").click();
  await expect(page.getByText("Siap disetujui.")).toBeVisible();
  const approve = async () => {
    await button(page, "Setujui catatan").click();
    await page.getByLabel("Password Anda").fill(PASSWORD);
    await page.getByRole("dialog").getByRole("button", { name: "Setujui" }).click();
    await expect(page.getByRole("heading", { name: "Catatan medis" })).toBeVisible();
  };
  await approve();

  await link(page, "Surat dan dokumen").click();
  await button(page, "Surat sakit").click();
  await button(page, "Buat surat").click();
  await expect(page.getByText(/beristirahat selama 2 hari/)).toBeVisible();
  await button(page, "Kembali").click();
  await link(page, "Kembali ke catatan").click();

  await button(page, "Salin untuk SIMRS").click();
  await expect(page.getByLabel("Teks yang disalin")).toHaveValue(/Contoh Satu/);
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await button(page, "Pasien cocok, salin").click();
  await expect(page.getByText(/SOAP tersalin/)).toBeVisible();
  await button(page, "Buat koreksi").click();
  await page.getByLabel("Alasan koreksi").fill("Dosis salah ketik");
  await page.getByRole("dialog").getByRole("button", { name: "Buat koreksi" }).click();
  await button(page, /^Ubah Amoxicillin/).click();
  await page.getByLabel("Dosis").fill("2 kapsul");
  await button(page, "Simpan isian").click();
  await expect(page.getByText("Siap disetujui.").or(button(page, "Lanjut dengan alasan"))).toBeVisible();
  if (await button(page, "Lanjut dengan alasan").isVisible()) {
    await button(page, "Lanjut dengan alasan").click();
    await page.getByLabel(/Alasan klinis/).fill("Alergi sudah diklarifikasi pasien");
    await button(page, "Simpan alasan").click();
  }
  await expect(page.getByText("Siap disetujui.")).toBeVisible();
  await approve();
  await expect(page.getByText(/Perbarui juga catatan di SIMRS/)).toBeVisible();
  await page.reload();
  await expect(page.getByText(/2 kapsul/)).toBeVisible();

  await login(page, "rekammedis");
  await menu(page, "Ekspor rekam medis");
  const file = page.waitForEvent("download");
  await link(page, "Unduh berkas JSON").click();
  expect((await file).suggestedFilename()).toMatch(/^rekam-medis-.*json$/);
});

test("rekaman suara mengisi triase dan draf SOAP, juga saat jaringan putus dan halaman ditutup", async ({ page, context }) => {
  test.setTimeout(90_000);
  await register(page, "Contoh Suara", "1985-05-06");

  await login(page, "perawat");
  await row(page, "Contoh Suara").getByRole("link", { name: "Mulai triase" }).click();
  await button(page, "Identitas cocok, mulai triase").click();
  await expect(page.getByText("Server ini memakai hasil contoh.")).toBeVisible();
  await button(page, "Mulai rekam").click();
  await expect(page.getByRole("timer")).toContainText("00:02");
  await button(page, "Selesai dan proses").click();
  await expect(page.getByText("Membuat transkrip")).toBeVisible();
  await page.reload();                                                   // proses tetap dilanjutkan
  await expect(page.getByLabel("Sistolik (mmHg)")).toHaveValue("120", { timeout: 20_000 });
  const unsure = page.getByLabel(/Pastikan angkanya benar/);             // centangnya hilang setelah dipastikan
  while (await unsure.count()) await unsure.first().click();
  await page.getByLabel("Tidak ada alergi").check();
  await button(page, "Konfirmasi triase").click();
  await expect(page.getByText(/masuk antrean dokter/)).toBeVisible();

  await login(page, "dokter");
  await row(page, "Contoh Suara").getByRole("link", { name: "Buka pasien" }).click();
  await button(page, "Identitas cocok, mulai konsultasi").click();
  await button(page, "Mulai rekam").click();
  await expect(page.getByRole("timer")).toContainText("00:01");
  await context.setOffline(true);
  await expect(page.getByText(/Jaringan terputus/)).toBeVisible({ timeout: 10_000 });
  await menu(page, "Antrean dokter");
  await expect(page.getByRole("dialog")).toContainText("Rekaman masih berjalan");
  await button(page, "Hentikan dan pindah").click();
  await context.setOffline(false);
  await row(page, "Contoh Suara").getByRole("link").first().click();
  await expect(page.getByText(/yang belum terkirim/)).toBeVisible();
  await button(page, "Kirim dan proses").click();
  await expect(page.getByText("Siapa yang berbicara?")).toBeVisible({ timeout: 20_000 });
  await button(page, "Benar, buat draf SOAP").click();
  await expect(page.getByRole("heading", { name: "Periksa catatan" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(/Paracetamol, 500 mg/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Transkrip" })).toBeVisible();
  await expect(button(page, "Setujui catatan")).toBeDisabled();
});

test("draf AI ditawarkan tanpa menimpa tulisan dokter", async ({ page }) => {
  test.setTimeout(60_000);
  await register(page, "Contoh Manual", "1970-07-08");
  await login(page, "perawat");
  await row(page, "Contoh Manual").getByRole("link", { name: "Mulai triase" }).click();
  await button(page, "Identitas cocok, mulai triase").click();
  await page.getByLabel("Keluhan utama").fill("Pusing sejak pagi");
  await page.getByLabel("Tidak ada alergi").check();
  await button(page, "Konfirmasi triase").click();
  await expect(page.getByText(/masuk antrean dokter/)).toBeVisible();

  await login(page, "dokter");
  await row(page, "Contoh Manual").getByRole("link", { name: "Buka pasien" }).click();
  await button(page, "Identitas cocok, mulai konsultasi").click();
  await button(page, "Mulai rekam").click();
  await expect(page.getByRole("timer")).toContainText("00:01");
  await button(page, "Selesai dan proses").click();
  await expect(page.getByText("Siapa yang berbicara?")).toBeVisible({ timeout: 20_000 });
  await button(page, "Tulis catatan sendiri").click();
  await link(page, "Pastikan pembicara").click();
  await button(page, "Benar, buat draf SOAP").click();
  await link(page, "Buka catatan").click();
  await button(page, "Lihat draf AI").click({ timeout: 20_000 });
  await button(page, "Isi bagian yang masih kosong").click();
  await expect(page.getByText("Pusing sejak pagi")).toBeVisible();
  await expect(page.getByText(/Paracetamol, 500 mg/)).toBeVisible();
});

test("kunjungan ditunda, formulir kertas, dan data pasien ganda", async ({ page }) => {
  await register(page, "Contoh Tunda", "1977-01-02");
  await row(page, "Contoh Tunda").getByRole("button", { name: "Tunda" }).click();
  await page.getByLabel("Alasan menunda").fill("Pasien ke laboratorium");
  await button(page, "Tunda kunjungan").click();
  await expect(row(page, "Contoh Tunda")).toContainText("Ditunda");
  await row(page, "Contoh Tunda").getByRole("button", { name: "Lanjutkan kunjungan" }).click();
  await expect(row(page, "Contoh Tunda")).toContainText("Terdaftar");
  await menu(page, "Formulir kertas");
  await expect(page.getByText("Formulir pelayanan saat sistem mati")).toBeVisible();

  // Nama dan tanggal lahir yang sama: petugas yakin orangnya berbeda, lalu ternyata data ganda.
  await menu(page, "Pasien");
  await link(page, "Pasien baru").click();
  await page.getByLabel("Nama lengkap").fill("Contoh Tunda");
  await page.getByLabel("Tanggal lahir").fill("1977-01-02");
  await page.getByLabel("Jenis kelamin").selectOption("female");
  await button(page, "Simpan pasien").click();
  await button(page, /simpan pasien baru/).click();
  const old = new Date(Date.now() - 2 * 86400000).toISOString().slice(0, 10);
  await page.getByLabel("Poli").selectOption({ label: "Poli Umum" });
  await page.getByLabel(/dimasukkan dari formulir kertas/).check();
  await page.getByLabel("Waktu kejadian").fill(`${old}T09:30`);
  await button(page, "Masukkan ke antrean").click();
  await expect(page.getByRole("heading", { name: "Pendaftaran" })).toBeVisible();
  await expect(row(page, "Contoh Tunda")).toHaveCount(1);
  await page.getByLabel("Tanggal").fill(old);
  await expect(row(page, "Contoh Tunda")).toHaveCount(1);
  await row(page, "Contoh Tunda").getByRole("button", { name: "Batalkan" }).click();
  await page.getByLabel("Alasan").fill("Salah memasukkan formulir");
  await button(page, "Batalkan kunjungan").click();
  await expect(row(page, "Contoh Tunda")).toContainText("Batal");

  await login(page, "rekammedis");
  await menu(page, "Pasien");
  await page.getByLabel(/^Cari nama/).fill("contoh tunda");
  await expect(row(page, "Contoh Tunda")).toHaveCount(2);
  const mrn = (text: string) => text.match(/No\. RM (\d+)/)![1];
  const rows = await row(page, "Contoh Tunda").allInnerTexts();
  const newest = rows.map(mrn).sort().at(-1)!;
  await row(page, `No. RM ${newest}`).getByRole("link", { name: "Gabungkan data ganda" }).click();
  await button(page, "Cari").click();
  await button(page, "Gabungkan ke sini").click();
  await page.getByLabel("Alasan penggabungan").fill("Terdaftar dua kali saat sistem mati");
  await button(page, "Gabungkan").last().click();
  await expect(page.getByText(/Data digabung ke Contoh Tunda/)).toBeVisible();
  await page.getByLabel(/^Cari nama/).fill("contoh tunda");
  await expect(row(page, "Contoh Tunda")).toHaveCount(1);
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
  await menu(page, "Penggunaan");
  await expect(page.getByRole("heading", { name: "Jam ramai" })).toBeVisible();
  for (const [name, file] of [["Unduh Excel", ".xlsx"], ["Unduh PowerPoint", ".pptx"]]) {
    const saved = page.waitForEvent("download");
    await button(page, name).click();
    const d = await saved;
    expect(d.suggestedFilename()).toContain(file);
    expect(readFileSync(await d.path()).subarray(0, 2).toString()).toBe("PK");     // berkas Office utuh, bukan halaman galat
  }
  await menu(page, "Keamanan");
  await expect(page.getByText("Akun aktif tanpa verifikasi dua langkah")).toBeVisible();
  const saved = page.waitForEvent("download");
  await button(page, "Unduh Excel").click();
  expect((await saved).suggestedFilename()).toContain(".xlsx");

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
  await menu(page, "Penggunaan semua RS");
  await expect(page.getByText("Biaya AI")).toBeVisible();
  await menu(page, "Keamanan");
  await expect(page.getByText("Akses tim Medasst")).toBeVisible();
});

test("role lain, akun sendiri, dan sesi yang berakhir", async ({ page }) => {
  await login(page, "rekammedis");
  await expect(link(page, "Cari pasien")).toBeVisible();
  await login(page, "manajer");
  await expect(page.getByRole("heading", { name: "Manajer RS (contoh)" })).toBeVisible();
  await link(page, "Buka penggunaan").click();
  await expect(page.getByRole("heading", { name: "Per poli" })).toBeVisible();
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
