# Blueprint định lượng 20 triệu USD trên Polymarket

Nguồn gốc: X Article của [@ridark_eth](https://x.com/ridark_eth/status/2050872726043206111), đăng ngày 2026-05-03.  
Tiêu đề gốc: "I tracked 500 winning Polymarket wallets for 30 days. They are all doing the exact same thing."

Ghi chú: đây là bản tóm tắt/lược giải tiếng Việt có cấu trúc, không phải bản dịch nguyên văn. Các số liệu như 20 triệu USD, 500 ví thắng, 41% điều kiện có arbitrage, latency 2,6 giây hoặc dưới 30ms là tuyên bố trong bài gốc, chưa được xác minh độc lập trong tài liệu này. Nội dung không phải lời khuyên đầu tư.

## Ý chính

Bài viết lập luận rằng nhóm trader thắng lớn trên Polymarket không chỉ "đoán đúng tin tức", mà khai thác sai lệch toán học giữa các market có quan hệ logic với nhau.

Retail thường trade theo cảm tính: ai thắng bầu cử, đội nào thắng trận, sự kiện nào xảy ra. Nhóm định lượng lại nhìn Polymarket như một hệ thống giá nhiều chiều. Khi các giá không còn nhất quán với nhau về mặt logic, họ tìm cách mua/bán một rổ vị thế để khóa lợi nhuận hoặc lấy lợi thế kỳ vọng.

Thông điệp trung tâm: smart money không cược vào kết quả đơn lẻ; họ cược rằng cấu trúc giá của thị trường đang sai.

## 1. Hình học của mispricing: marginal polytope

Arbitrage đơn giản trong prediction market thường là kiểm tra:

```text
YES + NO = 1
```

Nếu `YES + NO` lệch khỏi 1 đủ lớn sau khi tính phí và slippage, có thể tồn tại cơ hội arbitrage. Nhưng bài viết cho rằng các ví thắng không chỉ kiểm tra cặp YES/NO đơn giản. Họ tìm lỗi nhất quán trong nhiều market liên quan.

Ví dụ:

- Market A: "Ứng viên X thắng Pennsylvania?"
- Market B: "Ứng viên X thắng Pennsylvania với cách biệt từ 5 điểm trở lên?"

Nếu B đúng thì A bắt buộc đúng. Vì vậy giá của B không thể hợp lý nếu nó cao hơn A theo cách vi phạm quan hệ logic.

Với nhiều điều kiện liên quan, trạng thái hợp lệ tạo thành một không gian nhiều chiều. Bài viết gọi vùng giá hợp lệ là marginal polytope:

```text
M = conv({ phi(omega) : omega in Omega })
```

Diễn giải:

- `Omega` là tập các trạng thái thực tế có thể xảy ra.
- `phi(omega)` là vector kết quả tương ứng với mỗi trạng thái.
- `conv(...)` là bao lồi của tất cả vector hợp lệ.
- `M` là vùng giá không vi phạm logic.

Nếu vector giá thị trường nằm ngoài `M`, bài viết cho rằng có thể tồn tại lợi nhuận gần như chắc chắn về mặt cấu trúc.

## 2. Vì sao không thể brute force

Vấn đề là số trạng thái tăng theo hàm mũ. Với `n` điều kiện nhị phân, số tổ hợp là:

```text
2^n
```

Bài gốc dùng ví dụ NCAA 2010 với `2^63` outcome, quá lớn để duyệt toàn bộ bằng cách ngây thơ.

Vì vậy hệ thống định lượng không liệt kê mọi kết quả. Nó mô tả thị trường bằng tập ràng buộc tuyến tính:

- Đội không thể thắng 5 trận nếu thua bán kết.
- Một sự kiện phụ không thể đúng nếu sự kiện cha sai.
- Các outcome cùng loại có thể loại trừ lẫn nhau.
- Tổng xác suất của một nhóm outcome phải nằm trong biên hợp lệ.

Bài viết nhắc đến Integer Programming và solver như Gurobi để kiểm tra hàng nghìn điều kiện tương quan trong thời gian rất ngắn.

## 3. Entropy, thông tin và lợi nhuận

Bài viết đưa ra một cách nhìn thông tin học: lợi nhuận tối đa liên quan đến khoảng cách thông tin giữa trạng thái tối ưu và trạng thái thị trường ban đầu.

Công thức được nêu:

```text
Profit_max = D(mu* || theta)
```

Diễn giải:

- `theta` là phân phối hoặc trạng thái giá ban đầu mà thị trường đang thể hiện.
- `mu*` là trạng thái tối ưu sau khi áp đặt các ràng buộc logic.
- `D(...)` là divergence, thường liên hệ với KL divergence/Bregman divergence.

Nói ngắn gọn: càng có nhiều thông tin giúp bạn dịch chuyển khỏi phân phối mặc định của thị trường sang một phân phối hợp lý hơn, lợi thế tiềm năng càng lớn.

Bài viết cũng nhắc đến negative Shannon entropy:

```text
R = -H
```

Trong tối ưu hóa, entropy/negative entropy thường đóng vai trò regularizer. Nó phạt hoặc ưu tiên một số dạng phân phối, giúp bài toán lựa chọn nghiệm ổn định hơn thay vì chỉ chạy theo một nghiệm thô.

## 4. Bregman projection: giao dịch tối ưu nằm ở đâu

Sau khi phát hiện giá ngoài vùng hợp lệ, câu hỏi tiếp theo là: nên trade như thế nào?

Bài viết lập luận rằng không thể chỉ "nắn" từng giá riêng lẻ bằng khoảng cách Euclid thông thường. Prediction market là không gian thông tin; di chuyển giá từ `0.05` lên `0.15` không giống di chuyển từ `0.45` lên `0.55`, dù cả hai cùng lệch `0.10`.

Vì vậy nhóm định lượng dùng Bregman divergence, và trong bối cảnh LMSR/prediction market, nó gần với KL divergence.

Công thức projection:

```text
mu* = argmin_{mu in M} D(mu || theta)
```

Diễn giải:

- Tìm `mu` nằm trong vùng hợp lệ `M`.
- Chọn `mu` gần trạng thái thị trường `theta` nhất theo metric thông tin.
- Chênh lệch giữa `theta` và `mu*` là nơi mô hình định lượng tìm trade.

Bài gốc mô tả trader thắng lớn như người giải bài toán projection này nhanh hơn phần còn lại của thị trường.

## 5. Frank-Wolfe: làm bài toán lớn trở nên xử lý được

Tính projection trực tiếp vẫn khó. Bài viết giới thiệu Frank-Wolfe như cách mở rộng bài toán.

Thay vì giải toàn bộ không gian cùng lúc, thuật toán xây nghiệm dần dần:

1. Bắt đầu từ một tập outcome nhỏ đã biết.
2. Tính hướng cải thiện tốt nhất.
3. Thêm một vertex/outcome hợp lệ vào nghiệm.
4. Lặp lại cho đến khi edge đủ rõ hoặc hội tụ.

Bài gốc nói rằng dù không gian có thể cực lớn, khoảng 50-150 vòng lặp thường đủ để tìm edge trong thực tế.

Nó cũng nhắc đến Barrier Frank-Wolfe để tránh gradient "nổ" khi giá gần 0 hoặc 1. Đây là vùng nhạy cảm vì log-cost/KL rất mạnh ở biên, dễ làm hệ thống mất ổn định nếu không xử lý cẩn thận.

## 6. VWAP và arbitrage thực thi được

VWAP được dùng để đánh giá giá trung bình có trọng số theo volume:

```text
VWAP = sum(Price_i * Volume_i) / sum(Volume_i)
```

Với prediction market hai phía, một rule đơn giản là:

```text
|VWAP_yes + VWAP_no - 1.0| > epsilon
```

Nếu tổng giá trung bình của YES và NO lệch khỏi 1 quá ngưỡng `epsilon`, đó có thể là dấu hiệu inefficiency. Nhưng chỉ lệch giá là chưa đủ. Cần biết opportunity có đủ thanh khoản không.

Bài viết đưa ra cách ước lượng lợi nhuận điều chỉnh theo thanh khoản:

```text
Profit_adj = PriceDeviation * min(Volume_leg1, Volume_leg2, ..., Volume_legN)
```

Ý nghĩa:

- Lợi nhuận thực tế bị giới hạn bởi leg có thanh khoản thấp nhất.
- Nếu một phần của trade không fill được, chiến lược có thể mất cân bằng.
- Opportunity đẹp trên giấy có thể vô dụng nếu depth mỏng.

## 7. Vì sao bot retail thường thất bại

Toán chỉ là một nửa vấn đề. Polymarket không phải môi trường atomic execution, nghĩa là bạn không đảm bảo mọi leg của giao dịch sẽ khớp cùng lúc.

Bài viết nêu ba rủi ro execution lớn:

- Latency: bot cơ bản dùng API chuẩn có thể chậm khoảng vài giây; nhóm tốt hơn dùng RPC node trực tiếp và WebSocket feed để phản ứng rất nhanh.
- Copy-trade trap: nếu chỉ copy whale sau khi giao dịch on-chain đã xác nhận, bạn có thể mua ở giá đã được điều chỉnh và trở thành thanh khoản thoát cho arbitrageur.
- Slippage và gas: edge nhỏ dễ bị ăn hết bởi phí, gas và order book depth. Bài gốc nói các hệ thống tốt thường cần biên lợi nhuận vượt một ngưỡng đáng kể trước khi trigger.

## 8. Kelly sizing có điều chỉnh rủi ro

Bài viết nêu một biến thể của Kelly Criterion:

```text
f = (b * p - q) / (b * sqrt(p))
```

Diễn giải tổng quát:

- `f` là phần bankroll nên phân bổ.
- `p` là xác suất thắng.
- `q` thường là xác suất thua hoặc phần bù rủi ro.
- `b` là payoff/odds.

Điểm quan trọng không phải công thức cụ thể, mà là nguyên tắc: sizing phải theo edge và rủi ro, không theo cảm xúc. Trong môi trường có uncertainty cao, biến thể này làm sizing thận trọng hơn so với Kelly thô.

## 9. Stack định lượng được bài viết đề xuất

Bài gốc tóm tắt roadmap cạnh tranh như sau:

| Lớp | Vai trò |
| --- | --- |
| Infrastructure | Node Polygon/Alchemy, RPC trực tiếp, WebSocket feed, dữ liệu sub-second. |
| Logic | LLM như DeepSeek hoặc mô hình tương tự để map dependency giữa các market mới và phức tạp. |
| Solver | Gurobi hoặc HiGHS để giải Integer Programming và tối ưu hóa ràng buộc. |
| Execution | Gửi giao dịch song song, giảm leg risk trong môi trường non-atomic. |
| Risk | Ngưỡng edge tối thiểu, slippage model, gas model, position sizing và kill switch. |

## 10. Luồng hệ thống thực tế

```mermaid
flowchart TD
    A["Market discovery"] --> B["Dependency mapping"]
    B --> C["Constraint model"]
    C --> D["Integer programming solver"]
    D --> E["Detect price vector outside M"]
    E --> F["Bregman / KL projection"]
    F --> G["VWAP and liquidity check"]
    G --> H["Risk-adjusted sizing"]
    H --> I["Parallel execution"]
    I --> J["Fill monitoring"]
    J --> K["Post-trade risk and logs"]
```

## Kết luận thực dụng

Bài viết hữu ích vì chuyển cách nhìn về Polymarket từ "dự đoán đúng sự kiện" sang "kiểm tra tính nhất quán toán học của toàn bộ hệ giá".

Điểm đáng học:

- Không chỉ tìm market rẻ, mà tìm cấu trúc giá vi phạm ràng buộc logic.
- Với market tương quan, edge nằm ở vector giá, không nằm ở một outcome đơn lẻ.
- Solver và mô hình ràng buộc quan trọng hơn prompt trading cảm tính.
- Execution mới là nơi nhiều chiến lược chết: latency, leg risk, slippage, gas, depth và copy-trade trễ.
- LLM có thể hữu ích ở lớp nhận diện dependency, nhưng không nên thay solver/risk engine/execution engine.

Nếu áp dụng vào hệ thống thật, nên bắt đầu bằng scanner offline và backtest/paper trading trước. Chỉ khi mô hình ràng buộc, giả định fill, chi phí và risk limit đã rõ mới nên cho execution chạy bằng vốn thật.

## Nguồn

- [X Article gốc của @ridark_eth](https://x.com/ridark_eth/status/2050872726043206111)
