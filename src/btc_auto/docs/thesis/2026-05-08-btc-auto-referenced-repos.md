# Danh sách repo tham khảo cho btc_auto

Tài liệu này tổng hợp các repository bên ngoài được nhắc trong [src/btc_auto/docs](src/btc_auto/docs), kèm thông tin kỹ thuật về chiến lược và phần chức năng đã hoặc được thiết kế để tích hợp vào module btc_auto.

## Bảng tổng quan nhanh

| Repo | Vai trò tham khảo chính | Hướng tích hợp vào btc_auto |
| --- | --- | --- |
| Parallax-Trading/polymarket-copy-trading-bot | Copy-trading theo wallet, arb 2 chiều YES/NO, scheduler 5 phút, vòng đời lệnh và settlement | Port chọn lọc feed copy + window scheduler + guard/risk; không nhập runtime Node.js nguyên khối |
| djienne/Polymarket-bot | Pair accumulator (Gabagool), Smart Ape, realtime orderbook/feed, adaptive optimizer, resilience | Port theo plugin strategy/realtime/sizing, giữ nguyên BTCExecutor và pipeline hiện có |
| aulekator/Polymarket-BTC-15-Minute-Trading-Bot | Bộ tín hiệu microstructure + sentiment + signal fusion | Port thuật toán tín hiệu vào lớp signal native, không import kiến trúc runner bên ngoài |
| joicodev/polymarket-bot | Primary probability engine dựa trên strike/time/volatility | Dùng làm nền cho thiết kế xác suất chính (Black-Scholes + EWMA + logit adjustment) |
| JLowo/gengar_polymarket_bot | Brownian motion probability gate | Tích hợp Brownian gate làm filter/xác suất bổ sung hoặc fallback khi ML cold-start |

## Chi tiết theo repo

### 1) Parallax-Trading/polymarket-copy-trading-bot

- URL repo: <https://github.com/Parallax-Trading/polymarket-copy-trading-bot>
- Strategy/ý tưởng chính:
- Copy-trading dựa trên activity feed của wallet mục tiêu (poll `/trades`).
- Arb hai chiều YES/NO theo cửa sổ BTC 5 phút.
- Quản lý vòng đời lệnh và PnL theo logic strategy-level.
- Các phần được thiết kế tích hợp vào btc_auto:
- `BTCWindowScheduler` cho slug thị trường `btc-updown-5m-<unix_ts>`.
- `ParallaxActivityFeed` để lấy tín hiệu copy nhanh hơn monitor vị thế theo `/positions`.
- Guard trước executor: staleness, slippage, cap theo market/giờ/tổng.
- Mở rộng đường arb hiện có bằng dữ liệu depth thời gian thực.
- `parallax_pnl` để kiểm soát rolling loss theo giờ.
- Các phần chủ động không port hoặc chưa bật mặc định:
- Không port CLOB signer/runtime Node.js; vẫn dùng `BTCExecutor`.
- Maker ladder và merge/redeem để trạng thái disabled/default-safe ở giai đoạn đầu.
- Tham chiếu tài liệu:
- [src/btc_auto/docs/2026-05-08-design-parallax-copy-trading-bot-integration.md](src/btc_auto/docs/2026-05-08-design-parallax-copy-trading-bot-integration.md#L1)

### 2) djienne/Polymarket-bot

- URL repo: <https://github.com/djienne/Polymarket-bot>
- Strategy/ý tưởng chính:
- Gabagool pair-cost arbitrage và pair accumulation.
- Smart Ape cho BTC khung 15 phút.
- Scanner/orderbook realtime và cơ chế resilience.
- AutoOptimizer và Kelly dựa trên lịch sử giao dịch.
- Các phần được thiết kế tích hợp vào btc_auto:
- `PairAccumulatorStrategy` và `SmartApeStrategy` như plugin strategy native.
- `RealtimeMarketFeed` + `OrderbookCache` + fallback REST.
- `lead_lag`, `adaptive_optimizer`, `sizing_history`, `resilience` làm module hỗ trợ.
- Ưu tiên strategy có thứ tự xác định (arb -> accumulator -> dca -> smart ape -> primary/momentum).
- Các phần chủ động không port:
- Không import full runner, không thay `BTCExecutor`, không thêm private client/UI/web server từ upstream.
- Không chuyển sang `py-clob-client` upstream vì repo hiện tại đã dùng luồng ký lệnh riêng.
- Tham chiếu tài liệu:
- [src/btc_auto/docs/2026-05-08-design-djienne-polymarket-bot-integration.md](src/btc_auto/docs/2026-05-08-design-djienne-polymarket-bot-integration.md#L1)

### 3) aulekator/Polymarket-BTC-15-Minute-Trading-Bot

- URL repo: <https://github.com/aulekator/Polymarket-BTC-15-Minute-Trading-Bot>
- Strategy/ý tưởng chính:
- Tập tín hiệu thị trường bản địa Polymarket: orderbook imbalance, tick velocity, spike/reversion.
- Tín hiệu liên thị trường/sentiment: spot-vs-polymarket divergence, Deribit PCR, Fear & Greed.
- Cơ chế signal fusion có trọng số và learning feedback.
- Các phần được thiết kế tích hợp vào btc_auto:
- Thêm lớp `MarketSignalLayer` native để đánh giá và hợp nhất tín hiệu.
- Chạy theo policy shadow/confirm/fusion trước khi ảnh hưởng quyết định lệnh live.
- Kết hợp với pipeline đang có: PrimaryProbability, EV/Bayesian/Brownian gate, ranking hiện hữu.
- Các phần chủ động không port:
- Không import NautilusTrader runtime, không Redis mode switch, không thay kiến trúc thực thi hiện có.
- Tham chiếu tài liệu:
- [src/btc_auto/docs/2026-05-08-design-aulekator-signal-layer-integration.md](src/btc_auto/docs/2026-05-08-design-aulekator-signal-layer-integration.md#L1)

### 4) joicodev/polymarket-bot

- URL repo: <https://github.com/joicodev/polymarket-bot>
- Strategy/ý tưởng chính:
- Primary probability engine cho binary market dựa trên strike, thời gian còn lại, biến động và điều chỉnh logit.
- Dùng xác suất mô hình làm đầu vào chính cho chọn hướng, EV, Bayesian update, Kelly sizing.
- Các phần được thiết kế tích hợp vào btc_auto:
- Thiết kế `PrimaryProbabilityConfig` và engine xác suất chính trong pipeline selector.
- Thứ tự ưu tiên nguồn xác suất rõ ràng: posterior -> primary -> ml -> bm -> score proxy.
- Cho phép primary engine hoạt động độc lập khi ML chưa đủ dữ liệu.
- Tham chiếu tài liệu:
- [src/btc_auto/docs/2026-05-07-implementation-plan-primary-probability-engine.md](src/btc_auto/docs/2026-05-07-implementation-plan-primary-probability-engine.md#L1)
- [src/btc_auto/docs/hermes-agents.md](src/btc_auto/docs/hermes-agents.md#L20)

### 5) JLowo/gengar_polymarket_bot

- URL repo: <https://github.com/JLowo/gengar_polymarket_bot>
- Strategy/ý tưởng chính:
- Brownian motion probability để ước lượng xác suất theo độ dịch chuyển giá BTC và thời gian còn lại.
- Dùng như gate bổ sung để giảm lệnh sai và làm fallback xác suất khi ML cold-start.
- Các phần được thiết kế tích hợp vào btc_auto:
- `BrownianGateConfig` và hàm tính xác suất BM với realized volatility thích ứng.
- Kiểm tra directional alignment để tránh xác suất cao giả khi giá đi ngược hướng tín hiệu.
- Tích hợp sau Bayesian gate theo thiết kế lọc nhiều lớp.
- Tham chiếu tài liệu:
- [src/btc_auto/docs/2026-05-07-design-brownian-gate-integration.md](src/btc_auto/docs/2026-05-07-design-brownian-gate-integration.md#L1)
- [src/btc_auto/docs/hermes-agents.md](src/btc_auto/docs/hermes-agents.md#L20)

## Ghi chú phạm vi

- Phạm vi tài liệu này chỉ bao gồm các tham chiếu repo xuất hiện trong [src/btc_auto/docs](src/btc_auto/docs).
- Các package/dependency như `py-clob-client`, `web3.py`, `ethers` không được tính là repository tham khảo vì đây là phụ thuộc kỹ thuật, không phải nguồn repo chiến lược.
