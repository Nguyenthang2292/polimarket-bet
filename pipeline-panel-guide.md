# Hướng Dẫn Tab PIPE — Pipeline Test Panel

> Tab **PIPE** trong dashboard cho phép kiểm thử từng bước của pipeline giao dịch tự động trên Polymarket mà **không cần đặt lệnh thật** (dry run).

---

## Tổng Quan Kiến Trúc Pipeline

```
[Ingestion] → [Enrichment] → [Scoring] → [Risk Gate] → [Decision]
   Lấy dữ      AI phân tích    Tính edge    Lọc rủi ro    Vào lệnh
   liệu TT     bằng Grok API   & confidence  & limits      YES/NO
```

---

## Các Nút Hành Động

### `Run Ingestion`
- Gọi `src/ingestion/worker.py → run_ingestion_cycle()`
- Lấy danh sách market từ Polymarket API, publish lên SQS queue
- Output: số lượng market được tìm thấy + 5 market_id đầu tiên

### `Run Enrichment (uses Grok API)`
- Gọi `src/enrichment/enrichment_service.py → EnrichmentService.process()`
- Gửi câu hỏi về market đến Grok AI (xAI) để lấy xác suất dự đoán
- Output: `grok_status`, `agreement_ratio`, `confidence_score`
- **Lưu ý:** Cần `GROK_API_KEY` hợp lệ trong `.env`

---

## Scoring Inputs — Tính Điểm Cơ Hội

Phần này test module `src/scoring/engine.py → ScoringEngine.compute()`.

| Tham Số | Giá Trị Mặc Định | Mô Tả |
|---|---|---|
| `market_id` | `test-market-001` | ID định danh của market cần đánh giá |
| `implied_prob_market` | `0.550` | Xác suất thị trường đang định giá (từ order book Polymarket). Ví dụ: `0.55` = thị trường tin có 55% khả năng xảy ra |
| `implied_prob_grok` | `0.650` | Xác suất Grok AI dự đoán cho cùng sự kiện. Ví dụ: `0.65` = AI tin có 65% |
| `agreement_ratio` | `0.750` | Mức độ đồng thuận giữa nhiều nguồn tín hiệu (0→1). Cao = nhiều nguồn cùng đồng ý với nhau |
| `source_quality` | `0.800` | Chất lượng nguồn dữ liệu đầu vào (0→1). Cao = dữ liệu đáng tin cậy |
| `signal_stability` | `0.750` | Độ ổn định của tín hiệu theo thời gian (0→1). Cao = tín hiệu không bị nhiễu |
| `liquidity` | `50000.000` | Tổng thanh khoản của market (USD). Cao = dễ vào/ra lệnh, ít trượt giá |

### Công Thức Tính Toán

```
edge_score         = implied_prob_grok − implied_prob_market
                   = 0.65 − 0.55 = +0.10  (→ cạnh lợi thế dương → vào YES)

final_confidence   = 0.35 × agreement_ratio
                   + 0.25 × source_quality
                   + 0.25 × signal_stability
                   + 0.15 × liquidity_quality(liquidity)

passes_gate        = agreement_ratio >= 0.60  (ngưỡng tối thiểu)
side               = "YES" nếu edge_score >= 0, ngược lại "NO"
```

> **liquidity_quality** dùng hàm sigmoid: `1 / (1 + e^(-3 × (liq/50000 - 1)))` — giá trị bão hòa quanh $50,000.

---

## Risk Gate Inputs — Bộ Lọc Rủi Ro

Phần này test module `src/risk/gate.py → RiskGate.evaluate()`.

| Tham Số | Giá Trị Mặc Định | Mô Tả |
|---|---|---|
| `open_positions` | `0` | Số lượng vị thế đang mở hiện tại. Nếu đạt ngưỡng `max_open_positions=5` → từ chối |
| `daily_loss_pct` | `0.000` | Tổng lỗ trong ngày (%). Nếu >= `5.0%` → dừng giao dịch (circuit breaker) |
| `spread` | `0.010` | Chênh lệch bid/ask của market (%). Nếu > `5%` → từ chối do chi phí giao dịch quá cao |
| `liquidity` | `50000.000` | Thanh khoản market (USD). Nếu < `$10,000` → từ chối do rủi ro trượt giá |

### Logic Kiểm Tra (theo thứ tự)

```
1. open_positions >= 5        → REJECTED: max_open_positions reached
2. daily_loss_pct >= 5.0%     → REJECTED: daily_loss cap hit
3. spread > 0.05 (5%)         → REJECTED: spread quá rộng
4. liquidity < 10,000         → REJECTED: thanh khoản quá thấp
5. Tất cả pass                → APPROVED
```

---

## Run Full Pipeline (dry run)

Chạy tuần tự 3 bước:

```
[1/3] Scoring  → tính edge_score, passes_gate
[2/3] Risk Gate → kiểm tra điều kiện rủi ro
[3/3] Decision  → nếu cả hai pass: "ENTER YES/NO (dry_run=True — no real order)"
                  nếu một trong hai fail: "SKIP"
```

`dry_run=True` được ép buộc → **không có lệnh thật nào được đặt**.

---

## Ví Dụ Kết Quả Output

```
[14:32:01] scoring: edge=0.1000 confidence=0.7637 passes_gate=True side=YES
[14:32:01] risk gate: APPROVED
[14:32:01] decision: ENTER YES (dry_run=True — no real order)
```

---

## Tổng Kết Ngưỡng Quan Trọng

| Điều Kiện | Ngưỡng | Ý Nghĩa |
|---|---|---|
| `agreement_ratio` | ≥ 0.60 | Điều kiện bắt buộc để qua Scoring Gate |
| `open_positions` | < 5 | Giới hạn số vị thế đồng thời |
| `daily_loss_pct` | < 5.0% | Stop-loss ngày |
| `spread` | ≤ 5% | Chi phí giao dịch chấp nhận được |
| `liquidity` | ≥ $10,000 | Thanh khoản tối thiểu |
| `edge_score` | > 0 → YES | Cạnh lợi thế: Grok cao hơn thị trường |
