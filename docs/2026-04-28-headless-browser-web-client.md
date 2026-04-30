# Headless Browser Web Client Architecture

**Date:** 2026-04-28  
**Status:** Revised - ready for implementation  
**Scope:** Add optional Playwright-based Grok/Gemini web clients for the live headless trading bot.

---

## Executive Summary

Implement optional browser-backed LLM clients for Grok and Gemini while preserving the existing enrichment pipeline contracts. The web clients are adapter-compatible with current callers, keep browser access serialized per provider, expose the same public methods as the current API clients, and can optionally fall back to the existing API clients when the browser path fails with a transient/unknown error.

The implementation must **not** make API fallback implicit. If API fallback is enabled, the corresponding API key remains required. If fallback is disabled, browser failures degrade/skip according to the existing provider circuit behavior.

The implementation must also prefer **deterministic startup** over first-request discovery. Enabled browser providers are preflight-started before the live runtime begins scanning, so missing cookie files, expired sessions, or login walls fail startup immediately instead of surfacing only on the first market scan.

---

## Goals

- Reduce paid API usage by routing selected Grok/Gemini calls through authenticated web sessions.
- Keep `DataGatherer`, `SignalExtractor`, and `DualSignalExtractor` behavior largely unchanged.
- Avoid runaway API spend when web auth expires.
- Make startup validation, circuit breaker behavior, and Playwright lifecycle deterministic.
- Keep v1 small enough to implement and test safely.

## Non-Goals

- No automatic OAuth/login flow.
- No CAPTCHA solving.
- No multi-browser parallelism per provider.
- No provider circuit split into `grok_web` / `gemini_web` in v1.
- No encrypted cookie store in v1. Cookies are protected by filesystem permissions and `.gitignore`.

---

## Current Code Constraints

The existing pipeline has these hard contracts:

- `DataGatherer` calls `grok_client.get_latest_model()` before `chat_complete_with_tools()`.
- `DualSignalExtractor` calls `grok_client.get_latest_model()`, then `chat_complete_with_tools()`, then `chat_complete()`.
- `SignalExtractor` calls `gemini_client.complete()` twice.
- `DataGatherer` calls `gemini_client.complete_with_search()`.
- `ProviderCircuitBreaker.ProviderName` currently accepts only `"grok"` and `"gemini"`.
- Telegram status and commands are hard-coded around `"grok"` and `"gemini"`.
- `_build_enrichment_service()` is synchronous today.

Design implication: v1 web clients must match the existing client interfaces instead of requiring wide caller changes.

---

## Decisions

| # | Decision | Rationale |
|---|---|---|
| 1 | Use Playwright browser clients behind the existing client interfaces. | Limits changes to construction/lifecycle and keeps enrichment logic stable. |
| 2 | Keep provider circuit names as `grok` and `gemini` in v1. | Avoids changing status, commands, preflight, tests, and alerting all at once. |
| 3 | Add explicit API fallback flags. | Prevents hidden paid API usage and makes env validation correct. |
| 4 | Auth/rate-limit/CAPTCHA errors never fallback to API by default. | These are operator/account states, not transient browser failures. |
| 5 | Browser timeout/network/selector errors may fallback only when fallback flag is enabled and API key exists. | Maintains availability without surprise cost. |
| 6 | Keep `_build_enrichment_service()` synchronous, but add explicit async startup preflight via `EnrichmentService.astart()`. | Preserves current construction flow while making headless startup deterministic. |
| 7 | Cookie transfer uses local file + optional SSH/SCP install, not Telegram bot self-message. | Telegram Bot API cannot reliably read messages sent by the same bot via `getUpdates`; SSH/SCP is simpler and deterministic for EC2. |
| 8 | One browser page per provider, protected by an async lock. | Current workload does not require parallel browser sessions; serialization avoids page races. |
| 9 | New chat per request, cleanup optional. | Avoids context carryover; cleanup is best-effort and must never break enrichment. |
| 10 | Browser-to-API fallback is pinned for the remainder of the current logical request scope once triggered. | Prevents mixed web/API transport within the same extraction flow without leaking fallback state to later markets. |
| 11 | Browser adapters must maintain `last_metadata` using `DegradeMetadata`, just like current routed clients. | Preserves degradation, penalty, and fallback accounting already consumed by the pipeline. |

---

## Runtime Modes

### Browser without API fallback

```dotenv
USE_HEADLESS_GROK=true
GROK_API_FALLBACK_ENABLED=false

USE_HEADLESS_GEMINI=true
GEMINI_API_FALLBACK_ENABLED=false
```

Required keys:

- Polymarket keys.
- Cookie file for enabled browser providers at runtime.
- No Grok/Gemini API key required.

Startup requirement:

- `main()` must call `await enrichment_service.astart()` before `LiveTradingRuntime.start()`.
- If Grok/Gemini browser preflight fails for an enabled provider, startup fails immediately and the existing startup-failure Telegram alert path is used.

Behavior after successful startup:

- Browser success -> normal enrichment.
- Browser auth/session/rate/CAPTCHA error -> provider circuit opens for `grok`/`gemini`; enrichment skips/degrades using existing behavior.
- Browser transient error -> no API fallback; call fails/degrades.

### Browser with API fallback

```dotenv
USE_HEADLESS_GROK=true
GROK_API_FALLBACK_ENABLED=true
GROK_API_KEY=...

USE_HEADLESS_GEMINI=true
GEMINI_API_FALLBACK_ENABLED=true
GEMINI_API_KEYS=...
```

Required keys:

- Polymarket keys.
- Cookie file for enabled browser providers.
- Matching API key for each fallback-enabled provider.

Startup requirement:

- `main()` must call `await enrichment_service.astart()` before `LiveTradingRuntime.start()`.
- If the enabled browser provider cannot load cookies or fails auth preflight, startup fails immediately even when API fallback is configured.

Behavior after successful startup:

- Browser success -> normal enrichment.
- Browser transient/unknown error -> existing API client fallback.
- Browser auth/session/rate/CAPTCHA error -> no fallback; provider circuit opens.

### API only

```dotenv
USE_HEADLESS_GROK=false
USE_HEADLESS_GEMINI=false
```

Behavior remains the same as today.

---

## Environment Additions

```dotenv
# Browser provider switches
USE_HEADLESS_GROK=false
USE_HEADLESS_GEMINI=false

# Paid API fallback. Only used when the matching browser switch is true.
GROK_API_FALLBACK_ENABLED=false
GEMINI_API_FALLBACK_ENABLED=false

# Browser session cookies. Paths are relative to process working directory unless absolute.
GROK_COOKIE_PATH=.cookies/grok.json
GEMINI_COOKIE_PATH=.cookies/gemini.json

# Browser request behavior
HEADLESS_SCAN_INTERVAL_SEC=600
WEB_CLIENT_TIMEOUT_SEC=90
WEB_CLIENT_HEADLESS=true

# Conversation management
CONV_CLEANUP_EVERY_N=20
CONV_KEEP_LAST_N=3
```

Validation rules:

```python
if USE_HEADLESS_GROK:
    require GROK_COOKIE_PATH file at runtime, not necessarily at process import time
    if GROK_API_FALLBACK_ENABLED:
        require GROK_API_KEY
else:
    require GROK_API_KEY

if USE_HEADLESS_GEMINI:
    require GEMINI_COOKIE_PATH file at runtime, not necessarily at process import time
    if GEMINI_API_FALLBACK_ENABLED:
        require GEMINI_API_KEYS or GEMINI_TEXT_API_KEYS or GEMINI_TEXT_API_KEY
else:
    require GEMINI_API_KEYS or GEMINI_TEXT_API_KEYS or GEMINI_TEXT_API_KEY
```

Cookie file existence and auth/session validation should be checked by `WebSessionManager.start()` during `EnrichmentService.astart()`, so startup fails before scanning begins.

If API fallback is enabled for a provider, `EnrichmentService.astart()` must also preflight the fallback API transport using a non-generation readiness check where possible:

- Grok fallback: validate API auth/model readiness via `/v1/models` or `get_latest_model()`.
- Gemini fallback: validate auth/model readiness via model listing/model resolution, not a paid text generation call.
- `RotatingGeminiClient` fallback: preflight every configured underlying client, because any key may be selected later at runtime.

---

## Architecture Overview

```mermaid
flowchart TD
    A["LiveTradingRuntime"] --> B["EnrichmentService"]
    B --> C["DataGatherer"]
    B --> D["DualSignalExtractor"]
    D --> E["SignalExtractor"]

    C --> F["Grok-compatible client"]
    D --> F
    C --> G["Gemini-compatible client"]
    E --> G

    F --> H{"USE_HEADLESS_GROK?"}
    G --> I{"USE_HEADLESS_GEMINI?"}

    H -->|false| J["GrokClient API"]
    H -->|true| K["GrokWebClient"]
    K --> L["WebSessionManager: grok.com"]
    K --> M{"fallback enabled?"}
    M -->|yes, transient only| J

    I -->|false| N["GeminiTextClient API"]
    I -->|true| O["GeminiWebClient"]
    O --> P["WebSessionManager: gemini.google.com"]
    O --> Q{"fallback enabled?"}
    Q -->|yes, transient only| N

    B --> R["ProviderCircuitBreaker: grok/gemini"]
```

---

## Component Design

### `src/enrichment/web_session_manager.py`

Responsibilities:

- Own Playwright startup/shutdown.
- Load cookies from file.
- Inject cookies into a persistent browser context.
- Reuse one page per provider.
- Detect cookie file mtime changes and reload cookies.
- Provide provider-specific helpers for auth checks, new-chat, and best-effort conversation cleanup.

Contract:

```python
class WebSessionManager:
    def __init__(
        self,
        *,
        provider: Literal["grok", "gemini"],
        cookie_path: Path,
        base_url: str,
        headless: bool = True,
        stealth: bool = True,
        conv_cleanup_every_n: int = 20,
        conv_keep_last_n: int = 3,
    ) -> None: ...

    async def start(self) -> None: ...
    async def aclose(self) -> None: ...
    async def get_page(self) -> Page: ...
    async def ensure_auth(self) -> None: ...
    async def maybe_reload_cookies(self) -> None: ...
    async def start_new_conversation(self) -> None: ...
    async def maybe_cleanup(self) -> None: ...
```

Important implementation notes:

- `start()` performs deterministic startup preflight: browser launch, cookie load, page creation, base navigation, and auth/session validation.
- `get_page()` may still guard page creation with an internal `asyncio.Lock`, but the live runtime must not rely on first-request startup.
- `maybe_reload_cookies()` compares file `mtime` and reloads only when changed.
- Missing cookie file raises provider-specific auth/session error.
- Auth detection checks URL redirects and visible login/sign-in elements.
- Cleanup failures are logged at warning/debug level and must not fail the request.
- The manager should not perform API fallback. Fallback belongs to the web client adapter.

### `src/enrichment/grok_web_client.py`

Must be interface-compatible with current `GrokClient` call sites.

```python
class GrokWebClient:
    WEB_MODEL = "web-default"

    def __init__(
        self,
        *,
        session_manager: WebSessionManager,
        fallback_client: GrokClient | None = None,
        response_timeout_sec: float = 90.0,
    ) -> None: ...

    async def get_latest_model(self) -> str:
        return self.WEB_MODEL

    async def chat_complete_with_tools(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> str: ...

    async def chat_complete(
        self,
        model: str,
        messages: list[dict[str, Any]],
        search_parameters: dict[str, Any] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> str: ...

    async def astart(self) -> None: ...
    async def aclose(self) -> None: ...
```

Behavior:

- Ignore `model` on browser success.
- Flatten chat messages into a single web prompt.
- For `chat_complete_with_tools()`, include a short instruction to use web/search if available because browser UI cannot consume xAI tool schemas directly.
- Acquire a per-client lock around the entire browser interaction.
- Expose `last_metadata: DegradeMetadata`, defaulting to a clean value before each call.
- Always call `session.start_new_conversation()` before submitting a prompt.
- Call `session.maybe_cleanup()` after successful response extraction.
- If auth/session/rate/CAPTCHA is detected, raise `GrokAuthError` or `GrokRateLimitError`; do **not** fallback.
- If timeout/network/selector/unknown browser error occurs:
  - If `fallback_client is None`, raise a `GrokAPIError` subclass or wrapped error that existing callers classify as non-operator unless appropriate.
  - If `fallback_client` exists, pin the current logical request scope to `api` transport for the remainder of that scope before retrying.
- Transport pinning is required because `DualSignalExtractor` performs two sequential Grok calls in one flow; once browser transport falls back, both steps must stay on API for that flow.
- The pin must not be stored globally on the client instance without a reset boundary. It must be scoped and reset in `finally`.

### `src/enrichment/gemini_web_client.py`

Must be interface-compatible with current `GeminiTextClient` call sites.

```python
class GeminiWebClient:
    def __init__(
        self,
        *,
        session_manager: WebSessionManager,
        fallback_client: GeminiTextClient | RotatingGeminiClient | None = None,
        response_timeout_sec: float = 90.0,
    ) -> None: ...

    async def complete_with_search(self, prompt: str) -> str: ...
    async def complete(self, prompt: str) -> str: ...
    async def astart(self) -> None: ...
    async def aclose(self) -> None: ...
```

Behavior:

- `complete_with_search()` and `complete()` both use the web UI; `complete_with_search()` may attempt to enable/search-ground the web UI if a stable control exists, otherwise it adds a search instruction to the prompt.
- Expose `last_metadata: DegradeMetadata`, defaulting to a clean value before each call.
- Auth/session/CAPTCHA errors raise `GeminiAuthError`.
- Transient browser failures fallback only when `fallback_client` exists.
- Once a transient browser failure triggers fallback, pin the current logical request scope to `api` transport for the remainder of that scope. This avoids mixed transport across the two `complete()` calls inside `SignalExtractor.extract()`.
- Browser access is serialized with an async lock.

### Exceptions

Update `src/enrichment/exceptions.py`:

```python
class GeminiAPIError(Exception):
    """Base class for Gemini provider failures not already represented by the SDK."""


class GeminiAuthError(GeminiAPIError):
    """Raised when Gemini web/API credentials or session are invalid."""


class GeminiRateLimitError(GeminiAPIError):
    """Raised when Gemini web/API usage is rate limited."""


class GeminiBrowserError(GeminiAPIError):
    """Raised for non-operator browser automation failures."""


class GeminiSessionExpiredError(GeminiAuthError):
    """Raised when the Gemini browser session is missing/expired."""


class GeminiCaptchaError(GeminiAuthError):
    """Raised when Gemini presents a CAPTCHA or bot challenge."""
```

For Grok, reuse existing `GrokAuthError`, `GrokRateLimitError`, `GrokTimeoutError`, and `GrokAPIError`. Add only if needed:

```python
class GrokBrowserError(GrokAPIError):
    """Raised for non-operator Grok browser automation failures."""


class GrokSessionExpiredError(GrokAuthError):
    """Raised when the Grok browser session is missing/expired."""


class GrokCaptchaError(GrokAuthError):
    """Raised when Grok presents a CAPTCHA or bot challenge."""
```

Update `is_provider_operator_error()` so browser auth/session/CAPTCHA/rate-limit exceptions for both providers are classified as operator errors. Startup preflight may still fail hard before any circuit is opened; runtime failures after startup should open the canonical provider circuit.

---

## Provider Circuit Strategy

V1 keeps existing provider names:

```python
ProviderName = Literal["grok", "gemini"]
```

Use more specific reasons instead of new provider names:

- `web_auth`
- `web_rate_limit`
- `web_captcha`
- `web_session_expired`
- `api_auth`
- `api_rate_limit`
- `api_billing`

Examples:

```python
provider_circuit.open(
    "grok",
    kind="operator",
    reason="web_session_expired",
    detail=str(exc),
)
```

Why not `grok_web` / `gemini_web` in v1:

- `EnrichmentService._make_provider_circuit_preflight_error()` checks only `grok` and `gemini`.
- Telegram commands reset only `grok` and `gemini`.
- Telegram status displays only `grok` and `gemini`.
- `DualSignalExtractor` and `SignalExtractor` check only canonical provider names.

Future v2 can split transport-level circuits after status, commands, and degradation semantics are redesigned.

Additional rule:

- Startup preflight failures abort process startup instead of opening a long-lived circuit.
- Runtime failures after startup continue to open the canonical `grok` / `gemini` circuit with `web_*` reasons.

Logical request scope boundaries for transport pinning:

- `DataGatherer._try_grok_fallback(...)`: one Grok request scope. Pin covers `get_latest_model()` + `chat_complete_with_tools()` only for that invocation.
- `DualSignalExtractor._grok_extract(...)`: one Grok request scope. Pin covers `get_latest_model()` + `chat_complete_with_tools()` + `chat_complete()` only for that invocation.
- `SignalExtractor.extract(...)`: one Gemini request scope. Pin covers both `complete()` calls only for that invocation.
- `DataGatherer._try_gemini_search(...)`: one Gemini request scope. Pin covers `complete_with_search()` only for that invocation.

Non-rule:

- A fallback pin must never leak across markets, across `run_cycle()` loop iterations, or across unrelated top-level enrichment calls executed later in the same asyncio task.

---

## Integration Plan

### `src/live_trading/headless.py`

Add helpers:

```python
def _str_flag(name: str, default: bool = False) -> bool: ...
def _use_headless_grok() -> bool: ...
def _use_headless_gemini() -> bool: ...
def _grok_api_fallback_enabled() -> bool: ...
def _gemini_api_fallback_enabled() -> bool: ...
```

Update `_validate_env()`:

- Always require Polymarket keys.
- Require Grok API key only when API mode is used or Grok API fallback is enabled.
- Require Gemini API key string only when API mode is used or Gemini API fallback is enabled.
- Do not require cookie files in `_validate_env()`; let the session manager raise a provider-specific auth error during runtime.

Update `_build_enrichment_service()`:

- Build API clients first only if needed by API mode or fallback.
- Build `WebSessionManager` and web client when `USE_HEADLESS_*` is true.
- Pass fallback client into web client only when matching fallback flag is true.
- Use the resulting clients in `DataGatherer`, `SignalExtractor`, and `DualSignalExtractor`.

Update `main()` startup order:

- Build enrichment service synchronously.
- Call `await enrichment_service.astart()` before constructing or starting the live runtime.
- Treat startup preflight failure as fatal startup failure.
- If browser mode is enabled with API fallback, `astart()` preflights both browser and fallback API transports for that provider.

Update scan interval:

```python
def _resolve_scan_interval() -> float:
    if _use_headless_grok() or _use_headless_gemini():
        return max(_float_env("HEADLESS_SCAN_INTERVAL_SEC", 600.0), 300.0)
    return float(settings.paper_scan_interval_sec)
```

Use `_resolve_scan_interval()` for both `LiveTradingRuntime.poll_seconds` and startup logging.

Update shutdown:

```python
try:
    await enrichment_service.astart()
    ...
finally:
    ...
    await enrichment_service.aclose()
```

### `src/enrichment/enrichment_service.py`

Add deterministic client startup and cleanup:

```python
async def astart(self) -> None:
    startables = {
        getattr(self.data_gatherer, "grok_client", None),
        getattr(self.data_gatherer, "gemini_client", None),
        getattr(self.extractor, "_grok_client", None),
        getattr(self.extractor, "gemini_client", None),
    }
    for client in startables:
        astart = getattr(client, "astart", None)
        if callable(astart):
            await astart()


async def aclose(self) -> None:
    closeables = {
        getattr(self.data_gatherer, "grok_client", None),
        getattr(self.data_gatherer, "gemini_client", None),
        getattr(self.extractor, "_grok_client", None),
        getattr(self.extractor, "gemini_client", None),
    }
    for client in closeables:
        aclose = getattr(client, "aclose", None)
        if callable(aclose):
            await aclose()
```

Implementation should dedupe by object id and tolerate missing attributes/wrapper clients.

`astart()` requirements:

- Call `astart()` on direct clients if present.
- If a web client owns a fallback API client internally, the web client's `astart()` is responsible for preflighting both transports.
- Preflight must be idempotent so repeated startup attempts or tests do not create duplicate browser sessions or duplicate API warmups.

### `src/enrichment/data_gatherer.py`

Typing should be loosened to protocols rather than concrete classes:

```python
class GrokLike(Protocol):
    async def get_latest_model(self) -> str: ...
    async def chat_complete_with_tools(...): ...
    async def chat_complete(...): ...

class GeminiLike(Protocol):
    async def complete_with_search(self, prompt: str) -> str: ...
    async def complete(self, prompt: str) -> str: ...
    last_metadata: DegradeMetadata
```

No behavioral change required if web clients implement the same methods.

### `src/enrichment/dual_signal_extractor.py`

Same typing adjustment for `grok_client`. No behavioral change required if `GrokWebClient.get_latest_model()` exists, but the spec now requires request-scoped transport pinning so the whole Grok extraction flow stays on one transport after fallback.

### `src/enrichment/signal_extractor.py`

Same typing adjustment for `gemini_client`. Ensure Gemini web auth errors are classified as operator errors and can open the `gemini` provider circuit. Preserve `last_metadata` propagation for browser success and API fallback paths.

### Metadata contract

Browser adapters must update `last_metadata` deterministically on every call boundary and must never leave stale metadata from a previous request.

Required matrix:

| Path | degraded | missing_sources | penalty_applied | fallback_used |
|---|---:|---|---:|---:|
| Browser success | `false` | `()` | `0.0` | `false` |
| API fallback success after browser transient failure | `false` | `()` | `0.0` | `true` |
| Exception raised before any successful provider response | reset to clean metadata before raising | `()` | `0.0` | `false` |

Notes:

- Transport fallback is an operational path, not a quality degradation path by itself.
- Degradation penalties remain the responsibility of existing higher-level callers such as `DataGatherer` and `DualSignalExtractor`.
- If a future version chooses to treat transport fallback as a scoring penalty, that must be introduced explicitly in this table and in upstream scoring rules, not inferred ad hoc during implementation.

---

## Cookie Workflow

### Local refresh

Create `tools/cookie_refresh.py`:

```text
python tools/cookie_refresh.py --provider grok
python tools/cookie_refresh.py --provider gemini
```

Flow:

1. Open headed Playwright browser locally.
2. Navigate to provider URL.
3. Operator logs in manually.
4. Operator presses Enter in terminal.
5. Script writes `.cookies/{provider}.json`.
6. Script sets local file permissions where supported.

Optional EC2 install:

```text
python tools/cookie_refresh.py --provider grok --scp-target ec2-user@HOST:/opt/polimarket-bet/.cookies/grok.json
```

If `--scp-target` is provided:

1. Upload cookie file with `scp`.
2. Run remote `chmod 600` via `ssh`.
3. Print the remote path and whether upload succeeded.

### EC2/container usage

Recommended deployment:

- Store cookies on the EC2 host at `/opt/polimarket-bet/.cookies/`.
- Bind-mount that directory into the Docker container at the app workdir `.cookies/`.
- `WebSessionManager` reloads changed cookies based on file mtime.

This avoids requiring a container restart after cookie refresh.

### Telegram

Do not use Telegram as the primary cookie transport in v1. Reasons:

- A bot cannot reliably consume its own outbound Bot API messages through `getUpdates`.
- Google cookie payloads can be too large or fragmented for a single message.
- Telegram increases token exposure without materially simplifying EC2 installation.

Telegram remains the alerting channel for runtime session expiry and provider circuit opens. Startup preflight failures use the existing startup-failure alert path.

---

## Browser Interaction Rules

### Grok

High-level flow:

1. `page.goto("https://grok.com")` if needed.
2. `session.ensure_auth()`.
3. `session.start_new_conversation()`.
4. Flatten prompt from `messages`.
5. Fill chat input.
6. Submit.
7. Wait until streaming/loading stops or timeout.
8. Extract latest assistant response text.
9. Detect rate limit/CAPTCHA/session expiry after response wait.
10. `session.maybe_cleanup()`.

Selectors should be centralized in provider-specific lists and unit-tested with mocked pages. Selector failures should raise browser errors, not auth errors.

### Gemini

High-level flow:

1. `page.goto("https://gemini.google.com/app")` if needed.
2. `session.ensure_auth()`.
3. `session.start_new_conversation()`.
4. Fill prompt into rich text input.
5. Submit.
6. Wait until response generation stops or timeout.
7. Extract latest model response text.
8. Detect CAPTCHA/session/rate-limit.
9. `session.maybe_cleanup()`.

### Prompt Flattening

For web UI calls, convert API-style messages into one prompt:

```text
System:
<system messages joined>

User:
<latest user content>

Instructions:
- Return only the requested format.
- If the original request requires web/current information, use the provider's available web/search capability.
```

Do not include raw tool JSON in the browser prompt unless tests show it improves output. The web UI cannot execute API tool schemas.

---

## Error Handling

| Error | Browser action | API fallback | Circuit |
|---|---|---|---|
| Missing cookie file during startup | Fail startup preflight | No | No runtime circuit; startup aborts |
| Missing cookie file after runtime cookie reload | Raise auth/session error | No | Open provider with `web_session_expired` |
| Login redirect / sign-in DOM during startup | Fail startup preflight | No | No runtime circuit; startup aborts |
| Login redirect / sign-in DOM during runtime | Raise auth/session error | No | Open provider with `web_session_expired` |
| CAPTCHA / bot challenge | Raise auth error | No | Open provider with `web_captcha` |
| Web rate/daily limit | Raise rate-limit error | No by default | Open provider with `web_rate_limit` |
| Timeout waiting for response | Raise browser timeout | Yes, only if fallback enabled and pin current request to API | No unless fallback also operator-fails |
| Network failure | Raise browser error | Yes, only if fallback enabled and pin current request to API | No unless repeated policy is added later |
| Selector changed | Raise browser error | Yes, only if fallback enabled and pin current request to API | No |
| API auth/billing/quota from fallback | Existing API error | N/A | Open provider with API reason |

Important: fallback must emit structured logs including `provider`, `transport="web"`, `fallback_transport="api"`, and error class.

Important: browser adapters must update `last_metadata` on every path:

- Browser success -> clean metadata
- Exception path with no successful response -> clean metadata reset before raising, so no stale fallback/degrade state bleeds into the next request
- API fallback success -> `fallback_used=True` and transport detail in logs

---

## Non-Functional Requirements

| Requirement | Value |
|---|---|
| Default browser scan interval | 300s |
| Minimum browser scan interval | 60s |
| Browser response timeout | 90s |
| Browser concurrency | 1 page per provider, serialized |
| Cookie reload | By file mtime before each request |
| EC2 size | t4g.micro may OOM; t4g.small recommended if Chromium memory exceeds budget |
| Cookie file permissions | `.cookies/` ignored by git; files chmod 600 where supported |
| Cleanup | Best-effort, never request-critical |

---

## Files To Add

| File | Purpose |
|---|---|
| `src/enrichment/web_session_manager.py` | Playwright lifecycle, cookies, auth checks, new chat, cleanup |
| `src/enrichment/grok_web_client.py` | Grok-compatible browser adapter with optional API fallback |
| `src/enrichment/gemini_web_client.py` | Gemini-compatible browser adapter with optional API fallback |
| `tools/cookie_refresh.py` | Local headed login, cookie export, optional SCP install |

## Files To Modify

| File | Change |
|---|---|
| `src/live_trading/headless.py` | Env validation, client factory, scan interval, shutdown cleanup |
| `src/enrichment/enrichment_service.py` | Add `astart()` and `aclose()` |
| `src/enrichment/exceptions.py` | Add Gemini/browser exception classes |
| `src/enrichment/provider_circuit.py` | Classify Gemini/browser operator errors; keep provider names unchanged |
| `src/enrichment/data_gatherer.py` | Type against protocols if needed |
| `src/enrichment/dual_signal_extractor.py` | Type against protocols if needed |
| `src/enrichment/signal_extractor.py` | Type against protocols if needed |
| `requirements-headless.txt` | Add Playwright dependencies |
| `Dockerfile.headless` | Install Playwright Chromium dependencies |
| `.gitignore` | Add `.cookies/` |
| Tests | Add env/client/lifecycle/fallback coverage |

---

## Implementation Sequence

### Phase 1 - Contracts and config

- Add env flag helpers and update `_validate_env()`.
- Add `_resolve_scan_interval()` and use it in runtime construction/logging.
- Add exception classes.
- Add `EnrichmentService.astart()` and `EnrichmentService.aclose()`.
- Add `.cookies/` to `.gitignore`.
- Add tests for validation matrix:
  - API-only requires API keys.
  - Browser without fallback does not require API keys.
  - Browser with fallback requires API keys.
  - Browser with fallback preflights both browser auth/session and fallback API readiness.

### Phase 2 - Web session manager

- Implement `WebSessionManager` startup preflight / close.
- Implement cookie load/reload.
- Implement auth detection.
- Implement new-chat and cleanup as provider-aware best-effort helpers.
- Unit test with mocked Playwright objects.

### Phase 3 - Web clients

- Implement `GrokWebClient` including `get_latest_model()`.
- Implement `GeminiWebClient`.
- Add optional fallback clients.
- Unit test:
  - Success path extracts latest response.
  - Auth errors do not fallback.
  - Timeout/selector errors fallback only when enabled.
  - Once fallback occurs, remaining calls in the same logical request scope stay pinned to API transport.
  - Fallback pin resets after the top-level request scope completes.
  - Browser access is serialized.
  - `last_metadata` is correct for browser success, degraded browser failure, and API fallback success.

### Phase 4 - Headless integration

- Build API clients only when needed.
- Build web clients when enabled.
- Pass web/API clients into existing gatherer/extractors.
- Call `await enrichment_service.astart()` before runtime start.
- Ensure shutdown calls `await enrichment_service.aclose()`.
- Update command/status tests only if output changes.

### Phase 5 - Cookie tooling

- Implement `tools/cookie_refresh.py`.
- Test local cookie extraction for Grok and Gemini.
- Test optional `--scp-target` behavior with a dry-run/unit-testable command builder.

### Phase 6 - Docker/EC2

- Add Playwright packages.
- Install Chromium dependencies in `Dockerfile.headless`.
- Bind-mount `.cookies/` into the container.
- Build ARM64 image.
- Run smoke test on EC2.
- Upgrade to t4g.small if memory is unstable.

---

## Verification Criteria

Implementation is complete only when all of these pass:

1. `USE_HEADLESS_GROK=true`, `GROK_API_FALLBACK_ENABLED=false`, no `GROK_API_KEY` -> env validation passes.
2. `USE_HEADLESS_GROK=true`, `GROK_API_FALLBACK_ENABLED=true`, no `GROK_API_KEY` -> env validation fails clearly.
3. `await enrichment_service.astart()` fails startup immediately when an enabled browser provider is missing cookies or hits a login wall.
4. If browser mode uses API fallback, `await enrichment_service.astart()` also fails startup immediately when the fallback API transport is misconfigured or unauthorized.
5. `GrokWebClient.get_latest_model()` works with existing `DataGatherer` and `DualSignalExtractor` call sites.
6. Missing Grok cookie file at runtime reload raises Grok auth/session error, opens `grok` circuit, and does not call API fallback.
7. Browser timeout calls API fallback only when fallback is enabled, and the rest of the current logical request scope remains pinned to API transport.
8. Gemini web client works with both `complete_with_search()` and `complete()`, with the same request-scoped transport pinning rule.
9. Fallback pin never leaks across markets or later enrichment calls in the same `run_cycle()`.
10. Browser and fallback paths both maintain correct `last_metadata` / degradation accounting with no stale state after exceptions.
11. Provider circuit preflight still works with canonical `grok` and `gemini` names.
12. Telegram provider circuit alert still emits for runtime browser auth/session expiry.
13. Headless runtime uses `HEADLESS_SCAN_INTERVAL_SEC` when either browser provider is enabled.
14. Headless shutdown closes Playwright browser contexts.
15. Cookie file mtime change triggers cookie reload without container restart when `.cookies/` is bind-mounted.
16. `docker buildx build --platform linux/arm64 -f Dockerfile.headless .` succeeds.
17. End-to-end smoke test returns one Grok response and one Gemini response through browser mode.

---

## Risks and Mitigations

| Risk | Probability | Impact | Mitigation |
|---|---:|---:|---|
| Provider DOM changes | High | Browser provider fails | Centralize selectors, unit-test selector fallbacks, optional API fallback |
| CAPTCHA/bot challenge | Medium | Provider disabled | Alert operator, open circuit, no API fallback by default |
| Web account/session invalidation | Medium | Provider disabled | Cookie refresh tool, mtime reload, Telegram alert |
| t4g.micro OOM | Medium | Bot crash | Monitor memory, recommend t4g.small |
| Web UI output less structured than API | Medium | Extraction parse failures | Strict prompt flattening, existing JSON fence parser, tests with sample outputs |
| Hidden API spend | High if fallback implicit | Cost spike | Explicit fallback flags and validation |
| Cookie leakage | Medium | Account compromise | `.gitignore`, chmod 600, no Telegram transport, SSH/SCP only |
| Terms/platform enforcement | Medium | Account restriction | Operator accepts risk; keep API mode available as rollback |

---

## Rollback Plan

Set:

```dotenv
USE_HEADLESS_GROK=false
USE_HEADLESS_GEMINI=false
```

Then restart the headless process/container. Existing API clients and validation paths remain available.

If only one provider is unstable, disable that provider's browser mode and keep the other enabled.
