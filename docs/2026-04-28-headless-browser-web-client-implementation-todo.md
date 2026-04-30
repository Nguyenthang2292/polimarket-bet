# Headless Browser Web Client Implementation To-Do

Nguon yeu cau: `docs/2026-04-28-headless-browser-web-client.md`  
Ngay tao: 2026-04-28  
Muc tieu: them Grok/Gemini browser-backed clients bang Playwright cho live headless trading bot, giu nguyen enrichment contracts hien co, startup deterministic, co API fallback co kiem soat, va khong lam sai provider circuit/degradation semantics.

## Definition of Done tong

- [x] `USE_HEADLESS_GROK` va `USE_HEADLESS_GEMINI` co the bat/tat doc lap ma khong pha API-only mode.
- [x] `main()` goi `await enrichment_service.astart()` truoc khi runtime scan bat dau.
- [x] Browser startup preflight fail som neu cookie/session/login wall khong hop le.
- [x] Neu fallback API duoc bat, startup preflight kiem tra ca browser transport va fallback API transport.
- [x] `GrokWebClient` tuong thich voi `DataGatherer` va `DualSignalExtractor` call sites hien tai.
- [x] `GeminiWebClient` tuong thich voi `DataGatherer` va `SignalExtractor` call sites hien tai.
- [x] Fallback web -> API chi xay ra voi transient browser errors va chi khi flag fallback duoc bat.
- [x] Fallback transport pin theo logical request scope, khong leak sang market khac hay lan enrich khac.
- [x] Browser adapters duy tri `last_metadata` dung theo spec matrix, khong de stale state bleed sang request sau.
- [x] Runtime browser auth/session/CAPTCHA/rate-limit errors mo canonical provider circuit `grok`/`gemini` voi `web_*` reasons.
- [x] Headless shutdown dong Playwright/browser resources qua `await enrichment_service.aclose()`.
- [ ] Build `Dockerfile.headless` cho `linux/arm64` thanh cong sau khi them Playwright dependencies.
- [x] Co cookie refresh tool local + optional SCP install len EC2.
- [ ] Test matrix env validation, startup preflight, runtime fallback, circuit, va metadata accounting pass.

## Scope file du kien thay doi

### Files moi can tao

- [ ] `src/enrichment/web_session_manager.py`
- [ ] `src/enrichment/grok_web_client.py`
- [ ] `src/enrichment/gemini_web_client.py`
- [x] `tools/cookie_refresh.py`
- [x] `docs/2026-04-28-headless-browser-web-client-implementation-todo.md` (file nay)

### Files hien co can sua

- [ ] `src/live_trading/headless.py`
- [ ] `src/enrichment/enrichment_service.py`
- [ ] `src/enrichment/exceptions.py`
- [ ] `src/enrichment/provider_circuit.py`
- [ ] `src/enrichment/data_gatherer.py`
- [ ] `src/enrichment/dual_signal_extractor.py`
- [ ] `src/enrichment/signal_extractor.py`
- [ ] `src/enrichment/gemini_text_client.py` (neu can helper preflight)
- [ ] `src/enrichment/rotating_gemini_client.py` (neu can helper preflight moi key)
- [ ] `requirements-headless.txt`
- [ ] `Dockerfile.headless`
- [x] `.gitignore`

### Test files du kien them/sua

- [ ] `tests/live_trading/test_headless.py`
- [ ] `tests/enrichment/test_provider_circuit.py`
- [ ] `tests/enrichment/test_data_gatherer.py`
- [ ] `tests/enrichment/test_signal_extractor.py`
- [ ] `tests/enrichment/test_dual_signal_extractor.py`
- [ ] `tests/enrichment/test_enrichment_service.py` (neu chua co thi tao moi)
- [ ] `tests/enrichment/test_web_session_manager.py`
- [ ] `tests/enrichment/test_grok_web_client.py`
- [ ] `tests/enrichment/test_gemini_web_client.py`

## Phase 0 - Final contracts and implementation boundaries

**STATUS: COMPLETE ✅ (2026-04-29)**

**Reference:** `docs/2026-04-29-phase0-decisions-frozen.md` — All decisions finalized and frozen below.

### Decisions Finalized

- [x] **Env vars** frozen (14 vars, 3 validation matrices):
  - [x] `USE_HEADLESS_GROK`, `USE_HEADLESS_GEMINI`
  - [x] `GROK_API_FALLBACK_ENABLED`, `GEMINI_API_FALLBACK_ENABLED`
  - [x] `GROK_COOKIE_PATH`, `GEMINI_COOKIE_PATH`
  - [x] `GROK_PROFILE_DIR`, `GEMINI_PROFILE_DIR` (optional, profile preferred over cookie)
  - [x] `HEADLESS_SCAN_INTERVAL_SEC`, `WEB_CLIENT_TIMEOUT_SEC`
  - [x] `WEB_CLIENT_HEADLESS`, `WEB_CLIENT_DISPLAY`
  - [x] `CONV_CLEANUP_EVERY_N`, `CONV_KEEP_LAST_N`

- [x] **EC2 browser strategy** finalized:
  - [x] Headless (default, `WEB_CLIENT_HEADLESS=true`): no virtual display required, smaller Docker footprint.
  - [x] Headed (`WEB_CLIENT_HEADLESS=false`): EC2 with virtual display (xvfb), not physical monitor.
  - [x] Profile dir preferred over cookie JSON for persistence; cookie JSON is fallback/bootstrap.
  - [x] Cookie refresh via `tools/cookie_refresh.py` + optional SCP to EC2.

- [x] **Startup rules** finalized:
  - [x] `_build_enrichment_service()` remains synchronous.
  - [x] `EnrichmentService.astart()` is the single async preflight hook for browser mode.
  - [x] Startup preflight failure → process abort, no recovery circuit.
  - [x] Shutdown always calls `await enrichment_service.aclose()`.

- [x] **Logical request scope boundaries** finalized (transport pinning):
  - [x] `DataGatherer._try_grok_fallback()`: 1 scope, covers `get_latest_model()` + `chat_complete_with_tools()`.
  - [x] `DualSignalExtractor._grok_extract()`: 1 scope, covers `get_latest_model()` + `chat_complete_with_tools()` + `chat_complete()`.
  - [x] `SignalExtractor.extract()`: 1 scope, covers both `complete()` calls.
  - [x] `DataGatherer._try_gemini_search()`: 1 scope, covers `complete_with_search()`.
  - [x] Pin is per-instance on web client, resets after each scope, no leak across markets.

- [x] **Metadata matrix** finalized (for browser adapters):
  - [x] Browser success: clean metadata, `fallback_used=False`, `is_degraded=False`.
  - [x] Browser → API fallback success: clean metadata, `fallback_used=True`, `is_degraded=False`.
  - [x] Auth/rate/CAPTCHA path: exception raised, metadata reset to clean before raise.
  - [x] Transient (no fallback): exception raised, metadata reset to clean before raise.

- [x] **Preflight policy** for fallback API finalized:
  - [x] Grok fallback: `get_latest_model()` or `/v1/models` (non-generation) validates auth + model readiness.
  - [x] Gemini fallback: model resolution readiness check (non-generation).
  - [x] RotatingGeminiClient fallback: preflight all underlying configured keys.
  - [x] Startup abort if any fallback API preflight fails.
  - [x] Idempotent, repeatable, zero extra paid generation cost.

- [x] **Provider circuit strategy** finalized:
  - [x] Keep `grok`/`gemini` provider names in v1 (no `grok_web`/`gemini_web` split).
  - [x] Add `web_*` reason codes: `web_auth`, `web_rate_limit`, `web_captcha`, `web_session_expired`.
  - [x] Backward compatible with existing status, commands, degradation, and Telegram alerting.

Exit criteria Phase 0:

- [x] All implementation decisions have clear boundaries.
- [x] No open questions about startup, transport pinning, or metadata semantics.
- [x] All decisions documented in `docs/2026-04-29-phase0-decisions-frozen.md`.
- [x] **Ready for Phase 1 implementation.**

## Phase 1 - Env/config va headless runtime wiring

**STATUS: COMPLETE ✅ (2026-04-29)**

### 1.1 Env helpers

- [x] Them `_str_flag(name, default=False)` vao `src/live_trading/headless.py`.
- [x] Them `_use_headless_grok()`.
- [x] Them `_use_headless_gemini()`.
- [x] Them `_grok_api_fallback_enabled()`.
- [x] Them `_gemini_api_fallback_enabled()`.
- [x] Them helper resolve cookie path/env timeout neu can de tranh duplicate parse logic.

### 1.2 Env validation matrix

- [x] Refactor `_REQUIRED_KEYS` de chi luu Polymarket keys always-required.
- [x] Sua `_validate_env()`:
- [x] - API-only mode yeu cau `GROK_API_KEY` + Gemini key string.
- [x] - Browser mode khong fallback khong yeu cau provider API key.
- [x] - Browser mode co fallback yeu cau provider API key tuong ung.
- [x] - Khong check cookie file ton tai trong `_validate_env()`.
- [x] Giu error message ro rang cho tung matrix sai.

### 1.3 Scan interval wiring

- [x] Them `_resolve_scan_interval()` theo design.
- [x] Dung `_resolve_scan_interval()` thay cho `settings.paper_scan_interval_sec` trong startup logging.
- [x] Dung `_resolve_scan_interval()` thay cho `poll_seconds` khi tao `LiveTradingRuntime`.

### 1.4 Main startup/shutdown flow

- [x] Sua `main()`:
- [x] - build enrichment service
- [x] - `await enrichment_service.astart()`
- [x] - chi sau do moi tao/start runtime
- [x] Sua `finally`:
- [x] - `await enrichment_service.aclose()` luon duoc goi
- [x] - dung best-effort cleanup neu startup fail giua chung
- [x] Dam bao startup failure van di qua `_send_startup_failure_alert()`.

Exit criteria Phase 1:

- [x] Headless runtime da co env matrix dung va startup/shutdown hooks san sang cho browser mode.

## Phase 2 - Exception va provider circuit classification

### 2.1 Exception classes

- [x] Them `GeminiAPIError`.
- [x] Them `GeminiAuthError`.
- [x] Them `GeminiRateLimitError`.
- [x] Them `GeminiBrowserError`.
- [x] Them `GeminiSessionExpiredError`.
- [x] Them `GeminiCaptchaError`.
- [x] Them `GrokBrowserError` neu can.
- [x] Them `GrokSessionExpiredError`.
- [x] Them `GrokCaptchaError`.

### 2.2 Operator classification

- [x] Sua `is_provider_operator_error()` de recognize browser auth/session/CAPTCHA/rate-limit exceptions.
- [x] Sua `classify_provider_operator_reason()` de map duoc:
- [x] - `web_auth`
- [x] - `web_rate_limit`
- [x] - `web_captcha`
- [x] - `web_session_expired`
- [x] - `api_auth`
- [x] - `api_rate_limit`
- [x] - `api_billing`
- [x] Dam bao backward-compatible voi existing API text markers va HTTP status codes.

### 2.3 Alert/log compatibility

- [x] Kiem tra `provider_circuit.opened` log payload van phu hop voi `TelegramBridge`.
- [x] Kiem tra `reason` moi khong lam vo dedupe/formatting existing alerts.

Exit criteria Phase 2:

- [x] Browser/runtime errors co the duoc classify dung thanh startup-fatal hoac runtime-circuit-open semantics.

## Phase 3 - Enrichment service lifecycle and adapter contracts

### 3.1 EnrichmentService lifecycle

- [x] Them `EnrichmentService.astart()`.
- [x] Trong `astart()`, dedupe clients theo object id.
- [x] Trong `astart()`, goi `astart()` neu client co expose.
- [x] Neu web client own fallback internally, rely vao web client `astart()` de preflight ca hai transports.
- [x] Them `EnrichmentService.aclose()`.
- [x] Trong `aclose()`, dedupe clients theo object id.
- [x] Trong `aclose()`, goi `aclose()` neu client co expose.

### 3.2 Telemetry wrapper compatibility

- [x] Xac dinh `_PaperApiTelemetryClient` co can passthrough `astart()`/`aclose()` hay khong.
- [x] Neu can, them `astart()`/`aclose()` forwarding vao wrapper nay.
- [x] Dam bao telemetry wrapper khong che mat `last_metadata`.

### 3.3 Protocol typing

- [x] Tao protocol `GrokLike` trong `src/enrichment/protocols.py`.
- [x] Tao protocol `GeminiLike`.
- [x] Them `last_metadata: DegradeMetadata` vao protocol can thiet.
- [x] Sua type hints trong `DataGatherer`.
- [x] Sua type hints trong `SignalExtractor`.
- [x] Sua type hints trong `DualSignalExtractor`.

Exit criteria Phase 3:

- [x] Service lifecycle deterministic va adapter contracts da support browser/API implementations ma khong doi caller behavior.

## Phase 4 - WebSessionManager

### 4.1 Core manager scaffold

- [x] Tao `src/enrichment/web_session_manager.py`.
- [x] Implement constructor config cho provider/cookie/profile/base_url/headless/display/cleanup policy.
- [x] Luu state browser/context/page/mtime/internal locks.
- [x] Support two auth material modes:
- [x] - persistent Chrome profile via `*_PROFILE_DIR`
- [x] - Playwright storage state cookie JSON via `*_COOKIE_PATH`
- [x] Uu tien `*_PROFILE_DIR` neu ca profile va cookie path deu duoc cau hinh.

### 4.2 Startup preflight

- [x] Implement `start()`:
- [x] - launch Playwright
- [x] - tao browser/context/page
- [x] - neu co profile dir, dung `launch_persistent_context(user_data_dir=...)`
- [x] - neu khong co profile dir, load cookies tu file bang `storage_state`
- [x] - navigate toi provider base URL
- [x] - verify auth/session
- [x] - fail fast neu missing cookie/login wall/CAPTCHA
- [x] Neu `WEB_CLIENT_HEADLESS=false`, launch headed Chrome va rely vao `DISPLAY`/virtual display tren EC2.
- [x] Neu `WEB_CLIENT_DISPLAY` co gia tri, set/use display expectation trong startup logs/runbook.
- [x] Dam bao `start()` idempotent neu bi goi nhieu lan.

### 4.3 runtime helpers

- [x] Implement `get_page()`.
- [x] Implement `ensure_auth()`.
- [x] Implement `maybe_reload_cookies()` bang mtime compare.
- [x] Implement `start_new_conversation()`.
- [x] Implement `maybe_cleanup()`.
- [x] Implement `aclose()` dong page/context/browser an toan.

### 4.4 Conversation/dialog cleanup anti-overflow

- [x] `maybe_cleanup()` chi chay moi `CONV_CLEANUP_EVERY_N` successful requests, khong chay tren moi request.
- [x] `maybe_cleanup()` giu lai toi thieu `CONV_KEEP_LAST_N` conversations/dialogs gan nhat.
- [x] Grok cleanup:
- [x] - detect danh sach conversation/dialog trong sidebar/history.
- [x] - delete/archive conversations cu hon keep window bang provider UI controls.
- [x] - neu selector delete/archive drift, log warning va khong fail request.
- [x] Gemini cleanup:
- [x] - detect danh sach conversation/dialog/recent chats.
- [x] - delete/archive conversations cu hon keep window bang provider UI controls.
- [x] - neu selector delete/archive drift, log warning va khong fail request.
- [x] Cleanup phai serialized cung browser lock cua provider de tranh xoa nham khi request dang submit.
- [x] Cleanup phai co timeout rieng ngan hon request timeout chinh va never request-critical.
- [x] Neu provider khong expose stable delete/archive controls, fallback toi new conversation only va emit warning metric/log.

### 4.5 Provider-specific detection

- [x] Centralize selector lists cho Grok.
- [x] Centralize selector lists cho Gemini.
- [x] Distinguish:
- [x] - auth/session expired
- [x] - CAPTCHA/bot challenge
- [x] - rate limit/daily limit
- [x] - selector drift/browser transient

Exit criteria Phase 4:

- [x] Co session manager deterministic startup, reload cookie duoc, va phan loai browser states ro rang.

## Phase 5 - GrokWebClient

### 5.1 Client scaffold

- [x] Tao `src/enrichment/grok_web_client.py`.
- [x] Expose `WEB_MODEL = "web-default"`.
- [x] Expose `last_metadata` theo `DegradeMetadata`.
- [x] Expose `astart()` delegating vao session manager va fallback preflight neu can.
- [x] Expose `aclose()`.

### 5.2 Browser interaction path

- [x] Implement `get_latest_model()` tra `WEB_MODEL`.
- [x] Implement prompt flattening cho `messages`.
- [x] Implement `chat_complete_with_tools()`:
- [x] - new conversation
- [x] - submit prompt
- [x] - wait response
- [x] - extract assistant text
- [x] - cleanup best effort
- [x] Implement `chat_complete()` tuong tu cho extraction prompt.

### 5.3 Fallback transport pinning

- [x] Implement request-scope transport pin abstraction cho Grok flow.
- [x] Dam bao boundary reset bang `finally`.
- [x] Khi fallback xay ra trong `DualSignalExtractor._grok_extract()`, pin cover ca `chat_complete_with_tools()` va `chat_complete()`.
- [x] Dam bao pin khong leak sang market khac trong cung `run_cycle()`.

### 5.4 Error and metadata handling

- [x] Auth/session/CAPTCHA/rate-limit -> raise operator-classified exceptions, khong fallback.
- [x] Timeout/network/selector drift -> fallback neu duoc enable.
- [x] Browser success -> set clean metadata.
- [x] API fallback success -> set `fallback_used=True`, khong danh degraded.
- [x] Exception path -> reset clean metadata truoc khi raise.

Exit criteria Phase 5:

- [x] Grok browser adapter da tuong thich voi current callers va khong con risk mixed transport.

## Phase 6 - GeminiWebClient

### 6.1 Client scaffold

- [x] Tao `src/enrichment/gemini_web_client.py`.
- [x] Expose `last_metadata`.
- [x] Expose `astart()` delegating vao session manager va fallback preflight neu can.
- [x] Expose `aclose()`.

### 6.2 Browser interaction path

- [x] Implement `complete_with_search()`:
- [x] - prefer stable search-grounded UI control neu ton tai
- [x] - fallback sang prompt instruction neu control khong stable
- [x] Implement `complete()`.
- [x] Implement response extraction robust voi Gemini DOM variants.

### 6.3 Fallback transport pinning

- [x] Implement request-scope transport pin abstraction cho `SignalExtractor.extract()`.
- [x] Dam bao neu complete lan 1 fallback thi lan 2 dung API luon trong cung extract scope.
- [x] Dam bao pin reset sau khi extract xong.

### 6.4 Error and metadata handling

- [x] Auth/session/CAPTCHA -> `GeminiAuthError` subclasses.
- [x] Browser transient -> fallback neu enabled.
- [x] Browser success -> clean metadata.
- [x] API fallback success -> `fallback_used=True`.
- [x] Exception path -> reset clean metadata truoc khi raise.

Exit criteria Phase 6:

- [x] Gemini browser adapter da support ca search va non-search flows, dung metadata, dung transport boundary.

## Phase 7 - Fallback API preflight helpers

### 7.1 Grok fallback preflight

- [x] Xac dinh helper preflight cho `GrokClient`:
- [x] - dung `get_latest_model()` truc tiep, hoac
- [x] - tao helper readiness method neu muon avoid duplicate side effects
- [x] Dam bao startup fail som neu Grok API key fallback sai.

### 7.2 Gemini fallback preflight

- [x] Xac dinh helper preflight cho `GeminiTextClient`:
- [x] - resolve model/search model readiness
- [x] - avoid paid generation call
- [x] Neu can, them helper `astart()` hoac `preflight()` vao `GeminiTextClient`.
- [x] Sua `RotatingGeminiClient` de preflight tung client ben trong.

### 7.3 Idempotency and cost guard

- [x] Dam bao preflight khong tao chi phi generation khong can thiet.
- [x] Dam bao preflight repeatable trong tests.

Exit criteria Phase 7:

- [x] Browser+fallback startup da truly deterministic cho ca auth/session va fallback API readiness.

## Phase 8 - Integrate web clients vao live headless factory

### 8.1 Factory branching

- [x] Sua `_build_enrichment_service()`:
- [x] - build API Grok client chi khi API-only hoac fallback enabled
- [x] - build API Gemini client chi khi API-only hoac fallback enabled
- [x] - build WebSessionManager + web client khi browser mode enabled
- [x] - wire fallback client vao web client chi khi flag enabled
- [x] - pass resulting clients vao `DataGatherer`, `SignalExtractor`, `DualSignalExtractor`

### 8.2 Backward compatibility

- [x] Dam bao API-only mode behavior khong doi.
- [x] Dam bao Telegram `/live_status` va `/provider_reset` khong can doi output.
- [x] Dam bao provider circuit names van la `grok`/`gemini`.

### 8.3 Runtime metadata behavior

- [x] Verify degrade/penalty/fallback accounting tren:
- [x] - browser success
- [x] - browser runtime auth failure
- [x] - browser transient + API fallback success
- [x] - dual extractor Grok fallback path

Exit criteria Phase 8:

- [x] Headless live trading da dung browser/API clients dung theo env mode ma khong pha current runtime semantics.

## Phase 9 - Cookie refresh tooling

### 9.1 Local headed login tool

- [x] Tao `tools/cookie_refresh.py`.
- [x] Support `--provider grok|gemini`.
- [x] Open headed browser.
- [x] Cho operator login thu cong.
- [x] Wait Enter trong terminal.
- [x] Export cookies ra `.cookies/{provider}.json`.

### 9.2 Optional SCP install

- [x] Support `--scp-target user@host:path`.
- [x] Upload bang `scp`.
- [x] Run remote `chmod 600` bang `ssh`.
- [x] Print result ro rang.

### 9.3 Safety

- [x] Khong log cookie contents.
- [x] Kiem tra `.cookies/` trong `.gitignore`.
- [x] Handle overwrite/update an toan.

Exit criteria Phase 9:

- [x] Co workflow refresh cookie local -> EC2/container don gian, lap lai duoc, va khong can Telegram transport.

## Phase 10 - Docker/requirements/EC2 readiness

### 10.1 Python dependencies

- [x] Them Playwright dependency vao `requirements-headless.txt`.
- [x] Them package phu tro neu can cho stealth/browser handling (`playwright-stealth`).
- [x] Them dependency OS cho headed Chrome trong virtual display neu Docker image tu host.

### 10.2 Dockerfile.headless

- [x] Cai dat Chromium dependencies can thiet cho ARM64.
- [x] Cai dat Playwright browser binaries.
- [x] Cai dat va expose startup path cho virtual display (`Xvfb`).
- [x] Dam bao Chrome co the launch `headless=False` ben trong container/EC2 virtual display.
- [ ] Verify image van build duoc tren `linux/arm64` (local Docker daemon unavailable in current review; CI workflow has buildx step but needs passing run evidence).

### 10.3 Runtime cookie mount expectations

- [x] Cap nhat docs/noi bo expectation `.cookies/` bind-mount.
- [x] Verify runtime path phu hop voi working directory trong container.
- [x] Cap nhat docs/noi bo expectation browser profile bind-mount:
- [x] - local profile export path: `.cookies/.chrome-real-grok`
- [x] - local profile export path: `.cookies/.chrome-real-gemini`
- [x] - EC2 profile path: `/opt/polimarket-bet/browser-profiles/grok`
- [x] - EC2 profile path: `/opt/polimarket-bet/browser-profiles/gemini`
- [x] - container mount path: `/app/browser-profiles/grok`
- [x] - container mount path: `/app/browser-profiles/gemini`
- [x] - env: `GROK_PROFILE_DIR=/app/browser-profiles/grok`
- [x] - env: `GEMINI_PROFILE_DIR=/app/browser-profiles/gemini`
- [x] 2026-04-30 code default updated: browser clients now default to headed Chrome (`WEB_CLIENT_HEADLESS=false`) and persistent profile dirs (`browser-profiles/grok`, `browser-profiles/gemini`), with Docker pinning `/app/browser-profiles/*`.
- [x] Ghi ro profile dir chua nhieu secret hon cookie JSON va phai duoc chmod/chown han che.
- [x] Ghi ro khong chay cung mot Chrome profile song song tren nhieu process/container.
- [x] Ghi ro profile phai clean lock files truoc khi zip/upload:
- [x] - `SingletonLock`
- [x] - `SingletonCookie`
- [x] - `SingletonSocket`

### 10.4 Persistent profile transfer workflow

- [x] Them runbook local login bang Chrome profile rieng:
- [x] - `python tools/cookie_refresh.py --provider grok --chrome-login-only --profile-dir ".cookies/.chrome-real-grok"`
- [x] - `python tools/cookie_refresh.py --provider gemini --chrome-login-only --profile-dir ".cookies/.chrome-real-gemini"`
- [x] Dong tat ca Chrome windows dung profile do truoc khi nen/upload.
- [x] Nen profile directory, khong chi `.cookies/grok.json`/`.cookies/gemini.json`.
- [x] Upload profile archive len EC2.
- [x] Giai nen profile vao `/opt/polimarket-bet/browser-profiles/grok`.
- [x] Giai nen profile vao `/opt/polimarket-bet/browser-profiles/gemini`.
- [x] Set owner/permission chi runtime user doc/ghi duoc profile.
- [x] Neu van upload cookie JSON, coi cookie JSON la fallback/debug artifact, khong phai Grok production primary.
- [x] Neu van upload cookie JSON, coi cookie JSON la fallback/debug artifact, khong phai Gemini production primary.

### 10.5 Manual reauth workflow on EC2

- [x] Ho tro runbook operator vao EC2 virtual display bang `xpra`/VNC/noVNC/SSH tunnel.
- [x] Khi startup/runtime gap Cloudflare/login wall:
- [x] - pause/disable provider web path
- [x] - emit Telegram alert manual reauth required
- [x] - operator mo virtual display, solve verification/login trong persistent profile
- [x] - restart service hoac trigger provider reset sau khi reauth xong.
- [x] Khong retry vo han khi Cloudflare/security verification xuat hien.

Exit criteria Phase 10:

- [ ] Headless image co the chay browser mode tren EC2 ARM64 bang headed Chrome trong virtual display va persistent profile ma khong can sua tay sau deploy.

## Phase 11 - Test implementation

### 11.1 Env and startup tests

- [x] Test API-only requires API keys.
- [x] Test browser no fallback khong requires provider API keys.
- [x] Test browser with fallback requires provider API keys.
- [x] Test `astart()` fail som khi missing cookie.
- [x] Test `astart()` fail som khi fallback API readiness fail.

### 11.2 Web session manager tests

- [x] Test `start()` idempotent.
- [x] Test `maybe_reload_cookies()` chi reload khi mtime doi.
- [x] Test auth/login wall detection.
- [x] Test CAPTCHA detection.
- [x] Test cleanup failures khong fail request.
- [x] Test cleanup chi chay theo `CONV_CLEANUP_EVERY_N`.
- [x] Test cleanup giu lai `CONV_KEEP_LAST_N` conversations/dialogs gan nhat.
- [x] Test Grok/Gemini cleanup selector drift khong fail request.

### 11.3 Grok web client tests

- [x] Test success path.
- [x] Test auth error khong fallback.
- [x] Test timeout/selector error fallback only when enabled.
- [x] Test fallback pin cover ca hai Grok steps trong extract scope.
- [x] Test pin reset sau scope xong.
- [x] Test metadata matrix dung.

### 11.4 Gemini web client tests

- [x] Test success path cho `complete_with_search()`.
- [x] Test success path cho `complete()`.
- [x] Test auth error khong fallback.
- [x] Test transient fallback pin cover ca hai `complete()` calls trong `SignalExtractor.extract()`.
- [x] Test pin reset sau scope xong.
- [x] Test metadata matrix dung.

### 11.5 Integration tests

- [x] Test provider circuit still uses canonical names.
- [x] Test Telegram alert van emit khi runtime browser session expire.
- [x] Test headless shutdown goi `aclose()`.
- [x] Test no fallback pin leak across markets trong cung `run_cycle()`.

Exit criteria Phase 11:

- [x] Test suite cover duoc env matrix, startup semantics, fallback semantics, va metadata semantics.

## Phase 12 - Smoke test and rollout checklist

- [ ] Build local `Dockerfile.headless`.
- [ ] Chay local smoke test voi:
- [ ] - Grok browser only
- [ ] - Gemini browser only
- [ ] - browser + fallback
- [ ] Chay smoke test startup failure voi missing cookie file.
- [ ] Chay smoke test runtime fallback bang cach inject transient browser failure.
- [ ] Verify `HEADLESS_SCAN_INTERVAL_SEC` duoc ap dung khi browser mode bat.
- [ ] Verify browser contexts dong sach khi stop process.
- [ ] Verify `docker buildx build --platform linux/arm64 -f Dockerfile.headless .` pass.

Exit criteria Phase 12:

- [ ] Implementation san sang merge/deploy voi checklist verify ro rang.

Smoke notes:

- [x] Local cookie export for Grok passed via two-step real Chrome flow: `--chrome-login-only` then `--chrome-export-only`.
- [x] `.cookies/grok.json` validated with 67 cookies including `.grok.com`/`.x.ai` SSO and Cloudflare clearance cookies; not Cloudflare challenge-only.
- [x] Added `tools/grok_prompt_smoke.py` for one-prompt Grok UI smoke testing.
- [x] Headed Grok smoke passed with exported cookies; prompt `Reply with exactly: PONG3` returned `PONG3`.
- [ ] Headless Grok smoke is blocked by Cloudflare/security verification even with valid cookies, Chrome channel, and basic anti-automation init script.
- [ ] Production Grok/Gemini browser path should use headed Chrome in virtual display plus persistent profile as primary EC2 strategy.
- [x] 2026-04-30 local credential export refreshed: `.cookies/grok.json` and `.cookies/gemini.json` generated from persistent Chrome profiles.
- [x] 2026-04-30 Gemini headless smoke passed with persistent profile and `MarketPromptBuilder.build_gemini_search_prompt()` sample prompt; response saved under `logs/`.
- [x] 2026-04-30 Gemini headless delete smoke passed on a newly-created smoke conversation; delete result saved under `logs/headless_delete_smoke_gemini_*.json`.
- [x] 2026-04-30 Grok headless preflight now fails fast as `GrokCaptchaError` when Cloudflare/security verification appears.
- [x] 2026-04-30 Grok headed persistent-profile smoke starts and submits the `MarketPromptBuilder.build_search_prompt()` prompt with `web_search`/`x_search` tools, but currently hits provider `High Demand` and is classified as `GrokBrowserRateLimitError`.
- [x] 2026-04-30 production guard added: when Grok startup in headless mode hits `web_captcha`, `GrokWebClient.astart()` auto-switches to virtual-display mode (`headless=False`) and retries startup once.

## Verification commands du kien

- [ ] `pytest tests/live_trading/test_headless.py`
- [ ] `pytest tests/enrichment/test_provider_circuit.py`
- [ ] `pytest tests/enrichment/test_data_gatherer.py`
- [ ] `pytest tests/enrichment/test_signal_extractor.py`
- [ ] `pytest tests/enrichment/test_dual_signal_extractor.py`
- [ ] `pytest tests/enrichment/test_web_session_manager.py`
- [ ] `pytest tests/enrichment/test_grok_web_client.py`
- [ ] `pytest tests/enrichment/test_gemini_web_client.py`
- [ ] `docker buildx build --platform linux/arm64 -f Dockerfile.headless .`

## Open notes for implementer

- [ ] Khong luu transport pin state theo global mutable flag khong reset; phai co scope boundary ro + `finally`.
- [ ] Khong bien transport fallback thanh scoring penalty neu chua sua upstream scoring rules.
- [ ] Khong dung Telegram la cookie transport.
- [ ] Khong silent fallback sang API khi flag fallback tat.
- [ ] Khong de startup browser pass neu fallback API misconfigured trong mode co fallback.
