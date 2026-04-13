# I Ching RAG Redesign — Design Document

**Date:** 2026-03-15
**Status:** Design Finalized — Ready for Implementation
**Author:** Brainstorming session (user + Claude)

---

## Understanding Summary

- **What:** Thiết kế lại module I Ching từ pipeline predict thủ công sang hệ thống RAG (Retrieval Augmented Generation) với Sequential Chain
- **Why:** Cách cũ (`fetch_result → predict`) yêu cầu xử lý thủ công, không có luận đoán có chiều sâu; cách mới để AI đọc knowledge base và luận đoán theo từng bước tuần tự như một chuyên gia
- **Who:** Nội bộ — dùng cho luận đoán I Ching thuần túy (không trộn thị trường hay dự đoán tài chính)
- **Key constraints:** Gemini API đã có key; knowledge base chưa có nội dung (user sẽ viết từ sách); backward compatible với code cũ
- **Explicit non-goals:** Không dự đoán thị trường; không tích hợp dữ liệu thời gian thực trong giai đoạn này

---

## Assumptions

1. Knowledge base được viết tay bởi user từ sách I Ching — không auto-generate
2. Gemini API (`GEMINI_TEXT_API_KEY`) đã có trong `.env` và đủ quota
3. Số lượng bước luận đoán linh hoạt, xác định sau khi có nội dung sách
4. Mỗi lần chạy đọc file MD từ disk (không cache) — đơn giản, dễ chỉnh sửa KB
5. Output là văn bản luận đoán thuần túy I Ching, không kèm nhận định thị trường
6. Sequential chain (không song song) vì các bước luận đoán phụ thuộc thứ tự

---

## Decision Log

| # | Quyết định | Lựa chọn | Alternatives | Lý do |
|---|---|---|---|---|
| 1 | Output type | Pure I Ching interpretation (B) | Kèm nhận định thị trường (A), Kèm xác suất (C) | Giữ sạch domain, thị trường là layer riêng |
| 2 | Knowledge base format | Master file + topic MD files (C) | Single file (A), Database (B), YAML only (D) | Dễ mở rộng từng chủ đề, Gemini đọc tốt, human-editable |
| 3 | LLM provider | Gemini API (C) | OpenAI (A), Anthropic (B), Local LLM (D) | Đã có key, đã dùng trong image fallback |
| 4 | Agent mechanism | Sequential chain — flexible steps (D) | Single prompt (A), Fixed 6-step (B), Parallel agents (C) | Phù hợp với luận đoán có thứ tự; flexible để thêm bước sau |
| 5 | Integration | `--rag` flag trong CLI | Thay hoàn toàn pipeline cũ | Backward compatible, không phá code hiện tại |

---

## Design

### Part 1 — Folder Structure

```
src/iching/
├── knowledge/
│   └── luc-hao/
│       ├── 00-start.md          ← Master index: danh sách các bước luận đoán theo thứ tự
│       ├── 01-ban-que.md        ← Kiến thức về bản quẻ (quẻ gốc)
│       ├── 02-hao-dong.md       ← Kiến thức về hào động
│       ├── 03-the-ung.md        ← Kiến thức về thế hào / ứng hào
│       ├── 04-luc-than.md       ← Kiến thức về Lục Thân (cha mẹ, huynh đệ, quan quỷ...)
│       ├── 05-ngu-hanh.md       ← Kiến thức về ngũ hành, sinh khắc
│       └── 06-tong-hop.md       ← Hướng dẫn tổng hợp luận đoán cuối
│
└── rag/
    ├── __init__.py
    ├── knowledge_loader.py      ← Đọc 00-start.md + topic MD files
    ├── chain.py                 ← RAGChain: loop steps, build prompt, call Gemini
    └── gemini_client.py         ← Wrapper mỏng cho Gemini API
```

**Lý do:**
- `knowledge/luc-hao/` — tách riêng domain knowledge, dễ thêm loại quẻ khác sau
- `rag/` — tách riêng orchestration logic, không lẫn vào `core/`
- File MD — human-editable, không cần database, Gemini đọc tốt

---

### Part 2 — Knowledge Base Format

#### `00-start.md` — Master Index

```markdown
---
name: Lục Hào
version: "1.0"
steps:
  - step_id: ban-que
    topic: Bản Quẻ
    file: 01-ban-que.md
    description: Xác định bản quẻ và ý nghĩa tổng quát

  - step_id: hao-dong
    topic: Hào Động
    file: 02-hao-dong.md
    description: Phân tích hào động và ảnh hưởng

  - step_id: the-ung
    topic: Thế Hào và Ứng Hào
    file: 03-the-ung.md
    description: Xác định vị trí thế hào, ứng hào và quan hệ

  - step_id: luc-than
    topic: Lục Thân
    file: 04-luc-than.md
    description: Phân tích Lục Thân trên các hào

  - step_id: ngu-hanh
    topic: Ngũ Hành Sinh Khắc
    file: 05-ngu-hanh.md
    description: Phân tích tương tác ngũ hành

  - step_id: tong-hop
    topic: Tổng Hợp
    file: 06-tong-hop.md
    description: Hướng dẫn tổng hợp toàn bộ để đưa ra luận đoán cuối
---
```

#### `knowledge_loader.py`

```python
# src/iching/rag/knowledge_loader.py

from dataclasses import dataclass
from pathlib import Path
import yaml

@dataclass
class ReasoningStep:
    step_id: str
    topic: str
    file: str
    description: str

class KnowledgeLoader:
    def __init__(self, knowledge_dir: Path) -> None:
        self.knowledge_dir = knowledge_dir

    def load_steps(self) -> list[ReasoningStep]:
        """Đọc 00-start.md và trả về danh sách steps theo thứ tự."""
        start_file = self.knowledge_dir / "00-start.md"
        content = start_file.read_text(encoding="utf-8")

        # Parse YAML frontmatter
        _, frontmatter, _ = content.split("---", 2)
        meta = yaml.safe_load(frontmatter)

        return [ReasoningStep(**s) for s in meta["steps"]]

    def load_topic(self, filename: str) -> str:
        """Đọc nội dung một topic MD file."""
        topic_file = self.knowledge_dir / filename
        return topic_file.read_text(encoding="utf-8")
```

---

### Part 3 — Chain Execution & Context Accumulation

#### Data Models

```python
@dataclass
class StepResult:
    step_id: str
    topic: str
    reasoning: str      # Output của Gemini cho bước này

@dataclass
class ChainResult:
    steps: list[StepResult]
    final_interpretation: str   # Văn bản tổng hợp cuối cùng
    hexagram_context: dict      # IChingResult đã dùng (để audit)
```

#### `chain.py` — RAGChain

```python
# src/iching/rag/chain.py

class RAGChain:
    def __init__(self, knowledge_dir: Path, gemini_api_key: str) -> None:
        self.loader = KnowledgeLoader(knowledge_dir)
        self.gemini = GeminiClient(api_key=gemini_api_key)

    async def run(self, iching_result: IChingResult) -> ChainResult:
        steps_meta = self.loader.load_steps()   # Đọc 00-start.md
        accumulated_context = ""                # Tích lũy qua từng bước

        results = []
        for step in steps_meta:
            docs = self.loader.load_topic(step.file)    # Đọc nội dung MD

            prompt = self._build_prompt(
                hexagram=iching_result,
                topic_docs=docs,
                step=step,
                prior_context=accumulated_context,      # Context bước trước
            )

            response = await self.gemini.generate(prompt)
            results.append(StepResult(step.step_id, step.topic, response))

            # Tích lũy: bước sau nhìn thấy kết quả bước trước
            accumulated_context += f"\n### {step.topic}\n{response}\n"

        final = await self._synthesize(iching_result, accumulated_context)
        return ChainResult(
            steps=results,
            final_interpretation=final,
            hexagram_context=iching_result.to_dict(),
        )
```

#### Prompt Structure (mỗi bước)

```
Bạn đang luận đoán quẻ theo từng khía cạnh.

=== THÔNG TIN QUẺ ===
Bản quẻ: {hexagram_name}
Hào động: {moving_lines}
[... các thông tin khác từ IChingResult ...]

=== KIẾN THỨC ({topic}) ===
{nội dung từ file MD — do user viết từ sách}

=== LUẬN ĐOÁN ĐÃ CÓ ===
{accumulated_context}
↑ Trống ở bước 1, đầy dần sau mỗi bước

=== NHIỆM VỤ ===
Luận đoán {step.topic} của quẻ này dựa trên kiến thức trên.
Kết hợp với luận đoán đã có để tạo góc nhìn nhất quán.
Trả lời bằng tiếng Việt, súc tích và chính xác.
```

**`_synthesize()`** — bước cuối nhận toàn bộ `accumulated_context` và viết thành một đoạn văn luận đoán hoàn chỉnh.

---

### Part 4 — Integration với Code Hiện Tại

#### CLI — `--rag` flag

```python
# src/iching/cli/main.py — thêm --rag flag, backward compatible

async def _run(*, no_fallback: bool = False, use_rag: bool = False) -> None:
    # Bước 1: Tung quẻ + lấy kết quả (giữ nguyên hoàn toàn)
    line_info = prepare_hexagram()
    client = PlaywrightIChingClient(enable_legacy_image_fallback=not no_fallback)
    iching_result = await client.fetch_result(line_info)

    if use_rag:
        # Bước 2 (mới): Chạy RAG chain
        from src.iching.rag.chain import RAGChain
        from src.iching._config import KNOWLEDGE_DIR

        api_key = os.environ["GEMINI_TEXT_API_KEY"]
        chain = RAGChain(knowledge_dir=KNOWLEDGE_DIR, gemini_api_key=api_key)
        rag_result = await chain.run(iching_result)

        print(json.dumps({
            "hexagram": iching_result.to_dict(),
            "interpretation": rag_result.final_interpretation,
            "steps": [
                {"topic": s.topic, "reasoning": s.reasoning}
                for s in rag_result.steps
            ],
        }, ensure_ascii=False, indent=2))
    else:
        # Chế độ cũ: chỉ in raw IChingResult
        print(json.dumps(iching_result.to_dict(), ensure_ascii=False, indent=2))
```

#### Luồng tổng thể

```
prepare_hexagram()
       ↓ (tung quẻ — giữ nguyên)
PlaywrightIChingClient.fetch_result()
       ↓ (Playwright + DOM parser — giữ nguyên)
IChingResult
       ↓ (nếu --rag)
RAGChain.run(iching_result)
    ├── KnowledgeLoader.load_steps()     → đọc 00-start.md
    ├── Loop mỗi step:
    │   ├── load_topic(step.file)        → đọc nội dung MD
    │   ├── _build_prompt(...)           → kết hợp quẻ + KB + context tích lũy
    │   ├── GeminiClient.generate(...)   → gọi Gemini API
    │   └── accumulated_context += ...  → tích lũy cho bước tiếp
    └── _synthesize(accumulated_context) → tổng hợp cuối
       ↓
ChainResult
    ├── final_interpretation  (văn bản luận đoán hoàn chỉnh)
    ├── steps[]               (từng bước reasoning — để debug/audit)
    └── hexagram_context      (raw IChingResult — để truy vết)
```

---

## Thêm vào `_config.py`

```python
# src/iching/_config.py — thêm:
KNOWLEDGE_DIR: Path = Path(__file__).parent / "knowledge" / "luc-hao"
```

---

## Risks & Mitigations

| Risk | Khả năng | Mitigation |
|---|---|---|
| Knowledge base chưa có nội dung | Cao (user cần viết tay) | Template files được tạo sẵn; system hoạt động khi KB đầy đủ |
| Gemini output không nhất quán qua các bước | Trung bình | `accumulated_context` giúp Gemini giữ tính nhất quán |
| Token limit nếu KB quá dài | Thấp (MD files nhỏ) | Mỗi bước chỉ load 1 topic file; monitor nếu cần |
| Backward compatibility | Không có (dùng `--rag` flag) | Code cũ hoàn toàn không bị ảnh hưởng |

---

## Implementation Plan (sau khi design được chấp thuận)

- [ ] Thêm `KNOWLEDGE_DIR` vào `src/iching/_config.py`
- [ ] Tạo `src/iching/rag/__init__.py`
- [ ] Implement `src/iching/rag/knowledge_loader.py`
- [ ] Implement `src/iching/rag/gemini_client.py`
- [ ] Implement `src/iching/rag/chain.py`
- [ ] Cập nhật `src/iching/cli/main.py` với `--rag` flag
- [ ] Tạo template `src/iching/knowledge/luc-hao/00-start.md`
- [ ] Tạo skeleton MD files cho từng topic (user điền nội dung sách)
- [ ] Viết tests cho `KnowledgeLoader` và `RAGChain`
