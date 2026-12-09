# API research log — verified 2026-12-09 (KST)

Everything below was checked against the live services or the provider's own guide,
not taken from secondary blog posts. Reproduce with the commands shown.

---

## 1. 식품안전나라 OpenAPI — 식품 회수·판매중지 (I0490)

**Request URL**

```
https://openapi.foodsafetykorea.go.kr/api/{KEY}/{SERVICE}/{TYPE}/{START}/{END}[/VAR=VALUE&VAR=VALUE]
```

* `TYPE` = `json` or `xml` (json works).
* `START`/`END` are 1-based row indexes; **END − START + 1 ≤ 1000** (`ERROR-336`).
* Filters are **extra path segments**, not query-string parameters —
  `/api/{KEY}/I0490/json/1/5/PRDLST_REPORT_NO=2022044234212`.
  A `?PRDT_NM=` query string is silently ignored (returns the unfiltered newest rows).

**Optional parameters**

| param | meaning |
|---|---|
| `CRET_DTM` | 등록일자, single `YYYYMMDD` |
| `PRDLST_REPORT_NO` | 품목제조보고번호 (exact) |
| `CHNG_DT` | 변경일자 이후 증분, max 7 days (`ERROR-303` beyond that) |

There is **no product-name parameter**, which is why this server snapshots the newest
pages and matches locally.

**Fields (19)** — `PRDTNM, RTRVLPRVNS, BSSHNM, ADDR, TELNO, BRCDNO, FRMLCUNIT, MNFDT,
RTRVLPLANDOC_RTRVLMTHD, DISTBTMLMT, PRDLST_TYPE, IMG_FILE_PATH, PRDLST_CD, CRET_DTM,
RTRVLDSUSE_SEQ, PRDLST_REPORT_NO, RTRVL_GRDCD_NM, PRDLST_CD_NM, LCNS_NO`

**Response**

```json
{"I0490": {"total_count": "397", "row": [{…}], "RESULT": {"MSG": "정상처리되었습니다.", "CODE": "INFO-000"}}}
```

Error bodies keep the same envelope with `"total_count": ""` and only a `RESULT`:

```json
{"I0490": {"total_count": "", "RESULT": {"MSG": "인증키가 유효하지 않습니다…", "CODE": "INFO-100"}}}
```

**Error codes** (provider table): `INFO-000` ok · `INFO-100` invalid key · `INFO-110` no
활용신청 for the service · `INFO-120` inactive application · `INFO-200` no data ·
`INFO-300` daily quota · `INFO-310` sample key exhausted · `INFO-320` 100/hour without
incremental param · `INFO-330` file download cap · `INFO-700` today's rows only after 19:00 ·
`ERROR-300/301/302/303/310/331/332/334/336/500/503/601`.
`ERROR-503` = 06–19시 300 calls per key/service per hour. Declared limit: **2,000**.

**Sample key behaviour (measured)**

```bash
curl "https://openapi.foodsafetykorea.go.kr/api/sample/I0490/json/1/5"
```

* returns the 5 newest rows and `total_count` of the sample slice (397 on 2026-12-09),
* **ignores `START`/`END`** — `/json/2/3` still returns rows 1–5, so a pager must cap pages
  in demo mode (the server caps it at 1 page and marks `complete=false`),
* filters are honoured (e.g. `CRET_DTM=20261208` → 1 row).

Live rows on 2026-12-09 include `묵은지 김치찌개 / (주)오색만찬 푸드랩 / 대장균 기준 규격 부적합 /
3등급 / 바코드 8800291930008` (used as a fixture).

---

## 2. 식품안전나라 OpenAPI — 해외직구 위해식품 차단정보 (I2715)

Same URL shape. Service id **I2715** (data.go.kr dataset 15057831 links here).

**Optional parameters** — `CRET_DTM`, `LAST_UPDT_DTM`, `PRDT_NM`, `MUFC_NM`,
`MUFC_CNTRY_NM`, `INGR_NM_LST`. Measured: `PRDT_NM=Taoters` → `total_count: 1`,
`PRDT_NM=다이어트` → 1 row (`複合系ダイエットサプリメント(복합계 다이어트 보조제)`).

**Fields (11)** — `PRDT_NM, MUFC_NM, MUFC_CNTRY_NM, INGR_NM_LST, STT_YMD, END_YMD,
CRET_DTM, LAST_UPDT_DTM, IMAGE_URL, SELF_IMPORT_SEQ, BARCD_CTN`.
`END_YMD = 99991231` means no end date. Dataset size on 2026-12-09: **5,340 rows**.

Declared call limit: **500**. The filter is a loose substring match, so the server
re-verifies every returned row locally before reporting it.

---

## 3. 공공데이터포털 15106958 — 화장품 회수·판매중지

**Base URL / operation** (read from the portal's own OpenAPI console on 2026-12-09):

```
GET https://apis.data.go.kr/1471000/CsmtcsRtrvlSleStpgeInfo/getCsmtcsRtrvlSleStpgeInfo
```

| param | required | note |
|---|---|---|
| `serviceKey` | ✔ | data.go.kr 인증키 |
| `pageNo`, `numOfRows` | | default page 1 / 3 rows |
| `type` | | `xml` (default) or `json` |
| `ENTP_NAME` | | 업체명 |
| `ITEM_NAME` | | 품목명 |
| `DISPS_CONT` | | 회수사유 |

**Response (JSON)**

```
{"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
              "body": {"numOfRows": 3, "pageNo": 1, "totalCount": n,
                       "items": {"item": [ … ]}}}}
```

Item fields: `ADDR, ITEM_NAME, DISPS_CONT, MAKE_NO, ENTP_NAME, MAKE_DATE, VALID_DATE,
TARGET_PACK_UNIT, APPROVAL_DATE, ETC, RECALL_COMMAND_DATE, OPEN_END_DATE`.
`items.item` is a single **object** when one row, an **array** otherwise, and `""` when
`resultCode` is `03` (NODATA) — all three shapes are handled.

**Error envelope** (measured with a dummy key):

```json
{"OpenAPI_ServiceResponse": {"cmmMsgHeader": {"errMsg": "SERVICE_KEY_IS_NOT_REGISTERED_ERROR",
  "returnAuthMsg": "등록되지 않은 서비스키", "returnReasonCode": "30"}}}
```

No key at all → `SERVICE_KEY_IS_NULL`, `returnReasonCode: "20"`.

Quota: 개발계정 10,000 calls/day, 자동승인; 운영계정은 활용사례 등록 시 증액(심의).

---

## 4. 소비자24 리콜정보 OpenAPI (공정거래위원회)

Source: 소비자24 OpenAPI 개발가이드 **CS002 V2.5, 2024-10-16**
(`https://www.consumer.go.kr/site/consumer/upload/openApiSvcFunction/20241017192516_217eedd1ba8c592db97d0dbe54c7adfc.pdf`).

**Request**

```
https://www.consumer.go.kr/openapi/recall/contents/index.do
  ?serviceKey={서비스키}&pageNo=1&cntPerPage=100&cntntsId=0206
  [&productNm=…][&bsnNmNm=…][&modlNmInfo=…][&recallProcssInfo=…]
  [&recallPublctBgnde=yyyyMMdd][&recallPublctEndde=yyyyMMdd]
```

`cntPerPage` 1–100. `serviceKey` is issued after 소비자24 로그인 + **본인확인** + 활용신청
(the data.go.kr 15058422 page is only a catalogue entry pointing here).

**메뉴 ID** — `0101` 공산품 · `0202` 식품 · `0203` 축산물 · `0204` 의약품 · `0205` 의약외품 ·
`0206` 화장품 · `0207` 의료기기 · `0208` 위생용품 · `0301` 자동차 · `0401` 생활화학제품 ·
`0403` 먹는물 · `0405` 생활방사선제품 · `0501` 해외리콜.

**Response** — XML only, namespace `http://www.consumer.go.kr/openapi`, root
`selectCntntsForOpenAPIResponse`; `channel/return` holds `allCnt`, `code`, `codeMsg`,
then one `<content>` per record: `recallSn, cntntsId, productNm, makr, bsnNmNm, mnfcturPd,
modlNmInfo, mnfcturNoInfo, stdBrcd, distbTmlmtDe, prmisnNo, mdlpClNo, aditfield13, etcinfo,
mainSleOffic, shrtcomCn, recallSe, recallPublctBgnde, recallPublctEndde, injryCauseResult,
injryFrgltyTrgter, hrmflGrad, acdntCn, cnsmrGhvrTips, trtmtAtpn, recallBgnde, recallEndde,
recallProcssInfo, recallEntrpsInfo, infoOriginInstt, infoOriginUrl, infoCreatInstt,
infoCreatUrl, recallImgUrls`.

**Codes** — `00` NORMAL · `10` application · `20` DB · `30` NODATA · `40` invalid parameter ·
`41` paging size · `50` unregistered service key · `51` unregistered user · `99` unknown.
Measured without a valid key: HTTP 200 with `code 50` XML.

---

## 5. MCPize (deployment & monetization)

From mcpize.com docs, the CLI repo and the public templates repo (checked 2026-12-09):

* **Runtimes**: TypeScript or Python (3.11/3.12). Python template uses **FastMCP ≥ 4.1**,
  `startCommand: .venv/bin/python -m <module>.server`, `build.install: uv sync --frozen --no-dev`,
  `uv.lock` + `pyproject.toml` + `Dockerfile`.
* **Transport**: Streamable HTTP on `/mcp`; health check path configurable (`/health`).
* **mcpize.yaml** top-level keys: `version, name, description, runtime, entry, build,
  startCommand{type, command}, secrets[], credentials[], configSchema`.
  `secrets[]` = publisher credentials injected as env vars (`required`, `description`).
* **CLI**: `mcpize login` · `mcpize analyze` · `mcpize deploy` · `mcpize status` ·
  `mcpize logs` · `mcpize secrets set NAME value` · `mcpize publish [--auto --pricing]` ·
  `mcpize rollback` · `mcpize dev`.
* **x402**: `pricing:` block (`protocol: x402`, `network: base|base-sepolia`,
  `recipient` = Base wallet, `asset: usdc`, `tools[].name/price` — price 0.01–100 USDC).
  The **dashboard Payments tab is the source of truth**; divergence shows a banner.
  Agents without a payment get HTTP 402 with the price, pay in USDC, retry.
* **Revenue share**: **80% publisher / 20% platform**, for subscriptions and x402 alike;
  USDC settles on-chain to the publisher's wallet, MCPize never custodies.
* **Free tier**: 25,000 requests/month per account (no card).
* **Identity header**: authenticated gateway calls carry `X-MCPize-User-ID`
  (absent for anonymous x402 calls). Not used by this server — it stores no user state.

---

## 6. Still unverified / needs a key

| item | why it matters | how to close it |
|---|---|---|
| Real I0490 total row count and per-page behaviour with a personal key | sets the default lookback/page cap | run `scripts/smoke_live.py` with `FOODSAFETY_API_KEY` and read `coverage.records_scanned` / `oldest_record` |
| 15106958 real search semantics (substring vs exact on `ITEM_NAME`) | affects cosmetics recall precision | one query with `ITEM_NAME=선크림` after the key arrives |
| 소비자24 response when the account has multiple menus approved | whether one serviceKey covers 0206 and 0401 | apply for both menus in one account and re-test |
| MCPize deploy on this account | hosting/env/secrets wiring | `mcpize login && mcpize deploy` |

All four are external-key steps; the code paths are already implemented and unit-tested
against their documented envelopes.
