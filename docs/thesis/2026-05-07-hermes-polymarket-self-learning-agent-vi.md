# Hermes, agent tự học và cuộc đua bot trên Polymarket

Nguồn gốc: X post của [@0xMovez](https://x.com/0xMovez/status/2049891014249431141), đăng ngày 2026-04-30. Tweet này chỉ chứa link rút gọn tới X Article `2048428835230683136`.

Nguồn đọc được:

- Bản mirror/diễn giải tiếng Trung trên cnblogs: [Hermes 的 “自学” 交易代理](https://www.cnblogs.com/gyc567/p/19965396), đăng ngày 2026-05-02.
- Repo chính thức: [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent).
- Paper AFT/arXiv: [Unravelling the Probabilistic Forest: Arbitrage in Prediction Markets](https://arxiv.org/abs/2508.03474), bản AFT DOI [10.4230/LIPIcs.AFT.2025.27](https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.AFT.2025.27).

Ghi chú: đây là bản tổng hợp/lược giải tiếng Việt có kiểm tra chéo nguồn, không phải bản dịch nguyên văn. Các claim như tổng lợi nhuận bot hơn 60 triệu USD, 77% đến từ Crypto UP/DOWN, ví Gabagool22 từ 1.2K lên 868K USD hoặc Sharky6999 đạt winrate 95.2% được giữ dưới dạng claim từ bài gốc/mirror, chưa được xác minh độc lập trong tài liệu này. Nội dung không phải lời khuyên đầu tư.

## Ý chính

Luận điểm trung tâm của bài X/mirror là: Polymarket không còn chỉ là nơi retail dự đoán sự kiện, mà đang trở thành hạ tầng cho các bot/agent khai thác sai lệch giá có tính hệ thống. Nếu trước đây edge thuộc về người viết bot nhanh, hiểu order book và tự vận hành pipeline, thì thế hệ agent như Hermes hạ thấp rào cản bằng cách kết hợp bộ nhớ dài hạn, sinh skill, cron, browser/terminal tools và phản hồi từ kết quả giao dịch.

Bài gốc dùng Hermes Agent của NousResearch như biểu tượng cho một xu hướng rộng hơn: agent không cần "thông minh" theo nghĩa tự học bằng reinforcement learning thực thụ; chỉ cần ghi nhớ lịch sử, nén trajectory, rút kinh nghiệm thành skill có thể tái sử dụng, rồi chạy định kỳ với dữ liệu thị trường là đủ để biến một inefficiency thành quy trình sản xuất tín hiệu.

Với Polymarket, điểm hấp dẫn là thị trường có cấu trúc xác suất rõ: outcome liên quan nhau phải cộng về một vùng hợp lý. Khi giá YES/NO hoặc nhiều market logic liên kết bị lệch, bot có thể khóa lợi nhuận hoặc ít nhất lấy edge kỳ vọng. Paper AFT 2025 xác nhận có hai dạng arbitrage lớn trên Polymarket và ước tính khoảng 40 triệu USD lợi nhuận arbitrage đã được khai thác trong giai đoạn đo lường của nghiên cứu. Con số này làm nền cho claim lớn hơn trong bài X rằng lợi nhuận bot/agent đã vượt 60 triệu USD trong 2025-2026.

## 1. Tweet thực chất nói gì

Tweet của @0xMovez không chứa thread dài trong chính status. Qua oEmbed, nội dung public của tweet chỉ là một link `t.co`, trỏ tới X Article:

```text
https://x.com/i/article/2048428835230683136
```

Article này yêu cầu đăng nhập khi truy cập trực tiếp. Vì vậy bản tổng hợp này dựa trên mirror/diễn giải công khai đã ghi rõ ID tweet `2049891014249431141`, cộng thêm kiểm tra chéo với GitHub Hermes và paper Polymarket arbitrage.

Theo mirror, article gốc mở đầu bằng ba claim:

- Trong 2025-2026, bot/agent trên Polymarket đã tạo hơn 60 triệu USD lợi nhuận.
- Khoảng 77% lợi nhuận đó đến từ nhóm Crypto UP/DOWN, đặc biệt là market BTC 5 phút.
- Cách tận dụng inefficiency không nhất thiết phải viết bot từ đầu; có thể dùng agent tự cải tiến như Hermes, nạp logic bot sẵn có, rồi để agent sửa adapter, sizing và vòng lặp vận hành.

Điểm cần giữ tỉnh táo: số 60 triệu USD và 77% là claim của article, chưa thấy nguồn public trực tiếp trong tweet vì article bị khóa sau đăng nhập. Tuy nhiên hướng luận điểm "bot đang khai thác arbitrage có thật trên Polymarket" được củng cố bởi paper AFT/arXiv.

## 2. Hermes Agent là gì

Hermes Agent là dự án mã nguồn mở của NousResearch, tự mô tả là một agent có vòng lặp học từ trải nghiệm. Tại thời điểm kiểm tra ngày 2026-05-07, trang GitHub hiển thị khoảng 136K stars, 20.8K forks và giấy phép MIT.

Các thành phần quan trọng:

- Bộ nhớ dài hạn: Hermes lưu hội thoại, có tìm kiếm FTS5 và tóm tắt bằng LLM để truy hồi kinh nghiệm cũ.
- Skill system: agent có thể tạo skill mới sau các tác vụ phức tạp, lưu lại quy trình vào thư mục skill để tái sử dụng.
- Trajectory compression: lịch sử thao tác được nén lại để giảm context cost và giữ phần kinh nghiệm có ích.
- Tooling rộng: terminal, browser automation, MCP, nhiều backend môi trường như local, Docker, SSH, Modal, Daytona, Vercel Sandbox.
- Cron/scheduled automation: hỗ trợ chạy công việc định kỳ bằng ngôn ngữ tự nhiên, rất phù hợp với pipeline monitor market.
- Multi-agent/subagent: có thể phân rã công việc như nghiên cứu market, sửa code, backtest và vận hành thành các luồng song song.
- Đa kênh giao tiếp: CLI, Telegram, Discord, Slack, WhatsApp, Signal, email/gateway.

Với trading, điểm quan trọng không phải là Hermes có mô hình dự báo giá vượt trội. Điểm quan trọng là nó gom các năng lực vốn rời rạc thành một vòng khép kín:

```text
market data -> phân tích -> sửa logic -> chạy thử -> ghi kết quả -> nén kinh nghiệm -> sinh skill -> chạy lại theo lịch
```

Nếu vòng này đủ ổn định, agent có thể giúp một trader cá nhân làm những việc trước đây cần một nhóm nhỏ: đọc dữ liệu, sửa adapter, chạy cron, theo dõi lỗi, cập nhật sizing, ghi nhật ký và tái sử dụng bài học.

## 3. "Tự học" ở đây nên hiểu thế nào

Không nên hiểu "tự học" trong bài X theo nghĩa mô hình tự huấn luyện liên tục bằng RL trên thị trường thật. Cách hiểu thực dụng hơn:

```text
tự học = ghi nhớ + phản tư + module hóa kinh nghiệm + tự động tái chạy
```

Trong bối cảnh Hermes:

- Agent quan sát output của một lần chạy: lệnh nào lỗi, API nào đổi schema, slippage có vượt ngưỡng không, signal nào không còn hiệu quả.
- Agent nén lại log/trajectory thành phần có giá trị.
- Agent sửa prompt, code hoặc tạo skill để lần sau không lặp lại cùng lỗi.
- Cron gọi lại skill đó theo chu kỳ.

Đây là engineering loop, không phải phép màu. Nhưng với thị trường có nhiều sai lệch nhỏ và lặp lại như Polymarket, engineering loop đôi khi đủ mạnh. Một inefficiency không cần tồn tại lâu; chỉ cần pipeline phát hiện nhanh hơn đối thủ, đặt lệnh đúng kích thước và không chết vì lỗi vận hành.

## 4. Vì sao Polymarket hợp với bot

Prediction market có cấu trúc toán học thuận lợi cho bot hơn nhiều thị trường discretionary khác.

Ở mức đơn giản, một market nhị phân có hai outcome:

```text
YES + NO ~= 1
```

Nếu tổng giá hai bên thấp hơn 1 sau khi tính phí, spread và slippage, bot có thể mua cả hai bên để khóa payoff khi settlement. Nếu tổng giá cao hơn 1 và cơ chế bán/short hoặc inventory cho phép, có thể tồn tại cơ hội chiều ngược lại.

Ở mức phức tạp hơn, nhiều market có quan hệ logic:

- Outcome con đúng thì outcome cha phải đúng.
- Hai outcome loại trừ nhau không thể cùng đúng.
- Một nhóm outcome phải phủ hết không gian sự kiện.
- Một mệnh đề điều kiện không thể có xác suất cao hơn mệnh đề bao nó theo cách vi phạm logic.

Paper AFT/arXiv gọi hai dạng arbitrage chính:

- Market Rebalancing Arbitrage: sai lệch trong một market hoặc một condition.
- Combinatorial Arbitrage: sai lệch giữa nhiều market có quan hệ phụ thuộc.

Nghiên cứu này phân tích dữ liệu Polymarket đã resolve từ 2024-04-01 đến 2025-04-01, dùng metadata, orderbook lịch sử và dữ liệu on-chain. Kết quả quan trọng nhất cho thesis trading bot: paper ước tính khoảng 40 triệu USD lợi nhuận arbitrage đã được hiện thực hóa trên Polymarket trong giai đoạn đo lường.

Điều này không xác nhận mọi con số trong bài X, nhưng xác nhận nền tảng: arbitrage trên Polymarket là hiện tượng đo được, không chỉ là câu chuyện marketing.

## 5. Các loại edge được bài X/mirror nhắc tới

### 5.1 Pair-cost arbitrage

Đây là dạng dễ hiểu nhất:

```text
YES_price + NO_price < 1 - buffer
```

Bot mua cả YES và NO cùng lúc hoặc gần cùng lúc. Nếu settlement trả 1 USD cho outcome đúng, tổng cost dưới 1 USD tạo lợi nhuận khóa trước trên mỗi cặp share. Trong thực tế phải trừ:

- phí giao dịch,
- spread,
- slippage khi lệnh lớn,
- rủi ro partial fill,
- rủi ro API/order book stale,
- rủi ro settlement hoặc rule ambiguity.

Mirror đưa ví dụ spread lợi nhuận khoảng 0.02-0.04 USD/cặp và winrate rất cao. Đây là claim hợp lý về mặt cơ chế, nhưng cần kiểm chứng bằng dữ liệu orderbook thực tế trước khi đưa vào chiến lược live.

### 5.2 DCA dưới giá bất thường

DCA bot không nhất thiết khóa arbitrage chắc chắn. Nó tích lũy một bên khi giá rơi xuống vùng được coi là rẻ, ví dụ dưới 0.35, rồi quản lý inventory sao cho tổng cost và payoff kỳ vọng có lợi.

Rủi ro lớn hơn pair-cost:

- model xác suất có thể sai,
- thị trường có thể bị informed flow,
- bot dễ trung bình giá xuống một vị thế đang xấu,
- short-duration market tạo áp lực thời gian, không còn nhiều cơ hội sửa sai.

Dạng này cần risk cap rõ: max exposure theo market, max loss theo phiên, stop khi volatility hoặc spread vượt ngưỡng.

### 5.3 Momentum/latency arbitrage

Crypto UP/DOWN 5 phút hấp dẫn vì có nguồn tham chiếu ngoài thị trường: Binance, Coinbase hoặc các feed spot/perp khác. Nếu BTC vừa di chuyển mạnh nhưng Polymarket chưa repricing kịp, bot có thể vào trước.

Pipeline cơ bản:

```text
exchange tick -> feature latency/momentum -> estimate fair probability -> compare Polymarket price -> place order -> exit/settle
```

Edge này phụ thuộc nặng vào:

- độ trễ feed,
- tốc độ cập nhật orderbook Polymarket,
- khả năng fill,
- competition từ bot khác,
- cơ chế oracle/settlement của từng market,
- chi phí hủy/sửa lệnh và rate limit.

Một agent như Hermes có thể giúp vận hành pipeline, nhưng latency edge thật thường nằm ở hạ tầng, không nằm ở prompt.

### 5.4 AI/ML probability bot

Mirror nhắc tới bot dùng mô hình xác suất hoặc nguồn dự báo như Bittensor để tìm edge trước khi market đóng. Cách tiếp cận này không còn là arbitrage chắc chắn, mà là betting theo xác suất:

```text
edge = model_probability - market_implied_probability
```

Nếu edge dương sau phí và slippage, bot đặt lệnh theo sizing như fractional Kelly. Đây là nơi agent có thể hỗ trợ:

- trích xuất tin tức,
- kiểm tra rule,
- gom dữ liệu lịch sử,
- chạy backtest nhanh,
- tự sinh feature,
- ghi chú lý do vào trade log.

Nhưng rủi ro hallucination và overfitting rất cao. Với market ngắn hạn, một quyết định sai vài giây có thể biến edge thành negative EV.

## 6. Sizing: vì sao bài gốc nhắc Quarter-Kelly

Kelly sizing tối đa hóa tăng trưởng log wealth khi biết xác suất thắng và odds. Công thức nhị phân thường gặp:

```text
f* = (bp - q) / b
```

Trong đó:

- `f*` là tỷ lệ vốn tối ưu theo Kelly đầy đủ.
- `b` là net odds.
- `p` là xác suất thắng thật theo model.
- `q = 1 - p`.

Với Polymarket, nếu giá YES là `price`, payoff là 1, net odds gần đúng:

```text
b = (1 - price) / price
```

Bài X/mirror nhắc Quarter-Kelly vì môi trường live có nhiều bất định:

- xác suất model không chính xác,
- fill không đảm bảo,
- spread thay đổi nhanh,
- nhiều market có correlation,
- bot có thể đặt lệnh trùng exposure,
- rule/settlement có thể mơ hồ.

Quarter-Kelly chỉ dùng 25% kích thước Kelly đầy đủ, giảm drawdown và lỗi model. Với bot tự động, đây là lựa chọn thực dụng hơn full Kelly. Tuy nhiên sizing cần thêm hard cap:

```text
stake = min(
    quarter_kelly_size,
    max_market_exposure,
    max_strategy_exposure,
    max_daily_loss_remaining,
    liquidity_based_cap
)
```

## 7. Cấu trúc agent trading được gợi ý

Một kiến trúc phù hợp với thesis Polymarket bot có thể chia thành 8 lớp.

### 7.1 Data ingestion

Nguồn dữ liệu:

- Polymarket CLOB/orderbook.
- Polymarket market metadata, rule, close time, settlement source.
- Binance/Coinbase spot/perp feed cho crypto UP/DOWN.
- On-chain fill/settlement history.
- Internal trade log.

Yêu cầu:

- timestamp nhất quán,
- lưu cả snapshot và delta,
- đánh dấu stale data,
- phân biệt quote nhìn thấy và fill thực tế.

### 7.2 Market normalization

Nhiều lỗi bot đến từ mapping sai market/token. Cần chuẩn hóa:

- market id,
- condition id,
- token id YES/NO,
- end time,
- event group,
- rule text,
- tick size,
- min order,
- fee/slippage estimate.

### 7.3 Opportunity detector

Các detector tối thiểu:

- pair-cost arbitrage,
- stale price vs exchange move,
- spread/microstructure anomaly,
- cross-market logic constraint,
- copy/leader wallet signal nếu có dữ liệu đáng tin.

Detector phải trả về object có cấu trúc:

```text
opportunity_id
market_id
strategy_type
estimated_edge
estimated_cost
confidence
max_size
expiry_seconds
required_actions
kill_switch_reasons
```

### 7.4 Risk engine

Risk engine phải có quyền phủ quyết signal:

- Không trade market thiếu rule rõ.
- Không trade khi orderbook stale.
- Không trade khi spread vượt ngưỡng.
- Không trade khi exposure cùng event đã quá lớn.
- Không trade khi daily loss chạm ngưỡng.
- Không trade khi bot vừa gặp lỗi fill hoặc reconciliation.

Agent có thể đề xuất sửa rule, nhưng risk engine nên deterministic và dễ test.

### 7.5 Execution engine

Execution cần xử lý:

- limit order thay vì market order nếu slippage nhạy.
- atomicity gần đúng cho pair trade: nếu leg 1 fill mà leg 2 fail thì phải hedge hoặc unwind.
- idempotency key cho order.
- retry có giới hạn.
- cancel stale orders.
- reconcile vị thế sau mỗi action.

Đây là phần không nên giao hoàn toàn cho LLM. LLM có thể sửa code hoặc giải thích lỗi, còn quyết định gửi order nên đi qua module deterministic.

### 7.6 Memory và trade journal

Mỗi trade nên ghi:

```text
timestamp
strategy
market
input prices
model fair probability
edge estimate
size
orders
fills
slippage
settlement result
PnL
post-mortem note
```

Đây là nguyên liệu cho vòng "tự học". Nếu log nghèo, agent chỉ đang kể chuyện sau kết quả. Nếu log giàu và có schema ổn định, agent có thể phát hiện pattern lỗi thật.

### 7.7 Skill generation

Skill hữu ích nên là quy trình nhỏ, kiểm chứng được:

- "kiểm tra market crypto UP/DOWN có stale không",
- "tính pair-cost sau phí và slippage",
- "reconcile fills với vị thế hiện tại",
- "tạo báo cáo loss attribution cuối ngày",
- "so sánh expected edge và realized PnL theo strategy".

Không nên để agent sinh skill kiểu quá rộng như "trade Polymarket tốt hơn". Skill càng cụ thể, càng dễ test.

### 7.8 Scheduled operations

Cron phù hợp:

- mỗi 5-15 giây: cập nhật orderbook/feed cho market live ngắn hạn,
- mỗi 1 phút: chạy detector/risk/execution cho strategy latency,
- mỗi 5 phút: reconcile vị thế và open orders,
- mỗi giờ: tổng hợp PnL, lỗi, exposure,
- cuối ngày: post-mortem và đề xuất thay đổi strategy.

Hermes có thể điều phối cron và báo cáo, nhưng luồng high-frequency thật nên do service riêng đảm nhiệm.

## 8. Cost model: claim rẻ là đúng một phần

Mirror ước tính agent tự học có thể vận hành khoảng 0.35-0.52 USD/ngày, dựa trên LLM call, VPS rẻ và phí giao dịch thấp. Ý này đúng ở mức "agent orchestration" nếu:

- số lần gọi LLM ít,
- chỉ dùng LLM cho phân tích/post-mortem, không dùng cho từng tick,
- hạ tầng đơn giản,
- volume nhỏ,
- không cần feed trả phí hoặc RPC cao cấp.

Nhưng với trading live nghiêm túc, chi phí thật thường nằm ở nơi khác:

- dữ liệu tin cậy và độ trễ thấp,
- dedicated RPC,
- monitoring/alerting,
- backtesting store,
- chi phí cơ hội khi bot downtime,
- slippage và adverse selection,
- lỗi execution.

Kết luận thực dụng: LLM/agent làm giảm chi phí phát triển và vận hành thủ công, nhưng không làm biến mất chi phí microstructure.

## 9. Rủi ro và phản biện

### 9.1 Alpha bị cạnh tranh hóa

Nếu nhiều người dùng cùng một repo, cùng một prompt và cùng detector, edge sẽ đóng rất nhanh. Pair-cost và latency arbitrage đặc biệt nhạy với crowding. Khi cơ hội chỉ còn vài basis points, bot chậm hoặc sizing sai sẽ trở thành liquidity provider cho bot nhanh hơn.

### 9.2 Article có yếu tố hype

Các claim như "hơn 60 triệu USD lợi nhuận" và "77% từ Crypto UP/DOWN" cần dataset cụ thể để kiểm chứng:

- danh sách ví,
- tiêu chí bot/agent,
- cách tính realized PnL,
- có tính deposit/withdraw không,
- có loại wash/internal transfer không,
- có phân biệt volume và profit không,
- giai đoạn đo lường chính xác.

Paper AFT đưa ra mốc 40 triệu USD arbitrage realized trong 2024-04 đến 2025-04, nhưng không đồng nghĩa mọi claim sau đó đúng.

### 9.3 Agent không thay thế kiểm thử

Một agent có thể tự sửa code và tạo skill, nhưng trading bot cần test deterministic:

- unit test pricing và sizing,
- property test cho invariant YES/NO,
- replay test với orderbook lịch sử,
- simulation partial fill,
- dry-run trước live,
- kill switch được test bằng lỗi giả lập.

Không có test, vòng "tự học" rất dễ thành vòng "tự hợp lý hóa".

### 9.4 Security là rủi ro cấp một

Bot Polymarket cần private key hoặc signing capability. Bất kỳ agent nào có quyền terminal/browser và quyền ký lệnh đều là bề mặt tấn công lớn.

Nguyên tắc:

- key không nằm trong prompt/log,
- dùng wallet hạn mức thấp,
- tách signing service,
- whitelist market/contract nếu có thể,
- rate limit order,
- approval thủ công cho thay đổi strategy lớn,
- không chạy repo bot lạ với key thật.

## 10. Hàm ý cho thesis Polymarket bot

Tài liệu này gợi ý 5 thesis có thể dùng cho thiết kế bot:

1. Edge bền không nằm ở "AI dự đoán đúng" mà nằm ở vòng dữ liệu -> detector -> risk -> execution -> journal -> cải tiến.
2. LLM/agent hữu ích nhất ở research, glue code, post-mortem và skill hóa quy trình; phần execution/risk phải deterministic.
3. Polymarket có edge cấu trúc thật, được paper học thuật xác nhận, nhưng edge đó bị cạnh tranh hóa nhanh.
4. Crypto UP/DOWN là môi trường tốt để học vì chu kỳ ngắn và nguồn tham chiếu ngoài rõ, nhưng cũng là nơi latency competition khốc liệt nhất.
5. "Tự học" nên được triển khai như continuous improvement có kiểm soát, không phải cho agent toàn quyền thay đổi chiến lược live.

Kiến trúc đề xuất cho repo:

```text
src/
  market_data/
    polymarket_clob.py
    crypto_reference_feed.py
  opportunities/
    pair_cost.py
    latency_momentum.py
    combinatorial_constraints.py
  risk/
    exposure_limits.py
    kill_switch.py
    sizing.py
  execution/
    order_manager.py
    reconciliation.py
  learning/
    trade_journal.py
    postmortem.py
    skill_candidates.py
```

Vòng agent nên bắt đầu ở chế độ đọc/đề xuất:

```text
1. Chạy detector ở dry-run.
2. Ghi opportunity nhưng không đặt lệnh.
3. So sánh opportunity với outcome/fill giả lập.
4. Tạo báo cáo edge realized vs expected.
5. Chỉ promote strategy sang live khi qua threshold thống kê và test execution.
```

## 11. Checklist triển khai an toàn

- Có schema chuẩn cho market, token, orderbook và trade journal.
- Có dry-run mode mặc định.
- Có backtest/replay cho từng strategy.
- Có risk cap ở nhiều tầng: market, event, strategy, ngày, wallet.
- Có kill switch độc lập với LLM.
- Có reconcile vị thế sau mỗi batch order.
- Có log đầy đủ expected edge, actual fill, slippage và PnL.
- Có phân tách key signing khỏi agent.
- Có báo cáo cuối ngày để agent chỉ đề xuất thay đổi, không tự deploy live khi chưa được duyệt.

## 12. Kết luận

Bài X của @0xMovez nên được đọc như một tín hiệu thị trường: cuộc chơi Polymarket đang chuyển từ trader thủ công sang bot/agent có vòng lặp học từ dữ liệu. Hermes là ví dụ nổi bật vì nó đóng gói nhiều năng lực engineering thành một agent dễ triển khai: nhớ, nén, sinh skill, chạy cron và điều phối tool.

Tuy nhiên thesis quan trọng không phải "Hermes sẽ tự in tiền". Thesis đúng hơn là:

```text
Polymarket có sai lệch giá cấu trúc; agent framework làm giảm chi phí biến sai lệch đó thành pipeline vận hành; lợi thế cuối cùng vẫn thuộc về dữ liệu tốt, execution tốt, risk tốt và vòng cải tiến được kiểm chứng.
```

Với repo trading bot, hướng đi hợp lý là dùng agent như lớp nghiên cứu/vận hành/post-mortem, còn lõi đặt lệnh, sizing và risk phải là code deterministic có test. Đây là cách tận dụng được "self-learning loop" mà không giao vốn thật cho một hệ thống chỉ biết tự viết lại câu chuyện sau mỗi lần thắng thua.
