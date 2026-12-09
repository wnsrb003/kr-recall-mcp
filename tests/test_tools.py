"""Tool-level behaviour: envelopes, verdicts, validation and aggregation."""

from __future__ import annotations

import httpx
import pytest

from kr_recall_mcp.config import Settings
from kr_recall_mcp.deps import build_runtime, set_runtime
from kr_recall_mcp.tools import (
    check_cosmetic_recall,
    check_food_recall,
    check_overseas_food_ban,
    verify_product_safety,
)

ENVELOPE_KEYS = {
    "tool",
    "query",
    "verdict",
    "found",
    "risk_level",
    "match_count",
    "matches",
    "coverage",
    "sources",
    "summary",
    "summary_ko",
    "next_steps",
    "disclaimer",
    "as_of",
}


class TestFoodRecallTool:
    async def test_found(self, runtime):
        result = await check_food_recall(query="브로콜리")
        assert result.keys() >= ENVELOPE_KEYS
        assert result["verdict"] == "recall_found"
        assert result["found"] is True
        assert result["risk_level"] == "high"
        assert result["matches"][0]["product_name"].startswith("냉동 브로콜리믹스")
        assert "회수" in result["summary_ko"]
        assert result["coverage"][0]["records_scanned"] == 5

    async def test_no_match(self, runtime):
        result = await check_food_recall(query="전혀없는과자이름")
        assert result["verdict"] == "no_match"
        assert result["risk_level"] == "low"
        assert result["matches"] == []
        assert result["next_steps"]

    async def test_barcode_only(self, runtime):
        result = await check_food_recall(barcode="880-0291-930008")
        assert result["found"] is True
        assert result["matches"][0]["match"]["method"] == "barcode"

    async def test_report_no(self, runtime):
        result = await check_food_recall(report_no="2022044234212")
        assert result["match_count"] == 1

    async def test_recent_years_scales_window(self, runtime):
        result = await check_food_recall(query="된장", recent_years=1)
        assert result["coverage"][0]["window_days"] == 365

    async def test_limit(self, runtime):
        result = await check_food_recall(query="제품", limit=2)
        assert result["match_count"] <= 2

    async def test_requires_input(self, runtime):
        with pytest.raises(ValueError):
            await check_food_recall()

    async def test_rejects_short_barcode(self, runtime):
        with pytest.raises(ValueError):
            await check_food_recall(barcode="123")

    async def test_rejects_barcode_without_digits(self, runtime):
        with pytest.raises(ValueError):
            await check_food_recall(barcode="abcdefghij")

    async def test_whitespace_normalized(self, runtime):
        result = await check_food_recall(query="  냉동   브로콜리믹스  ")
        assert result["query"]["product_name"] == "냉동 브로콜리믹스"
        assert result["found"] is True

    async def test_upstream_failure_becomes_unavailable(self, fixture_settings):
        def handler(request):
            return httpx.Response(
                200,
                json={"I0490": {"total_count": "", "RESULT": {"CODE": "INFO-100", "MSG": "bad key"}}},
            )

        rt = build_runtime(
            Settings(data_mode="live", foodsafety_api_key="bad"),
            transport=httpx.MockTransport(handler),
        )
        set_runtime(rt)
        try:
            result = await check_food_recall(query="브로콜리")
        finally:
            set_runtime(None)
            await rt.aclose()
        assert result["verdict"] == "unavailable"
        assert result["coverage"][0]["data_mode"] == "unavailable"
        assert "INFO-100" in result["coverage"][0]["note"]


class TestOverseasBanTool:
    async def test_found_by_name(self, runtime):
        result = await check_overseas_food_ban(product_name="GLOWING GODDESS")
        assert result["verdict"] == "recall_found"
        assert result["matches"][0]["origin_country"]

    async def test_not_found(self, runtime):
        result = await check_overseas_food_ban(product_name="완전히없는직구제품")
        assert result["verdict"] == "no_match"

    async def test_requires_input(self, runtime):
        with pytest.raises(ValueError):
            await check_overseas_food_ban()


class TestCosmeticRecallTool:
    async def test_cosmetics_found(self, runtime):
        result = await check_cosmetic_recall(query="선크림")
        assert result["verdict"] == "recall_found"
        assert result["matches"][0]["product_name"] == "데일리 선크림 SPF50+ PA++++"

    async def test_household_category(self, runtime):
        result = await check_cosmetic_recall(query="세정제", category="household_chemical")
        assert result["found"] is True
        assert result["query"]["category"] == "household_chemical"

    async def test_all_categories(self, runtime):
        result = await check_cosmetic_recall(query="세정제", category="all")
        assert len(result["coverage"]) == 4

    async def test_no_match(self, runtime):
        result = await check_cosmetic_recall(query="없는립밤")
        assert result["verdict"] == "no_match"

    async def test_requires_query(self, runtime):
        with pytest.raises(ValueError):
            await check_cosmetic_recall(query="  ")

    async def test_invalid_category(self, runtime):
        with pytest.raises(ValueError):
            await check_cosmetic_recall(query="선크림", category="food")


class TestVerifyProductSafety:
    async def test_aggregates_all_registries(self, runtime):
        result = await verify_product_safety(product_name="선크림")
        assert result["found"] is True
        assert result["verdict"] == "recall_found"
        assert len(result["evidence"]) == 3
        tools = {check["tool"] for check in result["evidence"]}
        assert tools == {"check_food_recall", "check_cosmetic_recall", "check_overseas_food_ban"}
        assert any(match["checked_by"] == "check_cosmetic_recall" for match in result["matches"])

    async def test_no_match_when_all_answer(self, runtime):
        result = await verify_product_safety(product_name="무해한테스트제품")
        assert result["verdict"] == "no_match"
        assert result["risk_level"] == "low"

    async def test_food_only_scope(self, runtime):
        result = await verify_product_safety(product_name="브로콜리", category="food")
        assert [check["tool"] for check in result["evidence"]] == ["check_food_recall"]
        assert result["found"] is True

    async def test_unavailable_when_no_keys(self):
        rt = build_runtime(Settings(data_mode="live"), transport=httpx.MockTransport(lambda r: httpx.Response(500)))
        set_runtime(rt)
        try:
            result = await verify_product_safety(product_name="선크림")
        finally:
            set_runtime(None)
            await rt.aclose()
        assert result["verdict"] == "unavailable"
        assert result["risk_level"] == "unknown"

    async def test_partial_when_one_source_fails(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "openapi.foodsafetykorea.go.kr":
                return httpx.Response(
                    200,
                    json={"I0490": {"total_count": "", "RESULT": {"CODE": "INFO-100", "MSG": "bad"}}},
                )
            if request.url.host == "apis.data.go.kr":
                return httpx.Response(
                    200,
                    json={
                        "response": {
                            "header": {"resultCode": "00"},
                            "body": {"items": {"item": []}, "totalCount": 0},
                        }
                    },
                )
            return httpx.Response(200, text="<x/>", headers={"content-type": "text/xml"})

        rt = build_runtime(
            Settings(
                data_mode="live",
                foodsafety_api_key="bad",
                data_go_kr_api_key="k",
                consumer24_api_key="k",
            ),
            transport=httpx.MockTransport(handler),
        )
        set_runtime(rt)
        try:
            result = await verify_product_safety(product_name="선크림")
        finally:
            set_runtime(None)
            await rt.aclose()
        assert result["verdict"] == "partial"
        assert result["risk_level"] == "unknown"
        food = next(check for check in result["evidence"] if check["tool"] == "check_food_recall")
        assert food["verdict"] == "unavailable"
        assert food["error"]

    async def test_requires_product_name(self, runtime):
        with pytest.raises(ValueError):
            await verify_product_safety(product_name="   ")

    async def test_matches_carry_checked_by(self, runtime):
        result = await verify_product_safety(product_name="세정제")
        assert all("checked_by" in match for match in result["matches"])
