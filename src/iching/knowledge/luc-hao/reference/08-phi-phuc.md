# Phi Thần - Phục Thần: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: phi_phuc_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 08-phi-phuc.md | cut -c1-16
language: vi
domain: iching
topic: phi_than_phuc_than
status: active
last_updated: 2026-03-17
source_type: summary
source_coverage:
  primary_source: "Phi Thần Phục Thần — Lục Hào truyền thống"
  direct_from_source: true
  normalized_or_inferred_structure: false
parsing_hint:
  primary_sections:
    - schema
    - terms
    - interaction_rules
    - favorable_conditions
    - unfavorable_conditions
    - principles
  preferred_relation_keys:
    - relation
    - outcome
    - cat_hung
```

## Retrieval Notes

```yaml
# TYPE: metadata | retrieval_config
verified_from: "Phi Thần Phục Thần — Lục Hào truyền thống"
recommended_chunk_units:
  - terms
  - interaction_rules
  - favorable_conditions
  - unfavorable_conditions
retrieval_aliases:
  - phi than phuc than
  - phi thần phục thần
  - hidden god covered god
should_link_with:
  - 07-dung-than.md
  - 13-suy-vuong-cua-hao.md
  - 03-bat-quai.md
caution: >
  Phi/Phục chỉ áp dụng khi Dụng thần không xuất hiện trong quẻ chủ.
  Đánh giá lực lượng Phi/Phục phải kết hợp vượng suy từ 13-suy-vuong-cua-hao.md.
```

## Source Boundary

File này sở hữu toàn bộ logic nhận diện và đánh giá Phi Thần - Phục Thần, bao gồm các quy tắc tương tác và điều kiện thuận/nghịch.

```yaml
# TYPE: metadata | source_boundary
owns:
  - phi_than_phuc_than_definitions
  - interaction_rules_phi_phuc
  - favorable_unfavorable_conditions
delegates_to:
  07-dung-than.md: dung_than_selection
  03-bat-quai.md: ban_cung_structure
  13-suy-vuong-cua-hao.md: vuong_suy_assessment
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
term_fields:
  - term
  - meaning
  - identify_method

interaction_fields:
  - relation
  - alias
  - outcome
  - cat_hung

condition_fields:
  - condition
  - effect
  - result

procedure_fields:
  - step
  - action
  - output
```

## Khi Dụng Thần Không Xuất Hiện

| step | action | output |
| --- | --- | --- |
| 1 | Kiểm tra quẻ chủ không có Lục Thân cần lấy làm Dụng thần. | xac_nhan_dung_than_khong_xuat_hien |
| 2 | Truy hồi hào tương ứng từ quẻ bản cung. | tim_duoc_phuc_than |
| 3 | Ghi Phục thần dưới hào tương ứng của quẻ chủ. | xac_dinh_vi_tri_phuc_than |
| 4 | Xem hào lộ diện đè lên vị trí đó là Phi thần/Phi hào. | xac_dinh_quan_he_phi_phuc |

```yaml
# TYPE: data | procedure
# SECTION: missing_dung_than_flow
missing_dung_than_flow:
  - step: 1
    action: "Kiem tra que chu khong co Luc Than can lay lam Dung than."
    output: xac_nhan_dung_than_khong_xuat_hien
  - step: 2
    action: "Truy hoi hao tuong ung tu que ban cung."
    output: tim_duoc_phuc_than
  - step: 3
    action: "Ghi Phuc than duoi hao tuong ung cua que chu."
    output: xac_dinh_vi_tri_phuc_than
  - step: 4
    action: "Xem hao lo dien de len vi tri do la Phi than/Phi hao."
    output: xac_dinh_quan_he_phi_phuc
```

## Terms

| term | meaning | identify_method |
| --- | --- | --- |
| phuc_than | Dụng thần bị ẩn dưới hào hiện tại. | Lấy từ hào tương ứng trong quẻ bản cung. |
| phi_than | Hào lộ diện đang che lấp phục thần. | Chính là hào tại vị trí đó của quẻ chủ. |

```yaml
# TYPE: data | terms
# SECTION: phi_phuc_terms
terms:
  - term: phuc_than
    meaning: "Dụng thần bị ẩn dưới hào hiện tại."
    identify_method: "Lấy từ hào tương ứng trong quẻ bản cung."
  - term: phi_than
    meaning: "Hào lộ diện đang che lấp phục thần."
    identify_method: "Chính là hào tại vị trí đó của quẻ chủ."
```

## Interaction Rules (Phi vs Phục)

| relation | alias | outcome | cat_hung |
| --- | --- | --- | --- |
| phi_sinh_phuc | truong_sinh | Phục thần được nâng đỡ, dễ lộ dụng. | cat_manh |
| phuc_khac_phi | xuat_bao | Phục thần phá thế che lấp, có lực đi ra. | cat |
| phuc_sinh_phi | tiet_khi | Phục thần bị tiết khí, giảm lực. | hung_nhe |
| phi_khac_phuc | ton_hai | Phục thần bị áp chế mạnh, khó phát dụng. | hung_nang |

```yaml
# TYPE: data | interaction_rules
# SECTION: phi_phuc_interactions
interaction_rules:
  - relation: phi_sinh_phuc
    alias: truong_sinh
    outcome: phuc_than_duoc_nang_do_de_lo_dung
    cat_hung: cat_manh
  - relation: phuc_khac_phi
    alias: xuat_bao
    outcome: phuc_than_pha_the_che_lap_co_luc_di_ra
    cat_hung: cat
  - relation: phuc_sinh_phi
    alias: tiet_khi
    outcome: phuc_than_bi_tiet_khi_giam_luc
    cat_hung: hung_nhe
  - relation: phi_khac_phuc
    alias: ton_hai
    outcome: phuc_than_bi_ap_che_manh_kho_phat_dung
    cat_hung: hung_nang
```

## Favorable Conditions

| condition | effect | result |
| --- | --- | --- |
| phuc_than_vuong_tuong_duoc_nhat_nguyet_sinh_phu | Tăng lực nội tại của Dụng thần ẩn. | cat |
| phuc_than_duoc_hao_dong_sinh | Có ngoại lực trợ phát dụng. | cat |
| phi_than_huu_tu_hoac_bi_xung_pha | Lực che lấp suy yếu. | cat |
| phi_than_gap_mo_tuyet_tuan_khong | Phi thần khó duy trì áp chế. | cat |

```yaml
# TYPE: data | condition_set
# SECTION: favorable_conditions
favorable_conditions:
  - condition: phuc_than_vuong_tuong_duoc_nhat_nguyet_sinh_phu
    effect: tang_luc_noi_tai_cua_dung_than_an
    result: cat
  - condition: phuc_than_duoc_hao_dong_sinh
    effect: co_ngoai_luc_tro_phat_dung
    result: cat
  - condition: phi_than_huu_tu_hoac_bi_xung_pha
    effect: luc_che_lap_suy_yeu
    result: cat
  - condition: phi_than_gap_mo_tuyet_tuan_khong
    effect: phi_than_kho_duy_tri_ap_che
    result: cat
```

## Unfavorable Conditions

| condition | effect | result |
| --- | --- | --- |
| phuc_than_huu_tu_vo_khi | Dụng thần ẩn tự thân yếu. | hung |
| phuc_than_bi_nhat_nguyet_or_hao_dong_xung_khac | Bị đánh trực tiếp, khó dùng. | hung |
| phi_than_vuong_tuong_lai_khac_phuc | Áp chế kéo dài, khó xuất hiện. | hung_nang |
| phuc_than_lam_nguyet_pha_hoac_tuan_khong_khong_co_nguyen_than | Mất lực lại không có cứu trợ. | hung_nang |

```yaml
# TYPE: data | condition_set
# SECTION: unfavorable_conditions
unfavorable_conditions:
  - condition: phuc_than_huu_tu_vo_khi
    effect: dung_than_an_tu_than_yeu
    result: hung
  - condition: phuc_than_bi_nhat_nguyet_or_hao_dong_xung_khac
    effect: bi_danh_truc_tiep_kho_dung
    result: hung
  - condition: phi_than_vuong_tuong_lai_khac_phuc
    effect: ap_che_keo_dai_kho_xuat_hien
    result: hung_nang
  - condition: phuc_than_lam_nguyet_pha_hoac_tuan_khong_khong_co_nguyen_than
    effect: mat_luc_khong_co_cuu_tro
    result: hung_nang
```

## Practical Outcomes

| scenario | if_phuc_than_unusable |
| --- | --- |
| cau_tai | tai_kho_vao_tay |
| cau_quan | cong_viec_kho_thanh |
| cau_benh | benh_an_sau_kho_khoi |
| dung_than_phuc_tang | su_viec_an_di_chua_lo_ket_qua |

```yaml
# TYPE: data | practical_mapping
# SECTION: practical_outcomes
practical_outcomes:
  - scenario: cau_tai
    if_phuc_than_unusable: tai_kho_vao_tay
  - scenario: cau_quan
    if_phuc_than_unusable: cong_viec_kho_thanh
  - scenario: cau_benh
    if_phuc_than_unusable: benh_an_sau_kho_khoi
  - scenario: dung_than_phuc_tang
    if_phuc_than_unusable: su_viec_an_di_chua_lo_ket_qua
```

## Principles

- Phục thần chỉ có giá trị khi đủ lực vượt qua hoặc thoát khỏi thế che lấp của Phi thần.
- Đánh giá Phi/Phục luôn phải đi cùng trạng thái vượng suy theo Nhật/Nguyệt.
- Không xem "ẩn" là hung tuyệt đối; hung hay cát phụ thuộc tương quan lực lượng.
- Phi thần còn là căn cứ tham khảo **nguyên nhân** sự việc cần xem — không chỉ dùng để đánh giá phục thần.
- Lưu ý: phi thần sinh phục thần là điều kiện **không** thuận lợi khi xét tuyến tính (tiết khí phục).

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Phục thần chỉ có giá trị khi đủ lực vượt qua hoặc thoát khỏi thế che lấp của Phi thần."
  - id: p2
    rule: "Đánh giá Phi/Phục luôn phải đi cùng trạng thái vượng suy theo Nhật/Nguyệt."
  - id: p3
    rule: "Không xem 'ẩn' là hung tuyệt đối; hung hay cát phụ thuộc tương quan lực lượng."
  - id: p4
    rule: "Phi thần còn là căn cứ tham khảo nguyên nhân sự việc cần xem — không chỉ dùng để đánh giá phục thần."
  - id: p5
    rule: "Phi thần sinh phục thần (phuc_sinh_phi) là điều kiện không thuận lợi — phục bị tiết khí, khó xuất."
    note: "Điều kiện cat trong favorable_conditions 'phi_than_huu_tu_hoac_bi_xung_pha' không áp dụng khi phi đang sinh phục."
```

## Glossary

- phi_than: hào hiện che lấp dụng ý thật trong quẻ.
- phuc_than: hào ẩn đại diện Dụng thần khi quẻ thiếu Lục Thân cần xét.
- xuat_bao: trạng thái phục thần có lực phá lớp che để phát dụng.
- tiet_khi: trạng thái phục thần hao khí vì sinh cho phi thần.

```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: phi_than
    def: "Hào hiện che lấp dụng ý thật trong quẻ."
  - term: phuc_than
    def: "Hào ẩn đại diện Dụng thần khi quẻ thiếu Lục Thân cần xét."
  - term: xuat_bao
    def: "Trạng thái phục thần có lực phá lớp che để phát dụng."
  - term: tiet_khi
    def: "Trạng thái phục thần hao khí vì sinh cho phi thần."
```
