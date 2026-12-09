"""Offline fixture transport.

``KR_RECALL_DATA_MODE=fixture`` swaps the network for this transport so tests,
demos and CI run deterministically with no keys. Fixtures live in
``kr_recall_mcp/data/fixtures`` and mimic the real response envelopes,
including the provider error bodies.
"""

from __future__ import annotations

import functools
import json
import xml.etree.ElementTree as ET  # noqa: S405 - local fixture files
from pathlib import Path
from urllib.parse import unquote

import httpx


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def fixture_transport(fixture_dir: Path) -> httpx.MockTransport:
    directory = Path(fixture_dir)

    @functools.lru_cache(maxsize=8)
    def load_json(name: str) -> dict:
        return json.loads((directory / name).read_text(encoding="utf-8"))

    @functools.lru_cache(maxsize=8)
    def load_text(name: str) -> str:
        return (directory / name).read_text(encoding="utf-8")

    def contains(value: str, needle: str) -> bool:
        return needle.lower() in (value or "").lower()

    def handler(request: httpx.Request) -> httpx.Response:
        url = request.url
        params = {key: value for key, value in url.params.multi_items()}
        host = url.host

        if host == "openapi.foodsafetykorea.go.kr":
            parts = [unquote(part) for part in url.path.split("/") if part]
            service = parts[2] if len(parts) > 2 else ""
            start = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 1
            end = int(parts[5]) if len(parts) > 5 and parts[5].isdigit() else 5
            # filters arrive as extra path segments: /1/1000/PRDT_NM=값
            for segment in parts[6:]:
                if "=" in segment:
                    name, _, value = segment.partition("=")
                    params[name] = value
            if service == "I2715":
                rows = load_json("foodsafety_i2715.json")["I2715"]["row"]
                filters = {
                    "PRDT_NM": "PRDT_NM",
                    "MUFC_NM": "MUFC_NM",
                    "MUFC_CNTRY_NM": "MUFC_CNTRY_NM",
                    "INGR_NM_LST": "INGR_NM_LST",
                }
                for param, field in filters.items():
                    if params.get(param):
                        rows = [row for row in rows if contains(row.get(field, ""), params[param])]
                if not rows:
                    return httpx.Response(
                        200,
                        json={
                            "I2715": {
                                "total_count": "0",
                                "RESULT": {
                                    "MSG": "해당하는 데이터가 없습니다.",
                                    "CODE": "INFO-200",
                                },
                            }
                        },
                    )
                window = rows[start - 1 : end]
                return httpx.Response(
                    200,
                    json={
                        "I2715": {
                            "total_count": str(len(rows)),
                            "row": window,
                            "RESULT": {"MSG": "정상처리되었습니다.", "CODE": "INFO-000"},
                        }
                    },
                )
            rows = load_json("foodsafety_i0490.json")["I0490"]["row"]
            if params.get("PRDLST_REPORT_NO"):
                rows = [row for row in rows if row.get("PRDLST_REPORT_NO") == params["PRDLST_REPORT_NO"]]
            if start > len(rows):
                return httpx.Response(
                    200,
                    json={
                        "I0490": {
                            "total_count": str(len(rows)),
                            "RESULT": {"MSG": "해당하는 데이터가 없습니다.", "CODE": "INFO-200"},
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "I0490": {
                        "total_count": str(len(rows)),
                        "row": rows[start - 1 : end],
                        "RESULT": {"MSG": "정상처리되었습니다.", "CODE": "INFO-000"},
                    }
                },
            )

        if host == "apis.data.go.kr":
            payload = json.loads(json.dumps(load_json("datagokr_cosmetics.json")))
            body = payload["response"]["body"]
            items = body["items"]["item"]
            if params.get("ITEM_NAME"):
                items = [item for item in items if contains(item.get("ITEM_NAME", ""), params["ITEM_NAME"])]
            if params.get("ENTP_NAME"):
                items = [item for item in items if contains(item.get("ENTP_NAME", ""), params["ENTP_NAME"])]
            if not items:
                return httpx.Response(
                    200,
                    json={
                        "response": {
                            "header": {"resultCode": "03", "resultMsg": "NODATA_ERROR"},
                            "body": {"items": "", "totalCount": 0},
                        }
                    },
                )
            body["items"]["item"] = items
            body["totalCount"] = len(items)
            return httpx.Response(200, json=payload)

        if host == "www.consumer.go.kr":
            root = ET.fromstring(load_text("consumer24_recall.xml"))  # noqa: S314
            menu_id = params.get("cntntsId", "")
            query = params.get("productNm", "")
            channel = next((el for el in root if _localname(el.tag) == "channel"), root)
            kept = 0
            for content in list(channel):
                if _localname(content.tag) != "content":
                    continue
                fields = {_localname(child.tag): (child.text or "") for child in content}
                if menu_id and fields.get("cntntsId", "") != menu_id:
                    channel.remove(content)
                    continue
                if query and query.lower() not in fields.get("productNm", "").lower():
                    channel.remove(content)
                    continue
                kept += 1
            for element in channel.iter():
                if _localname(element.tag) == "allCnt":
                    element.text = str(kept)
            if kept == 0:
                return httpx.Response(
                    200,
                    text='<?xml version="1.0" encoding="UTF-8"?><ns2:selectCntntsForOpenAPIResponse xmlns:ns2="http://www.consumer.go.kr/openapi"><return><code>30</code><codeMsg>NODATA</codeMsg></return></ns2:selectCntntsForOpenAPIResponse>',
                    headers={"content-type": "text/xml; charset=utf-8"},
                )
            return httpx.Response(
                200,
                text=ET.tostring(root, encoding="unicode"),
                headers={"content-type": "text/xml; charset=utf-8"},
            )

        return httpx.Response(404, text=f"no fixture for {host}")

    return httpx.MockTransport(handler)
