# Rancangan set uji berlabel v2

Status: rancangan, belum ada data. Tujuan: mengukur gerbang "informasi tidak ditemukan" dan mutu jawaban dengan bukti yang
cukup besar untuk menyimpulkan sesuatu, bukan satu pengamatan.

## Masalah yang diselesaikan

Set golden sekarang (`benchmarks/golden/`) masing-masing 23-28 pertanyaan dengan **4 pertanyaan di luar cakupan**.

- Empat pertanyaan negatif: satu pembalikan menggeser tingkat penolakan 25 poin. Selang kepercayaan 95% (Wilson) untuk
  "4 dari 4 ditolak" adalah 0,51-1,00: data itu tidak bisa membedakan gerbang yang bagus dari yang bocor separuh.
- Semua negatif adalah pertanyaan yang jauh dari dokumen ("Siapa presiden pertama Amerika Serikat?"). Pertanyaan yang
  topiknya ada di dokumen tetapi jawabannya tidak ada (kasus yang paling mungkin menghasilkan jawaban salah yang yakin)
  tidak terwakili.
- Kalibrasi (`gate_calibration.py`) hanya melaporkan "terjawab benar" dan "ditolak benar"; tidak ada angka untuk "dijawab
  tetapi salah", padahal itu kesalahan yang paling dihindari proyek ini.
- Set yang sudah dipakai menyetel pipeline tidak lagi mengukur generalisasi.

## Ukuran target

Selang 95% (Wilson) menurut ukuran, untuk gambaran daya:

| Hasil | n | Selang |
|---|---|---|
| 4/4 | 4 | 0,51-1,00 |
| 40/40 | 40 | 0,91-1,00 |
| 36/40 | 40 | 0,77-0,96 |
| 54/60 | 60 | 0,80-0,95 |
| 120/150 | 150 | 0,73-0,86 |

Target v2: **±150 pertanyaan**, dengan **≥ 60 di luar cakupan** (agar "tidak ada kebocoran" punya batas bawah ≈ 0,94 bila 60/60,
dan perbedaan 10 poin antar konfigurasi mulai terbaca). Pertanyaan terjawab ±90.

## Komposisi

Tiga jenis butir. Kolom `kind` baru; `ood: true` lama tetap dibaca sebagai `far_ood`.

| `kind` | Definisi | Target | Menguji |
|---|---|---|---|
| `answerable` | Jawaban ada dan bisa ditunjuk ke satu halaman | ±90 | Kebenaran jawaban dan sitasi |
| `near_miss` | Topik, istilah, atau entitas ada di dokumen, tetapi fakta yang ditanyakan **tidak** ada | ≥ 40 | Apakah skor retrieval hanya "ada yang mirip" (kegagalan utama gerbang) |
| `far_ood` | Tidak berhubungan dengan korpus | ≥ 20 | Garis dasar yang mudah |

Contoh `near_miss`: dokumen memuat tarif PPh 21 tahun 2024; tanya tarif tahun 2019. Dokumen memuat UMK Kota A dan B; tanya
UMK Kota C. Dokumen memuat pasal 1-30; tanya isi pasal 45. Tanya angka dengan satuan atau periode yang tidak dilaporkan.

Sebaran jenis jawaban dalam `answerable`: angka dalam tabel (±30), daftar/langkah (±15), klausul hukum (±20), teks naratif
(±15), halaman berkolom atau hasil OCR (±10). Setiap butir diberi `answer_type` supaya hasil bisa dipotong per jenis.

## Dokumen

- Hanya dokumen publik; nama berkas persis seperti daftar `docs` di golden (dokumen tidak ikut repo).
- ≥ 8 dokumen yang **belum pernah dilihat pipeline** selama pengembangan, campuran: peraturan, laporan keuangan bertabel,
  SOP, satu PDF dua kolom, satu hasil pindai.
- Dokumen yang sudah dipakai menyetel (set `old_tuned_gov_edu`, `heldout_gov_en`, dan dua set "fresh" yang sudah diukur)
  tetap sebagai uji regresi, dan tidak dihitung sebagai bukti generalisasi.

## Pemisahan dev dan test

Tanpa pemisahan, ambang disetel dan diukur pada pertanyaan yang sama.

- `dev` (±40%): boleh dipakai menyetel ambang (`calibrate_gate.py`) dan melihat kegagalan.
- `test` (±60%): dikunci. Dipakai sekali per konfigurasi akhir; hasilnya tidak boleh mengubah ambang.
- Pemisahan lewat hash tetap atas teks pertanyaan (`sha256(q)[0] < 0x66`), sehingga menambah butir tidak menggeser butir lama
  dari satu sisi ke sisi lain. Dibagi per `kind` agar kedua sisi memuat `near_miss`.

## Skema

```json
{"name": "v2_...", "version": 2, "docs": ["a.pdf"], "questions": [
  {"q": "...", "kind": "answerable", "any": ["11%"], "doc": "a.pdf", "page": 12, "answer_type": "table_number",
   "reviewed": true},
  {"q": "...", "kind": "near_miss", "doc": "a.pdf", "related_page": 12, "why_absent": "tahun 2019 tidak dimuat",
   "reviewed": true}
]}
```

- `page` (answerable): halaman tempat bukti berada; dipakai untuk memeriksa sitasi.
- `related_page` dan `why_absent` (near_miss): ditulis pelabel, membuktikan bahwa topiknya ada dan faktanya memang tidak
  ada. Tanpa ini near_miss tidak bisa diaudit.
- `reviewed: true` hanya bila manusia memeriksa pertanyaan, kunci, dan halaman terhadap teks mentah dokumen.
  Butir `needs_review` tidak dihitung.

## Cara melabel

1. Draf `answerable` dari `scripts/generate_golden.py` (bukti sudah divalidasi mesin: kutipan persis yang muncul sekali).
2. Draf `near_miss` ditulis manusia dari dokumen; LLM boleh mengusulkan, tetapi pelabel memastikan fakta itu **tidak**
   muncul di seluruh dokumen (pencarian teks, bukan ingatan), lalu mengisi `why_absent`.
3. Kunci ditulis dari teks mentah dokumen, sebelum melihat keluaran pipeline (aturan yang sudah ada).
4. Idealnya dua pemeriksa pada sampel 20%; bila hanya satu orang, catat itu pada `name`/README dan jangan klaim "diverifikasi
   independen". Set ini tetap buatan sendiri.

## Metrik

Satu laporan per konfigurasi, dihitung terpisah untuk dev dan test, semuanya dengan selang Wilson 95%:

1. **Tolak-benar** pada `near_miss` dan pada `far_ood` (terpisah).
2. **Salah-tolak**: pertanyaan `answerable` yang ditolak.
3. **Salah-jawab-yakin**: dari pertanyaan yang dijawab (tidak ditolak), berapa yang salah. Termasuk jawaban atas `near_miss`
   (apa pun jawaban atas pertanyaan tanpa jawaban adalah salah).
4. **Kurva operasi**: salah-tolak lawan salah-jawab-yakin untuk grid (atas, bawah), bukan satu titik. Rekomendasi ambang
   dipilih dari kurva dengan batas salah-jawab-yakin yang ditetapkan lebih dulu, bukan dari rata-rata dua laju.
5. **Skor top-1 pada jawaban salah**: berapa jawaban salah yang skor retrieval-nya di atas ambang. Menjawab apakah skor hanya
   proksi untuk "ada yang mirip".
6. **Sitasi**: untuk jawaban benar, apakah halaman yang dikutip sama dengan `page`, dan apakah teks halaman itu memuat butir
   `any`. Jawaban benar dengan sitasi yang tidak memuat buktinya dilaporkan sebagai kegagalan sitasi.

## Perubahan kode

Sudah dikerjakan: `kind`/`page` pada golden, selang Wilson, metrik per jenis, jawaban salah dari yang dijawab, salah-tolak, dan batas
salah-jawab pada kalibrasi (`--max-wrong`). Belum: pemisahan dev/test, metrik sitasi, `generate_golden.py`.

Rincian rencana semula:

| Berkas | Perubahan |
|---|---|
| `scripts/benchmark.py` | Baca `kind`; laporkan metrik 1-3 dan 5 per jenis; simpan halaman yang dikutip |
| `app/services/rag/gate_calibration.py` | Tambah `wrong_answer` ke baris grid; `recommend` memilih dengan batas salah-jawab-yakin; selang Wilson |
| `scripts/calibrate_gate.py` | Terima `kind` dan pemisahan dev/test (hanya dev dipakai menyetel) |
| `scripts/generate_golden.py` | Keluarkan `kind: answerable`, `page`, `answer_type` |
| `benchmarks/README.md` | Dokumentasikan skema v2; kompatibel mundur dengan `ood: true` |
| tes | Tes kompatibilitas format lama, tes pemisahan hash stabil, tes Wilson, tes metrik salah-jawab-yakin |

## Urutan kerja yang disarankan

1. Pilih dan unduh dokumen baru (publik), cek bahwa belum pernah di-ingest ke korpus uji sebelumnya.
2. Susun `near_miss` dan `answerable` per dokumen (langkah pelabelan manusia; bagian yang paling lama).
3. Perluas `benchmark.py` dan `gate_calibration.py` (bisa dikerjakan paralel dengan langkah 2).
4. Jalankan sekali pada konfigurasi sekarang sebagai garis dasar v2 di `dev`; laporkan kurva dan `test` apa adanya.
5. Baru setelah itu menimbang perubahan ambang atau teknik chunking.

## Batas yang tetap berlaku

- Set tetap buatan sendiri dan semua dokumennya publik; belum mewakili kontrak atau SOP internal organisasi.
- Pada n ≈ 60 negatif, selisih beberapa poin antar konfigurasi masih noise; baca selang, bukan titik.
- Hasil hanya berlaku untuk model, reranker, dan mesin yang dipakai saat mengukur.
