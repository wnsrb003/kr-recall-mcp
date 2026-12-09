"""Server wiring: tool registry, schemas, in-memory MCP calls, health endpoint."""

from __future__ import annotations

import httpx
import pytest
from fastmcp import Client

from kr_recall_mcp import server as server_module
from kr_recall_mcp.server import mcp

EXPECTED_TOOLS = {
    "check_food_recall",
    "check_overseas_food_ban",
    "check_cosmetic_recall",
    "verify_product_safety",
}


@pytest.fixture
async def client(runtime):
    async with Client(mcp) as mcp_client:
        yield mcp_client


class TestRegistry:
    async def test_lists_all_tools(self, client):
        tools = await client.list_tools()
        assert {tool.name for tool in tools} == EXPECTED_TOOLS

    async def test_titles_and_descriptions_are_bilingual(self, client):
        tools = {tool.name: tool for tool in await client.list_tools()}
        for name, tool in tools.items():
            assert tool.description, name
            # Every description carries the Korean tool name in parentheses or Hangul prose.
            assert any("\uac00" <= char <= "\ud7a3" for char in tool.description), name
            assert tool.title, name

    async def test_tools_are_marked_read_only(self, client):
        for tool in await client.list_tools():
            assert tool.annotations is not None
            assert tool.annotations.readOnlyHint is True

    async def test_input_schemas_are_objects(self, client):
        for tool in await client.list_tools():
            assert tool.inputSchema["type"] == "object"
            assert "properties" in tool.inputSchema

    async def test_verify_schema_documents_category_enum(self, client):
        tool = next(tool for tool in await client.list_tools() if tool.name == "verify_product_safety")
        schema = tool.inputSchema["properties"]["category"]
        assert set(schema.get("enum", schema.get("anyOf", [{}])[0].get("enum", []))) >= {
            "auto",
            "food",
        }


class TestInMemoryCalls:
    async def test_food_recall_call(self, client):
        result = await client.call_tool("check_food_recall", {"query": "브로콜리"})
        assert result.data["verdict"] == "recall_found"
        assert result.data["matches"][0]["product_name"]

    async def test_verify_call(self, client):
        result = await client.call_tool("verify_product_safety", {"product_name": "선크림"})
        assert result.data["found"] is True
        assert len(result.data["evidence"]) == 3

    async def test_validation_error_surfaces_to_client(self, client):
        result = await client.call_tool("check_food_recall", {}, raise_on_error=False)
        assert result.is_error

    async def test_unknown_product(self, client):
        result = await client.call_tool("check_cosmetic_recall", {"query": "없는제품"})
        assert result.data["verdict"] == "no_match"


class TestHttpSurface:
    @pytest.fixture
    def app(self):
        return mcp.http_app()

    async def test_health(self, app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            response = await http.get("/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "healthy"
        assert body["service"] == "kr-recall-mcp"
        assert "sources" in body

    async def test_server_card(self, app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            response = await http.get("/.well-known/mcp/server-card.json")
        assert response.status_code == 200
        card = response.json()
        assert card["serverInfo"]["name"] == "kr-recall-mcp"
        assert {tool["name"] for tool in card["tools"]} == EXPECTED_TOOLS

    async def test_root(self, app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            response = await http.get("/")
        assert response.status_code == 200
        assert "mcp_endpoint" in response.json()


class TestConfigReporting:
    def test_source_status_fixture_mode(self):
        from kr_recall_mcp.config import Settings

        status = Settings(data_mode="fixture").source_status()
        assert set(status.values()) == {"fixture"}

    def test_source_status_auto_without_keys_reports_demo(self):
        from kr_recall_mcp.config import Settings

        status = Settings(data_mode="auto").source_status()
        assert status["food_recall"] == "demo"
        assert status["cosmetics_datagokr"] == "unavailable"

    def test_invalid_mode_rejected(self, monkeypatch):
        from kr_recall_mcp.config import load_settings

        monkeypatch.setenv("KR_RECALL_DATA_MODE", "sometimes")
        with pytest.raises(ValueError):
            load_settings()

    def test_server_exposes_instructions(self):
        assert "verify_product_safety" in server_module.INSTRUCTIONS
