# Nhật Thần: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: nhat_than_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 14-nhat-than.md | cut -c1-16
language: vi
domain: iching
topic: nhat_than
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_65_81.md
  direct_from_source:
    - tac_dung_cua_nhat_than
    - am_dong
    - nhat_pha
    - xung_thuc
    - xung_khai_hop_tru
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - group_quy_tac_theo_kieu_tac_dong
    - case_pattern_hoa_vi_du
parsing_hint:
  primary_sections:
    - schema
    - definition
    - core_effects
    - special_actions
    - case_patterns
    - principles
  preferred_lookup_keys:
    - action
    - condition
    - effect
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
    - core_effects
    - am_dong_vs_nhat_pha
    - special_action_notes
    - case_patterns
  retrieval_aliases:
    - nhật thần
    - ám động
    - nhật phá
    - xung thực
    - xung khai
    - hợp trụ
    - thực phá
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md
    - src/iching/knowledge/luc-hao/reference/15-khong-vong.md
    - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md
  caution:
    - muc_5_dieu_kien_am_dong_la_tong_hop_thuan_tien_cho_agent_khong_phai_cach_trinh_bay_nguyen_van_cua_ban_goc
    - khi_truy_hoi_vi_du_mat_tien_can_giu_ca_phan_tuong_duong_tui_ao_duong_di
    - cac_chuong_luc_hop_tam_hop_luc_xung_tam_hinh_trong_pages_82_95_khong_thuoc_ownership_cua_file_nay
```

## Source Boundary

- file này giữ ownership cho `Nhật thần`, `ám động`, `nhật phá`, `xung thực`, `xung khai`, `hợp trụ` ở góc nhìn tác động theo ngày.
- dù `pages_82_95` tiếp tục có ví dụ chạm tới `ám động`, file này không nhận ownership cho các chương sau như `Lục hợp`, `Tam hợp cục`, `Lục xung`, `Tam hình`.
- khi truy hồi các ví dụ động/tĩnh lấy từ `pages_82_95`, agent nên ưu tiên kiểm tra `17-sinh-khac-hao-dong-tinh.md`; khi hỏi về các chương sau, route sang `18-21`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - nhat_than_definition
    - core_effects
    - am_dong_conditions
    - am_dong_vs_nhat_pha
    - special_action_notes
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md: am_dong_case_patterns_tu_pages_82_95
    - src/iching/knowledge/luc-hao/reference/18-luc-hop.md: luc_hop
    - src/iching/knowledge/luc-hao/reference/19-tam-hop-cuc.md: tam_hop_cuc
    - src/iching/knowledge/luc-hao/reference/20-luc-xung.md: luc_xung
    - src/iching/knowledge/luc-hao/reference/21-tam-hinh.md: tam_hinh
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - role
  - scope

effect_rule_fields:
  - action
  - condition
  - effect

case_pattern_fields:
  - scenario
  - dung_than
  - trigger_pattern
  - interpretation
  - outcome
```

## Definition

| term | role | scope |
| --- | --- | --- |
| nhat_than | chúa tể theo ngày của sáu hào | tác động đến tất cả hào và biến hào trong quẻ |
| nguyet_kien | chúa tể theo tháng | chỉ mạnh trong tháng đương lệnh |
| nhat_than_vs_nguyet_kien | nhật mạnh bốn mùa, nguyệt mạnh trong tháng | cần xét đồng thời nhưng không nhập nhằng vai trò |

```yaml
# TYPE: data | definition
# SECTION: nhat_than_definition
definition:
  - term: nhat_than
    role: chua_te_theo_ngay_cua_sau_hao
    scope: tac_dong_den_tat_ca_hao_va_bien_hao_trong_que
  - term: nguyet_kien
    role: chua_te_theo_thang
    scope: chi_manh_trong_thang_duong_lenh
  - term: nhat_than_vs_nguyet_kien
    role: phan_biet_hai_truc_thoi_gian
    scope: nhat_manh_bon_mua_nguyet_manh_trong_thang
```

## Source-Safe Notes

- `nhật thần` là chủ tể của sáu hào theo ngày; khác với `nguyệt kiến`, `nhật thần` có hiệu lực quanh năm, không bị giới hạn trong một tháng.
- hào gặp `nguyệt phá` mà lại được `nhật thần` nhập hào thì gọi là `thực phá`, thường là mốc quan trọng để định ứng kỳ.
- hào `vượng tướng` gặp `nhật xung` có thể thành `ám động`; hào `hưu tù` lại bị `nhật xung` thì thành `nhật phá`.
- hào `vượng tướng phát động` gặp `nhật xung` thì lực động càng mạnh; hào suy yếu bị `nhật khắc` thì xấu đi rất nhanh.

```yaml
# TYPE: notes | source_safe_rules
# SECTION: source_safe_notes
source_safe_notes:
  - rule: nhat_than_bon_mua_deu_vuong
    note: co_quyen_sinh_quyen_sat_quanh_nam
  - rule: thuc_pha
    condition: hao_gap_nguyet_pha_va_nhat_than_nhap_hao
    effect: moc_ung_ky_quan_trong
  - rule: vuong_gap_nhat_xung
    effect: am_dong_hoac_tang_luc_dong
  - rule: huu_tu_gap_nhat_xung
    effect: nhat_pha_tan_luc
```

## Core Effects

| action | condition | effect |
| --- | --- | --- |
| sinh_phu | hao_bi_nguyet_khac_nhung_nhat_sinh | cân lại lực, từ suy thành có chỗ đứng |
| am_dong | hao_tinh_vuong_tuong_bi_nhat_xung | hào tĩnh được kích hoạt ngầm |
| nhat_pha | hao_huu_tu_gap_nhat_xung | tan lực, dễ bị phá thế |
| xung_thuc | hao_tuan_khong_bi_nhat_xung | làm cái không trở thành thực |
| xung_khai | hao_dang_hop_bi_nhat_xung | mở nút thắt, giải hợp |
| hop_tru | hao_dang_xung_gap_nhat_hop | giữ lại, trói lực xung |

```yaml
# TYPE: data | core_effects
# SECTION: core_effects
core_effects:
  - action: sinh_phu
    condition: hao_bi_nguyet_khac_nhung_nhat_sinh
    effect: can_lai_luc_tu_suy_thanh_co_cho_dung
  - action: am_dong
    condition: hao_tinh_vuong_tuong_bi_nhat_xung
    effect: hao_tinh_duoc_kich_hoat_ngam
  - action: nhat_pha
    condition: hao_huu_tu_gap_nhat_xung
    effect: tan_luc_de_bi_pha_the
  - action: xung_thuc
    condition: hao_tuan_khong_bi_nhat_xung
    effect: lam_cai_khong_tro_thanh_thuc
  - action: xung_khai
    condition: hao_dang_hop_bi_nhat_xung
    effect: mo_nut_that_giai_hop
  - action: hop_tru
    condition: hao_dang_xung_gap_nhat_hop
    effect: giu_lai_troi_luc_xung
```

## Am Dong — Điều Kiện Đầy Đủ

Một hào tĩnh được kích hoạt thành ám động khi thỏa MỘT trong 5 điều kiện sau **và** bị nhật xung:

| # | condition | note |
| --- | --- | --- |
| 1 | hao_tinh_lam_nguyet | trùng chi với tháng |
| 2 | hao_tinh_duoc_nguyet_kien_sinh_phu_hoac_ty_hoa | tháng sinh hoặc tỷ hòa |
| 3 | hao_tinh_duoc_hao_dong_trong_que_sinh_tro | được hào động trong quẻ sinh |
| 4 | hao_tinh_cung_nguyet_tuong_hop | hợp với chi tháng |
| 5 | hao_tinh_truong_sinh_tai_nguyet | trường sinh tại chi tháng |

```yaml
# TYPE: data | am_dong_conditions
# SECTION: am_dong_conditions
am_dong_conditions:
  trigger: nhat_xung_vao_hao_tinh_thoa_1_trong_5_dieu_kien
  conditions:
    - id: 1
      condition: hao_tinh_lam_nguyet
    - id: 2
      condition: hao_tinh_duoc_nguyet_kien_sinh_phu_hoac_ty_hoa
    - id: 3
      condition: hao_tinh_duoc_hao_dong_trong_que_sinh_tro
    - id: 4
      condition: hao_tinh_cung_nguyet_tuong_hop
    - id: 5
      condition: hao_tinh_truong_sinh_tai_nguyet
  note: thieu_het_5_dieu_kien_ma_nhat_xung_thi_la_nhat_pha_khong_phai_am_dong
```

## Phân Biệt Ám Động Và Nhật Phá

| tình_huống | điều_kiện | kết_quả | ghi_chú |
| --- | --- | --- | --- |
| am_dong | hao_tinh_con_luc_thoa_1_trong_5_dk + nhat_xung | hào tĩnh được kích hoạt ngầm | có thể hỉ hoặc kị |
| nhat_pha | hao_tinh_huu_tu + bi_nguyet_khac_ton_thuong + nhat_xung | tan lực, phá thế | luôn xấu với dụng thần |

```yaml
# TYPE: data | am_dong_vs_nhat_pha
# SECTION: am_dong_vs_nhat_pha
am_dong_vs_nhat_pha:
  - state: am_dong
    condition: hao_tinh_con_luc_thoa_1_trong_5_dieu_kien_va_nhat_xung
    effect: hao_tinh_kich_hoat_ngam
    valence: co_hi_co_ki
  - state: nhat_pha
    condition: hao_tinh_huu_tu_bi_nguyet_khac_ton_thuong_va_nhat_xung
    effect: tan_luc_pha_the
    valence: luon_xau_voi_dung_than
```

## Special Action Notes

| action | note |
| --- | --- |
| am_dong | chỉ xảy ra khi hào tĩnh còn lực (thỏa 1 trong 5 điều kiện); nếu hưu tù thì là nhật phá |
| nhat_pha | hào tĩnh hưu tù bị nguyệt khắc tổn thương + nhật xung; tốc độ nhanh hơn nguyệt phá |
| xung_thuc | rất quan trọng khi đoán ứng kỳ của hào tuần không |
| sinh_phu_voi_dung_than | như “dệt hoa trên gấm”, càng tốt thêm |
| khac_che_voi_hao_suy | như “tuyết thêm sương”, làm xấu đi nhanh |
| thuc_pha | hào bị nguyệt phá mà gặp nhật nhập hào; nên ưu tiên giữ chung với chunk ứng kỳ |
| tuong_ngoai_vi_du_mat_tien | tài ở hào năm thường ứng đường đi; phụ mẫu lâm nhật xung có thể lấy tượng quần áo, túi áo |

```yaml
# TYPE: data | special_notes
# SECTION: special_action_notes
special_action_notes:
  - action: am_dong
    note: chi_xay_ra_khi_hao_tinh_con_luc_thoa_1_trong_5_dk_neu_huu_tu_thi_la_nhat_pha
  - action: nhat_pha
    note: hao_tinh_huu_tu_bi_nguyet_khac_ton_thuong_them_nhat_xung_toc_do_nhanh_hon_nguyet_pha
  - action: xung_thuc
    note: rat_quan_trong_khi_doan_ung_ky_cua_hao_tuan_khong
  - action: sinh_phu_voi_dung_than
    note: nhu_det_hoa_tren_gam_cang_tot_them
  - action: khac_che_voi_hao_suy
    note: nhu_tuyet_them_suong_lam_xau_di_nhanh
  - action: thuc_pha
    note: hao_bi_nguyet_pha_gap_nhat_nhap_hao_lam_moc_ung_ky
  - action: tuong_ngoai_vi_du_mat_tien
    note: tai_o_hao_nam_ung_duong_di_phu_mau_chu_quan_ao_tui_ao
```

## Case Patterns

| scenario | dung_than | trigger_pattern | interpretation | outcome |
| --- | --- | --- | --- | --- |
| ban_tranh_duoc_khong | the_tai_phuc_tang | dung_than_duoc_nguyet_sinh_nguyen_than_tri_the_bi_nhat_xung_thanh_am_dong | hàng hóa có đường phát ra tiền, tranh bán được | một thời gian sau có người mua |
| mat_tien_o_benh_vien | the_tai | dung_than_duoc_nguyet_tro_nhung_huynh_de_dong_hoa_hoi_dau_sinh_lai_duoc_nhat_tro | kị thần mạnh hơn dần, tiền khó quay lại | thất tài thực sự, khó tìm |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: ban_tranh_duoc_khong
    dung_than: the_tai_phuc_tang
    trigger_pattern:
      - dung_than_duoc_nguyet_sinh
      - nguyen_than_tri_the
      - nguyen_than_tinh_bi_nhat_xung_thanh_am_dong
    interpretation: hang_hoa_co_duong_phat_ra_tien_tranh_ban_duoc
    outcome: mot_thoi_gian_sau_co_nguoi_mua
  - scenario: mat_tien_o_benh_vien
    dung_than: the_tai
    trigger_pattern:
      - dung_than_duoc_nguyet_tro
      - huynh_de_dong
      - bien_hao_hoi_dau_sinh_ky_than
      - ky_than_duoc_nhat_tro
    interpretation: ky_than_manh_hon_dan_tien_kho_quay_lai
    outcome: that_tai_thuc_su_kho_tim
```

## Principles

- `Nhật thần` có thể cứu một hào đang bị nguyệt áp, nhưng cũng có thể kích hoạt hay phá nhanh theo ngày.
- Phân biệt rõ `ám động` với `phát động`: ám động là do nhật xung vào hào tĩnh còn lực (thỏa 1 trong 5 điều kiện).
- Phân biệt `ám động` (hào còn lực + nhật xung) với `nhật phá` (hào hưu tù + bị nguyệt khắc trước + nhật xung).
- Khi hào tuần không gặp nhật xung, phải kiểm tra khả năng `xung thực` trước khi kết luận vô lực.
- Trong đoán thực chiến, `Dụng thần` cần nhật sinh; `Kị thần` và `Cừu thần` nên bị nhật khắc.
