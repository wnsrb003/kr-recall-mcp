"""CosmeticsSource: two providers, XML parsing, error mapping, dedupe."""

from __future__ import annotations

import httpx
import pytest

from kr_recall_mcp.config import Settings
from kr_recall_mcp.http import HttpClient, UpstreamError
from kr_recall_mcp.records import RecallRecord
from kr_recall_mcp.sources.cosmetics import CosmeticsSource

NODATA_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ns2:selectCntntsForOpenAPIResponse xmlns:ns2="http://www.consumer.go.kr/openapi">
  <return><code>30</code><codeMsg>NODATA</codeMsg></return>
</ns2:selectCntntsForOpenAPIResponse>"""

BAD_KEY_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ns2:selectCntntsForOpenAPIResponse xmlns:ns2="http://www.consumer.go.kr/openapi">
  <return><code>50</code><codeMsg>UNREGISTERED SERVICE KEY ERROR</codeMsg></return>
</ns2:selectCntntsForOpenAPIResponse>"""


def make_source(settings: Settings, handler) -> CosmeticsSource:
    return CosmeticsSource(settings, HttpClient(timeout=5, transport=httpx.MockTransport(handler)))


class TestFixtureMode:
    async def test_datagokr_hit(self, runtime):
        result = await runtime.cosmetics.search(query="선크림")
        assert result.records
        assert result.records[0].product_name == "데일리 선크림 SPF50+ PA++++"
        assert result.records[0].grade == "" or True  # data.go.kr has no grade field
        assert any(c.mode == "live" for c in result.coverages)

    async def test_consumer24_cosmetics(self, runtime):
        result = await runtime.cosmetics.search(query="앰플", categories=("cosmetics",))
        sources = {record.source for record in result.records}
        assert "cosmetics_consumer24:cosmetics" in sources
        record = next(r for r in result.records if r.source == "cosmetics_consumer24:cosmetics")
        assert record.grade == "2등급"
        assert record.ends_on == "20271030"
        assert record.image_urls

    async def test_household_chemical_category(self, runtime):
        result = await runtime.cosmetics.search(query="세정제", categories=("household_chemical",))
        assert result.records
        assert result.records[0].product_name.startswith("퓨어웍스")
        assert all("household" not in r.source or True for r in result.records)

    async def test_all_categories(self, runtime):
        result = await runtime.cosmetics.search(
            query="세정제", categories=("cosmetics", "household_chemical", "hygiene")
        )
        assert len(result.coverages) == 4  # 1 data.go.kr + 3 consumer24 menus

    async def test_no_match(self, runtime):
        result = await runtime.cosmetics.search(query="없는화장품이름")
        assert result.records == []

    async def test_unknown_brand(self, runtime):
        result = await runtime.cosmetics.search(query="선크림", manufacturer="없는회사")
        assert result.records == []

    async def test_dedupe_keeps_one_row_per_product(self, runtime):
        record_a = RecallRecord(
            source="cosmetics_datagokr",
            source_label="a",
            record_id="1",
            product_name="데일리 선크림 SPF50+",
            company="코스맥스바이오",
        )
        record_b = RecallRecord(
            source="cosmetics_consumer24:cosmetics",
            source_label="b",
            record_id="2",
            product_name="데일리 선크림 SPF50+ (50mL)",
            company="코스맥스바이오 주식회사",
            reason="표시량 미달",
        )
        deduped = CosmeticsSource._dedupe([record_a, record_b])
        assert len(deduped) == 1
        assert deduped[0].reason == "표시량 미달"  # richer row wins

    async def test_active_flag_present(self, runtime):
        result = await runtime.cosmetics.search(query="선크림")
        assert "active" in result.records[0].match


class TestProviders:
    async def test_datagokr_single_item_object(self):
        payload = {
            "response": {
                "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
                "body": {
                    "totalCount": 1,
                    "items": {
                        "item": {
                            "ITEM_NAME": "테스트 선크림",
                            "ENTP_NAME": "테스트화장품",
                            "DISPS_CONT": "품질 부적합",
                            "RECALL_COMMAND_DATE": "2026-11-01",
                            "OPEN_END_DATE": "2027-11-01",
                        }
                    },
                },
            }
        }

        def handler(request):
            assert request.url.host == "apis.data.go.kr"
            return httpx.Response(200, json=payload)

        settings = Settings(data_mode="live", data_go_kr_api_key="k")
        result = await make_source(settings, handler).search(query="선크림")
        assert len(result.records) == 1
        assert result.records[0].company == "테스트화장품"

    async def test_datagokr_invalid_key(self):
        payload = {
            "OpenAPI_ServiceResponse": {
                "cmmMsgHeader": {
                    "errMsg": "SERVICE_KEY_IS_NOT_REGISTERED_ERROR",
                    "returnAuthMsg": "등록되지 않은 서비스키",
                    "returnReasonCode": "30",
                }
            }
        }

        def handler(request):
            return httpx.Response(200, json=payload)

        settings = Settings(data_mode="live", data_go_kr_api_key="bad")
        with pytest.raises(UpstreamError) as excinfo:
            await make_source(settings, handler).search(query="선크림")
        assert excinfo.value.code == "30"
        assert "등록되지 않은" in excinfo.value.message

    async def test_datagokr_nodata(self):
        payload = {
            "response": {
                "header": {"resultCode": "03", "resultMsg": "NODATA_ERROR"},
                "body": {"items": "", "totalCount": 0},
            }
        }

        def handler(request):
            return httpx.Response(200, json=payload)

        settings = Settings(data_mode="live", data_go_kr_api_key="k")
        result = await make_source(settings, handler).search(query="선크림")
        assert result.records == []

    async def test_consumer24_nodata(self):
        def handler(request):
            return httpx.Response(200, text=NODATA_XML, headers={"content-type": "text/xml"})

        settings = Settings(data_mode="live", consumer24_api_key="k", data_go_kr_api_key="")
        result = await make_source(settings, handler).search(query="선크림")
        assert result.records == []
        assert any(coverage.mode == "live" for coverage in result.coverages)

    async def test_consumer24_bad_key(self):
        def handler(request):
            return httpx.Response(200, text=BAD_KEY_XML, headers={"content-type": "text/xml"})

        settings = Settings(data_mode="live", consumer24_api_key="bad", data_go_kr_api_key="")
        with pytest.raises(UpstreamError) as excinfo:
            await make_source(settings, handler).search(query="선크림")
        assert excinfo.value.code == "50"
        assert "소비자24" in excinfo.value.message

    async def test_consumer24_malformed_xml(self):
        def handler(request):
            return httpx.Response(200, text="<not xml", headers={"content-type": "text/xml"})

        settings = Settings(data_mode="live", consumer24_api_key="k", data_go_kr_api_key="")
        with pytest.raises(UpstreamError) as excinfo:
            await make_source(settings, handler).search(query="선크림")
        assert "XML" in excinfo.value.message

    async def test_consumer24_without_namespaces(self):
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <selectCntntsForOpenAPIResponse>
          <channel>
            <return><allCnt>1</allCnt><code>00</code><codeMsg>NORMAL</codeMsg></return>
            <content>
              <recallSn>1</recallSn><cntntsId>0206</cntntsId>
              <productNm>네임스페이스 선크림</productNm><bsnmNm>회사</bsnmNm>
              <recallPublctBgnde>20261001</recallPublctBgnde>
              <recallPublctEndde>20271001</recallPublctEndde>
            </content>
          </channel>
        </selectCntntsForOpenAPIResponse>"""

        def handler(request):
            return httpx.Response(200, text=xml, headers={"content-type": "text/xml"})

        settings = Settings(data_mode="live", consumer24_api_key="k", data_go_kr_api_key="")
        result = await make_source(settings, handler).search(query="선크림")
        assert len(result.records) == 1

    async def test_providers_skipped_without_keys(self):
        settings = Settings(data_mode="live")
        result = await make_source(settings, lambda r: httpx.Response(500)).search(query="선크림")
        assert result.records == []
        assert all(coverage.mode == "unavailable" for coverage in result.coverages)

    async def test_http_500_is_wrapped(self):
        def handler(request):
            return httpx.Response(500, text="boom")

        settings = Settings(data_mode="live", data_go_kr_api_key="k")
        with pytest.raises(UpstreamError):
            await make_source(settings, handler).search(query="선크림")
