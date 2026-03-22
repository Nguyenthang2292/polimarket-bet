# Cừu Thần: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: cuu_than_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 12-cuu-than.md | cut -c1-16
language: vi
domain: iching
topic: cuu_than
status: active
last_updated: 2026-03-17
source_type: summary
source_coverage:
  primary_source: "Cừu Thần — Lục Hào truyền thống"
  direct_from_source: true
  normalized_or_inferred_structure: false
parsing_hint:
  primary_sections:
    - schema
    - definition
    - dual_impact
    - risk_patterns
    - principles
  preferred_lookup_keys:
    - relation
    - impact
    - state
```

## Retrieval Notes

```yaml
# TYPE: metadata | retrieval_config
verified_from: "Cừu Thần — Lục Hào truyền thống"
recommended_chunk_units:
  - definition
  - dual_impact
  - risk_patterns
retrieval_aliases:
  - cuu than
  - cừu thần
  - enemy god amplifying adversary
should_link_with:
  - 07-dung-than.md
  - 10-nguyen-than.md
  - 11-ky-than.md
caution: >
  Cừu thần tác động kép — vừa tăng lực Kị thần vừa triệt Nguyên thần.
  Phải đọc cùng tam giác Dụng thần - Nguyên thần - Kị thần.
```

## Source Boundary

File này sở hữu định nghĩa, cơ chế tác động kép và các mẫu rủi ro của Cừu Thần.

```yaml
# TYPE: metadata | source_boundary
owns:
  - cuu_than_definition
  - dual_impact_mechanism
  - risk_patterns_cuu_than
delegates_to:
  07-dung-than.md: dung_than_selection
  10-nguyen-than.md: nguyen_than_definition
  11-ky-than.md: ky_than_definition
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - meaning
  - role
  - ideal_state
  - dangerous_state

impact_fields:
  - direction
  - relation
  - impact

risk_pattern_fields:
  - pattern
  - condition
  - implication
```

## Definition

| term | meaning | role | ideal_state | dangerous_state |
| --- | --- | --- | --- | --- |
| cuu_than | Hào sinh cho Kị thần và đồng thời khắc Nguyên thần. | Đồng minh của Kị thần, khuếch đại bất lợi với Dụng thần. | an_tinh_huu_tu_khong_pha | vuong_tuong_phat_dong |

```yaml
# TYPE: data | definition
# SECTION: cuu_than_definition
definition:
  term: cuu_than
  meaning: "Hao sinh cho Ky than va dong thoi khac Nguyen than."
  role: "Dong minh cua Ky than, khuech dai bat loi voi Dung than."
  ideal_state:
    - an_tinh
    - huu_tu
    - khong_pha
  dangerous_state:
    - vuong_tuong
    - phat_dong
```

## Dual Impact

| direction | relation | impact |
| --- | --- | --- |
| 1 | cuu_than_sinh_ky_than | tang_luc_cho_ky_than_de_khac_dung_than |
| 2 | cuu_than_khac_nguyen_than | cat_nguon_sinh_tro_cua_dung_than |

```yaml
# TYPE: data | dual_impact
# SECTION: dual_impact
dual_impact:
  - direction: 1
    relation: cuu_than_sinh_ky_than
    impact: tang_luc_cho_ky_than_de_khac_dung_than
  - direction: 2
    relation: cuu_than_khac_nguyen_than
    impact: cat_nguon_sinh_tro_cua_dung_than
```

## Risk Patterns

| pattern | condition | implication |
| --- | --- | --- |
| trong_danh_ra_ngoai_danh_vao | cuu_than_phat_dong_va_dung_than_huu_tu | su_viec_nhieu_tro_ngai_kho_thanh |
| sat_ap_lien_hoan | ky_than_duoc_cuu_than_bo_sung_luc | muc_do_hung_tang_dan |
| co_lap_dung_than | nguyen_than_bi_cuu_than_khac | dung_than_mat_ho_tro_dai_han |

```yaml
# TYPE: data | risk_patterns
# SECTION: risk_patterns
risk_patterns:
  - pattern: trong_danh_ra_ngoai_danh_vao
    condition: cuu_than_phat_dong_va_dung_than_huu_tu
    implication: su_viec_nhieu_tro_ngai_kho_thanh
  - pattern: sat_ap_lien_hoan
    condition: ky_than_duoc_cuu_than_bo_sung_luc
    implication: muc_do_hung_tang_dan
  - pattern: co_lap_dung_than
    condition: nguyen_than_bi_cuu_than_khac
    implication: dung_than_mat_ho_tro_dai_han
```

## Principles

- Cừu thần làm hại theo cơ chế kép: vừa tăng lực Kị thần, vừa triệt Nguyên thần.
- Mức nguy hiểm tăng mạnh khi Cừu thần phát động trong bối cảnh Dụng thần suy.
- Đọc Cừu thần luôn phải đặt cùng tam giác Dụng thần - Nguyên thần - Kị thần.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Cuu than lam hai theo co che kep: vua tang luc Ky than, vua triet Nguyen than."
  - id: p2
    rule: "Muc nguy hiem tang manh khi Cuu than phat dong trong boi canh Dung than suy."
  - id: p3
    rule: "Doc Cuu than luon phai dat cung tam giac Dung than - Nguyen than - Ky than."
```

## Glossary

- cuu_than: hào sinh Kị thần, khắc Nguyên thần.
- ky_than: hào khắc Dụng thần.
- nguyen_than: hào sinh Dụng thần.
- dung_than: mục tiêu trung tâm của quẻ.

```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: cuu_than
    def: "Hao sinh Ky than, khac Nguyen than."
  - term: ky_than
    def: "Hao khac Dung than."
  - term: nguyen_than
    def: "Hao sinh Dung than."
  - term: dung_than
    def: "Muc tieu trung tam cua que."
```