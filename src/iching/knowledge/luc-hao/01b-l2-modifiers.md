# Hào Strength Ranking — L2 Modifiers (tuyệt đối): dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: hao_strength_l2_modifiers_v1
version: "1.0.0"
content_hash: "" # sha256sum 01b-l2-modifiers.md | cut -c1-16
language: vi
domain: iching
topic: hao_strength_l2_modifiers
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
    - l2_modifiers_nhat_than
    - l2_modifiers_12_stages
    - l2_modifiers_khong_vong
    - l2_modifiers_dong_tinh
  preferred_lookup_keys:
    - action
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
  - l2_modifiers_nhat_than
  - l2_modifiers_12_stages
  - l2_modifiers_khong_vong
  - l2_modifiers_dong_tinh
retrieval_aliases:
  - l2 modifiers
  - nhat than modifier
  - am dong
  - nhat pha
  - xung thuc
  - hop tru
  - xung khai
  - truong sinh
  - de vuong
  - khong vong modifier
  - dong tinh bien hao
  - hoi dau sinh
  - hoi dau khac
  - tien than
  - thoai than
  - phan ngam
  - phuc ngam
caution: >
  File này chứa L2 modifiers (tuyệt đối — áp dụng độc lập cho từng hào, không phụ thuộc hào khác).
  L2 chạy ở step 3, phải hoàn chỉnh trước khi tính L3.
  Đọc pipeline tổng quát tại 01a-spine.md.
  Đọc L3 modifiers tại 01c-l3-modifiers.md.
should_link_with:
  - 01a-spine.md
  - 01c-l3-modifiers.md
  - 14-nhat-than.md
  - 15-khong-vong.md
  - 16-thap-nhi-trang-thai-sinh-diet.md
  - 17-sinh-khac-hao-dong-tinh.md
  - 09-tien-thoai.md
  - 22-phan-ngam-phuc-ngam.md
```

## Source Boundary

File này sở hữu call signatures và delta values cho 4 nhóm L2 modifiers.
Chi tiết logic đầy đủ của từng nhóm: xem các reference files tương ứng.

```yaml
# TYPE: metadata | source_boundary
# SECTION: source_boundary
owns:
  - l2_modifier_call_signatures
  - l2_delta_values
  - l2_flag_names
  - am_dong_5_conditions
delegates_to:
  14-nhat-than.md: nhat_than_modifier_full_logic
  15-khong-vong.md: khong_vong_full_rules
  16-thap-nhi-trang-thai-sinh-diet.md: sinh_diet_stage_full_table
  17-sinh-khac-hao-dong-tinh.md: dong_tinh_bien_hao_full_rules
  09-tien-thoai.md: tien_thoai_than_pairs
  22-phan-ngam-phuc-ngam.md: phan_ngam_phuc_ngam_signals
```

## L2 Modifiers — Nhật Thần

Ref đầy đủ: `14-nhat-than.md`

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

Ref đầy đủ: `16-thap-nhi-trang-thai-sinh-diet.md`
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

Ref đầy đủ: `15-khong-vong.md`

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

Ref đầy đủ: `17-sinh-khac-hao-dong-tinh.md`, `09-tien-thoai.md`, `22-phan-ngam-phuc-ngam.md`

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
