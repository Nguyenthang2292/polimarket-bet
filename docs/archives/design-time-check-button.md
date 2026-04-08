# Design: Time Check Button - Manual Trade Panel

**Ngay tao:** 2026-04-06
**Trang thai:** Da implement

---

## Tom tat

Them nut **"Check Time Left"** vao Manual Trade panel, nam giua section **Take Profit** va **Weighted research sources**. Khi nhan, nut se dung Gemini Search API de tim trang thai live cua tran dau dang nhap, dong thoi query Polymarket de xac nhan dung keo, roi hien thi inline panel voi thong tin: period hien tai + so phut con lai.

---

## Quyet dinh thiet ke

| # | Quyet dinh | Ly do |
|---|-----------|-------|
| 1 | Tao backend module moi `time_checker.py` | Giu GUI mong, dung pattern codebase |
| 2 | Dung `GeminiTextClient.complete_with_search()` da co | Khong can tich hop API moi |
| 3 | Dung `PolymarketMarketLookup.lookup()` da co | Tai su dung logic search + scoring san co |
| 4 | Event bus pattern: publish `MANUAL_SIGNAL_TIME_CHECK_RESULT` | Nhat quan voi pipeline hien tai |
| 5 | Inline expand panel | UX nhat quan voi panel hien co |
| 6 | Chay async qua `threading.Thread` + `asyncio.run()` | Khong block GUI thread |

---

## Kien truc tong quan

```text
GUI: _on_check_time()
  -> doc ms_match_input
  -> validate input
  -> disable nut + set "Checking..."
  -> threading.Thread -> asyncio.run(TimeChecker.check(match_input))
                         -> Gemini Search
                         -> PolymarketMarketLookup.lookup()
                         -> publish("MANUAL_SIGNAL_TIME_CHECK_RESULT", payload)
                                 -> GUI._on_time_check_result(data)
```

---

## Data Model moi

**File:** `src/manual_signal/models.py`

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
```

---

## DearPyGui Tags moi

| Tag | Loai | Mo ta |
|-----|------|-------|
| `ms_time_check_btn` | Button | Nut "Check Time Left" |
| `ms_time_check_result_box` | Group | Container inline result |
| `ms_time_check_period` | Text | Hien thi period |
| `ms_time_check_minutes` | Text | Hien thi phut con lai |
| `ms_time_check_confidence` | Text | Hien thi confidence % |
| `ms_time_check_error` | Text | Hien thi error message |

---

## Event Bus

| Event | Publisher | Subscriber | Payload |
|-------|-----------|-----------|---------|
| `MANUAL_SIGNAL_TIME_CHECK_RESULT` | `TimeChecker` | `_on_time_check_result()` | `TimeCheckResult` dict |

---

## To-Do Tasks

### TASK 1 - Them `TimeCheckResult` vao models

**File:** `src/manual_signal/models.py`

- [x] 1.1 Them dataclass `TimeCheckResult` voi cac fields: `match_input`, `found`, `period`, `minutes_remaining`, `match_confidence`, `polymarket_confirmed`, `polymarket_market_id`, `error`
- [x] 1.2 Dat dataclass sau `MarketLookupResult` de nhat quan voi flow pipeline

---

### TASK 2 - Tao backend module `TimeChecker`

**File moi:** `src/manual_signal/time_checker.py`

- [x] 2.1 Tao Protocol `_GeminiSearchClientLike`
- [x] 2.2 Tao class `TimeChecker` voi `__init__` va `check()`
- [x] 2.3 Implement `_build_prompt(match_input: str) -> str`
- [x] 2.4 Implement `_parse_gemini_response(raw: str) -> dict`
- [x] 2.5 Implement flow `check()` voi Gemini Search, parse response, confidence gate, parse `MatchInput`, query Polymarket, va tra ve `TimeCheckResult`
- [x] 2.6 Xu ly exception trong `try/except`
- [x] 2.7 Them structlog logging cho cac buoc chinh

---

### TASK 3 - Inject `TimeChecker` vao GUI panel

**File:** `src/gui/panels/manual_signal.py`

- [x] 3.1 Them import `TimeChecker`
- [x] 3.2 Them import `TimeCheckResult`
- [x] 3.3 Them cac tag moi vao constants
- [x] 3.4 Them `_time_checker: TimeChecker | None` vao `__init__`
- [x] 3.5 Cap nhat constructor de nhan `time_checker`

---

### TASK 4 - Build UI section moi

**File:** `src/gui/panels/manual_signal.py`

- [x] 4.1 Tao method `_build_time_check_section(self) -> None`
- [x] 4.2 Them button + result box + text fields can thiet
- [x] 4.3 Goi `self._build_time_check_section()` ngay sau `self._build_take_profit_section()`

---

### TASK 5 - Callback va Event Handler

**File:** `src/gui/panels/manual_signal.py`

- [x] 5.1 Them subscription `MANUAL_SIGNAL_TIME_CHECK_RESULT`
- [x] 5.2 Implement `_on_check_time(self, _sender, _app_data) -> None`
- [x] 5.3 Implement `_run_time_check(self, match_input: str) -> None`
- [x] 5.4 Implement `_on_time_check_result(self, data: Any) -> None`

---

### TASK 6 - Reset state khi Analyze lai

**File:** `src/gui/panels/manual_signal.py`

- [x] 6.1 Them reset cho time check section trong `_reset_display()`

---

### TASK 7 - Wire up `TimeChecker` tai diem khoi tao panel

**File:** `src/gui/__main__.py`

- [x] 7.1 Locate file khoi tao panel
- [x] 7.2 Import `TimeChecker`, Gemini client da co, va `PolymarketMarketLookup`
- [x] 7.3 Khoi tao `TimeChecker(gemini_client=..., market_lookup=PolymarketMarketLookup())`
- [x] 7.4 Truyen vao constructor cua panel

---

### TASK 8 - Tests

**Files:** `tests/manual_signal/test_time_checker.py`, `tests/gui/test_manual_signal_panel.py`

- [x] 8.1 Test `TimeChecker.check()` khi Gemini tra ve match hop le
- [x] 8.2 Test khi Gemini tra ve `found=False`
- [x] 8.3 Test khi Gemini response la JSON malformed
- [x] 8.4 Test khi confidence < 0.50
- [x] 8.5 Test `_parse_gemini_response` voi edge cases: markdown fences, whitespace, array vs object
- [x] 8.6 Them panel tests cho subscription, callback, result UI, va reset state

---

## Files da thay doi

| File | Loai thay doi |
|------|---------------|
| `src/manual_signal/models.py` | Them `TimeCheckResult` |
| `src/manual_signal/time_checker.py` | File moi: `TimeChecker` |
| `src/gui/panels/manual_signal.py` | Them tags, section build, callbacks, subscriptions |
| `src/gui/__main__.py` | Wire up `TimeChecker` instance |
| `tests/manual_signal/test_time_checker.py` | File moi: unit tests |
| `tests/gui/test_manual_signal_panel.py` | Them panel tests |

