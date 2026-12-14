# 🛡️ kr-recall-mcp — Korean recall & import-ban verification for AI agents

[![Glama score](https://glama.ai/mcp/servers/wnsrb003/kr-recall-mcp/badges/score.svg)](https://glama.ai/mcp/servers/wnsrb003/kr-recall-mcp)
[![MCPize](https://img.shields.io/badge/MCPize-hosted%20%C2%B7%20free%20tier-6e56cf)](https://mcpize.com/mcp/kr-recall-mcp)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776ab)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**Run it hosted (no install):** <https://mcpize.com/mcp/kr-recall-mcp> — MCPize handles auth and billing; copy the connect snippet from the server page (the gateway `https://kr-recall-mcp.mcpize.run` answers `Bearer token required` until you use the token MCPize issues for your account).

For a token-free run, use the local stdio config below.
Claude Desktop / Cursor (stdio, local):

```json
{
  "mcpServers": {
    "kr-recall": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/kr-recall-mcp", "python", "-m", "kr_recall_mcp.server"],
      "env": {"KRMCP_TRANSPORT": "stdio"}
    }
  }
}
```

- Browse the tools and the quality score on [Glama](https://glama.ai/mcp/servers/wnsrb003/kr-recall-mcp), or test the tools online with [MCP Inspector](https://glama.ai/mcp/inspector).
- Full local setup, API keys and live-data instructions: [§2 Quickstart](#2-quickstart).

An MCP server that answers one question an agent gets all day long:

> "이 직구 영양제 / 과자 / 선크림, 한국에서 리콜이나 통관 차단 걸린 거 아니야?"
> "Is this product recalled or blocked in Korea?"

It checks three Korean government registries in one call and returns a single verdict
with the official registry rows behind it.

| Tool | What it checks | Registry |
|---|---|---|
| `check_food_recall` | 국내 식품 회수·판매중지 | MFDS 식품안전나라 **I0490** |
| `check_overseas_food_ban` | 해외직구 위해식품 통관 차단 + 위해성분 | MFDS 식품안전나라 **I2715** |
| `check_cosmetic_recall` | 화장품 / 생활화학제품 / 위생용품 리콜 | **data.go.kr 15106958** + **소비자24** (0206 / 0401 / 0208) |
| `verify_product_safety` | all of the above at once | the three above |

Initial cost is **0원**: all APIs are free, the server fits MCPize's free 25,000
requests/month tier, and x402 settlements go straight to your Base wallet in USDC.

---

## 1. What comes back

Every tool returns the same envelope, so an agent can branch on `verdict` without
parsing prose:

```json
{
  "tool": "verify_product_safety",
  "query": {"product_name": "선크림", "manufacturer": "코스맥스", "category": "auto"},
  "verdict": "recall_found",
  "found": true,
  "risk_level": "high",
  "match_count": 1,
  "matches": [
    {
      "source": "cosmetics_datagokr",
      "source_label": "MFDS 화장품 회수·판매중지 (data.go.kr 15106958)",
      "record_id": "SC26A01",
      "product_name": "데일리 선크림 SPF50+ PA++++",
      "company": "코스맥스바이오 주식회사",
      "reason": "자외선차단 성분 표시량 미달(품질 부적합)",
      "lot_or_expiry": "SC26A01 / 2029-03-01",
      "starts_on": "2026-10-05",
      "ends_on": "2027-10-05",
      "checked_by": "check_cosmetic_recall",
      "match": {"matched": true, "score": 0.95, "method": "substring", "active": true}
    }
  ],
  "evidence": [{"tool": "check_food_recall", "verdict": "no_match", "match_count": 0, "coverage": [...]}],
  "coverage": [{"source": "food_recall", "data_mode": "live", "records_scanned": 4123, "complete": true}],
  "summary": "'선크림 (코스맥스)' matches 1 Korean recall/import-ban record(s). Do not buy or consume until the lot is verified.",
  "summary_ko": "'선크림 (코스맥스)'은(는) 한국 리콜·차단 기록 1건과 일치합니다. 로트 확인 전 구매·섭취를 멈추세요.",
  "next_steps": ["Stop using/eating the product and keep the package (cosmetics)."],
  "disclaimer": "Registry data is published by the Korean MFDS …",
  "as_of": "2026-12-09T12:41:07+09:00"
}
```

`verdict` values

| verdict | meaning |
|---|---|
| `recall_found` | an active (or in-window) recall / import ban matches |
| `no_match` | every enabled registry answered and nothing matched |
| `partial` | something answered, something else could not be checked |
| `unavailable` | no registry could be reached — do not read as "safe" |

`coverage` is first-class on purpose: a name search over the food registry scans the
newest N records within the lookback window (default 2 years), and the response says
exactly how many records were read and whether the scan was `complete`.

---

## 2. Quickstart

```bash
cd kr-recall-mcp
uv sync                     # or: python -m venv .venv && pip install -e '.[dev]'
uv run pytest -q            # 105 offline tests, no keys, no network
uv run python scripts/smoke_live.py   # live call with the public sample key

# HTTP transport (MCPize mode) at http://localhost:8080/mcp
uv run python -m kr_recall_mcp.server

# local MCP client over stdio
KRMCP_TRANSPORT=stdio uv run python -m kr_recall_mcp.server
```

Claude Desktop / Cursor (stdio) — `examples/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "kr-recall": {
      "command": "uv",
      "args": ["run", "--directory", "/absolute/path/to/kr-recall-mcp", "python", "-m", "kr_recall_mcp.server"],
      "env": {
        "KRMCP_TRANSPORT": "stdio",
        "FOODSAFETY_API_KEY": "…",
        "DATA_GO_KR_API_KEY": "…",
        "CONSUMER24_API_KEY": "…"
      }
    }
  }
}
```

Try it:

```
check_food_recall(query="묵은지 김치찌개")
check_food_recall(barcode="8800291930008")
check_overseas_food_ban(product_name="Taoters DHT blocker")
check_cosmetic_recall(query="선크림", category="cosmetics")
verify_product_safety(product_name="GLOWING GODDESS")
```

---

## 3. Data sources, keys and limits (verified 2026-12-09)

| # | Registry | Endpoint | Filters | Key | Limits |
|---|---|---|---|---|---|
| 1 | 식품 회수·판매중지 (I0490) | `https://openapi.foodsafetykorea.go.kr/api/{KEY}/I0490/json/{start}/{end}` | `CRET_DTM`, `PRDLST_REPORT_NO`, `CHNG_DT` — **no product-name filter** | 식품안전나라 회원가입 후 OpenAPI 이용신청 (무료) | 2,000 calls (06–19시 300/시간), max 1,000 rows/call |
| 2 | 해외직구 위해식품 차단 (I2715) | `https://openapi.foodsafetykorea.go.kr/api/{KEY}/I2715/json/{start}/{end}` | `PRDT_NM`, `MUFC_NM`, `MUFC_CNTRY_NM`, `INGR_NM_LST`, dates | same 식품안전나라 key | 500 calls/day |
| 3 | 화장품 회수·판매중지 (15106958) | `https://apis.data.go.kr/1471000/CsmtcsRtrvlSleStpgeInfo/getCsmtcsRtrvlSleStpgeInfo` | `ITEM_NAME`, `ENTP_NAME`, `DISPS_CONT` | 공공데이터포털 key (자동승인) | 10,000/day 개발계정 |
| 4 | 소비자24 리콜정보 | `https://www.consumer.go.kr/openapi/recall/contents/index.do` | `cntntsId`, `productNm`, `bsnNmNm`, dates | 소비자24 serviceKey (본인확인 후 활용신청) | `cntPerPage` ≤ 100 |

Details, error-code tables and the exact evidence are in
[`docs/API-RESEARCH.md`](docs/API-RESEARCH.md).

**No key yet?** The server still works:

* food queries fall back to the public `sample` key → newest **5** records, and every
  response carries `coverage.data_mode = "demo"` plus a Korean note;
* cosmetics sources report `unavailable` instead of guessing.

### Getting the free keys (5 minutes)

1. **식품안전나라** — <https://www.foodsafetykorea.go.kr> → 회원가입 → `OpenAPI` → 데이터 공개 →
   `회수.판매중지 정보(I0490)`·`해외직구 위해식품 차단정보(I2715)` 체크 → Open-API 이용신청 →
   인증키 발급 (즉시). → `FOODSAFETY_API_KEY`
2. **공공데이터포털** — <https://www.data.go.kr/data/15106958/openapi.do> → 활용신청 (자동승인) →
   마이페이지 인증키(Decoding) → `DATA_GO_KR_API_KEY`
3. **소비자24** — <https://www.consumer.go.kr> → Open API → `[리콜정보] 화장품` 활용신청 (본인확인) →
   발급된 serviceKey → `CONSUMER24_API_KEY`

The food-safety key is separate from the data.go.kr key; one does not work for the other.

---

## 4. Deploy to MCPize (x402 pay-per-call)

```bash
npm install -g mcpize      # CLI (Node 18+); validated here with mcpize 1.3.0
mcpize login               # Google / GitHub / email
cd kr-recall-mcp
mcpize analyze --dry-run   # 100% confidence, 3 optional secrets detected, no warnings
mcpize dev --port 8940     # local rehearsal: /health 200, tools served at /mcp
mcpize deploy              # builds the container, ~2-3 min, returns https://kr-recall-mcp.mcpize.run
mcpize secrets set FOODSAFETY_API_KEY  <key>
mcpize secrets set DATA_GO_KR_API_KEY  <key>
mcpize secrets set CONSUMER24_API_KEY  <key>
mcpize status              # /health must be healthy before publishing
```

Then turn on the money side in the dashboard → **Payments**:

1. Paste a **Base wallet address** you control (Coinbase Wallet / Rabby / MetaMask on Base).
   MCPize never custodies funds; USDC settles on-chain straight to you.
2. Start on **Base Sepolia** (free testnet USDC) for a rehearsal, then switch network to **base**.
3. Set per-tool prices — suggested: `check_*` **$0.01**, `verify_product_safety` **$0.02**
   (the dashboard is the source of truth; `mcpize.yaml` carries a commented mirror).

Listing copy for the marketplace is in [`registry/mcpize-listing.md`](registry/mcpize-listing.md).

Revenue share: **80% to the publisher** (Stripe subscriptions and x402 alike).

Also prepared:

* [`registry/smithery.yaml`](registry/smithery.yaml) — remote-server card (`/mcp`, no auth)
* [`registry/x402-bazaar.json`](registry/x402-bazaar.json) — Bazaar/402 discovery metadata
* `/.well-known/mcp/server-card.json` — served by the server itself for scanners

---

## 5. Design notes

* **Matching** (`src/kr_recall_mcp/matching.py`) folds NFKC, strips `(주)`/`주식회사`,
  then scores exact → substring → token coverage (with per-token typo tolerance) → fuzzy.
  Barcodes match exactly with a one-digit typo allowance.
* **Food recall search** has no name filter upstream, so the server keeps a TTL-cached
  newest-first snapshot (≤ 6 pages × 1,000 rows by default, lookback 730 days) and matches
  locally. `coverage.complete=false` when the page cap was hit.
* **Overseas bans** are filtered server-side *and* verified locally — the upstream filter
  is a loose substring match and the sample key ignores it entirely.
* **Cosmetics** merges two registries and de-duplicates the same recall (0.92 name +
  0.8 company similarity) keeping the richer row.
* **Errors** keep the provider's own code (`INFO-100`, `30`, `50`, …) and translate it to a
  fix-it message instead of leaking raw Korean stack text. `INFO-200`/`30` (no data) is a
  normal empty answer, not an error.
* **No writes anywhere.** Every tool is `readOnlyHint: true`; the server holds no user data.

---

## 6. Tests

```bash
uv run pytest -q          # 105 tests
uv run ruff check src tests
```

Covered: Korean name normalization/matching, barcode tolerance, pagination and
page-cap reporting, demo-mode honesty, all provider error codes, XML without
namespaces, single-item vs list payloads, dedupe, envelope shape, verdict aggregation
(`recall_found`/`no_match`/`partial`/`unavailable`), input validation, tool registry,
Streamable-HTTP health/root/server-card routes, and end-to-end MCP calls.

---

## 7. Limits and honest caveats

* Food *name* search covers the scan window (default 2 years, configurable). The
  response says so; `report_no` and `barcode` lookups are exact.
* Cosmetics coverage depends on which of the two registries you have keys for;
  each response lists which sources answered.
* Product names are official Korean registry strings — an English-only query may need the
  brand or a barcode for the best recall.
* This is a *verification aid*, not legal advice or a product-safety certification.
  The disclaimer travels with every response.

## License

MIT. Registry data © 식품의약품안전처 / 공정거래위원회, 이용허락범위 제한 없음.

---

## 8. Hosted endpoint (MCPize)

A hosted copy runs on MCPize, so you can try the tools without deploying anything:

| | |
|---|---|
| Marketplace listing | https://mcpize.com/mcp/kr-recall-mcp |
| MCP endpoint | https://kr-recall-mcp.mcpize.run |
| Claude Code | `claude mcp add --transport http --scope user kr-recall-mcp https://kr-recall-mcp.mcpize.run` |

The hosted copy runs in shared-credential mode: it uses the publisher's
소비자24 key, so cosmetics/household-chemical recall lookups work for every
caller, and food lookups use the public `sample` feed until a
`FOODSAFETY_API_KEY` is added. Self-host with your own keys for full coverage.
