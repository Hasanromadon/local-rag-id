# Dokumentasi Pipeline Ingest Dokumen

Pipeline ini mengekstrak dokumen (PDF, gambar, teks) menjadi catatan terstruktur siap indeks untuk basis pengetahuan RAG.

## 1. Ringkasan Alur
1. Klien mengirim berkas via endpoint `/api/v1/rag/ingest/file`. Berkas disimpan sementara ke disk lokal dan dibuat job ARQ.
2. Worker mengeksekusi `app/workers/ingestion_worker.py:process_document_job` di latar belakang (`asyncio.to_thread`).
3. Pemrosesan konten memanggil `app/services/document_parser.py:DocumentParserService.parse_bytes`.
4. Berkas menghasilkan daftar `DocumentItem` per halaman dengan metadata lengkap, lalu diindeks ke koleksi vektor Qdrant.

## 2. Urutan Ekstraksi per Halaman PDF
Ekstraksi dilakukan oleh `app/services/table_extractor.py:PdfTableExtractor.extract` dengan urutan prioritas:
1. **Tabel Bergaris (`_ruled`)**: Diekstrak via `pdfplumber.find_tables()` jika halaman memiliki `lines` atau `rects`. Teks prosa di luar batas tabel tetap dipertahankan.
2. **Tabel Tanpa Garis (`_borderless`)**: Dipakai jika tabel bergaris tidak ditemukan dan halaman memiliki minimal 15 karakter teks (`len(page.chars) >= MIN_TEXT_CHARS`). Kata dipetakan posisinya via `app/services/layout_tables.py:layout_page`.
3. **OCR Halaman Scan (`_ocr`)**: Dipakai jika teks minim (< 15 karakter) dan `OCR_ENABLED` bernilai `True`, selama kuota `OCR_MAX_PAGES` masih tersedia. Halaman dirender via `app/services/ocr_engine.py:ocr_pdf_page`.
4. **Fallback Teks Biasa**: Jika tabel tidak terdeteksi atau ekstraksi tata letak gagal/menghasilkan `None`, pemrosesan kembali ke teks tata letak standar `pypdf` (`extract_text(extraction_mode="layout")`).

### 2a. Lembar ganda (dua halaman berdampingan)
Pracetak laporan sering berupa lembar lanskap (mis. A3) berisi dua halaman A4 berdampingan. Ekstraksi biasa mencampur baris halaman
kiri dan kanan (satu kalimat bisa disisipi paragraf halaman lain). `column_layout.spread_gutter` mendeteksi lembar ganda dari
geometri kata: rasio lebar/tinggi 1,25-1,65, lorong tengah kosong sepanjang lembar, dan isi di kedua sisi. Lembar yang lolos
dipecah di titik tengah: tiap separuh diproses sendiri (`PdfTableExtractor._spread`: tabel, kolom, teks), kiri lebih dulu, lalu
digabung menjadi satu catatan. Nomor halaman dan koordinat `bbox` tetap milik lembar PDF, sehingga sitasi tidak bergeser.
Slide (16:9), halaman potret, halaman dengan judul di tengah, dan halaman yang isinya melintasi tengah tidak dipecah.

### 2b. Header, footer, dan nomor halaman berulang
`app/services/page_furniture.py` membuang baris berulang di tepi halaman (3 baris atas dan bawah, termasuk ujung bagian prosa
pada halaman bertabel) setelah semua halaman diekstrak. Syaratnya konservatif: berulang pada sedikitnya 60% halaman dan minimal
4 halaman; angka yang berubah hanya dianggap nomor halaman bila mengikuti urutan halaman (judul seperti "Pasal 12" tidak ikut
terbuang); baris bertipe data tidak pernah dibuang. Halaman yang diubah ditandai `furniture_removed` pada metadata.

## 3. Format Catatan Tabel & Pengisian Sel Gabungan
- **Format**: Setiap baris tabel diubah menjadi catatan mandiri berformat `"Kolom: nilai; ..."` oleh `app/services/table_records.py:rows_to_records`. Format ini menjaga keterikatan angka dengan nama entitasnya agar tidak terpisah saat teks dipotong menjadi chunk.
- **Header Generik**: Jika header hanya berupa label bawaan ("Kolom 1", "Kolom 2"), baris diformat sebagai `"nilai1 | nilai2"`.
- **Sel Gabungan**: Sel bernilai `None` (tertutup sel gabungan vertikal dari atas) diisi otomatis dari nilai baris sebelumnya pada kolom yang sama via struktur `_Carry.last_row`. Sel kosong asli tetap dibiarkan kosong.

## 4. Jalur Gambar & Pemindaian (Scan)
Berkas gambar atau halaman scan PDF diproses dengan tahapan:
- **Pelurusan (`deskew`)**: `app/services/ocr_engine.py:deskew` menghitung sudut kemiringan lewat proyeksi varians profil baris OpenCV (`estimate_skew`). Gambar diputar jika sudut melebihi `OCR_MIN_DESKEW_DEGREES`.
- **Deteksi Garis Tabel**: `app/services/scan_rules.py:detect_rules` mendeteksi garis morfologi horizontal dan vertikal untuk membatasi kolom dan sel gabungan.
- **Pemulihan Spasi**: `app/services/ocr_engine.py:restore_spaces` menyisipkan spasi yang hilang akibat OCR (misal camelCase, tutup kurung, batas huruf-angka) dan memecah kapital beruntun berdasarkan leksikon dokumen resmi (`_CAPS_LEXICON`).
- **Penyeragaman Pemisah Angka**: `app/services/layout_tables.py:normalize_numeric_columns` menyeragamkan pemisah ribuan dan desimal pada kolom numerik ke format mayoritas kolom tanpa mengubah digit aslinya.

## 5. Metadata Halaman
Setiap halaman menghasilkan `DocumentItem` dengan metadata:
- `source`: Nama berkas yang telah disanitasi (`sanitize_filename`).
- `file_type`: Jenis berkas (`pdf`, `png`, `jpg`, dsb).
- `page` & `total_pages`: Nomor halaman dan total halaman dokumen.
- `contains_table`: Boolean penanda keberadaan tabel pada halaman.
- `table_count`: Jumlah tabel yang terdeteksi.
- `contains_scanned_image`: Penanda keberadaan citra visual/scan.
- `ocr`: Boolean penanda apakah halaman diproses melalui OCR.
- `ocr_confidence`: Rata-rata skor keyakinan OCR (0.0 - 1.0) atau `None`.
- `extraction_mode`: Mode ekstraksi (`table_records`, `borderless_table_records`, `ocr_table_records`, `ocr_text`, `layout_text`, `vision_ocr`, `table_markdown`, atau `plain_text`).

## 6. Pengaturan OCR (`app/core/config.py`)
| Nama Pengaturan | Nilai Bawaan | Fungsi |
| :--- | :--- | :--- |
| `OCR_ENABLED` | `True` | Mengaktifkan atau menonaktifkan seluruh fungsionalitas OCR. |
| `OCR_RENDER_SCALE` | `3.0` | Skala resolusi render halaman PDF ke raster sebelum diumpankan ke OCR. |
| `OCR_MAX_PAGES` | `30` | Kuota maksimal jumlah halaman yang diizinkan diproses OCR per dokumen PDF. |
| `OCR_MIN_WORD_CONFIDENCE` | `0.5` | Ambang batas keyakinan minimal; kata OCR di bawah batas ini dibuang. |
| `OCR_WARN_CONFIDENCE` | `0.85` | Batas keyakinan rata-rata yang memicu log peringatan verifikasi angka manual. |
| `OCR_MIN_DESKEW_DEGREES` | `0.2` | Sudut rotasi kemiringan minimal yang memerlukan proses pelurusan gambar. |

## 7. Batasan yang Diketahui (Berdasarkan Kode)
- Kuota halaman OCR dibatasi oleh `OCR_MAX_PAGES`; halaman scan yang melebihi batas akan dilewati (`skipped_ocr`).
- Gambar berdimensi sangat besar diperkecil sehingga sisi terpanjang maksimal 4000 piksel (`ocr_engine.py:MAX_IMAGE_SIDE`).
- Baris judul selebar tabel (satu sel gabungan di awal tabel) dilewati dari catatan (`table_records.py:rows_to_records`).
- Deteksi kolom tabel tanpa garis memberikan toleransi sel menyimpang hingga 3% baris (`tolerance = int(0.03 * n_rows)`).
- Jika keyakinan OCR rendah (< `OCR_WARN_CONFIDENCE`), sistem mencatat log peringatan bahwa angka perlu diverifikasi ke dokumen asli.

## 8. Menjalankan Pengujian Pipeline
Jalankan pengujian unit dan regresi pipeline dari root repo:
```bash
.venv/bin/pytest -q tests/test_layout_tables.py tests/test_ocr_pipeline.py tests/test_pdf_table_records.py tests/test_office_extractors.py tests/test_office_formats_ingest.py
```

## 9. Ekstraksi Format Dokumen Office (`app/services/office_extractors.py`)
Selain PDF dan berkas teks biasa, pipeline mendukung format dokumen perkantoran modern:
- **DOCX (`extract_docx`)**: Membaca elemen dokumen berurutan (`doc.element.body`). Paragraf, judul (`Heading N`), dan tabel diproses pada posisi aslinya. Sel gabungan horizontal disaring melalui pelacakan objek XML `_tc` untuk mencegah penggandaan label.
- **XLSX (`extract_xlsx`)**: Menghasilkan satu `ExtractedPart` per sheet (label `Sheet: <nama>`). Sel gabungan vertikal diisi otomatis ke bawah (*fill down*) via `_Carry.last_row`, format angka dibersihkan dari trailing `.0` berlebih (misal `1500000.0` $\rightarrow$ `1500000`), dan kalkulasi formula diekstrak dari nilai tersimpan (`data_only=True`). Sheet kosong dilewati.
- **PPTX (`extract_pptx`)**: Menghasilkan satu `ExtractedPart` per slide (label `Slide N`). Urutan ekstraksi mengikuti hierarki visual: Judul slide $\rightarrow$ Teks bentuk (diurutkan geometris dari atas ke bawah, kiri ke kanan) $\rightarrow$ Tabel $\rightarrow$ Catatan pembicara (`notes_slide`) diawali baris `Catatan:`. Slide kosong dilewati.
- **HTML (`extract_html`)**: Menggunakan `html.parser` standar. Menghapus total tag `<script>`, `<style>`, `<noscript>`, dan komentar. Tag `<title>` dijadikan baris pertama, butir `<li>` diawali `"- "`, entitas dinormalisasi (`&amp;` $\rightarrow$ `&`, `&nbsp;` $\rightarrow$ spasi), dan tabel dikonversi menjadi catatan mandiri via `rows_to_records`. Encoding dideteksi otomatis dari `<meta charset>` dengan fallback UTF-8 dan Latin-1.
- **Keamanan Berkas Berbasis Zip**: DOCX, XLSX, dan PPTX divalidasi sebelum diparsing terhadap ancaman *zip bomb*: dibatasi maksimal `MAX_ZIP_ENTRIES` (2.000 entri) dan `MAX_UNCOMPRESSED_BYTES` (100 MB). Ekstensi berisiko makro (`.docm`, `.xlsm`, `.pptm`, `.doc`) ditolak otomatis dengan status HTTP 400.

## 10. Desain Baseline Multi-Tenant (*Tenant-Agnostic*)
Sistem RAG ini dirancang sepenuhnya **tanpa lock pada tenant tertentu** (*tenant-agnostic baseline*):
- **Stateless & Pure Extraction**: Engine ekstraksi dokumen dan konversi tabel tidak terikat pada aturan bisnis tenant, nama entitas, atau skema kaku. Seluruh sampel uji coba saat ini (regulasi UMK, kebijakan HR, kepmen) berperan murni sebagai *mock benchmark* untuk memvalidasi akurasi tabel dan guardrail.
- **Payload-Based Multi-Tenancy (Rekomendasi Qdrant)**:
  - Setiap berkas yang diunggah dapat menyertakan `tenant_id` pada payload `metadata`.
  - Saat retrieval, `app/services/rag/retriever.py` dapat membatasi ruang pencarian vektor melalui filter isolasi Qdrant:
    ```python
    Filter(must=[FieldCondition(key="metadata.tenant_id", match=MatchValue(value=tenant_id))])
    ```
- **Koleksi Fleksibel**: Pengaturan `app/core/config.py:resolved_collection_name` memungkinkan pemisahan fisik per-tenant (`enterprise_knowledge_{tenant_id}`) jika organisasi membutuhkan isolasi database tingkat tinggi.

## 11. Enrichment Kontekstual (Anthropic SOTA Contextual Retrieval)
Untuk dokumen naratif naskah regulasi/SOP panjang, sistem dilengkapi generator prefiks situasional:
- **Komponen**: `app/services/rag/contextual_generator.py:ContextualPrefixGenerator` dan `app/services/rag/ingestion_engine.py`.
- **Mekanisme Selektif**:
  - Teks narasi panjang mendapatkan prefiks 1-2 kalimat (<= 60 token) yang merangkum posisi klausul dalam naskah induk.
  - Chunk data tabel (`contains_table=True`), record tabular (`extraction_mode="*_records"`), sintaks markdown table, serta ringkasan makro dokumen secara otomatis **dilewati (bypass)** agar presisi data numerik tidak terkontaminasi halusinasi ringkasan.
- **Konfigurasi (`app/core/config.py`)**:
  - `CONTEXTUAL_PREFIX_ENABLED` (default: `False`): Flag aktivasi contextualizer.
  - `CONTEXTUAL_SLM_MODEL` (default: `"qwen2.5:0.5b"`): SLM ultra-ringan lokal (~300ms) untuk pemrosesan prefiks berlatensi rendah.
  - `CONTEXTUAL_MAX_PREFIX_TOKENS` (default: `60`).
  - `CONTEXTUAL_TIMEOUT_SECONDS` (default: `15.0`): Batas timeout dengan fallback otomatis ke header statis standar tanpa menggagalkan proses ingestion.

