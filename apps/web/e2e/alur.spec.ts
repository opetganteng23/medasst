import { type Page, expect, test } from "@playwright/test";

const errors: string[] = [];
test.beforeEach(async ({ page }) => {
  errors.length = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Masuk" })).toBeVisible();
});
test.afterEach(() => expect(errors).toEqual([]));

const button = (p: Page, name: string | RegExp) => p.getByRole("button", { name });
const link = (p: Page, name: string | RegExp) => p.getByRole("link", { name });
async function openMenu(p: Page) { const b = button(p, "Menu"); if (await b.isVisible() && (await b.getAttribute("aria-expanded")) === "false") await b.click(); }
async function menu(p: Page, name: string) { await openMenu(p); await p.getByRole("navigation").getByRole("link", { name, exact: true }).click(); await expect(p.locator("[aria-expanded=true]", { hasText: "Menu" })).toHaveCount(0); }
async function as(p: Page, role: RegExp) {
  if (!(await p.getByRole("heading", { name: "Masuk" }).isVisible())) { await openMenu(p); await button(p, "Keluar").click(); }
  await button(p, role).click();
  await expect(p.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(p.getByRole("heading", { name: "Masuk" })).toBeHidden();
}
const row = (p: Page, text: string) => p.getByRole("listitem").filter({ hasText: text });
async function noSideScroll(p: Page) { expect(await p.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0); }

test("pasien baru dari pendaftaran sampai surat sakit", async ({ page }) => {
  await as(page, /^Pendaftaran/);
  await menu(page, "Pasien");
  await link(page, "Pasien baru").click();
  await page.getByLabel("Nama lengkap").fill("Contoh Satu");
  await page.getByLabel("Tanggal lahir").fill("1990-02-03");
  await page.getByLabel("Jenis kelamin").selectOption("female");
  await button(page, "Simpan pasien").click();
  await page.getByLabel("Poli").selectOption({ label: "Poli Umum" });
  await page.getByLabel("Pasien setuju direkam").check();
  await button(page, "Masukkan ke antrean").click();
  await expect(row(page, "Contoh Satu")).toContainText("Menunggu triase");
  await noSideScroll(page);

  await as(page, /^Perawat/);
  await row(page, "Contoh Satu").getByRole("link", { name: "Mulai triase" }).click();
  await button(page, "Identitas cocok, mulai triase").click();
  await button(page, "Mulai rekam").click();
  await button(page, "Selesai dan proses").click();
  await expect(page.getByLabel("Suhu (°C)")).toHaveValue("38,4", { timeout: 10_000 });
  await expect(button(page, "Konfirmasi triase")).toBeDisabled();          // skala nyeri terdengar ragu
  await page.getByLabel(/Terdengar ragu/).click();
  await page.getByLabel("Tidak ada alergi").check();
  await noSideScroll(page);
  await button(page, "Konfirmasi triase").click();
  await expect(page.getByText(/masuk antrean dokter/)).toBeVisible();

  await as(page, /^Dokter Poli Umum/);
  await row(page, "Contoh Satu").getByRole("link", { name: "Buka pasien" }).click();
  await button(page, "Identitas cocok, mulai konsultasi").click();
  await button(page, "Mulai rekam").click();
  await button(page, "Selesai dan proses").click();
  await button(page, "Benar, buat draf SOAP").click({ timeout: 10_000 });
  await expect(page.getByRole("heading", { name: "Periksa catatan" })).toBeVisible({ timeout: 10_000 });
  await expect(button(page, "Setujui catatan")).toBeDisabled();
  await noSideScroll(page);

  await page.getByRole("button", { name: /^Ubah Paracetamol/ }).click();
  await page.getByLabel("Dosis").fill("1 tablet");
  await button(page, "Simpan isian").click();
  await page.getByRole("button", { name: /^Hapus Obat batuk sirup/ }).click();
  await page.getByLabel(/AI tidak yakin/).click();
  await expect(page.getByText("Siap disetujui.")).toBeVisible();
  await button(page, "Setujui catatan").click();
  await page.getByLabel("Password Anda").fill("salah");
  await page.getByRole("dialog").getByRole("button", { name: "Setujui" }).click();
  await expect(page.getByText("Password salah.")).toBeVisible();
  await page.getByLabel("Password Anda").fill("demo1234");
  await page.getByRole("dialog").getByRole("button", { name: "Setujui" }).click();
  await expect(page.getByRole("heading", { name: "Catatan medis" })).toBeVisible();
  await expect(page.getByText("Dikoreksi dokter")).toBeHidden();

  await link(page, "Surat dan dokumen").click();
  await button(page, "Surat sakit").click();
  await button(page, "Buat surat").click();
  await expect(page.getByText(/beristirahat selama 2 hari/)).toBeVisible();
});

test("resep yang bertabrakan dengan alergi menahan persetujuan", async ({ page }) => {
  await as(page, /^Dokter Poli Umum/);
  await row(page, "Intan Permata").getByRole("link").click();
  await expect(page.getByText(/Amoxicillin mungkin bertentangan/)).toBeVisible();
  await expect(button(page, "Setujui catatan")).toBeDisabled();
  await page.getByRole("button", { name: /^Hapus Batuk/ }).click();          // tanpa bukti
  await expect(page.getByText("1 peringatan harus diselesaikan.")).toBeVisible();
  await button(page, "Lanjut dengan alasan").click();
  await page.getByLabel(/Alasan klinis/).fill("Alergi sudah diklarifikasi pasien");
  await button(page, "Simpan alasan").click();
  await expect(page.getByText("Siap disetujui.")).toBeVisible();
});

test("fitur AI hilang total di poli tanpa hak, dan muncul setelah developer membukanya", async ({ page }) => {
  const openAhmad = async () => {
    await as(page, /^Dokter Poli Anak/);
    await row(page, "Ahmad Fauzi").getByRole("link").click();
    const start = button(page, "Identitas cocok, mulai konsultasi");
    await expect(start.or(button(page, "Tulis catatan sendiri"))).toBeVisible();
    if (await start.isVisible()) await start.click();
    await expect(button(page, "Tulis catatan sendiri")).toBeVisible();
  };
  await openAhmad();
  await expect(page.getByText(/rekam konsultasi|terkunci|segera hadir/i)).toBeHidden();

  await as(page, /^Developer/);
  const anak = page.locator("div").filter({ has: page.getByRole("heading", { name: "Poli Anak", exact: true }) }).last();
  await row(page, "Konsultasi menjadi draf SOAP").and(anak.getByRole("listitem")).getByRole("button", { name: "Buka" }).click();
  await page.getByLabel("Alasan").fill("Uji coba");
  await button(page, "Buka fitur").click();
  await expect(page.getByText("Fitur dibuka.")).toBeVisible();
  await noSideScroll(page);

  await openAhmad();
  await expect(page.getByRole("heading", { name: "Rekam konsultasi" })).toBeVisible();
});

test("semua layar admin dan developer terbuka", async ({ page }) => {
  await as(page, /^Admin RS/);
  await expect(page.getByText(/Paket berakhir 6 hari lagi/)).toBeVisible();
  for (const [name, text] of [["Penggunaan", "Per poli"], ["Paket dan fitur", "Kuota konsultasi AI bulan ini"], ["Pengguna dan role", "Ns. Dewi Lestari"],
    ["Fasilitas dan poli", "Poli Anak"], ["Keamanan", "SEV-3"], ["Log aktivitas", "auth.login"]]) {
    await menu(page, name);
    await expect(page.getByRole("main").getByText(text).first()).toBeVisible();
    await noSideScroll(page);
  }
  await as(page, /^Developer/);
  for (const [name, text] of [["Penggunaan semua RS", "Biaya AI"], ["Keamanan", "Platform"]]) {
    await menu(page, name);
    await expect(page.getByRole("main").getByText(text).first()).toBeVisible();
    await noSideScroll(page);
  }
});

test("menolak role yang membuka alamat milik role lain", async ({ page }) => {
  await as(page, /^Pendaftaran/);
  await page.goto("/#/catatan/enc-2");
  await expect(page.getByText("Halaman ini tidak tersedia untuk akun Anda.")).toBeVisible();
});
