# Stack bot Polymarket kiếm 1 triệu USD: bản tóm tắt tiếng Việt

Nguồn gốc: bài X Article của [@antpalkin](https://x.com/antpalkin/status/2046654122892403188), đăng ngày 2026-04-21.

Ghi chú: đây là bản tóm tắt/lược dịch có cấu trúc, không phải bản dịch nguyên văn. Các số liệu về PnL, lợi nhuận, độ trễ và hiệu suất bot là tuyên bố trong bài gốc, chưa được xác minh độc lập trong tài liệu này. Nội dung không phải lời khuyên đầu tư.

## Ý chính

Bài gốc phân tích một stack công cụ được cho là đứng sau ví Polymarket `coinman2`, ví có PnL lũy kế khoảng 1.003.450 USD, 3.062 dự đoán và một giao dịch thắng lớn nhất khoảng 113,8 nghìn USD.

Luận điểm chính: lợi thế không đến từ "dự đoán siêu phàm", mà từ việc khai thác độ trễ giữa giá tài sản gốc trên Binance và giá hợp đồng short-duration crypto trên Polymarket. Khi Binance đã phản ánh biến động nhưng order book Polymarket vẫn còn giá cũ, bot có thể tính xác suất hợp lý, định cỡ vị thế và khớp lệnh nhanh hơn người giao dịch thủ công.

Theo bài gốc, độ trễ trung bình từng khoảng 12 giây trong năm 2024 và bị cạnh tranh ép xuống còn khoảng 2,7 giây ở Q1 2026. Với máy, 2,7 giây vẫn là một khoảng rất lớn.

## Cơ chế edge

Ví dụ trong bài:

- Một market BTC 15 phút bắt đầu ở 50/50.
- Sau 10 phút, BTC giảm 0,6% trên Binance trong 30 giây.
- Xác suất "BTC thấp hơn khi hết hạn" có thể đã tăng mạnh, nhưng Polymarket vẫn hiển thị odds cũ.
- Bot đọc WebSocket của Binance với latency rất thấp, so sánh với order book Polymarket, tính edge, định cỡ vị thế theo Kelly Criterion hoặc biến thể an toàn hơn, rồi đặt lệnh qua CLOB API.
- Khi Polymarket điều chỉnh sau đó, vị thế có thể được đóng có lời.

Vòng lặp này có thể lặp lại hàng trăm lần mỗi ngày. Bài gốc mô tả đây là latency arbitrage ở quy mô công nghiệp, không phải phép màu.

## Vì sao khoảng trễ tồn tại

Polymarket là prediction market phi tập trung. Giá chỉ thay đổi khi có trader đặt hoặc khớp lệnh, không có một bàn market-making tập trung liên tục refresh quote theo thời gian thực.

Khi Binance biến động nhanh, phía "đúng" của hợp đồng có thể chưa được repricing ngay. Khoảng trống giữa fair value theo dữ liệu ngoài và giá còn hiển thị trên Polymarket chính là nơi bot tìm edge.

Khoảng trễ này đang thu hẹp vì ngày càng nhiều bot tham gia. Vì vậy, bài gốc xem đây là một cuộc đua về tốc độ, dữ liệu, quản trị rủi ro và chất lượng execution.

## Hạ tầng API Polymarket

Bài gốc nhắc đến hạ tầng Polymarket trước khi nói về AI. Theo tài liệu chính thức hiện tại, các bề mặt chính gồm:

- [Gamma API](https://docs.polymarket.com/api-reference/introduction): market, event, tag, series, comment, sport, search và public profile.
- [Data API](https://docs.polymarket.com/api-reference/introduction): position, trade, activity, holder data, open interest, leaderboard và builder analytics.
- [CLOB API](https://docs.polymarket.com/api-reference/introduction): order book, price, midpoint, spread, price history, đặt lệnh và hủy lệnh.
- [Bridge API](https://docs.polymarket.com/api-reference/introduction): nạp/rút qua bridge proxy.
- [Real-Time Data Socket](https://docs.polymarket.com/market-data/websocket/rtds): WebSocket cho comment, crypto price và equity price.

Lưu ý cập nhật: bài gốc nhắc `py-clob-client`, còn tài liệu chính thức hiện tại dùng package [py-clob-client-v2](https://docs.polymarket.com/api-reference/clients-sdks).

## Stack công cụ theo lớp

### Lớp 0: nền tảng Polymarket

| Công cụ | Vai trò |
| --- | --- |
| [Polymarket/agents](https://github.com/Polymarket/agents) | Framework agent chính thức, nối Gamma API, CLOB API, LangChain và vector database. |
| [polyterm](https://github.com/NYTEMODEONLY/polyterm) | Dashboard terminal cho whale tracking, arbitrage scan, insider detection, so sánh Kalshi và chấm điểm risk market. |

### Lớp 1: brain

| Công cụ | Vai trò |
| --- | --- |
| Claude | Reasoning engine để đọc market, ước lượng xác suất, so với giá hiện tại và nhận diện edge. |
| [Qwen3-Coder](https://github.com/QwenLM/Qwen3-Coder) | Coding LLM mã nguồn mở, dùng để theo dõi hiệu suất và tự sửa module. |
| [G0DM0D3](https://github.com/elder-plinius/G0DM0D3) | Interface AI ít ràng buộc hơn, dùng cho các thesis thị trường nhạy cảm hoặc khó chịu. |
| [Claude Squad](https://github.com/smtg-ai/claude-squad) | Chạy nhiều instance Claude song song theo từng domain như chính trị, crypto, thể thao. |

Điểm bài gốc nhấn mạnh: khác biệt lớn không chỉ nằm ở khả năng dự đoán, mà ở risk management. Bot sống sót nhờ default thận trọng, xử lý lỗi tốt, giới hạn đòn bẩy và kill switch.

### Lớp 2: orchestration

| Công cụ | Vai trò |
| --- | --- |
| [Agency Agents](https://github.com/msitarzewski/agency-agents) | Debate theo role: bull agent, bear agent và risk manager. |
| [ClaudeAgent OneClick](https://github.com/cvxv666/ClaudeAgentOneClick) | Deploy agent Claude nhanh để theo dõi thị trường 24/7. |
| [MiroThinker](https://github.com/MiroMindAI/MiroThinker) | Bắt buộc bot giải thích lý do vào lệnh trước khi giao dịch. |
| [Superpowers](https://github.com/obra/superpowers) | Mở rộng agent với web access, file operation và API call. |
| [TradingAgents](https://github.com/TauricResearch/TradingAgents) | Multi-agent framework gom tín hiệu từ fundamental, technical và sentiment analyst. |

Mục tiêu của lớp này là biến reasoning thành hành động có kiểm soát. Một agent chỉ "có ý kiến" là chưa đủ; nó cần workflow, quyền hạn, veto risk và log quyết định.

### Lớp 3: data và market signals

| Công cụ | Vai trò |
| --- | --- |
| [OpenBB](https://github.com/OpenBB-finance/OpenBB) | Bộ dữ liệu tài chính/macro/crypto/news kiểu Bloomberg mã nguồn mở. |
| [Dexter](https://github.com/virattt/dexter) | Deep research tự động cho filing, transcript, report và tài liệu phân tích. |
| [financial-datasets MCP Server](https://github.com/financial-datasets/mcp-server) | Đưa dữ liệu tài chính đã typed và validate vào context của LLM qua MCP. |
| [Crucix](https://github.com/calesthio/Crucix) | Aggregator on-chain để đọc chuyển động whale trên Polygon. |
| [fredapi](https://github.com/mortada/fredapi) | Wrapper Python cho dữ liệu FRED như CPI, thất nghiệp, yield curve. |
| [Binance Collector](https://github.com/txbabaxyz/mlmodelpoly) | Tính fair value và hướng ngắn hạn cho BTC/ETH contract. |
| [Polymarket Assistant Tool](https://github.com/FiatFiorino/polymarket-assistant-tool) | Indicator engine chuyển order book và price action thành tín hiệu dùng được. |
| [lightweight-charts](https://github.com/tradingview/lightweight-charts) | Charting library của TradingView để dựng dashboard realtime. |

Đây là "mắt" của bot. Nếu dữ liệu sai, chậm hoặc thiếu, phần AI phía sau chỉ làm cho sai lầm trông có vẻ hợp lý hơn.

### Lớp 4: market intelligence

| Công cụ | Vai trò |
| --- | --- |
| [Polyscope](https://thepolyscope.com) | Quét nhiều market, cảnh báo whale, probability shift và volume spike qua Telegram. |
| [Polywhaler](https://polywhaler.com) | Theo dõi giao dịch whale từ 10 nghìn USD trở lên, insider detection và AI signal. |
| WHALES tracker trên Apify | Cross-reference Gamma, Data và CLOB để xuất smart-money consensus dạng JSON. |
| [HyperBuildX Polymarket Trading Bot](https://github.com/HyperBuildX/Polymarket-Trading-Bot) | Bot Rust latency thấp, xếp hạng copy-trade signal khi nhiều whale cùng vào một market. |
| [polymarketanalytics.com](https://polymarketanalytics.com) | Analytics công khai về trader PnL, biggest wins và so sánh Kalshi. |
| [polyrec](https://github.com/txbabaxyz/polyrec) | Dashboard terminal realtime kết hợp Chainlink oracle, Binance feed và order book depth. |
| [Polymarket-Trading-Bot](https://github.com/dylanpersonguy/Polymarket-Trading-Bot) | Framework TypeScript với nhiều chiến lược như arbitrage, momentum, market making, AI forecast, whale copy-trade và convergence. |

Lớp này tận dụng những gì cộng đồng đã xây sẵn: whale tracking, leaderboard, smart-money signal, dashboard và bot mẫu.

### Lớp 5: backtest và simulation

| Công cụ | Vai trò |
| --- | --- |
| [prediction-market-backtesting](https://github.com/evan-kolberg/prediction-market-backtesting) | Backtest strategy trên dữ liệu lịch sử Polymarket và Kalshi. |
| [polybot](https://github.com/ent0n29/polybot) | Hạ tầng execution và market-data có paper trading, Kafka, ClickHouse và Grafana. |

Bài gốc xem đây là lớp nhiều bot retail bỏ qua nhất. Một thesis có vẻ hợp lý vẫn có thể thua khi tính slippage, fee, latency, drawdown và crowding. Mọi strategy cần sống sót qua historical test và paper trading trước khi dùng vốn thật.

## Luồng tín hiệu hoàn chỉnh

```mermaid
flowchart LR
    A["Binance / Chainlink price feed"] --> B["Fair-value model"]
    C["Polymarket CLOB order book"] --> B
    D["Whale / smart-money signals"] --> E["Signal aggregator"]
    B --> E
    E --> F["Edge filter"]
    F --> G["Risk sizing and kill switch"]
    G --> H["Signed CLOB order"]
    H --> I["Position monitoring"]
    I --> J["Logs, backtest, paper trading feedback"]
    J --> E
```

## Người giao dịch thủ công so với bot

Bài gốc cho rằng bot tạo khoảng 206 nghìn USD trong một giai đoạn theo dõi, trong khi người giao dịch dùng logic tương tự tạo khoảng 100 nghìn USD. Chênh lệch được giải thích chủ yếu bằng execution, không phải dự báo.

Bốn lỗi phổ biến của người giao dịch thủ công:

- Vào lệnh muộn khi edge đã bị thị trường sửa.
- Định cỡ vị thế cảm tính, thường ngược với toán học kỳ vọng.
- Mệt mỏi khi phải theo dõi market liên tục trong nhiều giờ.
- Phản ứng xấu với drawdown: bỏ chiến lược đang có EV dương hoặc gấp thếp sau chuỗi thua.

Bot tốt không miễn nhiễm với thua lỗ, nhưng nó có thể nhất quán hơn nếu có giới hạn rủi ro cứng.

## Gợi ý áp dụng cho một hệ thống thật

Một hệ thống Polymarket bot nghiêm túc nên được xây theo thứ tự:

1. Kết nối dữ liệu giá gốc và order book Polymarket.
2. Tính fair value và edge bằng rule đơn giản trước, chưa cần LLM.
3. Thêm backtest với fee, slippage, latency và giới hạn thanh khoản.
4. Chạy paper trading đủ lâu để đo live drift so với backtest.
5. Thêm risk manager độc lập: max exposure, max daily loss, kill switch, stale-data guard.
6. Chỉ sau đó mới thêm agent/LLM để research, giải thích, chọn market hoặc điều chỉnh tham số.

LLM nên là lớp hỗ trợ quyết định và vận hành, không nên là nơi duy nhất quyết định vào lệnh bằng tiền thật.

## Rủi ro cần ghi nhớ

- Edge latency có thể biến mất khi cạnh tranh tăng.
- Backtest dễ bị sai nếu thiếu dữ liệu order book, fill probability hoặc slippage thực tế.
- Copy-trade whale có thể vào muộn, bị front-run hoặc theo nhầm ví đang thay đổi chiến lược.
- LLM có thể tạo lý do nghe hợp lý cho một trade xấu.
- API, rate limit, authentication, chain settlement và lỗi hạ tầng đều có thể biến edge nhỏ thành thua lỗ thật.

Kết luận thực dụng: bài gốc hữu ích như một bản đồ công cụ và kiến trúc, nhưng phần đáng triển khai trước tiên không phải "AI agent tự trade", mà là dữ liệu sạch, backtest đúng, paper trading, risk limit và execution có log đầy đủ.
