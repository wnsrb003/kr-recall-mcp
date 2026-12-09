"""Matching behaviour for Korean product names and barcodes."""

from __future__ import annotations

from kr_recall_mcp.matching import (
    barcode_match,
    best_match,
    compare,
    digits_only,
    normalize,
    tokenize,
)


class TestNormalize:
    def test_strips_corporate_suffixes_and_spaces(self):
        assert normalize("(주)오색만찬 푸드랩") == "오색만찬푸드랩"
        assert normalize("주식회사 코스맥스") == "코스맥스"

    def test_folds_width_and_case(self):
        assert normalize("Ｆrozen  Broccoli MIX") == "frozenbroccolimix"

    def test_keeps_digits(self):
        assert normalize("SPF50+ PA++++ 50mL") == "spf50pa50ml"

    def test_none_is_empty(self):
        assert normalize(None) == ""

    def test_digits_only(self):
        assert digits_only("880-1234 567890") == "8801234567890"


class TestTokenize:
    def test_korean_words(self):
        assert tokenize("냉동 브로콜리믹스(Frozen Broccoli mix)") == [
            "냉동",
            "브로콜리믹스",
            "frozen",
            "broccoli",
            "mix",
        ]

    def test_drops_single_characters(self):
        assert tokenize("A b cd ef") == ["cd", "ef"]


class TestCompare:
    def test_exact_after_normalization(self):
        result = compare("묵은지 김치찌개", "묵은지김치찌개")
        assert result.matched and result.method == "exact" and result.score == 1.0

    def test_substring_with_size_suffix(self):
        result = compare("묵은지 김치찌개", "묵은지 김치찌개 340g")
        assert result.matched
        assert result.method in {"substring", "tokens"}
        assert result.score > 0.8

    def test_token_subset(self):
        result = compare("브로콜리 믹스", "냉동 브로콜리믹스(Frozen Broccoli mix)")
        assert result.matched

    def test_english_and_korean_mixed(self):
        assert compare("frozen broccoli mix", "냉동 브로콜리믹스(Frozen Broccoli mix)").matched

    def test_typo_tolerance(self):
        assert compare("brocolli mix", "냉동 브로콜리믹스(Frozen Broccoli mix)").matched

    def test_unrelated_products_do_not_match(self):
        result = compare("복숭아 주스", "묵은지 김치찌개")
        assert not result.matched

    def test_short_query_is_not_matched_by_substring(self):
        assert not compare("김", "김치찌개").matched

    def test_empty_inputs(self):
        assert not compare("", "무엇이든").matched
        assert not compare("무엇이든", "").matched

    def test_company_lookup(self):
        result = compare("오색만찬", "(주)오색만찬 푸드랩", threshold=0.8)
        assert result.matched


class TestBestMatch:
    def test_picks_highest_score(self):
        result = best_match("데일리 선크림", ["데일리 립밤", "데일리 선크림 SPF50+"])
        assert result.matched and result.score >= 0.9

    def test_no_candidates(self):
        assert not best_match("선크림", []).matched


class TestBarcode:
    def test_exact_match(self):
        assert barcode_match(["8809802601802"], "8809802601802")

    def test_matches_inside_comma_list(self):
        assert barcode_match(["8800291930008"], "1234567890123, 8800291930008")

    def test_hyphenated_query(self):
        assert barcode_match(["880-0291-930008"], "8800291930008")

    def test_one_digit_typo_is_tolerated(self):
        assert barcode_match(["8800291930009"], "8800291930008")

    def test_short_codes_ignored(self):
        assert not barcode_match(["1234"], "1234")

    def test_two_digit_difference_rejected(self):
        assert not barcode_match(["8800291930000"], "8800291930012")

    def test_empty(self):
        assert not barcode_match([], "")
        assert not barcode_match(["8800291930008"], "")
