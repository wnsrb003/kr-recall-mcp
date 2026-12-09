#!/usr/bin/env python
"""Live smoke test against the real registries.

Usage:
    FOODSAFETY_API_KEY=... DATA_GO_KR_API_KEY=... CONSUMER24_API_KEY=... \
        python scripts/smoke_live.py

With no keys the script runs in demo mode (public sample key: newest 5 rows) so you can
confirm connectivity, response shapes and the matcher without spending a free quota.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kr_recall_mcp.config import load_settings  # noqa: E402
from kr_recall_mcp.deps import build_runtime, set_runtime  # noqa: E402
from kr_recall_mcp.tools import (  # noqa: E402
    check_cosmetic_recall,
    check_food_recall,
    check_overseas_food_ban,
    verify_product_safety,
)


def show(title: str, result: dict) -> None:
    print(f"\n=== {title} ===")
    print(json.dumps({k: result.get(k) for k in ("verdict", "found", "match_count", "sources")}, ensure_ascii=False))
    for match in result.get("matches", [])[:3]:
        print(" -", match.get("product_name"), "|", match.get("company"), "|", match.get("reason", ""))
    for coverage in result.get("coverage", []):
        print("   coverage:", coverage)
    if result.get("error"):
        print("   error:", result["error"])


async def main() -> int:
    os.environ.setdefault("KR_RECALL_DATA_MODE", "auto")
    settings = load_settings()
    runtime = build_runtime(settings)
    set_runtime(runtime)
    print("mode:", settings.data_mode, "| sources:", settings.source_status())
    try:
        show("food recall · 묵은지", await check_food_recall(query="묵은지"))
        show("food recall · barcode 8800291930008", await check_food_recall(barcode="8800291930008"))
        show("overseas ban · Taoters", await check_overseas_food_ban(product_name="Taoters"))
        show("cosmetics · 선크림", await check_cosmetic_recall(query="선크림"))
        show("verify · 묵은지 김치찌개", await verify_product_safety(product_name="묵은지 김치찌개"))
    finally:
        set_runtime(None)
        await runtime.aclose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
