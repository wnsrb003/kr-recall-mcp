"""The four MCP tools.

Every tool answers with the same envelope so an agent can branch on
``verdict``/``found`` without parsing prose:

    tool, query, verdict, found, match_count, matches, coverage,
    sources, summary, summary_ko, next_steps, disclaimer, as_of

``verdict`` is one of
    recall_found  an active recall / import ban matches
    no_match      every enabled registry answered and nothing matched
    partial       something answered, something else could not be checked
    unavailable   no registry could be reached
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from .deps import get_runtime
from .http import UpstreamError
from .matching import digits_only
from .records import KST, Coverage, RecallRecord, today_kst

DISCLAIMER = (
    "Registry data is published by the Korean MFDS (식품안전나라) and the Fair Trade "
    "Commission (소비자24). Product names, brands and lot numbers are official Korean "
    "registry values; confirm the label on your package (lot / expiry / barcode) before "
    "acting on a match, and treat 'no match' as 'no record found in the searched window'."
)

CATEGORY_LABELS = {
    "cosmetics": "화장품",
    "household_chemical": "생활화학제품",
    "hygiene": "위생용품",
}

Risk = Literal["high", "low", "unknown"]


# --------------------------------------------------------------------------- utils
def _now() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def _clean(value: str | None, field: str, *, min_len: int = 2, max_len: int = 120) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not text:
        return None
    if len(text) < min_len:
        raise ValueError(f"{field} too short ({len(text)} chars). / {field} 값이 너무 짧습니다.")
    if len(text) > max_len:
        text = text[:max_len]
    return text


def _clean_barcode(value: str | None) -> str | None:
    if value is None:
        return None
    digits = digits_only(value)
    if not digits:
        return None
    if not 8 <= len(digits) <= 14:
        raise ValueError("barcode must contain 8-14 digits (EAN-8/13, UPC, GTIN). / 바코드는 숫자 8~14자리여야 합니다.")
    return digits


def _verdict(found: bool, answered: int, attempted: int) -> str:
    if found:
        return "recall_found"
    if answered == 0:
        return "unavailable"
    if answered < attempted:
        return "partial"
    return "no_match"


def _risk(found: bool, verdict: str) -> Risk:
    if found:
        return "high"
    if verdict in {"partial", "unavailable"}:
        return "unknown"
    return "low"


def _coverage_list(coverages: list[Coverage]) -> list[dict[str, Any]]:
    return [coverage.to_dict() for coverage in coverages]


def _answered(coverages: list[Coverage]) -> int:
    return sum(1 for coverage in coverages if coverage.mode != "unavailable")


def _next_steps(found: bool, verdict: str, kind: str) -> list[str]:
    if found:
        return [
            f"Stop using/eating the product and keep the package ({kind}).",
            "Return it to the seller or the manufacturer's customer service for a refund or exchange.",
            "Report an adverse reaction to MFDS ☎1577-1255 or via 식품안전나라 (for food) / 소비자24 (for cosmetics).",
        ]
    if verdict == "no_match":
        return [
            "No matching record was found in the searched window — keep the receipt and "
            "re-check once the lot number is known.",
            "For a definitive answer, search the official portal with the barcode/lot number shown on the package.",
        ]
    return [
        "Some registries could not be checked; treat the result as incomplete.",
        "Retry later or verify directly on 식품안전나라 (foodsafetykorea.go.kr) and 소비자24 (consumer.go.kr).",
    ]


def _envelope(
    *,
    tool: str,
    query: dict[str, Any],
    records: list[RecallRecord],
    coverages: list[Coverage],
    attempted: int,
    summary: str,
    summary_ko: str,
    kind: str,
) -> dict[str, Any]:
    found = bool(records)
    verdict = _verdict(found, _answered(coverages), attempted)
    return {
        "tool": tool,
        "query": query,
        "verdict": verdict,
        "found": found,
        "risk_level": _risk(found, verdict),
        "match_count": len(records),
        "matches": [record.to_dict() for record in records],
        "coverage": _coverage_list(coverages),
        "sources": [coverage.source for coverage in coverages if coverage.mode != "unavailable"],
        "summary": summary,
        "summary_ko": summary_ko,
        "next_steps": _next_steps(found, verdict, kind),
        "disclaimer": DISCLAIMER,
        "as_of": _now(),
    }


def _search_window_text(coverages: list[Coverage]) -> str:
    for coverage in coverages:
        if coverage.window_days:
            return f"the last {coverage.window_days} days"
    return "the searched window"


# --------------------------------------------------------------------------- tools
async def check_food_recall(
    query: Annotated[
        str | None,
        Field(
            description=(
                "Product name as printed on the package, Korean or English "
                "(e.g. '냉동 브로콜리믹스', 'Frozen Broccoli mix', '묵은지 김치찌개'). "
                "/ 포장에 적힌 제품명(한글 또는 영문)."
            )
        ),
    ] = None,
    barcode: Annotated[
        str | None,
        Field(description="EAN/UPC/GTIN barcode from the package (8-14 digits). / 포장의 바코드 숫자."),
    ] = None,
    manufacturer: Annotated[
        str | None,
        Field(description="Optional manufacturer/brand to narrow the search. / 제조사·브랜드명(선택)."),
    ] = None,
    report_no: Annotated[
        str | None,
        Field(
            description="Korean 품목제조보고번호 (exact registry lookup, fastest and most precise). / 품목제조보고번호."
        ),
    ] = None,
    recent_years: Annotated[
        int,
        Field(
            ge=1,
            le=10,
            description="How many years back to scan for name searches (default 2). / 조회 기간(년).",
        ),
    ] = 2,
    limit: Annotated[
        int,
        Field(ge=1, le=20, description="Maximum matches to return (default 5). / 최대 반환 건수."),
    ] = 5,
) -> dict[str, Any]:
    """Check whether a food product in Korea has an active 회수·판매중지 (recall / sales suspension) notice.

    Use this before recommending or reviewing a food, snack, supplement or drink sold in
    Korea (including imported products already on the market). Data: MFDS 식품안전나라
    회수·판매중지 registry (I0490), refreshed continuously.

    국내에 유통 중인 식품이 식약처 회수·판매중지 대상인지 확인합니다.
    제품명·바코드·품목제조보고번호로 조회하며, 최근 N년 범위를 스캔합니다.

    Returns verdict (recall_found / no_match / partial / unavailable), matched records with
    reason, recall grade, lot/expiry and barcode, plus the exact coverage that was scanned.
    """
    name = _clean(query, "query")
    code = _clean_barcode(barcode)
    maker = _clean(manufacturer, "manufacturer")
    report = _clean(report_no, "report_no", min_len=4, max_len=40)
    if not any((name, code, report)):
        raise ValueError(
            "Provide at least one of: query (product name), barcode, report_no. "
            "/ 제품명, 바코드, 품목제조보고번호 중 하나는 필요합니다."
        )

    runtime = get_runtime()
    try:
        records, coverage = await runtime.foodsafety.search_food_recalls(
            query=name,
            barcode=code,
            manufacturer=maker,
            report_no=report,
            lookback_days=recent_years * 365,
            limit=limit,
        )
    except UpstreamError as exc:
        coverage = Coverage(
            source="food_recall",
            mode="unavailable",
            note=f"{exc.code or 'ERROR'}: {exc.message}",
        )
        records = []

    label = name or code or report or ""
    window = _search_window_text([coverage])
    summary = (
        f"{len(records)} active recall record(s) found for '{label}'. Treat the product as unsafe "
        "until the lot number is verified."
        if records
        else f"No recall record matched '{label}' within {window} of the MFDS food recall registry."
    )
    if coverage.mode == "demo" and not records:
        summary += " (sample-key demo mode: only the newest 5 records were visible)"
    summary_ko = (
        f"'{label}'에 대한 식품 회수·판매중지 기록 {len(records)}건이 확인되었습니다. "
        "로트번호를 확인할 때까지 섭취하지 마세요."
        if records
        else f"'{label}'은(는) 최근 식품 회수·판매중지 기록({window})에서 확인되지 않았습니다."
    )

    result = _envelope(
        tool="check_food_recall",
        query={
            "product_name": name,
            "barcode": code,
            "manufacturer": maker,
            "report_no": report,
            "recent_years": recent_years,
        },
        records=records,
        coverages=[coverage],
        attempted=1,
        summary=summary,
        summary_ko=summary_ko,
        kind="food",
    )
    result["official_search"] = (
        "https://www.foodsafetykorea.go.kr/portal/fooddanger/suspension.do?menu_grp=MENU_GRP03&menu_no=236"
    )
    if coverage.mode == "unavailable":
        result["error"] = {"code": coverage.note.split(":", 1)[0], "message": coverage.note}
    return result


async def check_overseas_food_ban(
    product_name: Annotated[
        str | None,
        Field(description="Imported product name as written on the listing (often English). / 직구 제품명(영문 가능)."),
    ] = None,
    manufacturer: Annotated[
        str | None,
        Field(description="Manufacturer / brand shown on the listing. / 제조사·브랜드명."),
    ] = None,
    country: Annotated[
        str | None,
        Field(description="Country of origin in Korean, e.g. '미국', '중국', '독일'. / 제조국(한글)."),
    ] = None,
    ingredient: Annotated[
        str | None,
        Field(description="Suspected harmful ingredient, e.g. 'Yohimbine', 'Sibutramine'. / 위해 우려 성분명."),
    ] = None,
    active_only: Annotated[
        bool,
        Field(description="Only return bans still in force (default true). / 현재 유효한 차단만 조회."),
    ] = True,
    limit: Annotated[int, Field(ge=1, le=20, description="Maximum matches (default 10). / 최대 반환 건수.")] = 10,
) -> dict[str, Any]:
    """Check whether an overseas-direct-purchase (해외직구) food or supplement is blocked at Korean customs.

    MFDS publishes every product stopped at 통관 (customs clearance) or blocked for sale in
    Korea, with the harmful ingredient found. Use this when a shopper asks about a supplement,
    diet pill, protein powder, gummy or snack bought from Amazon/iHerb/타오바오/Temu.

    해외직구 식품이 식약처 위해식품 차단 목록에 있는지, 어떤 성분이 문제인지 확인합니다.
    통관 차단 여부와 차단 기간, 제조국, 위해성분을 반환합니다.
    """
    name = _clean(product_name, "product_name")
    maker = _clean(manufacturer, "manufacturer")
    origin = _clean(country, "country")
    ingr = _clean(ingredient, "ingredient")
    if not any((name, maker, origin, ingr)):
        raise ValueError(
            "Provide at least one of: product_name, manufacturer, country, ingredient. "
            "/ 제품명·제조사·제조국·성분 중 하나는 필요합니다."
        )

    runtime = get_runtime()
    try:
        records, coverage = await runtime.foodsafety.search_overseas_bans(
            product_name=name,
            manufacturer=maker,
            country=origin,
            ingredient=ingr,
            active_only=active_only,
            limit=limit,
        )
    except UpstreamError as exc:
        coverage = Coverage(
            source="overseas_food_ban",
            mode="unavailable",
            note=f"{exc.code or 'ERROR'}: {exc.message}",
        )
        records = []

    label = name or maker or ingr or origin or ""
    summary = (
        f"{len(records)} import-ban record(s) matched '{label}'. The product is (or was) blocked from entering Korea."
        if records
        else f"No import-ban record matched '{label}' in the MFDS overseas direct-purchase block list."
    )
    summary_ko = (
        f"'{label}'은(는) 해외직구 위해식품 차단 목록에서 {len(records)}건 확인되었습니다. 통관이 차단될 수 있습니다."
        if records
        else f"'{label}'은(는) 해외직구 위해식품 차단 목록에서 확인되지 않았습니다."
    )

    result = _envelope(
        tool="check_overseas_food_ban",
        query={
            "product_name": name,
            "manufacturer": maker,
            "country": origin,
            "ingredient": ingr,
            "active_only": active_only,
        },
        records=records,
        coverages=[coverage],
        attempted=1,
        summary=summary,
        summary_ko=summary_ko,
        kind="imported food",
    )
    result["official_search"] = (
        "https://www.foodsafetykorea.go.kr/portal/fooddanger/selImport.do?menu_grp=MENU_GRP03&menu_no=467"
    )
    if coverage.mode == "unavailable":
        result["error"] = {"code": coverage.note.split(":", 1)[0], "message": coverage.note}
    return result


async def check_cosmetic_recall(
    query: Annotated[
        str,
        Field(
            description=(
                "Cosmetic / household product name or brand, e.g. '선크림', '데일리 선크림 SPF50+'. "
                "/ 제품명 또는 브랜드."
            )
        ),
    ],
    manufacturer: Annotated[
        str | None,
        Field(description="Optional brand/company name. / 제조·판매사명(선택)."),
    ] = None,
    category: Annotated[
        Literal["cosmetics", "household_chemical", "hygiene", "all"],
        Field(
            description=(
                "cosmetics (화장품, default), household_chemical (생활화학제품), "
                "hygiene (위생용품) or all. / 조회 분야."
            )
        ),
    ] = "cosmetics",
    limit: Annotated[int, Field(ge=1, le=20, description="Maximum matches (default 5). / 최대 반환 건수.")] = 5,
) -> dict[str, Any]:
    """Check Korean recall notices for cosmetics, household chemical products and hygiene products.

    Covers MFDS 화장품 회수·판매중지 (data.go.kr 15106958) and the Fair Trade Commission's
    unified 소비자24 recall registry (화장품 0206 / 생활화학제품 0401 / 위생용품 0208).
    Use it for sunscreen, serum, shampoo, wet wipes, detergent, air freshener and similar items
    ordered from Korea or shipped into Korea.

    화장품·생활화학제품·위생용품의 국내 리콜(회수·판매중지) 여부를 확인합니다.
    위해 원인, 위해성 등급, 제조번호, 리콜 기간, 소비자 행동 요령을 함께 반환합니다.
    """
    name = _clean(query, "query", min_len=2)
    if not name:
        raise ValueError("query is required. / 제품명 또는 브랜드를 입력하세요.")
    if category not in {"cosmetics", "household_chemical", "hygiene", "all"}:
        raise ValueError(
            "category must be cosmetics, household_chemical, hygiene or all. "
            "/ category는 cosmetics·household_chemical·hygiene·all 중 하나여야 합니다."
        )
    maker = _clean(manufacturer, "manufacturer")

    categories = ("cosmetics", "household_chemical", "hygiene") if category == "all" else (category,)

    runtime = get_runtime()
    try:
        outcome = await runtime.cosmetics.search(query=name, manufacturer=maker, categories=categories, limit=limit)
        records, coverages = outcome.records, outcome.coverages
    except UpstreamError as exc:
        records = []
        coverages = [Coverage(source="cosmetics", mode="unavailable", note=f"{exc.code or 'ERROR'}: {exc.message}")]

    label = f"{name}" + (f" ({maker})" if maker else "")
    summary = (
        f"{len(records)} recall record(s) matched '{label}'."
        if records
        else f"No recall record matched '{label}' in the checked cosmetics/household registries."
    )
    summary_ko = (
        f"'{label}' 관련 리콜 기록 {len(records)}건이 확인되었습니다. 사용을 중지하고 구입처에 반품하세요."
        if records
        else f"'{label}'은(는) 확인된 화장품·생활화학제품 리콜 기록이 없습니다."
    )

    result = _envelope(
        tool="check_cosmetic_recall",
        query={"query": name, "manufacturer": maker, "category": category},
        records=records,
        coverages=coverages,
        attempted=len(categories) + (1 if "cosmetics" in categories else 0),
        summary=summary,
        summary_ko=summary_ko,
        kind="cosmetics",
    )
    result["official_search"] = "https://www.consumer.go.kr/user/ftc/consumer/recall/120/selectRecallList.do"
    if records == [] and coverages and all(c.mode == "unavailable" for c in coverages):
        result["error"] = {"code": "NO_SOURCE", "message": coverages[0].note}
    return result


async def verify_product_safety(
    product_name: Annotated[
        str,
        Field(description="Product name as printed on the package or listing. / 제품명."),
    ],
    barcode: Annotated[
        str | None,
        Field(description="Package barcode (8-14 digits) for food products. / 식품 바코드."),
    ] = None,
    manufacturer: Annotated[
        str | None,
        Field(description="Brand / manufacturer / seller name. / 브랜드·제조사."),
    ] = None,
    country: Annotated[
        str | None,
        Field(description="Country of origin for imported products, in Korean (e.g. '미국'). / 제조국."),
    ] = None,
    category: Annotated[
        Literal["auto", "food", "cosmetics", "overseas", "all"],
        Field(
            description=(
                "auto (default: food + cosmetics + overseas ban), food, cosmetics, overseas, or all. / 검증 범위."
            )
        ),
    ] = "auto",
    limit: Annotated[
        int,
        Field(ge=1, le=20, description="Maximum matches per registry (default 5). / 소스별 최대 건수."),
    ] = 5,
) -> dict[str, Any]:
    """One-stop safety check: is this product recalled, banned or blocked in Korea?

    Runs every relevant registry at once and returns a single verdict with per-source evidence:
    domestic food recalls (I0490), overseas direct-purchase import bans (I2715), cosmetics and
    household-chemical recalls (data.go.kr 15106958 + 소비자24). Designed for shopping agents,
    review writers, import buyers and anyone asking "is this safe to buy/ship to Korea?".

    여러 리콜·차단 데이터베이스를 한 번에 조회해 '한국에서 리콜·차단된 제품인지'를 한 번에 판정합니다.
    """
    name = _clean(product_name, "product_name")
    if not name:
        raise ValueError("product_name is required. / 제품명을 입력하세요.")
    if category not in {"auto", "food", "cosmetics", "overseas", "all"}:
        raise ValueError(
            "category must be auto, food, cosmetics, overseas or all. "
            "/ category는 auto·food·cosmetics·overseas·all 중 하나여야 합니다."
        )
    code = _clean_barcode(barcode)
    maker = _clean(manufacturer, "manufacturer")
    origin = _clean(country, "country")

    plans = ["food", "cosmetics", "overseas"] if category in {"auto", "all"} else [category]

    checks: list[dict[str, Any]] = []

    if "food" in plans:
        try:
            checks.append(await check_food_recall(query=name, barcode=code, manufacturer=maker, limit=limit))
        except (UpstreamError, ValueError) as exc:
            checks.append(
                {
                    "tool": "check_food_recall",
                    "verdict": "unavailable",
                    "found": False,
                    "match_count": 0,
                    "matches": [],
                    "error": str(exc),
                }
            )

    if "cosmetics" in plans:
        try:
            checks.append(await check_cosmetic_recall(query=name, manufacturer=maker, limit=limit))
        except (UpstreamError, ValueError) as exc:
            checks.append(
                {
                    "tool": "check_cosmetic_recall",
                    "verdict": "unavailable",
                    "found": False,
                    "match_count": 0,
                    "matches": [],
                    "error": str(exc),
                }
            )

    if "overseas" in plans:
        try:
            checks.append(
                await check_overseas_food_ban(product_name=name, manufacturer=maker, country=origin, limit=limit)
            )
        except (UpstreamError, ValueError) as exc:
            checks.append(
                {
                    "tool": "check_overseas_food_ban",
                    "verdict": "unavailable",
                    "found": False,
                    "match_count": 0,
                    "matches": [],
                    "error": str(exc),
                }
            )

    found = any(check.get("found") for check in checks)
    answered = sum(1 for check in checks if check.get("verdict") not in {"unavailable"})
    verdict = _verdict(found, answered, len(checks))

    matches: list[dict[str, Any]] = []
    for check in checks:
        for record in check.get("matches", []):
            matches.append({**record, "checked_by": check["tool"]})

    evidence = [
        {
            "tool": check["tool"],
            "verdict": check.get("verdict"),
            "match_count": check.get("match_count", 0),
            "coverage": check.get("coverage", []),
            "error": check.get("error"),
        }
        for check in checks
    ]

    label = f"{name}" + (f" ({maker})" if maker else "")
    if found:
        summary = (
            f"'{label}' matches {len(matches)} Korean recall/import-ban record(s). "
            "Do not buy or consume until the lot is verified."
        )
        summary_ko = (
            f"'{label}'은(는) 한국 리콜·차단 기록 {len(matches)}건과 일치합니다. 로트 확인 전 구매·섭취를 멈추세요."
        )
    elif verdict == "no_match":
        summary = f"'{label}' has no recall or import-ban record in the registries checked."
        summary_ko = f"'{label}'은(는) 확인한 리콜·차단 데이터베이스에서 기록이 없습니다."
    else:
        summary = f"'{label}' could only be partially checked ({answered}/{len(checks)} registries answered)."
        summary_ko = f"'{label}'은(는) 일부 데이터베이스만 확인되었습니다 ({answered}/{len(checks)})."

    return {
        "tool": "verify_product_safety",
        "query": {
            "product_name": name,
            "barcode": code,
            "manufacturer": maker,
            "country": origin,
            "category": category,
        },
        "verdict": verdict,
        "found": found,
        "risk_level": _risk(found, verdict),
        "match_count": len(matches),
        "matches": matches,
        "evidence": evidence,
        "sources": sorted({check["tool"] for check in checks if check.get("verdict") != "unavailable"}),
        "summary": summary,
        "summary_ko": summary_ko,
        "next_steps": _next_steps(found, verdict, "product"),
        "disclaimer": DISCLAIMER,
        "as_of": _now(),
        "official_search": {
            "food": "https://www.foodsafetykorea.go.kr/portal/fooddanger/suspension.do?menu_grp=MENU_GRP03&menu_no=236",
            "overseas_ban": "https://www.foodsafetykorea.go.kr/portal/fooddanger/selImport.do?menu_grp=MENU_GRP03&menu_no=467",
            "cosmetics": "https://www.consumer.go.kr",
        },
    }


__all__ = [
    "check_food_recall",
    "check_overseas_food_ban",
    "check_cosmetic_recall",
    "verify_product_safety",
    "today_kst",
    "CATEGORY_LABELS",
]
