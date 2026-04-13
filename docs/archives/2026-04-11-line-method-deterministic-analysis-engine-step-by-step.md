# Line Method Deterministic Analysis Engine - Step by Step

## Status

Approved as detailed algorithm spec for implementation.

## Scope

Tài liệu này mở rộng chi tiết cho mục 10 trong [docs/2026-04-09-line-method-selector-design.md](docs/2026-04-09-line-method-selector-design.md), tập trung vào thuật toán deterministic gồm:

- Input preparation
- Zone model per line
- Phase detection
- Elliott-style and Fibo confirmation

Tài liệu này không bao gồm phần chọn core set và xáo 5 bộ (đã nằm ở mục 11-12 của design gốc).

## 1. Input and Output Contract

### 1.1 Input

- Canonical draws của Power 6/55, tối thiểu 30 kỳ gần nhất.
- Mỗi kỳ gồm:
  - draw_id
  - draw_date
  - main_numbers (6 số chính)
  - jp2_number (optional, metadata only)

### 1.2 Output

- LineSeriesPoint list cho 30 kỳ, với l1..l6.
- Zone profile theo từng line: Q20, Q50, Q80, band width.
- LinePhase cho từng line L1..L6:
  - current_zone
  - state (pause, continuation, break, fake_break, reclaim)
  - momentum
  - confirmation (none, shallow_pullback, retest, weak)
  - summary_text

## 2. Global Deterministic Rules

### 2.1 Hard constraints

- Chỉ dùng 6 số chính để dựng line.
- JP2 không tham gia line chart.
- Nếu số kỳ hợp lệ < 30 thì fail closed.
- Không gọi LLM trong deterministic engine.

### 2.2 Parameter source

Các tham số phải lấy từ line_method_v1 (rules profile), không hardcode rải rác trong code:

- lookback_window (default 30)
- quantile_low (default 0.20)
- quantile_mid (default 0.50)
- quantile_high (default 0.80)
- pause_delta_threshold
- break_delta_threshold
- reclaim_lookback
- swing_lookback

## 3. Step-by-Step Algorithm

### Step 0 - Validate dataset

1. Nhận danh sách draw đã canonicalize.
2. Loại bỏ draw lỗi format:
   - main_numbers không đủ 6 số
   - số ngoài range 1-55
3. Sort theo draw_date tăng dần.
4. Giữ đúng 30 kỳ mới nhất.
5. Nếu còn < 30 kỳ thì raise error và dừng pipeline.

Kết quả: clean_draws[30].

### Step 1 - Build line series L1-L6

1. Với từng draw:
   - sort main_numbers tăng dần
   - map:
     - L1 = số nhỏ nhất
     - L2 = số thứ 2
     - ...
     - L6 = số lớn nhất
2. Tạo LineSeriesPoint(draw_id, draw_date, l1..l6).

Kết quả: series[30], mỗi phần tử chứa đủ l1..l6.

### Step 2 - Compute zone model per line

Thực hiện riêng cho từng line_name trong {L1..L6}.

1. Trích vector giá trị line_values từ 30 kỳ gần nhất.
2. Tính quantiles:
   - q20 = Quantile(line_values, 0.20)
   - q50 = Quantile(line_values, 0.50)
   - q80 = Quantile(line_values, 0.80)
3. Tính band_width = max(q80 - q20, 1).
4. Gán zone cho mỗi điểm:
   - lower_band nếu value <= q20
   - upper_band nếu value >= q80
   - mid_band nếu còn lại

Kết quả: zone_profile[line_name] = {q20, q50, q80, band_width} và zone timeline của line.

### Step 3 - Derive movement features per line

Cho mỗi line:

1. Lấy 3 điểm mới nhất:
   - x0 = value kỳ gần nhất
   - x1 = value kỳ trước đó
   - x2 = value kỳ trước nữa
2. Tính delta:
   - d1 = x0 - x1
   - d2 = x1 - x2
3. Tính normalized delta:
   - nd1 = d1 / band_width
4. Xác định momentum:
   - up nếu d1 > 0
   - down nếu d1 < 0
   - flat nếu d1 = 0
5. Xác định cú xuyên zone gần nhất:
   - from_zone = zone(x1)
   - to_zone = zone(x0)
   - zone_cross = from_zone != to_zone

Kết quả: feature bundle cho phase classifier.

### Step 4 - Classify phase state

Áp dụng theo thứ tự ưu tiên để tránh xung đột rule.

### 4.1 Rule priority

1. fake_break
2. reclaim
3. break
4. continuation
5. pause

### 4.2 Rule details

#### Rule A - fake_break

Điều kiện:

- kỳ trước vừa break mạnh (zone_cross ở t-1)
- kỳ hiện tại quay lại zone cũ trước break

Nếu đúng: state = fake_break.

#### Rule B - reclaim

Điều kiện:

- trong reclaim_lookback kỳ gần nhất có nhịp rơi rõ (momentum down và xuống lower/mid)
- kỳ hiện tại quay lại mid_band hoặc zone trước nhịp rơi

Nếu đúng: state = reclaim.

#### Rule C - break

Điều kiện:

- zone_cross = true
- abs(nd1) >= break_delta_threshold

Nếu đúng: state = break.

#### Rule D - continuation

Điều kiện:

- current_zone thuộc biên (lower hoặc upper)
- momentum cùng chiều với biên:
  - upper + up hoặc flat nhẹ
  - lower + down hoặc flat nhẹ
- không có tín hiệu pullback sâu

Nếu đúng: state = continuation.

#### Rule E - pause

Điều kiện:

- 2-3 kỳ gần nhất cùng zone
- abs(nd1) <= pause_delta_threshold
- không có zone_cross mạnh

Nếu đúng: state = pause.

Nếu không match rule nào rõ ràng thì fallback về pause với confidence thấp.

### Step 5 - Elliott-style and Fibo confirmation

Mục đích: xác nhận chất lượng nhịp, không tạo số ứng viên trực tiếp.

1. Trên từng line, lấy swing gần nhất trong cửa sổ swing_lookback:
   - swing_low
   - swing_high
2. Xác định nhịp hiện tại:
   - impulse = |swing_high - swing_low|
   - retrace = khoảng lùi từ đỉnh/đáy về giá hiện tại
3. Tính retracement_ratio = retrace / impulse (nếu impulse > 0).
4. Phân loại confirmation:
   - shallow_pullback nếu ratio < 0.382
   - retest nếu 0.382 <= ratio <= 0.618
   - weak nếu ratio > 0.618
   - none nếu không đủ dữ liệu swing

Kết quả confirmation được gắn vào LinePhase.confirmation.

### Step 6 - Build final LinePhase object

Với mỗi line L1..L6:

1. current_zone = zone(x0)
2. state = output Step 4
3. momentum = output Step 3
4. confirmation = output Step 5
5. summary_text = template deterministic, ví dụ:
   - L6 đang upper_band, continuation, pullback nông
   - L3 đang reclaim về mid_band sau nhịp rơi

Kết quả tổng: phases = {L1..L6}.

## 4. Reference Pseudocode

Không ràng buộc ngôn ngữ, đây là flow chuẩn hóa để code.

1. validate_dataset(draws)
2. series = build_line_series(draws)
3. for line in L1..L6:
   - profile = compute_quantiles(series[line])
   - features = extract_features(series[line], profile)
   - state = classify_phase(features, history)
   - confirmation = fibo_confirm(series[line], profile)
   - phases[line] = compose_phase(line, features, state, confirmation)
4. return phases

## 5. Fail-Closed Conditions

Pipeline phải dừng và báo lỗi nếu xảy ra một trong các điều kiện:

- Không đủ 30 kỳ hợp lệ.
- Dữ liệu line không đơn điệu theo vị trí (L1 > L2 ... hoặc L5 > L6 trong cùng kỳ).
- Quantile computation lỗi hoặc band_width không hợp lệ.
- Dữ liệu thời gian không sắp xếp được.

## 6. Determinism Checklist

Để bảo đảm chạy lại cho cùng dữ liệu ra cùng kết quả:

- Không dùng random.
- Không gọi external API trong engine.
- Không phụ thuộc timezone local của máy.
- Quantile method cố định trong toàn bộ môi trường.
- Rule priority cố định như Step 4.1.

## 7. Test Cases (minimum)

1. Input preparation:
   - 30 kỳ hợp lệ
   - 29 kỳ thì fail
2. Zone model:
   - line phẳng (mọi giá trị bằng nhau)
   - line biến động mạnh
3. Phase detection:
   - synthetic data tạo rõ 5 state: pause, continuation, break, fake_break, reclaim
4. Fibo confirmation:
   - ratio < 0.382
   - ratio trong 0.382-0.618
   - ratio > 0.618
5. Repeatability:
   - chạy 2 lần cùng input cho kết quả phases giống hệt

## 8. Mapping to Existing Design

- Mục 10.1 trong design gốc tương ứng Step 0-1.
- Mục 10.2 trong design gốc tương ứng Step 2.
- Mục 10.3 trong design gốc tương ứng Step 3-4.
- Mục 10.4 trong design gốc tương ứng Step 5.

## Final Disposition

Spec này đủ chi tiết để chuyển sang implementation và test planning cho Deterministic Analysis Engine, đồng thời vẫn giữ đúng tinh thần rule-based từ tài liệu nghiệp vụ gốc.
