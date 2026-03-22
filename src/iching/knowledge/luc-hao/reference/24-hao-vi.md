# Hào Vị: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: hao_vi_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 24-hao-vi.md | cut -c1-16
language: vi
domain: iching
topic: hao_vi
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_102_128.md
  direct_from_source:
    - tac_dung_cua_hao_vi
    - ham_nghia_so_hao_tu_so_hai_den_hao_sau
    - hao_vi_trong_xem_benh
    - hao_vi_trong_phong_thuy
    - hao_vi_trong_tuong_mao
    - vi_du_truong_hop_truong_bung
    - vi_du_nha_o_vach_tuong_am_uot
    - vi_du_phong_thuy_nha_lon_it_nguoi
    - vi_du_hao_nam_lanh_dao_dong_hoa_thoai
    - vi_du_phu_mau_khong_vong_chu_thu_tuc_giay_to
    - vi_du_ung_la_the_tai_ket_hop_so_hao_doan_vo_benh_o_dui
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - bang_hoa_y_nghia_theo_sau_hao
    - tach_rieng_nhan_vat_co_the_noi_chon_trang_phuc
    - tao_rule_cho_use_case_benh_tuong_mao_phong_thuy
parsing_hint:
  primary_sections:
    - schema
    - definitions
    - line_meanings
    - interpretation_rules
    - case_patterns
    - principles
  preferred_lookup_keys:
    - line
    - line_name
    - body_part
    - place
    - role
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
    - line_meanings
    - interpretation_rules
    - case_patterns
  retrieval_aliases:
    - hào vị
    - sơ hào
    - hào hai
    - hào ba
    - hào bốn
    - hào năm
    - hào sáu
    - bộ vị cơ thể theo hào
    - phong thủy theo hào vị
  should_link_with:
    - 07-dung-than.md
    - 17-sinh-khac-hao-dong-tinh.md
    - 04-luc-than.md
    - 05-luc-than-6-gods.md
  caution:
    - hao_vi_chi_la_truc_rut_tuong_bo_sung_khong_thay_the_dung_than
    - moi_ham_nghia_hao_vi_can_duoc_doc_cung_ngu_hanh_luc_than_luc_than_6_gods_va_sinh_khac
    - khi_xem_benh_phong_thuy_khong_duoc_chot_ket_luan_chi_vi_mot_hao_vi_goi_y
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - meaning
  - note

line_meaning_fields:
  - line
  - line_name
  - human_roles
  - body_parts
  - places
  - clothing

interpretation_rule_fields:
  - use_case
  - method
  - note

case_pattern_fields:
  - scenario
  - dung_than
  - line_focus
  - interpretation
  - outcome
  - caution
```

## Source Boundary

- file này giữ ownership cho `Hào vị` như trục rút tượng từ vị trí 6 hào.
- các nghĩa về `Thế`, `Ứng`, `Dụng thần`, `Lục thân`, `Lục thần` không thuộc ownership của file này; file này chỉ dùng chúng như lớp phối hợp.
- khi cần quyết định cát hung, agent phải ưu tiên quay lại `Dụng thần` và `sinh khắc`, sau đó mới dùng `hào vị` để cụ thể hóa nguyên nhân, vị trí, phương vị, bộ vị.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - hao_vi_semantics
    - six_lines_role_body_place_clothing_map
    - use_cases_benh_tuong_mao_phong_thuy
    - case_patterns_hao_vi
  delegates_to:
    - 07-dung-than.md: dung_than_selection
    - 17-sinh-khac-hao-dong-tinh.md: core_sinh_khac_logic
    - 04-luc-than.md: luc_than_layer
    - 05-luc-than-6-gods.md: luc_than_6_gods_layer
```

## Definitions

| term | meaning | note |
| --- | --- | --- |
| hao_vi | ý nghĩa của vị trí từng hào trong quẻ | dùng để rút nguyên nhân, tính chất, phương vị, bộ vị |
| hao_vi_xem_benh | đem 6 hào như bản đồ cơ thể để đọc bệnh | phối với ngũ hành, lục thân, lục thần |
| hao_vi_xem_phong_thuy | đem 6 hào như bố cục nhà cửa | giúp xác định khu vực hoặc bộ phận nhà |
| hao_vi_xem_tuong_mao | đọc cơ thể hoặc diện mạo từ trên xuống dưới theo hào | dùng như phép quét tầng cơ thể |

```yaml
# TYPE: data | definitions
# SECTION: definitions
definitions:
  - term: hao_vi
    meaning: y_nghia_cua_vi_tri_tung_hao_trong_que
    note: dung_de_rut_nguyen_nhan_tinh_chat_phuong_vi_bo_vi
  - term: hao_vi_xem_benh
    meaning: dem_sau_hao_nhu_ban_do_co_the_de_doc_benh
    note: phoi_voi_ngu_hanh_luc_than_luc_than_6_gods
  - term: hao_vi_xem_phong_thuy
    meaning: dem_sau_hao_nhu_bo_cuc_nha_cua
    note: giup_xac_dinh_khu_vuc_hoac_bo_phan_nha
  - term: hao_vi_xem_tuong_mao
    meaning: doc_co_the_hoac_dien_mao_tu_tren_xuong_duoi_theo_hao
    note: dung_nhu_phep_quet_tang_co_the
```

## Line Meanings

| line | line_name | human_roles | body_parts | places | clothing |
| --- | --- | --- | --- | --- | --- |
| 1 | so_hao | dân chúng, thị dân, học sinh tiểu học, hài tử, nô lệ, viên chức, nhân viên tạm thời, bộ hạ, khoa viên | chân, bệnh phù chân, gót chân, cổ chân, ngón chân | nông thôn, nhà trẻ, giếng nước, nền nhà, cống rãnh, dòng sông, cầu, hàng xóm | giày, bít tất |
| 2 | hao_hai | khoa trưởng, người phụ trách phòng, trưởng phòng, công chức, vợ chồng, thai nhi | chân, đầu gối, hậu môn, bộ phận sinh dục, bàng quang, đại tràng, trực tràng, tử cung, gan mật | thị trấn, cộng đồng, nhà, phòng ở, phòng bếp, viện tử, gian phòng, nhà mẹ đẻ | quần, bao đầu gối, quần đùi |
| 3 | hao_ba | trưởng phòng, phó sảnh trưởng, chủ nhiệm, xưởng trưởng, học sinh trung học, anh chị em | eo, rốn, phần bụng, mông, tỳ vị, gan mật, thận, bàng quang, tử cung | chính phủ, thành phố, thành thị, cửa, giường, phòng ngủ, gian giữa | đồ lót, váy, tạp dề |
| 4 | hao_bon | thị trưởng, sở trưởng, trưởng phòng, trợ lý, nhân sự lãnh đạo, học sinh cấp ba, mẹ, chú, thím, cậu | ngực, lưng, nhũ phòng, tim, tỳ vị, phổi, thận, bả vai | đại môn, cửa sổ, nhà vệ sinh, phòng vệ sinh, thành phố lớn, tỉnh chính phủ, trường trung học | áo, nội y, trang phục, áo lót |
| 5 | hao_nam | thủ tướng, chủ tịch, lãnh đạo, quản lý, cấp trên, gia trưởng, đế vương, nhân khẩu | ngũ quan, cổ, cánh tay, ngực, lưng, tay, phổi, cổ họng, tim, khí quản, thực quản, lồng ngực | con đường, thủ đô, đại học nhất lưu, trung tâm, lữ điếm | áo ngoài, áo ngực, khăn quàng, kính mắt, khẩu trang, trang sức |
| 6 | hao_sau | người nghỉ hưu, lão nhân, tổ tiên, thần, phật, thiên sứ | đầu, tóc, bộ mặt, gương mặt, hai tóc mai, đại não, thần kinh não, đầu lâu, xương đầu, bả vai | nước ngoài, biên cảnh, phương xa, tông miếu, từ đường, lương đống, vách tường, nóc nhà, hàng xóm, mộ tổ | khăn trùm đầu, mũ, khăn cô dâu, đồ trang sức, kẹp tóc |

```yaml
# TYPE: data | line_meanings
# SECTION: line_meanings
line_meanings:
  - line: 1
    line_name: so_hao
    human_roles: [dan_chung, thi_dan, hoc_sinh_tieu_hoc, hai_tu, no_le, vien_chuc, nhan_vien_tam_thoi, bo_ha, khoa_vien]
    body_parts: [chan, benh_phu_chan, got_chan, co_chan, ngon_chan]
    places: [nong_thon, nha_tre, gieng_nuoc, nen_nha, cong_ranh, dong_song, cau, hang_xom]
    clothing: [giay, bit_tat]
  - line: 2
    line_name: hao_hai
    human_roles: [khoa_truong, nguoi_phu_trach_phong, truong_phong, cong_chuc, vo_chong, thai_nhi]
    body_parts: [chan, dau_goi, hau_mon, bo_phan_sinh_duc, bang_quang, dai_trang, truc_trang, tu_cung, gan_mat]
    places: [thi_tran, cong_dong, nha, phong_o, phong_bep, vien_tu, gian_phong, nha_me_de]
    clothing: [quan, bao_dau_goi, quan_dui]
  - line: 3
    line_name: hao_ba
    human_roles: [truong_phong, pho_sanh_truong, chu_nhiem, xuong_truong, hoc_sinh_trung_hoc, anh_chi_em]
    body_parts: [eo, ron, phan_bung, mong, ty_vi, gan_mat, than, bang_quang, tu_cung]
    places: [chinh_phu, thanh_pho, thanh_thi, cua, giuong, phong_ngu, gian_giua]
    clothing: [do_lot, vay, tap_de]
  - line: 4
    line_name: hao_bon
    human_roles: [thi_truong, so_truong, truong_phong, tro_ly, nhan_su_lanh_dao, hoc_sinh_cap_ba, me, chu, thim, cau]
    body_parts: [nguc, lung, nhu_phong, tim, ty_vi, phoi, than, ba_vai]
    places: [dai_mon, cua_so, nha_ve_sinh, phong_ve_sinh, thanh_pho_lon, tinh_chinh_phu, truong_trung_hoc]
    clothing: [ao, noi_y, trang_phuc, ao_lot]
  - line: 5
    line_name: hao_nam
    human_roles: [thu_tuong, chu_tich, lanh_dao, quan_ly, cap_tren, gia_truong, de_vuong, nhan_khau]
    body_parts: [ngu_quan, co, canh_tay, nguc, lung, tay, phoi, co_hong, tim, khi_quan, thuc_quan, long_nguc]
    places: [con_duong, thu_do, dai_hoc_nhat_luu, trung_tam, lu_diem]
    clothing: [ao_ngoai, ao_nguc, khan_quang, kinh_mat, khau_trang, trang_suc]
  - line: 6
    line_name: hao_sau
    human_roles: [nhan_vien_ve_huu, lao_nhan, to_tien, than, phat, thien_su]
    body_parts: [dau, toc, bo_mat, guong_mat, hai_toc_mai, dai_nao, than_kinh_nao, dau_lau, xuong_dau, ba_vai]
    places: [nuoc_ngoai, bien_canh, phuong_xa, tong_mieu, tu_duong, luong_dong, vach_tuong, noc_nha, hang_xom, mo_to]
    clothing: [khan_trum_dau, mu, khan_co_dau, do_trang_suc, kep_toc]
```

## Interpretation Rules

| use_case | method | note |
| --- | --- | --- |
| xem_benh | xem 6 hào như bản đồ cơ thể rồi phối ngũ hành, lục thân, lục thần | dùng để xác định bộ vị và tính chất bệnh |
| xem_tuong_mao | quét từ trên xuống dưới theo hào vị | hữu ích khi muốn rút tượng ngoại hình |
| xem_cuc_bo_co_the | phóng đại một vùng cơ thể thành 6 hào | giúp soi sâu bộ vị đang hỏi |
| xem_phong_thuy | xem 6 hào như bố cục nhà cửa, cửa, tường, phòng, mái | dùng để xác định khu vực nhà có vấn đề |
| xem_nhan_vat_lanh_dao_hang_xom_nguoi_than | dùng hào vị để gán tầng người trong hệ thống | phải phối thêm Thế Ứng và Lục thân |
| xac_dinh_nguyen_nhan_su_viec | lấy hào vị kết hợp lục thần để suy ra nơi phát sinh hoặc bối cảnh | ví dụ hào ba là cửa, hào sáu là vách tường hoặc hàng xóm |

```yaml
# TYPE: data | interpretation_rules
# SECTION: interpretation_rules
interpretation_rules:
  - use_case: xem_benh
    method: xem_sau_hao_nhu_ban_do_co_the_roi_phoi_ngu_hanh_luc_than_luc_than_6_gods
    note: dung_de_xac_dinh_bo_vi_va_tinh_chat_benh
  - use_case: xem_tuong_mao
    method: quet_tu_tren_xuong_duoi_theo_hao_vi
    note: huu_ich_khi_muon_rut_tuong_ngoai_hinh
  - use_case: xem_cuc_bo_co_the
    method: phong_dai_mot_vung_co_the_thanh_sau_hao
    note: giup_soi_sau_bo_vi_dang_hoi
  - use_case: xem_phong_thuy
    method: xem_sau_hao_nhu_bo_cuc_nha_cua_cua_tuong_phong_mai
    note: dung_de_xac_dinh_khu_vuc_nha_co_van_de
  - use_case: xem_nhan_vat_lanh_dao_hang_xom_nguoi_than
    method: dung_hao_vi_de_gan_tang_nguoi_trong_he_thong
    note: phai_phoi_them_the_ung_va_luc_than
  - use_case: xac_dinh_nguyen_nhan_su_viec
    method: lay_hao_vi_ket_hop_luc_than_6_gods_de_suy_ra_noi_phat_sinh_hoac_boi_canh
    note: vi_du_hao_ba_la_cua_hao_sau_la_vach_tuong_hoac_hang_xom
```

## Case Patterns

| scenario | dung_than | line_focus | interpretation | outcome | caution |
| --- | --- | --- | --- | --- | --- |
| truong_bung_do_nhiem_tu_cua | phu_mau | hao_ba | Khôn là bụng, hào ba là bụng/cửa, quỷ mộc lâm Câu Trần chủ sưng | đoán ra bệnh trướng bụng và nguyên nhân liên quan sửa cửa | hào vị chỉ phát huy sau khi xác định trục bệnh từ Dụng thần/nguyên thần |
| phong_thuy_nha_moi_vach_tuong_nghieng_am_uot | phu_mau | hao_sau | hào sáu là vách tường và hàng xóm, lâm Huyền Vũ chủ âm ướt | đoán được vách tường nghiêng ẩm và nguyên nhân từ hàng xóm | cần phối Thanh Long, Huyền Vũ, nhật xung, hồi đầu khắc |
| nha_lon_nhung_trong_it_nguoi | phu_mau | hao_hai_va_hao_nam | hào hai là nhà, hào năm là người; nhà vượng mà hào hai không nhận hào năm sinh do không vong | đoán nhà lớn nhưng trong nhà ít người, trống rỗng | không suy diễn độ lớn chỉ từ hào vị nếu Dụng thần không vượng |
| lanh_dao_doi_tot_nhung_se_roi_di | quan_quy | hao_nam | hào năm là tầng lãnh đạo; quan quỷ tại hào năm động sinh thế rồi hóa thoái | đoán có lãnh đạo chiếu cố nhưng sắp điều chuyển hoặc rời vị trí | phải phân biệt quan quỷ ở đây đại diện công việc hay chức quyền |
| nha_chua_co_so_do_vi_thu_tuc_con_treo | phu_mau | hao_hai_va_the | Phụ mẫu vừa chủ nhà ở vừa chủ thủ tục giấy tờ; lâm không vong thì hồ sơ chưa hoàn tất | đoán nhà đã ở nhưng giấy tờ, sổ đỏ, thủ tục còn dang dở | không dùng pattern này nếu Phụ mẫu không liên hệ trực tiếp câu hỏi về nhà đất |
| mua_nha_con_vuong_no_tai_chinh | phu_mau | the_hao | thế lâm Phụ mẫu nhập mộ tại nhật tài, cho thấy nhà ở bị tiền tài vây khốn | đoán mua nhà phải vay mượn và còn khoản nợ chưa xử lý xong | cần phối nhập mộ, nhật thần và lớp nghĩa tài chứ không chỉ nhìn hào vị |
| vo_benh_o_dui | the_tai | so_hao | sơ hào chủ chân đùi dưới, ứng lâm Thê tài chỉ vợ | đoán đúng vợ có bệnh ở đùi/chân | phải có đối tượng vợ được chốt trước qua Ứng và Thê tài |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: truong_bung_do_nhiem_tu_cua
    dung_than: phu_mau
    line_focus: hao_ba
    interpretation: khon_la_bung_hao_ba_la_bung_cua_quy_moc_lam_cau_tran_chu_sung
    outcome: doan_ra_benh_truong_bung_va_nguyen_nhan_lien_quan_sua_cua
    caution: hao_vi_chi_phat_huy_sau_khi_xac_dinh_truc_benh_tu_dung_than_nguyen_than
  - scenario: phong_thuy_nha_moi_vach_tuong_nghieng_am_uot
    dung_than: phu_mau
    line_focus: hao_sau
    interpretation: hao_sau_la_vach_tuong_va_hang_xom_lam_huyen_vu_chu_am_uot
    outcome: doan_duoc_vach_tuong_nghieng_am_va_nguyen_nhan_tu_hang_xom
    caution: can_phoi_thanh_long_huyen_vu_nhat_xung_hoi_dau_khac
  - scenario: nha_lon_nhung_trong_it_nguoi
    dung_than: phu_mau
    line_focus: hao_hai_va_hao_nam
    interpretation: hao_hai_la_nha_hao_nam_la_nguoi_nha_vuong_ma_hao_hai_khong_nhan_hao_nam_sinh_do_khong_vong
    outcome: doan_nha_lon_nhung_trong_nha_it_nguoi_trong_rong
    caution: khong_suy_dien_do_lon_chi_tu_hao_vi_neu_dung_than_khong_vuong
  - scenario: lanh_dao_doi_tot_nhung_se_roi_di
    dung_than: quan_quy
    line_focus: hao_nam
    interpretation: hao_nam_la_tang_lanh_dao_quan_quy_tai_hao_nam_dong_sinh_the_roi_hoa_thoai
    outcome: doan_co_lanh_dao_chieu_co_nhung_sap_dieu_chuyen_hoac_roi_vi_tri
    caution: phai_phan_biet_quan_quy_o_day_dai_dien_cong_viec_hay_chuc_quyen
  - scenario: nha_chua_co_so_do_vi_thu_tuc_con_treo
    dung_than: phu_mau
    line_focus: hao_hai_va_the
    interpretation: phu_mau_vua_chu_nha_o_vua_chu_thu_tuc_giay_to_lam_khong_vong_thi_ho_so_chua_hoan_tat
    outcome: doan_nha_da_o_nhung_giay_to_so_do_thu_tuc_con_dang_do
    caution: khong_dung_pattern_nay_neu_phu_mau_khong_lien_he_truc_tiep_cau_hoi_ve_nha_dat
  - scenario: mua_nha_con_vuong_no_tai_chinh
    dung_than: phu_mau
    line_focus: the_hao
    interpretation: the_lam_phu_mau_nhap_mo_tai_nhat_tai_cho_thay_nha_o_bi_tien_tai_vay_khon
    outcome: doan_mua_nha_phai_vay_muon_va_con_khoan_no_chua_xu_ly_xong
    caution: can_phoi_nhap_mo_nhat_than_va_lop_nghia_tai_chu_khong_chi_nhin_hao_vi
  - scenario: vo_benh_o_dui
    dung_than: the_tai
    line_focus: so_hao
    interpretation: so_hao_chu_chan_dui_duoi_ung_lam_the_tai_chi_vo
    outcome: doan_dung_vo_co_benh_o_dui_chan
    caution: phai_co_doi_tuong_vo_duoc_chot_truoc_qua_ung_va_the_tai
```

## Principles

- `Hào vị` là trục cực mạnh để rút tượng, nhưng không được lấn vai trò của `Dụng thần`.
- Trong xem bệnh, có thể xem 6 hào như cơ thể; trong phong thủy, có thể xem 6 hào như nhà cửa.
- Mỗi hào vừa có nghĩa người, vừa có nghĩa cơ thể, nơi chốn, và trang phục; cần chọn lớp nghĩa phù hợp với bài toán.
- Khi nhiều nghĩa cùng xuất hiện, phải ưu tiên lớp nghĩa ăn khớp nhất với chủ đề câu hỏi và trục Dụng thần.
- `Hào vị` thường rất mạnh để xác định nguyên nhân cụ thể, vị trí xảy ra, và bộ vị bị ảnh hưởng.
- Không dùng hào vị đơn độc để quyết định cát hung toàn cục.
- Danh sách hàm nghĩa hào vị trên đây là gợi ý tổng hợp, **không phải danh sách đầy đủ**; trong thực tế còn nhiều hàm nghĩa khác — cần linh hoạt ứng dụng thêm tùy bối cảnh quẻ và loại câu hỏi.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: hao_vi_la_truc_cuc_manh_de_rut_tuong_nhung_khong_duoc_lan_vai_tro_cua_dung_than
  - id: p2
    rule: trong_xem_benh_co_the_xem_sau_hao_nhu_co_the_trong_phong_thuy_co_the_xem_sau_hao_nhu_nha_cua
  - id: p3
    rule: moi_hao_vua_co_nghia_nguoi_vua_co_nghia_co_the_noi_chon_va_trang_phuc_can_chon_lop_nghia_phu_hop_voi_bai_toan
  - id: p4
    rule: khi_nhieu_nghia_cung_xuat_hien_phai_uu_tien_lop_nghia_an_khop_nhat_voi_chu_de_cau_hoi_va_truc_dung_than
  - id: p5
    rule: hao_vi_thuong_rat_manh_de_xac_dinh_nguyen_nhan_cu_the_vi_tri_xay_ra_va_bo_vi_bi_anh_huong
  - id: p6
    rule: khong_dung_hao_vi_don_doc_de_quyet_dinh_cat_hung_toan_cuc
  - id: p7
    rule: danh_sach_ham_nghia_hao_vi_la_goi_y_tong_hop_khong_exhaustive_can_linh_hoat_ung_dung_them_theo_boi_canh_que_va_loai_cau_hoi
```

