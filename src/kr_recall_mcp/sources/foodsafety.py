"""식품안전나라 OpenAPI adapters.

Verified against the live service on 2026-12-09:

* ``I0490``  식품 회수·판매중지  (https://openapi.foodsafetykorea.go.kr/api/{KEY}/I0490/json/{start}/{end})
  - server-side filters: ``CRET_DTM`` (single YYYYMMDD), ``PRDLST_REPORT_NO``,
    ``CHNG_DT`` (incremental, max 7 days). No product-name filter exists, so a
    name/barcode search reads the newest pages and matches locally.
  - rows are newest-first; ``endIdx - startIdx + 1 <= 1000``.
* ``I2715``  해외직구 위해식품 차단  (…/I2715/json/{start}/{end})
  - server-side filters: ``PRDT_NM``, ``MUFC_NM``, ``MUFC_CNTRY_NM``,
    ``INGR_NM_LST``, ``CRET_DTM``, ``LAST_UPDT_DTM``.

Error envelope (HTTP 200): ``{"I0490": {"total_count": "", "RESULT": {"CODE": "INFO-100", "MSG": "…"}}}``
"""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import quote

from ..cache import TTLCache
from ..config import Settings
from ..http import HttpClient, UpstreamError
from ..matching import barcode_match, compare, normalize
from ..records import Coverage, RecallRecord, parse_date, today_kst

log = logging.getLogger(__name__)

BASE_URL = "https://openapi.foodsafetykorea.go.kr/api/{key}/{service}/json/{start}/{end}"
FOOD_RECALL_SERVICE = "I0490"
OVERSEAS_BAN_SERVICE = "I2715"

SOURCE_LABEL_FOOD = "MFDS 식품안전나라 · 식품 회수·판매중지"
SOURCE_LABEL_BAN = "MFDS 식품안전나라 · 해외직구 위해식품 차단"

FRIENDLY_ERRORS = {
    "INFO-100": "식품안전나라 인증키가 유효하지 않습니다. FOODSAFETY_API_KEY 값을 확인하세요.",
    "INFO-110": "이 인증키로 해당 OpenAPI 활용신청이 되어 있지 않습니다. 식품안전나라에서 서비스를 신청하세요.",
    "INFO-200": "해당 조건의 데이터가 없습니다.",
    "INFO-300": "일일 호출 한도를 초과했습니다.",
    "INFO-310": "샘플 키로는 더 이상 호출할 수 없습니다.",
    "INFO-320": "증분 파라미터 없이 1시간 100회 제한을 초과했습니다.",
    "ERROR-310": "존재하지 않는 서비스입니다.",
    "ERROR-503": "06~19시에는 인증키당 300회까지만 호출할 수 있습니다. 잠시 후 다시 시도하세요.",
}


def _split_urls(value: str) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


class FoodSafetySource:
    """Read-only client for the two foodsafetykorea services we expose."""

    def __init__(self, settings: Settings, http: HttpClient, cache: TTLCache | None = None) -> None:
        self.settings = settings
        self.http = http
        self.cache = cache or TTLCache()
        self._lock = asyncio.Lock()

    @property
    def data_mode(self) -> str:
        if self.settings.data_mode == "fixture":
            return "fixture"
        return "demo" if self.settings.demo_mode else "live"

    # ------------------------------------------------------------------ HTTP
    async def _page(
        self,
        service: str,
        start: int,
        end: int,
        params: dict[str, str] | None = None,
    ) -> tuple[int, list[dict[str, str]]]:
        key = self.settings.effective_foodsafety_key
        if not key:
            raise UpstreamError("foodsafety", "FOODSAFETY_API_KEY 가 설정되지 않았습니다.", code="NO_KEY")
        url = BASE_URL.format(key=key, service=service, start=start, end=end)
        # foodsafetykorea takes filters as extra PATH segments: /1/1000/PRDT_NM=값
        for name, value in (params or {}).items():
            if value:
                url += f"/{name}={quote(str(value), safe='')}"
        payload = await self.http.get_json("foodsafety", url)
        block = payload.get(service) if isinstance(payload, dict) else None
        if not isinstance(block, dict):
            raise UpstreamError("foodsafety", "예상과 다른 응답 형식입니다.", code="BAD_PAYLOAD")
        result = block.get("RESULT") or {}
        code = str(result.get("CODE") or "")
        if code and code != "INFO-000":
            message = FRIENDLY_ERRORS.get(code, str(result.get("MSG") or code))
            if code == "INFO-200":
                return 0, []
            raise UpstreamError("foodsafety", message, code=code)
        total = int(str(block.get("total_count") or 0) or 0)
        rows = block.get("row") or []
        if isinstance(rows, dict):
            rows = [rows]
        return total, [row for row in rows if isinstance(row, dict)]

    # -------------------------------------------------------------- snapshot
    async def _food_snapshot(self, lookback_days: int) -> tuple[list[dict[str, str]], Coverage]:
        """Newest-first slice of the food recall registry, cached for the TTL."""
        cache_key = f"i0490:{lookback_days}:{self.settings.effective_foodsafety_key}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            rows, coverage = cached
            return rows, Coverage(**{**coverage.__dict__})

        async with self._lock:
            cached = self.cache.get(cache_key)
            if cached is not None:
                rows, coverage = cached
                return rows, Coverage(**{**coverage.__dict__})

            cutoff = today_kst().toordinal() - lookback_days
            page_size = self.settings.page_size
            max_pages = 1 if self.settings.demo_mode else self.settings.max_scan_pages
            rows: list[dict[str, str]] = []
            start = 1
            pages = 0
            complete = False
            while pages < max_pages:
                total, batch = await self._page(FOOD_RECALL_SERVICE, start, start + page_size - 1)
                pages += 1
                if not batch:
                    complete = True
                    break
                rows.extend(batch)
                oldest = parse_date(batch[-1].get("CRET_DTM"))
                if oldest is not None and oldest.toordinal() < cutoff:
                    complete = True
                    break
                if len(batch) < page_size:
                    complete = not self.settings.demo_mode
                    break
                start += len(batch)
                if total and start > total:
                    complete = True
                    break

            oldest_seen = ""
            for row in reversed(rows):
                parsed = parse_date(row.get("CRET_DTM"))
                if parsed is not None:
                    oldest_seen = parsed.isoformat()
                    break

            coverage = Coverage(
                source="food_recall",
                mode=self.data_mode,
                records_scanned=len(rows),
                window_days=lookback_days,
                oldest_record=oldest_seen,
                complete=complete,
                note=(
                    "샘플 키 모드: 최신 5건만 조회됩니다. FOODSAFETY_API_KEY를 설정하면 전체 기간을 조회합니다."
                    if self.settings.demo_mode
                    else ""
                ),
            )
            self.cache.set(cache_key, (rows, coverage), self.settings.cache_ttl_seconds)
            return rows, Coverage(**{**coverage.__dict__})

    # ----------------------------------------------------------------- tools
    async def search_food_recalls(
        self,
        *,
        query: str | None = None,
        barcode: str | None = None,
        manufacturer: str | None = None,
        report_no: str | None = None,
        lookback_days: int | None = None,
        limit: int = 5,
    ) -> tuple[list[RecallRecord], Coverage]:
        days = lookback_days or self.settings.lookback_days

        if report_no:
            _, rows = await self._page(FOOD_RECALL_SERVICE, 1, 1000, params={"PRDLST_REPORT_NO": report_no})
            coverage = Coverage(
                source="food_recall",
                mode=self.data_mode,
                records_scanned=len(rows),
                note="품목제조보고번호로 서버에서 직접 조회했습니다.",
            )
            records = [
                self._to_food_record(row, {"matched": True, "score": 1.0, "method": "report_no"}) for row in rows
            ]
            return records[:limit], coverage

        rows, coverage = await self._food_snapshot(days)

        scored: list[tuple[float, RecallRecord]] = []
        for row in rows:
            if barcode and barcode_match([barcode], row.get("BRCDNO", "")):
                match = {"matched": True, "score": 1.0, "method": "barcode"}
            elif query:
                name = compare(query, row.get("PRDTNM", ""))
                lookup = name
                if not name.matched:
                    # A shopper may type the brand instead of the product name.
                    lookup = compare(query, row.get("BSSHNM", ""), threshold=0.8)
                if not lookup.matched:
                    continue
                match = lookup.as_dict()
            else:
                continue

            if manufacturer:
                brand = compare(manufacturer, row.get("BSSHNM", ""), threshold=0.6)
                if not brand.matched and not brand.score:
                    continue
                if brand.matched:
                    match = {**match, "manufacturer": brand.as_dict()}

            record = self._to_food_record(row, match)
            scored.append((float(match.get("score", 0.0)), record))

        scored.sort(key=lambda item: (item[0], item[1].registered_at), reverse=True)
        return [record for _, record in scored[:limit]], coverage

    async def search_overseas_bans(
        self,
        *,
        product_name: str | None = None,
        manufacturer: str | None = None,
        country: str | None = None,
        ingredient: str | None = None,
        active_only: bool = True,
        limit: int = 10,
    ) -> tuple[list[RecallRecord], Coverage]:
        params: dict[str, str] = {}
        if product_name:
            params["PRDT_NM"] = product_name
        if manufacturer:
            params["MUFC_NM"] = manufacturer
        if country:
            params["MUFC_CNTRY_NM"] = country
        if ingredient:
            params["INGR_NM_LST"] = ingredient

        requested = max(limit * 3, 30)
        total, rows = await self._page(OVERSEAS_BAN_SERVICE, 1, min(1000, requested), params=params)

        today = today_kst()
        records: list[RecallRecord] = []
        dropped = 0
        for row in rows:
            score, method = self._ban_row_score(row, product_name, manufacturer, country, ingredient)
            if score is None:
                # The registry filter is a loose substring match (and the demo key
                # ignores it), so every row is verified locally before it is reported.
                dropped += 1
                continue
            record = self._to_ban_record(row)
            record.match = {"matched": True, "score": score, "method": method}
            if active_only and record.is_active(today) is False:
                continue
            records.append(record)
        records.sort(key=lambda r: r.registered_at or r.starts_on, reverse=True)

        note_parts = []
        if total:
            note_parts.append(f"서버 필터 조회 결과 {total}건 중 {len(rows)}건 확인")
        if dropped:
            note_parts.append(f"이름이 일치하지 않는 {dropped}건 제외")
        coverage = Coverage(
            source="overseas_food_ban",
            mode=self.data_mode,
            records_scanned=len(rows),
            complete=len(rows) >= total or len(rows) < requested,
            note=" · ".join(note_parts),
        )
        return records[:limit], coverage

    @staticmethod
    def _ban_row_score(
        row: dict[str, str],
        product_name: str | None,
        manufacturer: str | None,
        country: str | None,
        ingredient: str | None,
    ) -> tuple[float | None, str]:
        """Return (score, method) when the row satisfies every given criterion."""
        scores: list[float] = []
        methods: list[str] = []

        if product_name:
            name = compare(product_name, row.get("PRDT_NM", ""))
            if not name.matched:
                name = compare(product_name, row.get("MUFC_NM", ""), threshold=0.8)
            if not name.matched:
                return None, "none"
            scores.append(name.score)
            methods.append(f"name:{name.method}")

        if manufacturer:
            maker = compare(manufacturer, row.get("MUFC_NM", ""), threshold=0.7)
            if not maker.matched:
                return None, "none"
            scores.append(maker.score)
            methods.append(f"manufacturer:{maker.method}")

        if country:
            target = normalize(country)
            if target not in normalize(row.get("MUFC_CNTRY_NM", "")):
                return None, "none"
            scores.append(1.0)
            methods.append("country")

        if ingredient:
            ingr = compare(ingredient, row.get("INGR_NM_LST", ""), threshold=0.75)
            if not ingr.matched:
                return None, "none"
            scores.append(ingr.score)
            methods.append(f"ingredient:{ingr.method}")

        if not scores:
            return 1.0, "listing"
        return min(scores), "+".join(methods)

    # ------------------------------------------------------------- mapping
    @staticmethod
    def _to_food_record(row: dict[str, str], match: dict[str, object]) -> RecallRecord:
        return RecallRecord(
            source="food_recall",
            source_label=SOURCE_LABEL_FOOD,
            record_id=row.get("RTRVLDSUSE_SEQ", ""),
            product_name=row.get("PRDTNM", ""),
            company=row.get("BSSHNM", ""),
            category=row.get("PRDLST_CD_NM", "") or row.get("PRDLST_TYPE", ""),
            reason=row.get("RTRVLPRVNS", ""),
            grade=row.get("RTRVL_GRDCD_NM", ""),
            recall_method=row.get("RTRVLPLANDOC_RTRVLMTHD", ""),
            lot_or_expiry=row.get("DISTBTMLMT", ""),
            manufacture_date=row.get("MNFDT", ""),
            barcode=row.get("BRCDNO", ""),
            report_no=row.get("PRDLST_REPORT_NO", ""),
            address=row.get("ADDR", ""),
            phone=row.get("TELNO", ""),
            registered_at=row.get("CRET_DTM", ""),
            image_urls=_split_urls(row.get("IMG_FILE_PATH", "")),
            detail_url="https://www.foodsafetykorea.go.kr/portal/fooddanger/suspension.do?menu_grp=MENU_GRP03&menu_no=236",
            match=match,
        )

    @staticmethod
    def _to_ban_record(row: dict[str, str]) -> RecallRecord:
        starts = row.get("STT_YMD", "")
        ends = row.get("END_YMD", "")
        return RecallRecord(
            source="overseas_food_ban",
            source_label=SOURCE_LABEL_BAN,
            record_id=row.get("SELF_IMPORT_SEQ", ""),
            product_name=row.get("PRDT_NM", ""),
            company=row.get("MUFC_NM", ""),
            origin_country=row.get("MUFC_CNTRY_NM", ""),
            ingredients=row.get("INGR_NM_LST", ""),
            barcode=row.get("BARCD_CTN", ""),
            registered_at=row.get("CRET_DTM", ""),
            starts_on=starts,
            ends_on="" if ends in {"99991231", ""} else ends,
            image_urls=_split_urls(row.get("IMAGE_URL", "")),
            detail_url="https://www.foodsafetykorea.go.kr/portal/fooddanger/selImport.do?menu_grp=MENU_GRP03&menu_no=467",
            match={"matched": True, "score": 1.0, "method": "server_filter"},
        )
