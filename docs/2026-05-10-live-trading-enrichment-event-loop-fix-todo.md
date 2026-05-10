# Live Trading Enrichment Event Loop Fix Todo

Date: 2026-05-10

## Problem

Telegram repeatedly reports:

```text
[LIVE-BOT] SKIP
Reason: primary: enrichment failed: status=error

[LIVE-BOT] Runtime error
Event: grok_web_client.web_failed_no_fallback
Error: Locator.inner_text: Timeout 30000ms exceeded.
```

EC2 journal evidence showed:

- `enrichment.gemini_search_failed error=Timeout context manager should be used inside a task`
- `grok_web_client.web_failed_no_fallback error=Locator.inner_text: Timeout 30000ms exceeded`
- `live.enrichment_failed error=primary: enrichment failed: status=error`

## Root Cause

- `LiveTradingRuntime.start()` starts a thread, then `_loop()` calls `asyncio.run(self.run_cycle())` once per scan cycle.
- This creates and closes a fresh event loop every cycle while the enrichment clients were built and started from the headless main loop.
- Google GenAI async transport and Playwright/Grok page state are event-loop-bound enough that cross-loop reuse causes intermittent runtime failures.
- Grok response extraction also lets a single stale `.prose` locator use Playwright's default 30 second timeout, surfacing noisy Telegram runtime errors.

## Fix Checklist

- [x] Run live trading scan loop on the existing async loop when `start()` is called from async headless runtime.
- [x] Keep a single persistent loop in the legacy thread fallback path.
- [x] Notify async scan loop safely from control-server thread commands.
- [x] Add async stop path so headless shutdown waits for the runtime scan task before closing enrichment clients.
- [x] Bound Grok response node extraction timeout and skip stale nodes.
- [x] Add focused regression tests.
- [x] Deploy to `/opt/polimarket-bet` on EC2 and restart `live-trading.service`.
- [x] Verify journal has no new `Timeout context manager should be used inside a task` or `.prose` timeout errors.
