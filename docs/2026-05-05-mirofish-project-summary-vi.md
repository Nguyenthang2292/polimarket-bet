# MiroFish: tóm tắt dự án tiếng Việt

Nguồn: [github.com/666ghj/MiroFish](https://github.com/666ghj/MiroFish)  
Thời điểm kiểm tra: 2026-05-05

## Tổng quan

MiroFish là một ứng dụng mô phỏng và dự báo bằng multi-agent, tự mô tả là "A Simple and Universal Swarm Intelligence Engine, Predicting Anything". Ý tưởng cốt lõi là biến tài liệu đầu vào như báo cáo, tin tức, phân tích hoặc bối cảnh truyện thành một "thế giới số song song", trong đó nhiều agent có persona, ký ức và hành vi riêng tương tác với nhau để suy diễn diễn biến tương lai.

Theo README, người dùng chỉ cần tải seed materials lên và mô tả yêu cầu dự báo bằng ngôn ngữ tự nhiên. Hệ thống sẽ xây graph tri thức, tạo agent profile, chạy mô phỏng xã hội, sinh báo cáo và cho phép tương tác sâu với báo cáo hoặc từng agent.

Repo hiện là dự án public, license [AGPL-3.0](https://github.com/666ghj/MiroFish/blob/main/LICENSE), ngôn ngữ chính là Python và Vue. Metadata GitHub tại thời điểm kiểm tra: khoảng 59,2k stars, 9,2k forks, homepage [mirofish.ai](https://mirofish.ai), demo công khai [666ghj.github.io/mirofish-demo](https://666ghj.github.io/mirofish-demo/).

## Mục tiêu sản phẩm

MiroFish hướng tới hai nhóm use case:

- Dự báo nghiêm túc: mô phỏng phản ứng công chúng, thử nghiệm chính sách, truyền thông, tin tức hoặc sự kiện xã hội trước khi ra quyết định.
- Sandbox sáng tạo: suy diễn kết thúc truyện, kịch bản giả định, phản ứng nhân vật hoặc thế giới tưởng tượng.

README hiện đưa demo cụ thể về mô phỏng dư luận và suy diễn phần thất lạc của "Hồng Lâu Mộng". Các ví dụ tài chính/chính trị được nhắc là sẽ có thêm, không nên hiểu là đã có bộ benchmark dự báo tài chính hoàn chỉnh.

## Luồng hoạt động chính

```mermaid
flowchart TD
    A["Upload tài liệu seed + yêu cầu dự báo"] --> B["LLM sinh ontology"]
    B --> C["Trích xuất văn bản và build Zep graph"]
    C --> D["Đọc entity từ graph"]
    D --> E["Sinh persona / OASIS agent profile"]
    E --> F["Sinh cấu hình mô phỏng"]
    F --> G["Chạy mô phỏng Twitter / Reddit"]
    G --> H["Thu action, post, comment, timeline"]
    H --> I["ReportAgent phân tích bằng tool + graph search"]
    I --> J["Báo cáo Markdown + chat / interview agent"]
```

## Kiến trúc kỹ thuật

### Backend

Backend là Flask app, khởi động từ `backend/run.py` và factory `backend/app/__init__.py`. App đăng ký ba blueprint chính:

| Blueprint | Prefix | Vai trò |
| --- | --- | --- |
| `graph_bp` | `/api/graph` | Upload tài liệu, sinh ontology, build graph tri thức, quản lý project/task. |
| `simulation_bp` | `/api/simulation` | Tạo simulation, chuẩn bị profile, chạy/dừng mô phỏng, đọc timeline/action/post/comment, interview agent. |
| `report_bp` | `/api/report` | Sinh báo cáo, tải báo cáo Markdown, chat với ReportAgent, xem log và debug tool. |

Các service đáng chú ý:

- `OntologyGenerator`: dùng LLM để sinh entity types, edge types và tóm tắt phân tích từ tài liệu đầu vào.
- `GraphBuilderService`: tạo graph trong Zep, set ontology, chia nhỏ văn bản và nạp episode vào graph.
- `ZepEntityReader`: đọc và lọc entity từ Zep graph.
- `OasisProfileGenerator`: biến entity thành agent profile cho OASIS, có cả chế độ LLM và fallback rule-based.
- `SimulationConfigGenerator`: sinh tham số mô phỏng như platform, thời gian, sự kiện, mức hoạt động agent.
- `SimulationManager`: lưu state của simulation vào filesystem.
- `SimulationRunner`: khởi chạy process mô phỏng, theo dõi trạng thái, đọc action log, hỗ trợ stop/close/interview.
- `ZepGraphMemoryUpdater`: đẩy hoạt động mới của agent trở lại graph memory.
- `ReportAgent`: dùng các tool truy vấn graph, lập outline và sinh báo cáo theo từng section.
- `ZepToolsService`: cung cấp search, statistics, insight forge, panorama search và interview helpers cho ReportAgent.

### Frontend

Frontend là Vue 3 + Vite, dùng `axios`, `vue-router`, `vue-i18n` và `d3`. Các route chính:

| Route | View | Ý nghĩa |
| --- | --- | --- |
| `/` | `Home` | Trang bắt đầu và lịch sử mô phỏng. |
| `/process/:projectId` | `MainView` | Quy trình build graph và chuẩn bị project. |
| `/simulation/:simulationId` | `SimulationView` | Chuẩn bị simulation, profile và config. |
| `/simulation/:simulationId/start` | `SimulationRunView` | Chạy mô phỏng và xem trạng thái realtime. |
| `/report/:reportId` | `ReportView` | Xem báo cáo và log sinh báo cáo. |
| `/interaction/:reportId` | `InteractionView` | Chat/interact sau báo cáo. |

Frontend gọi backend qua `VITE_API_BASE_URL`, mặc định `http://localhost:5001`. Giao diện có i18n tiếng Trung/Anh qua `locales/zh.json`, `locales/en.json` và `vue-i18n`.

## API chính

Nhóm graph:

- `POST /api/graph/ontology/generate`: upload PDF/Markdown/TXT và yêu cầu mô phỏng, sinh ontology.
- `POST /api/graph/build`: build Zep graph từ project đã có ontology.
- `GET /api/graph/task/<task_id>`: xem tiến độ task.
- `GET /api/graph/data/<graph_id>`: lấy node/edge graph.
- `GET /api/graph/project/list`: liệt kê project.

Nhóm simulation:

- `POST /api/simulation/create`: tạo simulation từ project/graph.
- `POST /api/simulation/prepare`: sinh profile, config và file mô phỏng.
- `POST /api/simulation/start`: chạy simulation.
- `POST /api/simulation/stop`: dừng simulation.
- `GET /api/simulation/<simulation_id>/run-status`: trạng thái chạy.
- `GET /api/simulation/<simulation_id>/timeline`: timeline theo round.
- `GET /api/simulation/<simulation_id>/actions`: lịch sử hành động agent.
- `GET /api/simulation/<simulation_id>/posts`: post mô phỏng.
- `GET /api/simulation/<simulation_id>/comments`: comment mô phỏng.
- `POST /api/simulation/interview`, `/interview/batch`, `/interview/all`: phỏng vấn một hoặc nhiều agent.

Nhóm report:

- `POST /api/report/generate`: sinh báo cáo bất đồng bộ.
- `GET /api/report/<report_id>`: lấy báo cáo.
- `GET /api/report/<report_id>/download`: tải Markdown.
- `POST /api/report/chat`: chat với ReportAgent.
- `GET /api/report/<report_id>/agent-log`: log structured của ReportAgent.
- `GET /api/report/<report_id>/console-log`: console log.
- `POST /api/report/tools/search`: debug graph search.
- `POST /api/report/tools/statistics`: debug thống kê graph.

## Dependency và cấu hình

Backend yêu cầu Python 3.11 hoặc 3.12, dùng `uv` để quản lý môi trường. Dependency chính:

- `flask`, `flask-cors`
- `openai` SDK, nhưng dùng theo chuẩn OpenAI-compatible endpoint
- `zep-cloud==3.13.0`
- `camel-oasis==0.2.5`, `camel-ai==0.2.78`
- `PyMuPDF`, `charset-normalizer`, `chardet`
- `python-dotenv`, `pydantic`

Frontend yêu cầu Node.js 18+, dùng Vue/Vite:

- `vue`, `vue-router`, `vue-i18n`
- `axios`
- `d3`
- `vite`, `@vitejs/plugin-vue`

Biến môi trường bắt buộc:

```env
LLM_API_KEY=your_api_key
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_MODEL_NAME=qwen-plus
ZEP_API_KEY=your_zep_api_key
```

README khuyến nghị Qwen Plus qua Alibaba Bailian, nhưng backend chấp nhận bất kỳ LLM API nào tương thích OpenAI SDK.

## Cách chạy

Chạy từ source:

```bash
npm run setup:all
npm run dev
```

Service mặc định:

- Frontend: `http://localhost:3000`
- Backend API: `http://localhost:5001`

Chạy bằng Docker:

```bash
cp .env.example .env
docker compose up -d
```

`docker-compose.yml` dùng image `ghcr.io/666ghj/mirofish:latest`, expose port `3000` và `5001`, mount `./backend/uploads:/app/backend/uploads`.

## Điểm mạnh

- Quy trình end-to-end khá rõ: upload tài liệu, build graph, tạo agent, chạy mô phỏng, sinh báo cáo, tương tác hậu mô phỏng.
- Backend chia module tốt theo graph/simulation/report, dễ lần theo trách nhiệm.
- Dùng Zep làm graph memory, phù hợp với bài toán entity/relation/memory dài hạn.
- Tận dụng OASIS/CAMEL thay vì tự viết toàn bộ social simulation engine.
- Có frontend đầy đủ để người dùng phi kỹ thuật chạy workflow.
- Có cơ chế task/progress/log để theo dõi các thao tác dài.
- ReportAgent có tool search và log chi tiết, giúp kiểm tra phần nào quá trình reasoning/report generation.

## Hạn chế và rủi ro

- Tuyên bố "predict anything" nên được hiểu là định vị sản phẩm, không phải cam kết độ chính xác. Chất lượng dự báo phụ thuộc mạnh vào dữ liệu seed, ontology, LLM, cấu hình simulation và giả định hành vi agent.
- Cần LLM API và Zep Cloud; chạy simulation nhiều round có thể tốn chi phí đáng kể.
- `TaskManager` là in-memory singleton, phù hợp dev/single-process hơn là production nhiều worker.
- Dockerfile hiện chạy `npm run dev`, tức thiên về chế độ dev hơn là production hardening.
- Vì license là AGPL-3.0, nếu sửa và cung cấp dịch vụ qua mạng, cần xem kỹ nghĩa vụ công bố source tương ứng.
- OASIS/Twitter/Reddit simulation là mô phỏng hành vi xã hội, không thay thế dữ liệu thị trường/thực nghiệm nếu dùng cho quyết định tài chính hoặc chính sách thật.

## Đánh giá nhanh

MiroFish là một project đáng chú ý nếu mục tiêu là nghiên cứu multi-agent simulation, public-opinion modeling hoặc xây giao diện demo cho graph-based scenario analysis. Giá trị chính nằm ở pipeline kết hợp LLM + knowledge graph + OASIS social simulation + report agent.

Nếu muốn dùng cho production, phần nên kiểm tra trước là độ bền state/task khi restart, chi phí LLM/Zep, tính tái lập của simulation, kiểm soát prompt/ontology, bảo mật file upload và nghĩa vụ AGPL. Nếu chỉ dùng để thử nghiệm nội bộ hoặc làm cảm hứng kiến trúc, repo đã có đủ khung frontend/backend để học và mở rộng.

## Nguồn đã đọc

- [README.md](https://github.com/666ghj/MiroFish/blob/main/README.md)
- [package.json](https://github.com/666ghj/MiroFish/blob/main/package.json)
- [backend/pyproject.toml](https://github.com/666ghj/MiroFish/blob/main/backend/pyproject.toml)
- [frontend/package.json](https://github.com/666ghj/MiroFish/blob/main/frontend/package.json)
- [backend/app/\_\_init\_\_.py](https://github.com/666ghj/MiroFish/blob/main/backend/app/__init__.py)
- [backend/app/api/graph.py](https://github.com/666ghj/MiroFish/blob/main/backend/app/api/graph.py)
- [backend/app/api/simulation.py](https://github.com/666ghj/MiroFish/blob/main/backend/app/api/simulation.py)
- [backend/app/api/report.py](https://github.com/666ghj/MiroFish/blob/main/backend/app/api/report.py)
- [frontend/src/router/index.js](https://github.com/666ghj/MiroFish/blob/main/frontend/src/router/index.js)
- [docker-compose.yml](https://github.com/666ghj/MiroFish/blob/main/docker-compose.yml)
