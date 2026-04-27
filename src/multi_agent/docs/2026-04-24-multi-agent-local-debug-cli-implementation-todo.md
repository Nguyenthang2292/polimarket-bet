# Multi-Agent Local Debug CLI - Implementation To-Do

Nguon yeu cau: src/multi_agent/docs/2026-04-24-multi-agent-local-debug-cli-design.md
Ngay tao: 2026-04-24
Pham vi: local-only debug CLI cho `src/multi_agent` (dashboard + colored live logs + runtime controls)

---

## Definition of Done tong

- [x] Co entrypoint `python -m src.multi_agent.local_debug --config control_config.yaml --log-level DEBUG` chay duoc local.
- [x] Dashboard hien thi day du Header, Agents, Focus/Scan, Signals, Thresholds, Live Logs, Footer controls.
- [x] Log duoc route qua `RichLiveLogHandler` vao `live.console.print()`, khong in truc tiep ra stdout.
- [x] Mau log theo agent on dinh, nhin phan biet duoc tung agent trong burst logs.
- [x] Nhin thay ro ket qua threshold/consensus (PASS/BLOCK/DRY_RUN/EXECUTED/SKIPPED).
- [x] Keyboard controls hoat dong: quit, pause refresh, compact logs, force evaluate, pause/resume agent, reset capital, cycle filter, cycle focus.
- [x] Header co `last_action` va tu clear sau 5s.
- [x] Shutdown sach khi `q` va Ctrl+C: cancel refresh task, stop orchestrator, join keyboard thread, restore terminal state.
- [ ] Unit tests + integration tests cho recorder/filter/renderer/handler/controls pass.
- [ ] Co smoke test local voi config that (dry-run va execution enabled) khong crash.

---

## Scope file du kien thay doi

### Files moi can tao

- [x] src/multi_agent/bootstrap.py
- [x] src/multi_agent/local_debug.py
- [x] src/multi_agent/debug_runtime.py
- [x] src/multi_agent/debug_recorder.py
- [x] src/multi_agent/debug_render.py
- [x] tests/multi_agent/mock_orchestrator.py
- [x] tests/multi_agent/test_debug_recorder.py
- [x] tests/multi_agent/test_debug_filter_state.py
- [x] tests/multi_agent/test_debug_render.py
- [x] tests/multi_agent/test_rich_live_log_handler.py
- [x] tests/multi_agent/test_local_debug_controls.py
- [x] tests/multi_agent/test_local_debug_integration.py
- [x] src/multi_agent/docs/2026-04-24-multi-agent-local-debug-cli-implementation-todo.md (file nay)

### Files hien co can sua

- [x] src/multi_agent/headless.py
- [x] src/multi_agent/orchestrator.py
- [x] src/multi_agent/ensemble_voter.py
- [x] src/multi_agent/agents/news_agent.py
- [x] src/multi_agent/agents/sniper_agent.py
- [x] src/multi_agent/agents/whale_agent.py
- [x] src/multi_agent/agents/arbitrage_agent.py
- [x] src/multi_agent/agents/copycat_agent.py
- [x] src/multi_agent/providers/news_market_provider.py
- [x] src/multi_agent/providers/sniper_signal_provider.py
- [x] src/multi_agent/providers/whale_data_provider.py
- [x] src/multi_agent/providers/arbitrage_signal_provider.py
- [x] src/multi_agent/providers/copycat_signal_provider.py
- [x] pyproject.toml

### Files docs co the can cap nhat

- [ ] src/multi_agent/docs/2026-04-24-multi-agent-local-debug-cli-design.md (tracker state sau implement)
- [ ] docs/architecture-design.md (neu can them local debug entrypoint vao architecture map)

---

## Phase 0 - Alignment va implementation contract

Muc tieu: chot contract truoc khi code de tranh scope creep.

- [x] Chot naming file chinh: `src/multi_agent/local_debug.py`.
- [x] Chot naming to-do/doc pair: design + implementation-todo cung ngay.
- [x] Chot keyboard map contract (1-6 theo order agents table = order control_config).
- [x] Chot behavior key ngoai pham vi (`1..6` khi it hon 6 agents -> no-op).
- [x] Chot fallback non-Windows keyboard mode (`sys.stdin` line mode, Shift combos unsupported).
- [x] Chot ownership mau log: chi nam trong `debug_render.py`, khong dua vao `logging_setup.py`.
- [x] Chot `DebugFilterState` ownership (filter/focus/freeze) tach khoi `ColorLogBridge`.
- [x] Chot retention default cho recorder buffers (signals/thresholds/scans/execution/errors).
- [x] Chot rich dependency la runtime dep trong `pyproject.toml`.

Exit criteria Phase 0:

- [x] Team code theo 1 contract duy nhat, khong mo scope sang GUI/web/remote.

---

## Phase 1 - Bootstrap extraction + app skeleton

Muc tieu: co startup path dung va reusable giua headless va local debug.

### 1.1 Tach bootstrap tu headless

- [x] Tao `src/multi_agent/bootstrap.py` va extract:
- [x] - `load_env()`
- [x] - `load_control_config(path)`
- [x] - `build_execution_gateway(config)`
- [x] - `build_open_positions_provider(config)`
- [x] - `install_signal_handlers(stop_fn)`
- [x] Refactor `src/multi_agent/headless.py` de import cac helper tren.
- [ ] Dam bao behavior `headless.py` khong doi sau extraction.

### 1.2 Tao local debug app skeleton

- [x] Tao `src/multi_agent/local_debug.py` voi argparse:
- [x] - `--config`
- [x] - `--log-level`
- [x] - `--refresh-ms`
- [x] - `--agent`
- [x] - `--compact`
- [x] Khoi tao config + providers + orchestrator bang bootstrap helpers.
- [x] Start/stop orchestrator theo lifecycle async co try/finally.
- [x] Tao `Live` context placeholder va render panel toi thieu (header + agents table).

### 1.3 Tao debug runtime shell

- [x] Tao `src/multi_agent/debug_runtime.py` chua `LocalDebugApp` / runtime coordinator class.
- [x] Them vong doi: start orchestrator -> start refresh task -> xu ly command queue -> shutdown.
- [x] Add shutdown sentinel contract trong queue.

### 1.4 Add dependency

- [x] Cap nhat `pyproject.toml` them `rich` vao runtime dependencies.
- [ ] Verify lock/install path theo workflow hien tai cua repo.

Exit criteria Phase 1:

- [x] Chay duoc local debug app voi minimal dashboard va stop sach.
- [ ] `headless.py` van chay binh thuong sau extraction.

---

## Phase 2 - Recorder + filter state + dashboard renderer

Muc tieu: co data layer cho dashboard khong phu thuoc parse plain log text.

### 2.1 Debug recorder

- [x] Tao `src/multi_agent/debug_recorder.py`.
- [x] Implement `DebugEventRecorder` voi `deque(maxlen=N)`:
- [x] - recent_scan_candidates
- [x] - recent_threshold_checks
- [x] - recent_signals
- [x] - recent_decisions
- [x] - recent_execution_attempts
- [x] - recent_errors
- [x] - recent_logs (de render panel logs)
- [x] Them methods record theo event-type ro rang (`record_signal`, `record_threshold`, ...).
- [x] Them snapshot methods de renderer doc nhanh.

### 2.2 Debug filter state

- [x] Implement `DebugFilterState` trong cung module:
- [x] - `active_filter` (`all|signals|thresholds|execution|errors`)
- [x] - `focused_agent`
- [x] - `log_frozen`
- [x] - compact/full mode state
- [x] Them transitions helpers: cycle_filter, toggle_freeze, set_focus_agent, toggle_compact.

### 2.3 Dashboard renderer

- [x] Tao `src/multi_agent/debug_render.py`.
- [x] Implement `DashboardRenderer` layout voi rich:
- [x] - HeaderPanel
- [x] - AgentsTable
- [x] - FocusMarketsPanel
- [x] - SignalsPanel
- [x] - ThresholdPanel
- [x] - LiveLogsPanel
- [x] - FooterHintPanel
- [x] Header panel phai co `last_action` row va clear sau 5s.
- [x] Agents table show key map `1..6` theo order hien tai.

### 2.4 Color log bridge

- [x] Implement `ColorLogBridge` stateless:
- [x] - map logger -> color
- [x] - map outcome PASS/BLOCK/SKIP/RECOVERED/DEGRADED/FAILED -> style
- [x] - helper format line `HH:MM:SS | LEVEL | AGENT/EVENT | ...`
- [x] Khong giu state filter trong class nay.

### 2.5 Rich live log handler

- [x] Implement `RichLiveLogHandler(logging.Handler)` trong `debug_render.py`.
- [x] `emit()` check `log_frozen`.
- [x] `emit()` format + colorize + `live.console.print(...)`.
- [x] `emit()` feed event vao `DebugEventRecorder`.
- [x] Dam bao local debug runtime disable/suppress default stdout handlers cho `multi_agent.*` khi can.

Exit criteria Phase 2:

- [x] Dashboard render du panel, logs cuon on dinh, recorder cap nhat dung du lieu.

---

## Phase 3 - Runtime instrumentation events

Muc tieu: bo sung event names explicit de debug duoc scan/signal/threshold/execution.

### 3.1 Market scan events

- [x] Add logs:
- [x] - `market_scan_start`
- [x] - `market_candidate`
- [x] - `market_candidate_skip`
- [x] - `market_scan_done`

### 3.2 Agent signal events

- [x] Add logs:
- [x] - `raw_signal`
- [x] - `raw_signal_skip`
- [x] - `gemini_filter_result`

### 3.3 Threshold/consensus events

- [x] Add logs:
- [x] - `threshold_check`
- [x] - `vote_check`
- [x] - `weight_check`
- [x] - `avg_conf_check`
- [x] - `consensus_check`
- [x] - `consensus_opened`
- [x] - `consensus_closed`

### 3.4 Execution events

- [x] Add logs:
- [x] - `execution_attempt`
- [x] - `execution_dry_run`
- [x] - `execution_success`
- [x] - `execution_failed`
- [x] - `execution_circuit_open`

### 3.5 Runtime control events

- [x] Add logs:
- [x] - `agent_paused`
- [x] - `agent_resumed`
- [x] - `capital_reset_all`
- [x] - `capital_reset`
- [x] - `force_evaluate_start`
- [x] - `force_evaluate_done`

Exit criteria Phase 3:

- [x] Live logs va threshold panel cho thay ro ly do PASS/BLOCK va execution path.

---

## Phase 4 - Keyboard controls + command bridge

Muc tieu: operator co the dieu khien runtime local khong can Telegram.

### 4.1 Keyboard thread + queue bridge

- [x] Trong `local_debug.py` / `debug_runtime.py`, tao keyboard thread:
- [x] - Windows: `msvcrt.getwch()`
- [x] - non-Windows fallback: `sys.stdin`
- [x] Bridge command vao event loop qua `asyncio.Queue`.
- [x] Tuyet doi khong goi orchestrator APIs truc tiep tu keyboard thread.

### 4.2 Command handlers

- [x] Implement mapping:
- [x] - `q` -> shutdown
- [x] - `p` -> pause/resume dashboard refresh
- [x] - `l` -> toggle compact/full log panel
- [x] - `f` -> cycle log filter
- [x] - `tab` -> cycle focused agent
- [x] - `r` -> reset all capital counters
- [x] - `1..6` -> force evaluate agent by display order
- [x] - `Shift+1..6` -> pause/resume agent by display order
- [x] Moi action update `last_action` header row.

### 4.3 Key hint/footer sync

- [x] Footer hint line luon hien mapping key -> agent name hien tai.
- [x] Khi danh sach agents doi thu tu, hint line update dong bo.

### 4.4 Safety indicators

- [x] Header phan biet ro `mode=LIVE` vs `mode=DRY_RUN`.
- [x] Header hien thi ro `execution_enabled` truoc khi co `execution_attempt` events.

Exit criteria Phase 4:

- [x] Keyboard controls full set hoat dong, phan hoi nhanh, `last_action` hien thi dung.

---

## Phase 5 - Hardening, error handling, va shutdown reliability

Muc tieu: app khong de vo terminal state va khong deadlock khi loi.

### 5.1 Error handling paths

- [x] Missing credentials/config -> fail fast truoc khi vao live dashboard.
- [ ] Provider exceptions -> log + continue next cycle.
- [ ] Refresh render exceptions -> log once, giu runtime song.
- [ ] Listener/keyboard errors -> khong crash orchestrator.

### 5.2 Performance guards

- [x] Refresh interval 500-1000ms (configurable qua env/arg).
- [x] Renderer chi doc cached snapshot, khong goi API ngoai trong render path.
- [x] Max log lines panel theo env `MULTI_AGENT_DEBUG_MAX_LOG_LINES`.

### 5.3 Shutdown choreography

- [x] `q` command dat shutdown sentinel.
- [x] Event loop nhan sentinel -> `orchestrator.stop()`.
- [x] Cancel + await refresh task.
- [x] Set shutdown event cho keyboard thread.
- [x] `keyboard_thread.join(timeout=2)`.
- [x] `live.__exit__()` restore terminal state.
- [x] Catch Ctrl+C (`KeyboardInterrupt`) va vao cung shutdown path.

Exit criteria Phase 5:

- [x] `q` va Ctrl+C deu thoat gon, terminal khong bi vo mode.

---

## Phase 6 - Tests (mock + unit + integration)

Muc tieu: test du depth ma khong can phu thuoc runtime live providers.

### 6.1 Mock tier

- [x] Tao `tests/multi_agent/mock_orchestrator.py` voi API parity:
- [x] - `start()` / `stop()`
- [x] - `pause_agent()` / `resume_agent()`
- [x] - `force_evaluate()`
- [x] - `get_status()`
- [x] - `get_recent_signals()`
- [x] - `get_recent_consensus()`
- [x] Support scripted outputs cho signals/consensus/status.

### 6.2 Unit tests

- [x] `test_debug_recorder.py`
- [x] - retention/eviction dung `maxlen`
- [x] - snapshot khong crash khi buffers rong
- [x] `test_debug_filter_state.py`
- [x] - cycle filter order dung
- [x] - toggle freeze/compact/focus dung
- [x] `test_debug_render.py`
- [x] - renderer khong crash voi empty state
- [x] - key mapping line render dung
- [x] `test_rich_live_log_handler.py`
- [x] - `log_frozen` skip emit
- [x] - emit route vao live console + recorder
- [x] - color mapper stable theo logger name
- [x] `test_local_debug_controls.py`
- [x] - command handlers goi dung orchestrator API
- [x] - `last_action` update va expire sau 5s

### 6.3 Integration tests

- [x] `test_local_debug_integration.py`
- [x] - app start/stop clean voi `MockOrchestrator`
- [x] - force evaluate cap nhat signals panel
- [x] - threshold block event xuat hien dung panel
- [x] - dry-run path xuat hien `execution_dry_run`

### 6.4 Manual smoke

- [ ] Chay local voi config that trong dry-run.
- [ ] Xac nhan mau agent de phan biet duoc trong burst logs.
- [ ] Xac nhan threshold panel giai thich ly do pass/fail.
- [ ] Xac nhan LIVE mode khong the bi nham voi DRY_RUN.
- [ ] Xac nhan `q` va Ctrl+C deu clean exit.

Exit criteria Phase 6:

- [ ] Test suite lien quan pass va manual smoke pass.

---

## Bien moi/CLI args can implement

### Env vars

- [x] `MULTI_AGENT_DEBUG_REFRESH_MS`
- [x] `MULTI_AGENT_DEBUG_MAX_LOG_LINES`
- [x] `MULTI_AGENT_DEBUG_FILTER`
- [x] `MULTI_AGENT_DEBUG_COMPACT`

### CLI args

- [x] `--config <path>`
- [x] `--log-level <level>`
- [x] `--refresh-ms <int>`
- [x] `--agent <name>`
- [x] `--compact`

---

## Risk tracker

- [ ] Risk: rich live + logging handlers xung dot, log bi duplicate.
  - Mitigation: isolate handler install scope cho `local_debug` va suppress stdout handlers cho `multi_agent.*`.
- [ ] Risk: keyboard thread race voi event loop.
  - Mitigation: command queue bridge, khong shared mutable writes tu thread.
- [ ] Risk: high log throughput lam dashboard giat.
  - Mitigation: cap max lines, compact mode, cheap formatting path.
- [ ] Risk: no-op keys gay hieu nham.
  - Mitigation: footer mapping luon hien key->agent hien tai.
- [ ] Risk: shutdown de lai terminal trang thai loi.
  - Mitigation: shutdown path tap trung, luon `live.__exit__()` trong finally.

---

## Suggested execution order

1. [ ] Phase 0 contract
2. [ ] Phase 1 bootstrap + skeleton
3. [ ] Phase 2 recorder + renderer + handler
4. [ ] Phase 3 instrumentation events
5. [ ] Phase 4 controls + actions
6. [ ] Phase 5 hardening + shutdown
7. [ ] Phase 6 tests + smoke

---

## Notes implementation

- [x] Khong mo rong scope sang GUI/web app.
- [x] Khong doi trading policy thresholds business logic; chi lam ro visibility/debug.
- [x] Khong print secrets/env raw values len dashboard/logs.
- [ ] Giu backward compatibility cho `headless.py` va startup path hien tai.
