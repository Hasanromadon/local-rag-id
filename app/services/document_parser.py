import io
import os
import re
import logging
from typing import List, Tuple, Optional, Dict, Any
from fastapi import UploadFile, HTTPException
from pypdf import PdfReader

from app.schemas.rag import DocumentItem
from app.core.config import settings
from app.services.page_furniture import strip_page_furniture
from app.services.table_extractor import PdfTableExtractor
from app.services.table_markdown import TableExtractor
from app.services.vision_parser import MultiModalVisionParser
from app.services.extractors import parse_office_document

logger = logging.getLogger(__name__)

# Batas ingest


def max_file_size_bytes() -> int:
    """Batas ukuran berkas (byte) dari pengaturan MAX_UPLOAD_MB; dibaca saat dipakai agar perubahan pengaturan berlaku."""
    return settings.MAX_UPLOAD_MB * 1024 * 1024


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}
OFFICE_EXTENSIONS = {".docx", ".xlsx", ".pptx", ".html", ".htm"}
TABULAR_EXTENSIONS = {".csv"}
ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md", ".markdown"} | IMAGE_EXTENSIONS | OFFICE_EXTENSIONS | TABULAR_EXTENSIONS


class DocumentParserService:
    """Parser dokumen: analisis tata letak, konversi tabel ke Markdown, dan OCR."""

    @staticmethod
    def sanitize_filename(filename: str) -> str:
        """Pembersihan nama file untuk mencegah path traversal atau karakter ilegal."""
        clean = os.path.basename(filename)
        sanitized = re.sub(r'[^a-zA-Z0-9_.-]', '_', clean)
        return sanitized or "document.txt"

    @staticmethod
    def _hybrid_coverage(content: bytes, total_pages: int) -> List[float]:
        """Porsi halaman yang ditutup gambar per halaman; nol semua bila fitur mati atau pembacaan gagal."""
        zeros = [0.0] * total_pages
        if not (settings.OCR_ENABLED and settings.OCR_HYBRID_ENABLED):
            return zeros
        try:
            from app.services.ocr_engine import page_image_coverage

            coverage = page_image_coverage(content)
            return coverage if len(coverage) == total_pages else zeros
        except Exception as exc:
            logger.debug(f"Deteksi halaman hibrida dilewati: {exc}")
            return zeros

    @staticmethod
    def _ocr_page_text(content: bytes, page_index: int) -> Optional[str]:
        """Teks OCR satu halaman. "" = OCR berhasil tetapi tidak ada teks (foto); None = OCR gagal/tidak dapat dipakai."""
        try:
            from app.services.ocr_engine import ocr_pdf_page, words_to_text

            words, _ = ocr_pdf_page(content, page_index)
            return words_to_text(words).strip()
        except Exception as exc:
            logger.debug(f"OCR halaman {page_index + 1} gagal: {exc}")
            return None

    @staticmethod
    def _token_similarity(a: str, b: str) -> float:
        ta, tb = set(re.findall(r"[a-z0-9]{3,}", a.lower())), set(re.findall(r"[a-z0-9]{3,}", b.lower()))
        return len(ta & tb) / len(ta | tb) if (ta | tb) else 1.0

    @classmethod
    def _hybrid_ocr_text(cls, content: bytes, page_index: int, text_layer: str) -> str:
        """Teks OCR sendiri untuk halaman hibrida; kosong bila gagal atau hampir identik dengan lapisan teks."""
        try:
            from app.services.ocr_engine import ocr_pdf_page, words_to_text

            words, _ = ocr_pdf_page(content, page_index)
            ocr_text = words_to_text(words).strip()
        except Exception as exc:
            logger.debug(f"OCR hibrida gagal pada halaman {page_index + 1}: {exc}")
            return ""
        if not ocr_text or cls._token_similarity(text_layer, ocr_text) >= settings.OCR_HYBRID_MAX_SIMILARITY:
            return ""
        return ocr_text

    @staticmethod
    def _looks_binary(content: bytes) -> bool:
        """True bila isi tampak biner: ada byte nol, atau >5% karakter kontrol non-teks pada sampel awal.

        Ekstensi dan header klien tidak dipercaya (OWASP); teks polos tidak punya magic number, jadi dicek dari isinya.
        """
        sample = content[:8192]
        if b"\x00" in sample:
            return True
        control = sum(1 for b in sample if b < 32 and b not in (9, 10, 13, 12))
        return bool(sample) and control / len(sample) > 0.05

    @staticmethod
    def _strip_page_furniture(documents: List[DocumentItem]) -> None:
        """Buang header, footer, dan nomor halaman berulang dari isi halaman PDF (lihat page_furniture)."""
        cleaned, removed = strip_page_furniture(
            [d.content for d in documents], [int((d.metadata or {}).get("page") or i + 1) for i, d in enumerate(documents)]
        )
        if not removed:
            return
        for doc, text in zip(documents, cleaned):
            if text != doc.content:
                doc.content = text
                doc.metadata["furniture_removed"] = True

    @classmethod
    def parse_bytes(cls, content_bytes: bytes, filename: str) -> Tuple[List[DocumentItem], str]:
        """Ekstraksi teks dari biner data file (PDF, TXT, MD) dengan deteksi tabel & gambar scan."""
        safe_filename = cls.sanitize_filename(filename)
        ext = os.path.splitext(safe_filename)[1].lower()

        if ext not in ALLOWED_EXTENSIONS:
            allowed_str = ", ".join(sorted(ALLOWED_EXTENSIONS))
            raise HTTPException(
                status_code=400,
                detail=f"Format file '{ext}' tidak didukung. Format yang diperbolehkan: {allowed_str}"
            )

        if len(content_bytes) > max_file_size_bytes():
            mb_size = round(len(content_bytes) / (1024 * 1024), 2)
            raise HTTPException(
                status_code=413,
                detail=f"Ukuran file ({mb_size} MB) melebihi batas maksimal {settings.MAX_UPLOAD_MB} MB."
            )

        if len(content_bytes) == 0:
            raise HTTPException(status_code=400, detail="File kosong (0 bytes).")

        documents: List[DocumentItem] = []

        if ext == ".pdf":
            try:
                reader = PdfReader(io.BytesIO(content_bytes))
                total_pages = len(reader.pages)
                if total_pages == 0:
                    raise HTTPException(status_code=400, detail="Dokumen PDF tidak memiliki halaman.")

                table_pages = PdfTableExtractor.extract(content_bytes) or {}
                hybrid_coverage = cls._hybrid_coverage(content_bytes, total_pages)
                hybrid_ocr_pages = 0

                for idx, page in enumerate(reader.pages):
                    page_num = idx + 1

                    # 1. Layout-Aware Text Extraction
                    try:
                        raw_page_text = page.extract_text(extraction_mode="layout") or ""
                    except Exception:
                        try:
                            raw_page_text = page.extract_text() or ""
                        except Exception:
                            raw_page_text = ""

                    # Glyph simbol privat (U+F020-F040, mis. kurung bersubskrip) -> karakter ASCII yang sepadan.
                    raw_page_text = re.sub(r"[\uf020-\uf040]", lambda m: chr(ord(m.group()) - 0xF000), raw_page_text)
                    clean_text = raw_page_text.strip()

                    # 2. Teks halaman apa adanya; tabel ditangani PdfTableExtractor (bergaris, tanpa garis, OCR)
                    formatted_text, contains_table, table_count = clean_text, False, 0

                    # 2b. Tabel bergaris: setiap baris menjadi catatan mandiri (angka tetap melekat pada namanya)
                    structured = table_pages.get(page_num)
                    if structured is not None:
                        formatted_text = structured.text
                        contains_table = structured.table_count > 0
                        table_count = structured.table_count

                    # 3. Multi-Modal Vision Fallback untuk Halaman Scan / Gambar
                    images_info = MultiModalVisionParser.extract_image_metadata(page)
                    is_scanned_page = False
                    ocr_text_used = False

                    # Jika teks minim (< 15 karakter) tapi memiliki gambar fisik scan
                    skip_page = False
                    if structured is None and len(clean_text) < 15 and images_info:
                        is_scanned_page = True
                        ocr_budget_left = settings.OCR_ENABLED and hybrid_ocr_pages < settings.OCR_MAX_PAGES
                        page_ocr = None
                        if ocr_budget_left:
                            hybrid_ocr_pages += 1
                            page_ocr = cls._ocr_page_text(content_bytes, idx)
                        if page_ocr:  # OCR menemukan teks: pakai teks nyata, bukan penanda
                            formatted_text = f"{clean_text}\n\n{page_ocr}".strip() if clean_text else page_ocr
                            ocr_text_used = True
                        elif page_ocr == "":  # OCR sukses tetapi halaman tanpa teks (foto/ilustrasi): tidak ada yang diindeks
                            skip_page = True
                        if not skip_page and not ocr_text_used:
                            # OCR mati / melebihi anggaran / gagal: kita tidak tahu isi halaman, pertahankan penanda gambar
                            try:
                                first_img = page.images[0]
                                scanned_desc = MultiModalVisionParser.transcribe_scanned_image(
                                    image_bytes=first_img.data,
                                    image_name=getattr(first_img, "name", f"scan_page_{page_num}.png"),
                                    page_idx=page_num
                                )
                                formatted_text = f"{clean_text}\n\n{scanned_desc}".strip() if clean_text else scanned_desc
                            except Exception as e:
                                logger.debug(f"Gagal mengekstrak binary gambar scan: {e}")

                    # 4. Halaman hibrida: gambar memenuhi halaman + lapisan teks bawaan (OCR pemindai) -> OCR sendiri, simpan keduanya
                    hybrid_added = False
                    if (
                        structured is None and not is_scanned_page and len(clean_text) >= 15
                        and hybrid_coverage[idx] >= settings.OCR_HYBRID_MIN_COVERAGE
                        and hybrid_ocr_pages < settings.OCR_MAX_PAGES
                    ):
                        hybrid_ocr_pages += 1
                        extra = cls._hybrid_ocr_text(content_bytes, idx, clean_text)
                        if extra:
                            formatted_text = f"{clean_text}\n\n{extra}"
                            hybrid_added = True

                    # Validasi panjang konten akhir
                    if skip_page:
                        logger.info(f"Halaman {page_num} '{safe_filename}' hanya berisi gambar tanpa teks; tidak diindeks.")
                    elif len(formatted_text.strip()) >= 5:
                        extraction_mode = (
                            structured.mode if structured is not None
                            else ("ocr_text" if ocr_text_used else "vision_ocr" if is_scanned_page else ("layout_text+ocr" if hybrid_added else "layout_text"))
                        )
                        documents.append(DocumentItem(
                            content=formatted_text,
                            metadata={
                                "source": safe_filename,
                                "file_type": "pdf",
                                "page": page_num,
                                "total_pages": total_pages,
                                "contains_table": contains_table,
                                "table_count": table_count,
                                "bbox": (structured.bboxes[0] if (structured and structured.bboxes) else None),
                                "bboxes": (structured.bboxes if (structured and structured.bboxes) else []),
                                "contains_scanned_image": is_scanned_page or bool(structured and structured.ocr),
                                "ocr": bool(structured and structured.ocr) or ocr_text_used,
                                "ocr_confidence": structured.ocr_confidence if structured else None,
                                "image_count": len(images_info),
                                "extraction_mode": extraction_mode,
                                "hybrid_ocr": hybrid_added,
                            }
                        ))

                cls._strip_page_furniture(documents)

                if not documents:
                    raise HTTPException(
                        status_code=400,
                        detail="Tidak ada konten teks yang dapat diekstrak dari dokumen PDF ini."
                    )
            except HTTPException:
                raise
            except Exception as e:
                raise HTTPException(
                    status_code=400,
                    detail=f"Gagal mengekstrak teks dari PDF: {str(e)}"
                )

        elif ext in IMAGE_EXTENSIONS:
            documents.append(cls._parse_image(content_bytes, safe_filename, ext))

        elif ext in OFFICE_EXTENSIONS or ext in TABULAR_EXTENSIONS:
            documents.extend(parse_office_document(content_bytes, safe_filename, ext))

        elif ext in {".txt", ".md", ".markdown"}:
            if cls._looks_binary(content_bytes):
                raise HTTPException(
                    status_code=400,
                    detail=f"File '{safe_filename}' bukan teks (terdeteksi data biner); periksa ekstensi atau format filenya.",
                )
            try:
                text = content_bytes.decode("utf-8")
            except UnicodeDecodeError:
                text = content_bytes.decode("latin-1", errors="ignore")

            clean_text = text.strip()
            # Jalankan table detector juga untuk dokumen teks/markdown
            formatted_text, contains_table, table_count = TableExtractor.detect_and_format_tables(clean_text)

            if len(formatted_text) >= 5:
                documents.append(DocumentItem(
                    content=formatted_text,
                    metadata={
                        "source": safe_filename,
                        "file_type": ext.lstrip("."),
                        "file_size_bytes": len(content_bytes),
                        "contains_table": contains_table,
                        "table_count": table_count,
                        "extraction_mode": "table_markdown" if contains_table else "plain_text"
                    }
                ))
            else:
                raise HTTPException(
                    status_code=400,
                    detail="Isi file terlalu pendek (minimal 5 karakter)."
                )

        if not documents:
            raise HTTPException(
                status_code=400,
                detail="Tidak ada konten teks yang dapat diekstrak dari dokumen ini."
            )

        return documents, safe_filename

    @staticmethod
    def _parse_image(content_bytes: bytes, safe_filename: str, ext: str) -> DocumentItem:
        """Foto/scan tunggal: OCR lalu tata letak yang sama dengan halaman PDF."""
        from app.services.layout_tables import layout_page

        if not settings.OCR_ENABLED:
            raise HTTPException(status_code=400, detail="OCR dinonaktifkan; file gambar tidak dapat diproses.")
        try:
            from app.services.ocr_engine import ocr_image_bytes

            words, rules = ocr_image_bytes(content_bytes)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Gagal membaca gambar dengan OCR: {e}")
        layout = layout_page(words, rules=rules, normalize_numbers=True)
        if len(layout.text.strip()) < 5:
            raise HTTPException(status_code=400, detail="Tidak ada teks yang dapat dibaca dari gambar ini.")
        if layout.mean_confidence is not None and layout.mean_confidence < settings.OCR_WARN_CONFIDENCE:
            logger.warning(
                f"OCR {safe_filename}: keyakinan rata-rata rendah ({layout.mean_confidence:.2f}); "
                "angka perlu diverifikasi ke dokumen asli."
            )
        return DocumentItem(
            content=layout.text,
            metadata={
                "source": safe_filename,
                "file_type": ext.lstrip("."),
                "page": 1,
                "total_pages": 1,
                "contains_table": layout.table_count > 0,
                "table_count": layout.table_count,
                "contains_scanned_image": True,
                "ocr": True,
                "ocr_confidence": layout.mean_confidence,
                "extraction_mode": "ocr_table_records" if layout.table_count else "ocr_text",
            },
        )

    @classmethod
    async def parse_uploaded_file(cls, file: UploadFile) -> Tuple[List[DocumentItem], str]:
        """Memvalidasi MIME/ekstensi, ukuran, dan mengekstrak teks dari UploadFile."""
        if not file.filename:
            raise HTTPException(status_code=400, detail="Nama file tidak valid atau kosong.")
        content_bytes = await file.read()
        return cls.parse_bytes(content_bytes, file.filename)

    @classmethod
    def parse_local_file(cls, file_path: str, original_filename: str) -> Tuple[List[DocumentItem], str]:
        """Mengekstrak teks dari file yang telah di-stage di disk lokal oleh worker."""
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File staging '{file_path}' tidak ditemukan.")
        with open(file_path, "rb") as f:
            content_bytes = f.read()
        return cls.parse_bytes(content_bytes, original_filename)


__all__ = [
    "DocumentParserService",
    "TableExtractor",
    "MultiModalVisionParser",
    "max_file_size_bytes",
    "IMAGE_EXTENSIONS",
    "OFFICE_EXTENSIONS",
    "TABULAR_EXTENSIONS",
    "ALLOWED_EXTENSIONS",
]
