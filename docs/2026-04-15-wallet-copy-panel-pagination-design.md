# Wallet Copy Trade — Pagination, Sort & Filter Design

**Nguồn yêu cầu:** Brainstorming session 2026-04-15
**Ngày tạo:** 2026-04-15
**Phạm vi:** Thiết kế riêng cho pagination, sort, filter của bảng `Wallets` và `Positions` trong tab `WCOPY`.

## Summary

- `track_top_n` mặc định là `10` và bị clamp bởi `scanner.top_wallet_limit` hiện tại là `500`.
- `track_top_n` chỉ quyết định số wallet runtime theo dõi/copy, không phải số row hiển thị trong UI table.
- Bảng `Wallets` dùng **server-side offset pagination** để render snapshot lớn từ Dune bootstrap.
- Bảng `Positions` dùng cùng pagination model với `Wallets`.
- `page_size` mặc định là `50`, cho phép chọn `25 / 50 / 100`.
- Filter v1 gồm `global search` + `quick presets`.
- Sort v1 là **multi-column stable sort**; thứ tự sort được UI hiển thị rõ để tránh mơ hồ.

## Wallets Table

- Pagination mode: server-side offset pagination.
- Default page size: `50`.
- Allowed page sizes: `25 / 50 / 100`.
- Global search applies to the full filtered dataset.
- Quick presets: `tracked`, `disqualified`, `high_score`.
- Sort model: stable multi-column sort.

## Positions Table

- Pagination mode: server-side offset pagination.
- Default page size: `50`.
- Allowed page sizes: `25 / 50 / 100`.
- Global search applies to the full filtered dataset.
- Quick presets: `open`, `closed`, `unresolved`.
- Sort model: stable multi-column sort.

## Payload Shape

UI should render only the current page. Runtime snapshot payload should include:

- `items`
- `total`
- `page`
- `page_size`
- `has_more`
- `sort`
- `filter`

When backend data changes, the UI should refresh the current page rather than diffing row-by-row.

## Design Note

This design keeps the UI predictable for a 500-wallet bootstrap while preserving deterministic navigation and sorting across live updates.

## Open Questions (Resolved 2026-04-15)

1. Row limit in WCOPY tables?
   - Runtime bootstrap still follows `scanner.top_wallet_limit` (default `500`) for candidate wallets.
   - UI table render is paged and only shows current page (`25/50/100` rows), not full dataset.

2. Offset pagination or cursor/infinite scroll?
   - v1 keeps server-side offset pagination with snapshot payload:
     - `items`, `total`, `page`, `page_size`, `has_more`, `sort`, `filter`
   - Cursor pagination and infinite scroll are explicitly out of scope for v1.

## Rollout Notes v1

- Default page size: `50`.
- Wallet presets: `all`, `tracked`, `disqualified`, `high_score`.
- Position presets: `all`, `open`, `closed`, `unresolved`.
- Sort model: stable multi-column with deterministic tie-break fallback key.
- Runtime update flow: backend event triggers reload of current table page in UI.

## Non-goals v1

- Virtualized infinite scroll.
- Column customization UI.
- Server cursor pagination.
