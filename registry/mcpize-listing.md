# MCPize listing copy — kr-recall-mcp

## Name
`kr-recall-mcp` — Korean Recall & Import-Ban Checker

## Tagline (≤ 80 chars)
Check Korean recalls, customs bans & cosmetics alerts before buying.

## Short description (marketplace card, ~160 chars)
Verify any food, supplement, cosmetic or household product against Korea's MFDS recalls,
overseas-purchase import bans and 소비자24 recall registry — one call, one verdict.

## Long description (EN)
Shopping and product-research agents recommend things to people. In Korea, that means one
extra question: is this product on a recall, or blocked at customs?

kr-recall-mcp answers it from the official registries:

- **식품 회수·판매중지 (MFDS I0490)** — domestic food recalls and sales suspensions, with
  reason, recall grade, lot/expiry and barcode
- **해외직구 위해식품 차단 (I2715)** — supplements, diet pills and snacks stopped at Korean
  customs, including the harmful ingredient found (Yohimbine, Sibutramine, …)
- **화장품·생활화학제품·위생용품 리콜** — MFDS cosmetics recall API (15106958) plus the
  Fair Trade Commission's unified 소비자24 registry

`verify_product_safety` checks all three in one call and returns a single verdict
(`recall_found` / `no_match` / `partial` / `unavailable`), the matched registry rows, and a
`coverage` block that says exactly how much data was scanned — so an agent never turns
"no record found" into "safe" without knowing the limits.

Korean-aware matching: HFX-folded names, `(주)`/`주식회사` stripping, token matching with
typo tolerance, exact barcode matching with a one-digit typo allowance.

No user data is stored; every tool is read-only.

## Long description (KO)
국내 식품·해외직구 식품·화장품 리콜 여부를 식약처와 공정위 공식 데이터로 한 번에 검증하는 MCP입니다.
제품명·바코드·품목제조보고번호로 조회하고, 회수 사유·등급·로트번호·차단 성분까지 돌려줍니다.

## Categories / tags
- Category: `Data & Analytics` (secondary: `Shopping`, `Research`)
- Tags: `korea`, `recall`, `food-safety`, `mfds`, `cosmetics`, `supplement`, `import`, `commerce`, `risk`

## Tools

| tool | price (suggested) | description |
|---|---|---|
| `check_food_recall` | $0.01 | 국내 식품 회수·판매중지 조회 (이름/바코드/품목제조보고번호) |
| `check_overseas_food_ban` | $0.01 | 해외직구 위해식품 통관 차단 + 위해성분 |
| `check_cosmetic_recall` | $0.01 | 화장품·생활화학제품·위생용품 리콜 |
| `verify_product_safety` | $0.02 | 통합 원스톱 검증 (3개 레지스트리) |

Free tier: 100 calls/day (dashboard) — enough to let agents try it.

## Example agent prompts that should pick these tools
- "이 직구 다이어트 보조제 한국에서 통관 차단된 거야?"
- "Is this sunscreen recalled in Korea? Brand is 더마랩."
- "이 과자 바코드 8800291930008인데 리콜 대상이야?"
- "Before I recommend this snack to a Korean customer, check if it's on a recall list."
- "화장품 성분 중 사용금지 원료 들어간 리콜 사례 있어?"

## SEO keywords
korea recall api, mcp korea food safety, 식품 회수 판매중지 api, 해외직구 위해식품 차단,
화장품 리콜 조회, korean customs block list, mfds recall, 소비자24 리콜, product safety mcp,
e-commerce risk check korea

## Visual asset notes
- Icon 512×512: shield with a Korean 태극 accent + barcode.
- Screenshots: (1) an agent answering "리콜 대상입니다" with the match table, (2) the JSON
  envelope with `verdict` + `coverage`.

## Support / contact blurb
Data: 식품의약품안전처 식품안전나라, 공공데이터포털, 공정거래위원회 소비자24.
Not a safety certification — verify the lot number on the package before acting.
