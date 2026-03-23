# Hào Strength Ranking — L3 Modifiers (tương đối): dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: hao_strength_l3_modifiers_v1
version: "1.0.0"
content_hash: "" # sha256sum 01c-l3-modifiers.md | cut -c1-16
language: vi
domain: iching
topic: hao_strength_l3_modifiers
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
    - l3_modifiers_tam_giac_luc
    - l3_modifiers_phi_phuc
    - l3_modifiers_hop_xung_hinh
  preferred_lookup_keys:
    - relation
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
  - l3_modifiers_tam_giac_luc
  - l3_modifiers_phi_phuc
  - l3_modifiers_hop_xung_hinh
retrieval_aliases:
  - l3 modifiers
  - tam giac luc
  - nguyen than l3
  - ky than l3
  - cuu than l3
  - phi phuc modifier
  - phi sinh phuc
  - phuc khac phi
  - luc hop modifier
  - luc xung modifier
  - tam hop cuc modifier
  - tam hinh modifier
  - phan ngam critical
caution: >
  File này chứa L3 modifiers (tương đối — phụ thuộc l2_score đã hoàn chỉnh của CÁC hào khác).
  Điều kiện bắt buộc: source l2_score >= 2 mới được tác động.
  L3 chạy ở step 5, SAU KHI step 4 đã clamp toàn bộ l2_score.
  Đọc pipeline tổng quát tại 01a-spine.md.
  Đọc L2 modifiers tại 01b-l2-modifiers.md.
should_link_with:
  - 01a-spine.md
  - 01b-l2-modifiers.md
  - 08-phi-phuc.md
  - 10-nguyen-than.md
  - 11-ky-than.md
  - 12-cuu-than.md
  - 18-luc-hop.md
  - 19-tam-hop-cuc.md
  - 20-luc-xung.md
  - 21-tam-hinh.md
  - 22-phan-ngam-phuc-ngam.md
```

## Source Boundary

File này sở hữu call signatures và delta values cho 3 nhóm L3 modifiers.
Chi tiết logic đầy đủ: xem các reference files tương ứng.

```yaml
# TYPE: metadata | source_boundary
# SECTION: source_boundary
owns:
  - l3_modifier_call_signatures
  - l3_delta_values
  - l3_flag_names
  - l3_activation_conditions
  - tam_hop_cuc_groups
  - tam_hinh_groups
delegates_to:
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

## L3 Modifiers — Tam Giác Lực

Ref đầy đủ: `10-nguyen-than.md`, `11-ky-than.md`, `12-cuu-than.md`

**Điều kiện chạy:** source l2_score ≥ 2. Không áp dụng khi `dung_than_is_hidden=True`.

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

Ref đầy đủ: `08-phi-phuc.md`

**Chỉ áp dụng khi** `dung_than_is_hidden = True`. Thay thế hoàn toàn Tam Giác Lực.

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
  note: thay_the_hoan_toan_tam_giac_luc_khi_dung_than_la_phuc_than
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

Ref đầy đủ: `18-luc-hop.md`, `19-tam-hop-cuc.md`, `20-luc-xung.md`, `21-tam-hinh.md`, `22-phan-ngam-phuc-ngam.md`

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
