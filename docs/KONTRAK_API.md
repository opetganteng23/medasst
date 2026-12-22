# Kontrak API R1 (usulan sisi web)

Status: login, pasien, kunjungan, triase, pengguna, fasilitas, hak fitur, dan log aktivitas **sudah mengikuti server**. Sisanya masih
usulan dari MTS v0.5 bagian 14. Tipe lengkapnya di `apps/web/src/api/types.ts`.
Contoh perilakunya di `apps/web/src/api/demo/`, yaitu server tiruan di browser yang mengikuti kontrak ini.
Setelah server menerbitkan OpenAPI, OpenAPI itulah acuannya.

## Aturan umum

- Awalan `/api/v1`, JSON, nama isian `snake_case`, waktu ISO 8601 dengan zona, tanggal `YYYY-MM-DD`.
- Sesi lewat cookie HttpOnly. Permintaan yang mengubah data membawa `X-CSRF-Token` dari `/auth/me`.
- `POST` yang membuat atau menyetujui membawa `Idempotency-Key`.
- Galat selalu `{"error": {code, message, fields, correlation_id}}`. `message` boleh tampil ke pengguna.
- Daftar selalu `{items, next_cursor}`.
- Unit dan fasilitas dari browser hanya filter. Server tetap memeriksa hak pengguna.

## Endpoint

| Method | Endpoint | Isi permintaan | Jawaban |
|---|---|---|---|
| POST | `/auth/login` | `email, password` | `Me` |
| POST | `/auth/logout` | | 204 |
| GET | `/auth/me` | | `Me` |
| GET | `/me/features?unit_id=` | | `{features: Feature[]}` |
| GET | `/units` | | `Page<Unit>` |
| GET | `/facilities/{id}` | | `Facility` |
| PATCH | `/facilities/{id}` | sebagian `Facility` | `Facility` |
| GET | `/patients?q=` | minimal 2 huruf: nama, No. RM, NIK, atau tanggal lahir | `Page<Patient>` |
| POST | `/patients` | `PatientInput` | `Patient`, atau 409 dengan `fields.candidates`: `POSSIBLE_DUPLICATE` bisa dilewati dengan `duplicate_confirmed`, `DUPLICATE_NIK` tidak |
| GET | `/patients/{id}` | | `Patient` |
| GET | `/patients/{id}/history` | | `Page<HistoryItem>` |
| GET | `/encounters?unit_id=&date=` | | `Page<EncounterSummary>` |
| POST | `/encounters` | `EncounterInput` | `Encounter` |
| GET | `/encounters/{id}` | | `Encounter` |
| POST | `/encounters/{id}/transitions` | `to, reason?` | `Encounter` |
| POST | `/encounters/{id}/consents` | `status, given_by, relationship, text_version` | `Encounter` |
| PUT | `/encounters/{id}/triage` | `Triage` | `Encounter` |
| POST | `/encounters/{id}/triage/confirm` | | `Encounter`, status menjadi `MENUNGGU_DOKTER` |
| POST | `/encounters/{id}/recordings` | `purpose, mime` | `Recording` dengan `received` |
| GET | `/recordings/{id}` | | `Recording`, untuk melanjutkan unggahan |
| PUT | `/recordings/{id}/chunks/{n}` | byte potongan, n mulai 0 | `Recording`. Paling besar 5 MB, aman dikirim ulang |
| POST | `/recordings/{id}/complete` | `chunks, sha256` | `Job`, atau 409 `CHUNKS_MISSING`, `CHECKSUM_MISMATCH` |
| GET | `/recordings/{id}/transcript` | | `Transcript` |
| PATCH | `/recordings/{id}/speakers` | `roles` | `Job`, pekerjaan berlanjut |
| GET | `/recordings/{id}/triage-draft` | | `Triage`, usulan dari suara |
| GET | `/ai/jobs/{id}` | | `Job` |
| POST | `/ai/jobs/{id}/retry`, `/ai/jobs/{id}/cancel` | | `Job` |
| GET, POST | `/encounters/{id}/notes` | | Semua versi, atau `Note` manual berisi data triase |
| GET | `/notes/{id}` | | `Note` |
| PATCH | `/notes/{id}` | `version, soap` | `Note`, atau 409 `NOTE_VERSION_CONFLICT` |
| POST | `/safety-findings/{id}/resolve` | `note_id, reason` | `Note` |
| POST | `/notes/{id}/approve` | `version, password` | `Note`, atau 409 `NOTE_BLOCKED` |
| POST | `/notes/{id}/amend` | `reason` | `Note` draf baru |
| POST | `/notes/{id}/void` | `reason` | `Note` dibatalkan |
| GET | `/notes/{id}/copy-text` | | `{mrn, full_name, text}` |
| POST | `/notes/{id}/copied` | | 204. Mencatat penyalinan ke SIMRS |
| GET, POST | `/encounters/{id}/documents` | `kind, fields`: `starts_on, days` (surat sakit) atau `to, reason` (rujukan) | `Page<ClinicalDocument>`, `ClinicalDocument` |
| POST | `/documents/{id}/printed` | | 204. Mencatat pencetakan |
| GET | `/terminology/icd10?q=` | | `Page<{code, name}>` |
| GET | `/exports/records?date_from=&date_to=` | | Unduhan JSON, paling lama satu tahun |
| GET, POST | `/users` | `full_name, email, role, unit_id` | `Page<AdminUser>`, `AdminUser` |
| PATCH | `/users/{id}` | `status` | `AdminUser` |
| GET | `/audit-logs` | | `Page<AuditEntry>` |
| GET | `/facilities/{id}/features` | | `FacilityPackage` |
| PATCH | `/units/{id}/features` | `feature, enabled` | `FacilityPackage` |
| GET | `/facilities/{id}/usage?unit_id=&days=` | | `Usage` tanpa biaya. Jumlah berupa angka, `"<5"` (1 sampai 4), atau `"*"` (5 atau lebih, ditutup) |
| GET | `/facilities/{id}/security?days=` | | `Security` beserta `indicators` |
| GET | `/security-alerts?facility_id=` | | `Page<SecurityAlert>` |
| POST | `/reports` | `kind` (`usage`, `security`), `format` (`xlsx`, `pptx`), `facility_id, unit_id, date_from, date_to` | `Report`. Laporan keamanan hanya `xlsx` |
| GET | `/reports/{id}`, `/reports/{id}/download` | | `Report`, berkasnya. Dihapus setelah 24 jam |
| GET | `/admin/catalog` | | `Page<CatalogItem>` |
| GET | `/admin/facilities` | | `Page<{id, name, organization, units}>` |
| GET, POST | `/admin/entitlements` | `feature, facility_id, unit_id, starts_on, ends_on, reason, contract_no` | `Page<Entitlement>`, `Entitlement` |
| PATCH | `/admin/entitlements/{id}` | `ends_on` atau `revoked`, dan `reason` | `Entitlement` |
| GET | `/admin/usage?facility_id=&days=` | | `Usage` dengan biaya dan galat |
| GET | `/admin/security` | | `Security` |
| PATCH | `/security-alerts/{id}` | `status, note` (wajib saat menutup) | `SecurityAlert` |

## Tambahan terhadap MTS

- `AWAITING_SPEAKERS` pada status pekerjaan AI. Pipeline berhenti di sini sampai peran pembicara dikonfirmasi (D-2).
- `/recordings/{id}/triage-draft`, `/notes/{id}/copied`, `/admin/catalog`, dan `/admin/facilities`.
- Angka tanda vital disimpan terpisah, misalnya `systolic` dan `diastolic`, dengan satuan tetap.

## Fitur tanpa hak

Server menjawab `403 FEATURE_NOT_ENTITLED`. Web menyembunyikan menu, tombol, dan rutenya tanpa label "terkunci".
