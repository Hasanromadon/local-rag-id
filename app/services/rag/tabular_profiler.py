import re
import math
from typing import List, Dict, Any, Optional, Tuple

def parse_numeric_value(val_str: str) -> Optional[float]:
    """Mengurai string angka ke bentuk float (mendukung format Indonesia/Eropa & Internasional)."""
    if not val_str:
        return None
    s = str(val_str).strip()
    multiplier = 1.0
    s_lower = s.lower()
    if "miliar" in s_lower or "billion" in s_lower:
        multiplier = 1e9
    elif "juta" in s_lower or "million" in s_lower:
        multiplier = 1e6
    elif "ribu" in s_lower or "thousand" in s_lower:
        multiplier = 1e3

    clean = re.sub(r"(?i)(Rp|IDR|USD|EUR|GBP|\$|€|£|%|miliar|juta|ribu|billion|million|thousand)", "", s).strip()
    clean = re.sub(r"[^\d\.,]", "", clean)
    if not clean:
        return None

    try:
        if "," in clean and "." in clean:
            if clean.rfind(",") > clean.rfind("."):
                clean = clean.replace(".", "").replace(",", ".")
            else:
                clean = clean.replace(",", "")
        elif "," in clean:
            if clean.count(",") == 1 and len(clean.split(",")[1]) in (1, 2):
                clean = clean.replace(",", ".")
            else:
                clean = clean.replace(",", "")
        elif "." in clean:
            if clean.count(".") > 1:
                clean = clean.replace(".", "")
            else:
                parts = clean.split(".")
                if len(parts[1]) == 3 and len(parts[0]) <= 3:
                    clean = clean.replace(".", "")
        return float(clean) * multiplier
    except Exception:
        return None

def is_valid_numeric_field(key: str, val: str) -> bool:
    """Memeriksa apakah nilainya merepresentasikan besaran angka/kuantitatif valid."""
    v_clean = str(val).strip()
    if not v_clean:
        return False
    k_upper = key.upper().strip()
    if k_upper in ("NO", "NOMOR", "HALAMAN", "PAGE", "KETERANGAN", "SK"):
        return False
    cleaned_v = re.sub(r"(?i)\b(rp|idr|usd|eur|gbp|miliar|juta|ribu|billion|million|thousand|persen|%)\b", "", v_clean)
    words = re.findall(r"[a-zA-Z]{2,}", cleaned_v)
    if words:
        return False
    return bool(re.search(r"\d", v_clean))

def score_numeric_metric_col(raw_vals: List[str], num_vals: List[float]) -> float:
    """Menilai kelayakan kolom sebagai metrik kuantitatif utama (Fact/Measure) via statistik murni."""
    if len(num_vals) < 2:
        return 0.0
    sorted_nums = sorted(num_vals)
    is_all_int = all(v.is_integer() for v in sorted_nums)
    if is_all_int and len(sorted_nums) >= 3:
        diffs = [sorted_nums[i+1] - sorted_nums[i] for i in range(len(sorted_nums)-1)]
        if all(d in (0, 1) for d in diffs) and sorted_nums[0] in (0, 1):
            return 0.0
    if is_all_int and all(1800 <= v <= 2200 for v in sorted_nums) and (sorted_nums[-1] - sorted_nums[0] <= 100):
        return 0.0

    score = 1.0
    curr_count = sum(1 for r in raw_vals if any(s in r for s in ("Rp", "IDR", "$", "€", "¥", "£", "miliar", "juta", "million", "billion", "%")))
    if curr_count > 0:
        score += 10.0 * (curr_count / len(raw_vals))
    dec_count = sum(1 for v in num_vals if not v.is_integer())
    if dec_count > 0:
        score += 5.0 * (dec_count / len(num_vals))
    mean = sum(num_vals) / len(num_vals)
    if abs(mean) > 1e-9:
        std_dev = math.sqrt(sum((x - mean) ** 2 for x in num_vals) / len(num_vals))
        cv = std_dev / abs(mean)
        score += min(cv * 3.0, 5.0)
    if any(abs(v) >= 1_000_000 for v in num_vals):
        score += 4.0
    elif any(abs(v) >= 1000 for v in num_vals):
        score += 2.0
    return score

def detect_subject_and_category_columns(
    records: List[Dict[str, str]], primary_metric_col: str
) -> Tuple[Optional[str], Optional[str]]:
    """Mendeteksi kolom entitas subjek utama dan kategori dimensi grouping tanpa kamus kata."""
    col_stats: Dict[str, Dict[str, Any]] = {}
    total = len(records)
    for r in records:
        for k, v in r.items():
            if k == primary_metric_col or not v:
                continue
            if k not in col_stats:
                col_stats[k] = {"vals": [], "num_count": 0}
            clean_v = str(v).strip()
            col_stats[k]["vals"].append(clean_v)
            cleaned_digits = "".join(ch for ch in clean_v if ch.isdigit())
            if len(cleaned_digits) >= len(clean_v) * 0.7:
                col_stats[k]["num_count"] += 1
            if "http://" in clean_v or "https://" in clean_v or "@" in clean_v:
                col_stats[k]["url_count"] = col_stats[k].get("url_count", 0) + 1

    text_cols: Dict[str, Dict[str, Any]] = {}
    for k, stat in col_stats.items():
        vals = stat["vals"]
        if not vals or stat["num_count"] > len(vals) * 0.5 or stat.get("url_count", 0) > len(vals) * 0.3:
            continue
        distinct = len(set(vals))
        avg_len = sum(len(x) for x in vals) / len(vals)
        if avg_len >= 2:
            text_cols[k] = {
                "distinct_ratio": distinct / total,
                "avg_len": avg_len,
                "distinct_count": distinct
            }

    subject_col = None
    category_col = None
    if text_cols:
        sorted_by_uniqueness = sorted(
            text_cols.items(),
            key=lambda x: (x[1]["distinct_ratio"], x[1]["avg_len"]),
            reverse=True
        )
        subject_col = sorted_by_uniqueness[0][0]
        for k, v in sorted_by_uniqueness[1:]:
            if v["distinct_count"] < total:
                category_col = k
                break
    return subject_col, category_col

def extract_structured_records(corpus_text: str) -> List[Dict[str, str]]:
    """Mengekstrak record tabel dari format delimiter (; | tab) atau format key-value."""
    records: List[Dict[str, str]] = []
    lines = corpus_text.split("\n")
    for line in lines:
        clean_l = line.strip()
        if not clean_l or re.match(r"^\s*\[.*\]\s*$", clean_l):
            continue
        if ";" in clean_l:
            sub_items = re.split(r"(?=(?:^|\s)NO:\s*\d+)", clean_l)
            for item in sub_items:
                if not item.strip():
                    continue
                pairs = item.split(";")
                rec = {}
                for p in pairs:
                    if ":" in p:
                        k, v = p.split(":", 1)
                        rec[k.strip().upper()] = v.strip()
                if rec:
                    records.append(rec)
        elif "|" in clean_l and not clean_l.startswith("|-"):
            cols = [c.strip() for c in clean_l.split("|") if c.strip()]
            if len(cols) >= 2:
                rec = {f"COL_{idx}": c for idx, c in enumerate(cols)}
                records.append(rec)
    return records

def extract_narrative_numeric_claims(corpus_text: str) -> List[Dict[str, Any]]:
    """Mengekstrak klaim kuantitatif dari teks narasi (bilingual Indonesia & Inggris)."""
    verbs = r"sebesar|mencapai|sebanyak|ialah|adalah|senilai|ditetapkan|dialokasikan|berjumlah|amounted\s+to|reached|totaled|valued\s+at|allocated\s+to|recorded\s+at|is|was"
    pattern = rf"([A-Za-z0-9\s]{{3,40}}?)\s+(?:{verbs})\s+((?:Rp\s*|IDR\s*|\$|€|£)?[\d\.,]+\s*(?:miliar|juta|ribu|billion|million|thousand|percent|persen|%)?)"
    claims: List[Dict[str, Any]] = []
    for m in re.finditer(pattern, corpus_text, re.IGNORECASE):
        raw_subj = m.group(1).strip()
        val_str = m.group(2).strip().rstrip(".,;")  # titik akhir kalimat bukan bagian angka ("...468,00." gagal diparse dan klaimnya hilang)
        cleaned_subj = re.sub(r"(?i)\b(sedangkan|sementara|adapun|bagi|untuk|dan|serta|while|whereas|for|and)\b", "", raw_subj).strip()
        cleaned_subj = re.sub(r"\s+", " ", cleaned_subj).strip()
        num_val = parse_numeric_value(val_str)
        if num_val is not None and len(cleaned_subj) >= 3:
            claims.append({
                "entity": cleaned_subj,
                "category": "",
                "raw_value": val_str,
                "num_value": num_val
            })
    return claims

def build_numeric_macro_profile(corpus_text: str, doc_source: str) -> Optional[str]:
    """Membangun Macro Profile Ekstrem & Rekapitulasi Global (TableRAG & TAG Standard)."""
    structured_records = extract_structured_records(corpus_text)
    
    if len(structured_records) >= 3:
        col_vals_map: Dict[str, List[str]] = {}
        col_nums_map: Dict[str, List[float]] = {}
        for r in structured_records:
            for k, v in r.items():
                if is_valid_numeric_field(k, v):
                    n_val = parse_numeric_value(v)
                    if n_val is not None:
                        col_vals_map.setdefault(k, []).append(v)
                        col_nums_map.setdefault(k, []).append(n_val)

        if col_nums_map:
            col_scores = {
                col: score_numeric_metric_col(col_vals_map[col], col_nums_map[col])
                for col in col_nums_map
            }
            valid_cols = {col: s for col, s in col_scores.items() if s > 0.0}
            if valid_cols:
                primary_num_col = max(valid_cols, key=valid_cols.get)
            else:
                primary_num_col = max(col_nums_map, key=lambda c: len(col_nums_map[c]))

            entity_col, category_col = detect_subject_and_category_columns(structured_records, primary_num_col)

            parsed_rows: List[Dict[str, Any]] = []
            seen = set()
            category_counts: Dict[str, int] = {}

            for r in structured_records:
                if primary_num_col not in r or not r[primary_num_col]:
                    continue
                ent = r.get(entity_col, "Unknown").strip() if entity_col else "Unknown"
                cat = r.get(category_col, "").strip() if category_col else ""
                raw_val = r[primary_num_col]
                num_val = parse_numeric_value(raw_val)
                if num_val is None:
                    continue
                dedup_key = (ent, cat, num_val)
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)
                parsed_rows.append({
                    "entity": ent,
                    "category": cat,
                    "raw_value": raw_val,
                    "num_value": num_val
                })
                if cat:
                    category_counts[cat] = category_counts.get(cat, 0) + 1

            if len(parsed_rows) >= 2:
                parsed_rows.sort(key=lambda x: x["num_value"], reverse=True)
                top_extrema = parsed_rows[:3]
                bottom_extrema = list(reversed(parsed_rows[-3:])) if len(parsed_rows) >= 3 else []

                lines = [
                    f"IKHTISAR PROFIL EKSTREM & DATA TABEL [{doc_source}]:",
                    f"- Total Entitas/Baris Terdaftar: {len(parsed_rows)} entitas",
                    f"- Parameter Metrik Utama: {primary_num_col}",
                    "- NILAI TERTINGGI (Maksimum Global):"
                ]
                for idx, row in enumerate(top_extrema, 1):
                    cat_info = f" ({row['category']})" if row["category"] else ""
                    lines.append(f"  {idx}. {row['entity']}{cat_info}: {row['raw_value']}")

                if bottom_extrema:
                    lines.append("- NILAI TERENDAH (Minimum Global):")
                    for idx, row in enumerate(bottom_extrema, 1):
                        cat_info = f" ({row['category']})" if row["category"] else ""
                        lines.append(f"  {idx}. {row['entity']}{cat_info}: {row['raw_value']}")

                if category_counts:
                    lines.append("- Sebaran Entitas per Kategori:")
                    for cat, count in sorted(category_counts.items(), key=lambda x: x[1], reverse=True)[:6]:
                        lines.append(f"  * {cat}: {count} entitas")

                return "\n".join(lines)

    # Fallback: Ekstraksi klaim kuantitatif dari narasi jika tabel tidak terdeteksi
    narrative_claims = extract_narrative_numeric_claims(corpus_text)
    if len(narrative_claims) >= 2:
        narrative_claims.sort(key=lambda x: x["num_value"], reverse=True)
        top_claims = narrative_claims[:3]
        bottom_claims = list(reversed(narrative_claims[-3:])) if len(narrative_claims) >= 3 else []

        lines = [
            f"IKHTISAR KLAIM KUANTITATIF & EKSTREM DOKUMEN [{doc_source}]:",
            f"- Total Klaim Kuantitatif: {len(narrative_claims)} entitas",
            "- NILAI TERTINGGI (Maksimum Global):"
        ]
        for idx, row in enumerate(top_claims, 1):
            lines.append(f"  {idx}. {row['entity']}: {row['raw_value']}")

        if bottom_claims and bottom_claims[0]["num_value"] != top_claims[0]["num_value"]:
            lines.append("- NILAI TERENDAH (Minimum Global):")
            for idx, row in enumerate(bottom_claims, 1):
                lines.append(f"  {idx}. {row['entity']}: {row['raw_value']}")

        return "\n".join(lines)

    return None
