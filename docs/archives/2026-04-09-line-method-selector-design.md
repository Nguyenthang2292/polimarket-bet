# Line Method Selector Design

## Status

Approved for implementation planning

## Scope

Thiết kế một chương trình desktop `Windows-only` để phân tích Power 6/55 theo “phương pháp line” dựa trên tài liệu gốc hiện tại là file Markdown báo cáo đã được xác nhận làm chuẩn nghiệp vụ. Chương trình phải tự crawl dữ liệu, dựng line `L1-L6`, áp dụng deterministic rules để chốt `core set`, xáo ra `5 bộ ứng viên`, và xuất báo cáo PDF đẹp có biểu đồ. Ứng dụng phải đồng bộ lịch sử và báo cáo lên AWS, hỗ trợ tài khoản cơ bản cho 1-2 người dùng, và giới hạn mỗi account xuất tối đa `3 PDF/ngày`.

Document này là thiết kế, không triển khai code.

## 1. Understanding Summary

- Build một desktop GUI app chạy trên Windows để phân tích Power 6/55 theo method line.
- Nguồn nghiệp vụ hiện tại là duy nhất: file Markdown báo cáo line đã được user xác nhận.
- Kết quả đầu ra quan trọng nhất là PDF đẹp, có chart, core set, 5 bộ ứng viên và giải thích.
- Dữ liệu đầu vào phải tự crawl, ưu tiên Vietlott chính thức.
- Nếu Vietlott lỗi hoặc đổi HTML, hệ thống phải fallback sang nguồn phụ hoặc Gemini search để đồng bộ dữ liệu.
- Logic chọn số phải là rule-based, không dùng AI để thay thế rule engine.
- MVP chỉ cần Power 6/55, nhưng kiến trúc phải mở để sau này thêm Mega 6/45.
- Hệ thống chạy theo thao tác tay: người dùng bấm để chạy phân tích, không có scheduler tự động.
- Hạ tầng cloud dùng AWS cho đăng nhập, đồng bộ báo cáo, lịch sử chạy và quota xuất PDF.

## 2. Assumptions

- User ban đầu chỉ có 1-2 tài khoản, nên tối ưu cho vận hành nhỏ gọn chứ không cần multi-tenant phức tạp.
- Desktop app nên tận dụng stack Python hiện có của repo, đặc biệt là DearPyGui cho giao diện.
- Rule engine sẽ được formalize từ tài liệu gốc thành một “spec version” nội bộ, gọi là `line_method_v1`.
- Nguồn dữ liệu chuẩn để dựng line là `6 số chính`; số JP2 chỉ lưu tham khảo và không tham gia `L1-L6`.
- Nếu tất cả nguồn dữ liệu đều thất bại hoặc không đối chiếu được, hệ thống phải fail closed và không cho xuất PDF.
- Quota `3 PDF/ngày/account` phải được enforce qua backend AWS, không chỉ kiểm ở client.
- Gemini search là lớp đối chiếu cuối cùng, không phải nguồn mặc định.
- Tài khoản người dùng và paid API keys không nên bị hardcode trong desktop app.

## 3. Non-Goals

- Không xây web app ngay trong pha đầu.
- Không hỗ trợ nhiều người dùng hoặc phân quyền phức tạp từ đầu.
- Không tạo scheduler tự chạy theo lịch mở thưởng.
- Không cho người dùng chỉnh tay rule/threshold trong GUI ở MVP.
- Không dùng LLM để “nghĩ thay” rule engine hoặc tự phát minh core set.
- Không đảm bảo “dự đoán chắc chắn”; hệ thống chỉ tạo candidate sets theo method line.
- Không hỗ trợ các game xổ số khác ngoài Power 6/55 trong implementation đầu tiên.

## 4. Design Approaches

### Option 1: Desktop-Only Monolith

Toàn bộ crawl, rule engine, PDF export, user state và history đều chạy và lưu local trong ứng dụng Windows.

Pros:

- Nhanh nhất để dựng MVP.
- Ít hạ tầng AWS nhất.
- Dễ debug khi chỉ có một máy vận hành.

Cons:

- Quota PDF khó enforce chắc chắn.
- Đồng bộ cloud về sau sẽ phải retrofit.
- API keys trả phí dễ bị lộ nếu desktop gọi trực tiếp.
- Web app tương lai phải làm lại nhiều tầng backend.

### Option 2: Hybrid Desktop + Shared Deterministic Core + AWS Sync APIs

Desktop app giữ vai trò giao diện vận hành chính và orchestration. Rule engine chạy local bằng shared Python core. AWS chịu trách nhiệm auth, quota reservation, report metadata, artifact storage, và các tác vụ có secret như Gemini search reconciliation.

Pros:

- Cân bằng tốt giữa tốc độ làm MVP và định hướng web/cloud sau này.
- Tận dụng được stack Python + DearPyGui hiện có.
- Enforce được quota PDF qua backend.
- Không cần đưa Gemini API key vào desktop.
- Rule engine được đóng gói thành core tái sử dụng cho web trong tương lai.

Cons:

- Phức tạp hơn desktop-only.
- Cần thiết kế ranh giới rõ giữa local execution và cloud services.

### Option 3: Cloud-First Job Backend + Thin Desktop Client

Desktop chỉ là client. Mọi crawl, rule engine, PDF render và report sync chạy trên AWS. Desktop submit job rồi poll trạng thái.

Pros:

- Bảo mật tốt nhất.
- Tự nhiên nhất để mở rộng sang web.
- Kết quả thống nhất giữa desktop và web.

Cons:

- Hạ tầng phức tạp hơn nhiều cho MVP.
- Latency cao hơn.
- Tăng effort devops ngay từ đầu dù số user rất nhỏ.

## 5. Chosen Approach

Chọn **Option 2: Hybrid Desktop + Shared Deterministic Core + AWS Sync APIs**.

Lý do chọn:

- Phù hợp với yêu cầu “desktop trước, web sau”.
- Cho phép dùng DearPyGui và Python core ngay trong repo hiện tại.
- Giữ rule engine deterministic và độc lập với UI.
- AWS chỉ làm đúng những việc cần centralized enforcement: auth, quota, metadata, S3 artifact, Gemini reconciliation.
- Khi cần web app, phần lớn logic có thể reuse vì analysis engine đã tách thành core service layer.

## 6. High-Level Architecture

```mermaid
flowchart LR
    U["Operator (Windows Desktop)"] --> GUI["Desktop GUI (DearPyGui)"]
    GUI --> ORCH["Run Orchestrator"]
    ORCH --> SRC["Source Adapters"]
    SRC --> NORM["Canonical Result Normalizer"]
    NORM --> ENGINE["Line Analysis Engine"]
    ENGINE --> REPORT["Report Composer + PDF Export"]
    REPORT --> VIEW["PDF Viewer / History"]

    GUI --> AUTH["AWS Auth + Quota API"]
    REPORT --> UPLOAD["AWS Report Sync API"]
    SRC --> RECON["Gemini Reconciliation API"]

    AUTH --> DDB["DynamoDB"]
    UPLOAD --> S3["S3 Reports Bucket"]
    RECON --> SEC["Secrets Manager"]
```

### Desktop layers

1. `GUI Layer`

- Login
- Analysis dashboard
- Line chart view
- Report preview/history

1. `Application Layer`

- Run orchestration
- Input validation
- Source fallback flow
- PDF export workflow

1. `Domain/Core Layer`

- Draw normalization
- Line-series generation
- Phase detection
- Core-set selection
- Combination shuffling
- Narrative explanation templates

1. `Infrastructure Layer`

- Web crawling
- AWS API client
- Local cache
- PDF rendering

## 7. Proposed Module Structure

Recommended new package:

```text
src/
└── line_method/
    ├── __init__.py
    ├── models.py
    ├── rules/
    │   ├── __init__.py
    │   └── line_method_v1.yaml
    ├── sources/
    │   ├── __init__.py
    │   ├── base.py
    │   ├── vietlott.py
    │   ├── xskt.py
    │   ├── ketquadientoan.py
    │   └── reconciler.py
    ├── core/
    │   ├── __init__.py
    │   ├── normalizer.py
    │   ├── line_series.py
    │   ├── phase_detector.py
    │   ├── fibo_confirmation.py
    │   ├── core_selector.py
    │   ├── shuffler.py
    │   └── explainer.py
    ├── report/
    │   ├── __init__.py
    │   ├── charts.py
    │   ├── html_template.py
    │   ├── pdf_exporter.py
    │   └── quota_client.py
    ├── app/
    │   ├── __init__.py
    │   ├── orchestrator.py
    │   └── history_sync.py
    └── gui/
        ├── __init__.py
        └── panel.py
```

Nếu sau này thêm Mega 6/45, chỉ cần thêm:

- `game profile`
- source normalizer tương ứng
- rule profile mới nếu cần

## 8. Core Domain Models

### DrawResult

- `game_type`: `power_655`
- `draw_id`
- `draw_date`
- `main_numbers`: list[int] length 6
- `jp2_number`: int | None
- `source_name`
- `source_url`
- `verified_by`: list[str]
- `confidence`: `official | cross_checked | reconciled`

### LineSeriesPoint

- `draw_id`
- `draw_date`
- `l1`..`l6`

### LinePhase

- `line_name`: `L1..L6`
- `current_zone`: `lower | mid | upper`
- `state`: `pause | continuation | break | fake_break | reclaim`
- `momentum`: `down | flat | up`
- `confirmation`: `none | shallow_pullback | retest | weak`
- `summary_text`

### CoreSetResult

- `numbers`: list[int]
- `line_buckets`: map line -> candidate numbers
- `selection_reasons`
- `rules_version`

### CandidateSet

- `numbers`: list[int] length 6
- `mapping`: line -> selected number
- `reason_summary`

### AnalysisRun

- `run_id`
- `account_id`
- `lookback_draws`
- `game_type`
- `source_trace`
- `phases`
- `core_set`
- `candidate_sets`
- `pdf_quota_token`

## 9. Rule Formalization Strategy

Tài liệu gốc hiện là một narrative report, không phải spec toán học hoàn chỉnh. Vì vậy cần chuyển nó thành `line_method_v1` theo hướng deterministic và versioned.

### Rule extraction principles

1. Không đoán ngoài tài liệu

- Chỉ formalize những gì report nói rõ: `30 kỳ`, `L1-L6`, `pause/continuation/break`, `Elliot-style` sau chart, `Fibo nhanh`, `core set`, `xáo 5 bộ`.

1. Tách rule thành hai lớp

- `hard rules`: thứ tự pipeline, số kỳ lookback, JP2 không vào line, 5 bộ đầu ra, frequency chỉ là tie-breaker.
- `heuristic rules`: cách nhận diện support/upper band, reclaim, shallow pullback.

1. Gắn version

- `line_method_v1` là cách diễn giải chính thức đầu tiên từ tài liệu này.
- Nếu sau này tài liệu gốc được mở rộng, tạo `v2` thay vì sửa âm thầm `v1`.

## 10. Deterministic Analysis Engine

Tai lieu mo rong step-by-step: [docs/2026-04-11-line-method-deterministic-analysis-engine-step-by-step.md](docs/2026-04-11-line-method-deterministic-analysis-engine-step-by-step.md)

### 10.1 Input preparation

- Crawl ít nhất `30 kỳ gần nhất`.
- Chuẩn hóa mỗi kỳ thành `6 số chính` đã sort tăng dần.
- Ánh xạ số nhỏ nhất -> `L1`, ..., lớn nhất -> `L6`.
- Bỏ JP2 khỏi line chart, nhưng vẫn lưu trong metadata.

### 10.2 Zone model per line

Mỗi line có biên dao động khác nhau, nên zone phải tính riêng cho từng line:

- `lower_band`: dưới ngưỡng thấp của line đó
- `mid_band`: vùng giữa
- `upper_band`: trên ngưỡng cao của line đó

Khuyến nghị `v1`:

- dùng rolling quantiles trên 30 kỳ (`Q20`, `Q50`, `Q80`)
- `lower_band <= Q20`
- `upper_band >= Q80`
- còn lại là `mid_band`

Điều này bám sát logic của report: `L1` thấp, `L6` cao, cụm giữa được đọc như vùng retest.

### 10.3 Phase detection

Khuyến nghị rule set:

- `pause`
  - line vẫn ở cùng zone 2-3 kỳ gần nhất
  - delta nhỏ, không có cú xuyên zone mạnh

- `continuation`
  - line đang ở `upper_band` hoặc `lower_band`
  - hướng gần nhất vẫn cùng chiều
  - pullback nông hoặc không đáng kể

- `break`
  - line vừa xuyên hẳn khỏi zone gần nhất bằng delta lớn hơn ngưỡng

- `fake_break`
  - kỳ trước break nhưng kỳ hiện tại quay về zone cũ

- `reclaim`
  - sau một nhịp rơi, line quay lại vùng giữa hoặc vùng cũ

### 10.4 Elliott-style and Fibo confirmation

Report gốc không dùng Elliott/Fibo như engine chính, mà chỉ để xác nhận. Vì vậy `v1` phải giữ vai trò phụ:

- tìm swing gần nhất trên từng line
- đo retracement của nhịp hiện tại
- classify:
  - `< 38.2%`: `shallow_pullback`
  - `38.2% - 61.8%`: `retest`
  - `> 61.8%`: `weak`

Rule này được dùng để nâng hoặc hạ confidence, không tự tạo candidate numbers.

## 11. Core Set Selection

Core set phải bám đúng tinh thần report:

- không tham số quá rộng
- ưu tiên “line sống”
- frequency chỉ là tie-breaker

### Recommended rule shape

1. `L1-L2`

- nếu line ở `lower_band` hoặc `support` -> chọn 2-3 số neo thấp
- mục tiêu: tạo anchor cho dải thấp

1. `L3-L5`

- nếu có `reclaim`, `retest`, `pullback` -> chọn vùng giữa đang được kéo lại
- đây là phần “khung xương” của bộ số

1. `L6`

- nếu `continuation` ở biên trên -> ưu tiên 2-3 số cao nhất thuộc upper cluster

1. Merge and dedupe

- hợp nhất candidate buckets
- target core set size: `12-18 số`

1. Tie-breakers

- tần suất xuất hiện trong 30 kỳ
- độ gần với current zone center
- độ nhất quán với state của line

## 12. Combination Shuffler

`5 bộ ứng viên` phải được tạo từ core set bằng recombination có kiểm soát, không random hoàn toàn.

### Shuffle rules

- Mỗi bộ phải giữ cấu trúc dải:
  - 1 số neo thấp (`L1`)
  - 1 số thấp-trung (`L2`)
  - 1 số giữa thấp (`L3`)
  - 1 số giữa cao (`L4`)
  - 1 số cao (`L5`)
  - 1 số neo cao (`L6`)
- Không dồn quá nặng vào một cụm.
- Hạn chế lặp nguyên cặp số giữa các bộ.
- Ưu tiên coverage: 5 bộ nên trải được phần lớn core set thay vì lặp vài số duy nhất.

### Output contract

Mỗi run luôn sinh:

- `core set`
- `5 candidate sets`
- `bảng lý do theo line`
- `rủi ro vô hiệu hóa`

## 13. Data Source Architecture

### Source trust ladder

1. `Vietlott Official Adapter`

- nguồn ưu tiên
- parse HTML/JSON/PDF chính thức nếu khả dụng

1. `Structured Fallback Adapters`

- ví dụ `ketquadientoan`, `xskt`, hoặc nguồn đã whitelist
- chỉ dùng nếu official thất bại

1. `Gemini Reconciliation Service`

- dùng khi official bị chặn hoặc fallback sources mâu thuẫn
- chạy trên backend AWS để bảo vệ API key

### Canonicalization policy

- Nếu official parse được -> dùng official, mark `confidence=official`
- Nếu official fail nhưng 2 nguồn fallback khớp -> dùng fallback, mark `cross_checked`
- Nếu fallback mâu thuẫn -> gọi Gemini reconciliation
- Nếu Gemini không reconcile chắc chắn -> fail closed, không xuất report

### Audit requirements

PDF và history phải lưu:

- nguồn nào đã dùng
- source URLs
- số kỳ crawl được
- có fallback không
- reconciliation có dùng không

## 14. Desktop UI Design

### Main screens

1. `Login`

- email/password cơ bản
- nhận token từ AWS Cognito

1. `Analysis Dashboard`

- chọn game: mặc định `Power 6/55`
- button `Phân tích kỳ tiếp theo`
- status của crawl / fallback / reconcile
- quota hôm nay: `x/3 PDF`

1. `Results Workspace`

- panel tóm tắt trạng thái từng line
- line chart tổng quan `L1-L6`
- chart riêng từng line
- core set
- 5 bộ ứng viên
- bảng giải thích theo line
- nút `Xuất PDF`

1. `History`

- các run trước
- link mở PDF từ local cache hoặc S3
- thông tin source provenance

### UI recommendation

Vì repo đã có DearPyGui, nên desktop GUI nên tiếp tục dùng DearPyGui thay vì thêm stack desktop mới. Điều này giảm blast radius và cho phép tích hợp vào app hiện có nếu cần.

## 15. PDF Report Design

### PDF content blocks

- Cover: account, thời điểm chạy, kỳ kế tiếp, game type
- Executive summary
- Data provenance
- Tổng quan line chart
- 6 chart riêng `L1-L6`
- Bảng đọc pha line
- Elliott/Fibo confirmation summary
- Core set
- 5 candidate sets
- Bảng lý do theo từng line
- Risk / invalidation signals

### Rendering pipeline

Recommended pipeline:

- dựng chart thành PNG/SVG
- render HTML template đẹp
- dùng headless Chromium / Playwright để xuất PDF

Lý do:

- dễ làm report đẹp hơn ReportLab thuần
- tái sử dụng được cho web sau này
- dễ kiểm soát layout A4 và typography

## 16. AWS Cloud Design

### Services

- `Cognito User Pool`
  - auth cơ bản cho 1-2 users
- `API Gateway + Lambda`
  - quota reservation
  - report metadata APIs
  - Gemini reconcile endpoint
- `DynamoDB`
  - users
  - report runs
  - daily quota counters
- `S3`
  - PDFs
  - chart assets
  - JSON run snapshots
- `Secrets Manager`
  - Gemini API key
  - fallback site credentials nếu sau này cần
- `CloudWatch`
  - API logs
  - reconcile failures
  - quota events

### Why not ECS first

Vì MVP có rất ít users và analysis chạy local, Lambda là đủ cho phần sync/quota/reconcile. Khi chuyển sang web hoặc cloud-run analysis, lúc đó mới cân nhắc ECS/Fargate.

## 17. Quota Enforcement Design

Quota `3 PDF/ngày/account` không nên kiểm chỉ ở UI.

### Flow

1. Desktop chạy phân tích xong.
2. Trước khi export PDF, gọi `POST /quota/reserve`.
3. Backend kiểm `account_id + yyyy-mm-dd`.
4. Nếu chưa vượt 3:
   - tạo `reservation_token`
   - tăng reserved count
5. Desktop render PDF local.
6. Upload PDF + token qua `POST /reports/complete`.
7. Backend finalize report record.
8. Nếu render thất bại hoặc user hủy, client gọi `POST /quota/release` hoặc token tự expire.

### Benefits

- enforce chắc chắn
- tránh spam
- vẫn cho local rendering

## 18. Security Model

- Desktop chỉ giữ access token người dùng, không giữ Gemini secret.
- Gemini reconciliation phải chạy qua AWS backend.
- PDF URLs trên S3 nên dùng presigned URLs hoặc CloudFront signed access.
- Account creation ban đầu làm thủ công qua admin workflow.
- Không cần RBAC phức tạp ở MVP.

## 19. Failure and Fallback Rules

- Official source lỗi -> thử structured fallback adapters.
- Fallback sources mâu thuẫn -> gọi Gemini reconciliation.
- Gemini reconciliation lỗi -> fail closed.
- Crawl thiếu dưới 30 kỳ -> không cho chạy rule engine chính thức.
- Quota reserve thất bại -> không export PDF.
- Upload PDF thất bại sau khi reserve -> cho retry với cùng token trong thời gian sống token.

## 20. Observability and Auditability

Mỗi run phải lưu:

- user
- timestamp
- game type
- rule version
- source trace
- line phases
- core set
- 5 candidate sets
- PDF path
- export status

Metrics nên có:

- official crawl success rate
- fallback usage rate
- reconcile usage rate
- report export success rate
- quota rejection count

## 21. Implementation Phases

### Phase 1: Deterministic Core

- formalize `line_method_v1.yaml`
- build normalizer, line series, phase detector
- build core selector and shuffler
- golden tests from tài liệu gốc

### Phase 2: Data Sources

- official Vietlott adapter
- fallback adapters
- reconcile API contract

### Phase 3: PDF and Local UX

- charts
- HTML template
- Playwright PDF export
- analysis dashboard panel

### Phase 4: AWS Sync

- Cognito auth
- quota APIs
- S3 upload
- history listing

### Phase 5: Hardening

- provenance audit
- error states
- retry and cache
- packaging for Windows

## 22. Testing Strategy

### Unit tests

- line position normalization
- zone detection
- phase detection
- fibo confirmation classification
- core set sizing
- 5-bộ shuffler constraints

### Golden tests

- dùng đúng dataset từ tài liệu gốc
- xác nhận `line_method_v1` tái tạo được core set và 5 bộ gần với output chuẩn
- nếu không match hoàn toàn, test phải chỉ ra layer nào lệch

### Integration tests

- official success
- official fail + fallback success
- fallback conflict + reconcile success
- quota reserve/complete/release
- PDF export and upload flow

### GUI tests

- login flow
- status rendering
- export disabled when quota exhausted
- history load

## 23. Open Risks

- Tài liệu gốc hiện là một report mô tả, nên `line_method_v1` vẫn là diễn giải có cấu trúc, chưa phải spec toán học chính thức.
- Vietlott có thể chống crawl mạnh hơn và buộc phải dựa nhiều vào fallback.
- Nếu chart/PDF template quá đẹp nhưng phụ thuộc nhiều native runtime, Windows packaging sẽ khó hơn.
- Nếu future web cần server-side analysis, local orchestrator sẽ phải tách thêm một lớp job runner.

## 24. Decision Log

- Decision: dùng Windows desktop làm giao diện đầu tiên.
  - Alternatives considered: web-first.
  - Rationale: user muốn desktop trước, thao tác tay, ít người dùng.

- Decision: chọn kiến trúc hybrid thay vì desktop-only hoặc cloud-first.
  - Alternatives considered: local monolith, thin client cloud jobs.
  - Rationale: cân bằng tốc độ MVP với nhu cầu AWS sync và web sau này.

- Decision: rule engine phải deterministic và versioned thành `line_method_v1`.
  - Alternatives considered: AI-generated reasoning, editable thresholds từ GUI.
  - Rationale: user đã chốt rule cố định từ tài liệu gốc.

- Decision: PDF render local nhưng quota enforce ở backend.
  - Alternatives considered: local-only quota, server-side PDF generation ngay từ đầu.
  - Rationale: local render nhanh hơn cho MVP nhưng vẫn cần centralized quota control.

- Decision: Gemini search chỉ là lớp reconcile cuối cùng.
  - Alternatives considered: dùng Gemini làm nguồn chính.
  - Rationale: bám yêu cầu ưu tiên Vietlott và giữ provenance rõ ràng.

- Decision: dùng DearPyGui cho desktop.
  - Alternatives considered: Electron, Qt, Tkinter.
  - Rationale: repo đã có GUI stack sẵn bằng DearPyGui.

- Decision: dùng Cognito + Lambda + DynamoDB + S3 cho phần cloud MVP.
  - Alternatives considered: ECS/Fargate full backend từ đầu.
  - Rationale: scale nhỏ, cần ít ops hơn, vẫn đủ cho auth/sync/quota/reconcile.

## 25. Recommended Next Steps

1. Viết `line_method_v1` spec từ report gốc dưới dạng YAML/Markdown rules.
2. Chuẩn hóa bộ dữ liệu mẫu 30 kỳ thành fixture cố định để làm golden tests.
3. Chốt danh sách nguồn fallback được phép dùng.
4. Thiết kế API contract cho:
   - login/session
   - quota reserve / release / complete
   - Gemini reconcile
   - report history list
5. Chốt layout wireframe cho desktop dashboard và PDF template.

## Final Disposition

Thiết kế này phù hợp để chuyển sang implementation planning. Phần rủi ro lớn nhất không nằm ở UI hay AWS, mà nằm ở việc formalize đúng `line_method_v1` từ tài liệu gốc narrative. Vì vậy, bước đầu tiên của implementation phải là khóa spec rule và bộ golden test trước khi viết crawler hay GUI.
