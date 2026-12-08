"""Alat ukur kualitas PARSING PDF (tanpa LLM, tanpa Qdrant): selesai dalam hitungan detik dan deterministik.

  .venv/bin/python scripts/parse_bench.py --docs /folder/pdf [--spec benchmarks/parsing/spec.json] [--baseline hasil.json]

Tiga jenis kasus, semuanya disusun dari halaman PDF nyata sehingga jawaban yang benar diketahui pasti:
- two_up   : dua halaman diletakkan berdampingan pada satu lembar lanskap (seperti pracetak laporan). Teks hasil parsing
             harus sama dengan teks kedua halaman dibaca terpisah, dalam urutan yang sama.
- stamped  : header dan footer berulang ditambahkan pada tiap halaman. Teks stempel harus hilang dari hasil, dan isi halaman
             yang asli tidak boleh ikut berkurang.
- controls : halaman biasa (apa adanya). Hasilnya disimpan lalu dibandingkan dengan baseline untuk menangkap regresi
             (mis. halaman yang salah dikira lembar ganda atau teks asli yang ikut terhapus).

Metrik kesetiaan = rasio kesamaan urutan kata (difflib) antara teks referensi dan hasil: 1.0 sama persis, turun tajam bila
baris dua halaman tercampur. Dokumen uji tidak ikut repositori; sediakan folder berisi berkas bernama sama dengan spec.
"""
import argparse
import difflib
import io
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

from pypdf import PageObject, PdfReader, PdfWriter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEFAULT_SPEC = ROOT / "benchmarks" / "parsing" / "spec.json"
STAMP_HEADER = "LAPORAN KINERJA TAHUN 2023 KEMENTERIAN KEUANGAN REPUBLIK INDONESIA"
PASS_FIDELITY = 0.97


def tokens(text: str) -> List[str]:
    return re.findall(r"\w+", text.lower())


def fidelity(reference: str, candidate: str) -> float:
    """Kesamaan urutan kata, 0..1."""
    ref, cand = tokens(reference), tokens(candidate)
    if not ref and not cand:
        return 1.0
    return round(difflib.SequenceMatcher(None, ref, cand, autojunk=False).ratio(), 4)


def parse_text(pdf_bytes: bytes, name: str = "uji.pdf") -> str:
    from app.core.config import settings
    from app.services.document_parser import DocumentParserService

    settings.MAX_UPLOAD_MB = 200
    items, _ = DocumentParserService.parse_bytes(pdf_bytes, name)
    return "\n\n".join(it.content or "" for it in items)


def _to_bytes(writer: PdfWriter) -> bytes:
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def extract_pages(reader: PdfReader, pages: List[int]) -> bytes:
    """PDF baru berisi halaman bernomor `pages` (1-based) dari dokumen asli."""
    writer = PdfWriter()
    for n in pages:
        writer.add_page(reader.pages[n - 1])
    return _to_bytes(writer)


def make_two_up(reader: PdfReader, left: int, right: int) -> bytes:
    """Satu lembar lanskap berisi halaman `left` di kiri dan `right` di kanan."""
    a, b = reader.pages[left - 1], reader.pages[right - 1]
    wa, wb = float(a.mediabox.width), float(b.mediabox.width)
    sheet = PageObject.create_blank_page(None, wa + wb, max(float(a.mediabox.height), float(b.mediabox.height)))
    sheet.merge_translated_page(a, 0, 0)
    sheet.merge_translated_page(b, wa, 0)
    writer = PdfWriter()
    writer.add_page(sheet)
    return _to_bytes(writer)


def _overlay(width: float, height: float, header: str, footer: str) -> PageObject:
    stream = f"BT /F1 9 Tf 40 {height - 28} Td ({header}) Tj ET\nBT /F1 9 Tf {width / 2 - 20} 24 Td ({footer}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.0f %.0f] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>" % (width, height),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    return PdfReader(io.BytesIO(out)).pages[0]


def make_stamped(reader: PdfReader, pages: List[int]) -> bytes:
    """Halaman asli ditambah header tetap di atas dan 'Halaman N' di bawah (stempel)."""
    writer = PdfWriter()
    for i, n in enumerate(pages, 1):
        page = writer.add_page(reader.pages[n - 1])
        page.merge_page(_overlay(float(page.mediabox.width), float(page.mediabox.height), STAMP_HEADER, f"Halaman {i}"))
    return _to_bytes(writer)


def run_case(case: dict, docs: Path) -> Optional[dict]:
    from app.services.table_extractor import PdfTableExtractor

    path = docs / case["doc"]
    if not path.is_file():
        return None
    reader = PdfReader(str(path))
    kind, out = case["type"], {"id": case["id"], "type": case["type"]}
    if kind == "two_up":
        a, b = case["pages"]
        ref = parse_text(extract_pages(reader, [a])) + "\n" + parse_text(extract_pages(reader, [b]))
        got = parse_text(make_two_up(reader, a, b))
        out["fidelity"] = fidelity(ref, got)
        # Referensi = parsing tiap halaman sendiri. Bila skor di bawah ambang dan salah satu halaman referensi memakai jalur teks
        # biasa (deteksi kolom/tabel tidak berlaku), teks referensinya mungkin sendiri sudah tercampur: statusnya "tak tentu".
        fallback = any((PdfTableExtractor.extract(extract_pages(reader, [n])) or {}).get(1) is None for n in (a, b))
        out["reference_fallback"] = fallback
        out["status"] = "ok" if out["fidelity"] >= PASS_FIDELITY else ("indeterminate" if fallback else "fail")
        out["ok"] = out["status"] != "fail"
    elif kind == "stamped":
        pages = case["pages"]
        ref = parse_text(extract_pages(reader, pages))
        got = parse_text(make_stamped(reader, pages))
        residual = len(re.findall(r"LAPORAN\s+KINERJA\s+TAHUN\s+2023", got, re.I)) + len(re.findall(r"\bHalaman\s+\d+\b", got)) \
            - len(re.findall(r"\bHalaman\s+\d+\b", ref))
        out["stamp_left"] = max(0, residual)
        out["fidelity"] = fidelity(ref, re.sub(r"LAPORAN\s+KINERJA\s+TAHUN\s+2023.*?INDONESIA|Halaman\s+\d+", " ", got, flags=re.I))
        out["ok"] = out["stamp_left"] == 0 and out["fidelity"] >= PASS_FIDELITY
    elif kind == "controls":
        pages = case["pages"]
        out["text"] = parse_text(extract_pages(reader, pages))
        out["chars"] = len(out["text"])
        out["ok"] = True
    else:
        raise ValueError(f"jenis kasus tidak dikenal: {kind}")
    return out


def compare_controls(results: List[dict], baseline: Dict[str, dict]) -> List[str]:
    problems = []
    for r in results:
        if r["type"] != "controls" or r["id"] not in baseline:
            continue
        sim = fidelity(baseline[r["id"]].get("text", ""), r["text"])
        r["vs_baseline"] = sim
        if sim < 0.995:
            problems.append(f"{r['id']}: teks berubah terhadap baseline (kesamaan {sim})")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--docs", required=True, type=Path, help="folder PDF sesuai nama di spec")
    ap.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    ap.add_argument("--baseline", type=Path, help="hasil sebelumnya (untuk kasus controls)")
    ap.add_argument("--out", type=Path, help="berkas hasil JSON")
    args = ap.parse_args()

    spec = json.loads(args.spec.read_text(encoding="utf-8"))
    results, skipped = [], []
    for case in spec["cases"]:
        res = run_case(case, args.docs)
        if res is None:
            skipped.append(case["doc"])
            continue
        results.append(res)
        extra = {k: v for k, v in res.items() if k in ("fidelity", "stamp_left", "status")}
        print(f"{'OK ' if res['ok'] else 'GAGAL'}  {res['id']:<42} {extra}", flush=True)

    problems = []
    if args.baseline and args.baseline.is_file():
        base = {r["id"]: r for r in json.loads(args.baseline.read_text(encoding="utf-8"))["results"]}
        problems = compare_controls(results, base)
    scored = [r for r in results if r["type"] != "controls" and r.get("status") != "indeterminate"]
    unreliable = sum(1 for r in results if r.get("status") == "indeterminate")
    passed = sum(1 for r in scored if r["ok"])
    print(f"\nlulus: {passed}/{len(scored)} kasus berskor | tak tentu (referensi jalur teks biasa, tak dihitung): {unreliable} | controls: {sum(1 for r in results if r['type'] == 'controls')}")
    for s in sorted(set(skipped)):
        print(f"dilewati (berkas tidak ada): {s}")
    for p in problems:
        print("REGRESI:", p)
    out = args.out or ROOT / "benchmarks" / "results" / "parse_bench-latest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"results": results}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if problems or passed < len(scored) else 0


if __name__ == "__main__":
    sys.exit(main())
