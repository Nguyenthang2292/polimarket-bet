# Kị Thần: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: ky_than_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 11-ky-than.md | cut -c1-16
language: vi
domain: iching
topic: ky_than
status: active
last_updated: 2026-03-17
source_type: summary
source_coverage:
  primary_source: "Kị Thần — Lục Hào truyền thống"
  direct_from_source: true
  normalized_or_inferred_structure: false
parsing_hint:
  primary_sections:
    - schema
    - definition
    - harmful_conditions
    - neutralized_conditions
    - principles
  preferred_lookup_keys:
    - condition
    - state
    - effect
```

## Retrieval Notes

```yaml
# TYPE: metadata | retrieval_config
verified_from: "Kị Thần — Lục Hào truyền thống"
recommended_chunk_units:
  - definition
  - harmful_conditions
  - neutralized_conditions
retrieval_aliases:
  - ky than
  - kị thần
  - adversary god obstacle god
should_link_with:
  - 07-dung-than.md
  - 10-nguyen-than.md
  - 12-cuu-than.md
  - 13-suy-vuong-cua-hao.md
caution: >
  Kị thần chỉ nguy hiểm khi đủ lực và phát động. Đọc cùng Nguyên thần
  và Cừu thần để đánh giá cân bằng lực lượng tổng thể.
```

## Source Boundary

File này sở hữu định nghĩa và toàn bộ điều kiện nguy hiểm/vô hiệu của Kị Thần.

```yaml
# TYPE: metadata | source_boundary
owns:
  - ky_than_definition
  - harmful_conditions_for_ky_than
  - neutralized_conditions_for_ky_than
delegates_to:
  07-dung-than.md: dung_than_selection
  10-nguyen-than.md: nguyen_than_definition
  12-cuu-than.md: cuu_than_definition
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - meaning
  - best_state_for_user
  - dangerous_state_for_user

condition_fields:
  - id
  - condition
  - state
  - effect
```

## Definition

| term | meaning | best_state_for_user | dangerous_state_for_user |
| --- | --- | --- | --- |
| ky_than | Hào khắc Dụng thần, là nguồn gây cản trở hoặc phá hoại mục tiêu. | huu_tu_khong_pha_dong_hoa_khong_hoa_pha_tuyet_thoai | vuong_tuong_duoc_nhat_nguyet_hao_dong_sinh_phu_va_phat_dong |

```yaml
# TYPE: data | definition
# SECTION: ky_than_definition
definition:
  term: ky_than
  meaning: "Hao khac Dung than, la nguon gay can tro hoac pha hoai muc tieu."
  best_state_for_user:
    - huu_tu
    - khong_pha
    - dong_hoa_khong
    - dong_hoa_pha
    - dong_hoa_tuyet
    - dong_hoa_thoai
  dangerous_state_for_user:
    - vuong_tuong
    - duoc_nhat_nguyet_sinh_phu
    - duoc_hao_dong_tro_luc
    - phat_dong
```

## Harmful Conditions (Có thể khắc Dụng thần)

| id | condition | state | effect |
| --- | --- | --- | --- |
| 1 | duoc_nhat_nguyet_sinh_phu | huu_luc | tang_suc_khac_dung_than |
| 2 | duoc_nhat_nguyet_so_do | tro_luc_cung_hanh | cuong_hoa_ky_than |
| 3 | dong_hoa_tien_than | tien_luc | nguy_co_tang_dan |
| 4 | dong_hoa_hoi_dau_sinh | tu_sinh_cuong_hoa | sat_luc_tang |
| 5 | ky_than_va_cuu_than_cung_dong | co_nguon_sinh_bo_sung | gay_ap_luc_lien_tuc_len_dung_than |
| 6 | lam_truong_sinh_tai_nhat_nguyet | khi_vuong | kha_nang_cong_pha_manh |

```yaml
# TYPE: data | condition_set
# SECTION: harmful_conditions
harmful_conditions:
  - id: 1
    condition: duoc_nhat_nguyet_sinh_phu
    state: huu_luc
    effect: tang_suc_khac_dung_than
  - id: 2
    condition: duoc_nhat_nguyet_so_do
    state: tro_luc_cung_hanh
    effect: cuong_hoa_ky_than
  - id: 3
    condition: dong_hoa_tien_than
    state: tien_luc
    effect: nguy_co_tang_dan
  - id: 4
    condition: dong_hoa_hoi_dau_sinh
    state: tu_sinh_cuong_hoa
    effect: sat_luc_tang
  - id: 5
    condition: ky_than_va_cuu_than_cung_dong
    state: co_nguon_sinh_bo_sung
    effect: gay_ap_luc_lien_tuc_len_dung_than
  - id: 6
    condition: lam_truong_sinh_tai_nhat_nguyet
    state: khi_vuong
    effect: kha_nang_cong_pha_manh
```

## Neutralized Conditions (Không thể khắc Dụng thần)

| id | condition | state | effect |
| --- | --- | --- | --- |
| 1 | huu_tu_va_tinh | bat_dong | kho_tac_hai |
| 2 | bi_nhat_nguyet_khac_che | bi_ep_luc | giam_sat_luc |
| 3 | huu_tu_kem_nguyet_pha_or_khong_vong | suy_kiem | vo_hieu_hoa_mot_phan_lon |
| 4 | huu_tu_dong_hoa_khong_or_pha | tan_luc | sat_luc_suy_giam |
| 5 | huu_tu_dong_hoa_thoai | thoai_luc | sat_luc_tan_lui |
| 6 | huu_tu_gap_tuyet_or_hoa_tuyet | tuyet_dia | kho_gay_hai |
| 7 | huu_tu_nhap_mo | bi_nhot | mat_kha_nang_khac |
| 8 | ky_than_va_nguyen_than_cung_dong_tao_vong_sinh | duoc_giai_hoa | giam_hai_cho_dung_than |

```yaml
# TYPE: data | condition_set
# SECTION: neutralized_conditions
neutralized_conditions:
  - id: 1
    condition: huu_tu_va_tinh
    state: bat_dong
    effect: kho_tac_hai
  - id: 2
    condition: bi_nhat_nguyet_khac_che
    state: bi_ep_luc
    effect: giam_sat_luc
  - id: 3
    condition: huu_tu_kem_nguyet_pha_or_khong_vong
    state: suy_kiem
    effect: vo_hieu_hoa_mot_phan_lon
  - id: 4
    condition: huu_tu_dong_hoa_khong_or_pha
    state: tan_luc
    effect: sat_luc_suy_giam
  - id: 5
    condition: huu_tu_dong_hoa_thoai
    state: thoai_luc
    effect: sat_luc_tan_lui
  - id: 6
    condition: huu_tu_gap_tuyet_or_hoa_tuyet
    state: tuyet_dia
    effect: kho_gay_hai
  - id: 7
    condition: huu_tu_nhap_mo
    state: bi_nhot
    effect: mat_kha_nang_khac
  - id: 8
    condition: ky_than_va_nguyen_than_cung_dong_tao_vong_sinh
    state: duoc_giai_hoa
    effect: giam_hai_cho_dung_than
```

## Principles

- Kị thần là nguồn hung chính khi đủ lực và phát động.
- Kị thần có thể bị giải hóa nếu dòng sinh chuyển hướng sang Nguyên thần.
- Hiệu quả giải hóa phụ thuộc nền tảng của Dụng thần; Dụng thần quá suy vẫn khó cứu.
- Kị thần chỉ thật sự an toàn khi hưu tù, không phá, động hóa không, hóa phá, hóa tuyệt hoặc hóa thoái.
- Có thể cứu hung khi nguyên thần đồng thời phát động, nhưng nếu Dụng thần đã quá hưu tù đến cực điểm thì cứu trợ vẫn vô hiệu.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Ky than la nguon hung chinh khi du luc va phat dong."
  - id: p2
    rule: "Ky than co the bi giai hoa neu dong sinh chuyen huong sang Nguyen than."
  - id: p3
    rule: "Hieu qua giai hoa phu thuoc nen tang cua Dung than; Dung than qua suy van kho cuu."
  - id: p4
    rule: "Ky than chi that su an toan khi huu tu, khong pha, dong hoa khong, hoa pha, hoa tuyet hoac hoa thoai."
  - id: p5
    rule: "Co the cuu hung khi nguyen than dong thoi phat dong, nhung neu Dung than da qua huu tu den cuc diem thi cuu tro van vo hieu."
```

## Glossary

- ky_than: hào khắc Dụng thần.
- nguyen_than: hào sinh cho Dụng thần.
- cuu_than: hào sinh cho Kị thần và khắc Nguyên thần.
- giai_hoa: chuyển thế khắc sang thế sinh, giảm mức độ hung.

```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: ky_than
    def: "Hao khac Dung than."
  - term: nguyen_than
    def: "Hao sinh cho Dung than."
  - term: cuu_than
    def: "Hao sinh cho Ky than va khac Nguyen than."
  - term: giai_hoa
    def: "Chuyen the khac sang the sinh, giam muc do hung."
```
