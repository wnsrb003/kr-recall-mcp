"""MCP server entry point.

Transport: Streamable HTTP at ``/mcp`` (MCPize default), health at ``/health``.
Set ``KRMCP_TRANSPORT=stdio`` to run over stdio for a local MCP client.
"""

from __future__ import annotations

import logging
import os
import signal
from typing import Any

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import __version__
from .config import get_settings
from .tools import (
    check_cosmetic_recall,
    check_food_recall,
    check_overseas_food_ban,
    verify_product_safety,
)

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=os.getenv("LOG_LEVEL", "INFO"),
)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("kr_recall_mcp")

INSTRUCTIONS = """
Korean product-safety verification for AI agents.

Use these tools whenever a user asks whether a food, supplement, cosmetic or household
product is recalled, banned or blocked in Korea — for example "이 직구 영양제 한국에서
차단된 거야?", "is this sunscreen recalled in Korea?", "이 과자 리콜됐어?".

- check_food_recall        국내 식품 회수·판매중지 (MFDS 식품안전나라 I0490)
- check_overseas_food_ban  해외직구 위해식품 통관 차단 (I2715) + harmful ingredient
- check_cosmetic_recall    화장품·생활화학제품·위생용품 리콜 (data.go.kr 15106958 + 소비자24)
- verify_product_safety    one call that checks all of the above and returns a single verdict

Each answer carries verdict (recall_found / no_match / partial / unavailable), matched
records with the official Korean product name, reason, grade, lot/expiry and barcode,
plus a coverage block describing exactly which records were scanned. Treat "no_match" as
"no record found in the searched window"; confirm the lot/barcode on the package before
telling a user a product is safe or unsafe.
""".strip()


class _LazySettings:
    """Settings are read on first use so the module imports without env vars."""

    @staticmethod
    def source_status() -> dict[str, str]:
        try:
            return get_settings().source_status()
        except Exception as exc:  # pragma: no cover - config guard
            return {"config_error": str(exc)}


mcp = FastMCP("kr-recall-mcp", version=__version__, instructions=INSTRUCTIONS)

_READ_ONLY = {
    "readOnlyHint": True,
    "openWorldHint": True,
    "idempotentHint": True,
    "destructiveHint": False,
}

TOOL_METADATA: dict[str, dict[str, Any]] = {
    "check_food_recall": {
        "title": "Food recall check (식품 회수·판매중지)",
        "tags": {"food", "recall", "korea", "mfds"},
    },
    "check_overseas_food_ban": {
        "title": "Overseas direct-purchase import ban (해외직구 위해식품 차단)",
        "tags": {"supplement", "import", "korea", "mfds"},
    },
    "check_cosmetic_recall": {
        "title": "Cosmetic / household recall check (화장품·생활화학 리콜)",
        "tags": {"cosmetics", "recall", "korea", "consumer24"},
    },
    "verify_product_safety": {
        "title": "One-stop product safety verification (통합 안전 검증)",
        "tags": {"safety", "shopping", "korea"},
    },
}


def _register(fn, name: str) -> None:
    metadata = TOOL_METADATA[name]
    mcp.tool(
        name=name,
        title=metadata["title"],
        description=fn.__doc__.strip() if fn.__doc__ else None,
        tags=metadata["tags"],
        annotations=_READ_ONLY,
    )(fn)


_register(check_food_recall, "check_food_recall")
_register(check_overseas_food_ban, "check_overseas_food_ban")
_register(check_cosmetic_recall, "check_cosmetic_recall")
_register(verify_product_safety, "verify_product_safety")


@mcp.custom_route("/health", methods=["GET"])
async def health_check(request: Request) -> JSONResponse:
    return JSONResponse(
        {
            "status": "healthy",
            "service": "kr-recall-mcp",
            "version": __version__,
            "sources": _LazySettings.source_status(),
        }
    )


@mcp.custom_route("/", methods=["GET"])
async def root(request: Request) -> JSONResponse:
    return JSONResponse(
        {
            "service": "kr-recall-mcp",
            "mcp_endpoint": "/mcp",
            "tools": list(TOOL_METADATA),
            "docs": "https://github.com/wnsrb003/kr-recall-mcp",
        }
    )


@mcp.custom_route("/.well-known/mcp/server-card.json", methods=["GET"])
async def server_card(request: Request) -> JSONResponse:
    """Static Smithery/MCP registry card (tools are also discoverable via initialize)."""
    tools = []
    for name, metadata in TOOL_METADATA.items():
        schema: dict[str, Any] = {"type": "object"}
        try:
            tool = await mcp.local_provider.get_tool(name)  # type: ignore[attr-defined]
            schema = getattr(tool, "parameters", None) or schema
        except Exception:  # pragma: no cover - registry introspection is best effort
            pass
        tools.append({"name": name, "title": metadata["title"], "inputSchema": schema})
    return JSONResponse(
        {
            "serverInfo": {"name": "kr-recall-mcp", "version": __version__},
            "authentication": {"required": False, "schemes": []},
            "tools": tools,
            "resources": [],
            "prompts": [],
        }
    )


def main() -> None:
    transport = os.getenv("KRMCP_TRANSPORT", "http").strip().lower()
    log.info(
        "starting kr-recall-mcp %s (transport=%s) sources=%s",
        __version__,
        transport,
        _LazySettings.source_status(),
    )

    def handle_sigterm(*_: object) -> None:
        raise SystemExit(0)

    with_signal = True
    try:
        signal.signal(signal.SIGTERM, handle_sigterm)
    except ValueError:  # not in the main thread
        with_signal = False
    log.debug("sigterm handler installed: %s", with_signal)

    if transport == "stdio":
        mcp.run(transport="stdio", show_banner=False)
    else:
        mcp.run(
            transport="http",
            host="0.0.0.0",
            port=int(os.getenv("PORT", "8080")),
            show_banner=False,
        )


if __name__ == "__main__":
    main()
