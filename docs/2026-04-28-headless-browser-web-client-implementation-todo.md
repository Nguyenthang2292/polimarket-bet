# Headless Browser Web Client Implementation To-Do

Nguon yeu cau: `docs/2026-04-28-headless-browser-web-client.md`  
Ngay tao: 2026-04-28  
Muc tieu: them Grok/Gemini browser-backed clients bang Playwright cho live headless trading bot, giu nguyen enrichment contracts hien co, startup deterministic, co API fallback co kiem soat, va khong lam sai provider circuit/degradation semantics.

## Definition of Done tong

- [ ] `USE_HEADLESS_GROK` va `USE_HEADLESS_GEMINI` co the bat/tat doc lap ma khong pha API-only mode.
- [ ] `main()` goi `await enrichment_service.astart()` truoc khi runtime scan bat dau.
- [ ] Browser startup preflight fail som neu cookie/session/login wall khong hop le.
- [ ] Neu fallback API duoc bat, startup preflight kiem tra ca browser transport va fallback API transport.
- [ ] `GrokWebClient` tuong thich voi `DataGatherer` va `DualSignalExtractor` call sites hien tai.
- [ ] `GeminiWebClient` tuong thich voi `DataGatherer` va `SignalExtractor` call sites hien tai.
- [ ] Fallback web -> API chi xay ra voi transient browser errors va chi khi flag fallback duoc bat.
- [ ] Fallback transport pin theo logical request scope, khong leak sang market khac hay lan enrich khac.
- [ ] Browser adapters duy tri `last_metadata` dung theo spec matrix, khong de stale state bleed sang request sau.
- [ ] Runtime browser auth/session/CAPTCHA/rate-limit errors mo canonical provider circuit `grok`/`gemini` voi `web_*` reasons.
- [ ] Headless shutdown dong Playwright/browser resources qua `await enrichment_service.aclose()`.
- [ ] Build `Dockerfile.headless` cho `linux/arm64` thanh cong sau khi them Playwright dependencies.
- [ ] Co cookie refresh tool local + optional SCP install len EC2.
- [ ] Test matrix env validation, startup preflight, runtime fallback, circuit, va metadata accounting pass.

## Scope file du kien thay doi

### Files moi can tao

- [ ] `src/enrichment/web_session_manager.py`
- [ ] `src/enrichment/grok_web_client.py`
- [ ] `src/enrichment/gemini_web_client.py`
- [ ] `tools/cookie_refresh.py`
- [ ] `docs/2026-04-28-headless-browser-web-client-implementation-todo.md` (file nay)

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
- [ ] `.gitignore`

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

- [ ] Chot ten env vars browser/fallback/cookie theo design:
- [ ] - `USE_HEADLESS_GROK`
- [ ] - `USE_HEADLESS_GEMINI`
- [ ] - `GROK_API_FALLBACK_ENABLED`
- [ ] - `GEMINI_API_FALLBACK_ENABLED`
- [ ] - `GROK_COOKIE_PATH`
- [ ] - `GEMINI_COOKIE_PATH`
- [ ] - `HEADLESS_SCAN_INTERVAL_SEC`
- [ ] - `WEB_CLIENT_TIMEOUT_SEC`
- [ ] - `WEB_CLIENT_HEADLESS`
- [ ] - `CONV_CLEANUP_EVERY_N`
- [ ] - `CONV_KEEP_LAST_N`
- [ ] Chot startup rule:
- [ ] - `_build_enrichment_service()` van sync.
- [ ] - `EnrichmentService.astart()` la startup preflight async duy nhat cho browser mode.
- [ ] - Startup preflight fail -> startup fail, khong mo runtime circuit.
- [ ] Chot logical request scope boundaries cho transport pinning:
- [ ] - `DataGatherer._try_grok_fallback()`
- [ ] - `DualSignalExtractor._grok_extract()`
- [ ] - `SignalExtractor.extract()`
- [ ] - `DataGatherer._try_gemini_search()`
- [ ] Chot metadata matrix cho browser adapters:
- [ ] - browser success
- [ ] - API fallback success
- [ ] - exception path reset clean metadata
- [ ] Chot preflight policy cho fallback API:
- [ ] - Grok fallback preflight = auth/model readiness
- [ ] - Gemini fallback preflight = auth/model resolution readiness
- [ ] - RotatingGemini preflight tung underlying client

Exit criteria Phase 0:

- [ ] Tat ca implementation decisions co boundary ro, khong con mo ho ve startup, transport pinning, hay metadata semantics.

## Phase 1 - Env/config va headless runtime wiring

### 1.1 Env helpers

- [ ] Them `_str_flag(name, default=False)` vao `src/live_trading/headless.py`.
- [ ] Them `_use_headless_grok()`.
- [ ] Them `_use_headless_gemini()`.
- [ ] Them `_grok_api_fallback_enabled()`.
- [ ] Them `_gemini_api_fallback_enabled()`.
- [ ] Them helper resolve cookie path/env timeout neu can de tranh duplicate parse logic.

### 1.2 Env validation matrix

- [ ] Refactor `_REQUIRED_KEYS` de chi luu Polymarket keys always-required.
- [ ] Sua `_validate_env()`:
- [ ] - API-only mode yeu cau `GROK_API_KEY` + Gemini key string.
- [ ] - Browser mode khong fallback khong yeu cau provider API key.
- [ ] - Browser mode co fallback yeu cau provider API key tuong ung.
- [ ] - Khong check cookie file ton tai trong `_validate_env()`.
- [ ] Giu error message ro rang cho tung matrix sai.

### 1.3 Scan interval wiring

- [ ] Them `_resolve_scan_interval()` theo design.
- [ ] Dung `_resolve_scan_interval()` thay cho `settings.paper_scan_interval_sec` trong startup logging.
- [ ] Dung `_resolve_scan_interval()` thay cho `poll_seconds` khi tao `LiveTradingRuntime`.

### 1.4 Main startup/shutdown flow

- [ ] Sua `main()`:
- [ ] - build enrichment service
- [ ] - `await enrichment_service.astart()`
- [ ] - chi sau do moi tao/start runtime
- [ ] Sua `finally`:
- [ ] - `await enrichment_service.aclose()` luon duoc goi
- [ ] - dung best-effort cleanup neu startup fail giua chung
- [ ] Dam bao startup failure van di qua `_send_startup_failure_alert()`.

Exit criteria Phase 1:

- [ ] Headless runtime da co env matrix dung va startup/shutdown hooks san sang cho browser mode.

## Phase 2 - Exception va provider circuit classification

### 2.1 Exception classes

- [ ] Them `GeminiAPIError`.
- [ ] Them `GeminiAuthError`.
- [ ] Them `GeminiRateLimitError`.
- [ ] Them `GeminiBrowserError`.
- [ ] Them `GeminiSessionExpiredError`.
- [ ] Them `GeminiCaptchaError`.
- [ ] Them `GrokBrowserError` neu can.
- [ ] Them `GrokSessionExpiredError`.
- [ ] Them `GrokCaptchaError`.

### 2.2 Operator classification

- [ ] Sua `is_provider_operator_error()` de recognize browser auth/session/CAPTCHA/rate-limit exceptions.
- [ ] Sua `classify_provider_operator_reason()` de map duoc:
- [ ] - `web_auth`
- [ ] - `web_rate_limit`
- [ ] - `web_captcha`
- [ ] - `web_session_expired`
- [ ] - `api_auth`
- [ ] - `api_rate_limit`
- [ ] - `api_billing`
- [ ] Dam bao backward-compatible voi existing API text markers va HTTP status codes.

### 2.3 Alert/log compatibility

- [ ] Kiem tra `provider_circuit.opened` log payload van phu hop voi `TelegramBridge`.
- [ ] Kiem tra `reason` moi khong lam vo dedupe/formatting existing alerts.

Exit criteria Phase 2:

- [ ] Browser/runtime errors co the duoc classify dung thanh startup-fatal hoac runtime-circuit-open semantics.

## Phase 3 - Enrichment service lifecycle and adapter contracts

### 3.1 EnrichmentService lifecycle

- [ ] Them `EnrichmentService.astart()`.
- [ ] Trong `astart()`, dedupe clients theo object id.
- [ ] Trong `astart()`, goi `astart()` neu client co expose.
- [ ] Neu web client own fallback internally, rely vao web client `astart()` de preflight ca hai transports.
- [ ] Them `EnrichmentService.aclose()`.
- [ ] Trong `aclose()`, dedupe clients theo object id.
- [ ] Trong `aclose()`, goi `aclose()` neu client co expose.

### 3.2 Telemetry wrapper compatibility

- [ ] Xac dinh `_PaperApiTelemetryClient` co can passthrough `astart()`/`aclose()` hay khong.
- [ ] Neu can, them `astart()`/`aclose()` forwarding vao wrapper nay.
- [ ] Dam bao telemetry wrapper khong che mat `last_metadata`.

### 3.3 Protocol typing

- [ ] Tao protocol `GrokLike` trong `data_gatherer.py` hoac module protocols rieng.
- [ ] Tao protocol `GeminiLike`.
- [ ] Them `last_metadata: DegradeMetadata` vao protocol can thiet.
- [ ] Sua type hints trong `DataGatherer`.
- [ ] Sua type hints trong `SignalExtractor`.
- [ ] Sua type hints trong `DualSignalExtractor`.

Exit criteria Phase 3:

- [ ] Service lifecycle deterministic va adapter contracts da support browser/API implementations ma khong doi caller behavior.

## Phase 4 - WebSessionManager

### 4.1 Core manager scaffold

- [ ] Tao `src/enrichment/web_session_manager.py`.
- [ ] Implement constructor config cho provider/cookie/base_url/headless/cleanup policy.
- [ ] Luu state browser/context/page/mtime/internal locks.

### 4.2 Startup preflight

- [ ] Implement `start()`:
- [ ] - launch Playwright
- [ ] - tao browser/context/page
- [ ] - load cookies tu file
- [ ] - navigate toi provider base URL
- [ ] - verify auth/session
- [ ] - fail fast neu missing cookie/login wall/CAPTCHA
- [ ] Dam bao `start()` idempotent neu bi goi nhieu lan.

### 4.3 Runtime helpers

- [ ] Implement `get_page()`.
- [ ] Implement `ensure_auth()`.
- [ ] Implement `maybe_reload_cookies()` bang mtime compare.
- [ ] Implement `start_new_conversation()`.
- [ ] Implement `maybe_cleanup()`.
- [ ] Implement `aclose()` dong page/context/browser an toan.

### 4.4 Provider-specific detection

- [ ] Centralize selector lists cho Grok.
- [ ] Centralize selector lists cho Gemini.
- [ ] Distinguish:
- [ ] - auth/session expired
- [ ] - CAPTCHA/bot challenge
- [ ] - rate limit/daily limit
- [ ] - selector drift/browser transient

Exit criteria Phase 4:

- [ ] Co session manager deterministic startup, reload cookie duoc, va phan loai browser states ro rang.

## Phase 5 - GrokWebClient

### 5.1 Client scaffold

- [ ] Tao `src/enrichment/grok_web_client.py`.
- [ ] Expose `WEB_MODEL = "web-default"`.
- [ ] Expose `last_metadata` theo `DegradeMetadata`.
- [ ] Expose `astart()` delegating vao session manager va fallback preflight neu can.
- [ ] Expose `aclose()`.

### 5.2 Browser interaction path

- [ ] Implement `get_latest_model()` tra `WEB_MODEL`.
- [ ] Implement prompt flattening cho `messages`.
- [ ] Implement `chat_complete_with_tools()`:
- [ ] - new conversation
- [ ] - submit prompt
- [ ] - wait response
- [ ] - extract assistant text
- [ ] - cleanup best effort
- [ ] Implement `chat_complete()` tuong tu cho extraction prompt.

### 5.3 Fallback transport pinning

- [ ] Implement request-scope transport pin abstraction cho Grok flow.
- [ ] Dam bao boundary reset bang `finally`.
- [ ] Khi fallback xay ra trong `DualSignalExtractor._grok_extract()`, pin cover ca `chat_complete_with_tools()` va `chat_complete()`.
- [ ] Dam bao pin khong leak sang market khac trong cung `run_cycle()`.

### 5.4 Error and metadata handling

- [ ] Auth/session/CAPTCHA/rate-limit -> raise operator-classified exceptions, khong fallback.
- [ ] Timeout/network/selector drift -> fallback neu duoc enable.
- [ ] Browser success -> set clean metadata.
- [ ] API fallback success -> set `fallback_used=True`, khong danh degraded.
- [ ] Exception path -> reset clean metadata truoc khi raise.

Exit criteria Phase 5:

- [ ] Grok browser adapter da tuong thich voi current callers va khong con risk mixed transport.

## Phase 6 - GeminiWebClient

### 6.1 Client scaffold

- [ ] Tao `src/enrichment/gemini_web_client.py`.
- [ ] Expose `last_metadata`.
- [ ] Expose `astart()` delegating vao session manager va fallback preflight neu can.
- [ ] Expose `aclose()`.

### 6.2 Browser interaction path

- [ ] Implement `complete_with_search()`:
- [ ] - prefer stable search-grounded UI control neu ton tai
- [ ] - fallback sang prompt instruction neu control khong stable
- [ ] Implement `complete()`.
- [ ] Implement response extraction robust voi Gemini DOM variants.

### 6.3 Fallback transport pinning

- [ ] Implement request-scope transport pin abstraction cho `SignalExtractor.extract()`.
- [ ] Dam bao neu complete lan 1 fallback thi lan 2 dung API luon trong cung extract scope.
- [ ] Dam bao pin reset sau khi extract xong.

### 6.4 Error and metadata handling

- [ ] Auth/session/CAPTCHA -> `GeminiAuthError` subclasses.
- [ ] Browser transient -> fallback neu enabled.
- [ ] Browser success -> clean metadata.
- [ ] API fallback success -> `fallback_used=True`.
- [ ] Exception path -> reset clean metadata truoc khi raise.

Exit criteria Phase 6:

- [ ] Gemini browser adapter da support ca search va non-search flows, dung metadata, dung transport boundary.

## Phase 7 - Fallback API preflight helpers

### 7.1 Grok fallback preflight

- [ ] Xac dinh helper preflight cho `GrokClient`:
- [ ] - dung `get_latest_model()` truc tiep, hoac
- [ ] - tao helper readiness method neu muon avoid duplicate side effects
- [ ] Dam bao startup fail som neu Grok API key fallback sai.

### 7.2 Gemini fallback preflight

- [ ] Xac dinh helper preflight cho `GeminiTextClient`:
- [ ] - resolve model/search model readiness
- [ ] - avoid paid generation call
- [ ] Neu can, them helper `astart()` hoac `preflight()` vao `GeminiTextClient`.
- [ ] Sua `RotatingGeminiClient` de preflight tung client ben trong.

### 7.3 Idempotency and cost guard

- [ ] Dam bao preflight khong tao chi phi generation khong can thiet.
- [ ] Dam bao preflight repeatable trong tests.

Exit criteria Phase 7:

- [ ] Browser+fallback startup da truly deterministic cho ca auth/session va fallback API readiness.

## Phase 8 - Integrate web clients vao live headless factory

### 8.1 Factory branching

- [ ] Sua `_build_enrichment_service()`:
- [ ] - build API Grok client chi khi API-only hoac fallback enabled
- [ ] - build API Gemini client chi khi API-only hoac fallback enabled
- [ ] - build WebSessionManager + web client khi browser mode enabled
- [ ] - wire fallback client vao web client chi khi flag enabled
- [ ] - pass resulting clients vao `DataGatherer`, `SignalExtractor`, `DualSignalExtractor`

### 8.2 Backward compatibility

- [ ] Dam bao API-only mode behavior khong doi.
- [ ] Dam bao Telegram `/live_status` va `/provider_reset` khong can doi output.
- [ ] Dam bao provider circuit names van la `grok`/`gemini`.

### 8.3 Runtime metadata behavior

- [ ] Verify degrade/penalty/fallback accounting tren:
- [ ] - browser success
- [ ] - browser runtime auth failure
- [ ] - browser transient + API fallback success
- [ ] - dual extractor Grok fallback path

Exit criteria Phase 8:

- [ ] Headless live trading da dung browser/API clients dung theo env mode ma khong pha current runtime semantics.

## Phase 9 - Cookie refresh tooling

### 9.1 Local headed login tool

- [ ] Tao `tools/cookie_refresh.py`.
- [ ] Support `--provider grok|gemini`.
- [ ] Open headed browser.
- [ ] Cho operator login thu cong.
- [ ] Wait Enter trong terminal.
- [ ] Export cookies ra `.cookies/{provider}.json`.

### 9.2 Optional SCP install

- [ ] Support `--scp-target user@host:path`.
- [ ] Upload bang `scp`.
- [ ] Run remote `chmod 600` bang `ssh`.
- [ ] Print result ro rang.

### 9.3 Safety

- [ ] Khong log cookie contents.
- [ ] Kiem tra `.cookies/` trong `.gitignore`.
- [ ] Handle overwrite/update an toan.

Exit criteria Phase 9:

- [ ] Co workflow refresh cookie local -> EC2/container don gian, lap lai duoc, va khong can Telegram transport.

## Phase 10 - Docker/requirements/EC2 readiness

### 10.1 Python dependencies

- [ ] Them Playwright dependency vao `requirements-headless.txt`.
- [ ] Them package phu tro neu can cho stealth/browser handling.

### 10.2 Dockerfile.headless

- [ ] Cai dat Chromium dependencies can thiet cho ARM64.
- [ ] Cai dat Playwright browser binaries.
- [ ] Verify image van build duoc tren `linux/arm64`.

### 10.3 Runtime cookie mount expectations

- [ ] Cap nhat docs/noi bo expectation `.cookies/` bind-mount.
- [ ] Verify runtime path phu hop voi working directory trong container.

Exit criteria Phase 10:

- [ ] Headless image co the chay browser mode tren EC2 ARM64 ma khong can sua tay sau deploy.

## Phase 11 - Test implementation

### 11.1 Env and startup tests

- [ ] Test API-only requires API keys.
- [ ] Test browser no fallback khong requires provider API keys.
- [ ] Test browser with fallback requires provider API keys.
- [ ] Test `astart()` fail som khi missing cookie.
- [ ] Test `astart()` fail som khi fallback API readiness fail.

### 11.2 Web session manager tests

- [ ] Test `start()` idempotent.
- [ ] Test `maybe_reload_cookies()` chi reload khi mtime doi.
- [ ] Test auth/login wall detection.
- [ ] Test CAPTCHA detection.
- [ ] Test cleanup failures khong fail request.

### 11.3 Grok web client tests

- [ ] Test success path.
- [ ] Test auth error khong fallback.
- [ ] Test timeout/selector error fallback only when enabled.
- [ ] Test fallback pin cover ca hai Grok steps trong extract scope.
- [ ] Test pin reset sau scope xong.
- [ ] Test metadata matrix dung.

### 11.4 Gemini web client tests

- [ ] Test success path cho `complete_with_search()`.
- [ ] Test success path cho `complete()`.
- [ ] Test auth error khong fallback.
- [ ] Test transient fallback pin cover ca hai `complete()` calls trong `SignalExtractor.extract()`.
- [ ] Test pin reset sau scope xong.
- [ ] Test metadata matrix dung.

### 11.5 Integration tests

- [ ] Test provider circuit still uses canonical names.
- [ ] Test Telegram alert van emit khi runtime browser session expire.
- [ ] Test headless shutdown goi `aclose()`.
- [ ] Test no fallback pin leak across markets trong cung `run_cycle()`.

Exit criteria Phase 11:

- [ ] Test suite cover duoc env matrix, startup semantics, fallback semantics, va metadata semantics.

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
