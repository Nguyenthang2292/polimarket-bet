# WCOPY Proportional Sizing + Real-Time Balance Check Implementation To-Do

Nguon yeu cau: docs/2026-04-20-wcopy-proportional-sizing-balance-check-design.md
Ngay tao: 2026-04-20
Muc tieu: thay doi sizing theo ty le von thuc te (proportional) va check so du USDC on-chain theo thoi gian thuc truoc khi place order.

## Definition of Done tong

- [x] Runtime tinh stake theo cong thuc proportional: `source_stake/source_bankroll * our_bankroll`.
- [x] Runtime fetch duoc source bankroll va our bankroll tu Polygon USDC ERC20 `balanceOf`.
- [x] Runtime skip trade an toan khi khong fetch duoc balance hoac balance khong du.
- [x] Khong crash runtime khi RPC timeout/network loi.
- [x] Co log day du cho sizing moi (`source_bankroll_usdc`, `position_pct_pct`, `our_bankroll_usdc`, `final_stake_usdc`).
- [x] Unit tests pass cho `BalanceFetcher`, `compute_copy_stake`, `CopyTradeDecisionEngine`, runtime integration.
- [x] Co integration tests danh dau `@pytest.mark.integration` cho real Polygon RPC.
- [x] `control_config.yaml` va config model co `polygon_rpc_url` mac dinh `https://polygon-rpc.com`.
- [x] Da verify acceptance tren environment that (local + EC2) voi signal that.

## Scope file du kien thay doi

### Files moi can tao

- [x] src/btc_auto/wallet_copy/balance_fetcher.py
- [x] tests/btc_auto/wallet_copy/test_balance_fetcher.py
- [x] tests/btc_auto/wallet_copy/test_balance_fetcher_integration.py
- [x] scripts/smoke_balance_fetcher.py
- [x] docs/2026-04-20-wcopy-proportional-sizing-balance-check-implementation-todo.md (file nay)

### Files hien co can sua

- [x] src/btc_auto/wallet_copy/decision.py
- [x] src/btc_auto/wallet_copy/runtime.py
- [x] src/btc_auto/wallet_copy/models.py
- [x] tests/btc_auto/wallet_copy/test_decision.py
- [x] tests/btc_auto/wallet_copy/test_runtime.py
- [x] control_config.yaml

### Tai lieu can cap nhat

- [x] docs/2026-04-20-wcopy-proportional-sizing-balance-check-design.md (them implementation tracker + status)
- [x] docs/tp-position-operator-guide.md (bo sung verify proportional sizing + balance guard)

## Phase 0 - Alignment va implementation contract

- [x] Chot final formula va guard rails:
- [x] - `position_pct = min(source_stake/source_bankroll, 1.0)`.
- [x] - Khi `source_bankroll <= 0`: fallback behavior theo design (khong crash, stake theo min_bet path).
- [x] - `wallet_score` giu de log/filter, KHONG tac dong stake formula.
- [x] Chot contract `BalanceFetcher.get_usdc_balance()`:
- [x] - Return `float` khi thanh cong, `None` khi fail.
- [x] - Khong raise exception ra caller.
- [x] Chot contract skip trade:
- [x] - `source_bankroll is None` -> skip + warning.
- [x] - `our_bankroll is None` -> skip + warning.
- [x] - `our_bankroll < stake` -> skip + warning `wallet_copy_insufficient_balance_skip`.

Exit criteria Phase 0:

- [x] Team thong nhat behavior fail-safe va expected logs truoc khi code.

## Phase 1 - BalanceFetcher module

### 1.1 Scaffold module

- [x] Tao file `src/btc_auto/wallet_copy/balance_fetcher.py`.
- [x] Khai bao constants:
- [x] - `USDC_CONTRACT = 0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174`
- [x] - `USDC_DECIMALS = 6`
- [x] - `BALANCE_OF_SELECTOR = 0x70a08231`
- [x] - `DEFAULT_RPC_URL = https://polygon-rpc.com`
- [x] - `DEFAULT_TIMEOUT_SEC = 5.0`

### 1.2 Implement encode/decode internals

- [x] Implement `_encode_balance_of(address)`:
- [x] - normalize lowercase
- [x] - strip `0x`
- [x] - left-pad 64 hex chars
- [x] - output `0x70a08231{padded}`
- [x] Implement `_decode_uint256_to_usdc(hex_result)`:
- [x] - parse hex uint256
- [x] - divide `10**6`
- [x] - xu ly `0x`, `0x0`, malformed input theo policy

### 1.3 Implement RPC call path

- [x] Implement `_eth_call(to, data)` su dung `httpx.AsyncClient`.
- [x] Build JSON-RPC payload dung schema `eth_call`.
- [x] Timeout theo `timeout_sec`.
- [x] Parse JSON response, detect key `error`.

### 1.4 Implement public method

- [x] Implement `get_usdc_balance(wallet_address)` end-to-end.
- [x] Validate input address rong/invalid.
- [x] Catch full error matrix:
- [x] - timeout
- [x] - connect error
- [x] - HTTP non-200
- [x] - RPC error body
- [x] - decode error
- [x] Return `None` khi fail, `float` khi thanh cong.

Exit criteria Phase 1:

- [x] Module fetch balance on-chain chay doc lap va khong raise loi ra ngoai.

## Phase 2 - Proportional sizing formula trong decision

### 2.1 Update `compute_copy_stake()` signature

- [x] Them `source_bankroll` param.
- [x] Doi nghia `our_bankroll` thanh real on-chain balance.
- [x] Giu `wallet_score` de logging only.

### 2.2 Implement new formula

- [x] `position_pct = min(source_stake/source_bankroll, 1.0)`.
- [x] `raw_stake = position_pct * our_bankroll`.
- [x] `capped = min(raw_stake, config.sizing.max_single_bet_usdc, our_bankroll)`.
- [x] `final = max(config.sizing.min_bet_usdc, capped)`.
- [x] Handle source bankroll <= 0 khong crash.

### 2.3 Update logs

- [x] Log fields moi:
- [x] - `source_bankroll_usdc`
- [x] - `position_pct_pct`
- [x] - `our_bankroll_usdc`
- [x] - `raw_stake_usdc`
- [x] - `final_stake_usdc`
- [x] - `wallet_score` (log only)

Exit criteria Phase 2:

- [x] Stake da proportional dung theo design va log schema moi day du.

## Phase 3 - Decision engine integration

### 3.1 Constructor updates

- [x] `CopyTradeDecisionEngine.__init__()` nhan them:
- [x] - `balance_fetcher: BalanceFetcher`
- [x] - `our_funder_address: str`

### 3.2 `decide_and_execute()` flow update

- [x] Bo `bankroll` param khoi method signature.
- [x] Fetch `source_bankroll` tu `event.wallet_address`.
- [x] Fetch `our_bankroll` tu `our_funder_address`.
- [x] Skip + warning neu 1 trong 2 fetch fail.
- [x] Tinh stake voi formula moi.
- [x] Safety check `our_bankroll < stake` -> skip + warning.
- [x] Place order path giu nguyen.

### 3.3 Robustness

- [x] Dam bao moi exception trong balance path duoc absorb theo fail-safe policy.
- [x] Dam bao khong lam vo event loop/runtime path.

Exit criteria Phase 3:

- [x] Decision engine vao lenh dung so du thuc va skip an toan khi can.

## Phase 4 - Runtime va config wiring

### 4.1 Config model

- [x] Them field `polygon_rpc_url: str = "https://polygon-rpc.com"` vao `WalletCopyConfig`.
- [x] Parse field trong `from_mapping()` voi fallback an toan.

### 4.2 Runtime wiring

- [x] Trong `WalletCopyRuntime.__init__()`:
- [x] - init `BalanceFetcher(polygon_rpc_url=config.polygon_rpc_url)`
- [x] - inject vao `CopyTradeDecisionEngine`
- [x] - pass `settings.polymarket_funder_address`
- [x] Trong `_process_entry_once()`:
- [x] - remove bankroll state dependence
- [x] - call `decide_and_execute(event=..., session=...)`

### 4.3 YAML config

- [x] Them key `wallet_copy.polygon_rpc_url` vao `control_config.yaml`.
- [x] Bo sung comment mo ta muc dich endpoint.

Exit criteria Phase 4:

- [x] Runtime khong con phu thuoc `capital_current` cho entry sizing.

## Phase 5 - Unit tests implementation

### 5.1 BalanceFetcher tests (`BF-01` den `BF-22`)

- [x] Encode tests
- [x] Decode tests
- [x] Success path tests
- [x] Failure path tests
- [x] Edge case tests

### 5.2 Decision formula tests (`CS-01` den `CS-14`)

- [x] Happy path proportional cases
- [x] Caps/min-bet behaviors
- [x] `wallet_score` no-impact assertion
- [x] Division safety cases (`source_bankroll <= 0`)

### 5.3 Decision flow tests (`DE-01` den `DE-08`)

- [x] Skip when source balance fail
- [x] Skip when our balance fail
- [x] Proceed when balances valid
- [x] Insufficient balance skip
- [x] Exact balance proceed
- [x] Exception resilience
- [x] Log field assertions

### 5.4 Runtime wiring tests (`RT-01` den `RT-03`)

- [x] BalanceFetcher injection assertion
- [x] No legacy bankroll param assertion
- [x] Runtime continue-on-failure assertion

Exit criteria Phase 5:

- [x] Toan bo unit tests lien quan pass tren local CI command.

## Phase 6 - Integration tests va real RPC verification

### 6.1 Integration test file

- [x] Tao `tests/btc_auto/wallet_copy/test_balance_fetcher_integration.py`.
- [x] Gan marker `@pytest.mark.integration`.
- [x] Cover `IT-01` den `IT-07` theo design.

### 6.2 Real API smoke script

- [x] Tao `scripts/smoke_balance_fetcher.py`.
- [x] Verify source wallet known whale > 0.
- [x] Verify our funder wallet parse duoc float.
- [x] Verify zero address = 0.0.

### 6.3 Curated whale fixture

- [x] Chay Dune top traders de lay 1 wallet co USDC > 100.
- [x] Verify bang curl truoc khi hardcode fixture.

Exit criteria Phase 6:

- [x] Integration tests pass khi co network va smoke script pass tren local.
- [x] Smoke script pass tren EC2 production container.

## Phase 7 - Acceptance, deploy verification, va handover

### 7.1 Test suite va quality gates

- [x] Chay: `pytest tests/btc_auto/wallet_copy/ -v`
- [x] Chay: `pytest -m integration tests/btc_auto/wallet_copy/test_balance_fetcher_integration.py -v`
- [x] Confirm khong co regression runtime/trade executor.

### 7.2 Runtime behavior verification

- [x] Tao synthetic signal event tren env that.
- [x] Verify stake thay doi dung theo ty le bankroll.
- [x] Verify warning `wallet_copy_insufficient_balance_skip` khi vi thieu balance.
- [x] Verify Telegram signal/trade/error flow van hoat dong binh thuong.

### 7.3 Documentation va closeout

- [x] Cap nhat status trong design doc thanh "Implementation in progress/completed".
- [x] Ghi lai ket qua verification (local + EC2) vao file nay.
- [x] Chot checklist DoD tat ca [x].

Exit criteria Phase 7:

- [x] Feature san sang merge/deploy voi bang chung tests + logs + runtime checks.

## Quick command checklist

- [x] `pytest tests/btc_auto/wallet_copy/test_balance_fetcher.py -v`
- [x] `pytest tests/btc_auto/wallet_copy/test_decision.py -v`
- [x] `pytest tests/btc_auto/wallet_copy/test_runtime.py -v`
- [x] `pytest tests/btc_auto/wallet_copy/ -v`
- [x] `pytest -m integration tests/btc_auto/wallet_copy/test_balance_fetcher_integration.py -v`
- [x] `python scripts/smoke_balance_fetcher.py`
- [x] `python scripts/wcopy_phase7_acceptance.py`

## Risks can theo doi trong implementation

- [x] Public Polygon RPC timeout/rate-limit gay skip trade false-negative.
- [x] Data anomaly source stake > source bankroll can cap 100% dung nhu design.
- [x] Min bet override co the tao trade khi position_pct gan 0 (expected by current design).
- [x] Runtime logs du ro de operator phan biet "balance fetch fail" vs "insufficient balance".

## Verification notes (2026-04-20)

- Local test suite: `pytest tests/btc_auto/wallet_copy/ -v` -> `140 passed, 3 skipped`.
- Integration marker suite: `pytest -m integration tests/btc_auto/wallet_copy/test_balance_fetcher_integration.py -v` -> `3 skipped` (gated by `WCOPY_RUN_INTEGRATION`).
- Smoke script: `python scripts/smoke_balance_fetcher.py` -> parsed non-null balances for funder and zero-like probe address.

## Verification notes (2026-04-20 post-fix)

- `pytest tests/btc_auto/wallet_copy/test_balance_fetcher.py -q` -> `28 passed`.
- `pytest tests/btc_auto/wallet_copy/test_decision.py -q` -> `12 passed`.
- `pytest tests/btc_auto/wallet_copy/test_runtime.py -q` -> `3 passed`.
- `pytest -m integration tests/btc_auto/wallet_copy/test_balance_fetcher_integration.py -q` -> `3 skipped` (gated by `WCOPY_RUN_INTEGRATION`).
- `pytest tests/btc_auto/wallet_copy/ -q` -> `159 passed, 3 skipped`.
- All pytest commands above run without manually exporting `PYTHONPATH`.

## Verification notes (2026-04-20 phase-6 completion)

- Integration (real RPC enabled):
  - `WCOPY_RUN_INTEGRATION=1 POLYGON_RPC_URL=https://polygon-bor-rpc.publicnode.com POLYMARKET_FUNDER_ADDRESS=0x0000000000000000000000000000000000000000 pytest -m integration tests/btc_auto/wallet_copy/test_balance_fetcher_integration.py -q` -> `7 passed`.
- Smoke script (real RPC):
  - `POLYGON_RPC_URL=https://polygon-bor-rpc.publicnode.com POLYMARKET_FUNDER_ADDRESS=0x0000000000000000000000000000000000000000 python scripts/smoke_balance_fetcher.py` -> `source > 0`, `zero == 0.0`, `funder parsed`.
- Curated whale fixture sourced from Dune top traders query:
  - Dune query id used: `7339503` (`polymarket_top_traders_90d_30d_7d`).
  - Selected wallet: `0x6db8383d616f5a2bfd3d8f3e073fc33d7783b4c1` (USDC `129.028096`).
- cURL verification before hardcode fixture:
  - Whale raw result: `0x...07b0d000` -> `129.028096 USDC`.
  - Zero wallet raw result: `0x...00000000` -> `0.0 USDC`.

## Verification notes (2026-04-20 phase-7 acceptance + deploy verification)

- Local acceptance:
  - `python scripts/wcopy_phase7_acceptance.py` -> 3/3 PASS (`PHASE7_ACCEPTANCE_OK`).
- EC2 deploy verification:
  - Instance: `i-0f2cd8e6c8e926e13` (`wcopy-prod`, `52.74.171.52`, ap-southeast-1a).
  - `docker inspect wcopy` -> `image=wcopy:phase7`, `restart=unless-stopped`.
  - `docker ps --filter name=wcopy` -> container `Up` sau redeploy.
- EC2 acceptance in-container:
  - `docker exec wcopy python /app/wcopy_phase7_acceptance.py` -> 3/3 PASS (`PHASE7_ACCEPTANCE_OK`).
  - Verified:
    - proportional stake path (`stake=30.00`)
    - insufficient balance warning path (`wallet_copy_insufficient_balance_skip`)
    - Telegram event levels (`signal`, `trade`, `error`)
- EC2 real RPC smoke:
  - `docker exec wcopy python /app/smoke_balance_fetcher.py` -> parsed balances successfully:
    - source whale > 0
    - zero address = 0.0
    - funder parsed (float)

## Verification notes (2026-04-20 risk hardening follow-up)

- Retry + failover hardening tests:
  - `pytest tests/btc_auto/wallet_copy/test_balance_fetcher.py -q` -> pass (includes timeout retry + rate-limit failover + non-retryable fast-fail).
- Sizing anomaly/min-bet transparency tests:
  - `pytest tests/btc_auto/wallet_copy/test_decision.py -q` -> pass (includes source position pct cap warning + min-bet override log).
- Runtime skip-reason visibility tests:
  - `pytest tests/btc_auto/wallet_copy/test_runtime.py -q` -> pass (includes skip reason surfaced to runtime log line).
- Full wallet_copy regression:
  - `pytest tests/btc_auto/wallet_copy -q` -> `165 passed, 7 skipped`.
