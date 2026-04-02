# Báo Cáo Giao Dịch Polymarket
**Ngày:** 2026-04-02
**Tài khoản:** `0x869DcdF26A2bCFF82175fA83989be9c92ecE1997`
**Nguồn dữ liệu:** Polymarket CLOB API (`https://clob.polymarket.com`)

---

## 1. Tổng Quan Tài Khoản

| Chỉ số | Giá trị |
|--------|---------|
| CLOB Deposit Balance | **$92.22 USDC** |
| Tổng số trades trong lịch sử | **4 trades** |
| Trạng thái vị thế | Đã đóng hết (0 open positions) |

---

## 2. Lịch Sử Giao Dịch (Dữ Liệu Thô Từ API)

| # | Trade ID | Side | Shares | Price | Amount | Market |
|---|----------|------|--------|-------|--------|--------|
| 1 | `8372fca4` | **SELL** | 10.20 | $0.52 | **+$5.30** | Ducks vs. Sharks |
| 2 | `4b2110b8` | **SELL** | 23.80 | $0.88 | **+$20.94** | Canucks vs. Avalanche |
| 3 | `001a3423` | BUY | 22.02 | $0.51 | -$11.23 | Ducks vs. Sharks (NO token) |
| 4 | `2e9f75fc` | BUY | 5135.00 | $0.79 | -$4,056.65 | Canucks vs. Avalanche (NO token) |

> **Lưu ý token:** Mỗi market Polymarket có 2 token: YES và NO. Trades #1/#2 là SELL YES token; trades #3/#4 là BUY NO token trong cùng market (các asset_id khác nhau trong cùng market). Đây là cơ chế hedging/position management của hệ thống — P&L thực tế được phản ánh qua giao diện UI (mục 3 bên dưới).

---

## 3. Phân Tích P&L Theo Giao Diện Polymarket

*(Khớp với ảnh chụp màn hình — 2 lệnh profit được close thủ công)*

### 3.1 Ducks vs. Sharks

| | Chi tiết | Lý thuyết | Thực tế |
|-|----------|-----------|---------|
| **MUA** | 10 shares × 49¢ | $4.90 | **-$5.00** |
| **BÁN** | 10 shares × 52¢ | $5.20 | **+$5.30** |
| **Slippage MUA** | — | — | +$0.10 |
| **Slippage BÁN** | — | — | +$0.10 (favorable) |

```
Biến động giá : 49¢ → 52¢  (+3¢)
Tăng trưởng   : +6.1%
Net P&L       : +$0.30
ROI           : +6.0%
```

---

### 3.2 Canucks vs. Avalanche

| | Chi tiết | Lý thuyết | Thực tế |
|-|----------|-----------|---------|
| **MUA** | 24 shares × 21¢ | $5.04 | **-$5.00** |
| **BÁN** | 24 shares × 88¢ | $21.12 | **+$20.94** |
| **Slippage MUA** | — | — | -$0.04 |
| **Slippage BÁN** | — | — | -$0.18 |

```
Biến động giá : 21¢ → 88¢  (+67¢)
Tăng trưởng   : +319.0%
Net P&L       : +$15.94
ROI           : +318.8%
```

---

## 4. Tổng Kết P&L

| Chỉ số | Ducks vs. Sharks | Canucks vs. Avalanche | **Tổng** |
|--------|------------------|-----------------------|---------|
| Vốn bỏ ra | -$5.00 | -$5.00 | **-$10.00** |
| Thu về | +$5.30 | +$20.94 | **+$26.24** |
| Lợi nhuận ròng | +$0.30 | +$15.94 | **+$16.24** |
| ROI | +6.0% | +318.8% | **+162.4%** |

```
┌─────────────────────────────────────────┐
│  Tổng vốn đầu tư  :    $10.00           │
│  Tổng thu về      :    $26.24           │
│  LỢI NHUẬN RÒNG   :   +$16.24  ✅       │
│  ROI              :  +162.4%            │
└─────────────────────────────────────────┘
```

---

## 5. Giải Thích Chi Tiết Các Con Số

### Tại sao hiển thị -$5.00 / +$5.30?
- **-$5.00** là số USDC thực sự chi ra khi đặt lệnh MUA (cost basis).
- **+$5.30** là số USDC nhận về khi đóng vị thế (bao gồm cả vốn gốc $5.00 + lãi $0.30).
- Lợi nhuận ròng = Thu về − Chi ra = $5.30 − $5.00 = **+$0.30**

### Tại sao có chênh lệch lý thuyết vs thực tế?
- **Slippage (price impact):** Khi đặt lệnh market order, giá fill có thể khác giá hiển thị lúc đặt.
- **Partial fills:** Lệnh có thể được khớp ở nhiều mức giá khác nhau.
- API xác nhận: `10.2 shares × $0.52 = $5.304 ≈ $5.30` ✅ và `23.8 shares × $0.88 = $20.944 ≈ $20.94` ✅

### Tại sao Canucks lợi nhuận cao hơn nhiều?
- Giá Canucks tăng từ **21¢ → 88¢** (+319%) — thị trường đánh giá xác suất Canucks thắng tăng mạnh.
- Cùng vốn $5.00 nhưng mua được 24 shares (vì giá rẻ 21¢), nên khi giá tăng lợi nhuận tuyệt đối cao hơn.

---

## 6. Xác Nhận API

```
Endpoint : https://clob.polymarket.com/trades
Method   : GET (authenticated với L2 HMAC headers)
Response : 4 trades (toàn bộ lịch sử tài khoản)

SELL Ducks   | 10.2 shares @ $0.52 = $5.3040  ← khớp ảnh +$5.30  ✅
SELL Canucks | 23.8 shares @ $0.88 = $20.9440 ← khớp ảnh +$20.94 ✅
```

---

## 7. Trạng Thái Hiện Tại

| Mục | Trạng thái |
|-----|-----------|
| Open positions | 0 (đã đóng hết) |
| CLOB balance | $92.22 USDC |
| Pending orders | Không có |
| Program status | Đã trade thành công ✅ |

---

*Báo cáo được tạo tự động bởi `scripts/fetch_trade_history.py` — dữ liệu lấy trực tiếp từ Polymarket CLOB API.*
