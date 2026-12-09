"""FoodSafetySource: parsing, paging, error mapping, matching."""

from __future__ import annotations

import json

import httpx
import pytest

from kr_recall_mcp.config import Settings
from kr_recall_mcp.http import HttpClient, UpstreamError
from kr_recall_mcp.sources.foodsafety import FoodSafetySource


def make_source(settings: Settings, handler) -> FoodSafetySource:
    return FoodSafetySource(settings, HttpClient(timeout=5, transport=httpx.MockTransport(handler)))


def i0490(rows, total=None):
    payload = {
        "I0490": {
            "total_count": str(total if total is not None else len(rows)),
            "row": rows,
            "RESULT": {"MSG": "정상처리되었습니다.", "CODE": "INFO-000"},
        }
    }
    return httpx.Response(200, json=payload)


def row(name, created, seq="1", barcode="", maker="테스트식품", report="2020012345678"):
    return {
        "PRDTNM": name,
        "CRET_DTM": created,
        "RTRVLDSUSE_SEQ": seq,
        "BRCDNO": barcode,
        "BSSHNM": maker,
        "RTRVLPRVNS": "세균수 기준 규격 부적합",
        "RTRVL_GRDCD_NM": "2등급",
        "PRDLST_REPORT_NO": report,
        "PRDLST_CD_NM": "과자",
        "DISTBTMLMT": "(소비기한) 2027-01-01",
        "IMG_FILE_PATH": "http://example.test/a.jpg, http://example.test/b.jpg",
    }


class TestFixtureMode:
    async def test_finds_recall_by_name(self, runtime, fixture_settings):
        records, coverage = await runtime.foodsafety.search_food_recalls(query="브로콜리")
        assert records
        assert records[0].product_name.startswith("냉동 브로콜리믹스")
        assert records[0].match["method"] in {"substring", "tokens", "exact"}
        assert coverage.mode == "fixture"
        assert coverage.records_scanned == 5

    async def test_finds_recall_by_barcode(self, runtime):
        records, _ = await runtime.foodsafety.search_food_recalls(barcode="8809802601802")
        assert records and records[0].match["method"] == "barcode"

    async def test_barcode_absent(self, runtime):
        records, _ = await runtime.foodsafety.search_food_recalls(barcode="8800000000000")
        assert records == []

    async def test_report_number_lookup(self, runtime):
        records, coverage = await runtime.foodsafety.search_food_recalls(report_no="2022044234212")
        assert len(records) == 1
        assert "품목제조보고번호" in coverage.note

    async def test_unknown_product(self, runtime):
        records, _ = await runtime.foodsafety.search_food_recalls(query="없는제품이름")
        assert records == []

    async def test_manufacturer_filter(self, runtime):
        records, _ = await runtime.foodsafety.search_food_recalls(query="된장", manufacturer="삼한식품")
        assert len(records) == 1

    async def test_overseas_ban_fixture(self, runtime):
        records, coverage = await runtime.foodsafety.search_overseas_bans(product_name="Taoters")
        assert len(records) == 1
        assert records[0].origin_country == "미국"
        assert records[0].ingredients

    async def test_overseas_ban_active_filter(self, runtime):
        records, _ = await runtime.foodsafety.search_overseas_bans(active_only=True)
        assert all(record.is_active() is not False for record in records)

    async def test_image_urls_split(self, runtime):
        records, _ = await runtime.foodsafety.search_food_recalls(query="묵은지")
        assert len(records[0].image_urls) == 2


class TestPaging:
    async def test_stops_when_older_than_window(self):
        calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request.url.path)
            if "/1/" in request.url.path:
                return i0490(
                    [
                        row("신제품", "2026-12-08 10:00:00.000000", "1"),
                        row("신제품2", "2026-12-01 10:00:00.000000", "2"),
                    ],
                    total=10,
                )
            return i0490([row("옛제품", "2020-01-01 10:00:00.000000", "3")], total=10)

        settings = Settings(
            data_mode="live",
            foodsafety_api_key="test-key",
            page_size=2,
            max_scan_pages=5,
            lookback_days=60,
        )
        records, coverage = await make_source(settings, handler).search_food_recalls(query="제품")
        assert coverage.records_scanned == 3
        assert coverage.complete is True
        assert len(calls) == 2

    async def test_reports_incomplete_when_page_cap_hit(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return i0490(
                [
                    row("신제품", "2026-12-08 10:00:00.000000", "1"),
                    row("신제품2", "2026-12-07 10:00:00.000000", "2"),
                ],
                total=100,
            )

        settings = Settings(
            data_mode="live",
            foodsafety_api_key="test-key",
            page_size=2,
            max_scan_pages=2,
            lookback_days=3650,
        )
        _, coverage = await make_source(settings, handler).search_food_recalls(query="제품")
        assert coverage.records_scanned == 4
        assert coverage.complete is False

    async def test_snapshot_is_cached(self):
        calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request.url.path)
            return i0490([row("제품", "2026-12-08 10:00:00.000000", "1")], total=1)

        settings = Settings(data_mode="live", foodsafety_api_key="test-key", page_size=1000)
        source = make_source(settings, handler)
        await source.search_food_recalls(query="제품")
        await source.search_food_recalls(query="제품")
        assert len(calls) == 1

    async def test_repeat_rows_do_not_loop_forever(self):
        """The public sample key returns the same 5 rows for every page."""

        def handler(request: httpx.Request) -> httpx.Response:
            rows = [row("제품", "2026-12-08 10:00:00.000000", str(i)) for i in range(5)]
            return i0490(rows, total=397)

        settings = Settings(data_mode="demo", page_size=1000, max_scan_pages=6)
        _, coverage = await make_source(settings, handler).search_food_recalls(query="제품")
        assert coverage.mode == "demo"
        assert coverage.records_scanned == 5
        assert coverage.complete is False
        assert "샘플 키" in coverage.note


class TestErrors:
    async def test_invalid_key_maps_to_friendly_message(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "I0490": {
                        "total_count": "",
                        "RESULT": {"MSG": "인증키 오류", "CODE": "INFO-100"},
                    }
                },
            )

        settings = Settings(data_mode="live", foodsafety_api_key="bad")
        with pytest.raises(UpstreamError) as excinfo:
            await make_source(settings, handler).search_food_recalls(query="제품")
        assert excinfo.value.code == "INFO-100"
        assert "인증키" in excinfo.value.message

    async def test_no_data_is_not_an_error(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "I0490": {
                        "total_count": "0",
                        "RESULT": {"MSG": "데이터 없음", "CODE": "INFO-200"},
                    }
                },
            )

        settings = Settings(data_mode="live", foodsafety_api_key="k")
        records, coverage = await make_source(settings, handler).search_food_recalls(query="제품")
        assert records == []
        assert coverage.records_scanned == 0

    async def test_missing_key_is_reported(self):
        settings = Settings(data_mode="live")
        source = FoodSafetySource(settings, HttpClient(transport=httpx.MockTransport(lambda r: httpx.Response(200))))
        with pytest.raises(UpstreamError) as excinfo:
            await source.search_food_recalls(query="제품")
        assert excinfo.value.code == "NO_KEY"

    async def test_server_error_retries_then_raises(self):
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            return httpx.Response(500, text="boom")

        settings = Settings(data_mode="live", foodsafety_api_key="k")
        with pytest.raises(UpstreamError):
            await make_source(settings, handler).search_food_recalls(query="제품")
        assert calls["n"] == 3  # initial + 2 retries

    async def test_non_json_body(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="<html>maintenance</html>")

        settings = Settings(data_mode="live", foodsafety_api_key="k")
        with pytest.raises(UpstreamError) as excinfo:
            await make_source(settings, handler).search_food_recalls(query="제품")
        assert "JSON" in excinfo.value.message

    async def test_unexpected_envelope(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"unexpected": {}})

        settings = Settings(data_mode="live", foodsafety_api_key="k")
        with pytest.raises(UpstreamError) as excinfo:
            await make_source(settings, handler).search_food_recalls(query="제품")
        assert excinfo.value.code == "BAD_PAYLOAD"

    async def test_single_row_object_is_wrapped(self):
        def handler(request: httpx.Request) -> httpx.Response:
            payload = {
                "I0490": {
                    "total_count": "1",
                    "row": row("단일제품", "2026-12-08 10:00:00.000000", "9"),
                    "RESULT": {"MSG": "정상", "CODE": "INFO-000"},
                }
            }
            return httpx.Response(200, json=payload)

        settings = Settings(data_mode="live", foodsafety_api_key="k")
        records, _ = await make_source(settings, handler).search_food_recalls(query="단일제품")
        assert len(records) == 1
        assert json.loads(json.dumps(records[0].to_dict()))["product_name"] == "단일제품"
