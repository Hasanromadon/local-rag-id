"""Klaim terakhir dalam kalimat (berakhir titik) tidak boleh hilang dari ikhtisar makro."""
from app.services.rag.tabular_profiler import build_numeric_macro_profile, extract_narrative_numeric_claims

UMK = (
    "Daftar UMK Tahun 2026 Resmi: Kota Bekasi sebesar Rp 5.999.443,00; Kabupaten Karawang sebesar Rp 5.599.592,00; "
    "Kabupaten Subang sebesar Rp 3.737.482,00; Kabupaten Banjarnegara sebesar Rp 2.327.813,00; "
    "Kota Banjar sebesar Rp 2.221.468,00."
)


def test_claim_ending_the_sentence_with_a_period_is_kept():
    claims = extract_narrative_numeric_claims(UMK)
    assert [c["entity"] for c in claims][-1] == "Kota Banjar"
    assert len(claims) == 5


def test_macro_profile_counts_every_entity_and_finds_the_real_minimum():
    profile = build_numeric_macro_profile(UMK, "umk.pdf")
    assert "Total Klaim Kuantitatif: 5 entitas" in profile
    assert "1. Kota Banjar: Rp 2.221.468,00" in profile  # nilai terendah sebenarnya


def test_claims_with_units_and_a_final_period_keep_their_unit():
    claims = extract_narrative_numeric_claims("Pertumbuhan ekonomi mencapai 5,05 persen.")
    assert [(c["entity"], c["raw_value"]) for c in claims] == [("Pertumbuhan ekonomi", "5,05 persen")]
