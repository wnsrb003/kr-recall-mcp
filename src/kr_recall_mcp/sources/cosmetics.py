"""화장품·생활화학제품 리콜 adapters (two independent registries).

1. 공공데이터포털 15106958 — 식약처 화장품 회수·판매중지
   ``GET https://apis.data.go.kr/1471000/CsmtcsRtrvlSleStpgeInfo/getCsmtcsRtrvlSleStpgeInfo``
   params: serviceKey, pageNo, numOfRows, type=json|xml, ENTP_NAME, ITEM_NAME, DISPS_CONT
   (verified on data.go.kr on 2026-12-09)

2. 소비자24 리콜정보 OpenAPI — 공정위 통합 리콜 (화장품 0206, 생활화학제품 0401, 위생용품 0208)
   ``GET https://www.consumer.go.kr/openapi/recall/contents/index.do``
   params: serviceKey, pageNo, cntPerPage(<=100), cntntsId, productNm, bsnNmNm, …
   Response is XML only (개발가이드 CS002 V2.5, 2024-10-16).

Either provider can be absent; the tool reports which ones answered.
"""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET  # noqa: S405 - parsing trusted government XML
from dataclasses import dataclass

from ..config import Settings
from ..http import HttpClient, UpstreamError
from ..matching import compare
from ..records import Coverage, RecallRecord, today_kst

log = logging.getLogger(__name__)

DATAGOKR_URL = "https://apis.data.go.kr/1471000/CsmtcsRtrvlSleStpgeInfo/getCsmtcsRtrvlSleStpgeInfo"
CONSUMER24_URL = "https://www.consumer.go.kr/openapi/recall/contents/index.do"
DATAGOKR_LABEL = "MFDS 화장품 회수·판매중지 (data.go.kr 15106958)"
CONSUMER24_LABEL = "공정위 소비자24 리콜정보"

# 소비자24 메뉴 ID → our category key
CONSUMER24_MENUS = {
    "cosmetics": ("0206", "화장품"),
    "household_chemical": ("0401", "생활화학제품"),
    "hygiene": ("0208", "위생용품"),
}

DATAGOKR_ERRORS = {
    "20": "공공데이터포털 인증키가 없습니다. DATA_GO_KR_API_KEY를 설정하세요.",
    "30": "등록되지 않은 인증키입니다. DATA_GO_KR_API_KEY와 활용신청 상태를 확인하세요.",
    "22": "일일 요청 한도를 초과했습니다.",
}

CONSUMER24_ERRORS = {
    "30": "해당 조건의 데이터가 없습니다.",
    "40": "요청 파라미터가 올바르지 않습니다.",
    "50": "등록되지 않은 서비스키입니다. 소비자24에서 리콜정보 OpenAPI 활용신청 후 CONSUMER24_API_KEY를 설정하세요.",
    "51": "등록되지 않은 사용자입니다.",
}


@dataclass
class CosmeticsResult:
    records: list[RecallRecord]
    coverages: list[Coverage]

    @property
    def answered(self) -> list[str]:
        return [c.source for c in self.coverages if c.mode != "unavailable"]


class CosmeticsSource:
    def __init__(self, settings: Settings, http: HttpClient) -> None:
        self.settings = settings
        self.http = http

    # ------------------------------------------------------------ provider 1
    async def _datagokr(
        self, *, query: str | None, manufacturer: str | None, rows: int
    ) -> tuple[list[RecallRecord], Coverage]:
        key = self.settings.data_go_kr_api_key
        if self.settings.data_mode == "fixture":
            key = "fixture"
        if not key:
            return [], Coverage(
                source="cosmetics_datagokr",
                mode="unavailable",
                note="DATA_GO_KR_API_KEY 없음 — 화장품 data.go.kr 소스 건너뜀",
            )

        params = {"serviceKey": key, "pageNo": 1, "numOfRows": min(rows, 100), "type": "json"}
        if query:
            params["ITEM_NAME"] = query
        if manufacturer:
            params["ENTP_NAME"] = manufacturer

        payload = await self.http.get_json("cosmetics_datagokr", DATAGOKR_URL, params=params)
        if isinstance(payload, dict) and "OpenAPI_ServiceResponse" in payload:
            header = payload["OpenAPI_ServiceResponse"].get("cmmMsgHeader", {})
            code = str(header.get("returnReasonCode", ""))
            message = DATAGOKR_ERRORS.get(code, header.get("errMsg", "알 수 없는 오류"))
            if code in {"03"}:
                return [], Coverage(source="cosmetics_datagokr", mode="live", records_scanned=0)
            raise UpstreamError("cosmetics_datagokr", message, code=code)

        body = ((payload or {}).get("response") or {}).get("body") or {}
        result_code = str(((payload or {}).get("response") or {}).get("header", {}).get("resultCode", "00"))
        if result_code not in {"00", "03"}:
            message = ((payload or {}).get("response") or {}).get("header", {}).get("resultMsg", "오류")
            raise UpstreamError("cosmetics_datagokr", str(message), code=result_code)

        items = self._datagokr_items(body)
        records: list[RecallRecord] = []
        for item in items:
            record = self._to_datagokr_record(item)
            if query:
                match = compare(query, record.product_name)
                if not match.matched:
                    match = compare(query, record.company, threshold=0.8)
                if not match.matched:
                    continue
                record.match = match.as_dict()
            else:
                record.match = {"matched": True, "score": 1.0, "method": "listing"}
            records.append(record)

        return records, Coverage(
            source="cosmetics_datagokr",
            mode="live",
            records_scanned=len(items),
            complete=len(items) < min(rows, 100),
        )

    @staticmethod
    def _datagokr_items(body: dict) -> list[dict[str, str]]:
        items = body.get("items")
        if not items:
            return []
        item = items.get("item") if isinstance(items, dict) else items
        if isinstance(item, dict):
            return [item]
        if isinstance(item, list):
            return [row for row in item if isinstance(row, dict)]
        return []

    @staticmethod
    def _to_datagokr_record(item: dict[str, str]) -> RecallRecord:
        return RecallRecord(
            source="cosmetics_datagokr",
            source_label=DATAGOKR_LABEL,
            record_id=str(item.get("MAKE_NO", "") or item.get("ITEM_NAME", "")),
            product_name=str(item.get("ITEM_NAME", "")),
            company=str(item.get("ENTP_NAME", "")),
            category="화장품",
            reason=str(item.get("DISPS_CONT", "")),
            lot_or_expiry=" / ".join(part for part in (item.get("MAKE_NO", ""), item.get("VALID_DATE", "")) if part),
            manufacture_date=str(item.get("MAKE_DATE", "")),
            address=str(item.get("ADDR", "")),
            registered_at=str(item.get("RECALL_COMMAND_DATE", "")),
            starts_on=str(item.get("RECALL_COMMAND_DATE", "")),
            ends_on=str(item.get("OPEN_END_DATE", "")),
            detail_url="https://www.data.go.kr/data/15106958/openapi.do",
        )

    # ------------------------------------------------------------ provider 2
    async def _consumer24(
        self,
        *,
        query: str | None,
        manufacturer: str | None,
        categories: tuple[str, ...],
        limit: int,
    ) -> tuple[list[RecallRecord], list[Coverage]]:
        key = self.settings.consumer24_api_key
        if self.settings.data_mode == "fixture":
            key = "fixture"
        records: list[RecallRecord] = []
        coverages: list[Coverage] = []

        for category in categories:
            menu = CONSUMER24_MENUS.get(category)
            if not menu:
                continue
            menu_id, menu_name = menu
            if not key:
                coverages.append(
                    Coverage(
                        source=f"cosmetics_consumer24:{category}",
                        mode="unavailable",
                        note=f"CONSUMER24_API_KEY 없음 — 소비자24 {menu_name} 소스 건너뜀",
                    )
                )
                continue

            params = {
                "serviceKey": key,
                "pageNo": 1,
                "cntPerPage": min(max(limit * 4, 20), 100),
                "cntntsId": menu_id,
            }
            if query:
                params["productNm"] = query
            if manufacturer:
                params["bsnNmNm"] = manufacturer

            xml_text = await self.http.get_text("cosmetics_consumer24", CONSUMER24_URL, params=params)
            try:
                root = ET.fromstring(xml_text)  # noqa: S314 - trusted provider response
            except ET.ParseError as exc:
                raise UpstreamError("cosmetics_consumer24", "응답 XML을 해석할 수 없습니다.") from exc

            code, message, total = self._consumer24_status(root)
            if code not in {"00", "30"}:
                raise UpstreamError(
                    "cosmetics_consumer24",
                    CONSUMER24_ERRORS.get(code, message or code),
                    code=code,
                )

            items = self._consumer24_contents(root)
            for item in items:
                record = self._to_consumer24_record(item, category, menu_name)
                if query:
                    match = compare(query, record.product_name)
                    if not match.matched:
                        match = compare(query, record.company, threshold=0.8)
                    if not match.matched:
                        continue
                    record.match = match.as_dict()
                else:
                    record.match = {"matched": True, "score": 1.0, "method": "listing"}
                records.append(record)

            coverages.append(
                Coverage(
                    source=f"cosmetics_consumer24:{category}",
                    mode="live",
                    records_scanned=len(items),
                    complete=len(items) >= total or len(items) < params["cntPerPage"],
                )
            )
        return records, coverages

    @staticmethod
    def _localname(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    def _consumer24_status(self, root: ET.Element) -> tuple[str, str, int]:
        code, message, total = "00", "", 0
        for element in root.iter():
            name = self._localname(element.tag)
            if name == "code" and element.text and element.text.strip().isdigit():
                code = element.text.strip()
            elif name == "codeMsg" and element.text:
                message = element.text.strip()
            elif name == "allCnt" and element.text and element.text.strip().isdigit():
                total = int(element.text.strip())
        return code, message, total

    def _consumer24_contents(self, root: ET.Element) -> list[dict[str, str]]:
        result: list[dict[str, str]] = []
        for element in root.iter():
            if self._localname(element.tag) != "content":
                continue
            row: dict[str, str] = {}
            for child in element:
                row[self._localname(child.tag)] = (child.text or "").strip()
            if row:
                result.append(row)
        return result

    @classmethod
    def _to_consumer24_record(cls, item: dict[str, str], category: str, menu_name: str) -> RecallRecord:
        images = [url.strip() for url in str(item.get("recallImgUrls", "")).split(",") if url.strip()]
        return RecallRecord(
            source=f"cosmetics_consumer24:{category}",
            source_label=f"{CONSUMER24_LABEL} · {menu_name}",
            record_id=str(item.get("recallSn", "")),
            product_name=str(item.get("productNm", "")),
            company=str(item.get("bsnmNm", "") or item.get("makr", "")),
            category=menu_name,
            reason=str(item.get("injryCauseResult", "") or item.get("shrtcomCn", "")),
            grade=str(item.get("hrmflGrad", "")),
            recall_method=str(item.get("recallProcssInfo", "")),
            lot_or_expiry=str(item.get("mnfcturNoInfo", "") or item.get("distbTmlmtDe", "")),
            manufacture_date=str(item.get("mnfcturPd", "")),
            barcode=str(item.get("stdBrcd", "")),
            report_no=str(item.get("prmisnNo", "")),
            registered_at=str(item.get("recallPublctBgnde", "")),
            starts_on=str(item.get("recallBgnde", "") or item.get("recallPublctBgnde", "")),
            ends_on=str(item.get("recallPublctEndde", "") or item.get("recallEndde", "")),
            image_urls=images,
            detail_url=str(item.get("infoOriginUrl", "")) or "https://www.consumer.go.kr",
            ingredients=str(item.get("aditfield13", "")),
        )

    # --------------------------------------------------------------- public
    async def search(
        self,
        *,
        query: str | None,
        manufacturer: str | None = None,
        categories: tuple[str, ...] = ("cosmetics",),
        limit: int = 5,
    ) -> CosmeticsResult:
        records: list[RecallRecord] = []
        coverages: list[Coverage] = []

        if "cosmetics" in categories:
            dg_records, dg_coverage = await self._datagokr(
                query=query, manufacturer=manufacturer, rows=max(limit * 5, 30)
            )
            records.extend(dg_records)
            coverages.append(dg_coverage)

        c24_records, c24_coverages = await self._consumer24(
            query=query,
            manufacturer=manufacturer,
            categories=tuple(c for c in categories if c in CONSUMER24_MENUS),
            limit=limit,
        )
        records.extend(c24_records)
        coverages.extend(c24_coverages)

        records = self._dedupe(records)
        today = today_kst()
        for record in records:
            active = record.is_active(today)
            record.match = {**record.match, "active": active}

        records.sort(
            key=lambda r: (float(r.match.get("score", 0) or 0), r.registered_at or r.starts_on),
            reverse=True,
        )
        return CosmeticsResult(records=records[:limit], coverages=coverages)

    @staticmethod
    def _dedupe(records: list[RecallRecord]) -> list[RecallRecord]:
        """The same recall can appear in both registries; keep the richer row."""
        kept: list[RecallRecord] = []
        for record in records:
            duplicate_of: RecallRecord | None = None
            for existing in kept:
                if compare(record.product_name, existing.product_name).score < 0.92:
                    continue
                if record.company and existing.company and compare(record.company, existing.company).score < 0.8:
                    continue
                duplicate_of = existing
                break
            if duplicate_of is None:
                kept.append(record)
            elif len(record.to_dict()) > len(duplicate_of.to_dict()):
                kept[kept.index(duplicate_of)] = record
        return kept
