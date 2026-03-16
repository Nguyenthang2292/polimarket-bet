# An Quẻ — Local Builder Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Ngày:** 2026-03-16
**Mục tiêu:** Thay thế Playwright/website dependency trong bước An Quẻ bằng một module Python thuần, tính toán hoàn toàn offline. Website giữ nguyên vai trò **fallback** khi local builder lỗi, và làm **validator** để so sánh kết quả.

---

## Kiến trúc tổng thể

```
Input: HexagramInput(lines, moving, dt)
            │
            ▼
   ┌─────────────────┐
   │  LocalBuilder   │   ← ưu tiên
   │  (offline, <50ms│
   └────────┬────────┘
            │  Exception?
            ▼
   ┌─────────────────┐
   │ PlaywrightBuilder│  ← fallback
   │ (website scrape) │
   └─────────────────┘
            │
            ▼
      IChingResult
```

**Validation mode** (chạy song song cả hai, log diff):
```
LocalBuilder result ──┐
                      ├── compare() ──► diff_log.jsonl
PlaywrightBuilder ────┘
```

---

## Decision Log

| # | Quyết định | Lý do |
|---|---|---|
| 1 | **Không dùng RAG cho An Quẻ** | Bài toán deterministic — cùng input luôn cho cùng output |
| 2 | **Local-first + website fallback** | Loại bỏ rủi ro URL đổi/site sập; website làm validator |
| 3 | **`eacal` cho Tiết Khí + Lục Thập Hoa Giáp** | Phủ cả hai nhu cầu (Nguyệt lệnh + Nhật thần), offline, hỗ trợ tiếng Việt |
| 4 | **Nguyệt lệnh theo Solar Term Tiết** (không phải âm lịch) | Lục Hào dùng tháng theo Tiết (Lập Xuân → Tháng Dần), không phải tháng âm |
| 5 | **Nạp Chi: 8-trigram lookup** (không hardcode 64 quẻ) | Maintainable, dễ verify từng trigram riêng, không lỗi copy-paste |
| 6 | **Nạp Giáp algorithmically** từ trigram rules | Kiểm chứng được bằng công thức, không cần bảng 64 dòng |
| 7 | **Lục Thần: offset cycle** từ Nhật can | Code `CYCLE[(i + offset) % 6]` — không cần bảng riêng |
| 8 | **Phục Thần: thuần quẻ của cung** | Mỗi hào trong quẻ chính "ẩn" hào cùng vị trí từ thuần quẻ của cung đó |

---

## Thuật toán đầy đủ (Spec)

### A. Nạp Chi — Địa Chi cho 6 hào

**Quy tắc:** lower trigram → hào 1,2,3 | upper trigram → hào 4,5,6

```
NAP_CHI = {
  "kien":  ["ty",  "dan", "thin", "ngo",  "than", "tuat"],  # Yang, thuận
  "chan":  ["ty",  "dan", "thin", "ngo",  "than", "tuat"],  # Yang, thuận
  "kham":  ["dan", "thin","ngo",  "than", "tuat", "ty"  ],  # Yang, thuận
  "can":   ["thin","ngo", "than", "tuat", "ty",   "dan" ],  # Yang, thuận
  "ton":   ["suu", "hoi", "dau",  "mui",  "ti",   "mao" ],  # Yin,  nghịch
  "ly":    ["mao", "suu", "hoi",  "dau",  "mui",  "ti"  ],  # Yin,  nghịch
  "khon":  ["mui", "ti",  "mao",  "suu",  "hoi",  "dau" ],  # Yin,  nghịch
  "doai":  ["ti",  "mao", "suu",  "hoi",  "dau",  "mui" ],  # Yin,  nghịch
}
```

### B. Thiên Can — Can cho 6 hào

```
THIEN_CAN = {
  "kien":  ("giap",  "nham"),  # nội=Giáp, ngoại=Nhâm (khác nhau!)
  "chan":  ("canh",  "canh"),
  "kham":  ("mau",   "mau"),
  "can":   ("binh",  "binh"),
  "ton":   ("tan",   "tan"),
  "ly":    ("ky",    "ky"),
  "khon":  ("at",    "quy"),   # nội=Ất, ngoại=Quý (khác nhau!)
  "doai":  ("dinh",  "dinh"),
}
# Hào 1-3: dùng nội can; hào 4-6: dùng ngoại can
```

### C. Thế / Ứng — vị trí trong Bát Cung

```
# Vị trí trong cung → (Thế tại hào, Ứng tại hào)
THE_UNG = {
  0: (6, 3),  # bát thuần
  1: (1, 4),  # 1 thế
  2: (2, 5),  # 2 thế
  3: (3, 6),  # 3 thế
  4: (4, 1),  # 4 thế
  5: (5, 2),  # 5 thế
  6: (4, 1),  # du hồn
  7: (3, 6),  # quy hồn
}
```

### D. Lục Thân — từ quan hệ Ngũ Hành

```
# cung_element vs hao_element → luc_than
#   Cung sinh Hào → Phụ Mẫu
#   Hào sinh Cung → Tử Tôn
#   Cung khắc Hào → Thê Tài
#   Hào khắc Cung → Quan Quỷ
#   Cùng hành     → Huynh Đệ
```

Ngũ hành sinh: thuy→moc→hoa→tho→kim→thuy
Ngũ hành khắc: thuy→hoa→kim→moc→tho→thuy

### E. Lục Thần — offset cycle từ Nhật can

```
LUC_THAN_CYCLE = ["Thanh Long","Chu Tước","Câu Trần","Đằng Xà","Bạch Hổ","Huyền Vũ"]

LUC_THAN_OFFSET = {
  "giap": 0, "at": 0,
  "binh": 1, "dinh": 1,
  "mau":  2,
  "ky":   3,
  "canh": 4, "tan": 4,
  "nham": 5, "quy": 5,
}
# Lục thần tại hào i (1-indexed) = CYCLE[(i - 1 + offset) % 6]
```

### F. Phục Thần — từ thuần quẻ của cung

```
phuc_than[hao_i] = thuan_que[hao_i]   # Can Chi + Lục Thân tại vị trí đó
```

Thuần quẻ = tính từ bảng NAP_CHI với cùng trigram cho cả lower và upper.

---

## Cấu trúc file mới

```
src/iching/core/
├── tables.py              # Task 2 — tất cả lookup tables (constants only)
├── calendar_resolver.py   # Task 3 — Nhật thần + Nguyệt lệnh via eacal
├── hexagram_builder.py    # Task 4 — thuật toán An Quẻ chính
├── local_builder.py       # Task 5 — public interface
└── (playwright_automation.py)  # Task 6 — sửa để dùng local-first

tests/iching/core/
├── test_tables.py         # Task 7a
├── test_calendar_resolver.py  # Task 7b
├── test_hexagram_builder.py   # Task 7c
└── test_local_builder.py      # Task 7d

scripts/
└── validate_vs_website.py     # Task 8 — diff checker
```

---

## ✅ Task 1: Thêm `eacal` vào dependencies

**Files:**
- Modify: `pyproject.toml`

**Step 1: Thêm dependency**

Trong phần `[project] dependencies` (hoặc `[tool.poetry.dependencies]`), thêm:
```toml
eacal = ">=0.4"
```

**Step 2: Install**
```bash
pip install eacal
```

**Step 3: Smoke test**
```python
import eacal
c = eacal.EACal(language="vi")
terms = c.get_annual_solar_terms(2026)
print(terms[0])  # phải in ra Tiểu Hàn hoặc Đại Hàn tháng 1
```

---

## ✅ Task 2: Tạo `src/iching/core/tables.py`

**Mục đích:** Toàn bộ lookup tables — constants only, không logic.

**File:** `src/iching/core/tables.py`

```python
"""
Lookup tables cho An Quẻ (Lục Hào Nạp Giáp system — Jing Fang 京房).
Tất cả là constants, không có business logic.
"""
from __future__ import annotations

# ── Trigram codes (dùng xuyên suốt) ────────────────────────────
# bits: line6..line1 (top to bottom), 1=yang 0=yin
TRIGRAM_BITS: dict[str, int] = {
    "kien": 0b111,  # Kiền  ☰
    "doai": 0b011,  # Đoài  ☱
    "ly":   0b101,  # Ly    ☲
    "chan":  0b001,  # Chấn  ☳
    "ton":  0b110,  # Tốn   ☴
    "kham": 0b010,  # Khảm  ☵
    "can":  0b100,  # Cấn   ☶
    "khon": 0b000,  # Khôn  ☷
}
BITS_TO_TRIGRAM: dict[int, str] = {v: k for k, v in TRIGRAM_BITS.items()}

# ── Ngũ Hành của mỗi cung ───────────────────────────────────────
TRIGRAM_NGU_HANH: dict[str, str] = {
    "kien": "kim", "doai": "kim",
    "ly":   "hoa", "chan": "moc",
    "ton":  "moc", "kham": "thuy",
    "can":  "tho", "khon": "tho",
}

# ── Nạp Chi: Địa Chi cho 6 hào ──────────────────────────────────
# lower_trigram → [chi_hao1, chi_hao2, chi_hao3]
# upper_trigram → [chi_hao4, chi_hao5, chi_hao6]
NAP_CHI: dict[str, list[str]] = {
    "kien":  ["ty",   "dan",  "thin", "ngo",  "than", "tuat"],
    "chan":  ["ty",   "dan",  "thin", "ngo",  "than", "tuat"],
    "kham":  ["dan",  "thin", "ngo",  "than", "tuat", "ty"  ],
    "can":   ["thin", "ngo",  "than", "tuat", "ty",   "dan" ],
    "ton":   ["suu",  "hoi",  "dau",  "mui",  "ti",   "mao" ],
    "ly":    ["mao",  "suu",  "hoi",  "dau",  "mui",  "ti"  ],
    "khon":  ["mui",  "ti",   "mao",  "suu",  "hoi",  "dau" ],
    "doai":  ["ti",   "mao",  "suu",  "hoi",  "dau",  "mui" ],
}

# ── Thiên Can cho từng trigram (nội_can, ngoại_can) ─────────────
THIEN_CAN: dict[str, tuple[str, str]] = {
    "kien":  ("giap",  "nham"),   # Kiền: Giáp nội, Nhâm ngoại
    "chan":  ("canh",  "canh"),
    "kham":  ("mau",   "mau"),
    "can":   ("binh",  "binh"),
    "ton":   ("tan",   "tan"),
    "ly":    ("ky",    "ky"),
    "khon":  ("at",    "quy"),    # Khôn: Ất nội, Quý ngoại
    "doai":  ("dinh",  "dinh"),
}

# ── Thế / Ứng theo vị trí trong Bát Cung ───────────────────────
# palace_pos (0-7) → (the_hao, ung_hao)
THE_UNG: dict[int, tuple[int, int]] = {
    0: (6, 3),   # bát thuần
    1: (1, 4),   # 1 thế
    2: (2, 5),   # 2 thế
    3: (3, 6),   # 3 thế
    4: (4, 1),   # 4 thế
    5: (5, 2),   # 5 thế
    6: (4, 1),   # du hồn
    7: (3, 6),   # quy hồn
}

# ── Lục Thần cycle + offset theo Nhật can ───────────────────────
LUC_THAN_CYCLE: list[str] = [
    "Thanh Long", "Chu Tước", "Câu Trần",
    "Đằng Xà",   "Bạch Hổ",  "Huyền Vũ",
]
LUC_THAN_OFFSET: dict[str, int] = {
    "giap": 0, "at": 0,
    "binh": 1, "dinh": 1,
    "mau":  2,
    "ky":   3,
    "canh": 4, "tan": 4,
    "nham": 5, "quy": 5,
}

# ── Ngũ Hành của từng Địa Chi ───────────────────────────────────
CHI_NGU_HANH: dict[str, str] = {
    "ty": "thuy", "suu": "tho",  "dan": "moc",  "mao": "moc",
    "thin":"tho", "ti":  "hoa",  "ngo": "hoa",  "mui": "tho",
    "than":"kim", "dau": "kim",  "tuat":"tho",  "hoi": "thuy",
}

# ── Ngũ Hành của từng Thiên Can ─────────────────────────────────
CAN_NGU_HANH: dict[str, str] = {
    "giap":"moc", "at": "moc",
    "binh":"hoa", "dinh":"hoa",
    "mau": "tho", "ky":  "tho",
    "canh":"kim", "tan": "kim",
    "nham":"thuy","quy": "thuy",
}

# ── Tên đầy đủ của Địa Chi (hiển thị) ──────────────────────────
CHI_DISPLAY: dict[str, str] = {
    "ty":"Tý","suu":"Sửu","dan":"Dần","mao":"Mão",
    "thin":"Thìn","ti":"Tị","ngo":"Ngọ","mui":"Mùi",
    "than":"Thân","dau":"Dậu","tuat":"Tuất","hoi":"Hợi",
}

# ── Tên đầy đủ của Thiên Can (hiển thị) ────────────────────────
CAN_DISPLAY: dict[str, str] = {
    "giap":"Giáp","at":"Ất","binh":"Bính","dinh":"Đinh",
    "mau":"Mậu","ky":"Kỷ","canh":"Canh","tan":"Tân",
    "nham":"Nhâm","quy":"Quý",
}

# ── Tên đầy đủ của Ngũ Hành (hiển thị) ─────────────────────────
NGU_HANH_DISPLAY: dict[str, str] = {
    "thuy":"Thủy","hoa":"Hỏa","moc":"Mộc","kim":"Kim","tho":"Thổ",
}

# ── Quan hệ Ngũ Hành sinh ───────────────────────────────────────
SINH: dict[str, str] = {
    "thuy":"moc","moc":"hoa","hoa":"tho","tho":"kim","kim":"thuy",
}
# ── Quan hệ Ngũ Hành khắc ──────────────────────────────────────
KHAC: dict[str, str] = {
    "thuy":"hoa","hoa":"kim","kim":"moc","moc":"tho","tho":"thuy",
}
```

---

## ✅ Task 3: Tạo `src/iching/core/calendar_resolver.py`

**Mục đích:** Lấy Nhật thần (Can Chi ngày) và Nguyệt lệnh (tháng theo Tiết Khí) từ `eacal`.

**File:** `src/iching/core/calendar_resolver.py`

```python
"""
Resolver cho Nhật thần và Nguyệt lệnh dùng thư viện eacal.

Nhật thần: Can Chi của ngày bói (vòng lục thập hoa giáp).
Nguyệt lệnh: Địa chi của tháng theo Tiết Khí (Solar Term tháng),
             KHÔNG phải tháng âm lịch.

Tiết (奇数 solar terms) quyết định đầu tháng:
  Lập Xuân → Tháng Dần, Kinh Trập → Tháng Mão, ...
"""
from __future__ import annotations

from datetime import date, datetime, timezone
import zoneinfo

# TODO: implement using eacal
# eacal.EACal(language="vi").get_sexagenary_day(dt) → (can_code, chi_code)
# eacal.EACal(language="vi").get_solar_term_month(dt) → chi_code (tháng Tiết Khí)

VIETNAM_TZ = zoneinfo.ZoneInfo("Asia/Ho_Chi_Minh")

# Mapping Tiết (奇数 solar term index 0,2,4,6,...) → Địa chi tháng
# eacal trả về 24 tiết khí theo thứ tự, index chẵn là "Tiết"
TIET_TO_THANG: dict[str, str] = {
    "Tiểu Hàn":   "suu",   # Tháng Sửu (tháng 1 âm)
    "Lập Xuân":   "dan",   # Tháng Dần (tháng 2)
    "Kinh Trập":  "mao",   # Tháng Mão (tháng 3)
    "Thanh Minh": "thin",  # Tháng Thìn (tháng 4)
    "Lập Hạ":     "ti",    # Tháng Tị (tháng 5)
    "Mang Chủng": "ngo",   # Tháng Ngọ (tháng 6)
    "Tiểu Thử":   "mui",   # Tháng Mùi (tháng 7)
    "Lập Thu":    "than",  # Tháng Thân (tháng 8)
    "Bạch Lộ":    "dau",   # Tháng Dậu (tháng 9)
    "Hàn Lộ":     "tuat",  # Tháng Tuất (tháng 10)
    "Lập Đông":   "hoi",   # Tháng Hợi (tháng 11)
    "Đại Tuyết":  "ty",    # Tháng Tý (tháng 12)
}


def resolve(dt: datetime | None = None) -> tuple[str, str, str, str]:
    """
    Trả về (nhat_than_can, nhat_than_chi, nguyet_lenh_chi, nhat_than_display)

    nhat_than_display: "Giáp-Tý" format dùng cho IChingResult.nhat_than
    nguyet_lenh_display: "Tý-Thủy" format dùng cho IChingResult.nguyet_lenh
    """
    # TODO: implement with eacal
    raise NotImplementedError("Implement using eacal library")
```

**Contribution Request:** Đây là điểm bạn cần đóng góp ~10 dòng logic thực. Implement hàm `resolve()` bằng `eacal`:

```python
# Gợi ý cấu trúc:
import eacal
c = eacal.EACal(language="vi")

# Lấy Can Chi ngày:
day_sexagenary = c.get_sexagenary_day(dt)   # trả về gì? → cần xem docs

# Lấy Tiết Khí hiện tại (để xác định tháng):
current_term = c.get_current_solar_term(dt)  # → tên Tiết đang trong khoảng
# Nguyệt lệnh = TIET_TO_THANG[tên tiết trước đó (Tiết, không phải Trung Khí)]
```

> **Lưu ý quan trọng:** Nguyệt lệnh đổi khi vượt qua *Tiết* (奇数), KHÔNG phải Trung khí (偶数). Ví dụ: đang ở giữa Lập Xuân và Kinh Trập → Nguyệt lệnh = Dần.

---

## ✅ Task 4: Tạo `src/iching/core/hexagram_builder.py`

**Mục đích:** Thuật toán An Quẻ chính. Input là 6 lines + Nhật can/chi. Output là `IChingResult`.

**File:** `src/iching/core/hexagram_builder.py`

```python
"""
Thuật toán An Quẻ (Lập Quẻ) thuần Python.

Pipeline:
  1. Xác định lower/upper trigram từ 6 lines
  2. Xác định palace (cung) và vị trí trong palace
  3. Nạp Chi → Địa Chi 6 hào
  4. Thiên Can → Can 6 hào
  5. Tính Thế/Ứng từ palace position
  6. Tính Lục Thân cho từng hào
  7. Tính Lục Thần cho từng hào
  8. Tính Phục Thần (từ thuần quẻ của cung)
  9. Assemble IChingResult
"""
from __future__ import annotations

from dataclasses import dataclass
from src.iching.core.data_models import HaoInfo, IChingResult
from src.iching.core.tables import (
    BITS_TO_TRIGRAM, NAP_CHI, THIEN_CAN, THE_UNG,
    LUC_THAN_CYCLE, LUC_THAN_OFFSET,
    CHI_NGU_HANH, CAN_NGU_HANH, SINH, KHAC,
    CHI_DISPLAY, CAN_DISPLAY, NGU_HANH_DISPLAY,
    TRIGRAM_BITS, TRIGRAM_NGU_HANH,
)


@dataclass
class HexagramInput:
    """Input chuẩn cho LocalBuilder."""
    lines: list[int]     # 6 phần tử, index 0=hào 1 (dưới cùng), 1=yang 0=yin
    moving: list[bool]   # True = hào động, len=6
    nhat_can: str        # code can ngày: "giap","at",...
    nhat_chi: str        # code chi ngày: "ty","suu",...
    nguyet_chi: str      # code chi tháng tiết khí: "ty","suu",...


def build(inp: HexagramInput) -> IChingResult:
    """
    Tính toán IChingResult từ HexagramInput.
    Raises ValueError nếu input không hợp lệ.
    """
    _validate(inp)

    # ── 1. Xác định trigram ─────────────────────────────────────
    lower_bits = (inp.lines[2] << 2) | (inp.lines[1] << 1) | inp.lines[0]
    upper_bits = (inp.lines[5] << 2) | (inp.lines[4] << 1) | inp.lines[3]
    lower_tg = BITS_TO_TRIGRAM[lower_bits]
    upper_tg = BITS_TO_TRIGRAM[upper_bits]

    # ── 2. Xác định palace và palace position ───────────────────
    palace_tg, palace_pos = _find_palace_position(inp.lines)

    # ── 3 & 4. Nạp Chi + Thiên Can ─────────────────────────────
    di_chi = NAP_CHI[lower_tg][:3] + NAP_CHI[upper_tg][3:]
    can_noi, can_ngoai = THIEN_CAN[lower_tg][0], THIEN_CAN[upper_tg][1]
    thien_can = [can_noi] * 3 + [can_ngoai] * 3

    # ── 5. Thế / Ứng ────────────────────────────────────────────
    the_hao, ung_hao = THE_UNG[palace_pos]

    # ── 6. Lục Thân ─────────────────────────────────────────────
    cung_ngu_hanh = TRIGRAM_NGU_HANH[palace_tg]
    luc_than_list = [_calc_luc_than(cung_ngu_hanh, CHI_NGU_HANH[chi])
                     for chi in di_chi]

    # ── 7. Lục Thần (chỉ cho quẻ phải) ─────────────────────────
    offset = LUC_THAN_OFFSET[inp.nhat_can]
    luc_than_shen = [LUC_THAN_CYCLE[(i + offset) % 6] for i in range(6)]

    # ── 8. Phục Thần (từ thuần quẻ) ─────────────────────────────
    thuan_chi = NAP_CHI[palace_tg]
    thuan_can_noi, thuan_can_ngoai = THIEN_CAN[palace_tg]
    thuan_can = [thuan_can_noi] * 3 + [thuan_can_ngoai] * 3
    thuan_luc_than = [_calc_luc_than(cung_ngu_hanh, CHI_NGU_HANH[chi])
                      for chi in thuan_chi]

    # ── 9. Assemble IChingResult ────────────────────────────────
    que_phai = [
        HaoInfo(
            hao=i + 1,
            luc_than=luc_than_list[i],
            can_chi=_can_chi_str(thien_can[i], di_chi[i]),
            luc_thu=luc_than_shen[i],
            is_dong=inp.moving[i],
            phuc_than=None,
        )
        for i in range(6)
    ]

    que_trai = [
        HaoInfo(
            hao=i + 1,
            luc_than=thuan_luc_than[i],
            can_chi=_can_chi_str(thuan_can[i], thuan_chi[i]),
            luc_thu=None,
            is_dong=False,
            phuc_than=_can_chi_str(thuan_can[i], thuan_chi[i]),
        )
        for i in range(6)
    ]

    nhat_than_str = (
        f"{CAN_DISPLAY[inp.nhat_can]}-"
        f"{NGU_HANH_DISPLAY[CAN_NGU_HANH[inp.nhat_can]]}"
    )
    nhat_chi_ngu_hanh = CHI_NGU_HANH[inp.nhat_chi]
    nhat_than_full = f"{CHI_DISPLAY[inp.nhat_chi]}-{NGU_HANH_DISPLAY[nhat_chi_ngu_hanh]}"

    nguyet_ngu_hanh = CHI_NGU_HANH[inp.nguyet_chi]
    nguyet_lenh_str = f"{CHI_DISPLAY[inp.nguyet_chi]}-{NGU_HANH_DISPLAY[nguyet_ngu_hanh]}"

    return IChingResult(
        nhat_than=nhat_than_full,
        nguyet_lenh=nguyet_lenh_str,
        que_trai=que_trai,
        que_phai=que_phai,
        the_vi_tri=the_hao,
        ung_vi_tri=ung_hao,
        tk_vi_tri=None,  # Tiết Khí marker — extend later
    )


# ── Helpers ─────────────────────────────────────────────────────

def _validate(inp: HexagramInput) -> None:
    if len(inp.lines) != 6 or any(v not in (0, 1) for v in inp.lines):
        raise ValueError("lines phải là list 6 phần tử gồm 0/1")
    if len(inp.moving) != 6:
        raise ValueError("moving phải có đúng 6 phần tử")


def _find_palace_position(lines: list[int]) -> tuple[str, int]:
    """
    Xác định palace trigram và vị trí (0-7) trong Bát Cung.
    Thuật toán Jing Fang: khởi đầu từ thuần quẻ, flip từng line.
    """
    # TODO: implement Bát Cung algorithm
    # Gợi ý: pure hexagram của cung = upper == lower trigram
    # Vị trí 0: bits == pure; 1: flip line1; 2: flip lines1,2; ...
    # Position 6 (du hồn): flip line4 của position5
    # Position 7 (quy hồn): lấy lower của pure làm cả hai trigram
    raise NotImplementedError("Implement _find_palace_position")


def _calc_luc_than(cung_nh: str, hao_nh: str) -> str:
    """Tính Lục Thân từ ngũ hành cung và ngũ hành hào."""
    if hao_nh == cung_nh:
        return "Huynh Đệ"
    if SINH.get(hao_nh) == cung_nh:
        return "Phụ Mẫu"
    if SINH.get(cung_nh) == hao_nh:
        return "Tử Tôn"
    if KHAC.get(cung_nh) == hao_nh:
        return "Thê Tài"
    if KHAC.get(hao_nh) == cung_nh:
        return "Quan Quỷ"
    raise ValueError(f"Không xác định được Lục Thân: cung={cung_nh}, hao={hao_nh}")


def _can_chi_str(can: str, chi: str) -> str:
    """Tạo string Can-Chi-NgũHành: vd 'Giáp-Tý-Thủy'."""
    ngu_hanh = CHI_NGU_HANH[chi]
    return f"{CAN_DISPLAY[can]}-{CHI_DISPLAY[chi]}-{NGU_HANH_DISPLAY[ngu_hanh]}"
```

**Contribution Request — `_find_palace_position`:**

Đây là hàm logic phức tạp nhất. Bạn implement ~15 dòng theo Jing Fang Bát Cung rules:

```python
def _find_palace_position(lines: list[int]) -> tuple[str, int]:
    # Gợi ý bước 1: xác định upper và lower trigram từ lines
    # Gợi ý bước 2: nếu upper == lower → đây là bát thuần (pos=0)
    # Gợi ý bước 3: thử flip từng line từ bát thuần để tìm match:
    #   pos1: flip line[0] của bát thuần
    #   pos2: flip lines[0,1]
    #   pos3: flip lines[0,1,2]
    #   pos4: flip lines[0,1,2,3]
    #   pos5: flip lines[0,1,2,3,4]
    #   pos6 (du hồn): từ pos5, flip line[3] back
    #   pos7 (quy hồn): lấy lower trigram của cung làm cả 6 lines (thuần)
    # Gợi ý bước 4: lặp qua 8 cung, mỗi cung tạo 8 hexagram, tìm match
    pass
```

---

## ✅ Task 5: Tạo `src/iching/core/local_builder.py`

**Mục đích:** Public interface — nhận input từ CLI, gọi calendar_resolver + hexagram_builder.

**File:** `src/iching/core/local_builder.py`

```python
"""
Public interface cho An Quẻ local.
Gọi calendar_resolver để lấy Nhật thần/Nguyệt lệnh,
sau đó gọi hexagram_builder.build() để tính IChingResult.
"""
from __future__ import annotations

from datetime import datetime
from src.iching.core.calendar_resolver import resolve
from src.iching.core.hexagram_builder import HexagramInput, build
from src.iching.core.data_models import IChingResult


def an_que(
    lines: list[int],
    moving: list[bool],
    dt: datetime | None = None,
) -> IChingResult:
    """
    Lập quẻ offline.

    Args:
        lines:  6 phần tử [0|1], index 0 = hào 1 (dưới), 1=yang 0=yin
        moving: 6 bool, True = hào động
        dt:     datetime bói (None = now, múi giờ Việt Nam)

    Returns:
        IChingResult đầy đủ
    """
    nhat_can, nhat_chi, nguyet_chi, _ = resolve(dt)
    inp = HexagramInput(
        lines=lines,
        moving=moving,
        nhat_can=nhat_can,
        nhat_chi=nhat_chi,
        nguyet_chi=nguyet_chi,
    )
    return build(inp)
```

---

## ✅ Task 6: Sửa pipeline — Local-first + Playwright fallback

**File:** `src/iching/core/playwright_automation.py` (hoặc file orchestrator hiện có)

Thêm wrapper:

```python
async def get_iching_result(
    lines: list[int],
    moving: list[bool],
    dt: datetime | None = None,
    *,
    validate: bool = False,
) -> IChingResult:
    """
    Local-first với Playwright fallback.

    validate=True: chạy cả hai, log diff ra stderr, trả về local result.
    """
    from src.iching.core.local_builder import an_que
    import logging

    try:
        local_result = an_que(lines, moving, dt)
        if validate:
            try:
                web_result = await _playwright_build(lines, moving)
                _log_diff(local_result, web_result)
            except Exception as e:
                logging.warning(f"Validation skipped: {e}")
        return local_result
    except Exception as e:
        logging.warning(f"LocalBuilder failed ({e}), falling back to Playwright")
        return await _playwright_build(lines, moving)
```

---

## ✅ Task 7: Tests

### 7a — `tests/iching/core/test_tables.py`

```python
def test_nap_chi_kien_yang_forward():
    """Kiền yang: Tý → Dần → Thìn → Ngọ → Thân → Tuất"""
    from src.iching.core.tables import NAP_CHI
    assert NAP_CHI["kien"] == ["ty","dan","thin","ngo","than","tuat"]

def test_nap_chi_khon_yin_reverse():
    """Khôn yin: Mùi → Tị → Mão → Sửu → Hợi → Dậu"""
    from src.iching.core.tables import NAP_CHI
    assert NAP_CHI["khon"] == ["mui","ti","mao","suu","hoi","dau"]

def test_thien_can_kien_noi_ngoai_differ():
    from src.iching.core.tables import THIEN_CAN
    noi, ngoai = THIEN_CAN["kien"]
    assert noi == "giap" and ngoai == "nham"

def test_the_ung_bat_thuan():
    from src.iching.core.tables import THE_UNG
    assert THE_UNG[0] == (6, 3)

def test_luc_than_offset_giap_at_same():
    from src.iching.core.tables import LUC_THAN_OFFSET
    assert LUC_THAN_OFFSET["giap"] == LUC_THAN_OFFSET["at"] == 0

def test_bits_to_trigram_roundtrip():
    from src.iching.core.tables import TRIGRAM_BITS, BITS_TO_TRIGRAM
    for name, bits in TRIGRAM_BITS.items():
        assert BITS_TO_TRIGRAM[bits] == name
```

### 7b — `tests/iching/core/test_hexagram_builder.py`

```python
def test_luc_than_huynh_de():
    from src.iching.core.hexagram_builder import _calc_luc_than
    assert _calc_luc_than("kim", "kim") == "Huynh Đệ"

def test_luc_than_phu_mau_hao_sinh_cung():
    # Kim sinh Thủy → Thủy hào, Kim cung → Phụ Mẫu (hào sinh cung)
    from src.iching.core.hexagram_builder import _calc_luc_than
    assert _calc_luc_than("thuy", "kim") == "Phụ Mẫu"

def test_luc_than_quan_quy():
    # Hỏa khắc Kim → Hỏa hào, Kim cung → Quan Quỷ
    from src.iching.core.hexagram_builder import _calc_luc_than
    assert _calc_luc_than("kim", "hoa") == "Quan Quỷ"

def test_build_kien_thuan_the_ung():
    """Quẻ Kiền thuần → Thế hào 6, Ứng hào 3."""
    from src.iching.core.hexagram_builder import build, HexagramInput
    result = build(HexagramInput(
        lines=[1,1,1,1,1,1], moving=[False]*6,
        nhat_can="giap", nhat_chi="ty", nguyet_chi="dan"
    ))
    assert result.the_vi_tri == 6
    assert result.ung_vi_tri == 3

def test_build_kien_thuan_nap_chi_hao1():
    """Kiền thuần hào 1 = Tý."""
    from src.iching.core.hexagram_builder import build, HexagramInput
    result = build(HexagramInput(
        lines=[1,1,1,1,1,1], moving=[False]*6,
        nhat_can="giap", nhat_chi="ty", nguyet_chi="dan"
    ))
    assert "Tý" in result.que_phai[0].can_chi

def test_luc_than_shen_giap_day():
    """Ngày Giáp: hào 1 = Thanh Long."""
    from src.iching.core.hexagram_builder import build, HexagramInput
    result = build(HexagramInput(
        lines=[1,1,1,1,1,1], moving=[False]*6,
        nhat_can="giap", nhat_chi="ty", nguyet_chi="dan"
    ))
    assert result.que_phai[0].luc_thu == "Thanh Long"
    assert result.que_phai[5].luc_thu == "Huyền Vũ"
```

### 7c — `tests/iching/core/test_calendar_resolver.py`

```python
from datetime import datetime
import pytest

def test_resolve_returns_four_strings():
    from src.iching.core.calendar_resolver import resolve
    result = resolve(datetime(2026, 3, 16))
    assert len(result) == 4
    assert all(isinstance(s, str) for s in result)

def test_nguyet_lenh_thang_mao_march():
    """Ngày 16/3/2026 đang trong tháng Mão (Kinh Trập đã qua, chưa tới Thanh Minh)."""
    from src.iching.core.calendar_resolver import resolve
    _, _, nguyet_chi, _ = resolve(datetime(2026, 3, 16))
    assert nguyet_chi == "mao"
```

---

## ✅ Task 8: Script validation

**File:** `scripts/validate_vs_website.py`

```python
"""
So sánh kết quả LocalBuilder vs Playwright website.
Chạy: python scripts/validate_vs_website.py
Output: in diff ra stdout, ghi diff_log.jsonl
"""
# TODO: implement
# 1. Định nghĩa test cases (lines + moving)
# 2. Gọi an_que() và playwright cho từng case
# 3. So sánh từng field của IChingResult
# 4. Ghi log nếu có diff
```

---

## Rủi ro và Giải pháp

| Rủi ro | Mức độ | Giải pháp |
|---|---|---|
| `_find_palace_position` sai với du hồn/quy hồn | Cao | Test cases với website làm ground truth |
| `eacal` tính sai múi giờ → sai Nhật thần | Trung | Force UTC+7 trong resolve(), test ngày đổi lúc 23h-1h |
| Nguyệt lệnh đổi sai thời điểm (dùng Trung khí thay vì Tiết) | Trung | Unit test ngày sát Tiết Khí |
| Tên display không khớp format website | Thấp | Normalize string trong diff checker |

---

## Thứ tự implement

```
Task 1 (pip install eacal)
    → Task 2 (tables.py)       [no deps]
    → Task 3 (calendar)        [deps: eacal]
    → Task 4 (hexagram_builder)[deps: tables]
    → Task 5 (local_builder)   [deps: 3,4]
    → Task 6 (pipeline)        [deps: 5]
    → Task 7 (tests)           [run after each task]
    → Task 8 (validate script) [deps: 5,6]
```

**Priority:** Task 2 → Task 4 (tables + builder core logic) là critical path. Task 3 (calendar) có thể mock trong tests để unblock Task 4.
