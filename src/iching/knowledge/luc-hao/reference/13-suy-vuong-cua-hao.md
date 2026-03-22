# Suy Vượng Của Hào: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: suy_vuong_cua_hao_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 13-suy-vuong-cua-hao.md | cut -c1-16
language: vi
domain: iching
topic: suy_vuong_cua_hao
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_65_81.md
  direct_from_source:
    - suy_vuong_cua_hao
    - nguyet_kien
    - nguyet_pha
    - thuc_pha_hop_pha
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - bang_hoa_quy_tac_theo_tung_cum_khai_niem
    - rut_gon_vi_du_thanh_case_patterns
parsing_hint:
  primary_sections:
    - schema
    - core_concept
    - tiet_khi_month_rules
    - nguyet_pha_rules
    - timing_rules
    - case_patterns
    - principles
  preferred_lookup_keys:
    - rule
    - state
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
    - core_concept
    - tiet_khi_month_rules
    - monthly_authority_rules
    - nguyet_pha_rules
    - timing_rules
    - case_patterns
  retrieval_aliases:
    - suy vượng của hào
    - nguyệt kiến
    - nguyệt phá
    - thực phá
    - hợp phá
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/14-nhat-than.md
    - src/iching/knowledge/luc-hao/reference/15-khong-vong.md
  caution:
    - phan_biet_noi_dung_truc_tiep_tu_ban_goc_voi_phan_case_pattern_da_duoc_chuan_hoa
    - khi_truy_hoi_ung_ky_can_giu_nguyen_bo_ba_nguyet_pha_thuc_pha_hop_pha
```

## Source Boundary

File này sở hữu toàn bộ quy tắc vượng suy hào theo nguyệt kiến, nguyệt phá và timing ứng nghiệm. Đây là file hub cho mọi đánh giá lực lượng hào trong quẻ.

```yaml
# TYPE: metadata | source_boundary
owns:
  - vuong_suy_monthly_rules
  - nguyet_pha_rules
  - timing_rules_for_vuong_suy
  - case_patterns_vuong_suy
delegates_to:
  14-nhat-than.md: nhat_than_daily_authority
  15-khong-vong.md: khong_vong_assessment
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
calendar_rule_fields:
  - start_tiet
  - month_branch
  - note

monthly_rule_fields:
  - rule
  - condition
  - effect

month_break_fields:
  - month_branch
  - breaks_branch

timing_rule_fields:
  - trigger
  - meaning
  - timing_bias

case_pattern_fields:
  - scenario
  - dung_than
  - trigger_pattern
  - interpretation
  - timing_signal
```

## Core Concept

- suy_vuong_cua_hao: cường nhược của từng hào do `nhật thần`, `nguyệt kiến`, và `hào động/biến hào` cùng quyết định.
- nguyet_kien: quyền lực của tháng, là nền cương lĩnh để xét hào nào được nâng đỡ hay bị áp chế.
- trong_quan_sat_thuc_chien: cái gì có lợi cho `Dụng thần` thì cần nguyệt giúp, cái gì gây hại cho `Dụng thần` thì cần nguyệt chế.

## Source-Safe Notes

- `nhật thần` và `nguyệt kiến` có thể sinh khắc mọi `hào` và `biến hào` trong quẻ; các hào trong quẻ không tác động ngược lại `nhật thần` hay `nguyệt kiến`.
- `nguyệt kiến` là đề cương của toàn quẻ trong phạm vi một tháng; trước khi kết luận cát hung phải nhìn `nguyệt` trước rồi mới phối hợp `nhật` và `hào động`.
- nếu trong quẻ có `biến hào` khắc chế `hào động`, có thể dùng `nguyệt kiến` để chế `biến hào`; nếu có `hào động` khắc `hào tĩnh`, có thể dùng `nguyệt kiến` để chế `hào động`.
- nếu `Dụng thần` bị `phi thần` ngăn mà `phục thần` chưa lộ, phải kiểm tra khả năng `nguyệt kiến` xung khắc `phi thần` hoặc sinh trợ `phục thần`.

```yaml
# TYPE: notes | source_safe_rules
# SECTION: source_safe_notes
source_safe_notes:
  - rule: nhat_nguyet_co_quyen_sinh_khac_toan_que
    note: hao_trong_que_khong_tac_dong_nguoc_len_nhat_nguyet
  - rule: nguyet_kien_la_de_cuong_thang
    note: uu_tien_doc_nguyet_truoc_khi_doc_cac_hao
  - rule: nguyet_co_the_che_bien_hao_hoac_hao_dong
    note: dung_khi_can_bao_ve_dung_than_khoi_luc_khac_trong_que
  - rule: phi_than_phuc_than_can_doc_cung_nguyet
    note: kiem_tra_xung_phi_than_va_sinh_phuc_than_de_xac_dinh_lo_dung
```

## Đối Chiếu Dương Lịch Với Tháng Địa Chi

| duong_lich_thang | month_branch |
| --- | --- |
| 1 | suu |
| 2 | dan |
| 3 | mao |
| 4 | thin |
| 5 | ti |
| 6 | ngo |
| 7 | mui |
| 8 | than |
| 9 | dau |
| 10 | tuat |
| 11 | hoi |
| 12 | ty |

```yaml
# TYPE: data | solar_month_to_branch
# SECTION: solar_month_to_branch
solar_month_to_branch:
  - duong_lich_thang: 1
    month_branch: suu
  - duong_lich_thang: 2
    month_branch: dan
  - duong_lich_thang: 3
    month_branch: mao
  - duong_lich_thang: 4
    month_branch: thin
  - duong_lich_thang: 5
    month_branch: ti
  - duong_lich_thang: 6
    month_branch: ngo
  - duong_lich_thang: 7
    month_branch: mui
  - duong_lich_thang: 8
    month_branch: than
  - duong_lich_thang: 9
    month_branch: dau
  - duong_lich_thang: 10
    month_branch: tuat
  - duong_lich_thang: 11
    month_branch: hoi
  - duong_lich_thang: 12
    month_branch: ty
note: day_chi_la_tuong_quan_xap_xi_theo_tiet_khi_thuc_te_phai_dua_vao_tiet_khi_chinh_xac_khong_phai_am_duong_lich
```

## Tiết Khí Và Tháng Trong Lục Hào

| start_tiet | month_branch | note |
| --- | --- | --- |
| lap_xuan | dan | Mốc bắt đầu tháng Dần. |
| kinh_trap | mao | Mốc bắt đầu tháng Mão. |
| thanh_minh | thin | Mốc bắt đầu tháng Thìn. |
| lap_ha | ti | Mốc bắt đầu tháng Tị. |
| mang_chung | ngo | Mốc bắt đầu tháng Ngọ. |
| tieu_thu | mui | Mốc bắt đầu tháng Mùi. |
| lap_thu | than | Mốc bắt đầu tháng Thân. |
| bach_lo | dau | Mốc bắt đầu tháng Dậu. |
| han_lo | tuat | Mốc bắt đầu tháng Tuất. |
| lap_dong | hoi | Mốc bắt đầu tháng Hợi. |
| dai_tuyet | ty | Mốc bắt đầu tháng Tý. |
| tieu_han | suu | Mốc bắt đầu tháng Sửu. |

```yaml
# TYPE: data | calendar_rules
# SECTION: tiet_khi_month_rules
tiet_khi_month_rules:
  - start_tiet: lap_xuan
    month_branch: dan
    note: "Thang trong Luc hao tinh theo Tiet khi, khong tinh theo am lich thong thuong."
  - start_tiet: kinh_trap
    month_branch: mao
    note: "Qua mot khoanh khac giao Tiet la da sang thang moi."
  - start_tiet: thanh_minh
    month_branch: thin
    note: "Moc giao Tiet can phan dinh ro, khong duoc nham lan."
  - start_tiet: lap_ha
    month_branch: ti
    note: "Tiep tuc chu ky 12 thang theo tiet."
  - start_tiet: mang_chung
    month_branch: ngo
    note: "Thang Luc hao la thang theo khi, khong phai thang so duong lich."
  - start_tiet: tieu_thu
    month_branch: mui
    note: "Dung de xac dinh nguyet kien dung."
  - start_tiet: lap_thu
    month_branch: than
    note: "Moc chuyen sang than."
  - start_tiet: bach_lo
    month_branch: dau
    note: "Moc chuyen sang dau."
  - start_tiet: han_lo
    month_branch: tuat
    note: "Moc chuyen sang tuat."
  - start_tiet: lap_dong
    month_branch: hoi
    note: "Moc chuyen sang hoi."
  - start_tiet: dai_tuyet
    month_branch: ty
    note: "Moc chuyen sang ty."
  - start_tiet: tieu_han
    month_branch: suu
    note: "Moc chuyen sang suu."
```

## Monthly Authority Rules

| rule | condition | effect |
| --- | --- | --- |
| nguyet_kien_la_de_cuong | xet_suy_vuong_toan_que | ưu tiên nhìn nguyệt trước khi kết luận lực hào |
| hao_suy_gap_nguyet_sinh | dung_than_hoac_hao_can_tro | được phù trợ, từ yếu chuyển có rễ |
| hao_vuong_gap_nguyet_xung_khac_hinh | hao_da_co_luc | nguyệt có thể tiết giảm hoặc phá thế |
| hao_gap_nguyet_hop | hop_vuong | luận là tăng lực, dễ thành thế vượng |
| dung_than_phuc_tang_bi_che | nguyet_xung_khac_phi_than_hoac_sinh_phuc_than | giúp phục thần có cơ hội lộ dụng |

```yaml
# TYPE: data | monthly_rules
# SECTION: monthly_authority_rules
monthly_authority_rules:
  - rule: nguyet_kien_la_de_cuong
    condition: xet_suy_vuong_toan_que
    effect: uu_tien_nhin_nguyet_truoc_khi_ket_luan_luc_hao
  - rule: hao_suy_gap_nguyet_sinh
    condition: dung_than_hoac_hao_can_tro
    effect: duoc_phu_tro_tu_yeu_chuyen_co_re
  - rule: hao_vuong_gap_nguyet_xung_khac_hinh
    condition: hao_da_co_luc
    effect: nguyet_co_the_tiet_giam_hoac_pha_the
  - rule: hao_gap_nguyet_hop
    condition: hop_vuong
    effect: luan_la_tang_luc_de_thanh_the_vuong
  - rule: dung_than_phuc_tang_bi_che
    condition: nguyet_xung_khac_phi_than_hoac_sinh_phuc_than
    effect: giup_phuc_than_co_co_hoi_lo_dung
```

## Nguyệt Phá

| month_branch | breaks_branch |
| --- | --- |
| dan | than |
| mao | dau |
| thin | tuat |
| ti | hoi |
| ngo | ty |
| mui | suu |
| than | dan |
| dau | mao |
| tuat | thin |
| hoi | ti |
| ty | ngo |
| suu | mui |

```yaml
# TYPE: data | month_break_pairs
# SECTION: nguyet_pha_pairs
nguyet_pha_pairs:
  - month_branch: dan
    breaks_branch: than
  - month_branch: mao
    breaks_branch: dau
  - month_branch: thin
    breaks_branch: tuat
  - month_branch: ti
    breaks_branch: hoi
  - month_branch: ngo
    breaks_branch: ty
  - month_branch: mui
    breaks_branch: suu
  - month_branch: than
    breaks_branch: dan
  - month_branch: dau
    breaks_branch: mao
  - month_branch: tuat
    breaks_branch: thin
  - month_branch: hoi
    breaks_branch: ti
  - month_branch: ty
    breaks_branch: ngo
  - month_branch: suu
    breaks_branch: mui
```

## Rules For Nguyệt Phá

| rule | condition | effect |
| --- | --- | --- |
| dung_than_bi_nguyet_pha | hao_huu_tu_bat_dong_hoac_lai_gap_tuyet_mo | xấu, lực mục tiêu suy rõ |
| ky_than_bi_nguyet_pha | ky_than_mat_luc | tốt, tác nhân gây hại giảm |
| nguyet_pha_nhung_vuong_dong | duoc_sinh_phu_hoac_tu_than_phat_dong | vẫn còn lực, không được xem là phế hoàn toàn |
| het_thang_khong_con_nguyet_pha | qua_ky_nguyet_hien_tai | tính chất phá của tháng hiện tại mất hiệu lực |

```yaml
# TYPE: data | nguyet_pha_rules
# SECTION: nguyet_pha_rules
nguyet_pha_rules:
  - rule: dung_than_bi_nguyet_pha
    condition: hao_huu_tu_bat_dong_hoac_lai_gap_tuyet_mo
    effect: xau_luc_muc_tieu_suy_ro
  - rule: ky_than_bi_nguyet_pha
    condition: ky_than_mat_luc
    effect: tot_tac_nhan_gay_hai_giam
  - rule: nguyet_pha_nhung_vuong_dong
    condition: duoc_sinh_phu_hoac_tu_than_phat_dong
    effect: van_con_luc_khong_duoc_xem_la_phe_hoan_toan
  - rule: het_thang_khong_con_nguyet_pha
    condition: qua_ky_nguyet_hien_tai
    effect: tinh_chat_pha_cua_thang_hien_tai_mat_hieu_luc
```

## Timing Rules

| trigger | meaning | timing_bias |
| --- | --- | --- |
| thuc_pha | ngày hoặc tháng trùng chi với hào đang bị nguyệt phá | gần thì ứng ngày, xa thì ứng tháng/năm |
| hop_pha | ngày hoặc tháng hợp với chi bị phá | thường dùng để chốt thời điểm chuyển trạng thái |
| sang_thang_khong_con_pha | ra khỏi tháng hiện tại | dấu mốc phục lực tự nhiên |

```yaml
# TYPE: data | timing_rules
# SECTION: timing_rules
timing_rules:
  - trigger: thuc_pha
    meaning: ngay_hoac_thang_trung_chi_voi_hao_dang_bi_nguyet_pha
    timing_bias: gan_ung_ngay_xa_ung_thang_nam
  - trigger: hop_pha
    meaning: ngay_hoac_thang_hop_voi_chi_bi_pha
    timing_bias: dung_de_chot_thoi_diem_chuyen_trang_thai
  - trigger: sang_thang_khong_con_pha
    meaning: ra_khoi_thang_hien_tai
    timing_bias: dau_moc_phuc_luc_tu_nhien
```

## Case Patterns

| scenario | dung_than | trigger_pattern | interpretation | timing_signal |
| --- | --- | --- | --- | --- |
| benh_bung_cua_vo | the_tai | hoi_thuy_nguyet_pha_nhung_dong_hoa_hoi_dau_sinh_va_duoc_tu_ton_am_dong_tro | nguyệt phá nhưng chưa phế dụng, bệnh có đường lui | sang_thang_khong_pha_va_xung_khong_tao_thuc |
| hon_nhan_ly_di | the_tai_tri_the | dung_than_tuan_khong_lai_nguyet_pha_huynh_de_dong_hoa_tien_than | hình tượng chia lìa mạnh, hôn nhân khó giữ | nam_thuc_pha_cua_dung_than |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: benh_bung_cua_vo
    dung_than: the_tai
    trigger_pattern:
      - hoi_thuy_nguyet_pha
      - dong_hoa_hoi_dau_sinh
      - tu_ton_am_dong_sinh_tro
    interpretation: nguyet_pha_nhung_chua_phe_dung_benh_co_duong_lui
    timing_signal:
      - sang_thang_khong_pha
      - xung_khong_tao_thuc
  - scenario: hon_nhan_ly_di
    dung_than: the_tai_tri_the
    trigger_pattern:
      - dung_than_tuan_khong
      - dung_than_nguyet_pha
      - huynh_de_dong_hoa_tien_than
    interpretation: hinh_tuong_chia_lia_manh_hon_nhan_kho_giu
    timing_signal:
      - nam_thuc_pha_cua_dung_than
```

## Principles

- Luôn xác định tháng theo `tiết khí`, không theo tháng âm lịch/dương lịch thông thường.
- `Nguyệt kiến` là khung lực nền; không được bỏ qua khi chỉ nhìn hào động.
- `Nguyệt phá` không đồng nghĩa tuyệt đối vô lực; nếu hào còn vượng hoặc được sinh trợ thì vẫn phát tác.
- Khi luận ứng kỳ của nguyệt phá, ưu tiên `thực phá`, `hợp phá`, và mốc đổi tháng.
