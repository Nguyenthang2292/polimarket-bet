# Hào Strength Ranking: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: hao_strength_ranking_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 26-hao-strength-ranking.md | cut -c1-16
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
    - l2_modifiers
    - l3_modifiers
    - output_structure
    - edge_cases
    - timing_signals
  preferred_lookup_keys:
    - status
    - condition
    - delta
    - flag
```

## Retrieval Notes

```yaml
# TYPE: metadata | retrieval_config
verified_from: "docs/superpowers/specs/2026-03-23-hao-strength-ranking-design.md"
recommended_chunk_units:
  - computation_order
  - base_score_table
  - gate_conditions
  - l2_modifiers_nhat_than
  - l2_modifiers_12_stages
  - l2_modifiers_khong_vong
  - l2_modifiers_dong_tinh
  - l3_modifiers_tam_giac_luc
  - l3_modifiers_phi_phuc
  - l3_modifiers_hop_xung_hinh
  - output_structure
retrieval_aliases:
  - hao strength
  - strength score
  - luc luong hao
  - diem so hao
  - rank hao
  - tinh diem hao
caution: >
  File này là nguồn duy nhất cho hệ thống tính điểm strength của hào.
  Không tự tính toán — dùng hàm rank_hao_strength() từ src/iching/core/hao_strength.py.
  Đọc cùng 07-dung-than.md để xác định dụng thần trước khi gọi API.
should_link_with:
  - 07-dung-than.md
  - 13-suy-vuong-cua-hao.md
  - 14-nhat-than.md
  - 15-khong-vong.md
  - 16-thap-nhi-trang-thai-sinh-diet.md
  - 17-sinh-khac-hao-dong-tinh.md
  - 09-tien-thoai.md
  - 10-nguyen-than.md
  - 11-ky-than.md
  - 12-cuu-than.md
```

## Source Boundary

File này sở hữu hệ thống tính điểm strength (phân tầng) và output schema cho agent.

```yaml
# TYPE: metadata | source_boundary
owns:
  - hao_strength_computation_pipeline
  - base_score_nguyet_kien
  - gate_inert_conditions
  - l2_absolute_modifiers
  - l3_relative_modifiers
  - output_schema_hao_strength_result
  - timing_signals_definition
delegates_to:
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
  - step: 4
    action: l2_score_equals_clamp_base_plus_l2_delta
    note: must_complete_before_step_5
  - step: 5
    action: l3_delta_using_stabilized_l2_scores
    note: source_l2_score_gte_2_required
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

## L2 Modifiers — Nhật Thần

Ref: 14-nhat-than.md

| action | condition | delta | flag |
| --- | --- | --- | --- |
| nhat_sinh | SINH[day_nh] == hao_nh | +2 | — |
| nhat_ty_hoa | day_chi == hao_chi | +2 | — |
| nhat_khac_huu_tu | KHAC[day_nh] == hao_nh AND hưu/tù | -3 | — |
| am_dong | hào tĩnh + 1/5 đk + nhật xung | +3 | am_dong |
| nhat_pha | hào tĩnh hưu/tù + nguyệt khắc + nhật xung | -4 | nhat_pha |
| xung_thuc | tuần không + nhật xung | +2 | xung_thuc |
| hop_tru | đang xung + nhật hợp | -1 | hop_tru |
| xung_khai | đang hợp + nhật xung | +1 | xung_khai |

```yaml
# TYPE: data | l2_modifiers
# SECTION: l2_modifiers_nhat_than
l2_modifiers_nhat_than:
  - action: nhat_sinh
    condition: SINH_day_nh_equals_hao_nh
    delta: +2
    flag: null
  - action: nhat_ty_hoa
    condition: day_chi_equals_hao_chi
    delta: +2
    flag: null
  - action: nhat_khac_huu_tu
    condition: KHAC_day_nh_equals_hao_nh_AND_huu_tu
    delta: -3
    flag: null
  - action: am_dong
    condition: hao_tinh_AND_nhat_xung_AND_one_of_5_conditions
    delta: +3
    flag: am_dong
    am_dong_5_conditions:
      - hao_tinh_lam_nguyet
      - hao_tinh_vuong_hoac_tuong
      - hao_tinh_duoc_hao_dong_trong_que_sinh_tro
      - hao_tinh_cung_nguyet_tuong_hop
      - hao_tinh_truong_sinh_tai_nguyet
  - action: nhat_pha
    condition: hao_tinh_huu_tu_AND_nguyet_khac_AND_nhat_xung
    delta: -4
    flag: nhat_pha
    note: phan_biet_voi_am_dong_vi_hao_suy_bi_nguyet_khac_chong
  - action: xung_thuc
    condition: tuan_khong_AND_nhat_xung
    delta: +2
    flag: xung_thuc
  - action: hop_tru
    condition: dang_xung_AND_nhat_hop
    delta: -1
    flag: hop_tru
  - action: xung_khai
    condition: dang_hop_AND_nhat_xung
    delta: +1
    flag: xung_khai
```

## L2 Modifiers — 12 Trạng Thái Sinh Diệt

Ref: 16-thap-nhi-trang-thai-sinh-diet.md
Chỉ 4 trạng thái cat_hung_weight cao tham gia score.

| stage | condition | delta | flag |
| --- | --- | --- | --- |
| truong_sinh | tại nhật hoặc nguyệt | +2 | truong_sinh |
| de_vuong | tại nhật hoặc nguyệt | +2 | de_vuong |
| mo (nhập khố) | hưu/tù không phá | -3 | nhap_mo_hung |
| mo (nhập khố) | vượng/tướng | 0 | nhap_mo_neutral |
| tuyet | vô khí | -3 | tuyet_hung |
| tu_dia | phát động đơn độc (không có sinh trợ) | -3 | tu_dia |

```yaml
# TYPE: data | l2_modifiers
# SECTION: l2_modifiers_12_stages
l2_modifiers_12_stages:
  cat_hung_weight_cao:
    - stage: truong_sinh
      condition: at_nhat_or_nguyet
      delta: +2
      flag: truong_sinh
    - stage: de_vuong
      condition: at_nhat_or_nguyet
      delta: +2
      flag: de_vuong
    - stage: mo
      condition: huu_tu_not_nguyet_pha
      delta: -3
      flag: nhap_mo_hung
    - stage: mo
      condition: vuong_tuong
      delta: 0
      flag: nhap_mo_neutral
    - stage: tuyet
      condition: vo_khi
      delta: -3
      flag: tuyet_hung
    - stage: tu_dia
      condition: phat_dong_don_doc_no_support
      delta: -3
      flag: tu_dia
  cat_hung_weight_thap:
    note: cac_stage_con_lai_chi_ghi_flag_tuong_khong_tham_gia_score
```

## L2 Modifiers — Không Vong

Ref: 15-khong-vong.md

| condition | delta | flag |
| --- | --- | --- |
| tuần không + hưu/tù + bất động | → Gate (inert) | — |
| tuần không + vượng/tướng | -1 | tuan_khong_vuong |
| tuần không + phát động | 0 | tuan_khong_dong |
| xuất không | +1 | xuat_khong_pending |

```yaml
# TYPE: data | l2_modifiers
# SECTION: l2_modifiers_khong_vong
l2_modifiers_khong_vong:
  - condition: tuan_khong_AND_huu_tu_AND_bat_dong
    delta: gate_inert
    flag: null
  - condition: tuan_khong_AND_vuong_tuong
    delta: -1
    flag: tuan_khong_vuong
  - condition: tuan_khong_AND_phat_dong
    delta: 0
    flag: tuan_khong_dong
  - condition: xuat_khong
    delta: +1
    flag: xuat_khong_pending
```

## L2 Modifiers — Động / Tĩnh / Biến Hào

Ref: 17-sinh-khac-hao-dong-tinh.md, 09-tien-thoai.md, 22-phan-ngam-phuc-ngam.md

| trạng thái | delta | flag |
| --- | --- | --- |
| hao_dong | +2 | dong |
| hoi_dau_sinh (biến sinh hào động) | +2 | hoi_dau_sinh |
| hoi_dau_khac (biến khắc hào động) | -3 | hoi_dau_khac |
| tien_than (biến hào mạnh hơn) | +1 | tien_than |
| thoai_than (biến hào yếu hơn) | -2 | thoai_than |
| phan_ngam (biến hào xung gốc) | -2 | phan_ngam |
| phuc_ngam (biến hào = gốc) | -1 | phuc_ngam |

```yaml
# TYPE: data | l2_modifiers
# SECTION: l2_modifiers_dong_tinh
l2_modifiers_dong_tinh:
  - state: hao_dong
    delta: +2
    flag: dong
  - state: hoi_dau_sinh
    condition: SINH_bien_nh_equals_hao_nh
    delta: +2
    flag: hoi_dau_sinh
  - state: hoi_dau_khac
    condition: KHAC_bien_nh_equals_hao_nh
    delta: -3
    flag: hoi_dau_khac
  - state: tien_than
    condition: stage_strength_bien_gt_stage_strength_hao
    delta: +1
    flag: tien_than
  - state: thoai_than
    condition: stage_strength_bien_lt_stage_strength_hao
    delta: -2
    flag: thoai_than
  - state: phan_ngam
    condition: LUC_XUNG_bien_hao_chi_equals_hao_chi
    delta: -2
    flag: phan_ngam
  - state: phuc_ngam
    condition: bien_hao_chi_equals_hao_chi
    delta: -1
    flag: phuc_ngam
```

## L3 Modifiers — Tam Giác Lực

Ref: 10-nguyen-than.md, 11-ky-than.md, 12-cuu-than.md
Điều kiện chạy: source l2_score ≥ 2. Không áp dụng khi dung_than_is_hidden=True.

| quan hệ | điều kiện source | delta lên target | flag |
| --- | --- | --- | --- |
| nguyen_than sinh target | l2_score ≥ 2, không hop_tru | +2 | nguyen_than_active |
| nguyen_than sinh target | l2_score ≥ 2, bị hop_tru | +0 | nguyen_than_bi_hop |
| nguyen_than + hoi_dau_sinh | động + hồi đầu sinh | +3 | nguyen_than_hoi_dau_sinh |
| ky_than khắc target | l2_score ≥ 2, phát động | -3 | ky_than_active |
| ky_than khắc target | hưu/tù tĩnh | -1 | ky_than_huu_tu |
| cuu_than sinh ky_than | l2_score ≥ 2 | -1 | cuu_than_sinh_ky |
| cuu_than khắc nguyen_than | l2_score ≥ 2 | -1 | cuu_than_khac_nguyen |

```yaml
# TYPE: data | l3_modifiers
# SECTION: l3_modifiers_tam_giac_luc
l3_modifiers_tam_giac_luc:
  activation_condition: source_l2_score_gte_2
  applies_when: dung_than_is_hidden_equals_false
  modifiers:
    - relation: nguyen_than_sinh_target
      condition: not_hop_tru
      delta: +2
      flag: nguyen_than_active
    - relation: nguyen_than_sinh_target
      condition: hop_tru
      delta: 0
      flag: nguyen_than_bi_hop
    - relation: nguyen_than_hoi_dau_sinh
      condition: dong_AND_hoi_dau_sinh
      delta: +3
      flag: nguyen_than_hoi_dau_sinh
    - relation: ky_than_khac_target
      condition: phat_dong
      delta: -3
      flag: ky_than_active
    - relation: ky_than_khac_target
      condition: huu_tu_tinh
      delta: -1
      flag: ky_than_huu_tu
    - relation: cuu_than_sinh_ky_than
      condition: l2_score_gte_2
      delta: -1
      flag: cuu_than_sinh_ky
    - relation: cuu_than_khac_nguyen_than
      condition: l2_score_gte_2
      delta: -1
      flag: cuu_than_khac_nguyen
```

## L3 Modifiers — Phi Thần / Phục Thần

Ref: 08-phi-phuc.md
Chỉ áp dụng khi dung_than_is_hidden = True.

| quan hệ phi-phục | delta lên phục thần | flag |
| --- | --- | --- |
| phi sinh phục | -1 (tiết khí phục) | phi_sinh_phuc |
| phục khắc phi | +2 (phá thế che) | phuc_khac_phi |
| phục sinh phi | -2 (phục bị tiết) | phuc_sinh_phi |
| phi khắc phục | -3 | phi_khac_phuc |
| phi hưu/tù hoặc bị xung/phá | +1 (giảm áp chế) | phi_yeu_giam_ap |

```yaml
# TYPE: data | l3_modifiers
# SECTION: l3_modifiers_phi_phuc
l3_modifiers_phi_phuc:
  applies_when: dung_than_is_hidden_equals_true
  modifiers:
    - relation: phi_sinh_phuc
      delta: -1
      flag: phi_sinh_phuc
    - relation: phuc_khac_phi
      delta: +2
      flag: phuc_khac_phi
    - relation: phuc_sinh_phi
      delta: -2
      flag: phuc_sinh_phi
    - relation: phi_khac_phuc
      delta: -3
      flag: phi_khac_phuc
    - relation: phi_huu_tu_or_bi_xung_pha
      delta: +1
      flag: phi_yeu_giam_ap
```

## L3 Modifiers — Lục Hợp / Lục Xung / Tam Hợp Cục / Tam Hình

Ref: 18-luc-hop.md, 19-tam-hop-cuc.md, 20-luc-xung.md, 21-tam-hinh.md, 22-phan-ngam-phuc-ngam.md

| pattern | điều kiện | delta | flag |
| --- | --- | --- | --- |
| hao_hop_hao | cả hai hào active trong quẻ | +1 mỗi hào | hao_hop |
| dong_bi_hop | target là hào động bị hào khác hợp | -2 | dong_bi_hop |
| luc_xung_noi | hai hào trong quẻ xung nhau | +1 nếu là dụng thần / -1 nếu không | luc_xung_noi |
| tam_hop_cuc_thanh | đủ 3 chi tạo cục trong quẻ | +3 | tam_hop_cuc |
| tam_hinh | hào nằm trong thế hình | -1 | tam_hinh |
| phan_ngam_critical | biến hào xung Dụng thần | -2 thêm | phan_ngam_critical |

```yaml
# TYPE: data | l3_modifiers
# SECTION: l3_modifiers_hop_xung_hinh
l3_modifiers_hop_xung_hinh:
  - pattern: hao_hop_hao
    condition: ca_hai_hao_active_l2_gt_0
    delta: +1_per_hao
    flag: hao_hop
  - pattern: dong_bi_hop
    condition: target_dong_AND_other_hao_hop_target
    delta: -2
    flag: dong_bi_hop
  - pattern: luc_xung_noi
    condition: hai_hao_trong_que_xung_nhau
    delta: +1_neu_dung_than_else_minus1
    flag: luc_xung_noi
  - pattern: tam_hop_cuc_thanh
    condition: du_3_chi_tao_cuc_trong_que
    delta: +3
    flag: tam_hop_cuc
    cuc_groups:
      - {chis: [dan, ngo, tuat], ngu_hanh: hoa}
      - {chis: [hoi, mao, mui],  ngu_hanh: moc}
      - {chis: [Tị, dau, suu],   ngu_hanh: kim}
      - {chis: [than, ty, thin],  ngu_hanh: thuy}
  - pattern: tam_hinh
    condition: hao_chi_in_hinh_group_va_co_du_2_member
    delta: -1
    flag: tam_hinh
    hinh_groups:
      - {chis: [dan, Tị, than], type: tri_the_hinh}
      - {chis: [suu, tuat, mui], type: vo_an_hinh}
      - {chis: [ty, mao],       type: vo_le_hinh}
      - {chis: [thin, ngo, dau, hoi], type: tu_hinh}
  - pattern: phan_ngam_critical
    condition: bien_hao_xung_dung_than_chi
    delta: -2
    flag: phan_ngam_critical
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
