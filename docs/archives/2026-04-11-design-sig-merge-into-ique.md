# Design: Merge SIG tab vào IQUE tab (Weighted Agents Mode)

**Ngày:** 2026-04-11  
**Trạng thái:** Confirmed — Ready for Implementation  
**Tác giả:** Brainstorming session

---

## 1. Understanding Summary

| | |
|---|---|
| **Là gì** | Merge tab SIG vào tab IQUE bằng cách thêm toggle "Weighted Agents" runtime |
| **Tại sao** | SIG và IQUE trùng lặp nhiều (cùng dùng Gemini + Grok clients), muốn giảm UI complexity |
| **Cho ai** | User hiện tại của SIG và IQUE tab |
| **Constraint chính** | Tab SIG bị xóa hoàn toàn; toggle không persist (reset khi restart) |
| **Non-goal** | Không auto-aggregate kết quả; không persistent config; không giữ SIG tab |

---

## 2. Assumptions

1. Polymarket link → parse `home_team` + `away_team` đã có sẵn qua `PolymarketLinkResolver` (dùng lại)
2. `src/manual_signal/` core files (`sources`, `aggregator`, `models`) được move vào `src/iching/weighted_agents/`
3. Toggle mặc định là **OFF** khi app start
4. Khi Weighted Agents pipeline lỗi → hiển thị error trong section WA, I-Ching vẫn OK
5. Kết quả từ I-Ching và Weighted Agents hiển thị **side-by-side** (không auto-combine), user tự quyết

---

## 3. Architecture Overview

IQUE tab trở thành "dual-mode decision panel":

```
┌──────────────────────────────── IQUE TAB ──────────────────────────────────┐
│                                                                              │
│  [Polymarket Link ________________] [Lấy Trận]                              │
│  ☑ Team A   ☑ Team B                                                         │
│  [☐ Weighted Agents]  ← toggle mới (runtime, không persist)                 │
│  [An Quẻ]  ← trigger cả hai pipeline nếu toggle ON                         │
│                                                                              │
│  ──── I-CHING (luôn chạy) ────        ──── WEIGHTED AGENTS (nếu ON) ────   │
│  Quẻ Phải │ Quẻ Trái                  ┌─GROK 60%─┐ ┌─GEM 20%─┐ ┌─SERP─┐  │
│  Tables + RAG verdicts                │ verdict  │ │ verdict │ │ err  │  │
│  (Gemini + Grok)                      └──────────┘ └─────────┘ └──────┘  │
│                                        Score: 0.72 │ Team X │ Majority    │
└──────────────────────────────────────────────────────────────────────────────┘
```

**Execution flow khi toggle ON:**

```
User click "An Quẻ"
       │
       ├──► I-Ching pipeline (unchanged)
       │         ├─ generate hexagram
       │         ├─ Gemini RAG analysis
       │         └─ Grok RAG analysis
       │                    │
       │                    └──► render I-Ching section
       │
       └──► WeightedAgentsRunner.run_in_thread(home_team, away_team)
                 ├─ GrokSignalSource (60%)    ─┐
                 ├─ GeminiSignalSource (20%)   ├─ asyncio.gather (parallel)
                 └─ SerpSignalSource (20%)    ─┘
                              │
                              ├─ IQ_WA_SOURCE_DONE (per agent, progressive)
                              └─ IQ_WA_PREDICTION (aggregated)
                                           │
                                           └──► render WA section
```

---

## 4. File Changes

### 4.1 Di chuyển (Move)

| From | To |
|---|---|
| `src/manual_signal/aggregator.py` | `src/iching/weighted_agents/aggregator.py` |
| `src/manual_signal/models.py` | `src/iching/weighted_agents/models.py` |
| `src/manual_signal/sources.py` | `src/iching/weighted_agents/sources.py` |
| `src/manual_signal/polymarket_link.py` | `src/iching/weighted_agents/polymarket_link.py` |
| `src/manual_signal/market_lookup.py` | `src/iching/weighted_agents/market_lookup.py` |

> `polymarket_link.py` đang được import bởi cả SIG lẫn IQUE. Sau merge, IQUE own nó trong package của mình.

### 4.2 Tạo mới (Create)

| File | Mô tả |
|---|---|
| `src/iching/weighted_agents/__init__.py` | Package init |
| `src/iching/weighted_agents/runner.py` | `WeightedAgentsRunner` — lightweight, không có SIG-only deps |

### 4.3 Xóa (Delete)

| File | Lý do |
|---|---|
| `src/manual_signal/runner.py` | Replaced bởi `WeightedAgentsRunner` |
| `src/manual_signal/live_scanner.py` | SIG-only |
| `src/manual_signal/live_state.py` | SIG-only |
| `src/manual_signal/sizing_advisor.py` | SIG-only |
| `src/manual_signal/time_checker.py` | SIG-only |
| `src/manual_signal/__init__.py` | Package bị giải thể |
| `src/gui/panels/manual_signal.py` | SIG panel bị xóa |

### 4.4 Sửa đổi (Modify)

| File | Thay đổi |
|---|---|
| `src/gui/panels/iching.py` | Thêm toggle + WA section + subscriptions mới |
| `src/gui/app.py` | Bỏ SIG tab, inject `WeightedAgentsRunner` vào `IChingPanel` |
| Import statements toàn codebase | Update `manual_signal.*` → `iching.weighted_agents.*` |

---

## 5. `WeightedAgentsRunner` — Class mới

**File:** `src/iching/weighted_agents/runner.py`

```python
class WeightedAgentsRunner:
    """
    Lightweight runner: nhận home_team + away_team → chạy 3 agents song song
    → aggregate → publish events lên bus.
    Không có: iching_filter, sizing_advisor, live_scanner, time_checker.
    """

    def __init__(
        self,
        bus: AppEventBus,
        grok_client,
        gemini_client,
        serp_client,
        pytrends_adapter=None,
    ):
        self._bus = bus
        self._grok_source = GrokSignalSource(grok_client, weight=0.60) if grok_client else None
        self._gemini_source = GeminiSignalSource(gemini_client, weight=0.20) if gemini_client else None
        self._serp_source = SerpSignalSource(serp_client, gemini_client, pytrends_adapter, weight=0.20) if serp_client else None
        self._aggregator = WeightedAggregator()
        self._loop: asyncio.AbstractEventLoop | None = None

    def run_in_thread(self, home_team: str, away_team: str, league: str = "") -> None:
        """Entry point từ IChingPanel. Non-blocking."""
        thread = threading.Thread(
            target=self._run_sync,
            args=(home_team, away_team, league),
            daemon=True,
        )
        thread.start()

    def _run_sync(self, home_team: str, away_team: str, league: str) -> None:
        if self._loop is None or self._loop.is_closed():
            self._loop = asyncio.new_event_loop()
        self._loop.run_until_complete(self._run(home_team, away_team, league))

    async def _run(self, home_team: str, away_team: str, league: str) -> None:
        try:
            self._bus.publish("IQ_WA_STARTED", {})
            match = MatchInput(home_team=home_team, away_team=away_team, league=league)
            sources = await self._run_sources(match)
            prediction = self._aggregator.aggregate(sources)
            self._bus.publish("IQ_WA_PREDICTION", asdict(prediction))
        except Exception as exc:
            self._bus.publish("IQ_WA_ERROR", {"error": str(exc)})

    async def _run_sources(self, match: MatchInput) -> list[SourceResult]:
        active = [s for s in [self._grok_source, self._gemini_source, self._serp_source] if s]
        tasks = [self._run_source_safe(s, match) for s in active]
        return list(await asyncio.gather(*tasks))

    async def _run_source_safe(self, source, match: MatchInput) -> SourceResult:
        try:
            result = await source.predict(match)
        except Exception as exc:
            result = SourceResult(
                source=type(source).__name__,
                weight=source.weight,
                predicted_winner=None,
                confidence=0.0,
                error=str(exc),
            )
        self._bus.publish("IQ_WA_SOURCE_DONE", asdict(result))
        return result
```

**So sánh với `ManualSignalRunner` cũ:**

| | `ManualSignalRunner` | `WeightedAgentsRunner` |
|---|---|---|
| Dependencies | 10 | 4 |
| Pipeline steps | 6 | 2 |
| Events published | 8 | 4 |
| Lines of code (est.) | ~350 | ~120 |

---

## 6. `IChingPanel` — Thay đổi

### 6.1 Constructor mới

```python
def __init__(
    self,
    bus: AppEventBus,
    gemini_client,
    grok_client,
    market_lookup=None,
    wa_runner: WeightedAgentsRunner | None = None,  # ← mới
):
    ...
    self._wa_runner = wa_runner
    self._wa_enabled: bool = False
    self._is_wa_running: bool = False
```

### 6.2 Widget mới (DearPyGui tags)

| Tag | Widget | Vị trí |
|---|---|---|
| `"iq_wa_toggle"` | Checkbox "Weighted Agents" | Ngay dưới team checkboxes, trên nút An Quẻ |
| `"iq_wa_section"` | Group container (show=False khi toggle OFF) | Sau I-Ching section |
| `"iq_wa_card_grok"` | Source card Grok (60%) | Trong `iq_wa_section` |
| `"iq_wa_card_gemini"` | Source card Gemini (20%) | Trong `iq_wa_section` |
| `"iq_wa_card_serp"` | Source card SerpAPI (20%) | Trong `iq_wa_section` |
| `"iq_wa_result_box"` | Aggregated result box | Dưới 3 source cards |

### 6.3 Thay đổi trong `_on_an_que_clicked()`

```python
def _on_an_que_clicked(self, sender, app_data):
    # ... existing I-Ching logic KHÔNG THAY ĐỔI ...

    # Fork sang Weighted Agents nếu toggle ON
    if self._wa_enabled and self._wa_runner and not self._is_wa_running:
        self._is_wa_running = True
        dpg.configure_item("iq_wa_section", show=True)
        self._reset_wa_section()
        self._wa_runner.run_in_thread(
            home_team=self._home_team,
            away_team=self._away_team,
            league=getattr(self._current_market, "league", ""),
        )
```

### 6.4 Subscriptions mới

```python
# Thêm vào _bind_subscriptions()
self._bus.subscribe("IQ_WA_STARTED",     self._on_wa_started)
self._bus.subscribe("IQ_WA_SOURCE_DONE", self._on_wa_source_done)
self._bus.subscribe("IQ_WA_PREDICTION",  self._on_wa_prediction)
self._bus.subscribe("IQ_WA_ERROR",       self._on_wa_error)
```

### 6.5 Toggle callback

```python
def _on_wa_toggle(self, sender, app_data):
    self._wa_enabled = app_data  # True/False
    if not self._wa_enabled:
        dpg.configure_item("iq_wa_section", show=False)
```

---

## 7. Event Bus — Events mới

| Event | Payload | Publisher | Subscriber |
|---|---|---|---|
| `IQ_WA_STARTED` | `{}` | `WeightedAgentsRunner` | `IChingPanel` (show spinner) |
| `IQ_WA_SOURCE_DONE` | `SourceResult` (dict) | `WeightedAgentsRunner` | `IChingPanel` (update source card) |
| `IQ_WA_PREDICTION` | `WinnerPrediction` (dict) | `WeightedAgentsRunner` | `IChingPanel` (render result box) |
| `IQ_WA_ERROR` | `{"error": str}` | `WeightedAgentsRunner` | `IChingPanel` (show error in WA section) |

---

## 8. `app.py` — Thay đổi

```python
# TRƯỚC
PANELS = ["control", "tp", "iching", "manual_signal", "hedge", "pipeline", "paper"]
PANEL_LABELS = { ..., "manual_signal": "SIG", ... }

# SAU
PANELS = ["control", "tp", "iching", "hedge", "pipeline", "paper"]
# "SIG" bị remove khỏi PANEL_LABELS
```

**Instantiation trong `build()`:**

```python
# SAU — tạo WeightedAgentsRunner rồi inject vào IChingPanel
wa_runner = WeightedAgentsRunner(
    bus=bus,
    grok_client=grok_client,
    gemini_client=gemini_client,
    serp_client=serp_client,
    pytrends_adapter=pytrends_adapter,
)
iching_panel = IChingPanel(
    bus, gemini_client, grok_client, market_lookup,
    wa_runner=wa_runner,
)

# XÓA HOÀN TOÀN
# from src.gui.panels.manual_signal import ManualSignalPanel
# manual_signal_panel = ManualSignalPanel(...)
# PANEL_REGISTRY["manual_signal"] = manual_signal_panel
```

---

## 9. Edge Cases

| Case | Behavior |
|---|---|
| Toggle ON nhưng chưa fetch market | Nút "An Quẻ" vẫn disabled (guard hiện tại giữ nguyên) |
| `wa_runner=None` (clients chưa config) | Toggle hiển thị nhưng disabled, tooltip: "Cần cấu hình Grok/Gemini/Serp" |
| An Quẻ đang chạy + WA đang chạy → click lại | `_is_analyzing` và `_is_wa_running` lock cả hai |
| WA hoàn thành trước I-Ching | WA section render ngay, không đợi I-Ching |
| I-Ching hoàn thành trước WA | I-Ching section render ngay, không đợi WA |
| Một agent WA fail (e.g. Grok timeout) | Source card đó hiển thị error, các card khác vẫn OK, aggregation chạy với kết quả có được |
| Toàn bộ WA pipeline fail | Show error trong WA section, I-Ching không bị ảnh hưởng |

---

## 10. Decision Log

| # | Quyết định | Alternatives đã xem xét | Lý do chọn |
|---|---|---|---|
| 1 | Merge SIG vào IQUE (không tạo tab mới) | Tạo tab mới "COMBO" | Giảm tab, SIG/IQUE đã có cùng Polymarket link input |
| 2 | Chạy song song (Approach B) | A: WA thay hoàn toàn IQUE; C: WA thay RAG | User muốn thấy cả hai góc nhìn độc lập |
| 3 | Hiển thị side-by-side, user tự quyết (Option D) | A: AND logic; B: OR logic; C: weighted vote | Giữ human-in-the-loop, tránh false aggregation |
| 4 | Parse teams tự động từ Polymarket link (Option B) | Thêm input field thủ công | Link đã có sẵn, `PolymarketLinkResolver` đã được dùng bởi IQUE |
| 5 | Runtime toggle, không persist (Option A) | Persist trong config.py/.env; cả hai | YAGNI — chưa cần persist, có thể thêm sau |
| 6 | WA error → show lỗi trong section, I-Ching OK (Option A) | Toàn bộ fail; partial results | Graceful degradation — I-Ching không phụ thuộc WA |
| 7 | Tab SIG xóa hoàn toàn (Option A) | Giữ lại; ẩn đi | Clean cut, không để zombie code |
| 8 | Approach A (WeightedAgentsRunner mới trong src/iching/) | B: Tái dùng ManualSignalRunner; C: inline trong panel | Tách biệt concern, runner nhẹ (4 deps vs 10), testable |
| 9 | Move src/manual_signal/ core → src/iching/weighted_agents/ | Giữ ở manual_signal/; tạo package riêng | Package phải sống trong domain owner của nó (iching) |

---

## 11. Implementation Order (Handoff)

Khi implement, thực hiện theo thứ tự sau để tránh broken imports:

```
Step 1: Tạo src/iching/weighted_agents/ package
        - Copy aggregator.py, models.py, sources.py, polymarket_link.py, market_lookup.py
        - Tạo runner.py (WeightedAgentsRunner)
        - Tạo __init__.py

Step 2: Update imports trong iching.py
        - polymarket_link import → iching.weighted_agents.polymarket_link

Step 3: Sửa IChingPanel
        - Thêm wa_runner parameter
        - Thêm toggle widget
        - Thêm iq_wa_section và source cards
        - Thêm subscriptions + callbacks

Step 4: Sửa app.py
        - Instantiate WeightedAgentsRunner
        - Inject vào IChingPanel
        - Remove SIG từ PANELS + PANEL_LABELS + PANEL_REGISTRY

Step 5: Xóa src/manual_signal/ và src/gui/panels/manual_signal.py

Step 6: Scan toàn bộ codebase cho import manual_signal.*
        - Update về iching.weighted_agents.*

Step 7: Smoke test: chạy app, verify IQUE tab hoạt động cả 2 mode
```
