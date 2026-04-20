# Multi-Agent Framework Implementation To-Do (Task 1-10)

Nguá»“n yÃªu cáº§u: docs/2026-04-20-multi-agent-framework-design.md  
NgÃ y táº¡o: 2026-04-20  
Pháº¡m vi: chá»‰ triá»ƒn khai Task 1 Ä‘áº¿n Task 10 trong design (framework core).  
Má»¥c tiÃªu: hoÃ n thiá»‡n táº§ng orchestration Ä‘a agent, consensus voting, capital control, persistence vÃ  cáº¥u hÃ¬nh runtime.

## TuyÃªn bá»‘ pháº¡m vi

- Bao gá»“m: Models, BaseAgent, EventBus, CapitalTracker, HealthMonitor, SignalStore, SignalHistoryRepository, EnsembleVoter, AgentOrchestrator, má»Ÿ rá»™ng config schema.
- KhÃ´ng bao gá»“m trong file nÃ y: Task 11+ (Gemini client, headless multi-agent, unified entrypoint, Telegram Part 3 nÃ¢ng cao).

## Definition of Done tá»•ng

- [x] HoÃ n thÃ nh toÃ n bá»™ module tá»« Task 1 Ä‘áº¿n Task 10 Ä‘Ãºng interface theo design.
- [x] Táº¥t cáº£ unit tests cá»§a core framework pass.
- [x] CÃ³ integration test pipeline: `SignalEvent -> consensus -> reserve capital -> persist consensus`.
- [x] KhÃ´ng cÃ³ lá»—i import chÃ©o hoáº·c circular dependency trong package `src/btc_auto/multi_agent/`.
- [x] CÃ³ config schema `multi_agent` trong `control_config.yaml` vá»›i default há»£p lá»‡.
- [x] CÃ³ tÃ i liá»‡u cáº­p nháº­t tráº¡ng thÃ¡i implementation cho design file.

## Scope file dá»± kiáº¿n thay Ä‘á»•i

### Files má»›i cáº§n táº¡o

- [x] src/btc_auto/multi_agent/__init__.py
- [x] src/btc_auto/multi_agent/models.py
- [x] src/btc_auto/multi_agent/base_agent.py
- [x] src/btc_auto/multi_agent/event_bus.py
- [x] src/btc_auto/multi_agent/capital_tracker.py
- [x] src/btc_auto/multi_agent/health_monitor.py
- [x] src/btc_auto/multi_agent/signal_store.py
- [x] src/btc_auto/multi_agent/signal_history_repo.py
- [x] src/btc_auto/multi_agent/ensemble_voter.py
- [x] src/btc_auto/multi_agent/orchestrator.py
- [x] tests/btc_auto/multi_agent/test_models.py
- [x] tests/btc_auto/multi_agent/test_base_agent.py
- [x] tests/btc_auto/multi_agent/test_event_bus.py
- [x] tests/btc_auto/multi_agent/test_capital_tracker.py
- [x] tests/btc_auto/multi_agent/test_health_monitor.py
- [x] tests/btc_auto/multi_agent/test_signal_store.py
- [x] tests/btc_auto/multi_agent/test_signal_history_repo.py
- [x] tests/btc_auto/multi_agent/test_ensemble_voter.py
- [x] tests/btc_auto/multi_agent/test_orchestrator.py
- [x] tests/btc_auto/multi_agent/integration/test_orchestrator_flow.py
- [x] docs/2026-04-20-multi-agent-framework-implementation-todo-1-10.md (file nÃ y).

### Files hiá»‡n cÃ³ cáº§n sá»­a

- [x] control_config.yaml
- [x] docs/2026-04-20-multi-agent-framework-design.md (thÃªm implementation tracker, náº¿u cáº§n).

## Phase 0 - Alignment vÃ  contract khÃ³a

- [x] Chá»‘t naming conventions cho enum, dataclass, event type theo design.
- [x] Chá»‘t threshold Ä‘á»™ng consensus: `max(min_consensus, int(healthy_count * 0.5))`.
- [x] Chá»‘t rule hard capital limit cho tá»«ng agent + `ensemble`.
- [x] Chá»‘t strategy signal window: há»— trá»£ `per_agent_ttl` vÃ  `rolling_decay`.
- [x] Chá»‘t policy lá»—i:
- [x] - lá»—i trong handler EventBus khÃ´ng lÃ m cháº¿t handler khÃ¡c.
- [x] - lá»—i evaluate cá»§a agent khÃ´ng lÃ m cháº¿t toÃ n há»‡ thá»‘ng.
- [x] - lá»—i DynamoDB khÃ´ng lÃ m crash runtime loop ngay.

Exit criteria Phase 0:

- [x] Team thá»‘ng nháº¥t rÃµ contract trÆ°á»›c khi báº¯t Ä‘áº§u code.

## Phase 1 - Task 1: Models (`models.py`)

- [x] Táº¡o `SignalDirection`, `AgentStatus` enum Ä‘Ãºng value.
- [x] Táº¡o dataclass: `AgentSignal`, `SignalEvent`, `ConsensusDecision`, `CapitalStatus`.
- [x] ThÃªm typing rÃµ rÃ ng cho fields (`dict[str, Any]` náº¿u cáº§n).
- [x] Äáº£m báº£o `SignalEvent.event_type = "agent_signal"` Ä‘á»ƒ EventBus subscribe á»•n Ä‘á»‹nh.

### Tests báº¯t buá»™c

- [x] `test_models.py`: enum values Ä‘Ãºng.
- [x] `test_models.py`: dataclass khá»Ÿi táº¡o máº·c Ä‘á»‹nh `metadata` khÃ´ng bá»‹ shared mutable.
- [x] `test_models.py`: serialization-friendly cho cÃ¡c trÆ°á»ng timestamp/direction.

Exit criteria Phase 1:

- [x] Model layer compile sáº¡ch vÃ  pass test cÆ¡ báº£n.

## Phase 2 - Task 2: BaseAgent (`base_agent.py`)

- [x] Táº¡o abstract class `BaseAgent` vá»›i `evaluate()` abstractmethod.
- [x] Implement `run_loop(event_bus)`:
- [x] - gá»i `evaluate()` theo chu ká»³.
- [x] - publish signal khi cÃ³ dá»¯ liá»‡u.
- [x] - báº¯t exception vÃ  cáº­p nháº­t `_consecutive_errors`.
- [x] Implement status transition: `HEALTHY`, `DEGRADED`, `FAILED`.
- [x] Implement exponential backoff (`_compute_backoff`).
- [x] Äáº£m báº£o `CancelledError` Ä‘Æ°á»£c raise láº¡i Ä‘Ãºng chuáº©n asyncio.

### Tests báº¯t buá»™c

- [x] `test_base_agent.py`: `evaluate()` tráº£ None thÃ¬ khÃ´ng publish event.
- [x] `test_base_agent.py`: cÃ³ signal thÃ¬ publish 1 event Ä‘Ãºng payload.
- [x] `test_base_agent.py`: exception 1 láº§n -> DEGRADED.
- [x] `test_base_agent.py`: exception >=3 láº§n -> FAILED.
- [x] `test_base_agent.py`: recover sau láº§n evaluate thÃ nh cÃ´ng -> HEALTHY.
- [x] `test_base_agent.py`: backoff tÄƒng theo cáº¥p sá»‘ nhÃ¢n vÃ  cap á»Ÿ 300s.

Exit criteria Phase 2:

- [x] BaseAgent á»•n Ä‘á»‹nh vÃ  cÃ³ behavior lá»—i Ä‘Ãºng theo design.

## Phase 3 - Task 3: EventBus (`event_bus.py`)

- [x] Táº¡o `subscribe(event_type, handler)`.
- [x] Táº¡o `publish(event)` Ä‘á»c `event_type` tá»« object.
- [x] Táº¡o `publish_all(event_type, event)` vá»›i isolation error tá»«ng handler.
- [x] Äáº£m báº£o event khÃ´ng bá»‹ drop khi nhiá»u subscriber.

### Tests báº¯t buá»™c

- [x] `test_event_bus.py`: nhiá»u handlers cÃ¹ng nháº­n 1 event.
- [x] `test_event_bus.py`: handler lá»—i khÃ´ng lÃ m handler khÃ¡c máº¥t event.
- [x] `test_event_bus.py`: subscribe event type khÃ¡c nhau hoáº¡t Ä‘á»™ng Ä‘Ãºng.

Exit criteria Phase 3:

- [x] Pub/sub cháº¡y Ä‘Ãºng vÃ  cÃ³ lá»—i cÃ´ láº­p.

## Phase 4 - Task 4 + 5: CapitalTracker vÃ  HealthMonitor

### 4A. CapitalTracker (`capital_tracker.py`)

- [x] Implement `can_deploy`, `reserve`, `release`, `get_status`.
- [x] Táº¡o exception `CapitalLimitExceeded` vá»›i message rÃµ rÃ ng.
- [x] Äáº£m báº£o `release()` khÃ´ng cho deployed Ã¢m.

### 4B. HealthMonitor (`health_monitor.py`)

- [x] Implement `healthy_count`, `total_count`.
- [x] Implement `get_health_report()` gá»“m status, last_evaluated, consecutive_errors.

### Tests báº¯t buá»™c

- [x] `test_capital_tracker.py`: reserve trong háº¡n má»©c pass.
- [x] `test_capital_tracker.py`: reserve vÆ°á»£t háº¡n má»©c raise `CapitalLimitExceeded`.
- [x] `test_capital_tracker.py`: release cáº­p nháº­t deployed Ä‘Ãºng.
- [x] `test_capital_tracker.py`: `get_status()` tÃ­nh Ä‘Ãºng utilization.
- [x] `test_health_monitor.py`: `healthy_count` chÃ­nh xÃ¡c theo tráº¡ng thÃ¡i.
- [x] `test_health_monitor.py`: health report Ä‘á»§ fields.

Exit criteria Phase 4:

- [x] Capital control vÃ  health metrics sáºµn sÃ ng cho consensus layer.

## Phase 5 - Task 6: SignalStore (`signal_store.py`)

- [x] Táº¡o `StoredSignal` dataclass vá»›i `received_at`, `expires_at`.
- [x] Implement `upsert(agent_name, signal)` theo key `market_id -> agent_name`.
- [x] Implement `get_valid_signals(market_id)` cho 2 strategy:
- [x] - `per_agent_ttl`: lá»c theo `expires_at`.
- [x] - `rolling_decay`: tráº£ má»i signal cÃ²n lÆ°u.
- [x] Implement `get_weighted_signals(market_id)` dÃ¹ng `decay_weight()`.

### Tests báº¯t buá»™c

- [x] `test_signal_store.py`: upsert ghi Ä‘Ã¨ signal cÅ© cÃ¹ng agent/market.
- [x] `test_signal_store.py`: TTL expiry loáº¡i signal háº¿t háº¡n.
- [x] `test_signal_store.py`: rolling_decay tráº£ list Ä‘áº§y Ä‘á»§.
- [x] `test_signal_store.py`: decay weight giáº£m theo thá»i gian.

Exit criteria Phase 5:

- [x] Signal window layer hoáº¡t Ä‘á»™ng Ä‘Ãºng cho cáº£ 2 mode.

## Phase 6 - Task 8: SignalHistoryRepository (`signal_history_repo.py`)

- [x] Implement constructor nháº­n `table_name`, `region`, `signal_ttl_days`.
- [x] Implement `save_signal(agent_name, signal)` ghi item `SIGNAL#{market_id}`.
- [x] Implement `save_consensus(decision)` ghi item `CONSENSUS#{market_id}`.
- [x] Convert sá»‘ thá»±c sang `Decimal` Ä‘Ãºng chuáº©n boto3.
- [x] TÃ­nh field TTL unix timestamp Ä‘Ãºng ngÃ y háº¿t háº¡n.

### Tests báº¯t buá»™c

- [x] `test_signal_history_repo.py`: `save_signal()` gá»i `put_item` Ä‘Ãºng schema.
- [x] `test_signal_history_repo.py`: `save_consensus()` gá»i `put_item` Ä‘Ãºng schema.
- [x] `test_signal_history_repo.py`: field `ttl` Ä‘Æ°á»£c set.
- [x] `test_signal_history_repo.py`: decimal conversion khÃ´ng máº¥t dá»¯ liá»‡u confidence/size.

Exit criteria Phase 6:

- [x] Persistence layer ghi Ä‘Æ°á»£c signal vÃ  consensus theo schema design.

## Phase 7 - Task 7: EnsembleVoter (`ensemble_voter.py`)

- [x] Wire subscribe `event_bus.subscribe("agent_signal", on_signal_event)`.
- [x] Implement `on_signal_event()`:
- [x] - upsert SignalStore.
- [x] - persist signal vÃ o repository.
- [x] - evaluate consensus vÃ  trigger execute khi Ä‘áº¡t ngÆ°á»¡ng.
- [x] Implement `_evaluate_consensus(market_id)`:
- [x] - chia nhÃ³m YES/NO.
- [x] - chá»n direction Ä‘áº¡t threshold.
- [x] - tÃ­nh `avg_size`, `avg_confidence`, `ensemble_size`.
- [x] Implement `_execute_consensus(decision)`:
- [x] - check `CapitalTracker.can_deploy`.
- [x] - reserve capital ensemble.
- [x] - Ä‘Ã¡nh dáº¥u market active Ä‘á»ƒ trÃ¡nh double trigger.
- [x] - persist consensus.
- [x] - Ä‘á»ƒ TODO execution gateway theo design.

### Tests báº¯t buá»™c

- [x] `test_ensemble_voter.py`: consensus YES Ä‘áº¡t ngÆ°á»¡ng -> táº¡o decision.
- [x] `test_ensemble_voter.py`: consensus NO Ä‘áº¡t ngÆ°á»¡ng -> táº¡o decision.
- [x] `test_ensemble_voter.py`: khÃ´ng Ä‘á»§ ngÆ°á»¡ng -> khÃ´ng execute.
- [x] `test_ensemble_voter.py`: market Ä‘ang active -> khÃ´ng execute láº§n 2.
- [x] `test_ensemble_voter.py`: capital limit hit -> skip execute.

Exit criteria Phase 7:

- [x] Ensemble logic cháº¡y Ä‘Ãºng ngÆ°á»¡ng Ä‘á»™ng vÃ  an toÃ n vá»‘n.

## Phase 8 - Task 9: AgentOrchestrator (`orchestrator.py`)

- [x] Implement `__init__` Ä‘á»ƒ wire toÃ n bá»™ component core.
- [x] Implement `_build_agents()` theo mapping config.
- [x] Chá»‰ build agent `enabled=true`.
- [x] Implement `start()` táº¡o task cho tá»«ng agent.
- [x] Implement `stop()` cancel vÃ  gather tasks an toÃ n.
- [x] Implement `get_status()` tá»•ng há»£p health + capital.

### Tests báº¯t buá»™c

- [x] `test_orchestrator.py`: start táº¡o Ä‘Ãºng sá»‘ lÆ°á»£ng tasks theo enabled agents.
- [x] `test_orchestrator.py`: stop há»§y task sáº¡ch, khÃ´ng leak.
- [x] `test_orchestrator.py`: get_status cÃ³ Ä‘á»§ keys `agents`, `capital`.

Exit criteria Phase 8:

- [x] Orchestrator khá»Ÿi Ä‘á»™ng/dá»«ng á»•n Ä‘á»‹nh vÃ  expose status chuáº©n.

## Phase 9 - Task 10: Config Schema (`control_config.yaml`)

- [x] ThÃªm root `multi_agent` Ä‘Ãºng schema trong design.
- [x] ThÃªm section `ensemble`, `agents`, `dynamodb`.
- [x] Set default values giá»‘ng design cho cÃ¡c trÆ°á»ng quan trá»ng.
- [x] Validate backward compatibility: khÃ´ng lÃ m há»ng cÃ¡c section cÅ© (`wallet_copy`, ...).

### Tests/verify báº¯t buá»™c

- [x] Kiá»ƒm tra parser config Ä‘á»c Ä‘Æ°á»£c `multi_agent` Ä‘áº§y Ä‘á»§.
- [x] Kiá»ƒm tra khi thiáº¿u optional field thÃ¬ cÃ³ fallback há»£p lÃ½.

Exit criteria Phase 9:

- [x] Runtime Ä‘á»c config thÃ nh cÃ´ng vÃ  khÃ´ng áº£nh hÆ°á»Ÿng service hiá»‡n cÃ³.

## Phase 10 - Integration, QA, vÃ  handover

- [x] Viáº¿t integration test `test_orchestrator_flow.py`:
- [x] - mock 3 agents phÃ¡t signal cÃ¹ng market.
- [x] - verify event bus flow end-to-end.
- [x] - verify consensus Ä‘Æ°á»£c táº¡o vÃ  persist.
- [x] - verify capital ensemble Ä‘Æ°á»£c reserve.
- [x] Cháº¡y full test suite multi-agent.
- [x] Kiá»ƒm tra type-check/lint (náº¿u pipeline hiá»‡n táº¡i yÃªu cáº§u).
- [x] Cáº­p nháº­t design doc tráº¡ng thÃ¡i triá»ƒn khai Task 1-10.

### Suggested commands

- [x] `pytest tests/btc_auto/multi_agent -v`
- [x] `pytest tests/btc_auto/multi_agent/integration/test_orchestrator_flow.py -v`
- [x] `pytest -k "multi_agent" -v`

Exit criteria Phase 10:

- [x] Core framework Task 1-10 sáºµn sÃ ng merge.

## Rá»§i ro vÃ  lÆ°u Ã½ triá»ƒn khai

- [x] TrÃ¡nh coupling trá»±c tiáº¿p giá»¯a `ensemble_voter.py` vÃ  execution layer á»Ÿ giai Ä‘oáº¡n Task 1-10.
- [x] TrÃ¡nh gá»i boto3 sync trong hot path quÃ¡ nhiá»u; Æ°u tiÃªn isolate vÃ  mock ká»¹ trong tests.
- [x] Äáº£m báº£o threshold consensus khÃ´ng tá»¥t dÆ°á»›i `min_consensus` khi healthy_count tháº¥p.
- [x] KhÃ´ng Ä‘á»ƒ `CapitalTracker` bá»‹ lá»‡ch sá»‘ khi integration test reset state.

## Checklist Ä‘Ã³ng scope Task 1-10

- [x] HoÃ n thÃ nh module 1-10.
- [x] Test unit + integration pass.
- [x] Cáº¥u hÃ¬nh yaml Ä‘Ã£ merge.
- [x] KhÃ´ng regression cho runtime hiá»‡n táº¡i.
- [x] CÃ³ thá»ƒ báº¯t Ä‘áº§u Task 11+ mÃ  khÃ´ng refactor láº¡i core.

