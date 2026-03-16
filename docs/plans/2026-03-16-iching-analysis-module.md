# I Ching Analysis Module Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add 5 analysis features to An Quẻ: Tuần Không, Lục Xung, Lục Hợp, Phản/Phục Ngâm, Du Hồn/Quy Hồn, with Lục Thứ for quẻ trái, displayed in the GUI.

**Architecture:** New `analysis.py` with pure functions (only imports `tables.py`); `hexagram_builder.py` calls analysis post-build; `IChingResult` gains 7 Optional label fields. No circular imports.

**Tech Stack:** Python dataclasses, pytest, dearpygui (GUI)

---

## Context

- `src/iching/core/tables.py` — lookup constants (no business logic)
- `src/iching/core/data_models.py` — `HaoInfo`, `IChingResult` frozen dataclasses
- `src/iching/core/hexagram_builder.py` — `build(HexagramInput) -> IChingResult`
- `src/iching/core/local_builder.py` — public `an_que()`, calls `build()`
- `scripts/test_an_que.py` — dearpygui GUI for manual testing
- `tests/iching/core/` — existing pytest tests

Run tests: `pytest tests/iching/core/ -v`

---

## ✅ Task 1: Add lookup tables to `tables.py`

**Files:**
- Modify: `src/iching/core/tables.py`
- Test: `tests/iching/core/test_tables.py`

### Step 1: Write failing test

```python
# tests/iching/core/test_tables.py  (add to existing file)
from src.iching.core.tables import CAN_ORDER, CHI_ORDER, LUC_HOP, LUC_XUNG


def test_chi_order_length() -> None:
    assert len(CHI_ORDER) == 12
    assert CHI_ORDER[0] == "ty"
    assert CHI_ORDER[11] == "hoi"


def test_can_order_length() -> None:
    assert len(CAN_ORDER) == 10
    assert CAN_ORDER[0] == "giap"
    assert CAN_ORDER[9] == "quy"


def test_luc_xung_symmetric() -> None:
    for a, b in LUC_XUNG.items():
        assert LUC_XUNG[b] == a, f"LUC_XUNG not symmetric for {a}-{b}"


def test_luc_hop_symmetric() -> None:
    for a, b in LUC_HOP.items():
        assert LUC_HOP[b] == a, f"LUC_HOP not symmetric for {a}-{b}"


def test_luc_xung_ty_ngo() -> None:
    assert LUC_XUNG["ty"] == "ngo"
    assert LUC_XUNG["ngo"] == "ty"


def test_luc_hop_ty_suu() -> None:
    assert LUC_HOP["ty"] == "suu"
    assert LUC_HOP["suu"] == "ty"
```

### Step 2: Run test to verify it fails

```
pytest tests/iching/core/test_tables.py::test_chi_order_length -v
```
Expected: FAIL with `ImportError: cannot import name 'CHI_ORDER'`

### Step 3: Add the three constants to `tables.py`

Append at the end of `src/iching/core/tables.py`:

```python
CHI_ORDER: list[str] = [
    "ty", "suu", "dan", "mao", "thin", "ti",
    "ngo", "mui", "than", "dau", "tuat", "hoi",
]

CAN_ORDER: list[str] = [
    "giap", "at", "binh", "dinh", "mau",
    "ky", "canh", "tan", "nham", "quy",
]

LUC_XUNG: dict[str, str] = {
    "ty": "ngo", "ngo": "ty",
    "suu": "mui", "mui": "suu",
    "dan": "than", "than": "dan",
    "mao": "dau", "dau": "mao",
    "thin": "tuat", "tuat": "thin",
    "ti": "hoi", "hoi": "ti",
}

LUC_HOP: dict[str, str] = {
    "ty": "suu", "suu": "ty",
    "dan": "hoi", "hoi": "dan",
    "mao": "tuat", "tuat": "mao",
    "thin": "dau", "dau": "thin",
    "ti": "than", "than": "ti",
    "ngo": "mui", "mui": "ngo",
}
```

### Step 4: Run tests to verify they pass

```
pytest tests/iching/core/test_tables.py -v
```
Expected: all new tests PASS

### Step 5: Commit

```bash
git add src/iching/core/tables.py tests/iching/core/test_tables.py
git commit -m "feat: add CHI_ORDER, CAN_ORDER, LUC_XUNG, LUC_HOP to tables"
```

---

## ✅ Task 2: Add 7 Optional fields to `IChingResult`

**Files:**
- Modify: `src/iching/core/data_models.py`
- Test: `tests/iching/core/test_data_models.py` *(create new)*

### Step 1: Write failing test

```python
# tests/iching/core/test_data_models.py  (NEW file)
from src.iching.core.data_models import HaoInfo, IChingResult

_HAOS = [HaoInfo(hao=i, luc_than="Huynh Đệ", can_chi="Giáp-Tý-Thủy") for i in range(1, 7)]


def test_ichingresult_new_fields_default_none() -> None:
    r = IChingResult(
        nhat_than="Tý-Thủy",
        nguyet_lenh="Dần-Mộc",
        que_trai=_HAOS,
        que_phai=_HAOS,
        the_vi_tri=6,
        ung_vi_tri=3,
    )
    assert r.que_phai_cung_label is None
    assert r.que_trai_cung_label is None
    assert r.que_phai_xung_label is None
    assert r.que_trai_xung_label is None
    assert r.que_phai_hop_label is None
    assert r.que_trai_hop_label is None
    assert r.ngan_label is None


def test_ichingresult_new_fields_set() -> None:
    r = IChingResult(
        nhat_than="Tý-Thủy",
        nguyet_lenh="Dần-Mộc",
        que_trai=_HAOS,
        que_phai=_HAOS,
        the_vi_tri=6,
        ung_vi_tri=3,
        que_phai_cung_label="Du Hồn",
        que_trai_cung_label="Quy Hồn",
        que_phai_xung_label="Lục Xung",
        ngan_label="Phản Ngâm",
    )
    assert r.que_phai_cung_label == "Du Hồn"
    assert r.que_trai_cung_label == "Quy Hồn"
    assert r.que_phai_xung_label == "Lục Xung"
    assert r.ngan_label == "Phản Ngâm"
```

### Step 2: Run test to verify it fails

```
pytest tests/iching/core/test_data_models.py -v
```
Expected: FAIL with `TypeError: __init__() got an unexpected keyword argument 'que_phai_cung_label'`

### Step 3: Add 7 fields to `IChingResult`

In `src/iching/core/data_models.py`, after `tk_vi_tri: Optional[List[int]] = None`, add:

```python
    que_phai_cung_label: Optional[str] = None  # "Du Hồn" | "Quy Hồn" | None
    que_trai_cung_label: Optional[str] = None  # "Du Hồn" | "Quy Hồn" | None
    que_phai_xung_label: Optional[str] = None  # "Lục Xung" | None
    que_trai_xung_label: Optional[str] = None  # "Lục Xung" | None
    que_phai_hop_label:  Optional[str] = None  # "Lục Hợp" | None
    que_trai_hop_label:  Optional[str] = None  # "Lục Hợp" | None
    ngan_label:          Optional[str] = None  # "Phản Ngâm" | "Phục Ngâm" | None
```

Also update `to_dict()` to include these fields. After `"tk_vi_tri": self.tk_vi_tri,`, add:

```python
            "que_phai_cung_label": self.que_phai_cung_label,
            "que_trai_cung_label": self.que_trai_cung_label,
            "que_phai_xung_label": self.que_phai_xung_label,
            "que_trai_xung_label": self.que_trai_xung_label,
            "que_phai_hop_label":  self.que_phai_hop_label,
            "que_trai_hop_label":  self.que_trai_hop_label,
            "ngan_label":          self.ngan_label,
```

### Step 4: Run tests to verify they pass

```
pytest tests/iching/core/test_data_models.py -v
```
Expected: all tests PASS

### Step 5: Commit

```bash
git add src/iching/core/data_models.py tests/iching/core/test_data_models.py
git commit -m "feat: add 7 Optional label fields to IChingResult"
```

---

## ✅ Task 3: Create `analysis.py` with pure functions

**Files:**
- Create: `src/iching/core/analysis.py`
- Create: `tests/iching/core/test_analysis.py`

### Step 1: Write failing tests

```python
# tests/iching/core/test_analysis.py  (NEW file)
from src.iching.core.analysis import (
    calc_ngan_label,
    calc_tuan_khong,
    cung_label,
    is_luc_hop,
    is_luc_xung,
)


# ── calc_tuan_khong ──────────────────────────────────────────────
def test_tuan_khong_giap_ty() -> None:
    # Giáp Tý tuần: Giáp..Quý cover ty..dau → không = tuat, hoi
    assert calc_tuan_khong("giap", "ty") == frozenset({"tuat", "hoi"})


def test_tuan_khong_giap_tuat() -> None:
    # Giáp Tuất tuần → không = than, dau
    assert calc_tuan_khong("giap", "tuat") == frozenset({"than", "dau"})


def test_tuan_khong_binh_ty() -> None:
    # Bính(idx=2) Tý(idx=0): tuan_start=(0-2)%12=10 → không=(10+10)%12=8(than), (10+11)%12=9(dau)
    assert calc_tuan_khong("binh", "ty") == frozenset({"than", "dau"})


# ── is_luc_xung ──────────────────────────────────────────────────
def test_is_luc_xung_true() -> None:
    # pairs: ty-ngo, suu-mui, dan-than (all xung)
    assert is_luc_xung(["ty", "suu", "dan", "ngo", "mui", "than"]) is True


def test_is_luc_xung_false_partial() -> None:
    # last pair dan-tuat: not xung
    assert is_luc_xung(["ty", "suu", "dan", "ngo", "mui", "tuat"]) is False


def test_is_luc_xung_false_none() -> None:
    # no pair is xung
    assert is_luc_xung(["ty", "suu", "dan", "ty", "suu", "dan"]) is False


# ── is_luc_hop ───────────────────────────────────────────────────
def test_is_luc_hop_true() -> None:
    # pairs: ty-suu, dan-hoi, mao-tuat (all hop)
    assert is_luc_hop(["ty", "dan", "mao", "suu", "hoi", "tuat"]) is True


def test_is_luc_hop_false() -> None:
    # last pair mao-than: not hop
    assert is_luc_hop(["ty", "dan", "mao", "suu", "hoi", "than"]) is False


# ── cung_label ───────────────────────────────────────────────────
def test_cung_label_du_hon() -> None:
    assert cung_label(6) == "Du Hồn"


def test_cung_label_quy_hon() -> None:
    assert cung_label(7) == "Quy Hồn"


def test_cung_label_none() -> None:
    for pos in range(6):
        assert cung_label(pos) is None


# ── calc_ngan_label ──────────────────────────────────────────────
def test_ngan_label_no_moving() -> None:
    # No moving → None regardless of chi
    assert calc_ngan_label(
        [False] * 6,
        ["ty"] * 6,
        ["ngo"] * 6,
    ) is None


def test_ngan_label_phan_ngam_all_moving() -> None:
    # All moving; each bien_chi xung with original
    moving = [True] * 6
    di_chi      = ["ty",  "suu", "dan",  "ngo", "mui", "than"]
    bien_di_chi = ["ngo", "mui", "than", "ty",  "suu", "dan"]
    assert calc_ngan_label(moving, di_chi, bien_di_chi) == "Phản Ngâm"


def test_ngan_label_phuc_ngam_all_moving() -> None:
    # All moving; each bien_chi equals original
    moving = [True] * 6
    di_chi = ["ty", "suu", "dan", "ngo", "mui", "than"]
    assert calc_ngan_label(moving, di_chi, di_chi) == "Phục Ngâm"


def test_ngan_label_partial_moving_phan_ngam() -> None:
    # Only hào 1 moving; bien_chi[0] xung with di_chi[0]
    moving = [True, False, False, False, False, False]
    di_chi      = ["ty",  "suu", "dan", "ngo", "mui", "than"]
    bien_di_chi = ["ngo", "suu", "dan", "ngo", "mui", "than"]
    assert calc_ngan_label(moving, di_chi, bien_di_chi) == "Phản Ngâm"


def test_ngan_label_mixed_not_uniform() -> None:
    # hào 1 moving: bien[0]=ngo (xung ty ✓), hào 2 moving: bien[1]=than (NOT xung suu)
    moving = [True, True, False, False, False, False]
    di_chi      = ["ty",  "suu", "dan", "ngo", "mui", "than"]
    bien_di_chi = ["ngo", "than", "dan", "ngo", "mui", "than"]
    assert calc_ngan_label(moving, di_chi, bien_di_chi) is None
```

### Step 2: Run tests to verify they fail

```
pytest tests/iching/core/test_analysis.py -v
```
Expected: FAIL with `ModuleNotFoundError: No module named 'src.iching.core.analysis'`

### Step 3: Create `analysis.py`

```python
# src/iching/core/analysis.py
"""
Pure analysis functions for Lục Hào Nạp Giáp.
Only imports from tables — no circular dependencies.
"""
from __future__ import annotations

from src.iching.core.tables import CAN_ORDER, CHI_ORDER, LUC_HOP, LUC_XUNG


def calc_tuan_khong(nhat_can: str, nhat_chi: str) -> frozenset[str]:
    """Return frozenset of 2 địa chi Tuần Không for the given day stem+branch."""
    can_idx = CAN_ORDER.index(nhat_can)
    chi_idx = CHI_ORDER.index(nhat_chi)
    tuan_start = (chi_idx - can_idx) % 12
    return frozenset({
        CHI_ORDER[(tuan_start + 10) % 12],
        CHI_ORDER[(tuan_start + 11) % 12],
    })


def is_luc_xung(di_chi_6: list[str]) -> bool:
    """True if all 3 pairs (hào 1-4, 2-5, 3-6) are xung."""
    return all(
        LUC_XUNG.get(di_chi_6[i]) == di_chi_6[i + 3]
        for i in range(3)
    )


def is_luc_hop(di_chi_6: list[str]) -> bool:
    """True if all 3 pairs (hào 1-4, 2-5, 3-6) are hop."""
    return all(
        LUC_HOP.get(di_chi_6[i]) == di_chi_6[i + 3]
        for i in range(3)
    )


def cung_label(palace_pos: int) -> str | None:
    """Return 'Du Hồn' for palace_pos==6, 'Quy Hồn' for 7, else None."""
    if palace_pos == 6:
        return "Du Hồn"
    if palace_pos == 7:
        return "Quy Hồn"
    return None


def calc_ngan_label(
    moving: list[bool],
    di_chi_phai: list[str],
    di_chi_trai: list[str],
) -> str | None:
    """
    Phản Ngâm: every moving hào has bien_chi xung with original chi.
    Phục Ngâm: every moving hào has bien_chi equal to original chi.
    Returns None if no moving hào or condition is not uniform.
    """
    moving_indices = [i for i, m in enumerate(moving) if m]
    if not moving_indices:
        return None

    all_xung = all(
        LUC_XUNG.get(di_chi_phai[i]) == di_chi_trai[i]
        for i in moving_indices
    )
    if all_xung:
        return "Phản Ngâm"

    all_same = all(di_chi_phai[i] == di_chi_trai[i] for i in moving_indices)
    if all_same:
        return "Phục Ngâm"

    return None
```

### Step 4: Run tests to verify they pass

```
pytest tests/iching/core/test_analysis.py -v
```
Expected: all 14 tests PASS

### Step 5: Commit

```bash
git add src/iching/core/analysis.py tests/iching/core/test_analysis.py
git commit -m "feat: add analysis.py with tuan_khong, luc_xung/hop, ngan, cung_label"
```

---

## ✅ Task 4: Integrate `analysis.py` into `hexagram_builder.build()`

**Files:**
- Modify: `src/iching/core/hexagram_builder.py`
- Test: `tests/iching/core/test_hexagram_builder.py`

### Step 1: Write failing tests

```python
# tests/iching/core/test_hexagram_builder.py  (add to existing file)
from src.iching.core.hexagram_builder import HexagramInput, build


_KIEN_THUAN = HexagramInput(
    lines=[1, 1, 1, 1, 1, 1],
    moving=[False] * 6,
    nhat_can="giap",
    nhat_chi="ty",
    nguyet_chi="dan",
)


def test_build_tk_vi_tri_giap_ty() -> None:
    # Giáp Tý tuần không = tuat(11), hoi(12)
    # Kiền thuần nạp chi hào: ty,dan,thin,ngo,than,tuat → hào 6 (index 5) = tuat
    result = build(_KIEN_THUAN)
    assert result.tk_vi_tri is not None
    assert 6 in result.tk_vi_tri   # hào 6 chi=tuat là tuần không


def test_build_que_phai_cung_label_none_for_thuan() -> None:
    # Kiền thuần = palace_pos 0 → None
    result = build(_KIEN_THUAN)
    assert result.que_phai_cung_label is None


def test_build_que_trai_luc_thu_populated() -> None:
    # que_trai luc_thu should be populated (not None)
    result = build(
        HexagramInput(
            lines=[1, 1, 1, 1, 1, 0],  # hào 6 âm → có biến quẻ
            moving=[False, False, False, False, False, True],
            nhat_can="giap",
            nhat_chi="ty",
            nguyet_chi="dan",
        )
    )
    for hao in result.que_trai:
        assert hao.luc_thu is not None, f"que_trai hào {hao.hao} luc_thu is None"
```

### Step 2: Run tests to verify they fail

```
pytest tests/iching/core/test_hexagram_builder.py::test_build_tk_vi_tri_giap_ty -v
```
Expected: FAIL (`assert result.tk_vi_tri is not None` fails since it returns None)

### Step 3: Update `hexagram_builder.build()`

Add import at top of file (after existing imports):

```python
from src.iching.core import analysis
```

In the `build()` function, after the `bien_can` and `bien_luc_than` lines, add:

```python
    # ── Palace position of biến quẻ ────────────────────────────────
    bien_palace_tg, bien_palace_pos = _find_palace_position(bien_lines)

    # ── Analysis ────────────────────────────────────────────────────
    tk_set = analysis.calc_tuan_khong(inp.nhat_can, inp.nhat_chi)
    tk_list = [i + 1 for i, chi in enumerate(di_chi) if chi in tk_set] or None

    que_phai_cung = analysis.cung_label(palace_pos)
    que_trai_cung = analysis.cung_label(bien_palace_pos)
    que_phai_xung = "Lục Xung" if analysis.is_luc_xung(di_chi) else None
    que_trai_xung = "Lục Xung" if analysis.is_luc_xung(bien_di_chi) else None
    que_phai_hop  = "Lục Hợp"  if analysis.is_luc_hop(di_chi) else None
    que_trai_hop  = "Lục Hợp"  if analysis.is_luc_hop(bien_di_chi) else None
    ngan          = analysis.calc_ngan_label(inp.moving, di_chi, bien_di_chi)
```

In the `que_trai` list comprehension, change `luc_thu=None` to `luc_thu=luc_thu_list[i]`.

In the `return IChingResult(...)` call, replace `tk_vi_tri=None` with `tk_vi_tri=tk_list` and add the 7 new fields:

```python
    return IChingResult(
        nhat_than=nhat_than_full,
        nguyet_lenh=nguyet_lenh_str,
        que_trai=que_trai,
        que_phai=que_phai,
        the_vi_tri=the_hao,
        ung_vi_tri=ung_hao,
        tk_vi_tri=tk_list,
        que_phai_cung_label=que_phai_cung,
        que_trai_cung_label=que_trai_cung,
        que_phai_xung_label=que_phai_xung,
        que_trai_xung_label=que_trai_xung,
        que_phai_hop_label=que_phai_hop,
        que_trai_hop_label=que_trai_hop,
        ngan_label=ngan,
    )
```

### Step 4: Run tests to verify they pass

```
pytest tests/iching/core/ -v
```
Expected: all existing + new tests PASS

### Step 5: Commit

```bash
git add src/iching/core/hexagram_builder.py tests/iching/core/test_hexagram_builder.py
git commit -m "feat: integrate analysis into hexagram_builder (tk, xung/hop, ngan, cung)"
```

---

## ✅ Task 5: Update GUI in `test_an_que.py`

**Files:**
- Modify: `scripts/test_an_que.py`

> **No automated tests** for GUI. Test manually by running `python scripts/test_an_que.py`.

### Step 1: Add color constants

In the color constants block, add after `_C_WHITE`:

```python
_C_LABEL  = (100, 180, 255)   # blue for cung/xung/hop labels
_C_NGAN   = (255, 160,  50)   # orange for ngan_label (Phản/Phục Ngâm)
_C_TK_RED = (255,  80,  80)   # red for T.K "K" marker
```

### Step 2: Add label tags to `_build_image_panel()`

Replace the current `_build_image_panel()` function:

```python
def _build_image_panel() -> None:
    with dpg.group(horizontal=True):
        with dpg.child_window(width=310, height=260, border=False, no_scrollbar=True):
            dpg.add_text("Quẻ Phải", tag="lbl_que_phai_name", color=_C_HDR, indent=52)
            dpg.add_spacer(height=4)
            dpg.add_image("tex_phai", tag="img_phai", show=False, indent=52)
            dpg.add_spacer(height=4)
            dpg.add_text("", tag="lbl_phai_cung",  color=_C_LABEL, indent=52)
            dpg.add_text("", tag="lbl_phai_xunghop", color=_C_LABEL, indent=52)
        with dpg.child_window(width=310, height=260, border=False, no_scrollbar=True):
            dpg.add_text("Quẻ Trái", tag="lbl_que_trai_name", color=_C_HDR, indent=52)
            dpg.add_spacer(height=4)
            dpg.add_image("tex_trai", tag="img_trai", show=False, indent=52)
            dpg.add_spacer(height=4)
            dpg.add_text("", tag="lbl_trai_cung",  color=_C_LABEL, indent=52)
            dpg.add_text("", tag="lbl_trai_xunghop", color=_C_LABEL, indent=52)
    dpg.add_spacer(height=4)
    dpg.add_text("", tag="lbl_ngan", color=_C_NGAN, indent=6)
    dpg.add_spacer(height=4)
    dpg.add_text("Nhật thần:   —",   tag="lbl_nhat_than",   color=_C_NHAT, indent=6)
    dpg.add_text("Nguyệt lệnh: —",   tag="lbl_nguyet_lenh", color=_C_NGUY, indent=6)
```

### Step 3: Update `_clear_output()`

After `dpg.set_value("lbl_que_trai_name", "Quẻ Trái")`, add:

```python
    dpg.set_value("lbl_phai_cung",    "")
    dpg.set_value("lbl_phai_xunghop", "")
    dpg.set_value("lbl_trai_cung",    "")
    dpg.set_value("lbl_trai_xunghop", "")
    dpg.set_value("lbl_ngan",         "")
```

### Step 4: Update `_render_result()` to show new labels

After `dpg.set_value("lbl_nguyet_lenh", ...)`, add:

```python
    # ── Nhãn quẻ ────────────────────────────────────────────────
    dpg.set_value("lbl_phai_cung",    result.que_phai_cung_label or "")
    dpg.set_value("lbl_trai_cung",    result.que_trai_cung_label or "")
    dpg.set_value("lbl_phai_xunghop", result.que_phai_xung_label or result.que_phai_hop_label or "")
    dpg.set_value("lbl_trai_xunghop", result.que_trai_xung_label or result.que_trai_hop_label or "")
    dpg.set_value("lbl_ngan",         result.ngan_label or "")
```

### Step 5: Fix T.K color to red

In `_render_result()`, in the quẻ phải loop, change the T.K cell rendering:

```python
        # After setting all cells, override T.K color:
        if hao.hao in tk_set:
            dpg.set_value(f"p_{i}_tk", "K")
            dpg.configure_item(f"p_{i}_tk", color=_C_TK_RED)
        else:
            dpg.set_value(f"p_{i}_tk", "")
            dpg.configure_item(f"p_{i}_tk", color=_C_WHITE)
```

Do the same for quẻ trái:

```python
        if hao.hao in tk_set:
            dpg.set_value(f"t_{i}_tk", "K")
            dpg.configure_item(f"t_{i}_tk", color=_C_TK_RED)
        else:
            dpg.set_value(f"t_{i}_tk", "")
            dpg.configure_item(f"t_{i}_tk", color=_C_WHITE)
```

### Step 6: Fix `luc_thu` in quẻ trái to show actual value

In `_render_result()`, quẻ trái loop, replace `"luc_thu": "—"` with:

```python
            "luc_thu": hao.luc_thu or "—",
```

### Step 7: Manual smoke test

```
python scripts/test_an_que.py
```

Verify:
- All 6 yang static (Kiền thuần): hào 6 T.K shows red "K" (chi=Tuất is tuần không for Giáp Tý)
- Kiền thuần: no Lục Xung, no Lục Hợp label, no cung label, no Ngâm label
- Quẻ trái: Lục Thứ column populated (not "—")

### Step 8: Commit

```bash
git add scripts/test_an_que.py
git commit -m "feat: show cung/xung/hop/ngan labels and fix luc_thu/tk in GUI"
```

---

## ✅ Task 6: Run full test suite

### Step 1: Run all tests

```
pytest tests/ -v
```

Expected: all tests PASS, no regressions.

### Step 2: If any test fails, investigate and fix before proceeding

### Step 3: Final commit (if any fixes were needed)

```bash
git add -p
git commit -m "fix: resolve any test regressions from analysis integration"
```
