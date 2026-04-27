# Wallet Copy Trade - Pagination, Sort & Filter Implementation To-Do

Nguon yeu cau: docs/2026-04-15-wallet-copy-panel-pagination-design.md
Ngay tao: 2026-04-15
Muc tieu: trien khai pagination, sort, filter cho bang `Wallets` va `Positions` trong tab `WCOPY` theo huong server-side offset pagination, stable multi-column sort, va global search + quick presets.

## Definition of Done tong

- [x] Bang `Wallets` render dung snapshot current page, khong render toan bo dataset tren UI.
- [x] Bang `Positions` render dung snapshot current page, khong render toan bo dataset tren UI.
- [x] UI co pagination controls day du: page number, next/prev, page size 25/50/100.
- [x] UI co global search cho ca `Wallets` va `Positions`.
- [x] UI co quick presets cho `Wallets`: `tracked`, `disqualified`, `high_score`.
- [x] UI co quick presets cho `Positions`: `open`, `closed`, `unresolved`.
- [x] Sort v1 hoat dong theo stable multi-column, giu duoc thu tu filter + sort deterministic.
- [x] Snapshot payload co day du `items`, `total`, `page`, `page_size`, `has_more`, `sort`, `filter`.
- [x] Khi data backend thay doi, UI refresh current page thay vi diff tung row.
- [x] Co unit tests cho query builder / paging state / sort model.
- [x] Co regression tests cho API payload va UI refresh behavior.

## Scope file du kien thay doi

### Files moi can tao

- [x] src/gui/panels/wallet_copy_parts/wallet_copy_pagination.py
- [x] src/gui/panels/wallet_copy_parts/wallet_copy_table_models.py
- [x] src/btc_auto/wallet_copy/pagination.py
- [x] src/btc_auto/wallet_copy/query_models.py
- [x] tests/gui/test_wallet_copy_pagination.py
- [x] tests/btc_auto/wallet_copy/test_pagination_models.py
- [x] tests/btc_auto/wallet_copy/test_wallet_copy_query_builders.py

### Files hien co can sua

- [x] src/gui/panels/wallet_copy_parts/wallet_copy_ui_mixin.py
- [x] src/gui/panels/wallet_copy_parts/wallet_copy_runtime_mixin.py
- [x] src/btc_auto/wallet_copy/runtime.py
- [x] src/btc_auto/wallet_copy/repository.py
- [ ] src/btc_auto/wallet_copy/models.py
- [x] src/gui/panels/wallet_copy.py

### Tai lieu can cap nhat

- [x] docs/2026-04-15-wallet-copy-panel-pagination-design.md
- [x] docs/2026-04-15-wallet-copy-panel-pagination-implementation-todo.md (file nay)

## Phase 0 - Alignment va implementation contract

- [x] Chot source-of-truth cho state paging:
- [x] - `page` la 1-based hay 0-based
- [x] - `page_size` luon la integer hop le trong `25/50/100`
- [x] - `total` la tong so row sau filter, truoc paging
- [x] - `has_more` = `page * page_size < total` hoac equivalent
- [x] Chot sort contract:
- [x] - multi-column sort theo thu tu uu tien UI
- [x] - moi column co direction `asc/desc`
- [x] - sort on dinh khi tie-break equal values
- [x] Chot filter contract:
- [x] - `global search` ap dung tren full filtered dataset
- [x] - quick preset la filter shortcut, co the combine voi search
- [x] - filter state duoc serialize vao payload de replay/debug
- [x] Chot refresh policy:
- [x] - backend update => panel reload current page
- [x] - khong patch row-by-row trong UI cache
- [x] Chot UI fallback:
- [x] - empty state khi khong co row sau filter
- [x] - error state khi paging query fail

Exit criteria Phase 0:

- [x] Co contract ro rang de API/UI/test dung chung mot mo hinh state.

## Phase 1 - Data contract va query model

### 1.1 Query request/response model

- [x] Tao model request cho paging:
- [x] - `page`
- [x] - `page_size`
- [x] - `sort`
- [x] - `filter`
- [x] Tao model response cho snapshot:
- [x] - `items`
- [x] - `total`
- [x] - `page`
- [x] - `page_size`
- [x] - `has_more`
- [x] - `sort`
- [x] - `filter`

### 1.2 Sort descriptors

- [x] Dinh nghia sort descriptor day du cho 2 bang.
- [x] Hien thi thu tu sort de UI co the reflect multicolumn order.
- [x] Dam bao stable tie-break theo key co dinh, vi du primary key hoac address/market_id.

### 1.3 Filter descriptors

- [x] Dinh nghia filter fields cho `Wallets`.
- [x] Dinh nghia filter fields cho `Positions`.
- [x] Dinh nghia preset enum hoac string constant de tranh typo.
- [x] Dam bao filter state serializable va deterministic.

Exit criteria Phase 1:

- [x] Co shape payload co the dung cho ca backend repository va UI panel.

## Phase 2 - Repository/API layer cho server-side pagination

### 2.1 Wallets query

- [x] Implement query ho tro offset pagination cho wallets.
- [x] Ap dung global search truoc khi tinh total.
- [x] Ap dung preset filter truoc khi sort.
- [x] Ap dung stable sort sau filter.
- [x] Tra ve current page slice + total count.

### 2.2 Positions query

- [x] Implement query ho tro offset pagination cho positions.
- [x] Ap dung global search truoc khi tinh total.
- [x] Ap dung preset filter truoc khi sort.
- [x] Ap dung stable sort sau filter.
- [x] Tra ve current page slice + total count.

### 2.3 Count performance guard

- [x] Tach logic count va page slice de tranh doc toan bo dataset nhieu lan.
- [ ] Dam bao repository khong reload du lieu du thua neu UI chi can 1 page.
- [x] Ghi ro gioi han dataset bootstrap 500 wallets trong implementation notes.

Exit criteria Phase 2:

- [x] Co API/query builder tra ve dung page va total cho hai bang.

## Phase 3 - Wallets table UI: paging, sort, filter

### 3.1 Pagination controls

- [x] Them pagination toolbar cho `wc_wallets_table`.
- [x] Hien thi current page / total pages.
- [x] Ho tro next/prev va jump page neu can.
- [x] Ho tro page size selector 25/50/100.

### 3.2 Search box

- [x] Them global search input cho wallets table.
- [x] Debounce input de tranh reload lien tuc.
- [x] Reset ve page 1 khi search thay doi.

### 3.3 Quick presets

- [x] Them preset chips/buttons cho `tracked`, `disqualified`, `high_score`.
- [x] Cho phep clear preset ve `all`.
- [x] Káº¿t hop preset voi search va sort state.

### 3.4 Sort UI

- [x] Hien thi sort order ro rang tren header hoac sort summary.
- [x] Cho phep them bo bot sort columns theo thu tu uu tien.
- [x] Dam bao multi-sort state khong bi reset sai khi page change.

### 3.5 Empty/error states

- [x] Hien thi empty state khi filter khong tra ve row nao.
- [x] Hien thi error state va retry khi query fail.
- [x] Giu pagination controls khong bi crash khi total = 0.

Exit criteria Phase 3:

- [x] Wallets table co day du UX controls va render dung current page.

## Phase 4 - Positions table UI: paging, sort, filter

### 4.1 Pagination controls

- [x] Them pagination toolbar cho `wc_positions_table`.
- [x] Hien thi current page / total pages.
- [x] Ho tro page size selector 25/50/100.

### 4.2 Search box

- [x] Them global search input cho positions table.
- [x] Debounce input de tranh reload lien tuc.
- [x] Reset ve page 1 khi search thay doi.

### 4.3 Quick presets

- [x] Them preset chips/buttons cho `open`, `closed`, `unresolved`.
- [x] Cho phep clear preset ve `all`.
- [x] Dam bao preset khop voi state runtime hien tai.

### 4.4 Sort UI

- [x] Hien thi sort order ro rang tren header hoac sort summary.
- [x] Support stable multi-column sort voi positional fields.
- [x] Khong lam mat selection page size khi user doi sort.

### 4.5 Empty/error states

- [x] Hien thi empty state khi khong co position sau filter.
- [x] Hien thi error state va retry khi query fail.

Exit criteria Phase 4:

- [x] Positions table dung model va control parity voi Wallets table.

## Phase 5 - Runtime refresh va payload publish

### 5.1 Snapshot payload

- [x] Cap nhat publish payload de include:
- [x] - `items`
- [x] - `total`
- [x] - `page`
- [x] - `page_size`
- [x] - `has_more`
- [x] - `sort`
- [x] - `filter`

### 5.2 Refresh behavior

- [x] Khi wallets/positions backend update, panel reload current page.
- [x] Khong diff row-by-row trong local cache.
- [x] Giu page size va sort/filter state sau refresh.

### 5.3 Event handling guard

- [x] Dam bao event bus update khong reset state ngoai y muon.
- [x] Dam bao current page hop le sau khi total giam.
- [x] Clamp page ve page cuoi neu user dang o page vuot qua total moi.

Exit criteria Phase 5:

- [x] UI va runtime dong bo theo current page snapshot, khong gay nhay state.

## Phase 6 - State management va interaction model

- [x] Tao state machine ro rang cho table controls:
- [x] - loading
- [x] - ready
- [x] - empty
- [x] - error
- [x] Giu state doc lap giua `Wallets` va `Positions`.
- [x] Debounce search input voi threshold hop ly.
- [x] Reset page ve 1 khi thay doi search/preset.
- [x] Giu sort state qua refresh va khi doi page size.
- [ ] Tranh race condition giua refresh event va thao tac user.

Exit criteria Phase 6:

- [x] Paging controls co behavior on dinh va khong bi giat khi co event update.

## Phase 7 - Tests va regression coverage

### 7.1 Unit tests

- [x] Test parse/serialize paging state.
- [x] Test stable multi-column sort order.
- [x] Test clamp page size ve tap hop hop le.
- [x] Test total/has_more computation.
- [x] Test preset filter mapping.

### 7.2 Repository/query tests

- [x] Test wallets query tra dung page slice va total.
- [x] Test positions query tra dung page slice va total.
- [x] Test search + preset + sort ket hop dung thu tu.
- [x] Test empty dataset va last-page edge case.

### 7.3 UI/regression tests

- [x] Test page change triggers reload current page.
- [x] Test changing page size resets page hop ly.
- [x] Test search/preset reset page ve 1.
- [x] Test refresh event giu sort/filter state.
- [x] Test UI khong render qua current page.

Exit criteria Phase 7:

- [x] Co coverage cho ca logic state va regression UI/contract quan trong.

## Phase 8 - Performance guard va rollout notes

- [ ] Verify query chay on dinh voi dataset bootstrap 500 wallets.
- [ ] Verify page reload chi lay current page va count can thiet.
- [ ] Verify sort/filter khong lam tang dup memory tren panel.
- [x] Ghi rollout note cho user: page size mac dinh 50, presets v1, sort stable multi-column.
- [x] Ghi cac non-goals v1:
- [x] - virtualized infinite scroll
- [x] - column customization
- [x] - server cursor pagination

Exit criteria Phase 8:

- [ ] Feature day du, predictible, va san sang merge theo scope design.
