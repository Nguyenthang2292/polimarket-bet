# Lục Hợp: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: luc_hop_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 18-luc-hop.md | cut -c1-16
language: vi
domain: iching
topic: luc_hop
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_82_95.md
  direct_from_source:
    - luc_hop
    - sau_loai_tinh_huong_tuong_hop
    - y_nghia_cua_hop
    - benh_moi_gap_hop_can_xung_khai_neu_khong_de_tai_phat
    - ky_than_bi_hop_xung_khai_lai_khac_dung_than
    - vi_du_benh_lau_bien_luc_hop
    - vi_du_dung_than_dong_gap_hop
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - group_luc_hop_situations_thanh_bang
    - case_patterns_hoa_vi_du
parsing_hint:
  primary_sections:
    - schema
    - definitions
    - pair_table
    - situation_rules
    - contextual_meanings
    - hop_vocabulary
    - case_patterns
    - principles
  preferred_lookup_keys:
    - term
    - situation
    - context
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
    - pair_table
    - situation_rules
    - contextual_meanings
    - case_patterns
  retrieval_aliases:
    - lục hợp
    - hợp vượng
    - hợp trú
    - động gặp hợp
    - quẻ lục hợp
    - lục xung biến lục hợp
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/14-nhat-than.md
    - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md
    - src/iching/knowledge/luc-hao/reference/19-tam-hop-cuc.md
  caution:
    - hop_trong_file_nay_la_khai_niem_luc_hop_khong_thay_the_toan_bo_phan_nhat_hop_xung_khai_hop_tru_o_file_14
    - khong_doc_luc_hop_tach_roi_dung_than_va_boi_canh_benh_gan_benh_lau
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
definition_fields:
  - term
  - meaning
  - note

pair_fields:
  - branch_a
  - branch_b
  - relation

situation_fields:
  - situation
  - trigger
  - effect

meaning_fields:
  - context
  - condition
  - interpretation

case_pattern_fields:
  - scenario
  - dung_than
  - trigger_pattern
  - interpretation
  - outcome
```

## Source Boundary

- file này chỉ giữ ownership cho `Lục hợp` và các tình huống hợp trực tiếp thuộc chương 14 trong `pages_82_95`.
- các quy tắc về `nhật hợp`, `xung khai`, `hợp trụ` ở góc nhìn `nhật thần` vẫn ưu tiên đọc tại `14-nhat-than.md`.
- `Tam hợp cục` là concept riêng, được tách sang `19-tam-hop-cuc.md`, không gộp chung ở đây dù cùng xuất hiện gần nhau trong nguồn.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - luc_hop_pairs
    - sau_loai_tinh_huong_tuong_hop
    - nghia_cua_hop_theo_boi_canh
    - case_patterns_luc_hop
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/14-nhat-than.md: nhat_hop_xung_khai_hop_tru
    - src/iching/knowledge/luc-hao/reference/19-tam-hop-cuc.md: tam_hop_cuc
```

## Definitions

| term | meaning | note |
| --- | --- | --- |
| luc_hop | sáu cặp địa chi tương hợp cố định | thường mang nghĩa kết nối, giữ lại, ngăn trở, triền miên |
| hop_vuong | hào được nguyệt hợp | tăng lực, ít dùng riêng để định ứng kỳ |
| dong_gap_hop | hào động lại bị hợp | thường thành ngăn trở hoặc bị giữ lại |
| que_luc_hop | quẻ có ba cặp hào đối vị tương hợp | đa số là cát, riêng sinh sản lại chủ khó sinh |

```yaml
# TYPE: data | definitions
# SECTION: definitions
definitions:
  - term: luc_hop
    meaning: sau_cap_dia_chi_tuong_hop_co_dinh
    note: thuong_mang_nghia_ket_noi_giu_lai_ngan_tro_trien_mien
  - term: hop_vuong
    meaning: hao_duoc_nguyet_hop
    note: tang_luc_nhung_it_dung_rieng_de_dinh_ung_ky
  - term: dong_gap_hop
    meaning: hao_dong_lai_bi_hop
    note: thuong_bi_giu_lai_hoac_ngan_tro
  - term: que_luc_hop
    meaning: que_co_ba_cap_hao_doi_vi_tuong_hop
    note: da_so_la_cat_rieng_sinh_san_chu_kho_sinh
```

## Lục Hợp Pairs

| branch_a | branch_b | relation |
| --- | --- | --- |
| ty | suu | luc_hop |
| dan | hoi | luc_hop |
| mao | tuat | luc_hop |
| thin | dau | luc_hop |
| ti | than | luc_hop |
| ngo | mui | luc_hop |

```yaml
# TYPE: data | pair_table
# SECTION: pair_table
pair_table:
  - branch_a: ty
    branch_b: suu
    relation: luc_hop
  - branch_a: dan
    branch_b: hoi
    relation: luc_hop
  - branch_a: mao
    branch_b: tuat
    relation: luc_hop
  - branch_a: thin
    branch_b: dau
    relation: luc_hop
  - branch_a: ti
    branch_b: than
    relation: luc_hop
  - branch_a: ngo
    branch_b: mui
    relation: luc_hop
```

## Six Situations

| situation | trigger | effect |
| --- | --- | --- |
| nhat_nguyet_hop_hao | nhat_hoac_nguyet_hop_vao_mot_hao | nguyet_hop_thuong_la_hop_vuong_nhat_hop_can_xet_cat_hung_theo_dung_than |
| hao_cung_hao_hop | trong_que_co_hao_bi_hop_tru | tac_dung_giong_hop_nhat_ich_than_nguyen_than_bi_hop_thi_can_xung_khai_con_ky_than_bi_hop_xung_khai_lai_de_bat_loi |
| hao_dong_cung_bien_hao_tuong_hop | mot_hao_phat_dong_va_hao_bien_quay_lai_hop_no | tao_the_giu_lai_ngan_tro_hoac_rang_buoc |
| que_gap_luc_hop | chinh_que_la_que_luc_hop | da_so_moi_viec_cat_rieng_sinh_san_chu_kho_sinh |
| luc_xung_bien_luc_hop | the_xung_chuyen_sang_the_hop | xu_huong_tu_phan_tan_sang_tu_lai |
| luc_hop_bien_luc_hop | ca_chinh_que_va_bien_que_deu_hop | the_giu_lai_tri_keo_cang_manh |

```yaml
# TYPE: data | situation_rules
# SECTION: situation_rules
situation_rules:
  - situation: nhat_nguyet_hop_hao
    trigger: nhat_hoac_nguyet_hop_vao_mot_hao
    effect: nguyet_hop_thuong_la_hop_vuong_nhat_hop_can_xet_cat_hung_theo_dung_than
  - situation: hao_cung_hao_hop
    trigger: trong_que_co_hao_bi_hop_tru
    effect: tac_dung_giong_hop_nhat_ich_than_nguyen_than_bi_hop_thi_can_xung_khai_con_ky_than_bi_hop_xung_khai_lai_de_bat_loi
  - situation: hao_dong_cung_bien_hao_tuong_hop
    trigger: mot_hao_phat_dong_va_hao_bien_quay_lai_hop_no
    effect: tao_the_giu_lai_ngan_tro_hoac_rang_buoc
  - situation: que_gap_luc_hop
    trigger: chinh_que_la_que_luc_hop
    effect: da_so_moi_viec_cat_rieng_sinh_san_chu_kho_sinh
  - situation: luc_xung_bien_luc_hop
    trigger: the_xung_chuyen_sang_the_hop
    effect: xu_huong_tu_phan_tan_sang_tu_lai
  - situation: luc_hop_bien_luc_hop
    trigger: ca_chinh_que_va_bien_que_deu_hop
    effect: the_giu_lai_tri_keo_cang_manh
```

## Contextual Meanings

| context | condition | interpretation |
| --- | --- | --- |
| benh_moi | dung_than_gap_hop | de_benh_bi_giu_lai_co_the_nang_len_hoac_thanh_man_tinh |
| benh_moi_duoc_xung_khai | dung_than_gap_hop_nhung_co_tha_hao_xung_khai | co_the_hoa_cat_va_giai_the_luu_benh |
| benh_moi_khong_xung_khai | dung_than_gap_hop_ma_khong_duoc_xung_khai | truoc_mat_co_the_do_nhung_de_tai_phat_hoac_luu_di_chung |
| benh_lau | dung_than_gap_hop | giu_menh_lai_benh_co_duong_lui |
| xuat_hanh | hao_dong_gap_hop | co_viec_ngan_tro_kho_di |
| nguoi_di_duong | dung_than_dong_gap_hop | cho_xung_khai_moi_ve_tinh_gap_nhat_hop_thi_ngay_do_ve |
| hon_nhan | dung_than_hoac_tuong_quan_hon_nhan_gap_hop | tham_luyen_tri_keo_co_the_co_ngoai_tinh |
| hao_tinh_gap_nhat_hop | hao_tinh_duoc_hop | thu_ve_giu_lai_khong_phat_tan_ra_ngay |

```yaml
# TYPE: data | contextual_meanings
# SECTION: contextual_meanings
contextual_meanings:
  - context: benh_moi
    condition: dung_than_gap_hop
    interpretation: de_benh_bi_giu_lai_co_the_nang_len_hoac_thanh_man_tinh
  - context: benh_moi_duoc_xung_khai
    condition: dung_than_gap_hop_nhung_co_tha_hao_xung_khai
    interpretation: co_the_hoa_cat_va_giai_the_luu_benh
  - context: benh_moi_khong_xung_khai
    condition: dung_than_gap_hop_ma_khong_duoc_xung_khai
    interpretation: truoc_mat_co_the_do_nhung_de_tai_phat_hoac_luu_di_chung
  - context: benh_lau
    condition: dung_than_gap_hop
    interpretation: giu_menh_lai_benh_co_duong_lui
  - context: xuat_hanh
    condition: hao_dong_gap_hop
    interpretation: co_viec_ngan_tro_kho_di
  - context: nguoi_di_duong
    condition: dung_than_dong_gap_hop
    interpretation: cho_xung_khai_moi_ve_tinh_gap_nhat_hop_thi_ngay_do_ve
  - context: hon_nhan
    condition: dung_than_hoac_tuong_quan_hon_nhan_gap_hop
    interpretation: tham_luyen_tri_keo_co_the_co_ngoai_tinh
  - context: hao_tinh_gap_nhat_hop
    condition: hao_tinh_duoc_hop
    interpretation: thu_ve_giu_lai_khong_phat_tan_ra_ngay
  - context: ky_than_bi_hop_tru
    condition: ky_than_phat_dong_nhung_tam_thoi_bi_hop
    interpretation: den_luc_xung_khai_ky_than_co_the_bat_ra_khac_dung_than_manh_hon
```

## Hop Vocabulary

Nguồn liệt kê các hàm nghĩa cụ thể của hợp — agent dùng để map ngữ cảnh câu hỏi → nghĩa phù hợp:

| meaning_vi | meaning_slug | typical_context |
| --- | --- | --- |
| hội hợp | hoi_hop | gặp gỡ, tụ tập |
| gặp nhau | gap_nhau | hôn nhân, hẹn hò |
| triền miên | trien_mien | bệnh kéo dài, tình cảm kéo dài |
| ngăn trở | ngan_tro | xuất hành, công việc bị cản |
| giữ lại | giu_lai | bệnh lâu được giữ mệnh, người đi chưa về |
| lưu lại | luu_lai | người đi lưu trú, sự việc chưa kết thúc |
| dừng lại | dung_lai | kế hoạch bị hoãn |
| khép lại | khep_lai | quẻ lục hợp — đóng kín, không thoát ra |
| nhân tình | nhan_tinh | hôn nhân có ngoại tình, tham luyến |
| hòa hợp | hoa_hop | mọi việc thuận hòa, ít xung đột |

```yaml
# TYPE: data | hop_vocabulary
# SECTION: hop_vocabulary
hop_vocabulary:
  - meaning_vi: hội hợp
    meaning_slug: hoi_hop
    typical_context: gap_go_tu_tap
  - meaning_vi: gặp nhau
    meaning_slug: gap_nhau
    typical_context: hon_nhan_hen_ho
  - meaning_vi: triền miên
    meaning_slug: trien_mien
    typical_context: benh_keo_dai_tinh_cam_keo_dai
  - meaning_vi: ngăn trở
    meaning_slug: ngan_tro
    typical_context: xuat_hanh_cong_viec_bi_can
  - meaning_vi: giữ lại
    meaning_slug: giu_lai
    typical_context: benh_lau_giu_menh_nguoi_di_chua_ve
  - meaning_vi: lưu lại
    meaning_slug: luu_lai
    typical_context: nguoi_di_luu_tru_su_viec_chua_ket_thuc
  - meaning_vi: dừng lại
    meaning_slug: dung_lai
    typical_context: ke_hoach_bi_hoan
  - meaning_vi: khép lại
    meaning_slug: khep_lai
    typical_context: que_luc_hop_dong_kin_khong_thoat
  - meaning_vi: nhân tình
    meaning_slug: nhan_tinh
    typical_context: hon_nhan_ngoai_tinh_tham_luyen
  - meaning_vi: hòa hợp
    meaning_slug: hoa_hop
    typical_context: moi_viec_thuan_hoa_it_xung_dot
```

## Case Patterns

| scenario | dung_than | trigger_pattern | interpretation | outcome |
| --- | --- | --- | --- | --- |
| benh_lau_gap_bien_que_luc_hop | huynh_de_dau_kim | dung_than_am_dong_ket_hop_ky_than_dong_va_bien_que_luc_hop | benh_lau_gap_hop_co_the_giu_menh_lai_va_co_duong_khoi | benh_da_day_lau_nam_cuoi_cung_khoi |
| du_lich_bi_ngan_tro | phu_mau_ty_thuy | dung_than_phat_dong_nhung_cung_nhat_tuong_hop | y_muon_len_duong_da_co_nhung_bi_su_viec_giu_chan | khong_the_di_du_lich |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: benh_lau_gap_bien_que_luc_hop
    dung_than: huynh_de_dau_kim
    trigger_pattern:
      - dung_than_am_dong
      - ky_than_quan_quy_dong
      - phu_mau_dong_tao_chuoi_tuong_sinh
      - bien_que_luc_hop
    interpretation: benh_lau_gap_hop_co_the_giu_menh_lai_va_co_duong_khoi
    outcome: benh_da_day_lau_nam_cuoi_cung_khoi
  - scenario: du_lich_bi_ngan_tro
    dung_than: phu_mau_ty_thuy
    trigger_pattern:
      - dung_than_phat_dong
      - dung_than_cung_nhat_tuong_hop
      - so_hao_chu_len_duong
    interpretation: y_muon_len_duong_da_co_nhung_bi_su_viec_giu_chan
    outcome: khong_the_di_du_lich
```

## Principles

- `Lục hợp` không mặc định là tốt; tốt xấu phải đọc theo `Dụng thần` và bối cảnh câu hỏi.
- `Bệnh mới` và `bệnh lâu` cho kết luận gần như ngược nhau khi gặp hợp.
- Với `bệnh mới`, gặp hợp mà được `xung khai` mới thật sự hóa cát; nếu không dễ tái phát hoặc để lại di chứng.
- `Động gặp hợp` ưu tiên luận là `ngăn trở`; `tĩnh gặp nhật hợp` ưu tiên luận là `thu về`.
- Khi `ích thần` hoặc `nguyên thần` bị hợp trú, phải chờ `xung khai` mới phát lực rõ.
- `Kị thần` bị hợp trú không mặc định là tốt; đến lúc `xung khai` có thể bật ra khắc `Dụng thần` mạnh hơn.
- Không được gộp `lục hợp` với `tam hợp cục`; một bên là quan hệ cặp, một bên là thế cục ba chi.
