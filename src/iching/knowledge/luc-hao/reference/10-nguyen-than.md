# Nguyên Thần: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: nguyen_than_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 10-nguyen-than.md | cut -c1-16
language: vi
domain: iching
topic: nguyen_than
status: active
last_updated: 2026-03-17
source_type: summary
source_coverage:
  primary_source: "Nguyên Thần — Lục Hào truyền thống"
  direct_from_source: true
  normalized_or_inferred_structure: false
parsing_hint:
  primary_sections:
    - schema
    - definition
    - active_conditions
    - inactive_conditions
    - principles
  preferred_lookup_keys:
    - condition
    - state
    - effect
```

## Retrieval Notes

```yaml
# TYPE: metadata | retrieval_config
verified_from: "Nguyên Thần — Lục Hào truyền thống"
recommended_chunk_units:
  - definition
  - active_conditions
  - inactive_conditions
retrieval_aliases:
  - nguyen than
  - nguyên thần
  - resource god supporting god
should_link_with:
  - 07-dung-than.md
  - 11-ky-than.md
  - 12-cuu-than.md
  - 13-suy-vuong-cua-hao.md
caution: >
  Nguyên thần chỉ phát huy hiệu quả khi Dụng thần còn rễ.
  Phải đọc cùng 11-ky-than.md và 12-cuu-than.md để đánh giá tam giác lực lượng.
```

## Source Boundary

File này sở hữu định nghĩa và toàn bộ điều kiện hoạt động/vô hiệu của Nguyên Thần.

```yaml
# TYPE: metadata | source_boundary
owns:
  - nguyen_than_definition
  - active_conditions_for_nguyen_than
  - inactive_conditions_for_nguyen_than
delegates_to:
  07-dung-than.md: dung_than_selection
  11-ky-than.md: ky_than_definition
  12-cuu-than.md: cuu_than_definition
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - meaning
  - dependency

condition_fields:
  - id
  - condition
  - state
  - effect

glossary_fields:
  - term
  - def
```

## Definition

| term | meaning | dependency |
| --- | --- | --- |
| nguyen_than | Hào sinh cho Dụng thần, là nguồn tiếp năng lượng cho mục tiêu luận đoán. | Muốn phát huy phải hữu lực, Dụng thần phải còn rễ, và không được suy kiệt cực độ. |

```yaml
# TYPE: data | definition
# SECTION: nguyen_than_definition
definition:
  term: nguyen_than
  meaning: "Hao sinh cho Dung than, la nguon tiep nang luong cho muc tieu luan doan."
  dependency:
    - nguyen_than_phai_huu_luc
    - dung_than_phai_co_re
    - dung_than_can_con_nen_tang_khong_suy_kiet_cuc_do
```

## Active Conditions (Có lực, sinh được Dụng thần)

| id | condition | state | effect |
| --- | --- | --- | --- |
| 1 | duoc_nhat_nguyet_ho_tro | vuong_tuong | tang_luc_sinh_dung_than |
| 2 | dong_hoa_hoi_dau_sinh_hoac_tien_than | dong_huu_luc | nang_luc_sinh_tang_len |
| 3 | lam_truong_sinh_tai_nhat_nguyet | khi_vuong | ben_nang_luong_on_dinh |
| 4 | ky_than_va_nguyen_than_cung_dong_tao_thong_quan | lien_tuc_tuong_sinh | chuyen_ap_luc_thanh_tro_luc |
| 5 | hop_nguyet_kien | hop_vuong | cuong_hoa_nang_luc_ho_tro |
| 6 | vuong_ma_hoa_khong_hoac_gap_tuan_khong | vuong_co_goc | van_con_luc_thuc_te |

```yaml
# TYPE: data | condition_set
# SECTION: active_conditions
active_conditions:
  - id: 1
    condition: duoc_nhat_nguyet_ho_tro
    state: vuong_tuong
    effect: tang_luc_sinh_dung_than
  - id: 2
    condition: dong_hoa_hoi_dau_sinh_hoac_tien_than
    state: dong_huu_luc
    effect: nang_luc_sinh_tang_len
  - id: 3
    condition: lam_truong_sinh_tai_nhat_nguyet
    state: khi_vuong
    effect: ben_nang_luong_on_dinh
  - id: 4
    condition: ky_than_va_nguyen_than_cung_dong_tao_thong_quan
    state: lien_tuc_tuong_sinh
    effect: chuyen_ap_luc_thanh_tro_luc
  - id: 5
    condition: hop_nguyet_kien
    state: hop_vuong
    effect: cuong_hoa_nang_luc_ho_tro
  - id: 6
    condition: vuong_ma_hoa_khong_hoac_gap_tuan_khong
    state: vuong_co_goc
    effect: van_con_luc_thuc_te
```

## Inactive Conditions (Vô lực, không sinh được Dụng thần)

| id | condition | state | effect |
| --- | --- | --- | --- |
| 1 | huu_tu_va_tinh | bat_dong | khong_tac_dong |
| 2 | dong_nhung_bi_khac_che | dong_suy | luc_sinh_bi_triet |
| 3 | dong_hoa_thoai_than | thoai_luc | nang_luc_tan_lui |
| 4 | dong_hoa_tuyet_hoac_gap_tuyet | tuyet_dia | kho_phat_dung |
| 5 | nhap_mo | bi_nhot | mat_kha_nang_ho_tro |
| 6 | tinh_hao_bi_pha | nguyet_pha_hoac_nhat_pha | vo_hieu_hoa |
| 7 | huu_tu_dong_hoa_khong | tam_thoi_mat_luc | khong_the_sinh_dung_than |
| 8 | bi_hop_mat | bi_troi_buoc | khong_the_sinh_dung_than |

```yaml
# TYPE: data | condition_set
# SECTION: inactive_conditions
inactive_conditions:
  - id: 1
    condition: huu_tu_va_tinh
    state: bat_dong
    effect: khong_tac_dong
  - id: 2
    condition: dong_nhung_bi_khac_che
    state: dong_suy
    effect: luc_sinh_bi_triet
  - id: 3
    condition: dong_hoa_thoai_than
    state: thoai_luc
    effect: nang_luc_tan_lui
  - id: 4
    condition: dong_hoa_tuyet_hoac_gap_tuyet
    state: tuyet_dia
    effect: kho_phat_dung
  - id: 5
    condition: nhap_mo
    state: bi_nhot
    effect: mat_kha_nang_ho_tro
  - id: 6
    condition: tinh_hao_bi_pha
    state: nguyet_pha_hoac_nhat_pha
    effect: vo_hieu_hoa
  - id: 7
    condition: huu_tu_dong_hoa_khong
    state: tam_thoi_mat_luc
    effect: khong_the_sinh_dung_than
  - id: 8
    condition: bi_hop_mat
    state: bi_troi_buoc
    effect: khong_the_sinh_dung_than
```

## Principles

- Nguyên thần mạnh thường biểu thị có nguồn lực và quý nhân hỗ trợ.
- Nguyên thần vô lực khiến Dụng thần dễ đơn độc, khó duy trì kết quả dài hạn.
- Dù Nguyên thần mạnh, nếu Dụng thần đã suy kiệt cực độ thì hiệu quả cứu trợ vẫn thấp.
- Dụng thần có rễ là điều kiện nền để Nguyên thần phát huy tác dụng cứu trợ.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Nguyen than manh thuong bieu thi co nguon luc va quy nhan ho tro."
  - id: p2
    rule: "Nguyen than vo luc khien Dung than de don doc, kho duy tri ket qua dai han."
  - id: p3
    rule: "Du Nguyen than manh, neu Dung than da suy kiet cuc do thi hieu qua cuu tro van thap."
  - id: p4
    rule: "Dung than co re la dieu kien nen de Nguyen than phat huy tac dung cuu tro."
```

## Glossary

- nguyen_than: hào sinh Dụng thần.
- dung_than: trung tâm mục tiêu cần luận đoán.
- thong_quan: cơ chế trung gian giúp chuyển xung khắc thành dòng sinh trợ.
- co_re: trạng thái Dụng thần còn nền khí, chưa suy kiệt đến mức vô cứu.

```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: nguyen_than
    def: "Hao sinh Dung than."
  - term: dung_than
    def: "Trung tam muc tieu can luan doan."
  - term: thong_quan
    def: "Co che trung gian giup chuyen xung khac thanh dong sinh tro."
  - term: co_re
    def: "Trang thai Dung than con nen khi, chua suy kiet den muc vo cuu."
```
