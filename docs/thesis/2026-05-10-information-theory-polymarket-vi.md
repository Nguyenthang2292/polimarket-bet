# Lý thuyết thông tin trên Polymarket: entropy, KL và Kelly sizing

Nguồn gốc: X post của [@Dipper_pol](https://x.com/dipper_pol/status/2051269768619971071), đăng ngày 2026-05-04. Tweet public chỉ chứa link `t.co`, trỏ tới X Article `2046494967573417984`; khi đọc bằng trình duyệt, URL hiển thị là [x.com/Dipper_pol/article/2051269768619971071](https://x.com/Dipper_pol/article/2051269768619971071).

Tiêu đề gốc: "Information Theory on Polymarket: How 77-year old formula prints million for quants".

Ghi chú: đây là bản tổng hợp/lược giải tiếng Việt có kiểm tra chéo nguồn, không phải bản dịch nguyên văn. Các claim như Shannon đạt khoảng 28%/năm, Thorp có nhiều năm không lỗ, ví đơn lẻ kiếm khoảng 340K USD nhờ tín hiệu trước tin công khai, hoặc ngưỡng KL 0.05/0.10/0.30 bit là claim/heuristic trong bài gốc hoặc nguồn thứ cấp; tài liệu này giữ chúng như luận điểm cần kiểm chứng bằng dữ liệu trước khi dùng live. Nội dung không phải lời khuyên đầu tư.

Nguồn đọc thêm:

- X post gốc: [@Dipper_pol/status/2051269768619971071](https://x.com/dipper_pol/status/2051269768619971071).
- Polymarket API overview: [Gamma, Data, CLOB API](https://docs.polymarket.com/api-reference/introduction).
- Polymarket orderbook/WebSocket: [Orderbook](https://docs.polymarket.com/trading/orderbook), [WebSocket overview](https://docs.polymarket.com/market-data/websocket/overview).
- Shannon 1948: [A Mathematical Theory of Communication](https://doi.org/10.1002/j.1538-7305.1948.tb00917.x).
- Kelly 1956: [A New Interpretation of Information Rate](https://doi.org/10.1109/TIT.1956.1056803).
- Kullback & Leibler 1951: [On Information and Sufficiency](http://dx.doi.org/10.1214/aoms/1177729694).
- Jaynes 1957/max entropy overview: [Jaynes and the Principle of Maximum Entropy](https://www.sfipress.org/14-jaynes-1957).

## Ý chính

Luận điểm trung tâm của bài X: nhiều trader Polymarket đang nhìn market như một bảng giá xác suất, nhưng chưa đo được lượng thông tin thật sự trong mỗi quyết định. Bài viết đề xuất dùng ba công cụ từ lý thuyết thông tin:

1. Entropy để đo mức bất định của một market nhị phân.
2. KL-divergence để đo khoảng cách giữa xác suất của model và xác suất thị trường.
3. Max-entropy để hợp nhất nhiều tín hiệu mâu thuẫn mà không nhồi thêm giả định ẩn.
4. Đạo hàm entropy theo thời gian để phát hiện cú sụp bất định bất thường, có thể báo hiệu dòng tiền biết trước thông tin.

Với bot Polymarket, giá trị thực dụng không nằm ở câu chuyện lịch sử Shannon/Thorp, mà ở việc biến mỗi market thành một pipeline định lượng:

```text
price/orderbook -> entropy -> model probability -> KL edge -> risk gate -> Kelly/cap sizing -> execution -> post-trade learning
```

Nếu pipeline này được backtest và kiểm soát rủi ro đúng, nó giúp tránh hai lỗi phổ biến: trade vì cảm giác có edge nhưng không đo được edge, và size lệnh theo cảm xúc thay vì theo xác suất, thanh khoản và drawdown.

## 1. Bài X thực chất nói gì

Bài gốc mở bằng câu chuyện Claude Shannon và Edward Thorp:

- Shannon là người đặt nền móng cho information theory, trong đó entropy đo mức bất định/thông tin của một phân phối xác suất.
- Kelly dùng information theory để suy ra tốc độ tăng trưởng vốn tối ưu khi người chơi có lợi thế xác suất.
- Thorp đem Kelly vào blackjack rồi sang thị trường tài chính.
- Bài viết lập luận rằng Polymarket là venue mới cho cùng một khung toán: nếu giá thị trường là xác suất, thì edge cũng có thể đo bằng đơn vị thông tin.

Từ đó, bài gốc đưa ra ba use-case:

- Đo edge bằng KL-divergence trước khi đặt lệnh.
- Hợp nhất tín hiệu bằng nguyên lý maximum entropy.
- Theo dõi entropy collapse để bắt các pha giá di chuyển mạnh trước khi tin tức công khai.

Điểm cần giữ tỉnh táo: bài viết dùng ngôn ngữ marketing khá mạnh. KL-divergence không tự động bằng lợi nhuận; entropy collapse không tự động bằng insider; max-entropy không thay thế calibration/backtest. Những công cụ này hữu ích khi đặt vào risk engine, không phải khi dùng như trigger độc lập.

## 2. Entropy: đo độ bất định của market

Với market nhị phân YES/NO, nếu giá YES là `p`, entropy theo Shannon là:

```text
H(p) = -p * log2(p) - (1 - p) * log2(1 - p)
```

Diễn giải:

- `H(0.50) = 1 bit`: market bất định tối đa.
- `H(0.95) ~= 0.286 bit`: market gần như đã biết kết quả.
- `H(0)` hoặc `H(1) = 0`: outcome đã chắc chắn, không còn thông tin để khai thác.
- `H(p) = H(1 - p)`: market 35% và 65% có cùng mức bất định, chỉ khác hướng.

Với Polymarket, entropy trả lời câu hỏi: market này còn bao nhiêu bất định để model có thể cải thiện? Một market giá 0.50 không nhất thiết là cơ hội tốt; nó chỉ nói rằng thị trường đang bất định. Cơ hội xuất hiện khi xác suất nội bộ của ta khác thị trường theo cách đã được kiểm chứng.

Ví dụ:

```text
Market A: q = 0.50 -> H(q) = 1.000 bit
Market B: q = 0.95 -> H(q) = 0.286 bit
Market C: q = 0.35 -> H(q) = 0.934 bit
```

Nếu bot chỉ chọn market có entropy cao, nó sẽ chọn nhiều market 50/50 nhưng chưa chắc có edge. Entropy là bộ lọc "độ mở thông tin", không phải tín hiệu mua/bán.

## 3. KL-divergence: đo khoảng cách giữa model và thị trường

Giả sử:

- `p` là xác suất YES do model của ta ước lượng.
- `q` là giá YES trên thị trường, xem như xác suất implied của market.

Với market nhị phân:

```text
D_KL(p || q) =
  p * log2(p / q)
  + (1 - p) * log2((1 - p) / (1 - q))
```

KL-divergence đo lượng thông tin, tính bằng bit, mà phân phối `p` khác phân phối `q`. Nếu `p = q`, KL bằng 0. Nếu `p` lệch xa `q`, KL tăng.

Ví dụ từ bài gốc:

```text
Market price q = 0.35
Model estimate p = 0.55

D_KL(p || q) ~= 0.120 bit
```

Cùng ví dụ đó, nếu mua YES ở giá 0.35:

```text
Expected profit/share = p - q = 0.55 - 0.35 = 0.20 USDC
Expected ROI before costs = (p - q) / q ~= 57.1%
```

Điểm quan trọng: `D_KL` và EV không thay thế nhau.

- EV cho biết kỳ vọng tiền trên mỗi share nếu model đúng.
- KL cho biết mức khác biệt thông tin giữa model và market.
- Kelly cho biết size tối đa theo tăng trưởng log vốn.
- Liquidity/slippage/fees quyết định lệnh có thực thi được hay không.

Bài gốc dùng ngưỡng:

```text
0.00 bit     -> không có edge
~0.05 bit    -> yếu, dễ bị phí/spread ăn hết
0.10-0.20    -> có thể đáng trade
>0.30 bit    -> cần kiểm tra lại model/math
```

Không nên hard-code các ngưỡng này như chân lý. Chúng là prior để backtest. Một market thanh khoản mỏng có KL cao vẫn có thể không trade được; một market rất thanh khoản có KL thấp nhưng ổn định có thể đáng size nhỏ.

## 4. Vì sao "edge in bits" không đủ để vào lệnh

Bài gốc có câu mạnh rằng KL "là edge". Về toán, cần diễn giải chặt hơn:

- Trong khung Kelly/log-growth với odds hợp lý, thông tin phụ trội có liên hệ với tốc độ tăng trưởng vốn kỳ vọng.
- Trong thị trường thật, odds không sạch: có spread, fee, slippage, latency, partial fill, cancel risk, resolution risk và model risk.
- KL là một metric xếp hạng tín hiệu tốt, nhưng P&L live cần thêm risk gate.

Một rule tốt hơn cho bot:

```text
tradeable_edge =
  expected_value
  - estimated_fee
  - expected_slippage
  - latency_buffer
  - model_uncertainty_buffer
```

Chỉ khi `tradeable_edge > 0` và `D_KL` vượt ngưỡng đã backtest, bot mới được phép size lệnh.

## 5. Kelly sizing trên YES/NO share

Nếu mua YES ở giá `q` với xác suất nội bộ `p`, full-Kelly fraction theo bankroll là:

```text
f_yes = (p - q) / (1 - q)
```

Nếu `p <= q`, không mua YES. Nếu muốn mua NO, đặt `p_no = 1 - p`, `q_no = 1 - q`, hoặc dùng công thức tương đương:

```text
f_no = (q - p) / q
```

Với ví dụ `p = 0.55`, `q = 0.35`:

```text
f_yes = (0.55 - 0.35) / (1 - 0.35)
      = 0.20 / 0.65
      ~= 30.8% bankroll
```

Full Kelly quá hung hãn trong môi trường model có sai số. Với bot live, nên dùng fractional Kelly:

```text
size_fraction = min(
  kelly_fraction * kelly_multiplier,
  max_market_exposure,
  max_daily_risk_budget,
  liquidity_cap
)
```

Trong đó `kelly_multiplier` thường nên nhỏ hơn hoặc bằng 0.25 cho hệ thống chưa chứng minh live. Tài liệu [section-3-kelly-criterion.md](section-3-kelly-criterion.md) đã nêu cùng hướng: quarter-Kelly thực dụng hơn full Kelly vì giảm drawdown và giảm tác hại khi model overconfident.

## 6. Max-entropy signal fusion

Bài gốc nêu bài toán: model có nhiều tín hiệu mâu thuẫn, ví dụ:

- base rate lịch sử: 40%;
- news model: 60%;
- orderbook: 50%.

Cách làm ngây thơ là lấy trung bình. Vấn đề:

- Tín hiệu không độc lập.
- Nguồn mạnh/yếu bị cân bằng như nhau.
- Backtest dễ overfit nếu tự chỉnh trọng số bằng tay.
- Một tin tức có thể đã phản ánh trong orderbook, dẫn đến double-count.

Nguyên lý maximum entropy nói: khi chỉ biết một số ràng buộc, chọn phân phối có entropy lớn nhất trong tập phân phối thỏa các ràng buộc đó. Nói thực dụng hơn: chỉ dùng thông tin đã có, phần chưa biết giữ bất định tối đa.

Trong implementation, có ba mức:

### Mức 1: weighted probability

Phù hợp cho bản đầu:

```text
p_fused = sum(w_i * p_i) / sum(w_i)
```

Dễ hiểu, nhưng không tốt khi xác suất gần 0 hoặc 1.

### Mức 2: weighted logit pooling

Ổn hơn cho thị trường odds:

```text
logit(p_fused) = sum(w_i * logit(p_i)) / sum(w_i)
```

Cách này hợp nhất trên log-odds thay vì xác suất thô, tránh làm phẳng tín hiệu quá mức.

### Mức 3: constrained optimization

Khi hệ thống lớn hơn, có thể tối ưu:

```text
maximize    H(P)
subject to  E_P[f_j(X)] = observed_constraint_j
```

Hoặc tối thiểu hóa weighted KL giữa phân phối fused và các signal priors. Đây mới là MaxEnt đúng nghĩa. Bản trong bài X nên xem là minh họa, không phải solver đầy đủ.

## 7. Entropy collapse: phát hiện market biết trước tin

Với chuỗi giá `q(t)`, ta tính:

```text
H(t) = H(q(t))
dH(t) = H(t) - H(t - 1)
```

Nếu giá chạy nhanh từ vùng 0.50 về 0.80 hoặc 0.20, entropy giảm mạnh. Bài gốc gọi đây là entropy collapse và gợi ý dùng nó để phát hiện dòng tiền có thông tin trước tin công khai.

Rule cảnh báo cơ bản:

```text
alert if dH(t) < -k * rolling_std(dH)
```

Với `k = 3`, đây là ngưỡng 3-sigma. Nhưng không nên chỉ nhìn entropy. Một alert tốt cần thêm:

- volume spike;
- order size concentration;
- số ví tham gia và mức tập trung theo ví;
- bid/ask spread trước và sau cú move;
- tin công khai trong cùng cửa sổ thời gian;
- thay đổi liquidity ở các market liên quan.

Entropy collapse là detector bất thường, không phải bằng chứng insider. Nó có thể đến từ tin chậm, liquidity mỏng, market maker update quote, bot arbitrage, hoặc một lệnh lớn của whale không có thông tin thật.

## 8. Blueprint áp dụng vào `polimarket-bet`

Tài liệu này có thể map thành pipeline cho bot như sau.

### 8.1 Market ingestion

Nguồn dữ liệu:

- Gamma API để lấy metadata market/event.
- CLOB API để lấy orderbook, midpoint, spread, last trade.
- WebSocket market channel để lấy `book`, `price_change`, `last_trade_price`, `best_bid_ask`.

Output cần normalize:

```text
market_id
condition_id
yes_token_id
no_token_id
price_yes
best_bid_yes
best_ask_yes
mid_yes
spread
depth_at_1pct
volume_5m
timestamp
```

### 8.2 Probability engine

Mỗi market có thể có nhiều estimator:

- `base_rate_model`: xác suất từ lịch sử tương tự.
- `news_model`: xác suất từ tin mới.
- `orderbook_model`: xác suất từ microstructure.
- `cross_market_model`: xác suất từ market liên quan.
- `manual_override`: xác suất/constraint do operator nhập.

Mỗi estimator trả về:

```text
p_yes
confidence
source
freshness_seconds
calibration_score
```

### 8.3 Information metrics

Sau khi có `p_model` và `p_market`:

```text
entropy_market = H(p_market)
entropy_model = H(p_model)
kl_bits = D_KL(p_model || p_market)
ev_yes = p_model - ask_yes
ev_no = (1 - p_model) - ask_no
```

Chỉ tính trade bằng executable price (`ask_yes`, `ask_no`), không dùng midpoint để tự lừa mình.

### 8.4 Risk gate

Một lệnh chỉ được qua nếu:

```text
kl_bits >= min_kl_bits
ev_after_cost > min_ev
spread <= max_spread
depth >= min_depth
freshness_seconds <= max_signal_age
market_exposure_after <= max_market_exposure
cluster_exposure_after <= max_cluster_exposure
daily_var_after <= max_daily_var
```

### 8.5 Execution

Execution nên tách khỏi signal:

- Signal chỉ đề xuất side/size/limit.
- Execution kiểm tra book lần cuối.
- Limit price phải có slippage cap.
- Không chase giá sau khi entropy collapse nếu spread mở rộng quá mạnh.
- Sau fill, ghi lại snapshot orderbook, signal, KL, EV, size và reason code.

### 8.6 Learning loop

Sau khi market resolve:

```text
prediction -> realized outcome -> Brier score/log loss -> estimator calibration -> threshold update
```

Mục tiêu không phải chỉ xem lệnh thắng/thua, mà xem model có calibrated không. Một model dự báo 70% nên đúng xấp xỉ 70% trong bucket tương ứng. Nếu không calibrated, KL và Kelly sizing đều nguy hiểm.

## 9. Các failure mode quan trọng

### Model overconfidence

KL tăng rất nhanh khi `p_model` gần 0 hoặc 1. Nếu model tự tin sai, bot sẽ size lớn đúng lúc rủi ro nhất. Luôn clip xác suất, ví dụ `[0.01, 0.99]`, và phạt model chưa calibrated.

### Market price không phải xác suất sạch

Giá Polymarket phản ánh xác suất cộng với phí, spread, funding opportunity cost, latency, settlement risk, oracle/resolution risk và vị thế tồn kho của market maker.

### Double-count tín hiệu

Tin tức có thể đã nằm trong orderbook. Nếu news model và orderbook model cùng đọc một sự kiện, cộng cả hai như tín hiệu độc lập sẽ phóng đại edge.

### Entropy collapse sau tin chậm

Nếu bot lấy tin chậm hơn thị trường, entropy collapse chỉ báo rằng mình đã muộn. Detector cần timestamp tin công khai để phân biệt "early signal" và "late reaction".

### Liquidity illusion

KL/EV cao trên market mỏng thường không thực thi được ở size đáng kể. Dùng depth theo executable side và mô phỏng fill theo orderbook, không dùng last price.

### Resolution risk

Prediction market có rủi ro diễn giải câu hỏi. Market price có thể lệch vì trader đang định giá ambiguity, không phải vì họ sai xác suất.

## 10. Implementation sketch

Đoạn dưới là sketch độc lập để chuyển ý tưởng thành module metric; không copy từ bài gốc.

```python
import math


EPS = 1e-6


def clamp_prob(p: float, eps: float = EPS) -> float:
    return min(1.0 - eps, max(eps, p))


def binary_entropy_bits(p: float) -> float:
    p = clamp_prob(p)
    q = 1.0 - p
    return -(p * math.log2(p) + q * math.log2(q))


def binary_kl_bits(p_model: float, p_market: float) -> float:
    p = clamp_prob(p_model)
    q = clamp_prob(p_market)
    return (
        p * math.log2(p / q)
        + (1.0 - p) * math.log2((1.0 - p) / (1.0 - q))
    )


def kelly_yes_fraction(p_model: float, ask_yes: float) -> float:
    p = clamp_prob(p_model)
    c = clamp_prob(ask_yes)
    if p <= c:
        return 0.0
    return (p - c) / (1.0 - c)


def kelly_no_fraction(p_model: float, ask_no: float) -> float:
    p_no = 1.0 - clamp_prob(p_model)
    c = clamp_prob(ask_no)
    if p_no <= c:
        return 0.0
    return (p_no - c) / (1.0 - c)
```

Một record signal nên có đầy đủ metric:

```text
market_id
p_market
p_model
entropy_market_bits
kl_bits
side
ask_price
ev_per_share
kelly_fraction_raw
kelly_fraction_used
risk_gate_passed
reject_reason
```

## 11. Luận điểm thực dụng cho bot

Bài X đáng lưu vì nó đưa ra cách nói rõ ràng cho một vấn đề cốt lõi: bot không nên chỉ hỏi "giá có rẻ không?", mà nên hỏi:

```text
Mình có bao nhiêu thông tin hơn thị trường?
Thông tin đó còn mới không?
Thông tin đó có chuyển thành EV sau phí/slippage không?
Size tối đa theo log-growth là bao nhiêu?
Drawdown sẽ ra sao nếu model đang overconfident?
```

Với Polymarket, information theory không phải công thức in tiền. Nó là language để thống nhất forecast, pricing, signal ranking và risk sizing trong cùng một hệ đo. Nếu thiếu calibration và execution discipline, "edge in bits" chỉ là một cách mới để đặt lệnh quá lớn.

## 12. Checklist triển khai an toàn

- Thêm metric entropy/KL ở tầng signal, không đặt lệnh tự động ngay.
- Backfill vài tuần price history/orderbook nếu có thể; nếu không, bắt đầu ghi dữ liệu từ bây giờ.
- Bucket dự báo theo `p_model` để đo Brier score/log loss.
- So sánh `kl_bits` với realized P&L sau phí, không chỉ với winrate.
- Chạy shadow mode ít nhất vài trăm signal.
- Bật size bằng paper trading trước.
- Khi live, dùng quarter-Kelly hoặc thấp hơn, cộng hard cap theo market/cluster/day.
- Alert entropy collapse chỉ gửi cảnh báo nghiên cứu ban đầu; chưa cho phép auto-chase.
- Ghi mọi reject reason để biết bot đang bị chặn bởi spread, depth, latency hay model uncertainty.

## 13. Kết luận

Tài liệu gốc hữu ích nhất ở ba điểm:

- Đưa entropy vào Polymarket như thước đo bất định.
- Dùng KL-divergence để xếp hạng market theo mức lệch giữa model và giá.
- Nối edge với Kelly/risk sizing thay vì chỉ nhìn winrate.

Nhưng để dùng trong `polimarket-bet`, cần sửa cách diễn giải:

- KL không tự động là lợi nhuận; nó là metric thông tin.
- Max-entropy fusion cần calibration và kiểm soát double-count.
- Entropy collapse chỉ là anomaly detector.
- Kelly phải bị giảm bằng fractional multiplier và hard cap.

Phiên bản production nên coi đây là một lớp scoring bổ sung trong pipeline, đứng trước risk gate và execution engine, không phải một chiến lược độc lập.
