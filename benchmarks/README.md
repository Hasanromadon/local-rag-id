# Benchmark RAG

Pengukuran yang bisa diulang untuk setiap perubahan pada retrieval, ekstraksi, skor, atau model.
Dokumen uji **tidak ikut repo** (hak redistribusi); golden hanya berisi pertanyaan dan potongan bukti pendek.

## Menjalankan

```bash
.venv/bin/python scripts/benchmark.py --golden benchmarks/golden/fresh_legal_tax.json --docs /folder/dokumen --repeats 3 --show-failures
```

`--docs` adalah folder berisi berkas dengan **nama persis** seperti daftar `docs` di golden (symlink boleh).
Skrip meng-ingest ke koleksi sementara bernama unik lalu menghapusnya; koleksi live dan cache semantik tidak disentuh.
Butuh Qdrant, Redis, dan Ollama hidup seperti suite tes.

`--concurrency N` mengajukan N pertanyaan bersamaan dan mencetak throughput (pertanyaan/detik); angkanya hanya berlaku untuk mesin yang menjalankannya.

Bandingkan dengan hasil sebelumnya (disimpan otomatis di `benchmarks/results/`, tidak ikut git):

```bash
... --baseline benchmarks/results/fresh_legal_tax-20261127-101500.json --fail-on-regression
```

## Set golden

| Berkas | Isi | Catatan |
|---|---|---|
| `old_tuned_gov_edu.json` | UMK, tata tertib, PERKA, perda, laba rugi (5 berkas) | Pipeline pernah disetel terhadap set ini: untuk regresi, bukan generalisasi |
| `heldout_gov_en.json` | LAKIN, LKPP, IPCC, Stanford, survei LLM (5 PDF besar) | Sudah dilihat berkali-kali selama perbaikan |
| `fresh_legal_tax.json` | KUHP Buku Kesatu (`01_KUHP.pdf`), deck PMK 168/2023 (`02_PMK168_PPh21_TER.pdf`), SDSN 2023 (`03_SDSN_2023.pdf`) | Dokumen hukum/pajak berbahasa Indonesia |
| `fresh_sop_pdp.json` | PermenPAN 35/2012 (SOP), panduan kesiapan UU PDP, artikel hukum PDP (`01_PermenPAN_35_2012_SOP.pdf`, `02_Panduan_Kesiapan_UU_PDP.pdf`, `03_Artikel_Kepastian_Hukum_PDP.pdf`) | Draf otomatis disaring tanpa pemeriksaan manusia; 24 pertanyaan + 4 di luar cakupan. Baru diukur sekali (4B: jawaban 22/24 setelah dua kunci dilonggarkan) |

Set mana pun yang sudah dipakai untuk memandu perbaikan tidak lagi mengukur generalisasi. Tambahkan set baru dengan dokumen
yang belum pernah dilihat sebelum menyimpulkan bahwa suatu perubahan "lebih baik".

## Format golden

```json
{"name": "...", "docs": ["a.pdf"], "questions": [
  {"q": "Berapa tarif PPN?", "any": ["11%"], "doc": "SDSN"},
  {"q": "Siapa presiden pertama Amerika Serikat?", "ood": true}
]}
```

- `any`: jawaban benar bila salah satu butir ada di jawaban (jawaban) / di sumber yang dikembalikan (retrieval).
- Butir murni angka dicocokkan sebagai angka tanpa memedulikan gaya pemisah (`1,09` = `1.09`, `10.000,00` = `10.000`,
  `14,00%` = `14%`) dan tidak sebagai substring (`10.000` tidak cocok dengan `110.000`). Butir lain: substring tanpa
  memedulikan huruf besar/kecil dan spasi.
- `ood: true`: pertanyaan di luar cakupan; benar bila ditolak.
- `kind` (opsional): `answerable`, `near_miss` (topik ada di dokumen tetapi faktanya tidak; benar bila ditolak, isi `why_absent`),
  atau `far_ood`. `ood: true` tanpa `kind` dibaca sebagai `far_ood`. `page` (opsional) = halaman bukti.
- Laporan `scripts/benchmark.py` kini memuat hasil per `kind` dengan selang Wilson 95%, jawaban salah dari yang dijawab, dan
  pertanyaan berjawaban yang ditolak. Dua yang terakhir hanya ada bila hasil mencatat penolakan (run baru).
- Laporan juga memuat pemisahan skor (AUROC) antara jawaban benar dan salah di antara yang dilepas, dengan selang bootstrap dan porsi jawaban salah
  yang skornya di atas median jawaban benar. AUROC dekat 0,5 berarti skor tidak bisa menyaring kesalahan: perlu sinyal kedua, bukan ambang lain.
- Laporan juga memuat sitasi sebagai antrean tinjauan (`citations`), hanya untuk butir `answerable` yang punya `page` dan dijawab benar:
  berapa kali rujukan yang ditampilkan memuat halaman bukti, berapa di peringkat 1, dan daftar butir yang ditandai (halaman bukti tidak ada
  di rujukan, atau halaman ada tetapi teks potongan tidak memuat kunci). Rujukan dibuat sistem dari potongan peringkat atas, bukan klaim
  model, dan tumpang-tindih leksikal adalah batas bawah (parafrase dan tabel ikut tertandai): baca antreannya, jangan menyebut tanda itu "salah".
- `scripts/calibrate_gate.py --max-wrong 0.05` memilih ambang di dalam batas jawaban salah dari yang dilepas gerbang, bukan dari rata-rata.
- Tulis butir dari **teks mentah dokumen**, sebelum melihat keluaran pipeline.

## Membaca hasil

- **Penilai otomatis tidak sempurna.** Parafrase yang benar bisa dinilai salah, dan jawaban yang menyebut angka benar dengan
  alasan salah bisa dinilai benar. Baca jawaban pada `--show-failures` sebelum menyimpulkan.
- **`--repeats` hanya mendeteksi nondeterminisme.** Pada suhu generasi 0 dan konteks yang sama, ulangan menghasilkan jawaban
  identik (terukur: 0 pertanyaan tidak stabil dari 23 dalam 2 run). Model kecil justru membalik jawaban ketika konteks atau
  prompt berubah sedikit (urutan potongan, satu kalimat tambahan), jadi selisih 1-2 jawaban antar **versi kode** tetap bisa noise
  walau ulangan stabil. `--answer-tolerance` (bawaan 1) mengatur batas regresi; baca jawaban pada `--show-failures`.
- Latensi diukur pada mesin yang menjalankan benchmark; bandingkan hanya pada mesin yang sama.

## Menyusun draf set baru

`scripts/generate_golden.py` membuat draf pertanyaan dari dokumen dengan LLM yang dikonfigurasi (model lokal atau API):

```bash
.venv/bin/python scripts/generate_golden.py --docs /folder/dokumen --per-doc 12 --out benchmarks/golden/draft_baru.json
```

Kunci jawaban (`any`) adalah nilai pendek (1-6 kata: angka, nama, tanggal) karena penilai mencarinya di dalam jawaban LLM; kutipan asli ada
di `evidence_quote`. Divalidasi mesin: kutipan persis 3-12 kata yang muncul tepat sekali di dokumen, kunci ada di kutipan, pertanyaan tidak
membocorkan kutipan atau kunci dan tidak merujuk "teks ini"; judul huruf besar, daftar terpotong (berakhir ':'), dan kutipan yang hanya
mengulang pertanyaan ditolak. Yang tersisa untuk manusia hanya mutu pertanyaan (jelas, tidak ambigu, benar-benar layak ditanyakan).
Setiap butir bertanda `"needs_review": true`; periksa, hapus yang buruk, lalu hapus tandanya. Set yang dibuat dari dokumen yang
belum pernah dilihat pipeline adalah satu-satunya yang mengukur generalisasi.

## Mengukur parsing PDF (tanpa LLM)

`scripts/parse_bench.py` mengukur kualitas ekstraksi teks saja: deterministik, selesai dalam hitungan detik, dan tidak butuh Qdrant atau
Ollama. Kasusnya disusun dari halaman PDF nyata sehingga jawaban yang benar diketahui pasti (`benchmarks/parsing/spec.json`):

```bash
.venv/bin/python scripts/parse_bench.py --docs /folder/pdf --baseline benchmarks/results/parse_baseline.json
```

- `two_up`: dua halaman diletakkan berdampingan pada satu lembar lanskap; kesetiaan urutan baca terhadap teks kedua halaman dibaca
  terpisah (1,00 = sama). Bila skor di bawah 0,97 dan salah satu halaman referensi jatuh ke jalur teks biasa, status "tak tentu".
- `stamped`: header dan footer berulang ditambahkan pada tiap halaman; stempel harus hilang dan isi asli tidak boleh berkurang.
- `controls`: halaman apa adanya, dibandingkan dengan baseline untuk menangkap regresi (halaman biasa yang salah dipecah atau
  kehilangan teks).

Dokumen uji (dua makalah arXiv 2410.09871 dan 2412.07626, serta Berita Negara 649/2012 dari peraturan.go.id) tidak ikut repositori.
