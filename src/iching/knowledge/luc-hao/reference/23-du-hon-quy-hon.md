# Du Hồn, Quy Hồn: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: du_hon_quy_hon_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 23-du-hon-quy-hon.md | cut -c1-16
language: vi
domain: iching
topic: du_hon_quy_hon
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_96_101.md
  direct_from_source:
    - du_hon_que
    - du_hon_khong_tu_quyet_cat_hung
    - du_hon_chu_bat_on_than_tam_huong_ngoai_tach_roi
    - quy_hon_que
    - quy_hon_chu_on_dinh_bao_thu_quy_gia
    - quy_hon_khong_tu_quyet_cat_hung
    - vi_du_benh_tieu_chay_chay_mau_mui
    - vi_du_mat_viec_do_cap_tren_bien_dong
    - vi_du_xin_visa_khong_duoc
    - vi_du_chuyen_cong_tac_khong_thanh
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - bang_hoa_du_hon_quy_hon_hexagram_lists
    - rule_hoa_trang_thai_tam_ly_va_huong_van_dong
    - case_patterns_chuan_hoa_cho_agent
parsing_hint:
  primary_sections:
    - schema
    - definitions
    - hexagram_lists
    - interpretation_rules
    - case_patterns
    - principles
  preferred_lookup_keys:
    - pattern
    - hexagram_name
    - effect
    - scenario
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
    - du_hon_hexagram_list
    - quy_hon_hexagram_list
    - interpretation_rules
    - case_patterns
  retrieval_aliases:
    - du hồn
    - quy hồn
    - quẻ du hồn
    - quẻ quy hồn
    - tâm thần không yên
    - quy hồn không xuất gia
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/03-bat-quai.md
    - src/iching/knowledge/luc-hao/reference/06-the-ung.md
    - src/iching/knowledge/luc-hao/reference/07-dung-than.md
    - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md
  caution:
    - du_hon_va_quy_hon_khong_duoc_dung_doc_lap_de_quyet_cat_hung_thanh_bai
    - vai_tro_chinh_cua_hai_loai_que_la_phu_hoa_dung_than_va_bo_sung_tin_tuc
    - can_tranh_bien_nhan_vi_tri_trong_cung_thanh_ket_luan_tuyet_doi_neu_dung_than_noi_len_dieu_nguoc_lai
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - meaning
  - note

hexagram_fields:
  - hexagram_name
  - label
  - group

interpretation_rule_fields:
  - condition
  - effect
  - note

case_pattern_fields:
  - scenario
  - dung_than
  - trigger_pattern
  - interpretation
  - outcome
  - caution
```

## Source Boundary

- file này giữ ownership cho ý nghĩa diễn giải của `Du hồn` và `Quy hồn`.
- vị trí `quẻ thứ bảy / quẻ cuối cung` ở cấp hệ thống cung quẻ đã được giữ ở `03-bat-quai.md`; file này chỉ dùng lại để phục vụ diễn giải.
- quy tắc an `Thế/Ứng` của `du_hon` và `quy_hon` vẫn thuộc `06-the-ung.md`, không lặp lại ở đây ngoài việc cross-link.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - du_hon_quy_hon_meaning
    - du_hon_hexagram_list
    - quy_hon_hexagram_list
    - case_patterns_du_hon_quy_hon
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/03-bat-quai.md: cung_positions_and_hexagram_codes
    - src/iching/knowledge/luc-hao/reference/06-the-ung.md: the_ung_positions
    - src/iching/knowledge/luc-hao/reference/07-dung-than.md: dung_than_selection
```

## Definitions

| term | meaning | note |
| --- | --- | --- |
| du_hon | quẻ thứ bảy trong mỗi cung | thiên về bất ổn, hướng ra ngoài, tâm thần không yên |
| quy_hon | quẻ thứ tám trong mỗi cung | thiên về quay về, yên ổn, bảo thủ, khó rời nơi cũ |
| du_hon_phu_hoa | dùng Du hồn để bổ sung thông tin trạng thái | không dùng một mình để quyết thành bại |
| quy_hon_phu_hoa | dùng Quy hồn để bổ sung xu hướng quay lại hoặc không ra ngoài | phải kết hợp Dụng thần cát hung |

```yaml
# TYPE: data | definitions
# SECTION: definitions
definitions:
  - term: du_hon
    meaning: que_thu_bay_trong_moi_cung
    note: thien_ve_bat_on_huong_ra_ngoai_tam_than_khong_yen
  - term: quy_hon
    meaning: que_thu_tam_trong_moi_cung
    note: thien_ve_quay_ve_yen_on_bao_thu_kho_roi_noi_cu
  - term: du_hon_phu_hoa
    meaning: dung_du_hon_de_bo_sung_thong_tin_trang_thai
    note: khong_dung_mot_minh_de_quyet_thanh_bai
  - term: quy_hon_phu_hoa
    meaning: dung_quy_hon_de_bo_sung_xu_huong_quay_lai_hoac_khong_ra_ngoai
    note: phai_ket_hop_dung_than_cat_hung
```

## Du Hồn Hexagram List

| hexagram_name | label | group |
| --- | --- | --- |
| hoa_dia_tan | Hỏa Địa Tấn | du_hon |
| thuy_thien_nhu | Thủy Thiên Nhu | du_hon |
| trach_phong_dai_qua | Trạch Phong Đại Quá | du_hon |
| son_loi_di | Sơn Lôi Di | du_hon |
| dia_hoa_minh_di | Địa Hỏa Minh Di | du_hon |
| thien_thuy_tung | Thiên Thủy Tụng | du_hon |
| phong_trach_trung_phu | Phong Trạch Trung Phu | du_hon |
| loi_son_tieu_qua | Lôi Sơn Tiểu Quá | du_hon |

```yaml
# TYPE: data | hexagram_list
# SECTION: du_hon_hexagram_list
du_hon_hexagram_list:
  - hexagram_name: hoa_dia_tan
    label: Hỏa Địa Tấn
    group: du_hon
  - hexagram_name: thuy_thien_nhu
    label: Thủy Thiên Nhu
    group: du_hon
  - hexagram_name: trach_phong_dai_qua
    label: Trạch Phong Đại Quá
    group: du_hon
  - hexagram_name: son_loi_di
    label: Sơn Lôi Di
    group: du_hon
  - hexagram_name: dia_hoa_minh_di
    label: Địa Hỏa Minh Di
    group: du_hon
  - hexagram_name: thien_thuy_tung
    label: Thiên Thủy Tụng
    group: du_hon
  - hexagram_name: phong_trach_trung_phu
    label: Phong Trạch Trung Phu
    group: du_hon
  - hexagram_name: loi_son_tieu_qua
    label: Lôi Sơn Tiểu Quá
    group: du_hon
```

## Quy Hồn Hexagram List

| hexagram_name | label | group |
| --- | --- | --- |
| hoa_thien_dai_huu | Hỏa Thiên Đại Hữu | quy_hon |
| thuy_dia_ty | Thủy Địa Tỉ | quy_hon |
| trach_loi_tuy | Trạch Lôi Tùy | quy_hon |
| son_phong_co | Sơn Phong Cổ | quy_hon |
| dia_thuy_su | Địa Thủy Sư | quy_hon |
| thien_hoa_dong_nhan | Thiên Hỏa Đồng Nhân | quy_hon |
| phong_son_tiem | Phong Sơn Tiệm | quy_hon |
| loi_trach_quy_muoi | Lôi Trạch Quy Muội | quy_hon |

```yaml
# TYPE: data | hexagram_list
# SECTION: quy_hon_hexagram_list
quy_hon_hexagram_list:
  - hexagram_name: hoa_thien_dai_huu
    label: Hỏa Thiên Đại Hữu
    group: quy_hon
  - hexagram_name: thuy_dia_ty
    label: Thủy Địa Tỉ
    group: quy_hon
  - hexagram_name: trach_loi_tuy
    label: Trạch Lôi Tùy
    group: quy_hon
  - hexagram_name: son_phong_co
    label: Sơn Phong Cổ
    group: quy_hon
  - hexagram_name: dia_thuy_su
    label: Địa Thủy Sư
    group: quy_hon
  - hexagram_name: thien_hoa_dong_nhan
    label: Thiên Hỏa Đồng Nhân
    group: quy_hon
  - hexagram_name: phong_son_tiem
    label: Phong Sơn Tiệm
    group: quy_hon
  - hexagram_name: loi_trach_quy_muoi
    label: Lôi Trạch Quy Muội
    group: quy_hon
```

## Interpretation Rules

| condition | effect | note |
| --- | --- | --- |
| du_hon_xuat_hien | trạng thái bất ổn, tâm thần không yên, xu hướng tách rời hoặc hướng ra ngoài | dùng để bổ sung thông tin trạng thái hơn là quyết cát hung |
| du_hon_len_the_hao | bản thân người hỏi mất tập trung, không yên tâm, khó chuyên chú vào việc đang hỏi | hợp với bài toán bệnh, công việc, tâm lý |
| du_hon_ket_hop_dung_than_yeu | việc khó ổn định, dễ mất việc, mất tinh thần, hiệu lực suy giảm | đọc mạnh khi Dụng thần đã yếu hoặc bị phá |
| quy_hon_xuat_hien | thiên về quay về, ở nhà, bảo thủ, không ra được | có ích với câu hỏi xuất ngoại, chuyển việc, di dời |
| quy_hon_ket_hop_dung_than_thoai_hoac_hoa_khong | chuyện rút lui, bị giữ lại, khó rời chỗ cũ | là mẫu rất xấu cho bài toán muốn đi xa |
| quy_hon_nhung_dung_than_manh | vẫn có thể thành nhưng sẽ thiên về ổn định, giữ nguyên, hoặc phải quay lại trạng thái cũ | không nên đọc quy_hon theo nghĩa cấm tuyệt đối |

```yaml
# TYPE: data | interpretation_rules
# SECTION: interpretation_rules
interpretation_rules:
  - condition: du_hon_xuat_hien
    effect: trang_thai_bat_on_tam_than_khong_yen_xu_huong_tach_roi_hoac_huong_ra_ngoai
    note: dung_de_bo_sung_thong_tin_trang_thai_hon_la_quyet_cat_hung
  - condition: du_hon_len_the_hao
    effect: ban_than_nguoi_hoi_mat_tap_trung_khong_yen_tam_kho_chuyen_chu_vao_viec_dang_hoi
    note: hop_voi_bai_toan_benh_cong_viec_tam_ly
  - condition: du_hon_ket_hop_dung_than_yeu
    effect: viec_kho_on_dinh_de_mat_viec_mat_tinh_than_hieu_luc_suy_giam
    note: doc_manh_khi_dung_than_da_yeu_hoac_bi_pha
  - condition: quy_hon_xuat_hien
    effect: thien_ve_quay_ve_o_nha_bao_thu_khong_ra_duoc
    note: co_ich_voi_cau_hoi_xuat_ngoai_chuyen_viec_di_doi
  - condition: quy_hon_ket_hop_dung_than_thoai_hoac_hoa_khong
    effect: chuyen_rut_lui_bi_giu_lai_kho_roi_cho_cu
    note: la_mau_rat_xau_cho_bai_toan_muon_di_xa
  - condition: quy_hon_nhung_dung_than_manh
    effect: van_co_the_thanh_nhung_se_thien_ve_on_dinh_giu_nguyen_hoac_phai_quay_lai_trang_thai_cu
    note: khong_nen_doc_quy_hon_theo_nghia_cam_tuyet_doi
```

## Case Patterns

| scenario | dung_than | trigger_pattern | interpretation | outcome | caution |
| --- | --- | --- | --- | --- | --- |
| benh_kem_roi_loan_tam_than | the_hao | the_hao_gap_khong_va_du_hon | bệnh gần khỏi nhưng người bệnh tâm thần không yên, mệt rã, mất tinh thần | đúng bệnh trạng bất an, tiêu chảy, chảy máu mũi rồi hồi phục | du_hon chỉ bổ sung chiều sâu biểu hiện, không thay Dụng thần |
| cong_viec_mat_on_dinh | quan_quy | quan_quy_yeu_phuc_duoi_bi_pha_va_du_hon | công việc khó giữ, tâm trí không đặt được vào việc, thêm biến động cấp trên | cuối cùng bị cho nghỉ | cần đọc cùng trạng thái của cấp trên và Dụng thần |
| xuat_ngoai_xin_visa_that_bai | phu_mau | dung_than_phat_dong_hoa_thoai_va_quy_hon | giấy tờ/visa tưởng đi được nhưng bị kéo lùi, khó rời khỏi nơi hiện tại | không xuất ngoại được | quy_hon làm mạnh thêm chiều "không xuất gia" |
| chuyen_cong_tac_khong_thanh | quan_quy | dung_than_dong_hoa_khong_hoa_tuyet_va_quy_hon | có tín hiệu đổi việc nhưng rốt cuộc không nhúc nhích khỏi quê hoặc đơn vị cũ | không chuyển được | cần tránh dùng riêng quy_hon nếu Dụng thần còn lực mạnh |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: benh_kem_roi_loan_tam_than
    dung_than: the_hao
    trigger_pattern: the_hao_gap_khong_va_du_hon
    interpretation: benh_gan_khoi_nhung_nguoi_benh_tam_than_khong_yen_met_ra_mat_tinh_than
    outcome: dung_benh_trang_bat_an_tieu_chay_chay_mau_mui_roi_hoi_phuc
    caution: du_hon_chi_bo_sung_chieu_sau_bieu_hien_khong_thay_dung_than
  - scenario: cong_viec_mat_on_dinh
    dung_than: quan_quy
    trigger_pattern: quan_quy_yeu_phuc_duoi_bi_pha_va_du_hon
    interpretation: cong_viec_kho_giu_tam_tri_khong_dat_duoc_vao_viec_them_bien_dong_cap_tren
    outcome: cuoi_cung_bi_cho_nghi
    caution: can_doc_cung_trang_thai_cua_cap_tren_va_dung_than
  - scenario: xuat_ngoai_xin_visa_that_bai
    dung_than: phu_mau
    trigger_pattern: dung_than_phat_dong_hoa_thoai_va_quy_hon
    interpretation: giay_to_visa_tuong_di_duoc_nhung_bi_keo_lui_kho_roi_khoi_noi_hien_tai
    outcome: khong_xuat_ngoai_duoc
    caution: quy_hon_lam_manh_them_chieu_khong_xuat_gia
  - scenario: chuyen_cong_tac_khong_thanh
    dung_than: quan_quy
    trigger_pattern: dung_than_dong_hoa_khong_hoa_tuyet_va_quy_hon
    interpretation: co_tin_hieu_doi_viec_nhung_rot_cuoc_khong_nhuc_nhich_khoi_que_hoac_don_vi_cu
    outcome: khong_chuyen_duoc
    caution: can_tranh_dung_rieng_quy_hon_neu_dung_than_con_luc_manh
```

## Principles

- `Du hồn` và `Quy hồn` chỉ là nhãn vị trí trong cung nhưng có giá trị diễn giải mạnh khi phối với Dụng thần.
- `Du hồn` nghiêng về bất ổn, phân tán, hướng ngoại, lìa vị trí cũ, tinh thần không yên.
- `Quy hồn` nghiêng về quay về, giữ nguyên, khó ra ngoài, khó thay đổi nơi chốn hoặc trạng thái.
- Không dùng riêng `Du hồn` hay `Quy hồn` để kết luận cát hung thành bại.
- Trong câu hỏi xuất ngoại, chuyển việc, dời chỗ, `Quy hồn` thường là tín hiệu cản trở mạnh.
- Trong câu hỏi bệnh trạng, tâm lý, công việc bất an, `Du hồn` giúp rút sâu trạng thái tinh thần và tính không ổn định.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: du_hon_va_quy_hon_chi_la_nhan_vi_tri_trong_cung_nhung_co_gia_tri_dien_giai_manh_khi_phoi_voi_dung_than
  - id: p2
    rule: du_hon_nghieng_ve_bat_on_phan_tan_huong_ngoai_lia_vi_tri_cu_tinh_than_khong_yen
  - id: p3
    rule: quy_hon_nghieng_ve_quay_ve_giu_nguyen_kho_ra_ngoai_kho_thay_doi_noi_chon_hoac_trang_thai
  - id: p4
    rule: khong_dung_rieng_du_hon_hay_quy_hon_de_ket_luan_cat_hung_thanh_bai
  - id: p5
    rule: trong_cau_hoi_xuat_ngoai_chuyen_viec_doi_cho_quy_hon_thuong_la_tin_hieu_can_tro_manh
  - id: p6
    rule: trong_cau_hoi_benh_trang_tam_ly_cong_viec_bat_an_du_hon_giup_rut_sau_trang_thai_tinh_than_va_tinh_khong_on_dinh
```
