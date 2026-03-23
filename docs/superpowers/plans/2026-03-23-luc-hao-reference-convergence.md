# Luc Hao Reference Convergence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Converge all 26 files in `src/iching/knowledge/luc-hao/reference/` to the canonical new-format template so the full reference set is RAG-ready with consistent structure, hook declarations, and machine-readable YAML blocks.

**Architecture:** Three ordered batches: (A) add `Retrieval Notes` + `Source Boundary` + `source_coverage` to the 13 old-format files (00–12); (B) normalize `should_link_with` and `delegates_to` hooks across all 26 files to path-only format; (C) resolve Glossary policy and minor naming drift.

**Tech Stack:** Markdown + YAML blocks — edit with the `Edit` tool. No code compilation. Verification is structural inspection of each file after editing.

---

## Canonical Template Reference

Every file MUST have these sections in this order:

```
1. ## Metadata          (YAML: id, version, language, domain, topic, status, last_updated, source_type, source_coverage, parsing_hint)
2. ## Retrieval Notes   (YAML: verified_from, recommended_chunk_units, retrieval_aliases, should_link_with, caution)
3. ## Source Boundary   (prose + YAML: owns, delegates_to)
4. ## Schema            (YAML: field definitions)
5. [core data sections] (topic-specific)
6. ## Case Patterns     (when applicable)
7. ## Principles        (prose + YAML rule_set)
8. ## Glossary          (prose + YAML glossary — present if file has domain-specific terms; omitted if terms are covered by hub files)
```

### Hook Contract Rules

- `should_link_with`: **path-only list**, no caution prose, no comments — paths only
- `caution`: separate field in retrieval_notes YAML, snake_case list items, prose stays here NOT in should_link_with
- `source_boundary.owns`: concise snake_case list of concepts this file owns
- `source_boundary.delegates_to`: map of `file_path: subdomain_key` entries

---

## File Structure Map

**Modified (Batch A — add sections):**
- `src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md`
- `src/iching/knowledge/luc-hao/reference/01-thien-can.md`
- `src/iching/knowledge/luc-hao/reference/02-dia-chi.md`
- `src/iching/knowledge/luc-hao/reference/03-bat-quai.md`
- `src/iching/knowledge/luc-hao/reference/04-luc-than.md`
- `src/iching/knowledge/luc-hao/reference/05-luc-than-6-gods.md`
- `src/iching/knowledge/luc-hao/reference/06-the-ung.md`
- `src/iching/knowledge/luc-hao/reference/07-dung-than.md`
- `src/iching/knowledge/luc-hao/reference/08-phi-phuc.md`
- `src/iching/knowledge/luc-hao/reference/09-tien-thoai.md`
- `src/iching/knowledge/luc-hao/reference/10-nguyen-than.md`
- `src/iching/knowledge/luc-hao/reference/11-ky-than.md`
- `src/iching/knowledge/luc-hao/reference/12-cuu-than.md`

**Modified (Batch B — normalize hooks, all 26):**
- All files above + `13-suy-vuong-cua-hao.md` through `25-ung-ky.md`

**Modified (Batch C — glossary + naming drift):**
- Files where Glossary is absent but domain terms are file-local (determined during Batch B scan)

---

## Batch A — Add Missing Sections to Files 00–12

### Task 1: Migrate `00-ngu-hanh.md`

**File:** `src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md`

- [ ] **Step 1: Read the file** to locate the exact position after `## Metadata` YAML block and before `## Schema`

- [ ] **Step 2: Add `source_coverage` to Metadata YAML block**

  Insert inside the existing YAML block after `source_type: summary`:
  ```yaml
  source_coverage:
    primary_source: general_iching_foundation
    direct_from_source:
      - ngu_hanh_element_definitions
      - tuong_sinh_tuong_khac_relationships
      - vuong_suy_by_season
      - am_duong_ngu_hanh_map
      - dia_chi_reverse_lookup
    normalized_or_inferred_structure:
      - schema_metadata_cho_agent
      - yaml_hoa_de_parse
  ```

- [ ] **Step 3: Insert `## Retrieval Notes` section** immediately after closing ` ``` ` of Metadata YAML, before `## Schema`:

  ```markdown
  ## Retrieval Notes

  ```yaml
  # TYPE: retrieval | provenance
  # SECTION: retrieval_notes
  retrieval_notes:
    verified_from:
      - general_iching_foundation
    recommended_chunk_units:
      - foundation
      - elements
      - relationships
      - vuong_suy
      - am_duong
    retrieval_aliases:
      - ngũ hành
      - tương sinh
      - tương khắc
      - vượng tướng hưu tù tử
      - ngũ hành ngũ hành
      - mộc hỏa thổ kim thủy
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/01-thien-can.md
      - src/iching/knowledge/luc-hao/reference/02-dia-chi.md
      - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md
    caution:
      - vuong_suy_theo_mua_o_day_la_cho_ngu_hanh_tong_quat_vuong_suy_cua_hao_trong_que_xem_tai_13
      - tra_cuu_thuoc_tinh_dia_chi_day_du_xem_tai_02_dia_chi
  ```​
  ```

- [ ] **Step 4: Insert `## Source Boundary` section** immediately after `## Retrieval Notes` block, before `## Schema`:

  ```markdown
  ## Source Boundary

  - file này giữ ownership cho định nghĩa ngũ hành, quan hệ tương sinh tương khắc, và vượng suy theo mùa ở cấp độ nền tảng.
  - mapping ngũ hành → thiên can: xem `01-thien-can.md`; mapping ngũ hành → địa chi: xem `02-dia-chi.md`.
  - vượng suy của từng hào trong quẻ (kết hợp với nguyệt kiến): xem `13-suy-vuong-cua-hao.md`.

  ```yaml
  # TYPE: provenance | boundary
  # SECTION: source_boundary
  source_boundary:
    owns:
      - ngu_hanh_element_definitions
      - tuong_sinh_tuong_khac_cycles
      - vuong_suy_by_season_general
      - am_duong_ngu_hanh_map
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/01-thien-can.md: thien_can_ngu_hanh_mapping
      - src/iching/knowledge/luc-hao/reference/02-dia-chi.md: dia_chi_ngu_hanh_mapping
      - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md: vuong_suy_application_in_hexagram
  ```​
  ```

- [ ] **Step 5: Verify structure** — confirm file now has sections in order: Metadata → Retrieval Notes → Source Boundary → Schema → data sections → Principles → Glossary

- [ ] **Step 6: Commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md
  git commit -m "feat(rag): add Retrieval Notes + Source Boundary to 00-ngu-hanh"
  ```

---

### Task 2: Migrate `01-thien-can.md`

**File:** `src/iching/knowledge/luc-hao/reference/01-thien-can.md`

- [ ] **Step 1: Read the full file** to understand current structure

- [ ] **Step 2: Add `source_coverage` to Metadata YAML** (after `source_type: summary`):
  ```yaml
  source_coverage:
    primary_source: general_iching_foundation
    direct_from_source:
      - thien_can_element_definitions
      - am_duong_per_can
      - phuong_vi_per_can
    normalized_or_inferred_structure:
      - schema_metadata_cho_agent
      - yaml_hoa_de_parse
  ```

- [ ] **Step 3: Insert `## Retrieval Notes`** after Metadata, before `## Schema`:
  ```yaml
  retrieval_notes:
    verified_from:
      - general_iching_foundation
    recommended_chunk_units:
      - elements
    retrieval_aliases:
      - thiên can
      - thập thiên can
      - giáp ất bính đinh mậu kỷ canh tân nhâm quý
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md
      - src/iching/knowledge/luc-hao/reference/02-dia-chi.md
    caution:
      - thien_can_khong_xac_dinh_quan_he_sinh_khac_truc_tiep_xem_00_ngu_hanh
  ```

- [ ] **Step 4: Insert `## Source Boundary`** after Retrieval Notes, before `## Schema`:
  ```yaml
  source_boundary:
    owns:
      - thien_can_definitions
      - am_duong_can_map
      - phuong_vi_can_map
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md: element_relationship_cycles
      - src/iching/knowledge/luc-hao/reference/02-dia-chi.md: can_chi_combination_rules
  ```

- [ ] **Step 5: Verify structure and commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/01-thien-can.md
  git commit -m "feat(rag): add Retrieval Notes + Source Boundary to 01-thien-can"
  ```

---

### Task 3: Migrate `02-dia-chi.md`

**File:** `src/iching/knowledge/luc-hao/reference/02-dia-chi.md`

- [ ] **Step 1: Read the full file**

- [ ] **Step 2: Add `source_coverage` to Metadata YAML**:
  ```yaml
  source_coverage:
    primary_source: general_iching_foundation
    direct_from_source:
      - dia_chi_element_definitions
      - luc_hop_pairs
      - luc_xung_pairs
      - tam_hop_cuc_groups
      - tam_hinh_groups
    normalized_or_inferred_structure:
      - schema_metadata_cho_agent
      - yaml_hoa_de_parse
  ```

- [ ] **Step 3: Insert `## Retrieval Notes`**:
  ```yaml
  retrieval_notes:
    verified_from:
      - general_iching_foundation
    recommended_chunk_units:
      - elements
      - relationships
    retrieval_aliases:
      - địa chi
      - thập nhị địa chi
      - tý sửu dần mão thìn tị ngọ mùi thân dậu tuất hợi
      - lục hợp địa chi
      - lục xung địa chi
      - tam hợp cục
      - tam hình
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md
      - src/iching/knowledge/luc-hao/reference/01-thien-can.md
      - src/iching/knowledge/luc-hao/reference/18-luc-hop.md
      - src/iching/knowledge/luc-hao/reference/19-tam-hop-cuc.md
      - src/iching/knowledge/luc-hao/reference/20-luc-xung.md
      - src/iching/knowledge/luc-hao/reference/21-tam-hinh.md
    caution:
      - file_nay_chi_liet_ke_du_lieu_tra_cuu_co_ban_ung_dung_luc_hop_luc_xung_trong_luan_que_xem_18_den_21
  ```

- [ ] **Step 4: Insert `## Source Boundary`**:
  ```yaml
  source_boundary:
    owns:
      - dia_chi_definitions
      - ngu_hanh_am_duong_per_chi
      - basic_relationship_lookup_tables
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md: element_relationship_cycles
      - src/iching/knowledge/luc-hao/reference/18-luc-hop.md: luc_hop_application_rules
      - src/iching/knowledge/luc-hao/reference/19-tam-hop-cuc.md: tam_hop_cuc_application_rules
      - src/iching/knowledge/luc-hao/reference/20-luc-xung.md: luc_xung_application_rules
      - src/iching/knowledge/luc-hao/reference/21-tam-hinh.md: tam_hinh_application_rules
  ```

- [ ] **Step 5: Verify structure and commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/02-dia-chi.md
  git commit -m "feat(rag): add Retrieval Notes + Source Boundary to 02-dia-chi"
  ```

---

### Task 4: Migrate `03-bat-quai.md`

**File:** `src/iching/knowledge/luc-hao/reference/03-bat-quai.md`

- [ ] **Step 1: Read the full file**

- [ ] **Step 2: Add `source_coverage` to Metadata YAML**:
  ```yaml
  source_coverage:
    primary_source: general_iching_foundation
    direct_from_source:
      - bat_quai_element_definitions
      - cau_truc_que_structure
      - cung_system
      - hao_dong_tinh_rules
    normalized_or_inferred_structure:
      - schema_metadata_cho_agent
      - workflow_bridge_section
      - yaml_hoa_de_parse
  ```

- [ ] **Step 3: Insert `## Retrieval Notes`**:
  ```yaml
  retrieval_notes:
    verified_from:
      - general_iching_foundation
    recommended_chunk_units:
      - cau_truc_que
      - elements
      - quai_polarity
      - cung_phan
    retrieval_aliases:
      - bát quái
      - tám quái
      - càn khảm cấn chấn tốn ly khôn đoài
      - cung quẻ
      - quẻ nội quẻ ngoại
      - hào động hào tĩnh
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md
      - src/iching/knowledge/luc-hao/reference/04-luc-than.md
      - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md
    caution:
      - bang_fixtures_trong_file_nay_la_lookup_khong_phai_quy_tac_luan_que
      - ung_dung_luc_than_assignment_xem_04_luc_than
  ```

- [ ] **Step 4: Insert `## Source Boundary`**:
  ```yaml
  source_boundary:
    owns:
      - bat_quai_element_property_map
      - hexagram_structure_rules
      - cung_assignment_system
      - hao_dong_tinh_definitions
      - quai_polarity_map
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md: element_relationship_cycles
      - src/iching/knowledge/luc-hao/reference/04-luc-than.md: luc_than_assignment_to_hexagram
      - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md: dong_tinh_interaction_logic
  ```

- [ ] **Step 5: Verify structure and commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/03-bat-quai.md
  git commit -m "feat(rag): add Retrieval Notes + Source Boundary to 03-bat-quai"
  ```

---

### Task 5: Migrate `04-luc-than.md`

**File:** `src/iching/knowledge/luc-hao/reference/04-luc-than.md`

- [ ] **Step 1: Read the full file**

- [ ] **Step 2: Add `source_coverage` to Metadata YAML**:
  ```yaml
  source_coverage:
    primary_source: general_iching_foundation
    direct_from_source:
      - luc_than_definitions
      - assignment_rules_per_quai
      - fixtures_lookup_table
    normalized_or_inferred_structure:
      - schema_metadata_cho_agent
      - yaml_hoa_de_parse
  ```

- [ ] **Step 3: Insert `## Retrieval Notes`**:
  ```yaml
  retrieval_notes:
    verified_from:
      - general_iching_foundation
    recommended_chunk_units:
      - rules
      - elements
      - relationships
      - fixtures
    retrieval_aliases:
      - lục thân
      - sáu quan hệ thân tộc
      - phụ mẫu huynh đệ thê tài tử tôn quan quỷ
      - six relations
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/03-bat-quai.md
      - src/iching/knowledge/luc-hao/reference/05-luc-than-6-gods.md
      - src/iching/knowledge/luc-hao/reference/06-the-ung.md
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md
    caution:
      - luc_than_xac_dinh_doi_tuong_khac_luc_than_6_gods_xac_dinh_tinh_chat_khong_nham_lan
      - ket_hop_the_ung_o_06_de_biet_hao_nao_la_ta_hao_nao_la_doi_tuong
  ```

- [ ] **Step 4: Insert `## Source Boundary`**:
  ```yaml
  source_boundary:
    owns:
      - luc_than_definitions
      - luc_than_assignment_rules
      - luc_than_scope_per_relation
      - fixtures_lookup_all_quai
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/05-luc-than-6-gods.md: tinh_chat_quality_layer
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md: dung_than_selection_by_luc_than
      - src/iching/knowledge/luc-hao/reference/06-the-ung.md: the_ung_position_layer
  ```

- [ ] **Step 5: Verify structure and commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/04-luc-than.md
  git commit -m "feat(rag): add Retrieval Notes + Source Boundary to 04-luc-than"
  ```

---

### Task 6: Migrate `05-luc-than-6-gods.md`

**File:** `src/iching/knowledge/luc-hao/reference/05-luc-than-6-gods.md`

- [ ] **Step 1: Read the full file**

- [ ] **Step 2: Add `source_coverage` to Metadata YAML**:
  ```yaml
  source_coverage:
    primary_source: general_iching_foundation
    direct_from_source:
      - luc_than_6gods_definitions
      - assignment_rules_by_day_stem
      - quality_characteristics_per_god
    normalized_or_inferred_structure:
      - schema_metadata_cho_agent
      - yaml_hoa_de_parse
  ```

- [ ] **Step 3: Insert `## Retrieval Notes`**:
  ```yaml
  retrieval_notes:
    verified_from:
      - general_iching_foundation
    recommended_chunk_units:
      - assignment_rules
      - elements
    retrieval_aliases:
      - lục thần
      - sáu thần
      - thanh long bạch hổ chu tước câu trần đằng xà huyền vũ
      - six gods
      - six spirits
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/04-luc-than.md
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md
    caution:
      - luc_than_6gods_khong_quyet_dinh_cat_hung_chi_xac_dinh_tinh_chat_nguyen_nhan
      - ket_hop_04_luc_than_de_biet_chuyen_gi_xay_ra_ket_hop_5_de_biet_tinh_chat_the_nao
  ```

- [ ] **Step 4: Insert `## Source Boundary`**:
  ```yaml
  source_boundary:
    owns:
      - luc_than_6gods_definitions
      - assignment_by_day_stem
      - quality_characteristics_per_god
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/04-luc-than.md: relation_identity_layer
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md: dung_than_selection_context
  ```

- [ ] **Step 5: Verify structure and commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/05-luc-than-6-gods.md
  git commit -m "feat(rag): add Retrieval Notes + Source Boundary to 05-luc-than-6-gods"
  ```

---

### Task 7: Migrate `06-the-ung.md`

**File:** `src/iching/knowledge/luc-hao/reference/06-the-ung.md`

Note: this file already has `source_coverage` in Metadata — skip Step 2. Only add the two missing sections.

- [ ] **Step 1: Read the full file** to confirm source_coverage exists and locate insertion points

- [ ] **Step 2: Insert `## Retrieval Notes`** after Metadata, before `## Schema`:
  ```yaml
  retrieval_notes:
    verified_from:
      - src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_44_64.md
    recommended_chunk_units:
      - core_roles
      - the_ung_positions
      - luc_than_tri_the
    retrieval_aliases:
      - thế ứng
      - thế hào
      - ứng hào
      - trì thế
      - lục thân trì thế
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/04-luc-than.md
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md
      - src/iching/knowledge/luc-hao/reference/03-bat-quai.md
    caution:
      - the_ung_positions_theo_cung_la_phan_normalized_khong_truc_tiep_tu_nguon_nguyen_van
      - khi_luan_the_ung_phai_ket_hop_luc_than_tri_the_moi_ra_duoc_y_nghia_day_du
  ```

- [ ] **Step 3: Insert `## Source Boundary`** after Retrieval Notes, before `## Schema`:
  ```yaml
  source_boundary:
    owns:
      - the_ung_core_role_definitions
      - the_ung_positions_per_cung
      - luc_than_tri_the_rules
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md: dung_than_selection_rules
      - src/iching/knowledge/luc-hao/reference/04-luc-than.md: luc_than_identity_layer
      - src/iching/knowledge/luc-hao/reference/03-bat-quai.md: cung_system
  ```

- [ ] **Step 4: Verify structure and commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/06-the-ung.md
  git commit -m "feat(rag): add Retrieval Notes + Source Boundary to 06-the-ung"
  ```

---

### Task 8: Migrate `07-dung-than.md` (Hub File)

**File:** `src/iching/knowledge/luc-hao/reference/07-dung-than.md`

This is a hub file — it should receive strong inbound references and have broad `should_link_with`.

- [ ] **Step 1: Read the full file**

- [ ] **Step 2: Add `source_coverage` to Metadata YAML** (confirmed missing in current file — unlike `06-the-ung.md` which already has it):
  ```yaml
  source_coverage:
    primary_source: general_iching_foundation
    direct_from_source:
      - dung_than_core_selection_rules
      - selection_by_luc_than
      - dual_appearance_priority
      - dual_appearance_exceptions
    normalized_or_inferred_structure:
      - schema_metadata_cho_agent
      - yaml_hoa_de_parse
  ```

- [ ] **Step 3: Insert `## Retrieval Notes`** after Metadata, before `## Schema`:
  ```yaml
  retrieval_notes:
    verified_from:
      - general_iching_foundation
    recommended_chunk_units:
      - core_selection
      - luc_than_selection
      - dual_appearance_priority
      - dual_appearance_exceptions
    retrieval_aliases:
      - dụng thần
      - chọn dụng thần
      - lưỡng hiện
      - thế hào dụng thần
      - ứng hào dụng thần
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/04-luc-than.md
      - src/iching/knowledge/luc-hao/reference/05-luc-than-6-gods.md
      - src/iching/knowledge/luc-hao/reference/06-the-ung.md
      - src/iching/knowledge/luc-hao/reference/10-nguyen-than.md
      - src/iching/knowledge/luc-hao/reference/11-ky-than.md
      - src/iching/knowledge/luc-hao/reference/12-cuu-than.md
      - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md
      - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md
    caution:
      - the_tai_trong_bang_luc_than_selection_la_the_tai_luc_than_khong_phai_the_hao
      - luong_hien_uu_tien_hao_dong_nhung_khong_tuyet_doi_hoa_can_xet_toan_cuc
  ```

- [ ] **Step 4: Insert `## Source Boundary`** after Retrieval Notes, before `## Schema`:
  ```yaml
  source_boundary:
    owns:
      - dung_than_selection_rules_by_scenario
      - luc_than_scope_definitions
      - dual_appearance_priority_algorithm
      - dual_appearance_exceptions
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/04-luc-than.md: luc_than_identity_and_scope
      - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md: vuong_suy_assessment_of_dung_than
      - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md: sinh_khac_impact_on_dung_than
  ```

- [ ] **Step 5: Verify structure and commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/07-dung-than.md
  git commit -m "feat(rag): add Retrieval Notes + Source Boundary to 07-dung-than (hub)"
  ```

---

### Task 9: Migrate `08-phi-phuc.md`

**File:** `src/iching/knowledge/luc-hao/reference/08-phi-phuc.md`

- [ ] **Step 1: Read the full file**

- [ ] **Step 2: Add `source_coverage` to Metadata YAML**:
  ```yaml
  source_coverage:
    primary_source: general_iching_foundation
    direct_from_source:
      - phi_than_phuc_than_definitions
      - interaction_rules
      - favorable_unfavorable_conditions
    normalized_or_inferred_structure:
      - schema_metadata_cho_agent
      - yaml_hoa_de_parse
  ```

- [ ] **Step 3: Insert `## Retrieval Notes`**:
  ```yaml
  retrieval_notes:
    verified_from:
      - general_iching_foundation
    recommended_chunk_units:
      - terms
      - interaction_rules
      - favorable_conditions
      - unfavorable_conditions
    retrieval_aliases:
      - phi thần
      - phục thần
      - thần ẩn
      - thần phục
      - phi phục
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md
      - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md
      - src/iching/knowledge/luc-hao/reference/03-bat-quai.md
    caution:
      - phuc_than_chi_xuat_hien_khi_dung_than_bi_phuc_tang_trong_cung
      - phai_xac_dinh_cung_que_truoc_qua_03_bat_quai
  ```

- [ ] **Step 4: Insert `## Source Boundary`**:
  ```yaml
  source_boundary:
    owns:
      - phi_than_phuc_than_definitions
      - interaction_rules_phi_phuc
      - favorable_unfavorable_conditions
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md: dung_than_context
      - src/iching/knowledge/luc-hao/reference/03-bat-quai.md: cung_system_for_phuc_tang
      - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md: vuong_suy_of_phuc_than
  ```

- [ ] **Step 5: Verify structure and commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/08-phi-phuc.md
  git commit -m "feat(rag): add Retrieval Notes + Source Boundary to 08-phi-phuc"
  ```

---

### Task 10: Migrate `09-tien-thoai.md`

**File:** `src/iching/knowledge/luc-hao/reference/09-tien-thoai.md`

- [ ] **Step 1: Read the full file**

- [ ] **Step 2: Add `source_coverage` to Metadata YAML**:
  ```yaml
  source_coverage:
    primary_source: general_iching_foundation
    direct_from_source:
      - tien_than_thoai_than_definitions
      - transformation_pairs
      - interpretation_rules
      - exceptions
      - timing_rules
    normalized_or_inferred_structure:
      - schema_metadata_cho_agent
      - yaml_hoa_de_parse
  ```

- [ ] **Step 3: Insert `## Retrieval Notes`**:
  ```yaml
  retrieval_notes:
    verified_from:
      - general_iching_foundation
    recommended_chunk_units:
      - transformation_pairs
      - interpretation
      - exceptions
      - timing_rules
    retrieval_aliases:
      - tiến thần
      - thoái thần
      - hào biến tiến
      - hào biến thoái
      - advancing retreating
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md
      - src/iching/knowledge/luc-hao/reference/02-dia-chi.md
      - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md
      - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md
    caution:
      - tien_thoai_chi_ap_dung_cho_hao_dong_khong_ap_dung_cho_hao_tinh
      - can_ket_hop_vuong_suy_de_danh_gia_luc_cua_tien_thoai
  ```

- [ ] **Step 4: Insert `## Source Boundary`**:
  ```yaml
  source_boundary:
    owns:
      - tien_than_thoai_than_pair_map
      - interpretation_rules_for_advance_retreat
      - timing_impact_rules
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md: vuong_suy_assessment
      - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md: dong_tinh_context
  ```

- [ ] **Step 5: Verify structure and commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/09-tien-thoai.md
  git commit -m "feat(rag): add Retrieval Notes + Source Boundary to 09-tien-thoai"
  ```

---

### Task 11: Migrate `10-nguyen-than.md`, `11-ky-than.md`, `12-cuu-than.md`

These three files form a triad (beneficial / harmful / enemy spirits) and share a similar structure. Process them together.

**Files:**
- `src/iching/knowledge/luc-hao/reference/10-nguyen-than.md`
- `src/iching/knowledge/luc-hao/reference/11-ky-than.md`
- `src/iching/knowledge/luc-hao/reference/12-cuu-than.md`

- [ ] **Step 1: Read all three files** to confirm their sections

- [ ] **Step 2: Add `source_coverage` to `10-nguyen-than.md` Metadata**:
  ```yaml
  source_coverage:
    primary_source: general_iching_foundation
    direct_from_source:
      - nguyen_than_definition
      - active_inactive_conditions
    normalized_or_inferred_structure:
      - schema_metadata_cho_agent
  ```

- [ ] **Step 3: Insert `## Retrieval Notes` into `10-nguyen-than.md`**:
  ```yaml
  retrieval_notes:
    verified_from:
      - general_iching_foundation
    recommended_chunk_units:
      - definition
      - active_conditions
      - inactive_conditions
    retrieval_aliases:
      - nguyên thần
      - thần sinh dụng thần
      - nguyên thần vượng
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md
      - src/iching/knowledge/luc-hao/reference/11-ky-than.md
      - src/iching/knowledge/luc-hao/reference/12-cuu-than.md
      - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md
    caution:
      - nguyen_than_huu_ich_khi_duoc_sinh_phu_va_vuong_tuong_neu_suy_hoac_bi_khac_se_phan_tac_dung
  ```

- [ ] **Step 4: Insert `## Source Boundary` into `10-nguyen-than.md`**:
  ```yaml
  source_boundary:
    owns:
      - nguyen_than_definition
      - active_inactive_conditions
      - neutralization_rules
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md: dung_than_selection_context
      - src/iching/knowledge/luc-hao/reference/11-ky-than.md: ky_than_opposition
      - src/iching/knowledge/luc-hao/reference/12-cuu-than.md: cuu_than_opposition
  ```

- [ ] **Step 5: Add `source_coverage` to `11-ky-than.md` Metadata**:
  ```yaml
  source_coverage:
    primary_source: general_iching_foundation
    direct_from_source:
      - ky_than_definition
      - harmful_conditions
      - neutralized_conditions
    normalized_or_inferred_structure:
      - schema_metadata_cho_agent
  ```

- [ ] **Step 6: Insert `## Retrieval Notes` into `11-ky-than.md`**:
  ```yaml
  retrieval_notes:
    verified_from:
      - general_iching_foundation
    recommended_chunk_units:
      - definition
      - harmful_conditions
      - neutralized_conditions
    retrieval_aliases:
      - kị thần
      - thần khắc dụng thần
      - kị thần vượng
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md
      - src/iching/knowledge/luc-hao/reference/10-nguyen-than.md
      - src/iching/knowledge/luc-hao/reference/12-cuu-than.md
      - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md
    caution:
      - ky_than_cang_vuong_cang_gay_hai_can_xet_khi_nao_ky_than_bi_hoa_giai_moi_ket_luan
  ```

- [ ] **Step 7: Insert `## Source Boundary` into `11-ky-than.md`**:
  ```yaml
  source_boundary:
    owns:
      - ky_than_definition
      - harmful_conditions
      - neutralization_conditions
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md: dung_than_selection_context
      - src/iching/knowledge/luc-hao/reference/10-nguyen-than.md: nguyen_than_opposition
      - src/iching/knowledge/luc-hao/reference/12-cuu-than.md: cuu_than_distinction
  ```

- [ ] **Step 8: Add `source_coverage` to `12-cuu-than.md` Metadata**:
  ```yaml
  source_coverage:
    primary_source: general_iching_foundation
    direct_from_source:
      - cuu_than_definition
      - dual_impact_rules
      - risk_patterns
    normalized_or_inferred_structure:
      - schema_metadata_cho_agent
  ```

- [ ] **Step 9: Insert `## Retrieval Notes` into `12-cuu-than.md`**:
  ```yaml
  retrieval_notes:
    verified_from:
      - general_iching_foundation
    recommended_chunk_units:
      - definition
      - dual_impact
      - risk_patterns
    retrieval_aliases:
      - cừu thần
      - thần đối nghịch dụng thần
      - cừu thần phát động
    should_link_with:
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md
      - src/iching/knowledge/luc-hao/reference/10-nguyen-than.md
      - src/iching/knowledge/luc-hao/reference/11-ky-than.md
    caution:
      - cuu_than_co_dual_impact_vua_co_the_gia_tang_nguyen_than_vua_co_the_tan_cong_dung_than
  ```

- [ ] **Step 10: Insert `## Source Boundary` into `12-cuu-than.md`**:
  ```yaml
  source_boundary:
    owns:
      - cuu_than_definition
      - dual_impact_rules
      - risk_patterns
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/07-dung-than.md: dung_than_context
      - src/iching/knowledge/luc-hao/reference/10-nguyen-than.md: nguyen_than_triad
      - src/iching/knowledge/luc-hao/reference/11-ky-than.md: ky_than_triad
  ```

- [ ] **Step 11: Verify all three files have correct structure, then commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/10-nguyen-than.md \
          src/iching/knowledge/luc-hao/reference/11-ky-than.md \
          src/iching/knowledge/luc-hao/reference/12-cuu-than.md
  git commit -m "feat(rag): add Retrieval Notes + Source Boundary to 10-12 (nguyen/ky/cuu than triad)"
  ```

---

## Batch A Extension — Add `Source Boundary` to Files 13, 15, 16

These three new-format files have `## Retrieval Notes` but are missing `## Source Boundary`. Insert the section after the `## Retrieval Notes` closing block, before `## Schema` (canonical order).

### Task 12: Add `## Source Boundary` to `13-suy-vuong-cua-hao.md`

**File:** `src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md`

- [ ] **Step 1: Read the file** — confirm `## Retrieval Notes` ends at line ~71 and `## Schema` starts immediately after

- [ ] **Step 2: Insert `## Source Boundary`** between `## Retrieval Notes` closing ` ``` ` and `## Schema`:

  ```markdown
  ## Source Boundary

  - file này giữ ownership cho `suy vượng của hào` theo nguyệt kiến — nguyệt phá, thực phá, hợp phá ở mức cơ sở.
  - tác động của nhật thần lên suy vượng (ám động, nhật phá) thuộc ownership của `14-nhat-than.md`.
  - không vong và xuất không tương tác với vượng tướng nhưng ownership thuộc `15-khong-vong.md`.

  ```yaml
  # TYPE: provenance | boundary
  # SECTION: source_boundary
  source_boundary:
    owns:
      - suy_vuong_rules_by_nguyet_kien
      - nguyet_pha_rules
      - thuc_pha_hop_pha_rules
      - timing_rules_nguyet_pha
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/14-nhat-than.md: nhat_than_impact_on_suy_vuong
      - src/iching/knowledge/luc-hao/reference/15-khong-vong.md: khong_vong_interaction_with_vuong_suy
  ```​
  ```

- [ ] **Step 3: Verify order** — file now reads: Metadata → Retrieval Notes → Source Boundary → Schema

- [ ] **Step 4: Commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md
  git commit -m "feat(rag): add Source Boundary to 13-suy-vuong-cua-hao"
  ```

---

### Task 13: Add `## Source Boundary` to `15-khong-vong.md`

**File:** `src/iching/knowledge/luc-hao/reference/15-khong-vong.md`

- [ ] **Step 1: Read the file** — confirm insertion point after `## Retrieval Notes` closing ` ``` `, before `## Schema`

- [ ] **Step 2: Insert `## Source Boundary`**:

  ```markdown
  ## Source Boundary

  - file này giữ ownership cho `không vong`, lục giáp tuần không, và các quy tắc xuất không / thực không / xung không.
  - khi không vong gặp nhật xung (xung thực), ownership của quy tắc xung thực thuộc `14-nhat-than.md`.
  - tương tác giữa không vong và trường sinh thuộc ngữ cảnh của `16-thap-nhi-trang-thai-sinh-diet.md`.

  ```yaml
  # TYPE: provenance | boundary
  # SECTION: source_boundary
  source_boundary:
    owns:
      - khong_vong_definition
      - luc_giap_void_cycle_tables
      - utility_rules_huu_dung_vo_dung
      - medical_context_rules
      - xuat_khong_thuc_khong_xung_khong
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/14-nhat-than.md: xung_thuc_khi_hao_tuan_khong
      - src/iching/knowledge/luc-hao/reference/16-thap-nhi-trang-thai-sinh-diet.md: truong_sinh_interaction
  ```​
  ```

- [ ] **Step 3: Verify order and commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/15-khong-vong.md
  git commit -m "feat(rag): add Source Boundary to 15-khong-vong"
  ```

---

### Task 14: Add `## Source Boundary` to `16-thap-nhi-trang-thai-sinh-diet.md`

**File:** `src/iching/knowledge/luc-hao/reference/16-thap-nhi-trang-thai-sinh-diet.md`

- [ ] **Step 1: Read the file** — confirm insertion point after `## Retrieval Notes`, before `## Schema`

- [ ] **Step 2: Insert `## Source Boundary`**:

  ```markdown
  ## Source Boundary

  - file này giữ ownership cho 12 trạng thái sinh diệt của ngũ hành, ma trận stage × ngũ hành, và ý nghĩa tượng / cat hung của từng trạng thái.
  - vượng tướng hưu tù tử theo nguyệt kiến (không liên quan trực tiếp đến 12 trạng thái) thuộc `13-suy-vuong-cua-hao.md`.
  - ứng dụng trường sinh để định ứng kỳ thuộc `25-ung-ky.md`.

  ```yaml
  # TYPE: provenance | boundary
  # SECTION: source_boundary
  source_boundary:
    owns:
      - thap_nhi_trang_thai_definitions
      - stage_matrix_ngu_hanh
      - cat_hung_weight_per_stage
      - high_priority_states_notes
      - special_cases
    delegates_to:
      - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md: general_vuong_suy_context
      - src/iching/knowledge/luc-hao/reference/15-khong-vong.md: khong_vong_at_tuyet_stage
      - src/iching/knowledge/luc-hao/reference/25-ung-ky.md: truong_sinh_timing_rules
  ```​
  ```

- [ ] **Step 3: Verify order and commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/16-thap-nhi-trang-thai-sinh-diet.md
  git commit -m "feat(rag): add Source Boundary to 16-thap-nhi-trang-thai-sinh-diet"
  ```

---

## Batch B — Normalize Hooks Across All 26 Files

### Task 15: Audit and normalize `should_link_with` in files 13–25

> **Section ordering note:** Several new-format files (18–25) place `## Source Boundary` after `## Schema`. This plan accepts that ordering for existing files to avoid disruptive content reordering. For the three files added in Batch A Extension (13, 15, 16), Source Boundary is inserted before Schema (canonical order). The final verification in Task 18 checks for presence only, not ordering.

The new-format files (13–25) already have `Retrieval Notes` but some may still have prose or caution text mixed into `should_link_with`. Apply the hook contract:
- `should_link_with`: list of file paths only — no caution prose
- All prose must be in `caution` field instead

- [ ] **Step 1: Read each file 13–25** and check `should_link_with` for any non-path entries

Files to check (13, 15, 16 are clean after Batch A Extension; 14, 17, 24, 25 already correct):
- `18-luc-hop.md`
- `19-tam-hop-cuc.md`
- `20-luc-xung.md`
- `21-tam-hinh.md`
- `22-phan-ngam-phuc-ngam.md`
- `23-du-hon-quy-hon.md`

- [ ] **Step 2: For each file with hook violations**, move prose from `should_link_with` to `caution` field using the `Edit` tool

- [ ] **Step 3: Verify no non-path items remain in any `should_link_with` list**

  Grep (stops capture at YAML key boundary to avoid caution false positives):
  ```bash
  grep -A 8 "should_link_with:" src/iching/knowledge/luc-hao/reference/*.md | grep "    - " | grep -v "\.md"
  ```
  Expected output: empty

- [ ] **Step 4: Commit all changes**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/
  git commit -m "feat(rag): normalize should_link_with to path-only across files 13-25"
  ```

### Task 16: Audit and normalize `delegates_to` in files 00–25

Ensure all `delegates_to` entries follow the format `file_path: subdomain_key` (not free-form prose).

- [ ] **Step 1: Grep for `delegates_to` entries** across all files:
  ```bash
  grep -A 10 "delegates_to:" src/iching/knowledge/luc-hao/reference/*.md
  ```

- [ ] **Step 2: Fix any entries** that use prose values instead of `snake_case_subdomain_key`

- [ ] **Step 3: Verify inbound integrity** — hub files should appear in `delegates_to` or `should_link_with` of dependent files. Spot-check:
  - Do files 08–12 point to `07-dung-than.md`? ✓ (added in Batch A)
  - Do files 18–21 appear in `delegates_to` of `02-dia-chi.md`? ✓ (added in Batch A)
  - Do files 13, 15, 16 point to `14-nhat-than.md`? ✓ (added in Batch A Extension)

- [ ] **Step 4: Commit if any changes made**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/
  git commit -m "feat(rag): normalize delegates_to format across all reference files"
  ```

---

## Batch C — Glossary Policy and Naming Normalization

### Task 17: Establish and apply Glossary policy

Current state: old-format files (00, 07) have `## Glossary`; new-format files 13–25 do NOT have `## Glossary`. The canonical template says: "Glossary or an explicit system-wide decision to omit glossary everywhere".

Decision to apply: **Keep Glossary only in foundational files (00–06) that define core terminology used system-wide. Files 07–25 omit Glossary** because their domain terms are defined in the foundational files or are self-evident from YAML field names.

- [ ] **Step 1: Scan for Glossary sections** across all 26 files:
  ```bash
  grep -l "## Glossary" src/iching/knowledge/luc-hao/reference/*.md
  ```

- [ ] **Step 2: For any file in 07–25 that has a `## Glossary` section**, determine if the terms are already covered by foundational files (00–06). If yes, remove the redundant Glossary section.

- [ ] **Step 3: For foundational files 00–06 missing Glossary**, add concise Glossary if the file has file-specific terms not defined elsewhere.

- [ ] **Step 4: Verify `parsing_hint.primary_sections`** in Metadata of each file reflects actual sections present (add `glossary` to the list if section exists, remove if it doesn't).

- [ ] **Step 5: Commit**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/
  git commit -m "feat(rag): normalize Glossary policy across all 26 reference files"
  ```

### Task 18: Final structural verification across all 26 files

- [ ] **Step 1: Verify every file has `## Retrieval Notes`**:
  ```bash
  for f in src/iching/knowledge/luc-hao/reference/*.md; do grep -l "Retrieval Notes" "$f" || echo "MISSING: $f"; done
  ```
  Expected: all 26 files found

- [ ] **Step 2: Verify every file has `## Source Boundary`**:
  ```bash
  for f in src/iching/knowledge/luc-hao/reference/*.md; do grep -l "Source Boundary" "$f" || echo "MISSING: $f"; done
  ```
  Expected: all 26 files found

- [ ] **Step 3: Verify every file has `source_coverage` in metadata**:
  ```bash
  grep -L "source_coverage" src/iching/knowledge/luc-hao/reference/*.md
  ```
  Expected: no output (empty = all files have it)

- [ ] **Step 4: Verify all `should_link_with` entries are path-only** (tight window, no false positives from `caution`):
  ```bash
  grep -A 8 "should_link_with:" src/iching/knowledge/luc-hao/reference/*.md | grep "    - " | grep -v "\.md"
  ```
  Expected: empty output

- [ ] **Step 5: Commit final state**
  ```bash
  git add src/iching/knowledge/luc-hao/reference/
  git commit -m "feat(rag): complete luc-hao reference convergence - all 26 files canonical"
  ```

---

## Deliverables Checklist

- [ ] All 26 files: `## Retrieval Notes` present
- [ ] All 26 files: `## Source Boundary` present
- [ ] All 26 files: `source_coverage` in Metadata
- [ ] All `should_link_with` entries: path-only, no prose
- [ ] All `delegates_to` entries: `file_path: snake_case_subdomain`
- [ ] Hub files (`07`, `14`, `17`) receive inbound references from dependent files
- [ ] Glossary policy applied consistently
- [ ] All 26 files pass the structural verification grep checks in Task 18
