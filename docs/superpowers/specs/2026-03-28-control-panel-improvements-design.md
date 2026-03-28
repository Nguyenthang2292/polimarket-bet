# Control Panel Improvements — Design Spec
**Date:** 2026-03-28
**Status:** Design Complete / Ready for Implementation
**Files affected:** `src/gui/panels/control.py`, `src/gui/models/control_proxy.py`, `src/gui/models/config_store.py` (new), `control_config.yaml` (auto-generated)

---

## Understanding Summary

| # | Item |
|---|------|
| 1 | **What:** Cải tiến Control Panel với 4 tính năng: Risk Profile highlight, Summary Box, Tooltip, Help Modal + YAML persistence |
| 2 | **Why:** Hiện tại không có visual feedback nào cho thấy config đang active là gì; người dùng không biết ý nghĩa các tùy chọn; settings bị reset mỗi khi restart app |
| 3 | **Who:** Người vận hành bot trading — cần nắm trạng thái hệ thống nhanh và hiểu rõ từng tùy chọn |
| 4 | **Constraints:** Chỉ dùng DearPyGui (đã có); không thêm dependency mới ngoài PyYAML (đã có); không thay đổi backend logic |
| 5 | **Non-goals:** Không lưu API keys hay secrets; không thêm nút Save/Reset thủ công; không thay đổi ControlProxy/settings interface |

---

## Assumptions

- `PyYAML` đã có trong môi trường (nếu chưa: `pip install pyyaml`)
- DearPyGui hỗ trợ `dpg.add_tooltip(parent)` và `dpg.bind_item_theme()` tại runtime
- YAML file đặt tại project root: `control_config.yaml`
- Nếu file không tồn tại khi startup → dùng defaults từ `DEFAULTS` dict, không raise error
- `_persist()` là synchronous — YAML write cho 5 keys nhỏ, không cần background thread
- Summary Box chỉ đọc — không có controls, chỉ hiển thị state

---

## Decision Log

| # | Quyết định | Alternatives đã xem xét | Lý do chọn |
|---|---|---|---|
| D1 | YAML persistence dùng class `ControlConfigStore` riêng biệt | (A) Inline trong `ControlProxy` — (B) `pydantic_settings` YAML source | Separation of concerns; dễ test độc lập; `ControlProxy` không cần biết format lưu trữ |
| D2 | Summary Box đặt bên phải (layout 2 cột) | (A) Trên cùng — (B) Dưới cùng — (C) Collapsible | User yêu cầu — nhìn song song với controls trực quan hơn |
| D3 | Summary Box hiển thị toàn bộ settings, phân nhóm theo section | (A) Chỉ settings khác mặc định — (B) Flat list | Dễ scan hơn; nhất quán với layout bên trái |
| D4 | Tooltip ngắn gọn (1-2 dòng) + Help Modal đầy đủ | Chỉ tooltip — Chỉ modal | Tooltip cho quick reference; modal cho đọc kỹ — hai use case khác nhau |
| D5 | Help button `?` đặt inline cạnh tiêu đề "CONTROL PANEL" | Nút `?` riêng mỗi section | Một modal tổng hợp gọn hơn; tránh quá nhiều buttons |
| D6 | Risk Profile highlight dùng DearPyGui theme system (`bind_item_theme`) | Dùng `configure_item` color params | Theme system là cách chuẩn trong DearPyGui; reusable; clean |
| D7 | YAML chỉ lưu 5 settings từ Control Panel | Lưu toàn bộ `Settings` | Tránh lưu secrets; minimal footprint; chỉ persist những gì user có thể thay đổi qua UI |
| D8 | Auto-save ngay khi thay đổi (không cần nút Save) | Nút Save thủ công | Ít friction hơn; không thể "quên save" |

---

## Architecture

### Files

```
src/gui/models/config_store.py     ← NEW
src/gui/models/control_proxy.py    ← MODIFY
src/gui/panels/control.py          ← MODIFY
control_config.yaml                ← AUTO-GENERATED (không commit vào git)
```

### Data Flow

```
App startup
  └─ ControlProxy.__init__()
       └─ ConfigStore.load()
            ├─ File tồn tại → đọc YAML, merge với DEFAULTS
            └─ File không tồn tại → trả về DEFAULTS
       └─ _load_persisted() → apply 5 settings vào settings.*

User thay đổi setting
  └─ ControlPanel callback (ví dụ: _on_risk_profile("BALANCED"))
       └─ ControlProxy.set_risk_profile("BALANCED")
            ├─ settings.risk_profile = "BALANCED"
            ├─ self._persist() → ConfigStore.save({...5 keys...})
            └─ [event bus CONTROL_STATUS trigger refresh]

CONTROL_STATUS event
  └─ _refresh_kill_switch()       → update ks_status_text
  └─ _refresh_circuit_breaker()   → update cb_state_text + progress
  └─ _refresh_summary()           → update toàn bộ Summary Box tags
  └─ _update_risk_highlight()     → bind theme cho 3 nút Risk Profile
```

### YAML Format

```yaml
# control_config.yaml — auto-generated, do not edit manually
risk_profile: BALANCED
dry_run: true
martingale_enabled: false
paper_mode: false
martingale_strategy: CLASSIC
```

---

## Component Designs

### 1. `ControlConfigStore` (file mới)

```python
# src/gui/models/config_store.py

from pathlib import Path
from typing import Any
import yaml

CONTROL_CONFIG_PATH = Path("control_config.yaml")

DEFAULTS: dict[str, Any] = {
    "risk_profile": "AGGRESSIVE",
    "dry_run": True,
    "martingale_enabled": False,
    "paper_mode": False,
    "martingale_strategy": "CLASSIC",
}


class ControlConfigStore:
    def __init__(self, path: Path = CONTROL_CONFIG_PATH) -> None:
        self._path = path

    def load(self) -> dict[str, Any]:
        """Return saved config, falling back to DEFAULTS for missing keys."""
        if not self._path.exists():
            return dict(DEFAULTS)
        with self._path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return {k: data.get(k, v) for k, v in DEFAULTS.items()}

    def save(self, data: dict[str, Any]) -> None:
        """Write only the 5 control keys to YAML."""
        payload = {k: data[k] for k in DEFAULTS if k in data}
        with self._path.open("w", encoding="utf-8") as f:
            yaml.dump(payload, f, default_flow_style=False, allow_unicode=True)
```

---

### 2. `ControlProxy` modifications

**Constructor:** thêm `config_store: ControlConfigStore | None = None`
**Init:** gọi `_load_persisted()` để apply YAML vào settings
**Mỗi `set_*`:** thêm `self._persist()` ở cuối

```python
def __init__(self, kill_switch=None, circuit_breaker=None, config_store=None):
    self._ks = kill_switch or KillSwitch()
    self._cb = circuit_breaker or CircuitBreaker()
    self._store = config_store or ControlConfigStore()
    self._load_persisted()

def _load_persisted(self) -> None:
    data = self._store.load()
    settings.risk_profile = data["risk_profile"]      # type: ignore[assignment]
    settings.dry_run = bool(data["dry_run"])
    settings.martingale_enabled = bool(data["martingale_enabled"])
    settings.paper_mode = bool(data["paper_mode"])
    settings.martingale_strategy = str(data["martingale_strategy"])

def _persist(self) -> None:
    self._store.save({
        "risk_profile": settings.risk_profile,
        "dry_run": settings.dry_run,
        "martingale_enabled": settings.martingale_enabled,
        "paper_mode": settings.paper_mode,
        "martingale_strategy": settings.martingale_strategy,
    })

def set_risk_profile(self, value: str) -> None:
    settings.risk_profile = value  # type: ignore[assignment]
    self._persist()

def set_dry_run(self, value: bool) -> None:
    settings.dry_run = value
    self._persist()

def set_martingale_enabled(self, value: bool) -> None:
    settings.martingale_enabled = value
    self._persist()

def set_paper_mode(self, value: bool) -> None:
    settings.paper_mode = value
    self._persist()

def set_martingale_strategy(self, value: str) -> None:
    settings.martingale_strategy = value
    self._persist()
```

---

### 3. `ControlPanel` — Layout

Layout tổng thể:

```
child_window(panel_control)
  ├─ group(horizontal=True)          ← title row
  │    ├─ text("CONTROL PANEL")
  │    └─ button("?") → _on_help()
  ├─ separator()
  └─ group(horizontal=True)          ← 2-column body
       ├─ group(width=360)           ← LEFT: existing controls
       │    ├─ Kill Switch section
       │    ├─ Circuit Breaker section
       │    ├─ Risk Profile section (3 buttons with themes)
       │    ├─ Checkboxes (Dry Run, Martingale, Paper Mode)
       │    └─ Martingale Strategy combo
       └─ child_window(width=200, border=True)  ← RIGHT: Summary Box
            ├─ text("CURRENT CONFIG")
            ├─ separator
            ├─ group: Kill Switch status
            ├─ group: Circuit Breaker state
            ├─ group: Risk Profile value
            ├─ group: Modes (Dry Run / Martingale / Paper)
            └─ group: Strategy
```

**Summary Box tags:**

| Tag | Nội dung |
|---|---|
| `sum_ks_status` | `INACTIVE` / `ACTIVE` |
| `sum_cb_state` | `CLOSED (0/5)` |
| `sum_risk_profile` | `BALANCED` |
| `sum_dry_run` | `ON` / `OFF` |
| `sum_martingale` | `ON` / `OFF` |
| `sum_paper` | `ON` / `OFF` |
| `sum_strategy` | `CLASSIC` |

---

### 4. Risk Profile Highlight

```python
# Tạo trong build() trước khi render buttons
with dpg.theme() as self._active_theme:
    with dpg.theme_component(dpg.mvButton):
        dpg.add_theme_color(dpg.mvThemeCol_Button,        (76, 201, 240, 255))
        dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (100, 220, 255, 255))
        dpg.add_theme_color(dpg.mvThemeCol_Text,          (0, 0, 0, 255))

with dpg.theme() as self._inactive_theme:
    with dpg.theme_component(dpg.mvButton):
        dpg.add_theme_color(dpg.mvThemeCol_Button,        (50, 50, 60, 255))
        dpg.add_theme_color(dpg.mvThemeCol_ButtonHovered, (70, 70, 80, 255))
        dpg.add_theme_color(dpg.mvThemeCol_Text,          (150, 150, 150, 255))

def _update_risk_highlight(self, active_profile: str) -> None:
    for p in RISK_PROFILES:
        theme = self._active_theme if p == active_profile else self._inactive_theme
        dpg.bind_item_theme(f"rp_btn_{p}", theme)
```

Gọi `_update_risk_highlight` tại:
- `_on_risk_profile()` — khi user click
- Cuối `build()` — để reflect giá trị load từ YAML

---

### 5. Tooltips

Pattern chung (gắn ngay sau widget):

```python
widget_tag = dpg.add_button(label="...", tag="ks_btn", ...)
with dpg.tooltip("ks_btn"):
    dpg.add_text("Tooltip text ngắn gọn.")
```

| Widget | Tooltip |
|---|---|
| Kill Switch button | Dừng toàn bộ lệnh giao dịch ngay lập tức.\nKhông thể hoàn tác trong session này. |
| Circuit Breaker label | Tự ngừng trading khi vượt ngưỡng lỗi.\nTự phục hồi sang HALF_OPEN sau 5 phút. |
| Reset CB button | Đặt lại bộ đếm lỗi về 0.\nChỉ dùng khi lỗi đã được xử lý. |
| LIGHT button | Bảo thủ: max 3 Martingale steps, max 5% exposure. |
| BALANCED button | Cân bằng: max 5 steps, max 10% exposure. |
| AGGRESSIVE button | Tích cực: max 8 steps, max 20% exposure. Rủi ro cao. |
| Dry Run checkbox | Chạy pipeline nhưng không gửi lệnh thật ra sàn. |
| Martingale Enabled checkbox | Tăng stake sau mỗi lần thua theo thuật toán đã chọn. |
| Paper Mode checkbox | Giao dịch ảo với bankroll giả lập. |
| Strategy combo | Thuật toán tính stake khi Martingale bật. |

---

### 6. Help Modal

Trigger: nút `?` cạnh tiêu đề
Implementation: `dpg.window(label="Help — Control Panel", modal=True, width=520, height=580)`

**Nội dung theo section:**

```
━━ KILL SWITCH ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Làm gì:   Ngừng khẩn cấp toàn bộ lệnh giao dịch mới.
Khi dùng: Thị trường biến động bất thường hoặc phát hiện lỗi nghiêm trọng.
⚠ Không thể deactivate trong session — phải restart app.
  Chỉ ảnh hưởng process này, không ảnh hưởng AWS SSM Parameter Store.

━━ CIRCUIT BREAKER ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Làm gì:   Tự động ngừng trading khi đạt ngưỡng lỗi (mặc định 5).
          Tự phục hồi sang HALF_OPEN sau 5 phút, CLOSED khi reset.
Khi dùng: Hoạt động tự động — không cần can thiệp thủ công.
          Reset thủ công khi đã xác nhận lỗi được xử lý.
⚠ Reset khi đang OPEN có thể cho phép trading tiếp
  khi chưa xác định được nguyên nhân lỗi.

━━ RISK PROFILE ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
LIGHT:      Bảo thủ. Max 3 Martingale steps, max 5% exposure.
            Dùng khi thị trường không chắc chắn.
BALANCED:   Cân bằng. Max 5 steps, max 10% exposure.
            Phù hợp cho điều kiện bình thường.
AGGRESSIVE: Tích cực. Max 8 steps, max 20% exposure.
⚠ Rủi ro cao — chỉ dùng khi confidence cao và bankroll đủ.

━━ DRY RUN ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Làm gì:   Chạy toàn bộ pipeline nhưng không gửi lệnh thật ra Polymarket.
Khi dùng: Test chiến lược mới, debug, hoặc chưa sẵn sàng trade thật.

━━ MARTINGALE ENABLED ━━━━━━━━━━━━━━━━━━━━━━━━━━
Làm gì:   Tăng stake sau mỗi lần thua theo thuật toán đã chọn.
Khi dùng: Khi có chiến lược rõ ràng và bankroll đủ chịu drawdown.
⚠ Chuỗi thua dài có thể dẫn đến mất vốn nhanh.

━━ PAPER MODE ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Làm gì:   Giao dịch ảo với bankroll giả lập ($1000 mặc định).
          Kết quả được lưu vào DB để phân tích sau.
Khi dùng: Backtest chiến lược trong điều kiện thị trường thật,
          không rủi ro vốn thật.

━━ MARTINGALE STRATEGY ━━━━━━━━━━━━━━━━━━━━━━━━━
CLASSIC:      Nhân đôi stake sau mỗi lần thua.
ANTI:         Nhân đôi sau mỗi lần thắng (ngược CLASSIC).
FIBONACCI:    Tăng stake theo dãy Fibonacci.
DALEMBERT:    Tăng/giảm 1 unit mỗi lần thắng/thua.
PAROLI:       Tăng khi thắng liên tiếp, reset khi thua.
OSCARS_GRIND: Tăng chậm khi thắng, giữ nguyên khi thua.
LABOUCHERE:   Dựa trên chuỗi số tùy chỉnh.
AUTO:         Tự động chọn chiến lược tối ưu theo điều kiện.
```

---

## Edge Cases

| Case | Xử lý |
|---|---|
| `control_config.yaml` bị corrupt (invalid YAML) | `yaml.safe_load` raise exception → propagate; user thấy lỗi khi startup |
| Key trong YAML không hợp lệ (ví dụ `risk_profile: UNKNOWN`) | `ControlProxy._load_persisted()` set vào `settings` — settings validation của pydantic sẽ catch |
| Disk full khi `save()` | Exception propagate tự nhiên — không silent fail |
| App crash giữa chừng chưa kịp save | Lần trước đã save thành công → state nhất quán |
| Help modal mở 2 lần | Check `dpg.does_item_exist("help_modal")` trước khi tạo |

---

## Implementation Order

1. `src/gui/models/config_store.py` — tạo mới `ControlConfigStore`
2. `src/gui/models/control_proxy.py` — inject store, add `_load_persisted`, `_persist`, update `set_*`
3. `src/gui/panels/control.py` — layout 2 cột, themes, tooltips, help modal, `_refresh_summary`
4. `.gitignore` — thêm `control_config.yaml`
