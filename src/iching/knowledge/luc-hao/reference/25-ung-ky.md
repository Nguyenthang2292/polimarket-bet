# Ứng Kỳ: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: ung_ky_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 25-ung-ky.md | cut -c1-16
language: vi
domain: iching
topic: ung_ky
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_102_128.md
  direct_from_source:
    - dinh_nghia_ung_ky_qua_khu_va_tuong_lai
    - xa_gan_lay_nam_thang_ngay_gio
    - muoi_chin_quy_luat_ung_ky
    - nhan_manh_phai_xac_dinh_cat_hung_truoc_roi_moi_doan_thoi_gian
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - tom_tat_hoa_19_quy_luat_ung_ky_thanh_rule_table
    - tach_rieng_cac_nhom_tinh_trang_dung_than_nguyen_than_ky_than
    - case_patterns_tieu_bieu_cho_agent
    - dac_le_ung_ky_theo_tung_loai_su_viec
parsing_hint:
  primary_sections:
    - schema
    - definitions
    - timing_scope
    - timing_rules
    - case_patterns
    - principles
  preferred_lookup_keys:
    - rule_id
    - condition
    - trigger_time
    - object
    - scenario
```

## Retrieval Notes

```yaml
# TYPE: retrieval | provenance
# SECTION: retrieval_notes
retrieval_notes:
  verified_from:
    - src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_102_128.md
  recommended_chunk_units:
    - definitions
    - timing_scope
    - timing_rules
    - case_patterns
  retrieval_aliases:
    - ứng kỳ
    - thời gian ứng
    - định thời gian
    - khi nào xảy ra
    - ứng kỳ quá khứ
    - ứng kỳ tương lai
    - 19 quy luật ứng kỳ
  should_link_with:
    - 07-dung-than.md
    - 10-nguyen-than.md
    - 11-ky-than.md
    - 15-khong-vong.md
    - 16-thap-nhi-trang-thai-sinh-diet.md
    - 18-luc-hop.md
    - 09-tien-thoai.md
    - 08-phi-phuc.md
  caution:
    - phai_xac_dinh_cat_hung_truoc_roi_moi_lay_quy_luat_ung_ky
    - khong_duoc_rut_ung_ky_tu_rule_table_nhu_cong_thuc_co_dinh_khong_can_boi_canh
    - cung_mot_rule_nhung_gan_xa_khac_nhau_co_the_lay_nam_thang_ngay_gio_khac_nhau
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - meaning
  - note

timing_scope_fields:
  - scope
  - apply_to
  - granularity

timing_rule_fields:
  - rule_id
  - condition
  - timing_key
  - note

case_pattern_fields:
  - scenario
  - dung_than_state
  - timing_rule
  - resolved_time
  - note

special_case_fields:
  - scenario_type
  - alternate_focus
  - trigger_logic
  - note
```

## Source Boundary

- file này giữ ownership cho `Ứng kỳ` như khung định thời gian xảy ra sự việc sau khi đã luận cát hung.
- mọi quyết định về `Dụng thần`, `Nguyên thần`, `Kị thần`, `tiến thần`, `thoái thần`, `không vong`, `nguyệt phá`, `phục tàng` vẫn thuộc các file chuyên đề tương ứng; file này chỉ điều phối chúng cho mục đích định thời gian.
- khi agent chưa xác định được chiều hướng cát/hung thì không được áp dụng máy móc các rule trong file này.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - ung_ky_definition
    - timing_scope
    - timing_rules_1_to_19
    - case_patterns_ung_ky
  delegates_to:
    - 07-dung-than.md: dung_than_selection
    - 10-nguyen-than.md: nguyen_than
    - 11-ky-than.md: ky_than
    - 15-khong-vong.md: khong_vong
    - 16-thap-nhi-trang-thai-sinh-diet.md: truong_sinh_mo_tuyet
    - 18-luc-hop.md: hop_xung_logic
    - 09-tien-thoai.md: tien_than_thoai_than
    - 08-phi-phuc.md: phuc_than_phi_than
```

## Definitions

| term | meaning | note |
| --- | --- | --- |
| ung_ky | thời điểm phát sinh cát hung của sự việc được dự đoán | có ứng kỳ quá khứ và ứng kỳ tương lai |
| ung_ky_qua_khu | thời điểm việc đã từng xảy ra | như thời gian kết hôn, mắc bệnh, yêu đương |
| ung_ky_tuong_lai | thời điểm việc sẽ xảy ra sau khi đoán | như khi nào khỏi bệnh, đến nơi, có tiền |
| dinh_thoi_gian_gan_xa | việc xa lấy năm tháng, việc gần lấy ngày giờ | phải linh hoạt theo loại câu hỏi |

```yaml
# TYPE: data | definitions
# SECTION: definitions
definitions:
  - term: ung_ky
    meaning: thoi_diem_phat_sinh_cat_hung_cua_su_viec_duoc_du_doan
    note: co_ung_ky_qua_khu_va_ung_ky_tuong_lai
  - term: ung_ky_qua_khu
    meaning: thoi_diem_viec_da_tung_xay_ra
    note: nhu_thoi_gian_ket_hon_mac_benh_yeu_duong
  - term: ung_ky_tuong_lai
    meaning: thoi_diem_viec_se_xay_ra_sau_khi_doan
    note: nhu_khi_nao_khoi_benh_den_noi_co_tien
  - term: dinh_thoi_gian_gan_xa
    meaning: viec_xa_lay_nam_thang_viec_gan_lay_ngay_gio
    note: phai_linh_hoat_theo_loai_cau_hoi
```

## Timing Scope

| scope | apply_to | granularity |
| --- | --- | --- |
| qua_khu | xác định mốc đã xảy ra trước đây | năm, tháng, ngày, giờ tùy vụ việc |
| tuong_lai | xác định mốc sẽ phát sinh | năm, tháng, ngày, giờ tùy độ gần |
| gan | người đến chơi, thư tín, giờ về, hợp đồng gần | ngày, giờ |
| xa | tuổi thọ, bệnh lâu năm, chuyển việc, hôn nhân, xây nhà | năm, tháng |

```yaml
# TYPE: data | timing_scope
# SECTION: timing_scope
timing_scope:
  - scope: qua_khu
    apply_to: xac_dinh_moc_da_xay_ra_truoc_day
    granularity: [nam, thang, ngay, gio]
  - scope: tuong_lai
    apply_to: xac_dinh_moc_se_phat_sinh
    granularity: [nam, thang, ngay, gio]
  - scope: gan
    apply_to: nguoi_den_choi_thu_tin_gio_ve_hop_dong_gan
    granularity: [ngay, gio]
  - scope: xa
    apply_to: tuoi_tho_benh_lau_nam_chuyen_viec_hon_nhan_xay_nha
    granularity: [nam, thang]
```

## Timing Rules

| rule_id | condition | timing_key | note |
| --- | --- | --- | --- |
| 1 | dung_than_yen_tinh | lấy chi của Dụng thần hoặc chi xung Dụng thần | tĩnh thì thường chờ bị kích hoạt |
| 2 | dung_than_phat_dong | lấy chi của Dụng thần hoặc chi hợp Dụng thần | động thì thường chờ được trị hoặc hợp |
| 3 | dung_than_hoac_ky_than_qua_vuong | xét vật cực tắc phản: Dụng thần quá vượng cát thì mộ, hung thì sinh; Kị thần thì ngược lại | phải biết đang đoán cát hay hung |
| 4 | nguyen_than_phat_dong | lấy chi nguyên thần hoặc chi hợp nguyên thần; nếu phá/không thì lấy thực phá, xuất không, xung không, hợp phá | hợp khi nguyên thần là chìa khóa phát việc |
| 5 | ky_than_phat_dong | lấy chi kị thần hoặc chi hợp kị thần | dùng khi kị thần chủ thời điểm hung phát ra |
| 6 | dung_than_huu_tu_gap_tuyet | đoán cát lấy trường sinh hoặc nguyên thần; đoán hung lấy mộ, xung, khắc; cực suy gặp trường sinh cũng có thể hung | rule nhạy, phải đọc theo cát hung thực tế |
| 7 | dung_than_nhap_mo | lấy thời điểm xung mộ hoặc xung Dụng thần | thường dùng cho khỏi bệnh hoặc mở nút bế tắc |
| 8 | dung_than_gap_hop | lấy chi xung Dụng thần hoặc xung hợp Dụng thần | hợp phải chờ xung khai |
| 9 | nguyen_than_hoac_ky_than_dong_gap_hop | lấy chi xung nguyên thần/kị thần hoặc xung hợp chúng | dùng khi lực bị giữ trong thế hợp |
| 10 | dung_than_nguyet_pha | lấy thời điểm hợp Dụng thần, chi của Dụng thần, hoặc tháng sau | thực phá/hợp phá là ý chính |
| 11 | dung_than_ky_than_nguyen_than_khong_vong | lấy chi bản thân hoặc chi xung không | xuất không thường là mốc ứng |
| 12 | dung_than_bi_ky_than_khac_nhung_que_bieu_hien_tot | lấy thời điểm kị thần bị khắc hoặc bị xung | hung thần bị chế thì việc tốt phát |
| 13 | dung_than_hoac_ky_than_dong_hoa_tien | lấy chi biến hào tiến thần hoặc chi hợp tiến thần; nếu có hợp thì chờ xung khai; nếu không/pha thì thêm thực không, hợp phá, thực phá | rule phối với tiến thần |
| 14 | dung_than_hoac_ky_than_hoa_thoai | lấy chi thoái thần tức biến hào, hoặc xung biến hào, hoặc hợp hào động | gặp không phá thì theo logic tiến thần |
| 15 | dung_than_phuc_tang | lấy chi của phục thần, xung phục thần, hoặc xung phi thần | dùng khi Dụng thần chưa lộ |
| 16 | doc_phat | lấy chi của hào độc phát hoặc chi hợp độc phát | chỉ áp dụng khi một hào động thật sự nổi bật |
| 17 | doc_tinh | có khi lấy hào độc tĩnh làm ứng kỳ | là mẫu đối xứng với độc phát |
| 18 | ky_than_tri_the_dong_hoa_ra_luc_than_giong_dung_than | đa phần lấy thế hào và biến hào làm ứng kỳ | thường gặp trong nhà cửa, gặp người, được tài |
| 19 | dung_than_dong_hoa_khong_hoa_pha | đa phần lấy biến hào làm ứng kỳ | hay chờ xuất không hoặc thực phá |

```yaml
# TYPE: data | timing_rules
# SECTION: timing_rules
timing_rules:
  - rule_id: 1
    condition: dung_than_yen_tinh
    timing_key: lay_chi_cua_dung_than_hoac_chi_xung_dung_than
    note: tinh_thi_thuong_cho_bi_kich_hoat
  - rule_id: 2
    condition: dung_than_phat_dong
    timing_key: lay_chi_cua_dung_than_hoac_chi_hop_dung_than
    note: dong_thi_thuong_cho_duoc_tri_hoac_hop
  - rule_id: 3
    condition: dung_than_hoac_ky_than_qua_vuong
    timing_key: dung_than_qua_vuong_cat_lay_mo_hung_lay_sinh_ky_than_thi_nguoc_lai
    note: phai_biet_dang_doan_cat_hay_hung
  - rule_id: 4
    condition: nguyen_than_phat_dong
    timing_key: lay_chi_nguyen_than_hoac_chi_hop_nguyen_than_neu_pha_khong_thi_lay_thuc_pha_xuat_khong_xung_khong_hop_pha
    note: hop_khi_nguyen_than_la_chia_khoa_phat_viec
  - rule_id: 5
    condition: ky_than_phat_dong
    timing_key: lay_chi_ky_than_hoac_chi_hop_ky_than
    note: dung_khi_ky_than_chu_thoi_diem_hung_phat_ra
  - rule_id: 6
    condition: dung_than_huu_tu_gap_tuyet
    timing_key: doan_cat_lay_truong_sinh_hoac_nguyen_than_doan_hung_lay_mo_xung_khac_cuc_suy_gap_truong_sinh_cung_co_the_hung
    note: rule_nhay_phai_doc_theo_cat_hung_thuc_te
  - rule_id: 7
    condition: dung_than_nhap_mo
    timing_key: lay_thoi_diem_xung_mo_hoac_xung_dung_than
    note: thuong_dung_cho_khoi_benh_hoac_mo_nut_be_tac
  - rule_id: 8
    condition: dung_than_gap_hop
    timing_key: lay_chi_xung_dung_than_hoac_xung_hop_dung_than
    note: hop_phai_cho_xung_khai
  - rule_id: 9
    condition: nguyen_than_hoac_ky_than_dong_gap_hop
    timing_key: lay_chi_xung_nguyen_than_ky_than_hoac_xung_hop_chung
    note: dung_khi_luc_bi_giu_trong_the_hop
  - rule_id: 10
    condition: dung_than_nguyet_pha
    timing_key: lay_thoi_diem_hop_dung_than_chi_cua_dung_than_hoac_thang_sau
    note: thuc_pha_hop_pha_la_y_chinh
  - rule_id: 11
    condition: dung_than_ky_than_nguyen_than_khong_vong
    timing_key: lay_chi_ban_than_hoac_chi_xung_khong
    note: xuat_khong_thuong_la_moc_ung
  - rule_id: 12
    condition: dung_than_bi_ky_than_khac_nhung_que_bieu_hien_tot
    timing_key: lay_thoi_diem_ky_than_bi_khac_hoac_bi_xung
    note: hung_than_bi_che_thi_viec_tot_phat
  - rule_id: 13
    condition: dung_than_hoac_ky_than_dong_hoa_tien
    timing_key: lay_chi_bien_hao_tien_than_hoac_chi_hop_tien_than_neu_co_hop_thi_cho_xung_khai_neu_khong_pha_thi_them_thuc_khong_hop_pha_thuc_pha
    note: rule_phoi_voi_tien_than
  - rule_id: 14
    condition: dung_than_hoac_ky_than_hoa_thoai
    timing_key: lay_chi_thoai_than_tuc_bien_hao_hoac_xung_bien_hao_hoac_hop_hao_dong
    note: gap_khong_pha_thi_theo_logic_tien_than
  - rule_id: 15
    condition: dung_than_phuc_tang
    timing_key: lay_chi_cua_phuc_than_xung_phuc_than_hoac_xung_phi_than
    note: dung_khi_dung_than_chua_lo
  - rule_id: 16
    condition: doc_phat
    timing_key: lay_chi_cua_hao_doc_phat_hoac_chi_hop_doc_phat
    note: chi_ap_dung_khi_mot_hao_dong_that_su_noi_bat
  - rule_id: 17
    condition: doc_tinh
    timing_key: co_khi_lay_hao_doc_tinh_lam_ung_ky
    note: la_mau_doi_xung_voi_doc_phat
  - rule_id: 18
    condition: ky_than_tri_the_dong_hoa_ra_luc_than_giong_dung_than
    timing_key: da_phan_lay_the_hao_va_bien_hao_lam_ung_ky
    note: thuong_gap_trong_nha_cua_gap_nguoi_duoc_tai
  - rule_id: 19
    condition: dung_than_dong_hoa_khong_hoa_pha
    timing_key: da_phan_lay_bien_hao_lam_ung_ky
    note: hay_cho_xuat_khong_hoac_thuc_pha
```

## Case Patterns

| scenario | dung_than_state | timing_rule | resolved_time | note |
| --- | --- | --- | --- | --- |
| benh_ong_lao_chet_vi_dung_than_tinh_yeu | dung_than_yen_tinh_va_yeu | 1 | ngày xung Dụng thần | tĩnh yếu sợ xung |
| ban_den_choi | dung_than_luong_hien_lay_hao_dong | 2 | giờ Thân | động gặp trị, thực không thì ứng nhanh |
| thu_tin_den_do_nguyen_than_pha_khong | nguyen_than_phat_dong_nguyet_pha_khong_vong | 4 | ngày Giáp Thìn | xuất không và thực phá |
| vo_sinh_con_khi_tu_ton_huu_tu | dung_than_huu_tu | 6 | tháng Hợi | trường sinh làm mốc cát |
| nguoi_chong_bo_tron_quay_ve | dung_than_phuc_tang | 15 | giờ Hợi ngày Hợi | phục thần lộ ra là ứng |
| xin_cap_nha | ky_than_tri_the_dong_hoa_phu_mau | 18 | tháng Hợi | thế hào và biến hào cho mốc |
| tai_van_gan_co_tien | dung_than_dong_hoa_khong | 19 | ngày Ất Mùi | xuất không thì tài đến |
| benh_bo_dung_than_qua_vuong_hung | dung_than_qua_vuong_phi_than_dong_sinh | 3 | ngày Đinh Mão | Phụ mẫu quá vượng vì nhật nguyệt và phi thần đều sinh; đoán hung lấy trường sinh Dụng thần (Mão) là ứng — vật cực tắc phản |
| xem_tuoi_tho_ky_than_nhap_mo | the_hao_yeu_ky_than_trung_dieu | 3 | năm Mùi | Thế hào bị nhật khắc, hai hào kị thần đều động quá vượng; kị thần quá vượng đoán hung lấy nhập mộ Mùi là ứng |
| benh_bo_ky_than_phat_dong_tri | dung_than_nguyet_pha_nhat_pha_nguyen_than_khong | 5 | ngày Tuất | Dụng thần nguyệt phá nhật phá, nguyên thần không vong; kị thần phát động — ứng ngày kị thần trị (Tuất) |
| chong_di_duong_ve_truong_sinh | dung_than_huu_tu_gap_tuyet | 6 | giờ Hợi ngày Hợi | Quan quỷ (Dụng thần) hưu tù; đoán cát lấy trường sinh Hợi (Mộc sinh tại Hợi) là ứng — về đúng giờ Hợi ngày Hợi |
| dong_nghiep_benh_dung_than_nhap_mo | dung_than_nhap_mo_tai_nhat_va_hao_dong | 7 | năm Mão tháng Sửu | Tử tôn nhập mộ tại nhật và tại hào động Huynh đệ Sửu; ứng năm nhập mộ (Sửu), ứng tháng xung mộ (Mão) |
| chong_benh_nhap_mo_xung_khai | dung_than_nhap_mo_tai_nhat | 7 | ngày Tị | Quan quỷ Hợi Thủy nhập mộ tại nhật Thân; ngày Tị xung Hợi xuất mộ = khỏi bệnh |
| xin_giay_phep_dung_than_dong_hoa_hop | dung_than_dong_hoa_hop | 8 | ngày Ất Sửu | Phụ mẫu động hóa hợp; ngày Tý xung không ứng (tàng khắc); ngày Sửu phương thành xung khai hợp thần = được giấy phép |
| benh_con_ky_than_hop_xung_khai_hung | ky_than_doc_phat_hoa_hop | 9 | ngày Sửu | Kị thần độc phát hóa hợp; ngày Sửu xung khai hợp thần, Dụng thần nhập mộ tại đó = hung phát |
| dut_ngon_tay_nguyet_pha_thuc_pha | dung_than_nguyet_pha | 10 | năm Giáp Tuất | Quan quỷ Tuất thổ bị nguyệt xung phá; năm Giáp Tuất thực phá = ứng đúng năm xảy ra tai nạn |
| con_benh_lau_khong_vong_xuat_khong | dung_than_khong_vong_ky_than_doc_phat | 11 | tháng Ngọ | Tử tôn (Dụng thần) lâm không vong; kị thần Hợi độc phát; tháng Ngọ xuất không liền bị khắc = hung |
| tai_van_ky_than_hoa_mo_bi_xung | dung_than_dong_sinh_the_ky_than_hoa_mo | 12 | giờ Tị và ngày Tuất | Thê tài vượng động sinh thế nhưng hóa mộ; kị thần hóa mộ; giờ Tị xung mộ Dụng thần → có tài; ngày Tuất xung biến hào → cũng có tài |
| vo_chet_ky_than_tien_xuat_khong | ky_than_dong_hoa_tien_than_khong_vong | 13 | ngày Giáp Thìn | Kị thần hóa tiến thần Thìn thổ không vong; ngày Giáp Thìn xuất không = hung phát; Dụng thần nhập mộ cùng ngày |
| me_vo_chet_thoai_than_gap_hop | ky_than_doc_phat_hoa_thoai_gap_hop | 14 | tháng Mão | Tử tôn độc phát hóa thoái Mùi; tháng Mão hợp Tuất (thoái thần) — hợp trói thoái thần, ưu tan → ứng tháng Mão |
| mo_lo_than_doc_phat | dung_than_vuong_doc_phat | 16 | tháng Thìn năm Hợi | Phụ mẫu độc phát tại hào ba; Dụng thần Thê tài vượng tướng; ứng chi hào độc phát (Hợi) = năm Hợi bắt đầu khai thác |
| con_gai_benh_doc_tinh | da_dong_chi_the_tinh | 17 | ngày Dần | Năm hào động, chỉ Thế Ngọ Hỏa tĩnh = độc tĩnh; Hỏa trường sinh tại Dần → ngày Dần khỏi bệnh |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: benh_ong_lao_chet_vi_dung_than_tinh_yeu
    dung_than_state: dung_than_yen_tinh_va_yeu
    timing_rule: 1
    resolved_time: ngay_xung_dung_than
    note: tinh_yeu_so_xung
  - scenario: ban_den_choi
    dung_than_state: dung_than_luong_hien_lay_hao_dong
    timing_rule: 2
    resolved_time: gio_than
    note: dong_gap_tri_thuc_khong_thi_ung_nhanh
  - scenario: thu_tin_den_do_nguyen_than_pha_khong
    dung_than_state: nguyen_than_phat_dong_nguyet_pha_khong_vong
    timing_rule: 4
    resolved_time: ngay_giap_thin
    note: xuat_khong_va_thuc_pha
  - scenario: vo_sinh_con_khi_tu_ton_huu_tu
    dung_than_state: dung_than_huu_tu
    timing_rule: 6
    resolved_time: thang_hoi
    note: truong_sinh_lam_moc_cat
  - scenario: nguoi_chong_bo_tron_quay_ve
    dung_than_state: dung_than_phuc_tang
    timing_rule: 15
    resolved_time: gio_hoi_ngay_hoi
    note: phuc_than_lo_ra_la_ung
  - scenario: xin_cap_nha
    dung_than_state: ky_than_tri_the_dong_hoa_phu_mau
    timing_rule: 18
    resolved_time: thang_hoi
    note: the_hao_va_bien_hao_cho_moc
  - scenario: tai_van_gan_co_tien
    dung_than_state: dung_than_dong_hoa_khong
    timing_rule: 19
    resolved_time: ngay_at_mui
    note: xuat_khong_thi_tai_den
  - scenario: benh_bo_dung_than_qua_vuong_hung
    dung_than_state: dung_than_qua_vuong_phi_than_dong_sinh
    timing_rule: 3
    resolved_time: ngay_dinh_mao
    note: dung_than_qua_vuong_doan_hung_lay_truong_sinh_la_ung_vat_cuc_tac_phan
  - scenario: xem_tuoi_tho_ky_than_nhap_mo
    dung_than_state: the_hao_yeu_ky_than_trung_dieu
    timing_rule: 3
    resolved_time: nam_mui
    note: ky_than_qua_vuong_doan_hung_lay_ky_than_nhap_mo_la_ung
  - scenario: benh_bo_ky_than_phat_dong_tri
    dung_than_state: dung_than_nguyet_pha_nhat_pha_nguyen_than_khong
    timing_rule: 5
    resolved_time: ngay_tuat
    note: ky_than_phat_dong_ung_ngay_ky_than_tri
  - scenario: chong_di_duong_ve_truong_sinh
    dung_than_state: dung_than_huu_tu_gap_tuyet
    timing_rule: 6
    resolved_time: gio_hoi_ngay_hoi
    note: dung_than_huu_tu_doan_cat_lay_truong_sinh_hoi_la_ung_moc_sinh_tai_hoi
  - scenario: dong_nghiep_benh_dung_than_nhap_mo
    dung_than_state: dung_than_nhap_mo_tai_nhat_va_hao_dong
    timing_rule: 7
    resolved_time: nam_mao_thang_suu
    note: ung_nam_nhap_mo_suu_ung_thang_xung_mo_mao
  - scenario: chong_benh_nhap_mo_xung_khai
    dung_than_state: dung_than_nhap_mo_tai_nhat
    timing_rule: 7
    resolved_time: ngay_ti
    note: quan_quy_hoi_nhap_mo_tai_nhat_than_ngay_ti_xung_hoi_xuat_mo_khoi_benh
  - scenario: xin_giay_phep_dung_than_dong_hoa_hop
    dung_than_state: dung_than_dong_hoa_hop
    timing_rule: 8
    resolved_time: ngay_at_suu
    note: phu_mau_dong_hoa_hop_ngay_ty_khong_ung_ngay_suu_phuong_thanh_xung_khai
  - scenario: benh_con_ky_than_hop_xung_khai_hung
    dung_than_state: ky_than_doc_phat_hoa_hop
    timing_rule: 9
    resolved_time: ngay_suu
    note: ky_than_hoa_hop_ngay_suu_xung_khai_hop_than_dung_than_nhap_mo_hung_phat
  - scenario: dut_ngon_tay_nguyet_pha_thuc_pha
    dung_than_state: dung_than_nguyet_pha
    timing_rule: 10
    resolved_time: nam_giap_tuat
    note: quan_quy_tuat_nguyet_pha_nam_giap_tuat_thuc_pha_ung_thoi_diem_tai_nan
  - scenario: con_benh_lau_khong_vong_xuat_khong
    dung_than_state: dung_than_khong_vong_ky_than_doc_phat
    timing_rule: 11
    resolved_time: thang_ngo
    note: tu_ton_khong_vong_xuat_khong_thang_ngo_bi_ky_than_khac_hung
  - scenario: tai_van_ky_than_hoa_mo_bi_xung
    dung_than_state: dung_than_dong_sinh_the_ky_than_hoa_mo
    timing_rule: 12
    resolved_time: gio_ti_va_ngay_tuat
    note: ky_than_bi_xung_mo_dung_than_thoat_mo_co_tai
  - scenario: vo_chet_ky_than_tien_xuat_khong
    dung_than_state: ky_than_dong_hoa_tien_than_khong_vong
    timing_rule: 13
    resolved_time: ngay_giap_thin
    note: tien_than_thin_xuat_khong_hung_phat_dung_than_nhap_mo_cung_ngay
  - scenario: me_vo_chet_thoai_than_gap_hop
    dung_than_state: ky_than_doc_phat_hoa_thoai_gap_hop
    timing_rule: 14
    resolved_time: thang_mao
    note: thoai_than_gap_hop_thang_mao_hop_troi_khong_thoai_duoc_ung_thang_mao
  - scenario: mo_lo_than_doc_phat
    dung_than_state: dung_than_vuong_doc_phat
    timing_rule: 16
    resolved_time: thang_thin_nam_hoi
    note: hao_doc_phat_chi_hoi_ung_khi_hoi_bat_dau_khai_thac
  - scenario: con_gai_benh_doc_tinh
    dung_than_state: da_dong_chi_the_tinh
    timing_rule: 17
    resolved_time: ngay_dan
    note: doc_tinh_ngo_hoa_truong_sinh_tai_dan_ung_ngay_dan
```

## Special Cases

| scenario_type | alternate_focus | trigger_logic | note |
| --- | --- | --- | --- |
| hon_nhan | phu_mau | có trường hợp lấy Phụ mẫu để định ứng kỳ thay vì bám một rule tổng quát | chỉ dùng khi cấu trúc quẻ khiến Phụ mẫu thật sự giữ trục phát việc |
| sinh_con | tu_ton_thai_duong | có thể lấy thai địa hoặc dưỡng địa của hào Tử tôn làm mốc | là ngoại lệ theo loại việc chứ không phải phủ định 19 rule |
| nguoi_di_duong_dung_than_tinh_hop_nhat | dung_than | nếu Dụng thần tĩnh mà hợp nhật thì chính ngày đó có thể ứng | áp dụng khi Dụng thần yên tĩnh hợp với nhật; phân biệt với trường hợp Dụng thần hưu tù lấy trường sinh (xem case chong_di_duong_ve_truong_sinh) |
| nguoi_di_duong_dung_than_nhap_mo_tai_nhat | dung_than | nếu Dụng thần nhập mộ tại nhật thì chính ngày đó cũng có thể ứng | cần đọc cùng bối cảnh người đi đường hoặc thời điểm quay về |

```yaml
# TYPE: data | special_cases
# SECTION: special_cases
special_cases:
  - scenario_type: hon_nhan
    alternate_focus: phu_mau
    trigger_logic: co_truong_hop_lay_phu_mau_de_dinh_ung_ky_thay_vi_bam_mot_rule_tong_quat
    note: chi_dung_khi_cau_truc_que_khien_phu_mau_that_su_giu_truc_phat_viec
  - scenario_type: sinh_con
    alternate_focus: tu_ton_thai_duong
    trigger_logic: co_the_lay_thai_dia_hoac_duong_dia_cua_hao_tu_ton_lam_moc
    note: la_ngoai_le_theo_loai_viec_chu_khong_phai_phu_dinh_muoi_chin_rule
  - scenario_type: nguoi_di_duong_dung_than_tinh_hop_nhat
    alternate_focus: dung_than
    trigger_logic: neu_dung_than_tinh_ma_hop_nhat_thi_chinh_ngay_do_co_the_ung
    note: ap_dung_khi_dung_than_yen_tinh_hop_voi_nhat_phan_biet_voi_dung_than_huu_tu_lay_truong_sinh_xem_case_chong_di_duong_ve_truong_sinh
  - scenario_type: nguoi_di_duong_dung_than_nhap_mo_tai_nhat
    alternate_focus: dung_than
    trigger_logic: neu_dung_than_nhap_mo_tai_nhat_thi_chinh_ngay_do_cung_co_the_ung
    note: can_doc_cung_boi_canh_nguoi_di_duong_hoac_thoi_diem_quay_ve
```

## Principles

- Muốn đoán `ứng kỳ` đúng, trước hết phải đoán đúng `cát hung`.
- `Ứng kỳ` không phải công thức độc lập; nó là tầng định thời gian sau khi chiều hướng sự việc đã rõ.
- Việc gần ưu tiên `ngày/giờ`, việc xa ưu tiên `năm/tháng`.
- Mọi rule đều phải đọc trong bối cảnh `Dụng thần`, `Nguyên thần`, `Kị thần`, `hợp/xung`, `không/phá`, `tiến/thoái`, `phục/phi`.
- Khi nhiều rule cùng đúng, ưu tiên rule bám chặt nhất vào trục tác động thực sự của quẻ.
- Ngoài 19 rule tổng quát, một số loại việc như `hôn nhân`, `sinh con`, `người đi đường` có thể có điểm lấy ứng kỳ riêng.
- Có thể tự sáng tạo rule ứng kỳ nếu đã xác định đúng cơ chế cát hung của quẻ.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: muon_doan_ung_ky_dung_truoc_het_phai_doan_dung_cat_hung
  - id: p2
    rule: ung_ky_khong_phai_cong_thuc_doc_lap_no_la_tang_dinh_thoi_gian_sau_khi_chieu_huong_su_viec_da_ro
  - id: p3
    rule: viec_gan_uu_tien_ngay_gio_viec_xa_uu_tien_nam_thang
  - id: p4
    rule: moi_rule_deu_phai_doc_trong_boi_canh_dung_than_nguyen_than_ky_than_hop_xung_khong_pha_tien_thoai_phuc_phi
  - id: p5
    rule: khi_nhieu_rule_cung_dung_uu_tien_rule_bam_chat_nhat_vao_truc_tac_dong_thuc_su_cua_que
  - id: p6
    rule: ngoai_muoi_chin_rule_tong_quat_mot_so_loai_viec_nhu_hon_nhan_sinh_con_nguoi_di_duong_co_the_co_diem_lay_ung_ky_rieng
  - id: p7
    rule: co_the_tu_sang_tao_rule_ung_ky_neu_da_xac_dinh_dung_co_che_cat_hung_cua_que
```

