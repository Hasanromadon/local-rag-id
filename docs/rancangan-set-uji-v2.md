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

## Dokumen terpilih (diperiksa seperlunya: halaman, lapisan teks, jumlah tabel; isinya belum dibaca)

Semua publik dan belum pernah masuk set golden mana pun. Berkas ada di folder uji lokal, tidak ikut repo.

| Berkas | Jenis | Hal. | Sumber | Catatan |
|---|---|---|---|---|
| `uu8-1999.pdf` | Undang-undang (konsumen) | 54 | peraturan.go.id/files/uu8-1999.pdf | Lapisan teks ada, satu gambar per halaman (hasil pindai berteks) |
| `kp53-1990.pdf` | Keppres (pasar modal) | 9 | peraturan.go.id/files/kp53-1990.pdf | Dokumen lama, teks dari OCR pihak ketiga |
| `bn553-2017.pdf` | Permen, pedoman SOP (Kemendesa) | 32 | peraturan.go.id/files/bn553-2017.pdf | Peraturan tentang cara menyusun SOP |
| `bn948-2017.pdf` | Permen, peta proses bisnis dan SOP (Kemenhub) | 60 | peraturan.go.id/files/bn948-2017.pdf | Panjang, memuat lampiran |
| `kkp_sop006_2024.pdf` | SOP nyata (KKP) | 2 | jdih.kkp.go.id/uploads/posts/2024sop006.pdf | Tabel langkah SOP, lanskap |
| `jogja_calk_2023.pdf` | Catatan atas laporan keuangan pemda | 33 | adminkeu.jogjakota.go.id (calk-2023-14042) | Banyak tabel angka (14 tabel pada 12 halaman pertama) |
| `jnteti_emosi_2024.pdf` | Makalah jurnal (JNTETI) | 10 | journal.ugm.ac.id/v3/JNTETI/article/download/14440/5201 | Kandidat dua kolom, 6 tabel |
| `sakti_2020.pdf` | Makalah jurnal (SAKTI) | 9 | e-journals.unmul.ac.id jsakti article 2681 | Kandidat dua kolom, 1 tabel |
| `jateng_dispora_calk_2024.pdf` | CALK dinas, hasil pindai | 100 | dispora.jatengprov.go.id (CALK DISPORAPAR JATENG 2024) | **Tanpa lapisan teks** (0 karakter): jalur OCR; 11,9 MB, pakai sebagian halaman |
| `esdm_ringkasan_lk_2023.pdf` | Ringkasan laporan keuangan (Kementerian ESDM, audited 2023) | 2 | esdm.go.id/assets/media/content/content-ringkasan-laporan-keuangan-2023-audited.pdf | Teks bersih, angka dalam narasi; pendek |
| `kementan_lk_ba018_2023.pdf` | Laporan keuangan lengkap (Kementan, audited 2023) | 163 | ppid.pertanian.go.id/doc/1/LK BA 018 TAHUN 2023 AUDITED PUBLIK.pdf | **Campuran**: halaman laporan (LRA, neraca) berteks OCR yang rusak ("KEMENTERIAI\ PERTANIAN"), 6 halaman tanpa teks, CALK (sekitar halaman 25 ke atas) bersih. Kasus sulit, bukan tabel bersih |
| `um_lk_2023.pdf` | Laporan keuangan PTN (Universitas Negeri Malang, audited 2023), format posisi keuangan | 40 | unduhan manual dari um.ac.id (LAPORAN-KEUANGAN-UNIVERSITAS-NEGERI-MALANG-TA-2023-AUDITED.pdf) | Teks bersih (3 halaman tanpa teks); tabel CALK borderless dengan angka terbaca (mis. hal. 37), tanpa tabel bergaris. Ini yang memenuhi kebutuhan laporan keuangan berteks |
| `untirta_blu_lk_2023.pdf` | Laporan keuangan BLU (Untirta, audited 2023), format SAP | 30 | unduhan manual dari ft.untirta.ac.id (Laporan-Keuangan-Untirta-Audited-2023.pdf) | 5 halaman tanpa teks; tidak ada halaman neraca dengan angka terbaca lewat ekstraksi teks (kemungkinan halaman statemen berupa gambar): kasus OCR, belum dipastikan |

Tertutup oleh unduhan manual (UM). Sebelum itu belum ada laporan keuangan **berlapisan teks bersih** dengan tabel yang terbaca. BI,
Kemenkeu (DJPK), OJK dan BSI tidak bisa diunduh dari jaringan ini (koneksi terputus/waktu habis); CALK Berau 99 MB terlalu besar;
situs Kemensos, Untirta dan Universitas Negeri Malang menjawab 403 (diblokir untuk unduhan otomatis; tidak dicoba dilewati) dan
Unimed 404. Kementan paling dekat tetapi halaman statemennya berteks rusak. Bila perlu laporan yang bersih, unduh manual dari
browser dan taruh di folder uji. `kp38-1990` (2 halaman) dibuang karena terlalu pendek.

Pemeriksaan yang masih harus dilakukan manusia sebelum melabel: baca tiap berkas (apakah isinya memang memuat jenis fakta yang
diharapkan), dan pastikan lisensi/penggunaannya wajar untuk dokumen peraturan dan laporan publik.

## Status draf

- `benchmarks/golden/draft_v2.json`: 63 butir (40 answerable, 23 near_miss) hasil saringan tinjauan model; reviewed=false. Mentah (70 + 29) disimpan di luar repo.
- Ditambah 24 butir `far_ood` (tak ada kata kuncinya di 12 dokumen) dan 5 butir OCR (CALK Jateng hal. 8 dan 11; nilai dicocokkan dengan gambar halaman diperbesar oleh model, bukan manusia). Total draf: 92 (45 answerable, 23 near_miss, 24 far_ood).
- Butir OCR versi pertama (7 butir) gagal 0/7 pada retrieval. Penyelidikan: potongan berisi kunci ada di indeks, tetapi halaman neraca lanjutan tidak memuat nama dinas, sedangkan pertanyaan menyebutnya sehingga retrieval ditarik ke halaman yang mengulang nama (3, 12, 15, 38); tanpa nama pun, label generik ("jumlah aset lancar") dimenangkan neraca dokumen lain. Butir ditulis ulang dengan label baris yang unik di Jateng (dicek pada teks 11 dokumen lain) dan tanpa nama dinas. Baris Gedung dan Bangunan dibuang karena nilai pada pindaian bergeser ±10 piksel dari labelnya dan tidak jelas milik baris mana. Hasil versi baru: 2 dari 5 (n kecil, selang 0,12-0,77); satu jawaban salah mengambil angka narasi hal. 81 dan satu ditolak. Ini bukan bukti OCR gagal: butir ini menguji OCR dan retrieval tabel lanjutan sekaligus.
- Hasil generator pada halaman pindai itu: 8 butir lolos validasi mesin, tetapi pada pemeriksaan hanya sekitar 1 yang layak (kunci salah kolom, rujukan 'kolom 5', bukti `[Aktif]`). Jadi butir OCR ditulis dari nilai yang diverifikasi pada gambar, bukan dari generator.
- Temuan pipeline: teks hasil parser halaman pindai bertabel bergaris berisi `[Aktif]` (dari `sop_swimlane_detector`) dan kata menyatu; belum diperbaiki.
- Belum ada: butir dua kolom yang memadai (hanya 5).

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
5. **Pemisahan skor antara jawaban benar dan salah** (bukan hitungan jawaban salah berskor tinggi): AUROC skor kepercayaan untuk
   membedakan benar dari salah (termasuk jawaban atas `near_miss`), ditambah tumpang-tindih pita skornya. Bila jawaban salah berskor tinggi
   berada di pita yang sama dengan jawaban benar berskor tinggi, tidak ada ambang pada skor itu yang bisa menyaringnya; perbaikannya
   sinyal kedua, bukan ambang yang lebih rendah. Sudah ada di laporan benchmark (`separation`): AUROC, selang bootstrap bersemai tetap, dan porsi jawaban salah yang skornya di atas median
   skor jawaban benar. Pada pemisahan sempurna selang bootstrap menyempit ke (1,1) dan ditandai `ci_degenerate`; baca n-nya. Dihitung hanya
   di antara jawaban yang dilepas (tidak ditolak) dan hanya untuk run yang mencatat penolakan dan skor.
6. **Sitasi** sebagai antrean tinjauan, bukan pernyataan: untuk jawaban benar, tandai bila halaman yang dikutip bukan `page` atau
   teksnya tidak memuat butir `any`. Tumpang-tindih leksikal adalah batas bawah dan akan menandai parafrase, jadi hasilnya dibaca manusia
   pada subset yang ditandai; yang dilaporkan adalah jumlah yang ditandai dan jumlah yang terbukti salah setelah dibaca, bukan "gagal".
   Sudah ada di laporan benchmark (`citations`). Catatan dari kode: daftar "Rujukan" dibuat sistem dari semua potongan peringkat atas
   (`build_source_references`), bukan dari yang dipakai model, sehingga metrik ini mengukur apakah pengguna diberi halaman bukti, bukan
   ketepatan kutipan model. Yang belum ada: pembacaan manusia atas antrean dan hitungan "terbukti salah".
7. **Ketelitian pada n kecil**: setiap laju salah-jawab dilaporkan bersama selangnya. Contoh (Wilson): 3 salah dari 30 jawaban = 10%,
   selang 3,5-25,6% (asimetris, bukan ±11); 6 dari 60 = 10%, selang 4,7-20,1%. Laju yang paling penting juga yang paling butuh baris.

## Perubahan kode

Sudah dikerjakan: `kind`/`page` pada golden, selang Wilson, metrik per jenis, jawaban salah dari yang dijawab, salah-tolak, dan batas
salah-jawab pada kalibrasi (`--max-wrong`), sitasi sebagai antrean tinjauan (`citations`). Belum: pemisahan dev/test, `generate_golden.py`.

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
