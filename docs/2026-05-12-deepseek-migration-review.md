# DeepSeek Migration Review

Date: 2026-05-12

Scope reviewed:

- `src/live_trading`
- `src/hermes_orchestrator`
- New shared enrichment clients under `src/enrichment`
- `.env.example`, local `.env` changes, `src/config.py`, and `requirements-headless.txt`

## Review Result

No blocking implementation defects found in the DeepSeek migration pass.

The implemented direction matches the requested behavior:

- DeepSeek is the primary API provider for `live_trading` API mode.
- DeepSeek is the primary reasoner for `hermes_orchestrator`.
- Gemini remains available as fallback instead of being the primary API path.
- DeepSeek key rotation mirrors the existing Gemini round-robin pattern.
- DeepSeek Pro/Flash split is configured by task type.

## What Was Checked

### Live Trading Wiring

Reviewed `src/live_trading/headless_mod/builders.py`.

Current behavior:

- API mode builds a DeepSeek client from `DEEPSEEK_API_KEYS` or `DEEPSEEK_API_KEY`.
- Multiple DeepSeek keys use `RotatingDeepSeekClient`.
- Gemini API keys are still read and wrapped as fallback via `FallbackLLMClient`.
- Browser-backed Gemini mode is left intact for `USE_HEADLESS_GEMINI=true`.
- Sentiment pipeline wiring also uses the same DeepSeek-primary/Gemini-fallback pattern.

No blocking issue found.

### Hermes Orchestrator Wiring

Reviewed `src/hermes_orchestrator/orchestrator.py` and `src/hermes_orchestrator/deepseek_reasoner.py`.

Current behavior:

- `HermesOrchestrator` now requires DeepSeek keys.
- `DeepSeekReasoner` is used as the primary reasoner.
- If Gemini keys are configured, `GeminiReasoner` is constructed as fallback.
- Multiple DeepSeek keys are deduplicated and used round-robin.
- Hermes uses `deepseek-v4-pro` by default with thinking enabled.

No blocking issue found.

### DeepSeek API Shape

Reviewed against official DeepSeek API docs:

- Chat completion model names: `deepseek-v4-flash`, `deepseek-v4-pro`
- Thinking mode toggle: `extra_body={"thinking": {"type": "enabled"}}`
- Reasoning effort: `reasoning_effort="high"` or `"max"`

Relevant docs:

- <https://api-docs.deepseek.com/api/create-chat-completion>
- <https://api-docs.deepseek.com/guides/thinking_mode>

The current implementation follows this API shape.

## Configuration Review

Added config:

- `DEEPSEEK_API_KEY` / `DEEPSEEK_API_KEYS`
- `DEEPSEEK_TEXT_MODEL=auto`
- `DEEPSEEK_FLASH_MODEL=deepseek-v4-flash`
- `DEEPSEEK_PRO_MODEL=deepseek-v4-pro`
- `DEEPSEEK_SEARCH_MODEL=deepseek-v4-pro`
- `DEEPSEEK_SEARCH_THINKING_ENABLED=true`
- `DEEPSEEK_SEARCH_REASONING_EFFORT=high`
- `HERMES_ORCHESTRATOR_DEEPSEEK_MODEL=deepseek-v4-pro`
- `HERMES_ORCHESTRATOR_DEEPSEEK_REASONING_EFFORT=high`

Dependency review:

- `openai>=1.109.1` is already in `pyproject.toml`.
- `requirements-headless.txt` now includes `openai>=1.109.1`, which is required for headless EC2/runtime installs.

No blocking issue found.

## Residual Risks

### P2: Provider Naming Still Uses Gemini Slots Internally

Some internal live-trading classes still name the text/search provider slot `gemini_client`, and provider circuit labels still use `gemini`.

This is not a runtime blocker because DeepSeek is injected behind the existing `GeminiLike` protocol. It is a taxonomy/observability debt: logs and circuit labels may still say `gemini` even when the first provider attempted is DeepSeek.

Recommended follow-up:

- Rename the protocol/constructor slots from `GeminiLike`/`gemini_client` to neutral names such as `TextLLMLike` / `llm_client`.
- Split provider circuit labels into `deepseek` and `gemini` if operator dashboards need exact attribution.

### P2: Fallback Covers API/Client Failures, Not All Semantic Failures

`FallbackLLMClient` falls back when the primary DeepSeek client raises an exception. It does not automatically retry Gemini if DeepSeek returns syntactically valid text that later fails downstream parsing, for example invalid extraction JSON in `SignalExtractor`.

This matches the current generic client-wrapper design, but it means "fallback" is not a full semantic validation retry.

Recommended follow-up:

- Add a targeted retry path in `SignalExtractor` for extraction parse failures when the injected client exposes a fallback-only call.
- Keep this targeted rather than making the generic wrapper aware of every schema.

### P3: DeepSeek Search Is Not a Native API Toggle

The official DeepSeek API docs reviewed expose thinking mode and tool calling, but do not expose a consumer-style web-search toggle comparable to Gemini Google Search grounding.

Current implementation uses:

- `deepseek-v4-pro`
- thinking enabled
- `reasoning_effort=high`

True external search remains available through existing SerpAPI/Grok/Gemini fallback paths.

Recommended follow-up:

- If DeepSeek publishes an API-level search parameter later, wire it into `DeepSeekTextClient.complete_with_search`.

## Verification

Commands run:

```powershell
rtk pytest tests/enrichment/test_deepseek_text_client.py tests/enrichment/test_rotating_deepseek_client.py tests/hermes_orchestrator/test_deepseek_reasoner.py tests/live_trading/test_headless.py tests/hermes_orchestrator/test_gemini_reasoner.py tests/hermes_orchestrator/test_live_trading_mode.py -q
```

Result:

```text
55 passed
```

Compile check:

```powershell
rtk python -m py_compile src/enrichment/deepseek_text_client.py src/enrichment/rotating_deepseek_client.py src/enrichment/fallback_llm_client.py src/hermes_orchestrator/deepseek_reasoner.py src/hermes_orchestrator/orchestrator.py src/live_trading/headless_mod/builders.py src/live_trading/headless_mod/config.py tests/enrichment/test_deepseek_text_client.py tests/enrichment/test_rotating_deepseek_client.py tests/hermes_orchestrator/test_deepseek_reasoner.py
```

Result: passed.

## Real API Smoke

Date: 2026-05-12

After real DeepSeek keys were added to local `.env`, the implemented clients were exercised against live APIs. Secrets were not printed.

DeepSeek key discovery:

```text
deepseek_key_count=4
deepseek_base_url=https://api.deepseek.com
deepseek_text_model=auto
deepseek_flash_model=deepseek-v4-flash
deepseek_pro_model=deepseek-v4-pro
```

Live API calls through implemented code:

```text
DeepSeekTextClient.complete -> DEEPSEEK_FLASH_OK
DeepSeekTextClient.complete_with_search -> DEEPSEEK_PRO_OK
RotatingDeepSeekClient.complete twice -> RR_ONE | RR_TWO
DeepSeekReasoner.propose_patch -> parsed dict, keys: tp_pos_enabled
```

Gemini fallback was also exercised by forcing the primary client to fail and letting `FallbackLLMClient` call a real `GeminiTextClient`:

```text
FallbackLLMClient.complete -> GEMINI_FALLBACK_OK
```

Observed non-blocking detail:
- Gemini auto model discovery hit a DNS/aiohttp failure once, then `GeminiTextClient` retried through its async httpx fallback and completed successfully.

Real API smoke result: passed. No code changes were required from this smoke pass.

## Conclusion

The migration is acceptable to keep as-is for the requested scope.

Before production restart, ensure the same real DeepSeek keys are present in the target deployment secrets or production `.env`. The local smoke run found 4 configured DeepSeek keys.
