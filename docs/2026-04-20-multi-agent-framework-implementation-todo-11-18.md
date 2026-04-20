# Multi-Agent Framework Implementation To-Do (Phase 2, Task 11-18)

Nguon yeu cau: docs/2026-04-20-multi-agent-framework-design.md  
Ngay tao: 2026-04-20  
Pham vi: chi trien khai Task 11 den Task 18 (Part 2 - Sub-Agent LLM Integration & Deployment Design).  
Muc tieu: hoan thien tang shared Gemini client + tich hop Gemini vao agents, runtime headless, entrypoint hop nhat, config + env contract cho deploy.

## Pham vi va dependency

- Bao gom: Task 11, 12, 13, 14, 15, 16, 17, 18 theo design.
- Khong bao gom: Part 3 (Task 19+ Telegram control/monitoring mo rong).
- Dependency bat buoc: Task 11 phai hoan thanh truoc khi trien khai Task 12.

## Definition of Done tong

- [ ] `src/btc_auto/multi_agent/gemini_client.py` duoc trien khai dung contract Task 11 (key rotation + search cascade + fallback).
- [ ] 6 agent files duoc trien khai dung pattern Task 12 (3 language agents + 3 rule-based agents voi optional Gemini filter).
- [ ] `src/btc_auto/multi_agent/headless.py` chay duoc theo contract Task 13.
- [ ] `src/entrypoint.py` ho tro `RUN_MODE=wcopy|multi_agent|all` theo Task 14.
- [ ] `control_config.yaml` co day du schema cap nhat cho `multi_agent.gemini` va `agents.*.gemini_filter` theo Task 15.
- [ ] Cau truc file code/test khop voi Task 16.
- [ ] Env vars cho multi-agent duoc document va validate runtime theo Task 17.
- [ ] Decision log phan Part 2 duoc cap nhat trang thai implementation theo Task 18.
- [ ] Unit/integration tests lien quan pass, khong regression cho wcopy.

## Scope file du kien thay doi

### Files moi can tao

- [ ] src/btc_auto/multi_agent/agents/news_agent.py
- [ ] src/btc_auto/multi_agent/gemini_client.py
- [ ] src/btc_auto/multi_agent/agents/reader_agent.py
- [ ] src/btc_auto/multi_agent/agents/whale_agent.py
- [ ] src/btc_auto/multi_agent/agents/sniper_agent.py
- [ ] src/btc_auto/multi_agent/agents/arbitrage_agent.py
- [ ] src/btc_auto/multi_agent/agents/copycat_agent.py
- [ ] src/btc_auto/multi_agent/agents/__init__.py
- [ ] src/btc_auto/multi_agent/headless.py
- [ ] src/entrypoint.py
- [ ] tests/btc_auto/multi_agent/test_news_agent.py
- [ ] tests/btc_auto/multi_agent/test_gemini_client.py
- [ ] tests/btc_auto/multi_agent/test_reader_agent.py
- [ ] tests/btc_auto/multi_agent/test_whale_agent.py
- [ ] tests/btc_auto/multi_agent/test_sniper_agent.py
- [ ] tests/btc_auto/multi_agent/test_arbitrage_agent.py
- [ ] tests/btc_auto/multi_agent/test_copycat_agent.py
- [ ] tests/btc_auto/multi_agent/test_headless.py
- [ ] tests/test_entrypoint.py
- [ ] docs/2026-04-20-multi-agent-framework-implementation-todo-11-18.md (file nay)

### Files hien co can sua

- [ ] src/btc_auto/multi_agent/orchestrator.py
- [ ] src/btc_auto/multi_agent/__init__.py
- [ ] control_config.yaml
- [ ] .env.example
- [ ] docs/2026-04-20-multi-agent-framework-design.md

## Phase 0 - Alignment cho Task 11-18

- [ ] Chot ro pham vi Task 11-18 chi thuoc Part 2.
- [ ] Chot contract `GeminiAgentClient` (Task 11) truoc khi inject vao agents.
- [ ] Chot strategy fallback search: Function Calling -> Grounding -> SERP API.
- [ ] Chot behavior `RUN_MODE=all`: chay song song wcopy + multi_agent.
- [ ] Chot policy backward-compatible: RUN_MODE mac dinh van la `wcopy`.

Exit criteria Phase 0:

- [ ] Team thong nhat contract ky thuat va khong con ambiguity truoc khi code.

## Phase 1 - Task 11: GeminiAgentClient (shared Gemini layer)

- [ ] Tao `src/btc_auto/multi_agent/gemini_client.py`.
- [ ] Implement class `GeminiAgentClient` voi single entrypoint `chat(system_prompt, user_message, enable_search=True)`.
- [ ] Implement key rotation qua `KeyPool` (`_next_key()` round-robin).
- [ ] Implement search cascade khi `enable_search=True`:
- [ ] - path 1: `_chat_with_function_calling()`.
- [ ] - path 2: fallback `_chat_with_grounding()`.
- [ ] - path 3: fallback `_chat_with_serp_fallback()`.
- [ ] Implement path `enable_search=False` -> `_chat_plain()`.
- [ ] Dung `asyncio.to_thread()` cho Gemini SDK sync calls de khong block event loop.
- [ ] Implement `_execute_search(query)` voi SERP fallback behavior.
- [ ] Add logging warning ro rang cho moi lan fallback cascade.

### Tests bat buoc

- [ ] `test_gemini_client.py`: key rotation round-robin dung thu tu.
- [ ] `test_gemini_client.py`: function-calling fail -> grounding duoc goi.
- [ ] `test_gemini_client.py`: grounding fail -> SERP fallback duoc goi.
- [ ] `test_gemini_client.py`: `enable_search=False` chi di qua plain path.
- [ ] `test_gemini_client.py`: khong co SERP client van tra response hop le.

Exit criteria Phase 1:

- [ ] `GeminiAgentClient` stable, duoc test fallback day du, san sang inject vao agents.

## Phase 2 - Task 12: System Prompts & Agent Integration Patterns

### 1.1 Language agents (Gemini la brain)

- [ ] Implement `NewsAgent` voi `SYSTEM_PROMPT` + `enable_search=True`.
- [ ] Implement `WhaleAgent` voi `SYSTEM_PROMPT` + `enable_search=True`.
- [ ] Implement `ReaderAgent` voi `SYSTEM_PROMPT` + data tu RAG/context docs.
- [ ] Chuan hoa JSON parser cho response (`direction/confidence/size_usd/reasoning`).
- [ ] Rule skip: neu parse fail hoac `direction=SKIP` -> return None.

### 1.2 Rule-based agents + optional Gemini filter

- [ ] Implement `SniperAgent` path:
- [ ] - lay raw signal tu signal_engine.
- [ ] - neu `gemini_filter=true` thi gui raw signal data sang Gemini.
- [ ] - apply confidence adjustment co clamp [0, 1].
- [ ] Implement `ArbitrageAgent` filter prompt va verdict mapping.
- [ ] Implement `CopycatAgent` filter prompt va verdict mapping.
- [ ] Dam bao `enable_search=False` cho filter path.

### 1.3 Wiring voi orchestrator

- [ ] Update `_build_agents()` de pass `gemini_client` + config vao tung agent.
- [ ] Dam bao `enabled=false` thi khong spawn task.

### 1.4 Tests bat buoc

- [ ] `test_news_agent.py`: parse valid JSON -> tra AgentSignal.
- [ ] `test_news_agent.py`: response SKIP -> None.
- [ ] `test_reader_agent.py`: evidence payload map dung metadata.
- [ ] `test_whale_agent.py`: whale_count duoc map vao metadata.
- [ ] `test_sniper_agent.py`: filter off -> dung raw signal.
- [ ] `test_sniper_agent.py`: filter on + invalid verdict -> None.
- [ ] `test_arbitrage_agent.py`: confidence_adjustment duoc apply dung.
- [ ] `test_copycat_agent.py`: `valid=false` -> skip signal.

Exit criteria Phase 2:

- [ ] Tat ca agent trong Task 12 chay duoc va pass unit tests.

## Phase 3 - Task 13: Multi-agent Headless Entrypoint

- [ ] Tao `src/btc_auto/multi_agent/headless.py` theo pattern wallet_copy headless.
- [ ] Implement env validation cho key bat buoc (`GEMINI_API_KEYS`, Polymarket creds).
- [ ] Implement config load tu `MULTI_AGENT_CONFIG_PATH`.
- [ ] Khoi tao `GeminiAgentClient` voi key pool round-robin.
- [ ] Khoi tao optional `TelegramNotifier` neu token/chat id co mat.
- [ ] Install SIGINT/SIGTERM handlers va graceful shutdown.
- [ ] Start orchestrator, wait `stop_event`, stop orchestrator trong `finally`.

### Tests bat buoc

- [ ] `test_headless.py`: missing env -> raise RuntimeError dung message.
- [ ] `test_headless.py`: config load fallback path hoat dong.
- [ ] `test_headless.py`: notifier optional (khong env Telegram van chay).
- [ ] `test_headless.py`: stop signal goi `orchestrator.stop()`.

Exit criteria Phase 3:

- [ ] Multi-agent headless runtime co the start/stop an toan tren server.

## Phase 4 - Task 14: Unified Entrypoint

- [ ] Tao/cap nhat `src/entrypoint.py` voi 3 mode:
- [ ] - `wcopy`
- [ ] - `multi_agent`
- [ ] - `all`
- [ ] Implement `mode=all` bang `asyncio.gather(wcopy_main(), multi_agent_main())`.
- [ ] Throw `ValueError` neu RUN_MODE khong hop le.
- [ ] Dat default mode la `wcopy` de khong pha behavior hien tai.

### Tests bat buoc

- [ ] `test_entrypoint.py`: RUN_MODE=wcopy goi wcopy main.
- [ ] `test_entrypoint.py`: RUN_MODE=multi_agent goi multi-agent main.
- [ ] `test_entrypoint.py`: RUN_MODE=all goi ca 2 coroutines.
- [ ] `test_entrypoint.py`: RUN_MODE invalid -> raise ValueError.

Exit criteria Phase 4:

- [ ] Entrypoint hop nhat hoat dong dung cho moi deployment mode.

## Phase 5 - Task 15: Updated Config Schema

- [ ] Mo rong `control_config.yaml` voi block `multi_agent.gemini`.
- [ ] Them fields cho `agents.*`: `gemini_filter`, `enable_search`.
- [ ] Dam bao config parser (`MultiAgentConfig.from_mapping`) map day du field moi.
- [ ] Validate fallback cho truong optional.

### Tests/verify bat buoc

- [ ] Unit test parser: map duoc config moi.
- [ ] Unit test parser: thieu field optional -> fallback dung.
- [ ] Verify backward compatibility voi config cu (khong loi parse section khac).

Exit criteria Phase 5:

- [ ] Schema config cap nhat day du theo design Task 15.

## Phase 6 - Task 16: Updated File Structure Alignment

- [ ] Bo sung export can thiet trong `src/btc_auto/multi_agent/__init__.py`.
- [ ] Dam bao package `agents/` import clean (khong circular import).
- [ ] Tao bo test files theo cau truc de trong design Task 16.
- [ ] Align naming class/file dung voi design de de tim kiem va maintain.

### Tests/verify bat buoc

- [ ] `pytest -k multi_agent -v` khong fail do import errors.
- [ ] Smoke import:
- [ ] - `from src.btc_auto.multi_agent import AgentOrchestrator`
- [ ] - `from src.btc_auto.multi_agent.agents import NewsAgent`

Exit criteria Phase 6:

- [ ] Cau truc source + test khop tai lieu design va import on dinh.

## Phase 7 - Task 17: Required Environment Variables

- [ ] Cap nhat `.env.example` day du bien moi cho multi-agent.
- [ ] Document ro format `GEMINI_API_KEYS=key1,key2,key3`.
- [ ] Xac nhan variables dung chung voi wcopy (Polymarket, Telegram).
- [ ] Them huong dan ngắn cho `RUN_MODE` va `MULTI_AGENT_CONFIG_PATH`.

### Tests/verify bat buoc

- [ ] Validate startup trong 3 mode voi env toi thieu hop le.
- [ ] Validate startup fail-fast khi thieu env bat buoc cho multi-agent.

Exit criteria Phase 7:

- [ ] Env contract ro rang, co the deploy lap lai khong sai cau hinh.

## Phase 8 - Task 18: Updated Decision Log & Handover

- [ ] Cap nhat design doc section Decision Log Part 2 voi implementation status.
- [ ] Danh dau muc nao da implemented, muc nao deferred.
- [ ] Link den test ket qua/commit refs (neu can).
- [ ] Add short changelog cho Task 11-18 implementation.

### Exit criteria Phase 8

- [ ] Design va implementation tracker dong bo, san sang cho Task 19+.

## Integration va QA cuoi

- [ ] Chay test nhom agents:
- [ ] `pytest tests/btc_auto/multi_agent/test_gemini_client.py -v`
- [ ] `pytest tests/btc_auto/multi_agent/test_news_agent.py -v`
- [ ] `pytest tests/btc_auto/multi_agent/test_sniper_agent.py -v`
- [ ] Chay test headless + entrypoint:
- [ ] `pytest tests/btc_auto/multi_agent/test_headless.py -v`
- [ ] `pytest tests/test_entrypoint.py -v`
- [ ] Chay tong multi-agent:
- [ ] `pytest tests/btc_auto/multi_agent -v`

## Acceptance checklist cuoi cung

- [ ] Task 11 implementation xong (GeminiAgentClient shared layer + fallback cascade).
- [ ] Task 12 implementation xong (language + rule-based agents).
- [ ] Task 13 implementation xong (headless runtime).
- [ ] Task 14 implementation xong (unified entrypoint).
- [ ] Task 15 implementation xong (config schema cap nhat).
- [ ] Task 16 implementation xong (file structure align).
- [ ] Task 17 implementation xong (env contract/day du docs).
- [ ] Task 18 implementation xong (decision log/tracker cap nhat).
- [ ] Unit + integration tests xanh, khong regression cho wcopy.
