"""Korean-aware product matching.

Recall registries store official product names such as
``(주)오색만찬 푸드랩`` / ``냉동 브로콜리믹스(Frozen Broccoli mix)``.
An agent usually holds what a shopper typed ("broccoli mix", "묵은지 김치찌개 340g").
These helpers normalize both sides and return an explicit match method and
score so the tool response can explain *why* something matched.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

# Corporate / filler words that carry no product meaning.
_DROP_SUBSTRINGS = (
    "주식회사",
    "유한회사",
    "유한책임회사",
    "농업회사법인",
    "(주)",
    "(유)",
    "(합)",
    "㈜",
    "co.,ltd",
    "co., ltd",
    "co.ltd",
    "inc.",
    "ltd.",
)
_JOINERS = re.compile(r"[^0-9a-z가-힣]+")
_TOKEN_SPLIT = re.compile(r"[^0-9a-z가-힣]+")


def normalize(text: object) -> str:
    """Fold a product/company string into a comparable key."""
    if text is None:
        return ""
    value = unicodedata.normalize("NFKC", str(text)).lower()
    for word in _DROP_SUBSTRINGS:
        value = value.replace(word, "")
    return _JOINERS.sub("", value)


def tokenize(text: object) -> list[str]:
    """Split into meaningful tokens (Hangul, latin, digits), dropping 1-char noise."""
    if text is None:
        return []
    value = unicodedata.normalize("NFKC", str(text)).lower()
    value = value.replace("(주)", " ").replace("주식회사", " ").replace("㈜", " ")
    return [tok for tok in _TOKEN_SPLIT.split(value) if len(tok) >= 2]


def digits_only(text: object) -> str:
    return re.sub(r"\D", "", str(text or ""))


@dataclass(frozen=True)
class MatchResult:
    """Outcome of comparing one query with one candidate."""

    matched: bool
    score: float
    method: str  # exact | substring | tokens | fuzzy | none

    def as_dict(self) -> dict[str, object]:
        return {"matched": self.matched, "score": round(self.score, 3), "method": self.method}


NO_MATCH = MatchResult(False, 0.0, "none")


def compare(query: str, candidate: str, threshold: float = 0.72) -> MatchResult:
    """Compare a user query against one registry string."""
    q_norm, c_norm = normalize(query), normalize(candidate)
    if not q_norm or not c_norm:
        return NO_MATCH

    best = NO_MATCH

    if q_norm == c_norm:
        return MatchResult(True, 1.0, "exact")

    # Whole-string containment (guards against 2-char collisions).
    if len(q_norm) >= 3 and len(c_norm) >= 3 and (q_norm in c_norm or c_norm in q_norm):
        ratio = min(len(q_norm), len(c_norm)) / max(len(q_norm), len(c_norm))
        score = 0.80 + 0.19 * ratio
        best = MatchResult(True, score, "substring")

    # Token coverage: "묵은지 김치찌개" against "묵은지 김치찌개 340g".
    q_tokens, c_tokens = tokenize(query), tokenize(candidate)
    if q_tokens and c_tokens:

        def hit(token: str) -> bool:
            for candidate_token in c_tokens:
                if token in candidate_token or candidate_token in token:
                    return True
                if SequenceMatcher(None, token, candidate_token).ratio() >= 0.84:
                    return True  # typos such as brocolli → broccoli
            return False

        hits = sum(1 for tok in q_tokens if hit(tok))
        coverage = hits / len(q_tokens)
        if coverage == 1.0:
            cand = MatchResult(True, 0.90, "tokens")
            best = cand if cand.score > best.score else best
        elif coverage >= 0.6 and len(q_tokens) >= 2:
            cand = MatchResult(coverage >= 0.67, 0.62 + 0.25 * coverage, "tokens")
            if cand.score > best.score:
                best = cand

    # Typo tolerance for latin brand names and short Hangul names.
    ratio = SequenceMatcher(None, q_norm, c_norm).ratio()
    if ratio >= 0.85:
        cand = MatchResult(ratio >= threshold, ratio * 0.88, "fuzzy")
        if cand.score > best.score:
            best = cand

    if best.score and best.score < threshold:
        return MatchResult(False, best.score, best.method)
    return best


def best_match(query: str, candidates: list[str], threshold: float = 0.72) -> MatchResult:
    """Best score across several candidate strings (e.g. name + manufacturer)."""
    best = NO_MATCH
    for candidate in candidates:
        result = compare(query, candidate, threshold=threshold)
        if result.score > best.score:
            best = result
    return best


def barcode_match(query_barcodes: list[str], field: str) -> bool:
    """True when any queried barcode appears in a registry barcode field.

    Registry values may hold several comma-separated codes; short codes (<8
    digits) are ignored because they collide with product sizes.
    """
    wanted = {code for code in map(digits_only, query_barcodes) if len(code) >= 8}
    if not wanted:
        return False
    available = {code for code in map(digits_only, re.split(r"[,\s/]+", field or "")) if len(code) >= 8}
    if not available:
        return False
    for code in wanted:
        if code in available:
            return True
        # Guard against registry typos: allow a single differing digit.
        for other in available:
            if len(other) == len(code) and sum(a != b for a, b in zip(code, other, strict=True)) == 1:
                return True
    return False
