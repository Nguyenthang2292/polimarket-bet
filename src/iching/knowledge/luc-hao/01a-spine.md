# Hào Strength Ranking — Spine (pipeline, schema, output): dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: hao_strength_spine_v1
version: "1.0.0"
content_hash: "" # sha256sum 01a-spine.md | cut -c1-16
language: vi
domain: iching
topic: hao_strength_ranking
status: active
last_updated: 2026-03-23
source_type: design_spec
source_coverage:
  primary_source: "docs/superpowers/specs/2026-03-23-hao-strength-ranking-design.md"
  implementation: "src/iching/core/hao_strength.py"
  direct_from_source: true
  normalized_or_inferred_structure: false
parsing_hint:
  primary_sections:
    - schema
    - computation_order
    - base_score_table
    - gate_conditions
    - output_structure
    - edge_cases
    - timing_signals
    - api_reference
    - principles
  preferred_lookup_keys:
    - status
    - condition
    - delta
    - flag
```

## Retrieval Notes

```yaml
# TYPE: metadata | retrieval_config
# SECTION: retrieval_notes
verified_from: "docs/superpowers/specs/2026-03-23-hao-strength-ranking-design.md"
recommended_chunk_units:
  - computation_order
  - base_score_table
  - gate_conditions
  - output_structure
  - edge_cases
  - timing_signals
retrieval_aliases:
  - hao strength
  - strength score
  - luc luong hao
  - diem so hao
  - rank hao
  - tinh diem hao
  - pipeline tinh hao
  - computation order
caution: >
  File này là entry point chính cho hệ thống tính điểm strength.
  Không tự tính toán — dùng hàm rank_hao_strength() từ src/iching/core/hao_strength.py.
  Đọc cùng 07-dung-than.md để xác định dụng thần trước khi gọi API.
  Chi tiết modifiers: xem 01b-l2-modifiers.md và 01c-l3-modifiers.md.
should_link_with:
  - 01b-l2-modifiers.md
  - 01c-l3-modifiers.md
  - 07-dung-than.md
  - 13-suy-vuong-cua-hao.md
  - 14-nhat-than.md
  - 15-khong-vong.md
  - 25-ung-ky.md
```

## Source Boundary

File này sở hữu pipeline computation, schema input/output, và nguyên tắc tổng thể.
Chi tiết từng modifier layer: xem `01b-l2-modifiers.md` (L2) và `01c-l3-modifiers.md` (L3).

```yaml
# TYPE: metadata | source_boundary
# SECTION: source_boundary
owns:
  - hao_strength_computation_pipeline
  - base_score_nguyet_kien
  - gate_inert_conditions
  - output_schema_hao_strength_result
  - timing_signals_definition
  - api_reference
  - principles
delegates_to:
  01b-l2-modifiers.md: l2_absolute_modifiers_detail
  01c-l3-modifiers.md: l3_relative_modifiers_detail
  07-dung-than.md: dung_than_selection
  13-suy-vuong-cua-hao.md: nguyet_kien_vuong_suy_rules
  14-nhat-than.md: nhat_than_modifier_details
  15-khong-vong.md: khong_vong_rules
  16-thap-nhi-trang-thai-sinh-diet.md: sinh_diet_stage_table
  17-sinh-khac-hao-dong-tinh.md: dong_tinh_bien_hao_rules
  09-tien-thoai.md: tien_thoai_than_pairs
  10-nguyen-than.md: nguyen_than_active_conditions
  11-ky-than.md: ky_than_harmful_conditions
  12-cuu-than.md: cuu_than_dual_impact
  08-phi-phuc.md: phi_phuc_interaction_rules
  18-luc-hop.md: luc_hop_modifiers
  19-tam-hop-cuc.md: tam_hop_cuc_modifiers
  20-luc-xung.md: luc_xung_modifiers
  21-tam-hinh.md: tam_hinh_modifiers
  22-phan-ngam-phuc-ngam.md: phan_ngam_phuc_ngam_signals
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema

input_request_fields:
  - haos             # list[HaoStrengthInput] — 6 hào
  - month_chi        # str — nguyệt lệnh chi
  - day_chi          # str — nhật thần chi
  - tuan_khong_chis  # list[str] — 2 chi tuần không
  - dung_than_hao_id # Optional[str] — hào dụng thần (cần cho L3)
  - dung_than_is_hidden # bool — dụng thần là phục thần
  - xuat_khong_chis  # list[str] — chi sắp xuất không

input_hao_fields:
  - hao_id           # str — "hao_1".."hao_6"
  - chi              # str — nạp chi
  - is_dong          # bool — phát động
  - bien_hao_chi     # Optional[str] — chi biến hào
  - phuc_than_chi    # Optional[str] — chi phục thần ẩn dưới hào

output_result_fields:
  - hao_id
  - inert            # bool — vô hiệu
  - inert_reasons    # Optional[list[str]]
  - nguyet_trang_thai # Optional[str]
  - base             # Optional[int] — [0..10]
  - l2_delta         # Optional[int]
  - l3_delta         # Optional[int]
  - final_score      # Optional[int] — [0..15] | None
  - modifier_flags   # list[str]
  - timing_signals   # list[str]
```

## Computation Order

Bắt buộc tuần tự — không được song song hóa:

| step | action | note |
| --- | --- | --- |
| 1 | Tính base_score cho TẤT CẢ hào | nguyệt kiến |
| 2 | Gate check từng hào → đánh dấu inert | tất cả điều kiện đồng thời |
| 3 | Tính l2_delta từng hào độc lập | nhật thần, 12 stages, không vong, động/tĩnh |
| 4 | l2_score = clamp(base + l2_delta, 0, 15) | hoàn chỉnh trước step 5 |
| 5 | L3: dùng l2_score ổn định → tính l3_delta | nguồn phải có l2_score ≥ 2 |
| 6 | final_score = clamp(l2_score + l3_delta, 0, 15) | |
| 7 | Tổng hợp modifier_flags + timing_signals | |

```yaml
# TYPE: data | computation_order
# SECTION: computation_order
computation_order:
  - step: 1
    action: calc_base_score_all_haos
    note: nguyet_kien_priority
  - step: 2
    action: gate_check_mark_inert
    note: all_conditions_must_hold_simultaneously
  - step: 3
    action: calc_l2_delta_per_hao_independent
    note: no_inter_hao_dependency
    detail_ref: 01b-l2-modifiers.md
  - step: 4
    action: l2_score_equals_clamp_base_plus_l2_delta
    note: must_complete_before_step_5
  - step: 5
    action: l3_delta_using_stabilized_l2_scores
    note: source_l2_score_gte_2_required
    detail_ref: 01c-l3-modifiers.md
  - step: 6
    action: final_score_equals_clamp_l2_score_plus_l3_delta
    note: range_0_to_15
  - step: 7
    action: aggregate_modifier_flags_and_timing_signals
    note: timing_signals_subset_of_modifier_flags
```

## Base Score Table

Nguyệt kiến là trọng số cao nhất — đọc nguyệt trước là nguyên tắc cứng.

| nguyet_trang_thai | base_score | condition | ghi chú |
| --- | --- | --- | --- |
| lam_nguyet | 10 | hao_chi == month_chi | cực vượng |
| vuong | 8 | SINH[month_nh] == hao_nh | tháng sinh hào |
| tuong | 6 | month_nh == hao_nh, chi khác | cùng hành khác chi |
| nguyet_hop | 5 | LUC_HOP[month_chi] == hao_chi | tăng lực nhưng bị "trói" |
| huu | 3 | catch-all | không quan hệ đặc biệt |
| tu | 1 | KHAC[month_nh] == hao_nh | tháng khắc hào |
| nguyet_pha | 0 | LUC_XUNG[month_chi] == hao_chi | mất nền, modifier vẫn có thể cứu |

```yaml
# TYPE: data | base_score_table
# SECTION: base_score_table
base_score_table:
  - status: lam_nguyet
    base: 10
    condition: hao_chi_equals_month_chi
  - status: vuong
    base: 8
    condition: SINH_month_nh_equals_hao_nh
  - status: tuong
    base: 6
    condition: month_nh_equals_hao_nh_and_chi_differs
  - status: nguyet_hop
    base: 5
    condition: LUC_HOP_month_chi_equals_hao_chi
  - status: huu
    base: 3
    condition: catch_all_no_special_relation
  - status: tu
    base: 1
    condition: KHAC_month_nh_equals_hao_nh
  - status: nguyet_pha
    base: 0
    condition: LUC_XUNG_month_chi_equals_hao_chi
    note: base_0_not_inert_modifier_can_rescue
```

## Gate Conditions

Inert khi **TẤT CẢ** đồng thời đúng. Thiếu 1 điều kiện → không inert.

| condition_id | condition | check |
| --- | --- | --- |
| huu_tu | nguyệt khắc hoặc hành suy | nguyet_trang_thai in (huu, tu) |
| bat_dong | không phát động, không ám động | is_dong == False |
| tuan_khong | đang trong tuần không | chi in tuan_khong_chis |
| no_external_support | không nhật sinh, không hào động sinh | SINH[day_nh] != hao_nh AND không có dong_hao sinh |

```yaml
# TYPE: data | gate_conditions
# SECTION: gate_conditions
gate_conditions:
  all_must_hold: true
  conditions:
    - id: huu_tu
      check: nguyet_trang_thai_in_huu_or_tu
    - id: bat_dong
      check: is_dong_equals_false
    - id: tuan_khong
      check: chi_in_tuan_khong_chis
    - id: no_external_support
      check: no_nhat_sinh_and_no_dong_hao_sinh
inert_output:
  inert: true
  score: null
  reason: [huu_tu, tuan_khong, bat_dong, no_external_support]
```

## Output Structure

```yaml
# TYPE: schema | output
# SECTION: output_structure
output_example:
  hao_id: hao_3
  inert: false
  inert_reasons: null
  nguyet_trang_thai: vuong
  base: 8
  l2_delta: 3
  l3_delta: -3
  final_score: 8
  modifier_flags: [dong, tien_than, ky_than_active]
  timing_signals: [tien_than]

score_semantics:
  range: "[0, 15]"
  null: inert_hao_khong_co_luc
  0: nguyet_pha_alive_co_the_cuu
  15: cuc_vuong

inert_semantics:
  inert_true: hao_chet_khong_tac_dong
  inert_false_score_0: hao_yeu_nhung_con_song
```

## Edge Cases

| case | xử lý |
| --- | --- |
| Nguyệt phá (base=0) + hào động | Không inert. Tiếp tục tính — động đẩy score từ nền 0 |
| Tuần không + vượng + tam hợp cục | Không inert. -1 + 3 = +2 net |
| Nguyên thần bị hợp trú | Flag nguyen_than_bi_hop, delta=0 — chờ xung khai |
| Kị thần hưu tù tĩnh | delta=-1 (không phải -3) — áp lực nhẹ |
| Phục thần (dung_than_is_hidden) | Chạy phi/phục rules thay thế tam giác lực |
| hoi_dau_khac lên Dụng thần | -3 từ biến hào + kị thần nếu có — chỉ cap ở final |
| Ám động Nguyên thần | Flag am_dong + delta +3 ở L2, L3 tính sinh Dụng bình thường |
| Quẻ tĩnh (không hào động) | Bỏ mọi dong modifier. L3 so sánh vượng/suy thuần túy |

```yaml
# TYPE: data | edge_cases
# SECTION: edge_cases
edge_cases:
  - case: nguyet_pha_plus_hao_dong
    handling: not_inert_continue_compute_from_base_0
  - case: tuan_khong_plus_vuong_plus_tam_hop_cuc
    handling: not_inert_net_delta_positive
  - case: nguyen_than_bi_hop_tru
    handling: flag_nguyen_than_bi_hop_delta_0_wait_xung_khai
  - case: ky_than_huu_tu_tinh
    handling: delta_minus1_not_minus3
  - case: phuc_than_dung_than_hidden
    handling: use_phi_phuc_rules_skip_tam_giac_luc
  - case: que_tinh_no_dong_hao
    handling: drop_dong_modifiers_use_vuong_suy_comparison
```

## Timing Signals

Subset của modifier_flags dùng riêng cho agent ứng kỳ.

```yaml
# TYPE: data | timing_signals
# SECTION: timing_signals
timing_signal_sources:
  - tien_than        # xu hướng tiến → ứng khi vượng
  - thoai_than       # xu hướng lui → ứng khi hưu tù
  - xuat_khong_pending  # chờ ra khỏi tuần
  - xung_thuc        # thực không → mốc ứng
  - nguyet_pha       # chờ thực phá hoặc hợp phá
  - hop_tru          # chờ xung khai
  - am_dong          # ngầm hoạt động, ứng khi đủ điều kiện
  - nhat_pha         # mốc ứng gần
  - phan_ngam        # ứng kỳ vòng vèo, lặp lại
```

## API Reference

```yaml
# TYPE: reference | api
# SECTION: api_reference
module: src.iching.core.hao_strength
public_function: rank_hao_strength
signature: "rank_hao_strength(request: HexagramStrengthRequest) -> list[HaoStrengthResult]"
input_class: HexagramStrengthRequest
hao_input_class: HaoStrengthInput
output_class: HaoStrengthResult
usage_note: >
  Gọi sau khi đã xác định dụng thần từ 07-dung-than.md.
  Cung cấp dung_than_hao_id để L3 tam giác lực hoạt động đầy đủ.
  Nếu dụng thần là phục thần, set dung_than_is_hidden=True và
  điền phuc_than_chi vào hào phi thần tương ứng.
  Chi tiết L2 modifiers: 01b-l2-modifiers.md
  Chi tiết L3 modifiers: 01c-l3-modifiers.md
```

## Principles

- Nguyệt kiến có trọng số cao nhất — đọc nguyệt trước là nguyên tắc cứng.
- Hào vị (vị trí 1-6) và Lục thần không tham gia score — chỉ là lớp tượng.
- Hào inert ≠ hào điểm 0 — phân biệt "hào chết" và "hào yếu nhưng còn sống".
- L3 chỉ tác động khi source l2_score ≥ 2 — nguyên thần hưu tù không sinh được.
- Computation tuần tự 7 bước — L3 phụ thuộc l2_score đã hoàn chỉnh của tất cả hào.
- Không quyết định cát/hung — chỉ cung cấp score và flags; agent khác kết luận.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Nguyet kien co trong so cao nhat — doc nguyet truoc la nguyen tac cung."
  - id: p2
    rule: "Hao vi va Luc than khong tham gia score — chi la lop tuong."
  - id: p3
    rule: "Hao inert != hao diem 0 — phan biet 'hao chet' va 'hao yeu con song'."
  - id: p4
    rule: "L3 chi tac dong khi source l2_score >= 2 — nguyen than huu tu khong sinh duoc."
  - id: p5
    rule: "Computation tuan tu 7 buoc — L3 phu thuoc l2_score da hoan chinh cua tat ca hao."
  - id: p6
    rule: "Khong quyet dinh cat/hung — chi cung cap score va flags; agent khac ket luan."
```
