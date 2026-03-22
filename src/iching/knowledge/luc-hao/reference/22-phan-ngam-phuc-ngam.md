# Phản Ngâm, Phục Ngâm: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: phan_ngam_phuc_ngam_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 22-phan-ngam-phuc-ngam.md | cut -c1-16
language: vi
domain: iching
topic: phan_ngam_phuc_ngam
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_96_101.md
  direct_from_source:
    - phan_ngam
    - que_bien_phan_ngam
    - hao_bien_phan_ngam
    - phan_ngam_chu_lap_lai_va_khoi_su_gian_nan
    - phuc_ngam
    - phuc_ngam_chu_tri_tre_noi_tam_thong_kho
    - vi_du_mua_nha_bi_lat_keo_dai
    - vi_du_hon_nhan_kho_thanh
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - tach_rieng_phan_ngam_va_phuc_ngam_thanh_signal_patterns
    - bang_rule_hoa_muc_do_uu_tien
    - case_patterns_chuan_hoa_cho_agent
parsing_hint:
  primary_sections:
    - schema
    - definitions
    - pattern_types
    - interpretation_rules
    - case_patterns
    - principles
  preferred_lookup_keys:
    - pattern
    - trigger
    - effect
    - caution
```

## Retrieval Notes

```yaml
# TYPE: retrieval | provenance
# SECTION: retrieval_notes
retrieval_notes:
  verified_from:
    - src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_96_101.md
  recommended_chunk_units:
    - definitions
    - pattern_types
    - interpretation_rules
    - case_patterns
  retrieval_aliases:
    - phản ngâm
    - phục ngâm
    - quẻ biến phản ngâm
    - hào biến phản ngâm
    - nội phản ngâm
    - ngoại phản ngâm
    - nội phục ngâm
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/07-dung-than.md
    - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md
    - src/iching/knowledge/luc-hao/reference/20-luc-xung.md
    - src/iching/knowledge/luc-hao/reference/21-tam-hinh.md
  caution:
    - phan_ngam_va_phuc_ngam_la_tin_hieu_manh_nhung_khong_thay_the_truc_dung_than
    - phan_ngam_thuong_xau_nhung_khong_duoc_suy_dien_tuyet_doi_vi_van_co_truong_hop_ket_qua_cuoi_cung_tot
    - phuc_ngam_nhan_manh_su_tri_tre_va_noi_tam_bi_don_nen_can_doc_kem_suy_vuong_cua_dung_than
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - meaning
  - note

pattern_type_fields:
  - pattern
  - trigger
  - effect
  - note

interpretation_rule_fields:
  - condition
  - priority
  - interpretation
  - caution

case_pattern_fields:
  - scenario
  - dung_than
  - trigger_pattern
  - interpretation
  - outcome
  - caution
```

## Source Boundary

- file này giữ ownership cho `Phản ngâm` và `Phục ngâm` như các mẫu diễn giải chuyên đề.
- `Phản ngâm` ở đây được hiểu ở nghĩa chương riêng: quẻ biến phản ngâm, hào biến phản ngâm, và các hệ quả diễn giải; không thay thế file `20-luc-xung.md` vốn giữ khung `lục xung` tổng quát.
- `Phục ngâm` ở đây là mẫu "hào động biến ra chính nó", không gộp sang `tam_hinh` dù đôi khi có biểu hiện tự trói buộc tương tự.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - phan_ngam_as_special_pattern
    - phuc_ngam_as_special_pattern
    - interpretation_rules_phan_phuc_ngam
    - case_patterns_phan_phuc_ngam
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/07-dung-than.md: dung_than_selection
    - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md: core_sinh_khac_logic
    - src/iching/knowledge/luc-hao/reference/20-luc-xung.md: luc_xung_general_context
```

## Definitions

| term | meaning | note |
| --- | --- | --- |
| phan_ngam | trạng thái biến ra đối xung hoặc cấu trúc phản xung mạnh | ứng nghiệm cao, không nên xem nhẹ |
| que_bien_phan_ngam | quẻ chủ biến thành quẻ đối xung phản ngâm | là lớp phản ngâm ở cấp toàn quẻ |
| hao_bien_phan_ngam | hào động và hào biến có quan hệ đối xung | có thể xảy ra ở nội quái, ngoại quái, hoặc cả hai |
| phuc_ngam | hào động biến ra đúng hào giống với hào động | chủ trì trệ, dằn vặt, tiến triển chậm |

```yaml
# TYPE: data | definitions
# SECTION: definitions
definitions:
  - term: phan_ngam
    meaning: trang_thai_bien_ra_doi_xung_hoac_cau_truc_phan_xung_manh
    note: ung_nghiem_cao_khong_nen_xem_nhe
  - term: que_bien_phan_ngam
    meaning: que_chu_bien_thanh_que_doi_xung_phan_ngam
    note: la_lop_phan_ngam_o_cap_toan_que
  - term: hao_bien_phan_ngam
    meaning: hao_dong_va_hao_bien_co_quan_he_doi_xung
    note: co_the_xay_ra_o_noi_quai_ngoai_quai_hoac_ca_hai
  - term: phuc_ngam
    meaning: hao_dong_bien_ra_dung_hao_giong_voi_hao_dong
    note: chu_tri_tre_dan_vat_tien_trien_cham
```

## Pattern Types

| pattern | trigger | effect | note |
| --- | --- | --- | --- |
| que_bien_phan_ngam | quẻ chủ và quẻ biến tạo thành thế phản ngâm toàn cục | sự việc lặp đi lặp lại, khó một bước thành công | nếu không kèm hào biến phản ngâm thì vẫn ứng nghiệm rất cao |
| hao_bien_phan_ngam | hào động và biến hào đối xung nhau | quá trình tự va đập, đổi ý, đảo chiều, trắc trở giữa chừng | có thể nội phản, ngoại phản, hoặc cả hai |
| noi_phan_ngam | phản ngâm tập trung ở nội quái | chuyện gần thân, nội bộ, giao dịch đang vào tay dễ đảo chiều | thường thấy ở phần diễn biến cụ thể, tâm thế, hậu trường |
| ngoai_phan_ngam | phản ngâm tập trung ở ngoại quái | đối phương, ngoại cảnh, cấp trên, môi trường bên ngoài gây lật ngược | cần đọc mạnh ở phía ứng hoặc ngoại cảnh |
| phuc_ngam_toan_cuc | hào động biến ra nguyên trạng hoặc cấu trúc phục điệp mạnh | trì trệ, bế tắc, nỗi khổ kéo dài, ít đột phá | cát hung cuối cùng vẫn phải do Dụng thần quyết định |
| noi_phuc_ngam | phục ngâm xuất hiện ở nội quái | nội tâm bị dồn nén, ý định khó triển khai | hay đi cùng cảm giác bí bách, không thông |

```yaml
# TYPE: data | pattern_types
# SECTION: pattern_types
pattern_types:
  - pattern: que_bien_phan_ngam
    trigger: que_chu_va_que_bien_tao_thanh_the_phan_ngam_toan_cuc
    effect: su_viec_lap_di_lap_lai_kho_mot_buoc_thanh_cong
    note: neu_khong_kem_hao_bien_phan_ngam_thi_van_ung_nghiem_rat_cao
  - pattern: hao_bien_phan_ngam
    trigger: hao_dong_va_bien_hao_doi_xung_nhau
    effect: qua_trinh_tu_va_dap_doi_y_dao_chieu_trac_tro_giua_chung
    note: co_the_noi_phan_ngoai_phan_hoac_ca_hai
  - pattern: noi_phan_ngam
    trigger: phan_ngam_tap_trung_o_noi_quai
    effect: chuyen_gan_than_noi_bo_giao_dich_dang_vao_tay_de_dao_chieu
    note: thuong_thay_o_phan_dien_bien_cu_the_tam_the_hau_truong
  - pattern: ngoai_phan_ngam
    trigger: phan_ngam_tap_trung_o_ngoai_quai
    effect: doi_phuong_ngoai_canh_cap_tren_hoac_moi_truong_ben_ngoai_gay_lat_nguoc
    note: can_doc_manh_o_phia_ung_hoac_ngoai_canh
  - pattern: phuc_ngam_toan_cuc
    trigger: hao_dong_bien_ra_nguyen_trang_hoac_cau_truc_phuc_diep_manh
    effect: tri_tre_be_tac_noi_kho_keo_dai_it_dot_pha
    note: cat_hung_cuoi_cung_van_phai_do_dung_than_quyet_dinh
  - pattern: noi_phuc_ngam
    trigger: phuc_ngam_xuat_hien_o_noi_quai
    effect: noi_tam_bi_don_nen_y_dinh_kho_trien_khai
    note: hay_di_cung_cam_giac_bi_bach_khong_thong
```

## Interpretation Rules

| condition | priority | interpretation | caution |
| --- | --- | --- | --- |
| co_phan_ngam | high | ưu tiên đọc là tiến trình quanh co, lặp lại, phát sinh trở mặt hoặc đổi ý | không kết luận hung tuyệt đối trước khi xem Dụng thần |
| que_bien_phan_ngam_khong_kem_hao_bien_phan_ngam | high | mẫu toàn quẻ đã đủ mạnh để xem là tín hiệu ứng nghiệm cao | vẫn phải xác định chuyện xấu ở khâu nào qua Thế/Ứng và Dụng thần |
| hao_bien_phan_ngam_len_dung_than | critical | chính sự việc hỏi bị phản xung, dễ có đảo chiều hoặc bị mắc lại giữa đường | phải xem thêm ai sinh khắc, ai giữ chìa khóa diễn biến |
| phan_ngam_len_ung_hao | medium | đối phương đổi ý, lật kèo, không nhất quán | phù hợp bài toán giao dịch, hợp tác, hôn nhân |
| phuc_ngam_kem_dung_than_suy_yeu | critical | cơ hội ít, tiến triển chậm, cảm giác bất lực kéo dài | hay đi cùng nội tâm đau khổ hoặc bế tắc lâu năm |
| phuc_ngam_nhung_dung_than_van_con_khi | medium | chuyện không hẳn hỏng, nhưng bị trì hoãn và khó đi thẳng | kết luận cần đặt trọng tâm ở suy vượng Dụng thần |
| phuc_ngam_xuat_hien_trong_bai_toan_tinh_cam_hon_nhan | medium | duyên đến chậm, lòng nặng nề, khó quyết hoặc khó thành | tránh overfit thành cô độc tuyệt đối nếu còn mốc trợ lực khác |

```yaml
# TYPE: data | interpretation_rules
# SECTION: interpretation_rules
interpretation_rules:
  - condition: co_phan_ngam
    priority: high
    interpretation: uu_tien_doc_la_tien_trinh_quanh_co_lap_lai_phat_sinh_tro_mat_hoac_doi_y
    caution: khong_ket_luan_hung_tuyet_doi_truoc_khi_xem_dung_than
  - condition: que_bien_phan_ngam_khong_kem_hao_bien_phan_ngam
    priority: high
    interpretation: mau_toan_que_da_du_manh_de_xem_la_tin_hieu_ung_nghiem_cao
    caution: van_phai_xac_dinh_chuyen_xau_o_khau_nao_qua_the_ung_va_dung_than
  - condition: hao_bien_phan_ngam_len_dung_than
    priority: critical
    interpretation: chinh_su_viec_hoi_bi_phan_xung_de_co_dao_chieu_hoac_mac_lai_giua_duong
    caution: phai_xem_them_ai_sinh_khac_ai_giu_chia_khoa_dien_bien
  - condition: phan_ngam_len_ung_hao
    priority: medium
    interpretation: doi_phuong_doi_y_lat_keo_khong_nhat_quan
    caution: phu_hop_bai_toan_giao_dich_hop_tac_hon_nhan
  - condition: phuc_ngam_kem_dung_than_suy_yeu
    priority: critical
    interpretation: co_hoi_it_tien_trien_cham_cam_giac_bat_luc_keo_dai
    caution: hay_di_cung_noi_tam_dau_kho_hoac_be_tac_lau_nam
  - condition: phuc_ngam_nhung_dung_than_van_con_khi
    priority: medium
    interpretation: chuyen_khong_han_hong_nhung_bi_tri_hoan_va_kho_di_thang
    caution: ket_luan_can_dat_trong_tam_o_suy_vuong_dung_than
  - condition: phuc_ngam_xuat_hien_trong_bai_toan_tinh_cam_hon_nhan
    priority: medium
    interpretation: duyen_den_cham_long_nang_ne_kho_quyet_hoac_kho_thanh
    caution: tranh_overfit_thanh_co_doc_tuyet_doi_neu_con_moc_tro_luc_khac
```

## Case Patterns

| scenario | dung_than | trigger_pattern | interpretation | outcome | caution |
| --- | --- | --- | --- | --- | --- |
| mua_nha_bi_lat_keo_dai | phu_mau | dung_than_tri_the_duoc_sinh_nhung_noi_phan_ngam | nhà vẫn có khả năng mua được nhưng đối phương đổi ý, giao dịch lặp lại, tiền và nhà bị kéo mắc | cuối cùng vẫn đòi lại được sau nhiều lần trắc trở | phản ngâm không phủ định hoàn toàn kết quả cuối cùng |
| hon_nhan_kho_thanh_lau_nam | quan_quy | quan_quy_yeu_lam_khong_va_noi_phuc_ngam | cơ hội hôn nhân ít, tâm trạng nặng nề, khó gặp duyên tốt | kéo dài tình trạng cô đơn, chậm kết hôn | phải đọc cùng không vong, nguyệt hợp, sinh khắc rồi mới kết luận |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: mua_nha_bi_lat_keo_dai
    dung_than: phu_mau
    trigger_pattern: dung_than_tri_the_duoc_sinh_nhung_noi_phan_ngam
    interpretation: nha_van_co_kha_nang_mua_duoc_nhung_doi_phuong_doi_y_giao_dich_lap_lai_tien_va_nha_bi_keo_mac
    outcome: cuoi_cung_van_doi_lai_duoc_sau_nhieu_lan_trac_tro
    caution: phan_ngam_khong_phu_dinh_hoan_toan_ket_qua_cuoi_cung
  - scenario: hon_nhan_kho_thanh_lau_nam
    dung_than: quan_quy
    trigger_pattern: quan_quy_yeu_lam_khong_va_noi_phuc_ngam
    interpretation: co_hoi_hon_nhan_it_tam_trang_nang_ne_kho_gap_duyen_tot
    outcome: keo_dai_tinh_trang_co_don_cham_ket_hon
    caution: phai_doc_cung_khong_vong_nguyet_hop_sinh_khac_roi_moi_ket_luan
```

## Principles

- `Phản ngâm` là tín hiệu mạnh về sự việc bị va ngược, lặp đi lặp lại, không đi một mạch.
- `Phản ngâm` phần nhiều chủ bất thuận, nhưng vẫn có trường hợp kết cục cuối cùng tốt sau quá trình vòng vèo.
- `Phục ngâm` thiên về trì trệ, nén chặt, thống khổ nội tâm, tiến chậm hơn là đảo chiều liên tục.
- Khi `Phục ngâm` và `Phản ngâm` xuất hiện, trục quyết định chính vẫn là `Dụng thần` mạnh hay yếu.
- Nếu pattern rơi ngay vào `Dụng thần`, `Thế`, `Ứng`, phải tăng trọng số diễn giải.
- Không dùng riêng `Phản ngâm` hay `Phục ngâm` để phán cát hung tuyệt đối.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: phan_ngam_la_tin_hieu_manh_ve_su_viec_bi_va_nguoc_lap_di_lap_lai_khong_di_mot_mach
  - id: p2
    rule: phan_ngam_phan_nhieu_chu_bat_thuan_nhung_van_co_truong_hop_ket_cuc_cuoi_cung_tot_sau_qua_trinh_vong_veo
  - id: p3
    rule: phuc_ngam_thien_ve_tri_tre_nen_chat_thong_kho_noi_tam_tien_cham_hon_la_dao_chieu_lien_tuc
  - id: p4
    rule: khi_phuc_ngam_va_phan_ngam_xuat_hien_truc_quyet_dinh_chinh_van_la_dung_than_manh_hay_yeu
  - id: p5
    rule: neu_pattern_roi_ngay_vao_dung_than_the_ung_phai_tang_trong_so_dien_giai
  - id: p6
    rule: khong_dung_rieng_phan_ngam_hay_phuc_ngam_de_phan_cat_hung_tuyet_doi
```
