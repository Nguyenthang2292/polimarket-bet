# Sinh Khắc Của Hào Động Tĩnh: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: sinh_khac_hao_dong_tinh_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 17-sinh-khac-hao-dong-tinh.md | cut -c1-16
language: vi
domain: iching
topic: sinh_khac_hao_dong_tinh
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source:
    - src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_65_81.md
    - src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_82_95.md
  direct_from_source:
    - sinh_khac_cua_hao_dong_tinh_dinh_nghia
    - hao_dong_hao_tinh_hoi_dau_sinh_khac
    - que_tinh_rules
    - am_dong_cung_nhat_pha_subsection
    - vi_du_1_me_benh
    - vi_du_2_thi_cung
    - vi_du_am_dong_1_hon_nhan
    - vi_du_am_dong_2_benh_vo
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - case_patterns_hoa_vi_du
    - am_dong_rules_tach_rieng
parsing_hint:
  primary_sections:
    - schema
    - definitions
    - core_rules
    - static_hexagram_rules
    - am_dong_nhat_pha_rules
    - case_patterns
    - principles
  preferred_lookup_keys:
    - rule
    - condition
    - effect
```

## Retrieval Notes

```yaml
# TYPE: retrieval | provenance
# SECTION: retrieval_notes
retrieval_notes:
  verified_from_primary_sections:
    pages_65_81:
      - definitions
      - core_rules
      - static_hexagram_rules
      - chapter_13_intro_only
    pages_82_95:
      - am_dong_nhat_pha_examples_only
      - case_patterns_cho_truc_dong_tinh
  recommended_chunk_units:
    - definitions
    - core_rules
    - static_hexagram_rules
    - am_dong_nhat_pha_rules
    - case_patterns
  retrieval_aliases:
    - sinh khắc của hào động tĩnh
    - hào động
    - hào tĩnh
    - biến hào
    - hồi đầu sinh
    - hồi đầu khắc
    - quẻ tĩnh
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/14-nhat-than.md
    - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md
  caution:
    - neu_chi_co_nguon_pages_65_81_khong_duoc_xem_case_patterns_la_da_xac_minh_day_du
    - am_dong_nhat_pha_rules_trong_file_nay_duoc_ke_thua_tu_chuong_nhat_than_khong_phai_toan_bo_tu_dau_chuong_13
    - cac_chuong_luc_hop_tam_hop_luc_xung_tam_hinh_trong_pages_82_95_khong_nam_trong_ownership_cua_file_nay
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - meaning
  - note

rule_fields:
  - rule
  - condition
  - effect

am_dong_rule_fields:
  - condition
  - effect
  - note

case_pattern_fields:
  - scenario
  - dung_than
  - que_type
  - trigger_pattern
  - interpretation
  - outcome
```

## Definitions

| term | meaning | note |
| --- | --- | --- |
| hao_dong | hào có biến hóa, do lão âm hoặc lão dương biểu thị | là nguồn phát lực chủ động trong quẻ |
| hao_tinh | hào không biến hóa, do thiếu âm hoặc thiếu dương biểu thị | chịu tác động, ít chủ động hơn |
| bien_hao | hào sinh ra sau khi hào động biến hóa | tiếp tục chịu tác động của nhật nguyệt |
| hoi_dau_sinh | biến hào sinh lại hào động | tăng lực, quay đầu trợ chính mình |
| hoi_dau_khac | biến hào khắc lại hào động | phản chế, tạo lực ngược |

```yaml
# TYPE: data | definitions
# SECTION: definitions
definitions:
  - term: hao_dong
    meaning: hao_co_bien_hoa_do_lao_am_hoac_lao_duong_bieu_thi
    note: la_nguon_phat_luc_chu_dong_trong_que
  - term: hao_tinh
    meaning: hao_khong_bien_hoa_do_thieu_am_hoac_thieu_duong_bieu_thi
    note: chiu_tac_dong_it_chu_dong_hon
  - term: bien_hao
    meaning: hao_sinh_ra_sau_khi_hao_dong_bien_hoa
    note: tiep_tuc_chiu_tac_dong_cua_nhat_nguyet
  - term: hoi_dau_sinh
    meaning: bien_hao_sinh_lai_hao_dong
    note: tang_luc_quay_dau_tro_chinh_minh
  - term: hoi_dau_khac
    meaning: bien_hao_khac_lai_hao_dong
    note: phan_che_tao_luc_nguoc
```

## Source Boundary

- phần `Definitions`, `Core Rules`, và `Static Hexagram Rules` được nguồn `pages_65_81` hỗ trợ trực tiếp từ phần mở đầu chương 13.
- mục `Ám Động Cùng Nhật Phá` được giữ lại để thuận tiện retrieval, nhưng về provenance nó dựa nhiều vào chương `Tác dụng của Nhật thần` hơn là riêng phần mở đầu chương 13.
- các `Case Patterns` và nhiều kết luận ở `Principles` cần đối chiếu thêm với `pages_82_95`; không nên xem là đã xác minh chỉ bằng `pages_65_81`.
- các chương `Lục hợp`, `Tam hợp cục`, `Lục xung`, `Tam hình` trong `pages_82_95` không thuộc ownership của file này và phải route sang `18-21`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  verified_from_65_81:
    - definitions
    - core_rules
    - static_hexagram_rules
  derived_from_earlier_sections_in_65_81:
    - am_dong_nhat_pha_rules
  requires_pages_82_95:
    - case_patterns
    - extended_principles
  excludes_from_pages_82_95:
    - luc_hop
    - tam_hop_cuc
    - luc_xung
    - tam_hinh
```

## Core Rules

| rule | condition | effect |
| --- | --- | --- |
| hao_dong_sinh_khac_hao_tinh | trong_que_co_hao_dong | hào động có quyền tác động lên hào tĩnh |
| hao_tinh_khong_chu_dong_sinh_khac_hao_dong | doi_xung_voi_quy_tac_tren | hào tĩnh không được xem là đối thủ ngang cấp của hào động |
| hao_dong_huu_tu_chua_chac_het_luc | cho_vat_doi_sao_doi_hoac_bien_vuong | lực có thể phát muộn theo thời gian |
| nhat_nguyet_tac_dong_len_hao_dong_cung_tac_dong_len_bien_hao | sau_khi_phat_dong_sinh_bien_hao | phải đọc cả động hào lẫn biến hào như một cụm |

```yaml
# TYPE: data | core_rules
# SECTION: core_rules
core_rules:
  - rule: hao_dong_sinh_khac_hao_tinh
    condition: trong_que_co_hao_dong
    effect: hao_dong_co_quyen_tac_dong_len_hao_tinh
  - rule: hao_tinh_khong_chu_dong_sinh_khac_hao_dong
    condition: doi_xung_voi_quy_tac_tren
    effect: hao_tinh_khong_duoc_xem_la_doi_thu_ngang_cap_cua_hao_dong
  - rule: hao_dong_huu_tu_chua_chac_het_luc
    condition: cho_vat_doi_sao_doi_hoac_bien_vuong
    effect: luc_co_the_phat_muon_theo_thoi_gian
  - rule: nhat_nguyet_tac_dong_len_hao_dong_cung_tac_dong_len_bien_hao
    condition: sau_khi_phat_dong_sinh_bien_hao
    effect: phai_doc_ca_dong_hao_lan_bien_hao_nhu_mot_cum
```

## Static Hexagram Rules

| rule | condition | effect |
| --- | --- | --- |
| que_tinh | khong_co_hao_dong | toàn bộ quan sát chuyển sang tương quan vượng/suy giữa các hào tĩnh |
| hao_tinh_vuong_trong_que_tinh | doi_dien_hao_huu_tu | vẫn có thể sinh hoặc khắc hào yếu hơn |
| hao_vuong_gap_tuan_khong | chua_den_ky_xuat_khong | tác dụng có thể hoãn chứ không hẳn mất |

```yaml
# TYPE: data | static_hexagram_rules
# SECTION: static_hexagram_rules
static_hexagram_rules:
  - rule: que_tinh
    condition: khong_co_hao_dong
    effect: toan_bo_quan_sat_chuyen_sang_tuong_quan_vuong_suy_giua_cac_hao_tinh
  - rule: hao_tinh_vuong_trong_que_tinh
    condition: doi_dien_hao_huu_tu
    effect: van_co_the_sinh_hoac_khac_hao_yeu_hon
  - rule: hao_vuong_gap_tuan_khong
    condition: chua_den_ky_xuat_khong
    effect: tac_dung_co_the_hoan_chu_khong_han_mat
```

## Verified Intro Notes

- khi trong quẻ có `hào động`, phải ưu tiên xét chiều tác động `hào động -> hào tĩnh`; không đảo chiều như trong quan hệ song phương bình đẳng.
- `biến hào` không tách rời `hào động`; nhật nguyệt tác động lên `hào động` đồng thời cũng phải đọc sang `biến hào`.
- trong `quẻ tĩnh`, trục đọc chuyển sang so sánh `vượng/suy` giữa các `hào tĩnh`; lúc đó hào tĩnh vượng vẫn có thể sinh khắc hào tĩnh hưu tù.

```yaml
# TYPE: notes | verified_intro_rules
# SECTION: verified_intro_notes
verified_intro_notes:
  - rule: uu_tien_doc_hao_dong_truoc
    note: hao_dong_tac_dong_len_hao_tinh
  - rule: hao_dong_va_bien_hao_la_mot_cum
    note: nhat_nguyet_tac_dong_lien_hoan_len_ca_hai
  - rule: que_tinh_doc_theo_vuong_suy_huu_tu
    note: hao_tinh_vuong_co_the_sinh_khac_hao_tinh_yeu
```

## Ám Động Cùng Nhật Phá

| condition | effect | note |
| --- | --- | --- |
| hao_tinh_lam_nguyet | gap_nhat_xung_thanh_am_dong | điều kiện 1 |
| hao_tinh_duoc_nguyet_kien_sinh_phu_hoac_ty_hoa | gap_nhat_xung_thanh_am_dong | điều kiện 2 |
| hao_tinh_duoc_hao_dong_trong_que_sinh_tro | gap_nhat_xung_thanh_am_dong | điều kiện 3 |
| hao_tinh_cung_nguyet_tuong_hop | gap_nhat_xung_thanh_am_dong | điều kiện 4 |
| hao_tinh_truong_sinh_tai_nguyet | gap_nhat_xung_thanh_am_dong | điều kiện 5 |
| hao_tinh_huu_tu_bi_nguyet_khac_ton_thuong | gap_nhat_xung_thanh_nhat_pha | phân biệt với ám động: hào suy + bị nguyệt khắc thêm |
| am_dong_co_hi_co_ki | loi_cho_dung_than_la_hi_hai_dung_than_la_xau | luôn tra rõ ám động trong mọi quẻ |

```yaml
# TYPE: data | am_dong_nhat_pha_rules
# SECTION: am_dong_nhat_pha_rules
am_dong_nhat_pha_rules:
  - condition: hao_tinh_lam_nguyet
    effect: gap_nhat_xung_thanh_am_dong
    note: dieu_kien_1_trong_5
  - condition: hao_tinh_duoc_nguyet_kien_sinh_phu_hoac_ty_hoa
    effect: gap_nhat_xung_thanh_am_dong
    note: dieu_kien_2_trong_5
  - condition: hao_tinh_duoc_hao_dong_trong_que_sinh_tro
    effect: gap_nhat_xung_thanh_am_dong
    note: dieu_kien_3_trong_5
  - condition: hao_tinh_cung_nguyet_tuong_hop
    effect: gap_nhat_xung_thanh_am_dong
    note: dieu_kien_4_trong_5
  - condition: hao_tinh_truong_sinh_tai_nguyet
    effect: gap_nhat_xung_thanh_am_dong
    note: dieu_kien_5_trong_5
  - condition: hao_tinh_huu_tu_bi_nguyet_khac_ton_thuong
    effect: gap_nhat_xung_thanh_nhat_pha
    note: khac_am_dong_vi_hao_suy_va_bi_nguyet_khac_chong
  - condition: am_dong_co_hi_co_ki
    effect: loi_dung_than_la_hi_hai_dung_than_la_xau
    note: moi_que_deu_phai_tra_ro_am_dong_la_diem_mau_chot_phan_doan_cat_hung
```

## Case Patterns

| scenario | dung_than | que_type | trigger_pattern | interpretation | outcome |
| --- | --- | --- | --- | --- | --- |
| me_benh_93_tuoi | phu_mau_ty_thuy | que_dong | dung_than_luong_hien_lay_cai_vuong; ky_than_suu_tho_dong_khac; ky_than_truong_sinh_tai_nhat; thang_suu_ky_than_dac_the | kị thần yếu hiện tại nhưng dần dắt thế theo chu kỳ tháng, dụng thần mất lực | mat_thang_suu |
| thi_nghien_cuu_sinh | phu_mau_va_quan_quy | que_tinh | dung_than_huu_tu_khong_duoc_nhat_nguyet; ky_than_duoc_nhat_nguyet_sinh; hao_tinh_vuong_khac_hao_tinh_huu | quẻ tĩnh, kị thần vượng khắc dụng thần hưu | khong_dau |
| hon_nhan_bi_can_tro | the_tai_suu_tho | que_dong | nguyet_khac_dung_than; ky_than_lam_nguyet; huynh_de_luong_trong_am_dong_khac; nguyen_than_khong_hoa_hoi_dau_khac; dung_than_khong_re | nguyên thần tuy động nhưng dụng thần không rễ nên không sinh được; bố mẹ không đồng ý | chia_tay_thang_hop_cua_dung_than |
| benh_vo_hoa_hung_thanh_cat | the_tai_dan_moc | que_dong | dung_than_vuong_duoc_nguyet_sinh; ky_than_dong_hoa_hoi_dau_sinh; nguyen_than_am_dong_tao_chuoi_tuong_sinh_giai_ky_than | ám động của nguyên thần tạo chuỗi tương sinh liên tiếp, hóa hung thành cát | benh_khoi |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: me_benh_93_tuoi
    dung_than: phu_mau_ty_thuy
    que_type: que_dong
    trigger_pattern:
      - dung_than_luong_hien_lay_cai_vuong_tuong
      - ky_than_suu_tho_dong_khac_dung
      - ky_than_chi_truong_sinh_tai_nhat_than
      - thang_suu_ky_than_dac_the_dung_than_bat_loi
    interpretation: ky_than_yeu_hien_tai_nhung_dan_dat_the_theo_thang_dung_than_mat_luc
    outcome: mat_thang_suu
  - scenario: thi_nghien_cuu_sinh
    dung_than: phu_mau_va_quan_quy
    que_type: que_tinh
    trigger_pattern:
      - dung_than_huu_tu
      - dung_than_khong_duoc_nhat_nguyet_sinh
      - ky_than_duoc_nhat_nguyet_sinh
      - hao_tinh_vuong_khac_hao_tinh_huu_tu
    interpretation: que_tinh_ky_than_vuong_khac_dung_than_huu_thi_rat_kho_dau
    outcome: khong_dau
  - scenario: hon_nhan_bi_can_tro
    dung_than: the_tai_suu_tho
    que_type: que_dong
    trigger_pattern:
      - nguyet_khac_dung_than
      - ky_than_lam_nguyet
      - huynh_de_luong_trong_am_dong_khac_dung
      - nguyen_than_khong_hoa_hoi_dau_khac
      - dung_than_vo_re
    interpretation: du_nguyen_than_dong_nhung_dung_than_khong_re_nen_nguyen_than_khong_sinh_duoc; bo_me_khong_dong_y
    outcome: chia_tay_thang_hop_cua_dung_than
  - scenario: benh_vo_hoa_hung_thanh_cat
    dung_than: the_tai_dan_moc
    que_type: que_dong
    trigger_pattern:
      - dung_than_vuong_duoc_nguyet_sinh
      - ky_than_dong_hoa_hoi_dau_sinh_tang_luc
      - nguyen_than_ty_thuy_am_dong_do_nhat_xung
      - chuoi_tuong_sinh_giai_ky_than_khac_dung
    interpretation: am_dong_nguyen_than_tao_chuoi_lien_tiep_hoa_hung_thanh_cat
    outcome: benh_khoi
```

## Principles

- Trong quẻ có hào động, ưu tiên đọc `hào động -> biến hào -> ảnh hưởng lên hào tĩnh`.
- `Hào tĩnh vượng` không mạnh hơn `hào động hưu`; quyền tác động trước hết thuộc về hào động.
- `Hồi đầu sinh` và `hồi đầu khắc` là cặp quy tắc trục chính khi đọc động biến.
- Trong `quẻ tĩnh`, hào tĩnh vượng tướng có thể sinh/khắc hào tĩnh hưu tù.
- `Ám động` là điểm mấu chốt trong phán đoán cát hung; mọi quẻ phải tra rõ.
- Phân biệt `ám động` (hào còn lực + nhật xung) với `nhật phá` (hào hưu tù + bị nguyệt khắc trước + nhật xung).
- **Nguyên thần không sinh được Dụng thần khi Dụng thần không có rễ**, dù nguyên thần tự động.
- `Ám động` của nguyên thần có thể tạo chuỗi tương sinh liên tiếp, hóa hung thành cát.
