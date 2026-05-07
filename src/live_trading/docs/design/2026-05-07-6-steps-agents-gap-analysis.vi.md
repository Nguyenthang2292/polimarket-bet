# Phân tích khoảng cách: Pipeline 6 bước của agent vs Triển khai hiện tại

**Ngày**: 2026-05-07  
**Thiết kế tham chiếu**: `src/live_trading/docs/design/2026-07-05-6-steps-agents.md`  
**Mã nguồn phân tích**: `src/live_trading/headless.py` + các module liên quan

---

## Bước 1 - Quét (Scan) ✅ ~80%

**Thiết kế**: 300+ thị trường hoạt động, lọc theo thanh khoản, khối lượng, và thời gian đến kết quả

**Triển khai hiện tại**:

- `PolymarketClient.fetch_sports_markets()` — lấy các thị trường đang hoạt động
- `filter_markets_for_live_trading()` — lọc theo cửa sổ thời gian, tỷ lệ đã trôi qua, độ dài sự kiện
- `FastScanner` — tiền-lọc nhẹ theo biến động giá, spike khối lượng, gần thời điểm sự kiện, nén spread, min liquidity
- `_candidate_is_tradable()` — kiểm tra phạm vi giá vào + ngưỡng thanh khoản tối thiểu

**Khoảng cách**:

- Con số 300+ chưa rõ — `scan_market_limit` giới hạn số market xử lý mỗi chu kỳ
- `FastScanner` chạy quét nhẹ, enrichment sâu vẫn bị hạn chế bởi `market_limit`

---

## Bước 2 - Nghiên cứu (Research) ⚠️ ~60%

**Thiết kế**: Các agent song song (parallel) cào Twitter, Reddit, RSS; NLP sentiment cho từng thị trường; so sánh tín hiệu kể chuyện với tỷ lệ hiện tại

**Triển khai hiện tại**:

- `EnrichmentService` → `DataGatherer` + `DualSignalExtractor`
- Nguồn dữ liệu: **Grok** (search-grounded LLM), **Gemini** (phân tích văn bản), **SerpAPI** (tìm kiếm web), **PyTrends** (Google Trends)
- `DualSignalExtractor` trích xuất xác suất + độ tin cậy từ phản hồi LLM
- Hỗ trợ chế độ API và chế độ headless browser (Grok/Gemini web clients)

**Khoảng cách**:

- **Không có cào trực tiếp Twitter/Reddit/RSS** — thay bằng Grok/Gemini search-grounded (gián tiếp)
- **Không có module NLP sentiment riêng** — sentiment được tích hợp trong prompt LLM
- **Không chạy các agent song song** — enrichment chạy tuần tự cho mỗi thị trường, không concurrent
- Không có phân tách rõ ràng nguồn cho "tín hiệu kể chuyện (narrative) vs tỷ lệ thị trường" — LLM tổng hợp cả hai

---

## Bước 3 - Dự đoán (Predict) ⚠️ ~50%

**Thiết kế**: XGBoost + LLM hiệu chỉnh xác suất thực so với giá thị trường; chỉ kích hoạt khi độ tin cậy vượt ngưỡng

**Triển khai hiện tại**:

- `ScoringEngine.compute()` — kết hợp có trọng số: agreement (35%) + source quality (25%) + signal stability (25%) + liquidity (15%)
- `BayesianUpdater` — cập nhật xác suất hậu nghiệm qua nhiều vòng bằng chứng
- Cửa ngưỡng độ tin cậy (`confidence_threshold`) + cửa ngưỡng Edge score (`edge_score_gate`) để lọc
- Thêm cửa EV gate + Longshot bias gate

**Khoảng cách**:

- **XGBoost không tích hợp vào pipeline Polymarket** — XGBoost tồn tại trong `src/btc_auto/ml/` cho module BTC riêng
- Dự đoán hoàn toàn dựa vào **trích xuất từ LLM** (Grok/Gemini) + **cập nhật Bayes**
- Không có bước hiệu chỉnh bằng ML: xác suất từ LLM chưa qua lớp hiệu chỉnh XGBoost

---

## Bước 4 - Rủi ro (Risk) ✅ ~75%

**Thiết kế**:

```
edge = p_model - p_market > 0.04
size <= kelly(f, bankroll)
exposure + bet <= max_exposure
VaR(95%) trong giới hạn hàng ngày
```

**Triển khai hiện tại**:

- ✅ `ScoringEngine`: `edge = p_model - p_market >= 0.035` (cửa 3.5%, gần 4%)
- ✅ `PositionSizer.compute_side_aware_kelly()` — sizing theo Kelly đầy đủ với fraction + cap
- ✅ `RiskGate.evaluate()`: `max_open_positions`, giới hạn mất mát hàng ngày (`daily_loss_pct`), spread cap, min liquidity
- ✅ `evaluate_signal_api_lock()` — quản lý exposure qua số vị thế mở
- ✅ EV gate, Longshot gate bổ sung

**Khoảng cách**:

- **VaR(95%) chưa được implement** — rủi ro hàng ngày dùng `max_loss_day_pct` (theo phần trăm), không phải VaR thống kê
- **Exposure không tính theo đô la** — kiểm tra bằng `max_open_positions` (đếm), không phải tổng exposure theo đô la
- Quy tắc `exposure + bet <= max_exposure` chưa có tính toán rõ ràng

---

## Bước 5 - Thực thi (Execute) ⚠️ ~70%

**Thiết kế**: Đặt lệnh qua Polymarket CLOB API on-chain; giám sát trượt giá (slippage); tự hedge nếu điều kiện thay đổi trước khi settlement

**Triển khai hiện tại**:

- ✅ `CLOBClient` + `SignedOrderBuilder` — đặt lệnh on-chain qua Polymarket CLOB API
- ✅ `TradeExecutor.execute_enter()` với `MakerExecutionManager`
- ✅ `NashEquilibriumPolicy` — phân công vai trò maker/taker
- ✅ `PositionTakeProfitService` + `MarketCloseExecutor` — quét take-profit
- ✅ `slippage_pct` cấu hình trong `MarketCloseExecutor`

**Khoảng cách**:

- **Auto-hedge chưa implement** — `src/hedge/` có logic nhưng chưa được nối vào live trading pipeline
- **Giám sát slippage ở mức thụ động** — cấu hình tĩnh, không có phát hiện slippage real-time hoặc logic abort
- Không có trigger để hedge khi điều kiện thị trường thay đổi trước settlement

---

## Bước 6 - Tổng hợp (Compound) ❌ 0%

**Thiết kế**: 5 agent trích xuất nguyên nhân thua lỗ + biện pháp phòng tránh; lưu vào knowledge base; các lần quét sau tìm kiếm các ca lỗi trước đó trước tiên

**Triển khai hiện tại**: **Chưa có gì**

**Khoảng cách**:

- Không có agents phân tích sau giao dịch (post-trade)
- Không có knowledge base cho nguyên nhân & mẫu thua lỗ
- Không có vòng phản hồi từ lịch sử thua lỗ → quyết định tương lai
- Logging chi tiết có (`_log_signal`, structlog) nhưng chỉ ghi chép, không có pipeline phân tích
- Không có component RAG/search để các lần quét sau truy vấn các ca trước đó

---

## Bảng tóm tắt

| Bước | Mô tả | Trạng thái | Độ phủ |
|------|-------|-----------|--------|
| 1. Scan | 300+ thị trường, lọc theo thanh khoản/khối lượng/thời gian | ✅ Đã triển khai | ~80% |
| 2. Research | Cào Twitter/Reddit/RSS, NLP sentiment | ⚠️ Cách tiếp cận khác (dựa trên LLM) | ~60% |
| 3. Predict | XGBoost + hiệu chỉnh LLM | ⚠️ Chỉ LLM, chưa có XGBoost | ~50% |
| 4. Risk | edge>0.04, Kelly, max_exposure, VaR(95%) | ✅ 3/4 quy tắc, chưa có VaR | ~75% |
| 5. Execute | CLOB API, slippage, auto-hedge | ⚠️ Chưa có auto-hedge | ~70% |
| 6. Compound | Phân tích lỗi + knowledge base + RAG | ❌ Chưa bắt đầu | 0% |

---

## Các khoảng cách ưu tiên cần khắc phục

### Tác động cao

1. **Bước 6 - Compound**: Hoàn toàn chưa có. Đây là tính năng phân biệt trong thiết kế.  
2. **Bước 5 - Auto-hedge**: `src/hedge/` đã có logic nhưng chưa tích hợp vào pipeline live trading.

### Tác động trung bình

1. **Bước 3 - XGBoost**: Cần quyết định có tích hợp hay giữ chiến lược chỉ LLM.  
2. **Bước 4 - VaR(95%)**: Cân nhắc thay bằng VaR thống kê thay cho giới hạn phần trăm hàng ngày.

### Tác động thấp hơn

1. **Bước 2 - Nghiên cứu song song**: Chạy enrichment song song thay vì tuần tự.  
2. **Bước 2 - Cào trực tiếp Twitter/Reddit**: Grok search-grounded đã phần nào che phủ gián tiếp.
