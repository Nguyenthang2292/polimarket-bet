# Design: TP Check Time Left — Elapsed % Warning

**Date:** 2026-04-07
**Scope:** `src/manual_signal/models.py`, `src/manual_signal/time_checker.py`, `src/gui/panels/take_profit_positions.py`
**Status:** Ready for implementation

---

## Understanding Summary

- **Cái gì:** Thêm `elapsed_pct` vào `TimeCheckResult` và hiển thị cảnh báo trong result box của "Check Time Left" khi trận đấu chưa qua 60%
- **Tại sao:** User cần biết trận đã đi được bao nhiêu % để quyết định có nên đặt TP không — vào quá sớm rủi ro cao
- **Cho ai:** Chỉ `TakeProfitPositionsPanel` — không ảnh hưởng SIG tab
- **Hai code path:** Link path (chính xác từ timestamps) và Gemini path (parse league + period string)
- **Fallback:** Khi không tính được chính xác → heuristic + đánh dấu `elapsed_pct_estimated=True`

## Assumptions

| # | Assumption |
|---|------------|
| 1 | `TimeCheckResult` dùng `slots=True` — thêm field phải khai báo trong class definition |
| 2 | `_SPORT_DURATION_MINUTES` và `_estimate_duration_minutes` từ `polymarket_link.py` được tái sử dụng, không duplicate |
| 3 | Ngưỡng 60% là hard-coded constant `_EARLY_MATCH_THRESHOLD = 0.60` |
| 4 | `elapsed_pct is None` → không hiện warning (không đủ data = không kết luận) |
| 5 | Esports (LoL, CS2, Valorant, Dota) luôn dùng heuristic vì map duration quá biến động |
| 6 | SIG tab (`ManualSignalPanel`) không bị thay đổi |

---

## Decision Log

| Quyết định | Alternatives | Lý do chọn |
|---|---|---|
| Thêm `elapsed_pct` vào `TimeCheckResult` | Tính ở GUI layer | Business logic không nên nằm trong UI |
| Dùng `elapsed_pct_estimated: bool` riêng | Dùng `Optional` duy nhất | Cho phép UI hiển thị giá trị kèm disclaimer — khác với `None` (không có data) |
| Tái sử dụng `_SPORT_DURATION_MINUTES` từ `polymarket_link.py` | Duplicate constant | YAGNI — nguồn sự thật duy nhất |
| Esports → heuristic không exact | Bỏ qua hoàn toàn | Vẫn cung cấp thông tin có giá trị, user biết là ước tính |
| `elapsed_pct < 0.60` → warning | Config qua UI | YAGNI — threshold không cần dynamic ở giai đoạn này |

---

## Section 1: Data Model — `src/manual_signal/models.py`

Thêm 2 fields vào cuối `TimeCheckResult` (sau `error`, vì có default value):

```python
@dataclass(slots=True)
class TimeCheckResult:
    match_input: str
    found: bool
    period: str | None
    minutes_remaining: int | None
    match_confidence: float
    polymarket_confirmed: bool
    polymarket_market_id: str | None
    error: str | None = None
    elapsed_pct: float | None = None        # 0.0–1.0, None nếu không tính được
    elapsed_pct_estimated: bool = False     # True = dùng heuristic, không chính xác
```

**Không cần thay đổi** bất kỳ constructor call nào vì cả 2 fields đều có default — backward compatible.

---

## Section 2: Sport Period Structure — `src/manual_signal/time_checker.py`

Thêm constant mới (import `_SPORT_DURATION_MINUTES` từ `polymarket_link` để tái sử dụng sport inference):

```python
from src.manual_signal.polymarket_link import _SPORT_DURATION_MINUTES

# Map sport → danh sách phút mỗi period theo thứ tự
_SPORT_PERIOD_MINUTES: dict[str, list[int]] = {
    "soccer":     [45, 45],           # 2 hiệp × 45 phút
    "football":   [45, 45],
    "nba":        [12, 12, 12, 12],   # 4 quarter × 12 phút
    "basketball": [12, 12, 12, 12],
    "ncaab":      [20, 20],           # College basketball: 2 hiệp × 20 phút
    "nfl":        [15, 15, 15, 15],   # 4 quarter × 15 phút
    "ncaaf":      [15, 15, 15, 15],
    # mlb/baseball → innings không có fixed time → heuristic
    # tennis → sets variable → heuristic
    # esports (cs2/valorant/dota/lol) → maps variable → heuristic
}

_EARLY_MATCH_THRESHOLD = 0.60  # Ngưỡng cảnh báo: chưa qua 60%
```

---

## Section 3: Period String Parser

Thêm static method `_parse_period_index` vào `TimeChecker`:

```python
import re

_ORDINAL_PERIOD_RE = re.compile(
    r'\b(\d+)(?:st|nd|rd|th)?\s*(half|quarter|period|set|map|game)\b',
    re.IGNORECASE,
)
_Q_PATTERN_RE = re.compile(r'\bQ(\d+)\b', re.IGNORECASE)

@staticmethod
def _parse_period_index(period: str) -> tuple[int, int | None] | None:
    """
    Parse period string → (period_index, total_periods | None).
    Returns None nếu không parse được.

    Examples:
      "1st Half"  → (1, 2)
      "2nd Half"  → (2, 2)
      "Q1"        → (1, 4)
      "Q3"        → (3, 4)
      "Set 2"     → (2, None)   # total unknown
      "Map 3"     → (3, None)   # esports heuristic
    """
    text = period.strip()

    # Special cases — trận đã kết thúc regulation
    upper = text.upper()
    if any(k in upper for k in ("EXTRA TIME", "OVERTIME", "OT", "PENALTIES", "PENALTY")):
        return None  # caller xử lý special case riêng

    if "HALF TIME" in upper or "HALFTIME" in upper:
        return (1, 2)  # cuối period 1 = đúng 50%

    # Q-pattern: Q1, Q2, Q3, Q4
    q_match = _Q_PATTERN_RE.search(text)
    if q_match:
        idx = int(q_match.group(1))
        return (idx, 4)

    # Ordinal pattern: "1st Half", "2nd Quarter", "Set 3", "Map 2"
    m = _ORDINAL_PERIOD_RE.search(text)
    if m:
        idx = int(m.group(1))
        keyword = m.group(2).lower()
        if keyword in ("half",):
            return (idx, 2)
        if keyword in ("quarter",):
            return (idx, 4)
        if keyword in ("set", "map", "game", "period"):
            return (idx, None)  # total unknown → heuristic

    return None
```

---

## Section 4: elapsed_pct Computation

### 4a. Link path (`_check_from_link`)

Tính trực tiếp từ timestamps — chính xác tuyệt đối:

```python
def _compute_elapsed_from_link(
    self,
    linked_market: PolymarketLinkMarket,
    minutes_remaining: int | None,
    now: datetime,
) -> tuple[float | None, bool]:
    """Returns (elapsed_pct, is_estimated)."""
    total = linked_market.estimated_duration_minutes
    if not total:
        return None, False

    # Ưu tiên: total - minutes_remaining (dùng Polymarket data)
    if minutes_remaining is not None:
        elapsed_min = total - minutes_remaining
        return max(0.0, min(1.0, elapsed_min / total)), False

    # Fallback: tính từ game_start_time
    if linked_market.game_start_time is not None:
        elapsed_min = (now - linked_market.game_start_time).total_seconds() / 60
        return max(0.0, min(1.0, elapsed_min / total)), False

    return None, False
```

### 4b. Gemini path (`check` via text input)

```python
def _compute_elapsed_from_gemini(
    self,
    period: str | None,
    minutes_remaining: int | None,
    league: str | None,
) -> tuple[float | None, bool]:
    """Returns (elapsed_pct, is_estimated)."""
    if period is None:
        return None, False

    upper = period.strip().upper()

    # Special: Extra Time / Penalties → trận đã hết giờ chính thức
    if any(k in upper for k in ("EXTRA TIME", "OVERTIME", "OT", "PENALTIES", "PENALTY")):
        return 1.0, False

    # Infer sport từ league string
    sport_hint = self._infer_sport_from_league(league)
    period_structure = _SPORT_PERIOD_MINUTES.get(sport_hint or "", [])

    # Parse period index
    parsed = self._parse_period_index(period)

    # --- Exact path: có period_structure + period_index ---
    if parsed is not None and period_structure:
        period_idx, _ = parsed
        period_idx = max(1, min(period_idx, len(period_structure)))
        completed_mins = sum(period_structure[: period_idx - 1])
        current_period_dur = period_structure[period_idx - 1]
        mins_remaining_in_period = minutes_remaining if minutes_remaining is not None else 0
        elapsed_in_current = max(0, current_period_dur - mins_remaining_in_period)
        total_elapsed = completed_mins + elapsed_in_current
        total_duration = sum(period_structure)
        return max(0.0, min(1.0, total_elapsed / total_duration)), False

    # --- Heuristic path: không có period_structure hoặc total unknown ---
    if parsed is not None:
        period_idx, total_periods = parsed
        if total_periods:
            # Đã hoàn thành (period_idx - 1) periods + ~50% period hiện tại
            heuristic = (period_idx - 0.5) / total_periods
            return max(0.0, min(1.0, heuristic)), True

    return None, False

@staticmethod
def _infer_sport_from_league(league: str | None) -> str | None:
    """Keyword match league string → sport key trong _SPORT_DURATION_MINUTES."""
    if not league:
        return None
    text = league.strip().lower()
    for keyword in _SPORT_DURATION_MINUTES:
        if keyword in text:
            return keyword
    # Additional aliases
    if any(k in text for k in ("premier league", "la liga", "bundesliga", "serie a", "ligue 1", "champions league")):
        return "soccer"
    if any(k in text for k in ("lck", "lpl", "lec", "lcs", "league of legends", "dota", "cct", "blast", "iem")):
        return "esports"
    return None
```

### 4c. Tích hợp vào `TimeCheckResult` construction

**Link path** — trong `_check_from_link`:
```python
elapsed_pct, elapsed_estimated = self._compute_elapsed_from_link(
    linked_market, minutes_remaining, now
)
return TimeCheckResult(
    ...,
    elapsed_pct=elapsed_pct,
    elapsed_pct_estimated=elapsed_estimated,
)
```

**Gemini path** — trong `check`:
```python
elapsed_pct, elapsed_estimated = self._compute_elapsed_from_gemini(
    period=period,
    minutes_remaining=minutes_remaining,
    league=parsed.get("league"),
)
result = TimeCheckResult(
    ...,
    elapsed_pct=elapsed_pct,
    elapsed_pct_estimated=elapsed_estimated,
)
```

---

## Section 5: UI — `src/gui/panels/take_profit_positions.py`

### 5a. Thêm tag constants (đầu file)

```python
_TAG_TIME_CHECK_ELAPSED    = "tp_time_check_elapsed_pct"
_TAG_TIME_CHECK_WARN_EARLY = "tp_time_check_warn_early"
```

### 5b. Thêm widgets vào result box trong `build()`

Tăng height result box từ `90` → `115` và thêm 2 dòng mới:

```python
with dpg.child_window(border=True, width=-1, height=115):
    dpg.add_text("Period: --",       tag=_TAG_TIME_CHECK_PERIOD)
    dpg.add_text("Minutes remaining: --", tag=_TAG_TIME_CHECK_MINUTES)
    dpg.add_text("Match confidence: --",  tag=_TAG_TIME_CHECK_CONFIDENCE)
    dpg.add_text("",                 tag=_TAG_TIME_CHECK_ELAPSED, show=False)
    dpg.add_text(
        "",
        tag=_TAG_TIME_CHECK_WARN_EARLY,
        color=(255, 159, 67),   # orange — consistent với warning notices toàn app
        show=False,
        wrap=420,
    )
    dpg.add_text(
        "",
        tag=_TAG_TIME_CHECK_ERROR,
        color=(247, 37, 133),
        show=False,
        wrap=420,
    )
```

### 5c. Cập nhật `_on_time_check_result()`

Sau khi set period/minutes/confidence, thêm block xử lý elapsed:

```python
# --- Elapsed % ---
if data.elapsed_pct is not None:
    elapsed_str = f"Elapsed: {data.elapsed_pct:.0%}"
    if data.elapsed_pct_estimated:
        elapsed_str += "  (est.)"
    self._set_text_value(_TAG_TIME_CHECK_ELAPSED, elapsed_str)
    dpg.configure_item(_TAG_TIME_CHECK_ELAPSED, show=True)

    if data.elapsed_pct < _EARLY_MATCH_THRESHOLD:
        warn = "CAUTION: Match < 60% elapsed — not recommended to place orders"
        if data.elapsed_pct_estimated:
            warn += " (estimated data)"
        self._set_text_value(_TAG_TIME_CHECK_WARN_EARLY, warn)
        dpg.configure_item(_TAG_TIME_CHECK_WARN_EARLY, show=True)
    else:
        dpg.configure_item(_TAG_TIME_CHECK_WARN_EARLY, show=False)
else:
    dpg.configure_item(_TAG_TIME_CHECK_ELAPSED, show=False)
    dpg.configure_item(_TAG_TIME_CHECK_WARN_EARLY, show=False)
```

**Lưu ý:** `_EARLY_MATCH_THRESHOLD = 0.60` được import từ `time_checker.py` hoặc định nghĩa local trong panel.

---

## Data Flow tổng thể

```
User nhập link/text
       ↓
TimeChecker.check()
       ├── Link path → _compute_elapsed_from_link()
       │       ├── total - minutes_remaining          [EXACT]
       │       └── game_start_time elapsed            [EXACT fallback]
       │
       └── Gemini path → _compute_elapsed_from_gemini()
               ├── Extra Time / OT detected           → 1.0, exact
               ├── sport_structure + period_index     → formula, exact
               └── heuristic (period_idx / total)     → estimated=True
                       ↓
               elapsed_pct = None                     → no widget shown
       ↓
TimeCheckResult(elapsed_pct, elapsed_pct_estimated)
       ↓
_on_time_check_result()
       ├── elapsed_pct is None     → hide both widgets
       ├── elapsed_pct >= 0.60     → show "Elapsed: X%" only
       └── elapsed_pct < 0.60      → show "Elapsed: X%" + orange warning
                                      (+ "(est.)" suffix nếu estimated=True)
```

---

## Edge Cases

| Case | Behavior |
|---|---|
| `minutes_remaining > period_duration` (data lỗi) | `max(0.0, ...)` clamp → không âm |
| `elapsed_pct > 1.0` (overtime không detect) | `min(1.0, ...)` clamp |
| `period = "Half Time"` soccer | `(1, 2)` → 50% exact |
| Esports "Map 2" không biết total | `total_periods=None` → `elapsed_pct=None` |
| `league=None` và `period=None` | `elapsed_pct=None` → không hiện |
| Link path `estimated_duration_minutes=None` | `elapsed_pct=None` |

---

## Files cần thay đổi

| File | Thay đổi |
|---|---|
| `src/manual_signal/models.py` | Thêm 2 fields vào `TimeCheckResult` |
| `src/manual_signal/time_checker.py` | Thêm constants, 3 methods mới, tích hợp vào 2 code paths |
| `src/gui/panels/take_profit_positions.py` | Thêm 2 tag constants, 2 widgets, xử lý trong `_on_time_check_result` |
