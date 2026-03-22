# Tam Hợp Cục: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: tam_hop_cuc_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 19-tam-hop-cuc.md | cut -c1-16
language: vi
domain: iching
topic: tam_hop_cuc
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_82_95.md
  direct_from_source:
    - tam_hop_cuc
    - ham_nghia_cong_dong_cung_mot_cho_tro_giup_hop_tac_tu_tap
    - dieu_kien_thanh_cuc
    - hai_hao_dong_mot_hao_la_chi_giua_cuc_co_the_muon_nhat_nguyet_thanh_cuc
    - nua_cuc_thieu_mot_doi_dung
    - tuan_khong_pha_nhap_mo_anh_huong_thanh_cuc
    - vi_du_hon_nhan_khong_ly_hon
    - vi_du_tinh_cam_cho_ngay_hoi_chia_tay
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - bang_hoa_bo_tu_tam_hop
    - tach_rieng_formation_rules_va_timing_rules
    - case_patterns_hoa_vi_du
parsing_hint:
  primary_sections:
    - schema
    - definitions
    - group_table
    - formation_rules
    - timing_rules
    - case_patterns
    - principles
  preferred_lookup_keys:
    - group
    - trigger
    - effect
    - timing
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
    - group_table
    - formation_rules
    - timing_rules
    - case_patterns
  retrieval_aliases:
    - tam hợp cục
    - nửa cục
    - thiếu một đợi dụng
    - điền thực
    - hợp cục
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md
    - src/iching/knowledge/luc-hao/reference/15-khong-vong.md
    - src/iching/knowledge/luc-hao/reference/18-luc-hop.md
  caution:
    - chi_nhat_nguyet_hao_dong_bien_hao_va_am_dong_moi_duoc_tinh_vao_hop_cuc
    - khong_nham_lan_tam_hop_cuc_voi_quan_he_luc_hop_tung_cap
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - meaning
  - note

group_fields:
  - group_name
  - branches
  - element

formation_rule_fields:
  - trigger
  - condition
  - effect

timing_rule_fields:
  - trigger
  - blocking_state
  - release_condition

case_pattern_fields:
  - scenario
  - dung_than
  - trigger_pattern
  - interpretation
  - outcome
```

## Source Boundary

- file này chỉ giữ ownership cho `Tam hợp cục`, `nửa cục`, và logic ứng kỳ khi hợp cục thiếu hoặc bị chặn.
- các phần `lục hợp` không lặp lại ở đây; nếu chỉ là quan hệ cặp chi, ưu tiên route sang `18-luc-hop.md`.
- nếu truy hồi cần `điền thực`, `tuần không`, hoặc `nguyệt phá`, agent nên nối sang `15-khong-vong.md` và `13-suy-vuong-cua-hao.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - four_tam_hop_groups
    - formation_rules
    - nua_cuc_va_thieu_mot_doi_dung
    - timing_rules_cho_hop_cuc
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/15-khong-vong.md: dien_thuc_xuat_khong
    - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md: nguyet_pha_va_vuong_suy
```

## Definitions

| term | meaning | note |
| --- | --- | --- |
| tam_hop_cuc | ba địa chi thuộc trường sinh, đế vượng, mộ khố cùng hợp thành thế | lực lớn hơn một hào đơn, còn mang nghĩa cộng đồng, cùng một chỗ, trợ giúp, hợp tác, tụ tập |
| nua_cuc | mới có hai chi của một cục, trong đó phải có chi giữa cục | có thể chờ đủ chi thứ ba để phát ứng |
| thieu_mot_doi_dung | cục còn thiếu một chi nên chờ ngày/tháng bổ đủ | thường dùng để đoán ứng kỳ |
| dien_thuc | hào bị không hoặc phá được lấp đầy để cục thành | cần truy hồi cùng yếu tố thời điểm |

```yaml
# TYPE: data | definitions
# SECTION: definitions
definitions:
  - term: tam_hop_cuc
    meaning: ba_dia_chi_thuoc_truong_sinh_de_vuong_mo_kho_cung_hop_thanh_the
    note: luc_lon_hon_mot_hao_don_va_con_mang_nghia_cong_dong_cung_mot_cho_tro_giup_hop_tac_tu_tap
  - term: nua_cuc
    meaning: moi_co_hai_chi_cua_mot_cuc
    note: trong_do_phai_co_chi_giua_cuc
  - term: thieu_mot_doi_dung
    meaning: cuc_con_thieu_mot_chi_nen_cho_ngay_thang_bo_du
    note: dung_de_doan_ung_ky
  - term: dien_thuc
    meaning: hao_bi_khong_hoac_pha_duoc_lap_day_de_cuc_thanh
    note: can_doc_cung_yeu_to_thoi_diem
```

## Four Tam Hop Groups

| group_name | branches | element |
| --- | --- | --- |
| than_ty_thin | than_ty_thin | thuy |
| ti_dau_suu | ti_dau_suu | kim |
| dan_ngo_tuat | dan_ngo_tuat | hoa |
| hoi_mao_mui | hoi_mao_mui | moc |

```yaml
# TYPE: data | group_table
# SECTION: group_table
group_table:
  - group_name: than_ty_thin
    branches:
      - than
      - ty
      - thin
    element: thuy
  - group_name: ti_dau_suu
    branches:
      - ti
      - dau
      - suu
    element: kim
  - group_name: dan_ngo_tuat
    branches:
      - dan
      - ngo
      - tuat
    element: hoa
  - group_name: hoi_mao_mui
    branches:
      - hoi
      - mao
      - mui
    element: moc
```

## Formation Rules

| trigger | condition | effect |
| --- | --- | --- |
| thanh_cuc_day_du | nhat_nguyet_hao_dong_bien_hao_hoac_am_dong_hop_du_3_chi | tao_luc_the_lon_hon_hao_don_va_mang_nghia_tu_hop_ho_tro |
| muon_nhat_nguyet_thanh_cuc | trong_que_co_hai_hao_dong_va_mot_hao_la_chi_giua_cuc | co_the_muon_nhat_hoac_nguyet_bo_du_de_hop_cuc |
| nua_cuc | chi_co_2_chi_va_mot_trong_do_la_chi_giua_cuc | van_tao_the_cho_ung_ky_khi_chi_thu_3_xuat_hien |
| hao_tinh_khong_tham_du | chi_la_hao_tinh_khong_co_dong_luc | khong_duoc_tinh_vao_hop_cuc |
| hop_cuc_sinh_dung_than | the_cuc_sinh_hoac_tro_dung_than | tang_kha_nang_giu_the_tot_hoac_hoa_giai_xung_dot |
| hop_cuc_tro_ky_than | the_cuc_sinh_ky_than | lam_the_bat_loi_tich_luy_manh_hon |

```yaml
# TYPE: data | formation_rules
# SECTION: formation_rules
formation_rules:
  - trigger: thanh_cuc_day_du
    condition: nhat_nguyet_hao_dong_bien_hao_hoac_am_dong_hop_du_3_chi
    effect: tao_luc_the_lon_hon_hao_don_va_mang_nghia_tu_hop_ho_tro
  - trigger: muon_nhat_nguyet_thanh_cuc
    condition: trong_que_co_hai_hao_dong_va_mot_hao_la_chi_giua_cuc
    effect: co_the_muon_nhat_hoac_nguyet_bo_du_de_hop_cuc
  - trigger: nua_cuc
    condition: chi_co_2_chi_va_mot_trong_do_la_chi_giua_cuc
    effect: van_tao_the_cho_ung_ky_khi_chi_thu_3_xuat_hien
  - trigger: hao_tinh_khong_tham_du
    condition: chi_la_hao_tinh_khong_co_dong_luc
    effect: khong_duoc_tinh_vao_hop_cuc
  - trigger: hop_cuc_sinh_dung_than
    condition: the_cuc_sinh_hoac_tro_dung_than
    effect: tang_kha_nang_giu_the_tot_hoac_hoa_giai_xung_dot
  - trigger: hop_cuc_tro_ky_than
    condition: the_cuc_sinh_ky_than
    effect: lam_the_bat_loi_tich_luy_manh_hon
```

## Timing Rules

| trigger | blocking_state | release_condition |
| --- | --- | --- |
| thieu_mot_doi_dung | cục còn thiếu một chi | chờ ngày/tháng của chi còn thiếu |
| mot_hao_tuan_khong | chi_thuoc_cuc_dang_khong | cho_den_khi_dien_thuc_xuat_khong |
| mot_hao_gap_pha | chi_thuoc_cuc_bi_pha | cho_den_khi_thuc_pha_hoac_het_thang_pha |
| mot_hao_nhap_mo | chi_thuoc_cuc_dang_nhap_mo | cho_ngay_thang_xung_khai_mo |

```yaml
# TYPE: data | timing_rules
# SECTION: timing_rules
timing_rules:
  - trigger: thieu_mot_doi_dung
    blocking_state: cuc_con_thieu_mot_chi
    release_condition: cho_ngay_thang_cua_chi_con_thieu
  - trigger: mot_hao_tuan_khong
    blocking_state: chi_thuoc_cuc_dang_khong
    release_condition: cho_den_khi_dien_thuc_xuat_khong
  - trigger: mot_hao_gap_pha
    blocking_state: chi_thuoc_cuc_bi_pha
    release_condition: cho_den_khi_thuc_pha_hoac_het_thang_pha
  - trigger: mot_hao_nhap_mo
    blocking_state: chi_thuoc_cuc_dang_nhap_mo
    release_condition: cho_ngay_thang_xung_khai_mo
```

## Case Patterns

| scenario | dung_than | trigger_pattern | interpretation | outcome |
| --- | --- | --- | --- | --- |
| y_dinh_ly_hon_nhung_khong_thanh | quan_quy_hoi_thuy | tu_ton_dong_muon_ly_hon_nhung_ti_dau_suu_tam_hop_sinh_dung_than | hop_cuc_tro_dung_than_lam_the_hon_nhan_cu_kho_bi_cat_dut | khong_ly_hon_tiep_tuc_song_voi_chong |
| tinh_cam_cho_ngay_hoi_chia_tay | the_tai_mui_tho | huynh_de_mao_dong_bat_loi_cho_tinh_cam_the_tai_mui_cung_huynh_de_tao_nua_cuc | nua_cuc_cho_du_chi_roi_moi_phat_ung | den_ngay_hoi_thi_ban_gai_de_nghi_chia_tay |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: y_dinh_ly_hon_nhung_khong_thanh
    dung_than: quan_quy_hoi_thuy
    trigger_pattern:
      - tu_ton_dong_muon_cat_dut_hon_nhan
      - bien_hao_hop_tru_ky_than
      - ti_dau_suu_tam_hop_sinh_dung_than
    interpretation: hop_cuc_tro_dung_than_lam_the_hon_nhan_cu_kho_bi_cat_dut
    outcome: khong_ly_hon_tiep_tuc_song_voi_chong
  - scenario: tinh_cam_cho_ngay_hoi_chia_tay
    dung_than: the_tai_mui_tho
    trigger_pattern:
      - huynh_de_mao_dong_bat_loi_cho_tinh_cam
      - the_tai_mui_hoi_mao_tao_nua_cuc
      - cho_chi_hoi_bo_du_cuc
    interpretation: nua_cuc_tich_luy_the_bat_loi_va_cho_den_luc_du_chi_roi_moi_phat_ung
    outcome: den_ngay_hoi_thi_ban_gai_de_nghi_chia_tay
```

## Principles

- `Tam hợp cục` là thế cục, không phải chỉ là quan hệ cặp; lực của nó lớn hơn nhiều so với một hào đơn.
- Ngoài lực thế, `Tam hợp cục` còn mang các nghĩa `cộng đồng`, `cùng một chỗ`, `trợ giúp`, `hợp tác`, `tụ tập`.
- Chỉ `nhật`, `nguyệt`, `hào động`, `biến hào`, và `ám động` mới tham gia hợp cục; `hào tĩnh` không được tính.
- Nếu trong quẻ có `hai hào động` mà một hào là `chi giữa cục`, có thể mượn `nhật/nguyệt` để hợp cục.
- `Nửa cục` không vô nghĩa; nó thường là tín hiệu chờ thời điểm đủ chi để phát ứng.
- Khi một chi trong cục bị `tuần không`, `phá`, hoặc `nhập mộ`, phải truy hồi thêm điều kiện giải chặn trước khi kết luận cục đã thành.
- Nếu `Tam hợp cục` sinh `Dụng thần`, nó có thể giữ thế tốt rất mạnh; nếu sinh `Kị thần`, sức phá cũng tăng tương ứng.
