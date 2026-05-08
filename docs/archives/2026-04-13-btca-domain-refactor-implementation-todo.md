# BTCA Domain Refactor Implementation To-Do

Nguon yeu cau: docs/2026-04-13-btca-domain-refactor-design.md
Ngay tao: 2026-04-13
Muc tieu: Tach ro domain (UI layout, runtime orchestration, config/state mapper), giam nhanh kich thuoc src/gui/panels/btc_auto.py ve muc 500-700 lines, giu 100% API compatibility.

## Definition of Done tong

- [ ] `src/gui/panels/btc_auto.py` con trong khoang 500-700 lines.
- [x] Tat ca method/field cu cua `BTCAutoPanel` van ton tai dung ten.
- [x] Domain split day du:
  - [x] `src/gui/panels/btc_auto_ui_mixin.py`
  - [x] `src/gui/panels/btc_auto_runtime_mixin.py`
  - [x] `src/gui/panels/btc_auto_state_mapper.py`
- [x] Event payload shape giu nguyen, khong drift key.
- [x] Guardrail runtime nhe duoc them (bounded backoff + error isolation theo nhanh), khong doi business behavior.
- [x] Khong co performance regression duoc chap nhan so voi baseline hien tai.
- [x] Test regression panel pass.
- [x] Test domain moi pass.
- [x] Khong them diagnostics moi o cac file thay doi.

## Scope file du kien thay doi

### Files can sua

- [x] src/gui/panels/btc_auto.py
- [ ] src/gui/panels/btc_auto_tp_mixin.py (neu can adapter helper)
- [ ] src/gui/panels/btc_auto_ml_mixin.py (neu can adapter helper)
- [ ] tests/gui/test_btc_auto_panel.py
- [x] tests/gui/test_btc_auto_panel_auto_ml.py (neu can)

### Files moi (tao)

- [x] src/gui/panels/btc_auto_runtime_mixin.py
- [x] src/gui/panels/btc_auto_ui_mixin.py
- [x] src/gui/panels/btc_auto_state_mapper.py
- [x] tests/gui/test_btc_auto_runtime_mixin.py
- [x] tests/gui/test_btc_auto_state_mapper.py

## Phase 0 - Baseline va lock contracts

- [x] Chot baseline line count hien tai cua `src/gui/panels/btc_auto.py`.
- [x] Snapshot danh sach method cua `BTCAutoPanel` truoc refactor.
- [x] Snapshot event topics + payload keys dang publish.
- [x] Snapshot button/widget tags dang duoc dung de tranh drift UI.
- [x] Chot danh sach non-goals theo design.

Exit criteria Phase 0:

- [x] Co 1 baseline checklist ro rang de so sanh truoc/sau.

## Phase 1 - Extract Config/State Mapper domain

- [x] Tao `src/gui/panels/btc_auto_state_mapper.py`.
- [x] Di chuyen helper mapping/parsing formatting:
  - parse iso datetime
  - position to dict
  - position from state
  - short breakdown formatter
  - color helper cho direction/pnl/status (neu thuoc mapper)
  - read and normalize config tu UI
  - load/save config mapping
- [x] Giu wrapper method cu tren facade `BTCAutoPanel` de khong doi API.
- [x] Dam bao IO config khong doi schema.

Exit criteria Phase 1:

- [x] Mapper module co unit test doc lap cho parse/map/normalize.
- [x] Behavior truoc/sau giu nguyen tren regression checks.

## Phase 2 - Extract Runtime Orchestration domain

- [x] Tao `src/gui/panels/btc_auto_runtime_mixin.py`.
- [x] Di chuyen cac methods runtime:
  - worker lifecycle (`_start_worker`, `_stop_worker`, `_run_loop`)
  - async tick (`_tick`)
  - unresolved reconciliation (`_reconcile_unresolved_positions`)
  - runtime emit and runtime event handling
  - unresolved record normalize/build helpers (neu thuoc runtime)
- [x] Them bounded backoff policy cho repeated tick errors.
- [x] Them branch-level error isolation trong runtime handling.
- [x] Giu nguyen logic skip/entry/settlement va stop reason.

Exit criteria Phase 2:

- [x] Runtime flow pass regression test voi event payload khong doi key.
- [x] Guardrail runtime hoat dong ma khong doi quyet dinh giao dich.

## Phase 3 - Extract UI Layout and Presenter domain

- [x] Tao `src/gui/panels/btc_auto_ui_mixin.py`.
- [x] Di chuyen methods UI:
  - build layout tree
  - theme creation and bind
  - sync ui from state
  - status text and color presenter
  - refresh start stop buttons
- [x] Dam bao callback signatures giu nguyen.
- [x] Dam bao tat ca tags giu nguyen de khong pha wiring hien co.
- [x] Dam bao subscription binding one-time khong bi duplicate.

Exit criteria Phase 3:

- [x] UI panel render dung va callbacks chay nhu truoc.
- [x] Khong phat sinh duplicate subscription.

## Phase 4 - Facade shrink and composition cleanup

- [x] Cap nhat inheritance `BTCAutoPanel` de compose runtime + ui + tp + ml mixins.
- [x] Bien `src/gui/panels/btc_auto.py` thanh facade/composition root.
- [x] Giu tat ca method names cu, neu can thi de wrapper goi sang domain module.
- [x] Loai bo dead code va helper duplicated.
- [x] Do lai line count file main panel.

Exit criteria Phase 4:

- [ ] `src/gui/panels/btc_auto.py` dat target 500-700 lines.
- [x] Public and private API compatibility dat 100% theo baseline snapshot.

## Phase 5 - Testing workstream

### Unit tests

- [x] `tests/gui/test_btc_auto_state_mapper.py`
  - parse iso valid and invalid
  - position map roundtrip
  - config normalize clamp rules
- [x] `tests/gui/test_btc_auto_runtime_mixin.py`
  - tick success path
  - tick skip path
  - unresolved queue path
  - [x] repeated errors trigger bounded backoff
  - stop reason propagation

### Regression tests

- [x] Run `tests/gui/test_btc_auto_panel.py`
- [x] Run `tests/gui/test_btc_auto_panel_auto_ml.py` (neu ton tai trong workspace)
- [x] Verify monkeypatch paths van dung voi module split moi.

Exit criteria Phase 5:

- [x] Toan bo test lien quan pass.

## Phase 6 - Performance and reliability verification

- [x] Chay benchmark nhe cho panel tick flow o quy mo 1 panel, toi da ~50 candidates/tick.
- [x] So sanh truoc/sau, xac nhan khong regression duoc chap nhan.
- [x] Verify runtime guardrail:
  - error burst khong lam worker spawn leak
  - branch error khong crash toan tick loop
  - log message van du de chan doan

Exit criteria Phase 6:

- [x] Performance parity dat yeu cau.
- [x] Reliability guardrail pass checklist.

## Phase 7 - Documentation and handoff

- [x] Update design doc neu co thay doi thuc te trong qua trinh implement.
- [x] Ghi changelog ngan cho refactor domain split.
- [x] Tao checklist review theo domain cho team:
  - UI domain checklist
  - Runtime domain checklist
  - Mapper domain checklist

Exit criteria Phase 7:

- [x] Tai lieu implementation va handoff day du.

## Risk tracker (mo rong tu design)

- [x] Risk: break monkeypatch paths khi move method.
- [x] Mitigation: giu facade wrappers method names nhu baseline.
- [x] Risk: event payload drift.
- [x] Mitigation: lock payload keys va them assert regression.
- [x] Risk: duplicate subscription bind sau split.
- [x] Mitigation: bind flags va one-time guards o facade.
- [x] Risk: behavior drift o unresolved reconciliation.
- [x] Mitigation: focused regression tests cho deferred settlement.

## Suggested execution order (quick win)

1. [x] Phase 1 mapper extraction.
2. [x] Phase 2 runtime extraction.
3. [x] Phase 3 ui extraction.
4. [x] Phase 4 facade shrink cleanup.
5. [x] Phase 5-6 verification.
6. [x] Phase 7 docs handoff.
