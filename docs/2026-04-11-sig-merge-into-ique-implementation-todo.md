# SIG -> IQUE Merge Implementation To-Do (Weighted Agents Mode)

Nguon yeu cau: docs/design-sig-merge-into-ique.md
Ngay tao: 2026-04-11
Muc tieu: merge hoan toan tab SIG vao tab IQUE bang runtime toggle "Weighted Agents", giu I-Ching pipeline nguyen ven va hien thi ket qua side-by-side.

## Definition of Done tong

- [x] Tab SIG bi xoa hoan toan khoi app (panel, wiring, import, label).
- [x] Tab IQUE co them toggle "Weighted Agents" (runtime, default OFF, khong persist).
- [x] Khi toggle OFF: IQUE chay nhu cu, khong co WA side effects.
- [x] Khi toggle ON va bam "An Que": I-Ching va Weighted Agents chay doc lap, ket qua hien thi song song.
- [x] WA pipeline publish dung 4 events: `IQ_WA_STARTED`, `IQ_WA_SOURCE_DONE`, `IQ_WA_PREDICTION`, `IQ_WA_ERROR`.
- [x] Loi WA khong lam hong I-Ching; loi I-Ching khong lam hong WA.
- [x] `src/manual_signal/` core duoc chuyen ve `src/iching/weighted_agents/` theo design.
- [x] `ManualSignalRunner` va SIG-only modules bi xoa theo design.
- [x] Toan bo import `manual_signal.*` con lai duoc cap nhat/loai bo.
- [ ] Unit test + GUI wiring test + smoke test chay dat.

## Scope file du kien thay doi

### Move/copy sang package moi

- [x] src/manual_signal/aggregator.py -> src/iching/weighted_agents/aggregator.py
- [x] src/manual_signal/models.py -> src/iching/weighted_agents/models.py
- [x] src/manual_signal/sources.py -> src/iching/weighted_agents/sources.py
- [x] src/manual_signal/polymarket_link.py -> src/iching/weighted_agents/polymarket_link.py
- [x] src/manual_signal/market_lookup.py -> src/iching/weighted_agents/market_lookup.py

### Tao moi

- [x] src/iching/weighted_agents/__init__.py
- [x] src/iching/weighted_agents/runner.py

### Cap nhat

- [x] src/gui/panels/iching.py
- [x] src/gui/app.py
- [x] src/gui/__main__.py (neu dang ky panel/wiring o day)
- [x] Cac file import `manual_signal.*` con ton tai trong repo

### Xoa

- [x] src/manual_signal/runner.py
- [x] src/manual_signal/live_scanner.py
- [x] src/manual_signal/live_state.py
- [x] src/manual_signal/sizing_advisor.py
- [x] src/manual_signal/time_checker.py
- [x] src/manual_signal/__init__.py
- [x] src/gui/panels/manual_signal.py

## Phase 0 - Alignment truoc khi code

- [x] Doc lai docs/design-sig-merge-into-ique.md va khoa pham vi khong doi.
- [x] Xac nhan non-goal: khong auto-aggregate voi I-Ching, khong persist toggle, khong giu SIG tab.
- [x] Xac nhan default runtime: `wa_enabled = False` luc app start.
- [x] Chot naming convention tag UI IQUE WA: prefix `iq_wa_`.
- [x] Chot event contract payload cho 4 event `IQ_WA_*`.

## Phase 1 - Tao package `iching.weighted_agents`

- [x] Tao thu muc `src/iching/weighted_agents/`.
- [x] Tao `__init__.py` de expose cac symbol can import.
- [x] Dua 5 module core tu `manual_signal` sang package moi.
- [x] Dam bao import noi bo trong 5 module moi khong con tro ve `manual_signal.*`.
- [x] Dam bao khong keo theo SIG-only dependency vao package moi.

## Phase 2 - Implement `WeightedAgentsRunner`

- [x] Tao class `WeightedAgentsRunner` trong `src/iching/weighted_agents/runner.py`.
- [x] Constructor nhan dung dependencies:
- [x] - bus
- [x] - grok_client
- [x] - gemini_client
- [x] - serp_client
- [x] - pytrends_adapter (optional)
- [x] Tao source instances voi weight co dinh:
- [x] - Grok = 0.60
- [x] - Gemini = 0.20
- [x] - Serp = 0.20
- [x] Co `run_in_thread(home_team, away_team, league="")` non-blocking.
- [x] Co `_run_sync()` + event loop safe cho thread context.
- [x] Co `_run()` publish `IQ_WA_STARTED` truoc khi chay source.
- [x] Co `_run_sources()` chay parallel bang `asyncio.gather`.
- [x] Co `_run_source_safe()` de fail-soft tung source va van publish `IQ_WA_SOURCE_DONE`.
- [x] Sau aggregate, publish `IQ_WA_PREDICTION`.
- [x] Bat exception cap cao va publish `IQ_WA_ERROR`.

## Phase 3 - Refactor `IChingPanel` cho dual mode

### Constructor va state

- [x] Them parameter `wa_runner: WeightedAgentsRunner | None = None`.
- [x] Them state:
- [x] - `self._wa_runner`
- [x] - `self._wa_enabled` (default False)
- [x] - `self._is_wa_running` (default False)

### UI widgets

- [x] Them checkbox `iq_wa_toggle` ngay duoi team checkbox, tren nut An Que.
- [x] Them `iq_wa_section` (mac dinh an khi toggle OFF).
- [x] Them 3 source cards:
- [x] - `iq_wa_card_grok`
- [x] - `iq_wa_card_gemini`
- [x] - `iq_wa_card_serp`
- [x] Them `iq_wa_result_box` de hien aggregate prediction.
- [x] Them UI loading/error state cho WA section.
- [x] Neu `wa_runner is None`: disable toggle + tooltip "Can cau hinh Grok/Gemini/Serp".

### Callback va execution flow

- [x] Them `_on_wa_toggle()`:
- [x] - Bat/tat `self._wa_enabled`
- [x] - OFF thi an `iq_wa_section`
- [x] Cap nhat `_on_an_que_clicked()`:
- [x] - I-Ching flow giu nguyen
- [x] - Neu WA ON + runner co san + khong dang chay WA thi trigger `run_in_thread(...)`
- [x] - Reset WA section truoc moi lan chay
- [x] - Set lock `self._is_wa_running = True` dung luc

### Event subscriptions

- [x] Bind `IQ_WA_STARTED` -> `_on_wa_started`
- [x] Bind `IQ_WA_SOURCE_DONE` -> `_on_wa_source_done`
- [x] Bind `IQ_WA_PREDICTION` -> `_on_wa_prediction`
- [x] Bind `IQ_WA_ERROR` -> `_on_wa_error`
- [x] Trong moi callback, update dung card/result + clear lock khi ket thuc.

## Phase 4 - App wiring va bo SIG tab

- [x] Cap nhat `PANELS` bo key `manual_signal`.
- [x] Xoa label `SIG` khoi `PANEL_LABELS`.
- [x] Instantiate `WeightedAgentsRunner` trong bootstrap app.
- [x] Inject `wa_runner` vao `IChingPanel`.
- [x] Xoa import `ManualSignalPanel`.
- [x] Xoa registration `PANEL_REGISTRY["manual_signal"]`.
- [x] Xac nhan thu tu panel sau merge dung voi expectation cua user.

## Phase 5 - Xoa SIG legacy modules

- [x] Xoa `src/gui/panels/manual_signal.py`.
- [x] Xoa cac SIG-only module trong `src/manual_signal/` theo danh sach design.
- [x] Neu con file `src/manual_signal/` sau cleanup, dam bao khong con symbol duoc app/runtime su dung.

## Phase 6 - Global import migration

- [x] Scan toan repo tim `manual_signal.`
- [x] Cap nhat import core modules sang `iching.weighted_agents.`
- [x] Loai bo import khong con su dung sau khi SIG bi xoa.
- [x] Chot state cuoi: khong con runtime import den panel SIG.

## Phase 7 - Error handling va edge-case behavior

- [x] Toggle ON nhung chua fetch market: hanh vi nut "An Que" giu guard hien tai.
- [x] WA chay song song voi I-Ching, khong block lan nhau.
- [x] WA xong truoc I-Ching: WA hien ngay.
- [x] I-Ching xong truoc WA: I-Ching hien ngay.
- [x] 1 source WA fail: card do hien error, source khac van xong, aggregate van chay.
- [x] Toan WA fail: show `IQ_WA_ERROR` trong WA section, khong crash panel.
- [x] User click lai khi dang chay: lock state ngan duplicate run.

## Phase 8 - Test plan

### Unit tests (weighted agents)

- [x] test_weighted_runner_publishes_started
- [x] test_weighted_runner_source_done_emitted_per_source
- [x] test_weighted_runner_aggregate_prediction_emitted
- [x] test_weighted_runner_source_exception_fail_soft
- [x] test_weighted_runner_pipeline_exception_emits_error

### GUI tests (iching panel)

- [x] test_wa_toggle_default_off
- [x] test_wa_section_hidden_when_toggle_off
- [x] test_wa_toggle_disabled_when_runner_none
- [x] test_an_que_triggers_wa_when_enabled
- [x] test_wa_source_cards_update_progressively
- [x] test_wa_error_rendered_without_breaking_iching

### Wiring tests

- [x] test_app_panels_no_manual_signal
- [x] test_app_panel_labels_no_sig
- [x] test_iching_panel_receives_wa_runner

### Smoke test manual

- [ ] Chay app, xac nhan khong con SIG tab.
- [ ] Vao IQUE, toggle OFF -> flow cu hoat dong nhu truoc.
- [ ] Toggle ON -> bam An Que -> thay WA section cap nhat theo source.
- [ ] Gia lap 1 source timeout -> panel van render cac ket qua con lai.

## Phase 9 - Regression safety

- [x] Kiem tra khong vo flow TP/HEDGE/CONTROL/PAPER.
- [x] Kiem tra khong vo flow parse link trong IQUE (home/away).
- [x] Kiem tra khong vo logic an_que + render bang que.
- [x] Kiem tra startup app khong import module da bi xoa.

## Khong duoc lam (non-goals)

- [x] Khong auto-combine quyet dinh giua I-Ching va Weighted Agents.
- [x] Khong luu persistent cho WA toggle vao config/env.
- [x] Khong giu lai SIG tab o bat ky hinh thuc an/hien.
- [x] Khong dua SIG-only modules vao package weighted agents moi.

## Tieu chi nghiem thu cuoi

- [ ] Hoan tat checklist Phase 1 -> Phase 9.
- [x] Toan bo test lien quan pass.
- [ ] App chay duoc voi IQUE dual-mode va khong con SIG tab.
- [ ] Behavior runtime khop 100% voi decision log trong design.

---

## Task Board da tach nho (P1/P2/P3)

Muc tieu phan nay: chia checklist thanh cac batch co the giao viec va implement ngay, moi batch ket thuc phai co output kiem chung ro rang.

### P1 - Structural migration (khong doi behavior I-Ching)

#### P1.1 Tao package weighted_agents

- [x] Tao folder `src/iching/weighted_agents/` + file `__init__.py`.
- [x] Copy 5 module core tu `src/manual_signal/` sang package moi.
- [x] Cap nhat import noi bo trong 5 module moi ve namespace `iching.weighted_agents`.
- [x] Khong import `manual_signal.runner` hoac SIG-only modules trong package moi.

Exit criteria P1.1:

- [x] Import smoke pass: package `src/iching/weighted_agents/` co the import duoc tung module.

#### P1.2 Global import migration (phan core)

- [x] Scan toan repo tim `manual_signal.aggregator|models|sources|polymarket_link|market_lookup`.
- [x] Cap nhat sang `iching.weighted_agents.*` tai cac diem dang dung.
- [x] Dam bao khong con import core symbol tro ve package cu.

Exit criteria P1.2:

- [x] Search `manual_signal.` chi con lai cac module SIG-only se xoa o P3.

#### P1.3 App wiring bo SIG tab (tam thoi chua xoa file)

- [x] Xoa key `manual_signal` khoi PANELS.
- [x] Xoa label `SIG` khoi PANEL_LABELS.
- [x] Xoa registration panel SIG khoi bootstrap.
- [x] Xoa import `ManualSignalPanel` khoi wiring files.

Exit criteria P1.3:

- [x] App mo len khong hien SIG tab.
- [x] App startup khong crash vi import SIG panel.

### P2 - Weighted Agents integration vao IQUE

#### P2.1 Implement WeightedAgentsRunner

- [x] Tao `src/iching/weighted_agents/runner.py` voi class `WeightedAgentsRunner`.
- [x] Constructor khoi tao 3 sources (60/20/20) + aggregator.
- [x] Implement `run_in_thread()` non-blocking.
- [x] Implement `_run()` publish `IQ_WA_STARTED`, `IQ_WA_PREDICTION`, `IQ_WA_ERROR`.
- [x] Implement `_run_source_safe()` publish `IQ_WA_SOURCE_DONE` cho tung source.

Exit criteria P2.1:

- [x] Unit test runner pass cho path success va error.

#### P2.2 Inject runner vao app bootstrap

- [x] Instantiate `WeightedAgentsRunner` trong app bootstrap.
- [x] Inject vao constructor `IChingPanel(..., wa_runner=...)`.
- [x] Dam bao truong hop thieu clients van tao duoc panel (wa_runner hoac source null-safe).

Exit criteria P2.2:

- [x] IQUE panel khoi tao duoc o ca 2 mode: co/khong co WA dependency.

#### P2.3 Refactor IChingPanel: state + toggle + section

- [x] Them state `_wa_runner`, `_wa_enabled=False`, `_is_wa_running=False`.
- [x] Them checkbox `iq_wa_toggle`.
- [x] Them `iq_wa_section` + 3 source cards + result box.
- [x] Toggle OFF thi an section; toggle ON thi hien khi run.
- [x] Neu `wa_runner is None`, disable toggle + hint message.

Exit criteria P2.3:

- [x] UI render du widget WA ma khong anh huong section I-Ching cu.

#### P2.4 Refactor IChingPanel: execution + events

- [x] Update `_on_an_que_clicked()` de fork WA run khi toggle ON.
- [x] Bind 4 subscriptions `IQ_WA_*`.
- [x] Implement callbacks render progressive source cards.
- [x] Implement callback error path khong vo I-Ching.
- [x] Clear lock `_is_wa_running` dung luc ket thuc/error.

Exit criteria P2.4:

- [x] Flow ON: bam An Que -> I-Ching va WA deu chay.
- [x] Flow OFF: bam An Que -> hanh vi giong truoc merge.

### P3 - Cleanup + hardening + test gate

#### P3.1 Xoa SIG legacy code

- [x] Xoa `src/gui/panels/manual_signal.py`.
- [x] Xoa cac file SIG-only trong `src/manual_signal/` theo design.
- [x] Kiem tra import graph sau xoa khong con dangling import.

Exit criteria P3.1:

- [x] Search repository khong con su dung runtime symbol SIG.

#### P3.2 Bo sung/hoan thien test

- [x] Unit tests cho `WeightedAgentsRunner` (started/source_done/prediction/error).
- [x] GUI tests cho IQUE WA toggle + section visibility + progressive update.
- [x] Wiring tests cho app panels (khong con SIG, co IQUE).
- [ ] Smoke test manual theo 2 mode ON/OFF.

Exit criteria P3.2:

- [x] Toan bo test lien quan pass.

#### P3.3 Regression + release checklist

- [x] Verify tab Control/TP/HEDGE/Pipeline/Paper khong regression.
- [x] Verify parse Polymarket link trong IQUE van dung.
- [x] Verify behavior edge cases trong design (partial source fail, dual completion race).
- [x] Chot release note ngan: "SIG merged into IQUE (Weighted Agents toggle)".

Exit criteria P3.3:

- [ ] Manual QA pass cho ca flow co va khong co WA.

---

## Suggested execution order (nhanh va an toan)

- [x] Batch A: P1.1 + P1.2 (namespace migration)
- [x] Batch B: P2.1 + P2.2 (runner + bootstrap injection)
- [x] Batch C: P2.3 + P2.4 (UI + event wiring)
- [x] Batch D: P1.3 + P3.1 (remove SIG tab + delete legacy)
- [ ] Batch E: P3.2 + P3.3 (tests + regression + release note)

Gate giua cac batch:

- [x] Khong sang batch tiep theo neu startup app dang fail.
- [x] Khong xoa legacy truoc khi IQUE WA mode chay on/off on dinh.
- [x] Khong merge neu test gate chua xanh.

## Release note ngan

- SIG merged into IQUE (Weighted Agents toggle).

