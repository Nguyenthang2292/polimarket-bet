# Tam Hình: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: tam_hinh_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 21-tam-hinh.md | cut -c1-16
language: vi
domain: iching
topic: tam_hinh
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_82_95.md
  direct_from_source:
    - tam_hinh
    - phan_loai_y_the_vo_le_vo_an_tu_hinh
    - tam_hinh_la_nhe_phai_phu_hoa_dung_than
    - dan_hinh_ti_sinh_trong_mang_hinh
    - thin_ngo_dau_hoi_xuat_hien_tai_nhat_nguyet_co_tac_dung_sinh_tro
    - vi_du_van_quan_tu_gay_hai
    - vi_du_mat_sach_bi_dong_su_giau
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - tach_rieng_shape_groups_va_light_weight_rules
    - case_patterns_hoa_vi_du
parsing_hint:
  primary_sections:
    - schema
    - definitions
    - shape_groups
    - light_weight_rules
    - case_patterns
    - principles
  preferred_lookup_keys:
    - group
    - condition
    - effect
```

## Retrieval Notes

```yaml
# TYPE: retrieval | provenance
# SECTION: retrieval_notes
retrieval_notes:
  verified_from:
    - src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_82_95.md
  recommended_chunk_units:
    - definitions
    - shape_groups
    - light_weight_rules
    - case_patterns
  retrieval_aliases:
    - tam hình
    - ỷ thế hình
    - vô lễ hình
    - vô ân hình
    - tự hình
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md
    - src/iching/knowledge/luc-hao/reference/07-dung-than.md
    - src/iching/knowledge/luc-hao/reference/20-luc-xung.md
  caution:
    - tam_hinh_la_tin_hieu_phu_tro_khong_duoc_dung_mot_minh_de_quyet_cat_hung
    - phai_doc_sau_truc_sinh_khac_dung_than_va_ky_than
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - meaning
  - note

shape_group_fields:
  - group_name
  - members
  - label

light_weight_rule_fields:
  - condition
  - effect
  - note

case_pattern_fields:
  - scenario
  - dung_than
  - trigger_pattern
  - interpretation
  - outcome
```

## Source Boundary

- file này chỉ giữ ownership cho `Tam hình` như tín hiệu phụ và cách nó tham gia hỗ trợ diễn giải.
- toàn bộ quyết định chính vẫn phải quay về trục `Dụng thần`, `Nguyên thần`, `Kị thần`, và `sinh khắc`; vì vậy cần link ngược sang `17` hoặc các file liên quan.
- `Lục xung` và `Tam hình` đều là dấu hiệu va chạm, nhưng `tam hình` nhẹ hơn và không thay thế cho `lục xung`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - shape_groups
    - light_weight_rules
    - case_patterns_tam_hinh
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md: core_sinh_khac_logic
    - src/iching/knowledge/luc-hao/reference/20-luc-xung.md: luc_xung
```

## Definitions

| term | meaning | note |
| --- | --- | --- |
| tam_hinh | các quan hệ hình giữa địa chi | thường mang nghĩa hình khắc, đau đớn, phạm hại |
| y_the_hinh | Dần hình Tị → Tị hình Thân → Thân hình Dần (chu kỳ một chiều) | gọi là hình do ỷ thế |
| vo_le_hinh | ty_mao hình nhau | gọi là hình vô lễ |
| vo_an_hinh | suu_tuat_mui hình nhau | gọi là hình vô ân |
| tu_hinh | thin_ngo_dau_hoi tự hình | có thể mang nghĩa tự gây bất lợi |

```yaml
# TYPE: data | definitions
# SECTION: definitions
definitions:
  - term: tam_hinh
    meaning: cac_quan_he_hinh_giua_dia_chi
    note: thuong_mang_nghia_hinh_khac_dau_don_pham_hai
  - term: y_the_hinh
    meaning: dan_hinh_ti_ti_hinh_than_than_hinh_dan_quan_he_chu_ky_mot_chieu
    note: goi_la_hinh_do_y_the
  - term: vo_le_hinh
    meaning: ty_mao_hinh_nhau
    note: goi_la_hinh_vo_le
  - term: vo_an_hinh
    meaning: suu_tuat_mui_hinh_nhau
    note: goi_la_hinh_vo_an
  - term: tu_hinh
    meaning: thin_ngo_dau_hoi_tu_hinh
    note: co_the_mang_nghia_tu_gay_bat_loi
```

## Shape Groups

| group_name | members | label |
| --- | --- | --- |
| y_the_hinh | dan_ti_than | y_the |
| vo_le_hinh | ty_mao | vo_le |
| vo_an_hinh | suu_tuat_mui | vo_an |
| tu_hinh | thin_ngo_dau_hoi | tu_hinh |

```yaml
# TYPE: data | shape_groups
# SECTION: shape_groups
shape_groups:
  - group_name: y_the_hinh
    members:
      - dan
      - ti
      - than
    label: y_the
  - group_name: vo_le_hinh
    members:
      - ty
      - mao
    label: vo_le
  - group_name: vo_an_hinh
    members:
      - suu
      - tuat
      - mui
    label: vo_an
  - group_name: tu_hinh
    members:
      - thin
      - ngo
      - dau
      - hoi
    label: tu_hinh
```

## Light Weight Rules

| condition | effect | note |
| --- | --- | --- |
| tam_hinh_xuat_hien_nhung_khong_anh_huong_dung_than | chi_nen_xem_la_tin_hieu_phu | khong_duoc_tu_no_quyet_cat_hung |
| dan_hinh_ti | sinh_ben_trong_mang_hinh | quan_he_vua_co_sinh_tro_vua_an_sat_ngam |
| tam_hinh_phu_hoa_ky_than | tang_do_dau_don_pha_hai_hoac_rac_roi | doc_kem_truc_sinh_khac_chinh |
| thin_ngo_dau_hoi_xuat_hien_o_nhat_nguyet | co_tac_dung_sinh_tro_bo_sung_boi_canh | khong_duoc_chi_xem_nhu_hinh_don_thuan |
| tu_hinh_xuat_hien_tren_cac_chi_lien_quan_chu_the | de_nghi_den_hanh_vi_tu_gay_hai | co_the_la_nguoi_trong_cuoc_tu_lam_minh_mat_the |
| huyen_vu_huynh_de_ket_hop_hinh | tang_nghia_am_tham_giau_giem_hai_ngam | huu_ich_cho_bai_toan_do_that_lac_hoac_tieu_nhan |
| tu_hinh_hoa_xuat_chinh_no | chi_tu_hinh_bien_xuat_chinh_chi_do_la_phuc_ngam | phan_lon_luan_khong_tot_tuong_tu_phan_ngam_trong_luc_xung |

```yaml
# TYPE: data | light_weight_rules
# SECTION: light_weight_rules
light_weight_rules:
  - condition: tam_hinh_xuat_hien_nhung_khong_anh_huong_dung_than
    effect: chi_nen_xem_la_tin_hieu_phu
    note: khong_duoc_tu_no_quyet_cat_hung
  - condition: dan_hinh_ti
    effect: sinh_ben_trong_mang_hinh
    note: quan_he_vua_co_sinh_tro_vua_an_sat_ngam
  - condition: tam_hinh_phu_hoa_ky_than
    effect: tang_do_dau_don_pha_hai_hoac_rac_roi
    note: doc_kem_truc_sinh_khac_chinh
  - condition: thin_ngo_dau_hoi_xuat_hien_o_nhat_nguyet
    effect: co_tac_dung_sinh_tro_bo_sung_boi_canh
    note: khong_duoc_chi_xem_nhu_hinh_don_thuan
  - condition: tu_hinh_xuat_hien_tren_cac_chi_lien_quan_chu_the
    effect: de_nghi_den_hanh_vi_tu_gay_hai
    note: co_the_la_nguoi_trong_cuoc_tu_lam_minh_mat_the
  - condition: huyen_vu_huynh_de_ket_hop_hinh
    effect: tang_nghia_am_tham_giau_giem_hai_ngam
    note: huu_ich_cho_bai_toan_do_that_lac_hoac_tieu_nhan
  - condition: tu_hinh_hoa_xuat_chinh_no
    effect: la_phuc_ngam_luan_khong_tot
    note: vi_du_thin_tho_hoa_xuat_thin_tho_la_phuc_ngam_khong_phai_chi_la_tu_hinh_don_thuan
```

## Case Patterns

| scenario | dung_than | trigger_pattern | interpretation | outcome |
| --- | --- | --- | --- | --- |
| van_quan_suy_vi_tu_gay_hai | quan_quy_dau_kim | the_hao_thin_ket_hop_hoi_ngo_dau_va_the_bat_loi_tu_sinh_khac | yeu_to_bat_loi_lon_nhat_den_tu_hanh_vi_tu_tin_va_tu_day_minh_vao_the_xau | mat_chuc_bi_thay_the |
| mat_sach_do_dong_su_giau | phu_mau_ty_thuy | dung_than_nguyet_pha_nhung_duoc_nhat_sinh_va_tri_the_ket_hop_huynh_de_lam_huyen_vu_phat_dong_cung_dung_than_tuong_hinh | do_vat_khong_that_lac_ngau_nhien_ma_bi_nguoi_quen_am_tham_giau_di | tim_lai_sach_o_noi_bi_giau |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: van_quan_suy_vi_tu_gay_hai
    dung_than: quan_quy_dau_kim
    trigger_pattern:
      - quan_quy_huu_tu
      - huynh_de_duoc_sinh_tro_va_hoa_tien_than
      - the_hao_thin_gap_hoi_ngo_dau_tu_hinh
    interpretation: yeu_to_bat_loi_lon_nhat_den_tu_hanh_vi_tu_tin_va_tu_day_minh_vao_the_xau
    outcome: mat_chuc_bi_thay_the
  - scenario: mat_sach_do_dong_su_giau
    dung_than: phu_mau_ty_thuy
    trigger_pattern:
      - dung_than_nguyet_pha_nhung_duoc_nhat_sinh
      - dung_than_tri_the
      - huynh_de_mao_lam_huyen_vu_phat_dong
      - huynh_de_cung_dung_than_tuong_hinh
    interpretation: do_vat_khong_that_lac_ngau_nhien_ma_bi_nguoi_quen_am_tham_giau_di
    outcome: tim_lai_sach_o_noi_bi_giau
```

## Principles

- `Tam hình` chỉ là tín hiệu phụ; trọng tâm luận đoán vẫn là `Dụng thần sinh khắc`.
- Không được dùng `tam hình` một mình để kết luận cát hung.
- `Dần hình Tị` có thể mang ý `sinh bên trong mang hình`, nên không được đọc như một loại va chạm thuần túy.
- Khi `tam hình` phụ họa `Kị thần`, hiệu ứng đau đớn, tổn hại, hoặc rắc rối rõ hơn.
- `Thìn Ngọ Dậu Hợi` nếu xuất hiện trên `nhật/nguyệt` còn có tác dụng `sinh trợ`, cần đọc cùng toàn cục thay vì xem như chỉ có hình.
- `Tự hình` thường đáng chú ý khi nguồn bất lợi đến từ chính người hỏi hoặc chính đối tượng liên quan.
- Với các bài toán thất lạc, nếu `Huynh đệ` lâm `Huyền Vũ` lại còn có `hình`, nên ưu tiên giả thuyết bị người quen giấu hoặc chơi xấu.
