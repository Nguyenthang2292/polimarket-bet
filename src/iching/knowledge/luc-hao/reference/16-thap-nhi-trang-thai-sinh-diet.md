# Mười Hai Trạng Thái Sinh Diệt: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: thap_nhi_trang_thai_sinh_diet_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 16-thap-nhi-trang-thai-sinh-diet.md | cut -c1-16
language: vi
domain: iching
topic: thap_nhi_trang_thai_sinh_diet
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_65_81.md
  direct_from_source:
    - muoi_hai_trang_thai_sinh_diet_cua_ngu_hanh
    - truong_sinh
    - de_vuong
    - mo
    - tuyet
    - thai_duong
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - bang_hoa_12_trang_thai_theo_ngu_hanh
    - tach_y_nghia_tuong_va_y_nghia_cat_hung
    - case_patterns_hoa_vi_du
parsing_hint:
  primary_sections:
    - schema
    - definition
    - stage_matrix
    - stage_meanings
    - high_priority_states
    - special_cases
    - case_patterns
    - principles
  preferred_lookup_keys:
    - ngu_hanh
    - stage
    - meaning
    - cat_hung_weight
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
    - stage_matrix
    - stage_meanings
    - high_priority_states
    - special_cases
    - case_patterns
  retrieval_aliases:
    - mười hai trạng thái sinh diệt
    - mười hai cung trường sinh
    - trường sinh tại nguyệt
    - động hóa trường sinh
    - mộ khố
    - tuyệt xứ phùng sinh
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md
    - src/iching/knowledge/luc-hao/reference/15-khong-vong.md
  caution:
    - he_12_trang_thai_duoc_dung_de_lay_tuong_va_bo_sung_dien_giai_khong_thay_the_hoan_toan_phep_can_luc_nhat_nguyet
    - cac_cot_cat_hung_weight_la_nhan_bien_tap_phuc_vu_rag_khong_phai_thuat_ngu_nguyen_van
```

## Source Boundary

File này sở hữu toàn bộ bảng 12 trạng thái sinh diệt theo ngũ hành, ý nghĩa từng trạng thái và các trường hợp đặc biệt của Kim và Thổ.

```yaml
# TYPE: metadata | source_boundary
owns:
  - stage_matrix_twelve_states
  - stage_meanings
  - high_priority_states_rules
  - special_cases_per_ngu_hanh
delegates_to:
  13-suy-vuong-cua-hao.md: vuong_suy_assessment
  15-khong-vong.md: khong_vong_assessment
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
stage_matrix_fields:
  - ngu_hanh
  - truong_sinh
  - moc_duc
  - quan_dai
  - lam_quan
  - de_vuong
  - suy
  - benh
  - tu
  - mo
  - tuyet
  - thai
  - duong

stage_meaning_fields:
  - stage
  - primary_meaning
  - cat_hung_weight
  - note

special_case_fields:
  - item
  - note

case_pattern_fields:
  - scenario
  - dung_than
  - trigger_pattern
  - interpretation
  - timing_signal
```

## Definition

- mười hai trạng thái là chu trình từ sinh ra, lớn mạnh, suy bại, diệt, rồi tái thai nghén của ngũ hành.
- mười hai trạng thái này cũng được gọi là `mười hai cung Trường sinh`.
- trọng tâm của hệ này là `lấy tượng` và bổ sung chiều sâu diễn giải, không thay thế hoàn toàn logic `sinh khắc` chuẩn.
- ở mức thực chiến, các trạng thái đáng chú ý nhất là `trường sinh`, `đế vượng`, `mộ`, `tuyệt`; các trạng thái khác thường thiên về tượng hơn là kết luận cát hung trực tiếp.

## Source-Safe Notes

- `trường sinh tại nguyệt lệnh` gọi là `trường sinh tại Nguyệt`; `trường sinh tại nhật thần` gọi là `trường sinh tại Nhật`; `động mà hóa trường sinh` gọi là `động hóa trường sinh`.
- `mộ` cũng gọi là `kho` hay `mộ khố`, mang nghĩa cất giữ, phong bế, chôn giấu; khi truy hồi cần giữ cả hai nhãn `mộ` và `khố` để tránh mất tài liệu liên quan.
- `Sửu` là `kim khố`, `Thìn` là `thổ khố`; đây là hai điểm đặc thù cần giữ nguyên vì thường bị mô hình giản lược sai nếu chỉ nhìn ngũ hành sinh khắc.
- `Thổ` tuyệt tại `Tị` nhưng vẫn có thể mang ý được sinh phù; không được máy móc hóa thành hung tuyệt đối.

```yaml
# TYPE: notes | source_safe_rules
# SECTION: source_safe_notes
source_safe_notes:
  - rule: truong_sinh_tai_nguyet
    note: truong_sinh_dat_tai_nguyet_lenh
  - rule: truong_sinh_tai_nhat
    note: truong_sinh_dat_tai_nhat_than
  - rule: dong_hoa_truong_sinh
    note: hao_dong_bien_thanh_truong_sinh
  - rule: mo_cung_la_kho
    note: cat_giu_phong_be_chon_giau
  - rule: suu_la_kim_kho_thin_la_tho_kho
    note: diem_dac_thu_can_uu_tien_giu_nguyen
  - rule: tho_tuyet_tai_ti_khong_mac_dinh_hung
    note: neu_dung_than_con_khi_va_duoc_sinh_phu_thi_khong_xem_la_xau
```

## Stage Matrix

| ngu_hanh | truong_sinh | moc_duc | quan_dai | lam_quan | de_vuong | suy | benh | tu | mo | tuyet | thai | duong |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| kim | ti | ngo | mui | than | dau | tuat | hoi | ty | suu | dan | mao | thin |
| moc | hoi | ty | suu | dan | mao | thin | ti | ngo | mui | than | dau | tuat |
| thuy | than | dau | tuat | hoi | ty | suu | dan | mao | thin | ti | ngo | mui |
| hoa | dan | mao | thin | ti | ngo | mui | than | dau | tuat | hoi | ty | suu |
| tho | than | dau | tuat | hoi | ty | suu | dan | mao | thin | ti | ngo | mui |

```yaml
# TYPE: data | stage_matrix
# SECTION: stage_matrix
stage_matrix:
  - ngu_hanh: kim
    truong_sinh: ti
    moc_duc: ngo
    quan_dai: mui
    lam_quan: than
    de_vuong: dau
    suy: tuat
    benh: hoi
    tu: ty
    mo: suu
    tuyet: dan
    thai: mao
    duong: thin
  - ngu_hanh: moc
    truong_sinh: hoi
    moc_duc: ty
    quan_dai: suu
    lam_quan: dan
    de_vuong: mao
    suy: thin
    benh: ti
    tu: ngo
    mo: mui
    tuyet: than
    thai: dau
    duong: tuat
  - ngu_hanh: thuy
    truong_sinh: than
    moc_duc: dau
    quan_dai: tuat
    lam_quan: hoi
    de_vuong: ty
    suy: suu
    benh: dan
    tu: mao
    mo: thin
    tuyet: ti
    thai: ngo
    duong: mui
  - ngu_hanh: hoa
    truong_sinh: dan
    moc_duc: mao
    quan_dai: thin
    lam_quan: ti
    de_vuong: ngo
    suy: mui
    benh: than
    tu: dau
    mo: tuat
    tuyet: hoi
    thai: ty
    duong: suu
  - ngu_hanh: tho
    truong_sinh: than
    moc_duc: dau
    quan_dai: tuat
    lam_quan: hoi
    de_vuong: ty
    suy: suu
    benh: dan
    tu: mao
    mo: thin
    tuyet: ti
    thai: ngo
    duong: mui
```

## Stage Meanings

| stage | primary_meaning | cat_hung_weight | note |
| --- | --- | --- | --- |
| truong_sinh | khởi sinh, có nguồn, được cứu | cao | ích thần suy mà gặp trường sinh thì cát |
| moc_duc | tẩy lễ, nảy mầm | thấp | thiên về tượng, không chủ cát hung mạnh |
| quan_dai | trưởng thành, mặc áo mũ | thấp | thiên về tượng |
| lam_quan | bước vào vai trò, ra làm việc | thấp | thiên về tượng |
| de_vuong | cực thịnh, sung mãn | cao | rất mạnh về khí thế |
| suy | suy bại | trung_binh | luận cùng ngũ hành sinh khắc |
| benh | mang dấu hiệu bệnh hoạn | trung_binh | hữu ích khi đoán bệnh chứng |
| tu | tịch diệt, mất sinh cơ | cao | tối kỵ khi Dụng thần đơn độc phát động tại tử địa |
| mo | nhập khố, bị phong bế | cao | cực hay dùng trong thực chiến |
| tuyet | rơi vào tuyệt cảnh | cao | nếu Dụng thần suy lại gặp tuyệt thì rất xấu |
| thai | thai nghén lại | thấp | hay dùng cho việc thai sản |
| duong | nuôi dưỡng thành hình | thấp | tượng chuẩn bị sinh ra |

```yaml
# TYPE: data | stage_meanings
# SECTION: stage_meanings
stage_meanings:
  - stage: truong_sinh
    primary_meaning: khoi_sinh_co_nguon_duoc_cuu
    cat_hung_weight: cao
    note: ich_than_suy_ma_gap_truong_sinh_thi_cat
  - stage: moc_duc
    primary_meaning: tay_le_nay_mam
    cat_hung_weight: thap
    note: thien_ve_tuong_khong_chu_cat_hung_manh
  - stage: quan_dai
    primary_meaning: truong_thanh_mac_ao_mu
    cat_hung_weight: thap
    note: thien_ve_tuong
  - stage: lam_quan
    primary_meaning: buoc_vao_vai_tro_ra_lam_viec
    cat_hung_weight: thap
    note: thien_ve_tuong
  - stage: de_vuong
    primary_meaning: cuc_thinh_sung_man
    cat_hung_weight: cao
    note: rat_manh_ve_khi_the
  - stage: suy
    primary_meaning: suy_bai
    cat_hung_weight: trung_binh
    note: luan_cung_ngu_hanh_sinh_khac
  - stage: benh
    primary_meaning: mang_dau_hieu_benh_hoan
    cat_hung_weight: trung_binh
    note: huu_ich_khi_doan_benh_chung
  - stage: tu
    primary_meaning: tich_diet_mat_sinh_co
    cat_hung_weight: cao
    note: toi_ky_khi_dung_than_don_doc_phat_dong_tai_tu_dia
  - stage: mo
    primary_meaning: nhap_kho_bi_phong_be
    cat_hung_weight: cao
    note: cuc_hay_dung_trong_thuc_chien
  - stage: tuyet
    primary_meaning: roi_vao_tuyet_canh
    cat_hung_weight: cao
    note: neu_dung_than_suy_lai_gap_tuyet_thi_rat_xau
  - stage: thai
    primary_meaning: thai_nghen_lai
    cat_hung_weight: thap
    note: hay_dung_cho_viec_thai_san
  - stage: duong
    primary_meaning: nuoi_duong_thanh_hinh
    cat_hung_weight: thap
    note: tuong_chuan_bi_sinh_ra
```

## Tu Dia (Tử Địa) Lookup

| ngu_hanh | tu_tai_chi |
| --- | --- |
| kim | ty |
| moc | ngo |
| hoa | dau |
| thuy | mao |
| tho | mao |

```yaml
# TYPE: data | tu_dia_lookup
# SECTION: tu_dia_lookup
tu_dia_lookup:
  - ngu_hanh: kim
    tu_tai_chi: ty
  - ngu_hanh: moc
    tu_tai_chi: ngo
  - ngu_hanh: hoa
    tu_tai_chi: dau
  - ngu_hanh: thuy
    tu_tai_chi: mao
  - ngu_hanh: tho
    tu_tai_chi: mao
note: tu_dia_da_so_la_tuong_xau_toi_ky_dung_than_phat_dong_don_doc_tai_tu_dia
```

## High-Priority States

| stage | operational_rule |
| --- | --- |
| truong_sinh | có thể xem là dấu hiệu được cứu, được tiếp khí |
| de_vuong | biểu thị cực thịnh, thêm lực mạnh cho hào có gốc |
| mo | Dụng thần nhập mộ vượng tướng không sao; sợ nhất hưu tù không phá; kị thế hào lâm quan quỷ nhập mộ (tùy quỷ nhập mộ = hung) |
| tuyet | nếu Dụng thần vô khí thì rất hung, nếu còn khí và được sinh có thể thành “tuyệt xứ phùng sinh” |

```yaml
# TYPE: data | high_priority_states
# SECTION: high_priority_states
high_priority_states:
  - stage: truong_sinh
    operational_rule: co_the_xem_la_dau_hieu_duoc_cuu_duoc_tiep_khi
  - stage: de_vuong
    operational_rule: bieu_thi_cuc_thinh_them_luc_manh_cho_hao_co_goc
  - stage: mo
    operational_rule: dung_than_nhap_mo_vuong_tuong_khong_sao_so_nhat_huu_tu_khong_pha
    mo_rules:
      - rule: dung_than_nhap_mo_vuong_tuong
        effect: khong_sao
      - rule: dung_than_nhap_mo_huu_tu_khong_pha
        effect: xau_nhat_trong_mo
      - rule: the_hao_lam_quan_quy_nhap_mo
        effect: tuy_quy_nhap_mo_chu_hung
  - stage: tuyet
    operational_rule: neu_dung_than_vo_khi_thi_rat_hung_neu_con_khi_va_duoc_sinh_co_the_thanh_tuyet_xu_phung_sinh
```

## Special Cases

| item | note |
| --- | --- |
| kim_truong_sinh_tai_ti | theo tượng kim được lửa luyện thành khí cụ; nhìn ngũ hành thuần thì vẫn có mặt khắc |
| tho_truong_sinh_tai_than | là ngoại lệ theo vị trí ký cung, không phải theo trực giác sinh khắc thông thường |
| kim_kho_tai_suu | vừa có thể luận sinh theo ngũ hành, vừa có thể luận mộ theo hệ 12 trạng thái |
| tho_kho_tai_thin | vừa tỷ hòa vừa mang nghĩa nhập khố, cần luận theo ngữ cảnh cát hung của Dụng thần |
| tho_tuyet_tai_ti | vẫn có thể mang ý được sinh phù, không được máy móc hóa |

```yaml
# TYPE: data | special_cases
# SECTION: special_cases
special_cases:
  - item: kim_truong_sinh_tai_ti
    note: theo_tuong_kim_duoc_lua_luyen_thanh_khi_cu_nhin_ngu_hanh_thuan_thi_van_co_mat_khac
  - item: tho_truong_sinh_tai_than
    note: la_ngoai_le_theo_vi_tri_ky_cung_khong_phai_theo_truc_giac_sinh_khac_thong_thuong
  - item: kim_kho_tai_suu
    note: vua_co_the_luan_sinh_theo_ngu_hanh_vua_co_the_luan_mo_theo_he_12_trang_thai
  - item: tho_kho_tai_thin
    note: vua_ty_hoa_vua_mang_nghia_nhap_kho_can_luan_theo_ngu_canh_cat_hung_cua_dung_than
  - item: tho_tuyet_tai_ti
    note: van_co_the_mang_y_duoc_sinh_phu_khong_duoc_may_moc_hoa
```

## Case Patterns

| scenario | dung_than | trigger_pattern | interpretation | timing_signal |
| --- | --- | --- | --- | --- |
| benh_cua_con_gai | tu_ton_phuc_tang | dung_than_nhap_mo_o_phi_than_so_hao_chu_giuong_va_so_hao_dau_am_dong_khac_dung | tượng nằm viện, có tranh chấp gia đình, nhưng chuỗi tương sinh còn cứu được | thang_xung_khai_kho_va_thang_xuat_hien_phuc_than |
| tai_van_gan_day | the_tai_phat_dong | dung_than_tri_the_nhat_than_la_dat_de_vuong_cua_dung_than | gần đây có tiền vì Dụng thần được trợ thực tế | ngay_xuat_khong_cua_hao_dong |
| nuoi_kien_thu_loi | the_tai_kem_xet_tu_ton | dung_than_vuong_dong_hoa_hoi_dau_sinh_con_tu_ton_duoc_nhat_tro | việc nuôi có lợi, con vật khỏe, có chi tiết phụ về tổ/rương hở | không trọng tuyệt nếu Dụng thần vẫn vượng |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: benh_cua_con_gai
    dung_than: tu_ton_phuc_tang
    trigger_pattern:
      - dung_than_nhap_mo_o_phi_than
      - vi_tri_hao_chu_giuong
      - so_hao_dau_am_dong_khac_dung
      - chuoi_tuong_sinh_lien_tiep
    interpretation: tuong_nam_vien_co_tranh_chap_gia_dinh_nhung_van_con_duong_cuu
    timing_signal:
      - thang_xung_khai_kho
      - thang_xuat_hien_phuc_than
  - scenario: tai_van_gan_day
    dung_than: the_tai_phat_dong
    trigger_pattern:
      - dung_than_tri_the
      - nhat_than_la_dat_de_vuong_cua_dung_than
      - dong_hoa_khong
    interpretation: gan_day_co_tien_vi_dung_than_duoc_tro_thuc_te
    timing_signal:
      - ngay_xuat_khong_cua_hao_dong
  - scenario: nuoi_kien_thu_loi
    dung_than: the_tai_kem_xet_tu_ton
    trigger_pattern:
      - dung_than_vuong
      - dong_hoa_hoi_dau_sinh
      - tu_ton_duoc_nhat_tro
      - bien_hao_rut_ra_tuong_mo_kho
    interpretation: viec_nuoi_co_loi_con_vat_khoe_co_chi_tiet_phu_ve_to_ruong_ho
    timing_signal:
      - khong_trong_tuyet_neu_dung_than_van_vuong
```

## Principles

- Hệ `12 trạng thái` dùng để tăng chiều sâu diễn giải và lấy tượng, không thay thế việc cân lực bằng `nhật/nguyệt/hào động`.
- Không phải mọi trạng thái đều có trọng số cát hung ngang nhau; trọng tâm thực chiến là `Trường sinh`, `Đế vượng`, `Mộ`, `Tuyệt`.
- `Mộ` và `Tuyệt` là hai trạng thái phải đọc rất linh hoạt theo khí lực thật của Dụng thần.
- `Tử địa` tra bảng `tu_dia_lookup`; tối kị Dụng thần đơn độc phát động tại tử địa.
- `Tùy quỷ nhập mộ` (thế hào lâm quan quỷ nhập mộ) chủ hung — cần ưu tiên nhận diện.
- Với `Kim` và `Thổ`, nhiều điểm trong bảng cần đọc như ngoại lệ truyền thống, không được máy móc hóa theo ngũ hành sơ cấp.
