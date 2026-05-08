# Manual Signal Design
>
> Thiết kế chế độ **Manual Signal** — tab GUI mới cho phép người dùng nhập tên trận đấu và nhận đề xuất đặt cược toàn diện từ AI.

> **Revision:** 2026-04-05 — Fixed: DearPyGUI (không phải tkinter), app.py integration đầy đủ, IChingFilter asyncio.Future pattern, GrokClient model resolution, client extraction strategy, MartingaleEventType correction.

---

## 1. Tổng quan (Understanding Summary)

| Mục | Nội dung |
|---|---|
| **Cái gì** | Tab GUI mới `Manual Signal` — nhập "Team A vs Team B / League" → nhận đề xuất đặt cược toàn diện |
| **Tại sao** | Cho phép người dùng ra quyết định thủ công với sự hỗ trợ AI, song song với Live Trade tự động |
| **Cho ai** | Người dùng chạy app trực tiếp (1 operator duy nhất) |
| **Không làm** | Không tự đặt lệnh lên Polymarket — chỉ tư vấn, người dùng vào tiền thủ công |
| **Pipeline** | Grok (60%) + Gemini Search (20%) + SerpAPI (20%) — chạy song song, weighted vote |
| **I-Ching** | Dùng `IChingFilter` hiện có (không thay đổi logic) |
| **Sizing** | Gemini API gợi ý, đọc balance từ DynamoDB/CLOB (qua `DynamoReader`) |
| **Martingale** | Gemini tự chọn chiến lược dựa trên `MartingaleSession.step` từ DynamoDB |
| **GUI Framework** | **DearPyGUI** — như toàn bộ codebase hiện tại (`dearpygui.dearpygui as dpg`) |

---

## 2. Kiến trúc tổng thể

```
GUI Tab: ManualSignalPanel (DearPyGUI)
│
│  [Input: "Zhejiang Zhiye FC vs Chongqing Tonglianglong / CSL"]
│  [Button: "Phan tich"]
│
▼
ManualSignalRunner (async, background daemon thread + asyncio.run())
│
├─── Stage 1: Weighted Research Pipeline (song song)
│    ├── GrokSignalSource      (weight=0.60) → winner label + reasoning
│    ├── GeminiSignalSource    (weight=0.20) → winner label + reasoning
│    └── SerpSignalSource      (weight=0.20) → winner label + reasoning
│    └── WeightedAggregator → WinnerPrediction {team, score%, sources_detail}
│
├─── Stage 2: I-Ching Confirmation
│    └── _run_iching(match.slug)
│        → gọi IChingFilter.check_candidate() → bool
│        → capture ICHING_RESULT payload qua asyncio.Future + bus callback
│        → verdict: YES | NO + final_interpretation
│
├─── Stage 3: Balance & Position Sizing
│    ├── DynamoReader.get_account_balance_allowance() → balance USDC
│    ├── MartingaleRepository.get_active_session() → session
│    │   └── consecutive_losses = session.step (bước hiện tại = số lần thua liên tiếp)
│    └── GeminiSizingAdvisor.advise(...) → ManualSizingAdvice
│
└─── Publish events → AppEventBus → ManualSignalPanel renders (qua bus.drain() trong main loop)
```

---

## 3. Các phương án thiết kế

### Phương án A ✅ (Đề xuất) — Parallel Pipeline + Dedicated Service Layer

**Mô tả:** Tạo module mới `src/manual_signal/` độc lập, chứa toàn bộ logic. GUI tab chỉ gọi `ManualSignalRunner.run()` và lắng nghe events.

**Ưu điểm:**

- Tách biệt hoàn toàn với live/paper trading — không ảnh hưởng code hiện có
- Dễ test độc lập
- Dễ thêm chiến lược/nguồn mới về sau

**Nhược điểm:**

- Tạo thêm module mới (~6 file)

---

### Phương án B — Tái dụng EnrichmentService

**Nhược điểm:**

- `DataGatherer` hiện dùng **fallback chain**, không phải parallel — phải refactor
- `EnrichedSignalEvent` gắn chặt với `market_id` schema của Polymarket

**→ Chọn Phương án A**

---

## 4. Chi tiết thiết kế — Phương án A

### 4.1 Cấu trúc file mới

```
src/
└── manual_signal/
    ├── __init__.py
    ├── models.py           # Data classes: MatchInput, SourceResult, WinnerPrediction,
    │                       #   ManualSizingAdvice, ManualSignalReport
    ├── sources.py          # GrokSignalSource, GeminiSignalSource, SerpSignalSource
    ├── aggregator.py       # WeightedAggregator → WinnerPrediction
    ├── sizing_advisor.py   # GeminiSizingAdvisor → ManualSizingAdvice
    └── runner.py           # ManualSignalRunner (orchestrator)

src/gui/panels/
└── manual_signal.py        # ManualSignalPanel (DearPyGUI tab mới)

# Files cần MODIFY:
src/gui/app.py              # Thêm "manual_signal" vào PANELS và PANEL_LABELS
src/gui/__main__.py         # Extract shared clients, wire runner + panel
```

---

### 4.2 Data Models (`src/manual_signal/models.py`)

```python
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime

@dataclass
class MatchInput:
    raw: str                    # "Zhejiang Zhiye FC vs Chongqing Tonglianglong / CSL"
    home_team: str              # "Zhejiang Zhiye FC"
    away_team: str              # "Chongqing Tonglianglong"
    league: str                 # "CSL"
    slug: str                   # "zhejiang-zhiye-fc-vs-chongqing-tonglianglong-csl"

@dataclass
class SourceResult:
    source: str                 # "grok" | "gemini" | "serp"
    weight: float               # 0.60 | 0.20 | 0.20
    predicted_winner: str | None  # tên đội | "Draw" | None (error)
    reasoning: str
    confidence: float           # 0.0–1.0
    error: str | None

@dataclass
class WinnerPrediction:
    recommended_team: str
    weighted_score: float       # 0.0–1.0
    sources: list[SourceResult]
    sources_agreement: str      # "unanimous" | "majority" | "split" | "no_data"

@dataclass
class ManualSizingAdvice:
    balance_usdc: float
    base_stake: float
    martingale_strategy: str    # tên chiến lược Gemini chọn
    martingale_stake: float
    martingale_step: int        # = session.step hiện tại
    strategy_rationale: str
    risk_warning: str | None

@dataclass
class ManualSignalReport:
    match_input: MatchInput
    winner_prediction: WinnerPrediction
    iching_verdict: str          # "YES" | "NO"
    iching_interpretation: str
    sizing_advice: ManualSizingAdvice
    generated_at: datetime
    errors: list[str] = field(default_factory=list)
```

---

### 4.3 Research Sources (`src/manual_signal/sources.py`)

#### 4.3.1 Prompt chung cho cả 3 nguồn

```
Phan tich tran dau bong da sau va du doan ket qua:

Tran: {home_team} vs {away_team}
Giai: {league}

Dua tren thong tin tim kiem/phan tich cua ban, hay tra loi:
1. DOI NAO CO KHA NANG THANG? (chi ghi: "{home_team}", "{away_team}", hoac "Draw")
2. LY DO: (2-3 cau tom tat)
3. DO TIN CAY: (so tu 0.0 den 1.0)

Format bat buoc:
WINNER: [ten doi hoac Draw]
CONFIDENCE: [so]
REASONING: [ly do]
```

#### 4.3.2 GrokSignalSource (weight=0.60)

- Dùng `GrokClient.chat_complete_with_tools(model, messages, tools)`
- **Quan trọng:** Phải resolve model trước: `model = await grok_client.get_latest_model()`
- `tools=[{"type": "web_search"}, {"type": "x_search"}]`
- Query: `"{home_team} vs {away_team} {league} prediction analysis"`
- Timeout: 60s (mặc định trong `chat_complete_with_tools` đã dùng `search_timeout = max(self.timeout, 60.0)`)
- Parse response → extract `WINNER:`, `CONFIDENCE:`, `REASONING:` labels

```python
class GrokSignalSource:
    def __init__(self, grok_client: GrokClient, weight: float = 0.60) -> None:
        self._client = grok_client
        self._weight = weight

    async def predict(self, match: MatchInput) -> SourceResult:
        prompt = _build_analysis_prompt(match)
        try:
            model = await self._client.get_latest_model()
            raw = await self._client.chat_complete_with_tools(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                tools=[{"type": "web_search"}, {"type": "x_search"}],
            )
            return _parse_source_result("grok", self._weight, raw, match)
        except Exception as exc:
            return SourceResult(
                source="grok", weight=self._weight,
                predicted_winner=None, reasoning="", confidence=0.0,
                error=f"{type(exc).__name__}: {exc}",
            )
```

#### 4.3.3 GeminiSignalSource (weight=0.20)

- Dùng `GeminiTextClient.complete_with_search(prompt)` — đã tồn tại tại `gemini_text_client.py:52`
- Timeout: 30s

```python
class GeminiSignalSource:
    def __init__(self, gemini_client: GeminiTextClient, weight: float = 0.20) -> None:
        self._client = gemini_client
        self._weight = weight

    async def predict(self, match: MatchInput) -> SourceResult:
        prompt = _build_analysis_prompt(match)
        try:
            raw = await asyncio.wait_for(
                self._client.complete_with_search(prompt), timeout=30.0
            )
            return _parse_source_result("gemini", self._weight, raw, match)
        except Exception as exc:
            return SourceResult(
                source="gemini", weight=self._weight,
                predicted_winner=None, reasoning="", confidence=0.0,
                error=f"{type(exc).__name__}: {exc}",
            )
```

#### 4.3.4 SerpSignalSource (weight=0.20)

- Gọi `SerpApiClient.search_news(query)` → `list[SerpResult]`
- Tổng hợp snippets qua `GeminiTextClient.complete(synthesis_prompt)`
- Timeout: 20s (serp) + 15s (gemini synthesis)

```python
class SerpSignalSource:
    def __init__(
        self,
        serp_client: SerpApiClient,
        gemini_client: GeminiTextClient,
        weight: float = 0.20,
    ) -> None:
        self._serp = serp_client
        self._gemini = gemini_client
        self._weight = weight

    async def predict(self, match: MatchInput) -> SourceResult:
        query = f"{match.home_team} vs {match.away_team} {match.league} prediction"
        try:
            results = await asyncio.wait_for(
                self._serp.search_news(query), timeout=20.0
            )
            snippets = "\n".join(
                f"- {r.title}: {r.snippet}" for r in results[:5]
            )
            synthesis_prompt = (
                f"Dua tren cac tin tuc sau ve tran dau "
                f"{match.home_team} vs {match.away_team} ({match.league}):\n\n"
                f"{snippets}\n\n"
                + _build_analysis_prompt(match)
            )
            raw = await asyncio.wait_for(
                self._gemini.complete(synthesis_prompt), timeout=15.0
            )
            return _parse_source_result("serp", self._weight, raw, match)
        except Exception as exc:
            return SourceResult(
                source="serp", weight=self._weight,
                predicted_winner=None, reasoning="", confidence=0.0,
                error=f"{type(exc).__name__}: {exc}",
            )
```

---

### 4.4 Weighted Aggregator (`src/manual_signal/aggregator.py`)

```
Logic:
1. Gom tất cả SourceResult không bị lỗi (error is None)
2. Với mỗi predicted_winner, cộng weight của các nguồn dự đoán đội đó
3. Normalize về tổng weight của các nguồn thành công
4. Đội có weighted_score cao nhất → recommended_team
5. Nếu tất cả thất bại → WinnerPrediction với sources_agreement="no_data"

Ví dụ:
  Grok (0.60) → Đội A
  Gemini (0.20) → Đội B
  SerpAPI (0.20) → Đội A

  Tổng weight thành công = 1.0
  Đội A score = (0.60 + 0.20) / 1.0 = 0.80 → Winner
  Đội B score = 0.20 / 1.0 = 0.20
  sources_agreement = "majority"

sources_agreement logic:
  "unanimous"  → tất cả nguồn thành công đồng thuận 1 đội
  "majority"   → weighted_score >= 0.60
  "split"      → weighted_score < 0.60 (không có đa số rõ ràng)
  "no_data"    → tất cả nguồn đều lỗi
```

---

### 4.5 I-Ching Stage

**Vấn đề kiến trúc:** `IChingFilter.check_candidate()` trả về `bool` — chỉ có `verdict`. `final_interpretation` chỉ nằm trong payload của event `ICHING_RESULT` publish lên bus. Bus có `drain()` chỉ gọi từ main thread (GUI loop), còn runner chạy trên background thread.

**Giải pháp:** Dùng `asyncio.Future` + `loop.call_soon_threadsafe()` để bridge bus callback về asyncio loop của background thread:

```python
async def _run_iching(self, slug: str) -> tuple[str, str]:
    """
    Gọi IChingFilter và capture interpretation qua asyncio.Future.

    Flow:
    1. Subscribe callback lên bus TRƯỚC khi gọi check_candidate()
    2. check_candidate() chạy LLM, publish ICHING_RESULT vào bus queue
    3. check_candidate() return bool
    4. Main thread gọi bus.drain() (mỗi frame DearPyGUI ~16ms)
       → drain() gọi callback của chúng ta
       → callback gọi loop.call_soon_threadsafe(fut.set_result, ...)
    5. asyncio.wait_for(fut) unblocks với (verdict, interpretation)
    """
    loop = asyncio.get_running_loop()
    fut: asyncio.Future[tuple[str, str]] = loop.create_future()

    def _capture(payload: dict) -> None:
        if not isinstance(payload, dict):
            return
        if payload.get("market_id") != slug:
            return
        if fut.done():
            return
        verdict = str(payload.get("verdict", "NO"))
        interp = str(payload.get("final_interpretation", ""))
        loop.call_soon_threadsafe(fut.set_result, (verdict, interp))

    self._bus.subscribe("ICHING_RESULT", _capture)
    try:
        await self._iching_filter.check_candidate(slug)
        # Sau khi check_candidate() return, ICHING_RESULT đã được put vào bus queue.
        # Main thread sẽ drain() trong vòng 1–2 frames (~32ms).
        # Wait tối đa 10s (IChingFilter đã xong rồi, chỉ đợi drain thôi).
        verdict_str, interpretation = await asyncio.wait_for(fut, timeout=10.0)
        return verdict_str, interpretation
    except asyncio.TimeoutError:
        return "NO", "I-Ching: timeout waiting for bus drain"
    except Exception as exc:
        return "NO", f"I-Ching error: {exc}"
    finally:
        # Cleanup: bỏ subscriber tạm thời
        try:
            self._bus._subscribers["ICHING_RESULT"].remove(_capture)
        except (ValueError, KeyError):
            pass
```

**Lưu ý:** Nếu `iching_filter is None` (MOCK_MODE hoặc không có Gemini API key), runner skip stage này và trả `("NO", "I-Ching not available")`.

---

### 4.6 Balance & Martingale Context

**Hai giá trị khác nhau cần tách biệt:**

| Giá trị | Nguồn | Ý nghĩa |
|---|---|---|
| `martingale_step` | `session.step` | Số lần stake đã **leo thang** — phản ánh mức độ escalation thực tế của chiến lược |
| `consecutive_losses` | đếm events | Số lần thua **thực sự** liên tiếp — bao gồm cả `STEP_HELD` (thua nhưng stake giữ nguyên) |

Hai giá trị này có thể khác nhau: với chiến lược DALEMBERT hoặc OSCARS_GRIND, một số lần thua không tăng step → `consecutive_losses > martingale_step`.

```python
from src.db.models import MartingaleEventType

# Đọc balance từ DynamoReader (gọi CLOB API + on-chain RPC)
balance_data = dynamo_reader.get_account_balance_allowance()
balance = float(balance_data["account_balance"]) if balance_data else 0.0

# Đọc martingale session
active_session = martingale_repo.get_active_session()

# martingale_step = mức leo thang stake (session.step)
martingale_step = active_session.step if active_session else 0

# consecutive_losses = số lần thua THỰC SỰ liên tiếp
# Đếm ngược events: STEP_ADVANCED + STEP_HELD đều là "thua"
# Dừng khi gặp SESSION_RESET (thắng) hoặc SESSION_STARTED
_LOSS_EVENT_TYPES = frozenset({
    MartingaleEventType.STEP_ADVANCED,  # thua + step tăng
    MartingaleEventType.STEP_HELD,      # thua + step giữ nguyên (một số chiến lược)
})
consecutive_losses = 0
if active_session:
    events = martingale_repo.get_events(active_session.session_id)
    for ev in reversed(events):
        if ev.event_type in _LOSS_EVENT_TYPES:
            consecutive_losses += 1
        else:
            # SESSION_RESET (thắng), SESSION_STARTED, CAP_HIT, SESSION_ABANDONED
            break
```

---

### 4.7 Gemini Sizing Advisor (`src/manual_signal/sizing_advisor.py`)

**Prompt gửi Gemini:**

```
Ban la chuyen gia quan ly von cuoc the thao. Hay dua ra loi khuyen dat cuoc.

THONG TIN:
- So du tai khoan hien tai: {balance:.2f} USDC
- Tin hieu AI du doan {recommended_team} voi do tin cay {weighted_score:.0%}
- Do dong thuan nguon: {sources_agreement}
- I-Ching phan quyet: {iching_verdict} ({iching_interpretation_summary})
- Buoc Martingale hien tai (so lan stake da leo thang): {martingale_step}
- So lan thua lien tiep thuc su (ke ca STEP_HELD): {consecutive_losses}

CAC CHIEN LUOC MARTINGALE KHA DUNG:
CLASSIC, FIBONACCI, ANTI, DALEMBERT, LABOUCHERE, PAROLI, OSCARS_GRIND

YEU CAU:
1. GOI Y SO TIEN CO BAN cho keo nay (an toan, khong qua 5% bankroll tru khi I-Ching YES va dong thuan cao)
2. CHIEN LUOC MARTINGALE PHU HOP NHAT cho tinh huong nay va ly do
3. SO TIEN MARTINGALE (de cover cac lenh lo truoc neu co)
4. CANH BAO RUI RO neu can

Format bat buoc:
BASE_STAKE: [so USDC]
MARTINGALE_STRATEGY: [ten chien luoc]
MARTINGALE_STAKE: [so USDC]
STRATEGY_RATIONALE: [ly do 2-3 cau]
RISK_WARNING: [canh bao hoac "NONE"]
```

**Parser:** Extract theo prefix (`BASE_STAKE:`, `MARTINGALE_STRATEGY:`, v.v.) dùng regex đơn giản.

---

### 4.8 Runner Orchestration (`src/manual_signal/runner.py`)

```python
import asyncio
import threading
from contextlib import suppress
from datetime import datetime, timezone

from src.db.models import MartingaleEventType  # noqa: F401 (để import sẵn cho tham chiếu)
from src.events.schemas import utc_now
from src.manual_signal.models import (
    MatchInput, ManualSignalReport, SourceResult, WinnerPrediction,
)
from src.manual_signal.sources import GrokSignalSource, GeminiSignalSource, SerpSignalSource
from src.manual_signal.aggregator import WeightedAggregator
from src.manual_signal.sizing_advisor import GeminiSizingAdvisor


class ManualSignalRunner:
    def __init__(
        self,
        *,
        bus,                   # AppEventBus
        grok_client,           # GrokClient
        gemini_client,         # GeminiTextClient
        serp_client,           # SerpApiClient
        iching_filter,         # IChingFilter | None
        dynamo_reader,         # DynamoReader
        martingale_repo,       # MartingaleRepository
    ) -> None:
        self._bus = bus
        self._grok_source = GrokSignalSource(grok_client)
        self._gemini_source = GeminiSignalSource(gemini_client)
        self._serp_source = SerpSignalSource(serp_client, gemini_client)
        self._aggregator = WeightedAggregator()
        self._sizing_advisor = GeminiSizingAdvisor(gemini_client)
        self._iching_filter = iching_filter
        self._dynamo_reader = dynamo_reader
        self._martingale_repo = martingale_repo
        self._running = False

    def run_in_thread(self, raw_input: str) -> None:
        """Gọi từ GUI thread — chạy pipeline trong daemon thread riêng."""
        if self._running:
            return
        self._running = True
        self._bus.publish("MANUAL_SIGNAL_STARTED", {"match_raw": raw_input})
        t = threading.Thread(
            target=self._thread_entry,
            args=(raw_input,),
            daemon=True,
            name="manual-signal-runner",
        )
        t.start()

    def _thread_entry(self, raw_input: str) -> None:
        try:
            asyncio.run(self._run(raw_input))
        except Exception as exc:
            self._bus.publish("MANUAL_SIGNAL_ERROR", {"error": str(exc), "stage": "runner"})
        finally:
            self._running = False

    async def _run(self, raw_input: str) -> None:
        # Parse input
        match = self._parse_match_input(raw_input)

        # Stage 1: Research pipeline (parallel)
        results = await asyncio.gather(
            self._grok_source.predict(match),
            self._gemini_source.predict(match),
            self._serp_source.predict(match),
            return_exceptions=True,
        )
        source_results: list[SourceResult] = [
            r if isinstance(r, SourceResult) else _error_result(r)
            for r in results
        ]
        for sr in source_results:
            self._bus.publish("MANUAL_SIGNAL_SOURCE_DONE", {
                "source": sr.source,
                "winner": sr.predicted_winner,
                "confidence": sr.confidence,
                "error": sr.error,
            })
        prediction = self._aggregator.aggregate(source_results)
        self._bus.publish("MANUAL_SIGNAL_PREDICTION", {
            "recommended_team": prediction.recommended_team,
            "weighted_score": prediction.weighted_score,
            "sources_agreement": prediction.sources_agreement,
        })

        if prediction.sources_agreement == "no_data":
            self._bus.publish("MANUAL_SIGNAL_ERROR", {
                "error": "Tất cả nguồn thất bại", "stage": "prediction"
            })
            return

        # Stage 2: I-Ching
        if self._iching_filter is not None:
            verdict, interpretation = await self._run_iching(match.slug)
        else:
            verdict, interpretation = "NO", "I-Ching not available (MOCK_MODE or no API key)"
        self._bus.publish("MANUAL_SIGNAL_ICHING", {
            "verdict": verdict,
            "interpretation": interpretation,
        })

        # Stage 3: Balance + Martingale
        balance = self._get_balance()
        active_session = self._martingale_repo.get_active_session()
        martingale_step = active_session.step if active_session else 0
        consecutive_losses = self._count_consecutive_losses(active_session)

        sizing = await self._sizing_advisor.advise(
            balance=balance,
            prediction=prediction,
            iching_verdict=verdict,
            iching_interpretation=interpretation,
            martingale_step=martingale_step,
            consecutive_losses=consecutive_losses,
        )
        self._bus.publish("MANUAL_SIGNAL_SIZING", {
            "balance_usdc": sizing.balance_usdc,
            "base_stake": sizing.base_stake,
            "martingale_strategy": sizing.martingale_strategy,
            "martingale_stake": sizing.martingale_stake,
            "martingale_step": sizing.martingale_step,
            "strategy_rationale": sizing.strategy_rationale,
            "risk_warning": sizing.risk_warning,
        })

        report = ManualSignalReport(
            match_input=match,
            winner_prediction=prediction,
            iching_verdict=verdict,
            iching_interpretation=interpretation,
            sizing_advice=sizing,
            generated_at=utc_now(),
            errors=[r.error for r in source_results if r.error],
        )
        self._bus.publish("MANUAL_SIGNAL_COMPLETE", {
            "match_raw": match.raw,
            "recommended_team": prediction.recommended_team,
            "weighted_score": prediction.weighted_score,
            "iching_verdict": verdict,
            "base_stake": sizing.base_stake,
            "martingale_stake": sizing.martingale_stake,
            "errors": report.errors,
        })

    async def _run_iching(self, slug: str) -> tuple[str, str]:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[tuple[str, str]] = loop.create_future()

        def _capture(payload: dict) -> None:
            if not isinstance(payload, dict):
                return
            if payload.get("market_id") != slug:
                return
            if fut.done():
                return
            loop.call_soon_threadsafe(
                fut.set_result,
                (str(payload.get("verdict", "NO")),
                 str(payload.get("final_interpretation", ""))),
            )

        self._bus.subscribe("ICHING_RESULT", _capture)
        try:
            await self._iching_filter.check_candidate(slug)
            return await asyncio.wait_for(fut, timeout=10.0)
        except asyncio.TimeoutError:
            return "NO", "I-Ching: timeout waiting for bus drain"
        except Exception as exc:
            return "NO", f"I-Ching error: {exc}"
        finally:
            with suppress(ValueError, KeyError):
                self._bus._subscribers["ICHING_RESULT"].remove(_capture)

    def _get_balance(self) -> float:
        try:
            data = self._dynamo_reader.get_account_balance_allowance()
            if data and isinstance(data.get("account_balance"), (int, float)):
                return float(data["account_balance"])
        except Exception:
            pass
        return 0.0

    def _count_consecutive_losses(self, session) -> int:
        """
        Đếm số lần thua THỰC SỰ liên tiếp từ event history.

        Khác với session.step (chỉ đếm lần stake leo thang),
        consecutive_losses đếm cả STEP_HELD — tức là những lần
        thua nhưng chiến lược quyết định giữ nguyên stake.

        Ví dụ (DALEMBERT):
          STEP_ADVANCED → loss #1, step=1
          STEP_HELD     → loss #2, step=1 (giữ nguyên)
          STEP_ADVANCED → loss #3, step=2
          → martingale_step=2, consecutive_losses=3
        """
        from src.db.models import MartingaleEventType
        _LOSS_TYPES = frozenset({
            MartingaleEventType.STEP_ADVANCED,
            MartingaleEventType.STEP_HELD,
        })
        if session is None:
            return 0
        try:
            events = self._martingale_repo.get_events(session.session_id)
        except Exception:
            return session.step  # fallback về step nếu không đọc được events
        count = 0
        for ev in reversed(events):
            if ev.event_type in _LOSS_TYPES:
                count += 1
            else:
                break
        return count

    @staticmethod
    def _parse_match_input(raw: str) -> MatchInput:
        """
        Parse "Team A vs Team B / League" → MatchInput.
        Hỗ trợ cả " / " và "/" làm delimiter.
        Raise ValueError nếu thiếu "vs" hoặc league.
        """
        import re
        lower = raw.strip()
        vs_match = re.split(r"\s+vs\s+", lower, maxsplit=1, flags=re.IGNORECASE)
        if len(vs_match) != 2:
            raise ValueError(
                f"Input phải có dạng 'Team A vs Team B / League', nhận: {raw!r}"
            )
        home = vs_match[0].strip()
        remainder = vs_match[1].strip()

        league_match = re.split(r"\s*/\s*", remainder, maxsplit=1)
        if len(league_match) != 2:
            raise ValueError(
                f"Input phải có league sau '/', ví dụ: 'Team A vs Team B / CSL', nhận: {raw!r}"
            )
        away = league_match[0].strip()
        league = league_match[1].strip()

        slug = re.sub(r"[^a-z0-9]+", "-", f"{home}-vs-{away}-{league}".lower()).strip("-")
        return MatchInput(raw=raw, home_team=home, away_team=away, league=league, slug=slug)


def _error_result(exc: BaseException) -> SourceResult:
    return SourceResult(
        source="unknown", weight=0.0, predicted_winner=None,
        reasoning="", confidence=0.0,
        error=f"{type(exc).__name__}: {exc}",
    )
```

**Parse MatchInput ví dụ:**

```
"Zhejiang Zhiye FC vs Chongqing Tonglianglong / CSL"
 → home = "Zhejiang Zhiye FC"
 → away = "Chongqing Tonglianglong"
 → league = "CSL"
 → slug = "zhejiang-zhiye-fc-vs-chongqing-tonglianglong-csl"
```

---

### 4.9 GUI Panel (`src/gui/panels/manual_signal.py`)

**Framework: DearPyGUI** — như tất cả panel khác (`dearpygui.dearpygui as dpg`). Panel kế thừa `BasePanel` từ `src/gui/panels/base.py`.

**Layout (DearPyGUI):**

```python
from __future__ import annotations
from typing import Any
import dearpygui.dearpygui as dpg
from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel

_SOURCES = [
    ("grok",   "Grok (60%)",    0.60),
    ("gemini", "Gemini (20%)",  0.20),
    ("serp",   "SerpAPI (20%)", 0.20),
]

class ManualSignalPanel(BasePanel):
    def __init__(self, bus: AppEventBus, runner) -> None:  # runner: ManualSignalRunner
        super().__init__(bus, tag="panel_manual_signal")
        self._runner = runner

    def build(self, visible: bool = True) -> None:
        with dpg.child_window(tag=self._tag, show=visible, border=False):
            dpg.add_text("MANUAL SIGNAL", color=(76, 201, 240))
            dpg.add_separator()

            # ── Input row ─────────────────────────────────────────────────
            with dpg.group(horizontal=True):
                dpg.add_input_text(
                    tag="ms_match_input",
                    hint="Zhejiang Zhiye FC vs Chongqing Tonglianglong / CSL",
                    width=580,
                )
                dpg.add_button(
                    label="Phan tich",
                    tag="ms_analyze_btn",
                    callback=self._on_analyze,
                    width=120,
                )
            dpg.add_text(
                "Vi du: 'Team A vs Team B / League'",
                color=(120, 120, 120),
            )
            dpg.add_text("", tag="ms_status_text", color=(255, 214, 10))
            dpg.add_separator()

            # ── 3-column layout ───────────────────────────────────────────
            with dpg.group(horizontal=True):

                # Cột 1: Nguồn tín hiệu
                with dpg.child_window(width=330, height=380, border=True, tag="ms_col_sources"):
                    dpg.add_text("NGUON TIN HIEU", color=(76, 201, 240))
                    dpg.add_separator()
                    for src, label, _ in _SOURCES:
                        dpg.add_text(label, color=(255, 159, 67))
                        dpg.add_text("  Winner: --",    tag=f"ms_{src}_winner")
                        dpg.add_text("  Do tin: --",    tag=f"ms_{src}_conf")
                        dpg.add_text("  Trang thai: --",tag=f"ms_{src}_status")
                        dpg.add_separator()

                # Cột 2: I-Ching
                with dpg.child_window(width=270, height=380, border=True, tag="ms_col_iching"):
                    dpg.add_text("I-CHING", color=(76, 201, 240))
                    dpg.add_separator()
                    dpg.add_text("Phan quyet: --", tag="ms_iching_verdict")
                    dpg.add_separator()
                    dpg.add_text("", tag="ms_iching_interp", wrap=255)

                # Cột 3: Gợi ý vốn
                with dpg.child_window(width=270, height=380, border=True, tag="ms_col_sizing"):
                    dpg.add_text("GOI Y VON", color=(76, 201, 240))
                    dpg.add_separator()
                    dpg.add_text("So du: --",         tag="ms_balance")
                    dpg.add_text("Vao co ban: --",    tag="ms_base_stake")
                    dpg.add_separator()
                    dpg.add_text("Martingale:", color=(255, 159, 67))
                    dpg.add_text("Chien luoc: --",    tag="ms_mg_strategy")
                    dpg.add_text("Buoc: --",          tag="ms_mg_step")
                    dpg.add_text("So tien: --",       tag="ms_mg_stake")
                    dpg.add_separator()
                    dpg.add_text("", tag="ms_risk_warning", color=(247, 37, 133), wrap=255)

            # ── Kết luận ─────────────────────────────────────────────────
            dpg.add_separator()
            dpg.add_text("KET LUAN: --", tag="ms_conclusion", color=(123, 237, 159))

        # Subscribe events
        self._bus.subscribe("MANUAL_SIGNAL_STARTED",    self._on_started)
        self._bus.subscribe("MANUAL_SIGNAL_SOURCE_DONE",self._on_source_done)
        self._bus.subscribe("MANUAL_SIGNAL_PREDICTION", self._on_prediction)
        self._bus.subscribe("MANUAL_SIGNAL_ICHING",     self._on_iching)
        self._bus.subscribe("MANUAL_SIGNAL_SIZING",     self._on_sizing)
        self._bus.subscribe("MANUAL_SIGNAL_COMPLETE",   self._on_complete)
        self._bus.subscribe("MANUAL_SIGNAL_ERROR",      self._on_error)

    # ── Event handlers (gọi từ main thread qua bus.drain()) ──────────────

    def _on_analyze(self, _sender: Any, _app_data: Any) -> None:
        raw = dpg.get_value("ms_match_input")
        if not raw or not raw.strip():
            self._set_text_value("ms_status_text", "Vui long nhap ten tran dau")
            return
        self._reset_display()
        self._runner.run_in_thread(raw.strip())

    def _on_started(self, payload: dict) -> None:
        self._set_text_value("ms_status_text", "Dang phan tich...")
        dpg.configure_item("ms_analyze_btn", enabled=False)

    def _on_source_done(self, payload: dict) -> None:
        src = payload.get("source", "")
        winner = payload.get("winner") or "--"
        conf   = payload.get("confidence")
        err    = payload.get("error")
        if src in ("grok", "gemini", "serp"):
            self._set_text_value(f"ms_{src}_winner", f"  Winner: {winner}")
            conf_str = f"{conf:.0%}" if isinstance(conf, float) else "--"
            self._set_text_value(f"ms_{src}_conf", f"  Do tin: {conf_str}")
            status_str = f"  LOI: {err[:40]}" if err else "  OK"
            self._set_text_value(f"ms_{src}_status", status_str)

    def _on_prediction(self, payload: dict) -> None:
        team  = payload.get("recommended_team", "--")
        score = payload.get("weighted_score", 0.0)
        agree = payload.get("sources_agreement", "--")
        self._set_text_value(
            "ms_conclusion",
            f"Du doan: {team} ({score:.0%}) | {agree}",
        )

    def _on_iching(self, payload: dict) -> None:
        verdict = payload.get("verdict", "--")
        interp  = payload.get("interpretation", "")
        color   = (123, 237, 159) if verdict == "YES" else (247, 37, 133)
        self._set_text_value("ms_iching_verdict", f"Phan quyet: {verdict}")
        self._set_text_color("ms_iching_verdict", color)
        self._set_text_value("ms_iching_interp", interp[:500])

    def _on_sizing(self, payload: dict) -> None:
        bal    = payload.get("balance_usdc", 0.0)
        base   = payload.get("base_stake", 0.0)
        strat  = payload.get("martingale_strategy", "--")
        step   = payload.get("martingale_step", 0)
        mg     = payload.get("martingale_stake", 0.0)
        warn   = payload.get("risk_warning") or ""
        self._set_text_value("ms_balance",    f"So du: {bal:.2f} USDC")
        self._set_text_value("ms_base_stake", f"Vao co ban: {base:.2f} USDC")
        self._set_text_value("ms_mg_strategy",f"Chien luoc: {strat}")
        self._set_text_value("ms_mg_step",    f"Buoc: {step}")
        self._set_text_value("ms_mg_stake",   f"So tien: {mg:.2f} USDC")
        self._set_text_value("ms_risk_warning", warn if warn.upper() != "NONE" else "")

    def _on_complete(self, payload: dict) -> None:
        team  = payload.get("recommended_team", "--")
        score = payload.get("weighted_score", 0.0)
        verdict = payload.get("iching_verdict", "--")
        base  = payload.get("base_stake", 0.0)
        mg    = payload.get("martingale_stake", 0.0)
        self._set_text_value(
            "ms_conclusion",
            f"KET LUAN: {team} ({score:.0%}) | I-Ching: {verdict} | "
            f"Vao: {base:.2f} USDC | Martingale: {mg:.2f} USDC",
        )
        self._set_text_value("ms_status_text", "Phan tich hoan tat")
        dpg.configure_item("ms_analyze_btn", enabled=True)

    def _on_error(self, payload: dict) -> None:
        err   = payload.get("error", "Unknown error")
        stage = payload.get("stage", "?")
        self._set_text_value("ms_status_text", f"LOI [{stage}]: {err[:80]}")
        dpg.configure_item("ms_analyze_btn", enabled=True)

    def _reset_display(self) -> None:
        """Xoá kết quả cũ trước khi chạy lần mới."""
        for src, _, _ in _SOURCES:
            self._set_text_value(f"ms_{src}_winner",  "  Winner: --")
            self._set_text_value(f"ms_{src}_conf",    "  Do tin: --")
            self._set_text_value(f"ms_{src}_status",  "  Trang thai: --")
        self._set_text_value("ms_iching_verdict",  "Phan quyet: --")
        self._set_text_value("ms_iching_interp",   "")
        self._set_text_value("ms_balance",         "So du: --")
        self._set_text_value("ms_base_stake",      "Vao co ban: --")
        self._set_text_value("ms_mg_strategy",     "Chien luoc: --")
        self._set_text_value("ms_mg_step",         "Buoc: --")
        self._set_text_value("ms_mg_stake",        "So tien: --")
        self._set_text_value("ms_risk_warning",    "")
        self._set_text_value("ms_conclusion",      "KET LUAN: --")
```

**Event bus events mới:**

| Event | Payload | Khi nào |
|---|---|---|
| `MANUAL_SIGNAL_STARTED` | `{match_raw}` | Bắt đầu phân tích |
| `MANUAL_SIGNAL_SOURCE_DONE` | `{source, winner, confidence, error}` | Sau mỗi nguồn |
| `MANUAL_SIGNAL_PREDICTION` | `{recommended_team, weighted_score, sources_agreement}` | Sau aggregation |
| `MANUAL_SIGNAL_ICHING` | `{verdict, interpretation}` | Sau I-Ching |
| `MANUAL_SIGNAL_SIZING` | `{balance_usdc, base_stake, martingale_strategy, martingale_stake, martingale_step, strategy_rationale, risk_warning}` | Sau sizing advisor |
| `MANUAL_SIGNAL_COMPLETE` | `{match_raw, recommended_team, weighted_score, iching_verdict, base_stake, martingale_stake, errors}` | Toàn bộ xong |
| `MANUAL_SIGNAL_ERROR` | `{error, stage}` | Lỗi fatal |

**Progressive rendering:** Panel nhận events ngay khi mỗi stage hoàn thành. DearPyGUI renders khi `bus.drain()` được gọi trong main loop.

---

### 4.10 Tích hợp vào `src/gui/app.py` và `src/gui/__main__.py`

#### Thay đổi `src/gui/app.py` (2 dòng)

```python
# TRƯỚC:
PANELS = ["control", "pipeline", "paper"]
PANEL_LABELS = {
    "control": "CTRL",
    "pipeline": "PIPE",
    "paper": "PAPER",
}

# SAU:
PANELS = ["control", "pipeline", "paper", "manual_signal"]
PANEL_LABELS = {
    "control": "CTRL",
    "pipeline": "PIPE",
    "paper": "PAPER",
    "manual_signal": "SIG",
}
```

#### Thay đổi `src/gui/__main__.py`

**Bước 1: Extract shared clients** (thay vì để trong `_build_default_enrichment_service`)

Hiện tại `GrokClient`, `GeminiTextClient`, `SerpApiClient` được tạo **bên trong** `_build_default_enrichment_service()` trong `live_trading/runtime.py`. Cần extract ra `main()` để share với `ManualSignalRunner`.

```python
# Trong hàm main(), thêm block build shared clients:
from src.enrichment.grok_client import GrokClient
from src.enrichment.gemini_text_client import GeminiTextClient
from src.enrichment.serp_client import SerpApiClient
from src.enrichment.pytrends_adapter import PyTrendsAdapter
from src.enrichment.data_gatherer import DataGatherer
from src.enrichment.enrichment_service import EnrichmentService
from src.enrichment.signal_extractor import SignalExtractor

shared_grok_client = None
shared_gemini_client = None
shared_serp_client = None
shared_enrichment_service = None

if not MOCK_MODE:
    shared_grok_client = GrokClient(
        api_key=settings.grok_api_key,
        base_url=settings.grok_base_url,
        timeout=settings.grok_timeout,
        max_retries=settings.grok_max_retries,
    )
    if settings.gemini_text_api_key:
        shared_gemini_client = GeminiTextClient(
            api_key=settings.gemini_text_api_key,
            model=str(settings.gemini_text_model),
        )
    shared_serp_client = SerpApiClient(
        api_key=settings.serpapi_api_key,
        max_results=settings.serpapi_max_results,
        timeout=settings.serpapi_timeout,
    )
    if shared_gemini_client:
        pytrends = PyTrendsAdapter(
            alpha_api_key=settings.google_trends_alpha_api_key,
            alpha_bearer_token=settings.google_trends_alpha_bearer_token,
        )
        data_gatherer = DataGatherer(
            serp_client=shared_serp_client,
            grok_client=shared_grok_client,
            pytrends_adapter=pytrends,
            gemini_client=shared_gemini_client,
            grok_search_max_results=settings.grok_search_max_results,
            serp_min_results_for_primary=settings.serpapi_min_results_for_primary,
            serp_min_relevance_for_primary=settings.serpapi_min_relevance_for_primary,
        )
        extractor = SignalExtractor(gemini_client=shared_gemini_client)
        shared_enrichment_service = EnrichmentService(
            data_gatherer=data_gatherer,
            extractor=extractor,
            publisher=_NullPublisher(),
            table=None,
            event_bus=None,
        )
```

**Bước 2: Pass `enrichment_service` vào `LiveTradingRuntime`**

```python
# LiveTradingRuntime đã hỗ trợ nhận enrichment_service từ ngoài:
if not MOCK_MODE:
    live_scan_backend = LiveTradingRuntime(
        bus=bus,
        tp_cancelling=tp_monitor.tp_cancelling_event,
        iching_filter=iching_filter_instance,
        dynamo_reader=dynamo,
        open_position_counter=live_open_position_counter,
        poll_seconds=settings.paper_scan_interval_sec,
        market_limit=settings.paper_scan_market_limit,
        enrichment_service=shared_enrichment_service,  # ← THÊM
    )
```

**Bước 3: IChingFilter dùng `shared_gemini_client`**

```python
# Thay thế block iching_filter_instance hiện tại:
iching_filter_instance = None
if not MOCK_MODE and shared_gemini_client is not None:
    from src.iching.filter import IChingFilter
    iching_filter_instance = IChingFilter(llm_client=shared_gemini_client, bus=bus)
```

**Bước 4: Wire ManualSignalRunner và ManualSignalPanel**

```python
from src.gui.panels import manual_signal as manual_signal_panel_mod
from src.manual_signal.runner import ManualSignalRunner
from src.martingale.repository import MartingaleRepository as _MartingaleRepository

if MOCK_MODE or (shared_grok_client is None):
    # Mock runner trả data tĩnh
    manual_runner = _MockManualSignalRunner(bus=bus)
else:
    manual_runner = ManualSignalRunner(
        bus=bus,
        grok_client=shared_grok_client,
        gemini_client=shared_gemini_client,
        serp_client=shared_serp_client,
        iching_filter=iching_filter_instance,
        dynamo_reader=dynamo,
        martingale_repo=_MartingaleRepository(prefix=settings.dynamodb_table_prefix),
    )

PANEL_REGISTRY["manual_signal"] = manual_signal_panel_mod.ManualSignalPanel(
    bus=bus,
    runner=manual_runner,
)
```

---

## 5. Data Flow Diagram

```
User Input: "Team A vs Team B / League"
     │
     ▼
MatchInput (parsed: home, away, league, slug)
     │
     ├─────────────────────────────────────────────────────┐
     │ asyncio.gather (parallel, timeout per-source)       │
     │                                                     │
     │  GrokSignalSource (60%)                             │
     │   → get_latest_model() → model string               │
     │   → chat_complete_with_tools(model, msg, tools)     │
     │   → parse WINNER/CONFIDENCE/REASONING               │
     │                                                     │
     │  GeminiSignalSource (20%)                           │
     │   → complete_with_search (Google grounding)         │
     │   → parse WINNER/CONFIDENCE/REASONING               │
     │                                                     │
     │  SerpSignalSource (20%)                             │
     │   → search_news → snippets                          │
     │   → gemini.complete (synthesize) → label            │
     └─────────────────────────────────────────────────────┘
     │
     ▼
WeightedAggregator
     → WinnerPrediction {recommended_team, weighted_score, agreement}
     │
     ▼
_run_iching(match.slug)
     → subscribe ICHING_RESULT với asyncio.Future callback
     → IChingFilter.check_candidate(slug)
     → await fut (resolved khi main thread gọi bus.drain())
     → verdict (YES|NO) + final_interpretation
     │
     ▼
DynamoReader.get_account_balance_allowance() → balance
MartingaleRepository.get_active_session() → session
consecutive_losses = session.step  (KHÔNG dùng MartingaleEventType.LOSS)
     │
     ▼
GeminiSizingAdvisor.advise(balance, prediction, iching, martingale_ctx)
     → ManualSizingAdvice {base_stake, strategy, martingale_stake, rationale}
     │
     ▼
bus.publish(MANUAL_SIGNAL_*) → bus.drain() ở main loop → ManualSignalPanel._on_*()
```

---

## 6. Edge Cases & Error Handling

| Tình huống | Xử lý |
|---|---|
| Tất cả 3 nguồn lỗi | `sources_agreement="no_data"`, publish `MANUAL_SIGNAL_ERROR`, skip I-Ching và sizing |
| Chỉ 1-2 nguồn thành công | Normalize weight về phần load thành công, đánh dấu nguồn lỗi rõ ràng |
| I-Ching trả NO | Vẫn hiển thị sizing advice nhưng thêm text cảnh báo đỏ trên kết luận |
| Balance = 0 hoặc không đọc được | Sizing advice hiển thị "So du: 0.00 USDC", Gemini gợi ý tỉ lệ % thay số tuyệt đối |
| Không có martingale session active | `consecutive_losses=0`, `martingale_step=0`, Gemini gợi ý base bet đơn giản |
| Parse lỗi match input (thiếu "vs" hoặc "/") | `_parse_match_input()` raise `ValueError` → panel hiển thị ngay, không chạy pipeline |
| Timeout 90s toàn bộ pipeline | Trả partial result với những stage đã hoàn thành |
| User nhấn Phân tích khi đang chạy | `runner._running == True` → bỏ qua, button đã bị disable trong `_on_started` |
| MOCK_MODE=1 | `_MockManualSignalRunner` trả mock data tĩnh, không gọi API thật |
| asyncio.Future timeout (I-Ching bus drain) | Return `("NO", "I-Ching: timeout...")` sau 10s |
| `shared_gemini_client is None` (thiếu GEMINI_TEXT_API_KEY) | I-Ching bị skip, SerpSignalSource synthesis bị skip, manual_runner bị degrade |

---

## 7. Assumptions

1. Mỗi lần chạy Manual Signal là **độc lập** — không lưu history riêng cho manual signal
2. `GrokClient`, `GeminiTextClient`, `SerpApiClient` được **extract thành shared instances** trong `main()` — `LiveTradingRuntime` nhận `enrichment_service` đã build sẵn thay vì tự build
3. `IChingFilter` nhận `match.slug` làm `market_id` proxy — đủ unique cho 1 lần chạy
4. **MOCK_MODE:** Nếu `POLYMARKET_GUI_MOCK=1`, dùng `_MockManualSignalRunner` trả mock data
5. `GeminiSizingAdvisor` gọi `gemini_client.complete()` (không có search) — chỉ cần reasoning
6. Tab mới hoạt động được cả khi `paper_mode=True` và `paper_mode=False`
7. **`MartingaleEventType.LOSS` không tồn tại** — enum thực tế: `SESSION_STARTED`, `STEP_ADVANCED`, `STEP_HELD`, `SESSION_RESET`, `CAP_HIT`, `SESSION_ABANDONED`. `consecutive_losses` được tính bằng cách đếm ngược events (`STEP_ADVANCED` + `STEP_HELD`), khác với `martingale_step` = `session.step` (chỉ đếm lần stake leo thang)
8. `asyncio.Future` trong `_run_iching()` được resolved trong vòng 1–2 render frames (~32ms) sau khi `check_candidate()` return

---

## 8. Decision Log

| # | Quyết định | Alternatives đã xét | Lý do chọn |
|---|---|---|---|
| D1 | Module mới `src/manual_signal/` độc lập | Tái dụng `EnrichmentService` | DataGatherer dùng fallback chain, không phải parallel weighted — refactor sẽ break live trading |
| D2 | Chạy 3 nguồn **song song** với `asyncio.gather` | Tuần tự | Giảm total time ~90s→~60s |
| D3 | Đọc balance từ **DynamoReader** (CLOB API + on-chain) | Gọi CLOB API trực tiếp | DynamoReader đã có sẵn, có cache, đã handle auth |
| D4 | **Gemini tự chọn** chiến lược Martingale | Người dùng chọn thủ công | User muốn AI support toàn diện; Gemini có đủ context để quyết định |
| D5 | Dùng **IChingFilter** hiện có, không thay đổi | Tạo interface I-Ching mới cho football | Tránh phức tạp hóa; quẻ betting vẫn applicable cho betting decision |
| D6 | **Tab GUI riêng** (Phương án A) | Popup hoặc tích hợp vào Control tab | Nội dung phong phú cần không gian hiển thị riêng |
| D7 | **Progressive rendering** qua event bus | Chờ toàn bộ rồi render | Cải thiện UX — user thấy từng kết quả ngay khi có |
| D8 | I-Ching nhận `match.slug` làm `market_id` | Tạo interface mới cho IChingFilter | Tránh thay đổi IChingFilter — slug đủ unique cho 1 lần chạy |
| D9 | **DearPyGUI** cho GUI panel | tkinter | Toàn bộ codebase dùng DearPyGUI; `BasePanel` abstract class dùng `dpg` |
| D10 | **asyncio.Future + bus callback** để lấy IChingFilter interpretation | Gọi bus.drain() từ background thread | bus.drain() từ non-main thread có thể fire callbacks update dpg items từ background thread — unsafe; Future approach an toàn hơn |
| D11 | **`session.step`** cho consecutive_losses | `MartingaleEventType.LOSS` | `MartingaleEventType.LOSS` không tồn tại trong enum; `session.step` trực tiếp biểu diễn số bước martingale đang ở |
| D12 | Extract shared clients trong `main()`, pass vào LiveTradingRuntime qua `enrichment_service` param | Sửa LiveTradingRuntime để expose clients | LiveTradingRuntime đã có `enrichment_service` optional param — zero changes cần thiết cho runtime |
| D13 | **Tách `consecutive_losses` và `martingale_step` thành 2 giá trị riêng** | Dùng `session.step` cho cả hai | `session.step` chỉ tăng khi `STEP_ADVANCED`; các chiến lược như DALEMBERT, OSCARS_GRIND dùng `STEP_HELD` (thua nhưng step không tăng) → `session.step < số lần thua thực sự`. Gemini cần cả hai để ra quyết định chính xác |

---

## 9. Non-Functional Requirements

| Yêu cầu | Target |
|---|---|
| **Thời gian hoàn thành** | ≤ 90 giây (full pipeline) |
| **Không block GUI** | Runner chạy trên daemon thread riêng với `asyncio.run()` |
| **Partial failure** | Tiếp tục với nguồn còn lại, hiển thị errors rõ ràng |
| **Không break live trading** | Module hoàn toàn độc lập; LiveTradingRuntime nhận pre-built `enrichment_service` |
| **No auto-execute** | Không gọi CLOB API đặt lệnh — read-only |
| **Thread safety** | bus.publish() thread-safe; dpg items chỉ được update từ main thread qua bus callbacks |

---

## 10. Implementation Plan (thứ tự tasks)

### Phase 1 — Backend Core

- [ ] 1.1 Tạo `src/manual_signal/__init__.py`, `models.py` — MatchInput, SourceResult, WinnerPrediction, ManualSizingAdvice, ManualSignalReport
- [ ] 1.2 Implement `sources.py` — GrokSignalSource (với `get_latest_model()`), GeminiSignalSource, SerpSignalSource + `_build_analysis_prompt()`, `_parse_source_result()`
- [ ] 1.3 Implement `aggregator.py` — WeightedAggregator với normalized weighted voting
- [ ] 1.4 Implement `sizing_advisor.py` — GeminiSizingAdvisor + response parser (regex prefix matching)
- [ ] 1.5 Implement `runner.py` — ManualSignalRunner: `run_in_thread()`, `_run()`, `_run_iching()` (asyncio.Future pattern), `_parse_match_input()`, `_get_balance()`

### Phase 2 — GUI

- [ ] 2.1 Tạo `src/gui/panels/manual_signal.py` — ManualSignalPanel (DearPyGUI, kế thừa BasePanel)
- [ ] 2.2 Update `src/gui/app.py` — thêm `"manual_signal"` vào `PANELS` list và `PANEL_LABELS` dict
- [ ] 2.3 Update `src/gui/__main__.py` — extract shared clients, build enrichment_service ngoài, pass vào LiveTradingRuntime; wire ManualSignalRunner + ManualSignalPanel
- [ ] 2.4 Fix IChingFilter block trong `__main__.py` — dùng `shared_gemini_client` thay vì tạo local variable

### Phase 3 — Integration & Polish

- [ ] 3.1 MOCK_MODE support — `_MockManualSignalRunner` trả mock data tĩnh
- [ ] 3.2 Validation của MatchInput với error messages hiển thị ngay trên GUI
- [ ] 3.3 Manual smoke test với trận đấu thực tế

---

*Tạo bởi: Brainstorming session — 2026-04-05*
*Revised: 2026-04-05 — Fixed 6 issues sau khi review codebase*
*Revised: 2026-04-05 — Improved: tách `consecutive_losses` vs `martingale_step`, thêm `_count_consecutive_losses()` method*
