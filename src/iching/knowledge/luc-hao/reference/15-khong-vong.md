# Không Vong: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: khong_vong_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 15-khong-vong.md | cut -c1-16
language: vi
domain: iching
topic: khong_vong
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_65_81.md
  direct_from_source:
    - khong_vong
    - luc_giap_khong_vong
    - huu_dung_vo_dung
    - xuat_khong_thuc_khong_xung_khong
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - bang_hoa_luc_giap_khong_vong
    - case_patterns_hoa_vi_du
parsing_hint:
  primary_sections:
    - schema
    - definition
    - void_cycles
    - utility_rules
    - medical_rules
    - case_patterns
    - principles
  preferred_lookup_keys:
    - cycle
    - condition
    - effect
    - timing
```

## Retrieval Notes

```yaml
# TYPE: retrieval | provenance
# SECTION: retrieval_notes
retrieval_notes:
  verified_from:
    - src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_65_81.md
  recommended_chunk_units:
    - definition
    - void_cycles
    - utility_rules
    - medical_rules
    - case_patterns
  retrieval_aliases:
    - không vong
    - tuần không
    - lục giáp không vong
    - xuất không
    - thực không
    - xung không
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/14-nhat-than.md
    - src/iching/knowledge/luc-hao/reference/16-thap-nhi-trang-thai-sinh-diet.md
  caution:
    - xuat_khong_thuc_khong_xung_khong_la_bo_ba_can_truy_hoi_cung_nhau
    - phai_phan_biet_benh_gan_va_benh_lau_truoc_khi_suy_dien_hung_cat
```

## Source Boundary

File này sở hữu toàn bộ bảng lục giáp không vong, quy tắc hữu dụng/vô dụng và timing ứng kỳ liên quan đến trạng thái không vong.

```yaml
# TYPE: metadata | source_boundary
owns:
  - khong_vong_definition
  - void_cycles_luc_giap
  - utility_rules_khong_vong
  - medical_timing_rules
delegates_to:
  14-nhat-than.md: nhat_than_daily_authority
  16-thap-nhi-trang-thai-sinh-diet.md: stage_matrix_lookup
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - meaning
  - timing_behavior

void_cycle_fields:
  - cycle
  - empty_branches

utility_rule_fields:
  - condition
  - state
  - effect

case_pattern_fields:
  - scenario
  - dung_than
  - trigger_pattern
  - interpretation
  - timing_signal
```

## Definition

| term | meaning | timing_behavior |
| --- | --- | --- |
| khong_vong | hai địa chi trong tuần không có thiên can phối ứng | ra khỏi tuần thì hết không |
| xuat_khong | hào ra khỏi trạng thái không | thường là lúc lực bắt đầu phát thực |
| thuc_khong | ngày hoặc tháng làm đầy cái không | thường là dấu mốc ứng kỳ |
| xung_khong | nhật/tháng xung vào hào không | có thể kích hoạt thành thực |

```yaml
# TYPE: data | definition
# SECTION: definition
definition:
  - term: khong_vong
    meaning: hai_dia_chi_trong_tuan_khong_co_thien_can_phoi_ung
    timing_behavior: ra_khoi_tuan_thi_het_khong
  - term: xuat_khong
    meaning: hao_ra_khoi_trang_thai_khong
    timing_behavior: thuong_la_luc_luc_bat_dau_phat_thuc
  - term: thuc_khong
    meaning: ngay_hoac_thang_lam_day_cai_khong
    timing_behavior: thuong_la_dau_moc_ung_ky
  - term: xung_khong
    meaning: nhat_hoac_thang_xung_vao_hao_khong
    timing_behavior: co_the_kich_hoat_thanh_thuc
```

## Source-Safe Notes

- `tuần không` phát sinh từ cấu trúc `10 thiên can` và `12 địa chi` tạo thành `lục thập hoa giáp`; cứ `10 ngày` là một tuần và mỗi tuần sẽ có `2 địa chi` không được thiên can phối ứng.
- một hào `tuần không` chỉ thật sự hết không khi `ra khỏi tuần`; vì vậy trong truy hồi ứng kỳ phải tách rõ `đang trong tuần`, `xuất không`, `thực không`, và `xung không`.
- nếu `phi thần` chính là `kị thần`, thì trạng thái tốt cho `Dụng thần` là `phi thần` gặp `tuần không`, `bị khắc`, hoặc `gặp xung`.
- trong ví dụ hỏi `điều đơn vị`, `phụ mẫu trì thế ám động` còn mang nghĩa đơn vị đóng quân có biến động; nhưng vì câu hỏi là `thăng quan`, trục chính vẫn phải truy hồi quanh `Quan quỷ`.

```yaml
# TYPE: notes | source_safe_rules
# SECTION: source_safe_notes
source_safe_notes:
  - rule: nen_tang_luc_giap_khong_vong
    note: luc_thap_hoa_giap_10_ngay_mot_tuan_6_tuan_moi_vong
  - rule: ra_khoi_tuan_thi_het_khong
    note: can_tach_ro_trang_thai_trong_tuan_va_sau_tuan
  - rule: phi_than_la_ky_than
    effect: nen_gap_tuan_khong_bi_khac_hoac_gap_xung
  - rule: dieu_don_vi_khong_dong_nghia_thang_quan
    note: phu_mau_am_dong_bao_bien_dong_don_vi_nhung_Quan_quy_moi_la_dung_than_cua_cau_hoi
```

## Lục Giáp Không Vong

| cycle | empty_branches |
| --- | --- |
| giap_ty | tuat_hoi |
| giap_tuat | than_dau |
| giap_than | ngo_mui |
| giap_ngo | thin_ti |
| giap_thin | dan_mao |
| giap_dan | ty_suu |

```yaml
# TYPE: data | void_cycles
# SECTION: void_cycles
void_cycles:
  - cycle: giap_ty
    empty_branches:
      - tuat
      - hoi
  - cycle: giap_tuat
    empty_branches:
      - than
      - dau
  - cycle: giap_than
    empty_branches:
      - ngo
      - mui
  - cycle: giap_ngo
    empty_branches:
      - thin
      - ti
  - cycle: giap_thin
    empty_branches:
      - dan
      - mao
  - cycle: giap_dan
    empty_branches:
      - ty
      - suu
```

## Utility Rules

| condition | state | effect |
| --- | --- | --- |
| hao_khong_ma_vuong_tuong | co_nhat_nguyet_hoac_hao_dong_sinh_phu | hữu dụng, vẫn tham gia sinh khắc |
| hao_khong_ma_huu_tu_vo_khi | bat_dong | vô dụng, khó phát tác |
| hao_gap_khong_nhung_phat_dong | dong_huu_luc | không thật sự rỗng, vẫn có tác dụng |
| hao_vuong_tuong_gap_khong | co_goc | chờ xuất không để phát tác rõ |
| dong_hoa_khong | co_khi_nen | chưa chắc là phế, phải xem gốc lực |
| phuc_tang_ma_vuong_tuong | co_the_lo_dung | không được xem là mất hẳn |

```yaml
# TYPE: data | utility_rules
# SECTION: utility_rules
utility_rules:
  - condition: hao_khong_ma_vuong_tuong
    state: co_nhat_nguyet_hoac_hao_dong_sinh_phu
    effect: huu_dung_van_tham_gia_sinh_khac
  - condition: hao_khong_ma_huu_tu_vo_khi
    state: bat_dong
    effect: vo_dung_kho_phat_tac
  - condition: hao_gap_khong_nhung_phat_dong
    state: dong_huu_luc
    effect: khong_that_su_rong_van_co_tac_dung
  - condition: hao_vuong_tuong_gap_khong
    state: co_goc
    effect: cho_xuat_khong_de_phat_tac_ro
  - condition: dong_hoa_khong
    state: co_khi_nen
    effect: chua_chac_la_phe_phai_xem_goc_luc
  - condition: phuc_tang_ma_vuong_tuong
    state: co_the_lo_dung
    effect: khong_duoc_xem_la_mat_han
```

## Medical Timing Rules

| condition | state | effect |
| --- | --- | --- |
| benh_gan_dung_than_gap_khong | ngay_thang_thuc_khong_xung_khong | tốt, bệnh có thể giải |
| benh_lau_dung_than_gap_khong | ngay_thang_thuc_khong_xung_khong | xấu, cái trống bị kích mà thành nguy |
| nguyen_than_gap_khong_phat_dong | duoc_thuc_khong_xung_khong | tăng cơ hội hồi phục |
| ky_than_gap_khong_phat_dong | duoc_thuc_khong_xung_khong | tăng nguy cơ phát bệnh/hung |

```yaml
# TYPE: data | medical_rules
# SECTION: medical_rules
medical_rules:
  - condition: benh_gan_dung_than_gap_khong
    state: ngay_thang_thuc_khong_xung_khong
    effect: tot_benh_co_the_giai
  - condition: benh_lau_dung_than_gap_khong
    state: ngay_thang_thuc_khong_xung_khong
    effect: xau_cai_trong_bi_kich_ma_thanh_nguy
  - condition: nguyen_than_gap_khong_phat_dong
    state: duoc_thuc_khong_xung_khong
    effect: tang_co_hoi_hoi_phuc
  - condition: ky_than_gap_khong_phat_dong
    state: duoc_thuc_khong_xung_khong
    effect: tang_nguy_co_phat_benh_hung
```

## Case Patterns

| scenario | dung_than | trigger_pattern | interpretation | timing_signal |
| --- | --- | --- | --- | --- |
| xem_cat_hung_suc_khoe_chien_si | the_hao | the_huu_tu_ky_than_quan_quy_am_dong_khac_the_lai_lam_tuan_khong | trước mắt chưa phát đủ, nhưng khi xuất không sẽ ứng bệnh | ngay_xuat_khong_cua_ky_than |
| dieu_don_vi_co_thang_quan_khong | quan_quy | quan_quy_luong_hien_nhung_huu_tu_lai_lam_khong_vong | công danh khó thành vì dụng thần không đủ lực sinh thế | không có mốc xuất không hữu ích |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: xem_cat_hung_suc_khoe_chien_si
    dung_than: the_hao
    trigger_pattern:
      - the_huu_tu
      - ky_than_quan_quy_am_dong_khac_the
      - ky_than_lam_tuan_khong
    interpretation: truoc_mat_chua_phat_du_nhung_khi_xuat_khong_se_ung_benh
    timing_signal:
      - ngay_xuat_khong_cua_ky_than
  - scenario: dieu_don_vi_co_thang_quan_khong
    dung_than: quan_quy
    trigger_pattern:
      - quan_quy_luong_hien
      - huu_tu
      - khong_vong
    interpretation: cong_danh_kho_thanh_vi_dung_than_khong_du_luc_sinh_the
    timing_signal:
      - khong_co_moc_xuat_khong_huu_ich
```

## Principles

- `Không vong` không đồng nghĩa “vô hiệu tuyệt đối”; phải xét cùng `vượng/suy`, `động/tĩnh`, và có được sinh phù hay không.
- Hào `động`, `vượng`, hoặc được `nhật/nguyệt` trợ thì dù không vong vẫn có thể phát dụng.
- Khi đoán ứng kỳ, luôn xét bộ ba `xuất không`, `thực không`, `xung không`.
- Trong bệnh đoán gần và bệnh đoán lâu, cùng một dấu hiệu “thực không” có thể cho kết luận trái chiều.
