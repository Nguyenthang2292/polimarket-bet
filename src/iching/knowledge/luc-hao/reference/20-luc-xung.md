# Lục Xung: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: luc_xung_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 20-luc-xung.md | cut -c1-16
language: vi
domain: iching
topic: luc_xung
status: active
last_updated: 2026-03-22
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_82_95.md
  direct_from_source:
    - luc_xung
    - sau_loai_tinh_huong_luc_xung
    - thu_tu_muc_do_xau_tot
    - nhat_xung_am_dong_nhat_pha
    - phu_mau_lam_nhat_hon_ky_dinh
    - vi_du_hon_nhan_bat_thuan_ly
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - bang_hoa_six_pairs_va_six_situations
    - severity_ranking_tach_rieng
    - case_pattern_co_canh_bao_overfit
parsing_hint:
  primary_sections:
    - schema
    - definitions
    - pair_table
    - hexagram_list
    - situation_rules
    - severity_ranking
    - case_patterns
    - principles
  preferred_lookup_keys:
    - pair
    - situation
    - severity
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
    - severity_ranking
    - case_patterns
  retrieval_aliases:
    - lục xung
    - nguyệt xung
    - biến xung
    - phản ngâm
    - quẻ lục xung
    - lục hợp biến lục xung
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/14-nhat-than.md
    - src/iching/knowledge/luc-hao/reference/18-luc-hop.md
    - src/iching/knowledge/luc-hao/reference/21-tam-hinh.md
  caution:
    - nhat_xung_trong_file_nay_chi_duoc_giu_o_goc_nhin_luc_xung_muon_phan_biet_am_dong_nhat_pha_phai_link_sang_file_14
    - vi_du_hon_nhan_bat_thuan_ly_khong_duoc_overfit_thanh_quy_tac_tuyet_doi_vi_thuc_te_con_co_moc_hon_ky_khac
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

severity_fields:
  - pattern
  - severity
  - note

case_pattern_fields:
  - scenario
  - dung_than
  - trigger_pattern
  - interpretation
  - caution
  - outcome
```

## Source Boundary

- file này chỉ giữ ownership cho `Lục xung` như một thế xung và các tình huống xung ở cấp chương 15.
- khi cần tách riêng `nhật xung = ám động hay nhật phá`, agent phải ưu tiên `14-nhat-than.md`.
- `Tam hình` không được gộp vào đây dù cùng nói về xung đột; nó là tín hiệu nhẹ hơn và được tách sang `21-tam-hinh.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - six_luc_xung_pairs
    - six_luc_xung_situations
    - severity_ranking
    - case_pattern_bat_thuan_ly
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/14-nhat-than.md: am_dong_vs_nhat_pha
    - src/iching/knowledge/luc-hao/reference/21-tam-hinh.md: tam_hinh
```

## Definitions

| term | meaning | note |
| --- | --- | --- |
| luc_xung | sáu cặp địa chi đối xung | mang nghĩa tách ra, xung khai, xúc động |
| nguyet_pha | hào bị nguyệt xung | là một dạng xung ở trục tháng |
| phan_ngam | hào động biến xung với chính nó | thường luận là bất lợi mạnh |
| que_luc_xung | quẻ có cấu trúc xung mạnh ngay trong bản thể quẻ | thường dễ ra tượng phân ly, dao động |

```yaml
# TYPE: data | definitions
# SECTION: definitions
definitions:
  - term: luc_xung
    meaning: sau_cap_dia_chi_doi_xung
    note: mang_nghia_tach_ra_xung_khai_xuc_dong
  - term: nguyet_pha
    meaning: hao_bi_nguyet_xung
    note: la_mot_dang_xung_o_truc_thang
  - term: phan_ngam
    meaning: hao_dong_bien_xung_voi_chinh_no
    note: thuong_luan_la_bat_loi_manh
  - term: que_luc_xung
    meaning: que_co_cau_truc_xung_manh_ngay_trong_ban_the
    note: thuong_de_ra_tuong_phan_ly_dao_dong
```

## Lục Xung Pairs

| branch_a | branch_b | relation |
| --- | --- | --- |
| ty | ngo | luc_xung |
| suu | mui | luc_xung |
| dan | than | luc_xung |
| mao | dau | luc_xung |
| thin | tuat | luc_xung |
| ti | hoi | luc_xung |

```yaml
# TYPE: data | pair_table
# SECTION: pair_table
pair_table:
  - branch_a: ty
    branch_b: ngo
    relation: luc_xung
  - branch_a: suu
    branch_b: mui
    relation: luc_xung
  - branch_a: dan
    branch_b: than
    relation: luc_xung
  - branch_a: mao
    branch_b: dau
    relation: luc_xung
  - branch_a: thin
    branch_b: tuat
    relation: luc_xung
  - branch_a: ti
    branch_b: hoi
    relation: luc_xung
```

## Lục Xung Hexagram List

| hexagram_name | note |
| --- | --- |
| bat_thuan_can | quẻ lục xung |
| bat_thuan_khon | quẻ lục xung |
| bat_thuan_doai | quẻ lục xung |
| bat_thuan_ton | quẻ lục xung |
| bat_thuan_chan | quẻ lục xung |
| bat_thuan_kham | quẻ lục xung |
| bat_thuan_ly | quẻ lục xung |
| bat_thuan_can_2 | quẻ lục xung (Cấn) |
| loi_thien_dai_trang | quẻ lục xung |
| thien_loi_vo_vong | quẻ lục xung |

```yaml
# TYPE: data | hexagram_list
# SECTION: hexagram_list
hexagram_list:
  - hexagram_name: bat_thuan_can
    label: Bát Thuần Càn
    is_luc_xung: true
  - hexagram_name: bat_thuan_khon
    label: Bát Thuần Khôn
    is_luc_xung: true
  - hexagram_name: bat_thuan_doai
    label: Bát Thuần Đoài
    is_luc_xung: true
  - hexagram_name: bat_thuan_ton
    label: Bát Thuần Tốn
    is_luc_xung: true
  - hexagram_name: bat_thuan_chan
    label: Bát Thuần Chấn
    is_luc_xung: true
  - hexagram_name: bat_thuan_kham
    label: Bát Thuần Khảm
    is_luc_xung: true
  - hexagram_name: bat_thuan_ly
    label: Bát Thuần Ly
    is_luc_xung: true
  - hexagram_name: bat_thuan_can_son
    label: Bát Thuần Cấn
    is_luc_xung: true
  - hexagram_name: loi_thien_dai_trang
    label: Lôi Thiên Đại Tráng
    is_luc_xung: true
  - hexagram_name: thien_loi_vo_vong
    label: Thiên Lôi Vô Vọng
    is_luc_xung: true
```

## Six Situations

| situation | trigger | effect |
| --- | --- | --- |
| muoi_que_luc_xung | ban_the_que_thuoc_nhom_luc_xung | tao_the_phan_tan_ngay_tu_cau_truc_quai |
| luc_hop_bien_luc_xung | the_hop_chuyen_sang_the_xung | tu_giu_lai_chuyen_sang_pha_tan |
| luc_xung_bien_luc_xung | ca_chinh_que_va_bien_que_deu_xung | bat_loi_rat_manh |
| nhat_nguyet_xung_hao | nhat_hoac_nguyet_xung_vao_hao | can_tach_ro_am_dong_nhat_pha_va_nguyet_pha |
| hao_xung_hao | hai_hao_trong_que_doi_xung | mo_nut_that_hoac_pha_the_tuy_boi_canh |
| hao_dong_bien_xung | hao_dong_sinh_bien_hao_xung_lai | phan_ngam_tu_tac_dong_len_chinh_minh |

```yaml
# TYPE: data | situation_rules
# SECTION: situation_rules
situation_rules:
  - situation: muoi_que_luc_xung
    trigger: ban_the_que_thuoc_nhom_luc_xung
    effect: tao_the_phan_tan_ngay_tu_cau_truc_quai
  - situation: luc_hop_bien_luc_xung
    trigger: the_hop_chuyen_sang_the_xung
    effect: tu_giu_lai_chuyen_sang_pha_tan
  - situation: luc_xung_bien_luc_xung
    trigger: ca_chinh_que_va_bien_que_deu_xung
    effect: bat_loi_rat_manh
  - situation: nhat_nguyet_xung_hao
    trigger: nhat_hoac_nguyet_xung_vao_hao
    effect: can_tach_ro_am_dong_nhat_pha_va_nguyet_pha
  - situation: hao_xung_hao
    trigger: hai_hao_trong_que_doi_xung
    effect: mo_nut_that_hoac_pha_the_tuy_boi_canh
  - situation: hao_dong_bien_xung
    trigger: hao_dong_sinh_bien_hao_xung_lai
    effect: phan_ngam_tu_tac_dong_len_chinh_minh
```

## Severity Ranking

| pattern | severity | note |
| --- | --- | --- |
| que_bien_thanh_que_luc_xung_va_luc_xung_bien_luc_xung | rat_cao | giữ sát cách xếp của nguồn: đây là nhóm xấu nhất |
| hao_xung_hao_va_nhat_xung_hao_va_luc_hop_bien_luc_xung | cao | nguồn xếp là nhóm thứ hai |
| hao_dong_bien_xung_va_nguyet_xung_hao | trung_binh_cao | nguồn xếp là nhóm tiếp theo |

```yaml
# TYPE: data | severity_ranking
# SECTION: severity_ranking
severity_ranking:
  - pattern: que_bien_thanh_que_luc_xung_va_luc_xung_bien_luc_xung
    severity: rat_cao
    note: giu_sat_cach_xep_cua_nguon_day_la_nhom_xau_nhat
  - pattern: hao_xung_hao_va_nhat_xung_hao_va_luc_hop_bien_luc_xung
    severity: cao
    note: nguon_xep_la_nhom_thu_hai
  - pattern: hao_dong_bien_xung_va_nguyet_xung_hao
    severity: trung_binh_cao
    note: nguon_xep_la_nhom_tiep_theo
```

## Case Patterns

| scenario | dung_than | trigger_pattern | interpretation | caution | outcome |
| --- | --- | --- | --- | --- | --- |
| hon_nhan_qua_ly_co_tuong_chia_tach | quan_quy_hoi_thuy | dung_than_khong_vong_bi_nguyet_khac_quai_luc_xung | xung_tuong_phan_ly_manh_kho_giu_hon_nhan_ben_vung | can_quan_sat_them_moc_hon_ky_khac_nhu_phu_mau_lam_nhat | cuoi_nam_sau_ly_hon_vi_he_qua_sau_do |
| luc_xung_nhung_van_co_moc_hon_ky | quan_quy_hoi_thuy | que_luc_xung_nhung_phu_mau_lam_nhat_va_cho_tin_hieu_xung_ra_hon_ky | khong_duoc_chi_thay_tuong_phan_ly_ma_bo_qua_moc_hon_nhan_phu_tro | phai_tach_biet_du_bao_hon_ky_va_du_bao_hau_van_hon_nhan | thang_dau_van_ket_hon_sau_do_moi_ung_tuong_phan_ly |

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: hon_nhan_qua_ly_co_tuong_chia_tach
    dung_than: quan_quy_hoi_thuy
    trigger_pattern:
      - dung_than_khong_vong
      - nguyet_khac_dung_than
      - que_luc_xung
      - nhat_hop_vao_dung_than_de_lo_moc_thang_dan
    interpretation: xung_tuong_phan_ly_manh_kho_giu_hon_nhan_ben_vung
    caution: can_quan_sat_them_moc_hon_ky_khac_nhu_phu_mau_lam_nhat_de_tranh_ket_luan_don_tuyen
    outcome: cuoi_nam_van_ket_hon_nhung_sau_do_ly_hon
  - scenario: luc_xung_nhung_van_co_moc_hon_ky
    dung_than: quan_quy_hoi_thuy
    trigger_pattern:
      - que_luc_xung
      - phu_mau_mao_moc_lam_nhat
      - cho_thang_dau_xung_phu_mau_lam_ung_ky_ket_hon
    interpretation: khong_duoc_chi_thay_tuong_phan_ly_ma_bo_qua_moc_hon_nhan_phu_tro
    caution: phai_tach_biet_du_bao_hon_ky_va_du_bao_hau_van_hon_nhan
    outcome: thang_dau_van_ket_hon_sau_do_moi_ung_tuong_phan_ly
```

## Principles

- `Lục xung` mang nghĩa `tách`, `xung khai`, `xúc động`; tốt xấu không tuyệt đối mà phụ thuộc loại việc hỏi.
- `Bệnh gần` thường cần `xung` để tách bệnh; `bệnh lâu` lại sợ xung vì dễ phá thân.
- `Dụng thần biến xung` hoặc `bị nguyệt xung` đa phần bất lợi cho đa số việc.
- `Bị kiện` hoặc `sinh con` là những ngữ cảnh nguồn ghi nhận có thể mừng khi gặp xung.
- Khi gặp `nhật xung`, không được tự động quy về `lục xung`; phải tách xem đó là `ám động` hay `nhật phá`.
- Với bài toán hôn nhân, `quẻ lục xung` cho tượng phân ly mạnh nhưng vẫn phải dò thêm `mốc hôn kỳ` như tín hiệu `Phụ mẫu lâm nhật`, không được kết luận một chiều.
