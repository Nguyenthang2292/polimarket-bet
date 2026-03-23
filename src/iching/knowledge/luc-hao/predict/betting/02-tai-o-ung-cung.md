# Tai o Ung cung la tien cua doi phuong: du lieu chuan hoa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: betting_tai_o_ung_cung_v1
version: "1.0.0"
content_hash: "" # sha256sum 02-tai-o-ung-cung.md | cut -c1-16
language: vi
domain: iching
topic: betting_tai_o_ung_cung
status: active
last_updated: 2026-03-23
source_type: summary
source_coverage:
  primary_source: Luc hao tai van bi phap - Gia Binh Nhien, pages 209-212
  direct_from_source:
    - rule_tai_o_ung_cung_la_tien_doi_phuong
    - rule_tai_phuc_tang_ung_cung
    - vi_du_5_3_choi_bai_tai_phuc_ung_huynh_cuop
    - vi_du_5_4_choi_bai_tai_phuc_ung_quan_tiet
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - case_patterns_voi_bang_que_goc
parsing_hint:
  primary_sections:
    - schema
    - core_rules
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
  verified_from:
    - Luc hao tai van bi phap - Gia Binh Nhien, pages 209-212
  recommended_chunk_units:
    - core_rules
    - case_patterns
  retrieval_aliases:
    - tai o ung cung
    - tien cua doi phuong
    - von cua nguoi khac
    - tai phuc tang ung cung
    - huynh de cuop tai
  should_link_with:
    - 00-tong-quan.md
    - 01-tai-o-the-cung.md
    - 03-tai-dong-sinh-nguoi-khac.md
  reference_links:
    - reference/04-luc-than.md
    - reference/06-the-ung.md
    - reference/08-phi-phuc.md
  caution:
    - tai_ung_bi_khac_la_doi_phuong_thua_tuc_la_ta_thang
    - the_lam_huynh_vuong_dong_cuop_tai_ung_la_thang_khong_phai_thua
    - phai_kiem_tra_tai_phuc_tang_neu_the_ung_deu_khong_co_tai
```

## Source Boundary

- file nay giu ownership cho Rule 2: Tai o Ung cung la tien cua doi phuong.
- bao gom ca truong hop Tai phuc tang tai Ung cung.
- Tai o The cung: xem `01-tai-o-the-cung.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - rule_tai_o_ung_cung
    - tai_phuc_tang_tai_ung_cung
    - huynh_de_cuop_tai_ung
  delegates_to:
    - 01-tai-o-the-cung.md: tai_o_the_cung
    - 03-tai-dong-sinh-nguoi-khac.md: tai_dong_sinh_nguoi_khac
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
rule_fields:
  - rule
  - condition
  - effect

case_pattern_fields:
  - scenario
  - ngay_thang
  - que_chinh
  - que_bien
  - hexagram_table
  - dung_than
  - trigger_pattern
  - interpretation
  - outcome
```

## Core Rules

| rule | condition | effect |
| --- | --- | --- |
| tai_ung_cung_la_tien_doi_phuong | The tai xuat hien tai Ung cung (hao 1, 2, 3) | Tai nay la von cua nguoi khac |
| tai_phuc_tang_ung_cung | The Ung deu khong co Tai, Tai phuc tang tai Ung cung | Tai phuc tang nay la von cua nguoi khac |
| tai_ung_bi_khac_che | The tai Ung cung bi Huynh de khac, Quy tiet khi | Nguoi khac thua tien = ta thang |
| tai_ung_sinh_vuong | The tai Ung cung sinh vuong khong bi khac che | Nguoi khac thang tien = ta thua |
| the_lam_huynh_cuop_tai_ung | Hao The lam Huynh de vuong dong, Tai phuc tang Ung cung | Ta cuop tien cua nguoi khac = thang |
| quan_dong_tiet_tai_ung | Hao Quan phat dong tiet khi Tai o Ung cung | Tien nguoi khac bi tiet, nguoi khac thua = ta thang |
| tai_ung_vuong_thang_nhieu | The tai Ung cung cang vuong | Nguoi khac thua cang nhieu = ta thang cang nhieu |

```yaml
# TYPE: data | core_rules
# SECTION: core_rules
core_rules:
  - rule: tai_ung_cung_la_tien_doi_phuong
    condition: the_tai_xuat_hien_tai_ung_cung
    effect: tai_nay_la_von_cua_nguoi_khac
  - rule: tai_phuc_tang_ung_cung
    condition: the_ung_deu_khong_co_tai_tai_phuc_tang_tai_ung_cung
    effect: tai_phuc_tang_nay_la_von_cua_nguoi_khac
  - rule: tai_ung_bi_khac_che
    condition: the_tai_ung_cung_bi_huynh_de_khac_hoac_quy_tiet_khi
    effect: nguoi_khac_thua_tien_tuc_la_ta_thang
  - rule: tai_ung_sinh_vuong
    condition: the_tai_ung_cung_sinh_vuong_khong_bi_khac_che
    effect: nguoi_khac_thang_tien_tuc_la_ta_thua
  - rule: the_lam_huynh_cuop_tai_ung
    condition: hao_the_lam_huynh_de_vuong_dong_tai_phuc_tang_ung_cung
    effect: ta_cuop_tien_cua_nguoi_khac_la_thang
  - rule: quan_dong_tiet_tai_ung
    condition: hao_quan_phat_dong_tiet_khi_tai_o_ung_cung
    effect: tien_nguoi_khac_bi_tiet_nguoi_khac_thua_la_ta_thang
  - rule: tai_ung_vuong_thang_nhieu
    condition: the_tai_ung_cung_cang_vuong
    effect: nguoi_khac_thua_cang_nhieu_ta_thang_cang_nhieu
```

## Case Patterns

### Vi du 5-3: Choi bai - The lam Huynh vuong dong cuop Tai phuc tang Ung

**Ngay thang:** Ngay Mau Than thang Ti (Tuan khong Dan Mao)

**Que:** Kham cung: Trach Hoa Cach bien Thuy Hoa Ky Te

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | Quan Quy | Mui-Tho | | | Huynh De | Ty-Thuy | Chu Tuoc |
| 5 | | Phu Mau | Dau-Kim | | | Quan Quy | Tuat-Tho | Thanh Long |
| 4 | The | Huynh De | Hoi-Thuy | | ○ | Phu Mau | Than-Kim | Huyen Vu |
| 3 | | Huynh De | Hoi-Thuy | Tai-Ngo | | Huynh De | Hoi-Thuy | Bach Ho |
| 2 | | Quan Quy | Suu-Tho | | | Quan Quy | Suu-Tho | Dang Xa |
| 1 | Ung | Tu Ton | Mao-Moc | | | Tu Ton | Mao-Moc | Cau Tran |

**Giai doan:**
- Co the khang dinh, 90% du doan su se doan thua tien vi hao The lam Huynh de vuong dong → tuong xau. NHUNG thuc te la THANG.
- Trong que The tai khong xuat hien, phuc tang tai Ung cung → la tien von cua nguoi khac.
- Hao The lam Huynh de vuong dong → ro rang la ta cuop tien cua nguoi khac → thang.
- The tai lam Nguyet kien vuong → cang vuong thi ta cuop cang nhieu → thang lon.

**Nghiem chung:** Thang hon 40 nguyen. Neu The tai phuc tang tai The cung thi chac chan thua.

### Vi du 5-4: Choi bai - Tai phuc tang Ung, Quan dong tiet khi Tai

**Ngay thang:** Ngay Binh Dan thang Ngo (Tuan khong Tuat Hoi)

**Que:** Kham cung: Trach Hoa Cach bien Trach Thien Quai

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | Quan Quy | Mui-Tho | | | Quan Quy | Mui-Tho | Thanh Long |
| 5 | | Phu Mau | Dau-Kim | | | Phu Mau | Dau-Kim | Huyen Vu |
| 4 | The | Huynh De | Hoi-Thuy | | | Huynh De | Hoi-Thuy | Bach Ho |
| 3 | | Huynh De | Hoi-Thuy | Tai-Ngo | | Quan Quy | Thin-Tho | Dang Xa |
| 2 | | Quan Quy | Suu-Tho | | x | Tu Ton | Dan-Moc | Cau Tran |
| 1 | Ung | Tu Ton | Mao-Moc | | | Huynh De | Ty-Thuy | Chu Tuoc |

**Giai doan:**
- Hao Tai phuc tang o Ung cung → tien von cua nguoi khac.
- Hao The yen tinh tuan khong → khong the cuop duoc Tai o Ung cung.
- NHUNG hao Quan phat dong tiet khi Tai → tien cua nguoi khac it, bi tiet khi → nguoi khac thua tien → di nhien ta thang.
- The tai vuong tuong → nguoi khac thua nhieu tien → ta thang nhieu → thang lon.

**Nghiem chung:** Thang hon 50 nguyen.

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: choi_bai_the_huynh_vuong_dong_cuop_tai_phuc_ung
    vi_du: "5-3"
    ngay_thang: "Ngay Mau Than thang Ti (Tuan khong Dan Mao)"
    que_chinh: Trach Hoa Cach
    que_bien: Thuy Hoa Ky Te
    cung: Kham
    dung_than: the_tai_ngo_hoa_phuc_tang_tai_ung_cung
    trigger_pattern:
      - tai_phuc_tang_tai_ung_cung_la_von_nguoi_khac
      - hao_the_lam_huynh_de_vuong_dong
      - the_tai_lam_nguyet_kien_vuong
      - huynh_dong_cuop_tai_ung_la_thang
    interpretation: the_lam_huynh_vuong_dong_cuop_tai_phuc_tang_ung_cung_tai_cang_vuong_thang_cang_nhieu
    outcome: thang_hon_40_nguyen
  - scenario: choi_bai_tai_phuc_ung_quan_dong_tiet_khi
    vi_du: "5-4"
    ngay_thang: "Ngay Binh Dan thang Ngo (Tuan khong Tuat Hoi)"
    que_chinh: Trach Hoa Cach
    que_bien: Trach Thien Quai
    cung: Kham
    dung_than: the_tai_ngo_hoa_phuc_tang_tai_ung_cung
    trigger_pattern:
      - tai_phuc_tang_ung_cung_la_von_nguoi_khac
      - hao_the_yen_tinh_tuan_khong_khong_cuop_duoc
      - hao_quan_phat_dong_tiet_khi_tai
      - the_tai_vuong_tuong_nguoi_khac_thua_nhieu
    interpretation: quan_dong_tiet_tai_ung_nguoi_khac_thua_ta_thang_tai_vuong_thang_lon
    outcome: thang_hon_50_nguyen
```

## Principles

- Tai o Ung cung (hoac phuc tang tai Ung cung) la tien von cua nguoi khac.
- Tai Ung bi khac che/tiet khi = nguoi khac thua = ta thang. Tai Ung sinh vuong = nguoi khac thang = ta thua.
- The lam Huynh vuong dong cuop Tai Ung = thang (khac voi phan doan binh thuong coi Huynh la xau).
- Quan dong tiet khi Tai Ung = nguoi khac mat tien = ta thang.
- Tai Ung cang vuong → nguoi khac thua cang nhieu → ta thang cang nhieu.
- Neu The Ung deu khong co Tai → xem Tai phuc tang: phuc The = von ta, phuc Ung = von nguoi khac.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Tai o Ung cung (hoac phuc tang tai Ung cung) la tien von cua nguoi khac."
  - id: p2
    rule: "Tai Ung bi khac/tiet = nguoi khac thua = ta thang. Tai Ung sinh vuong = nguoi khac thang = ta thua."
  - id: p3
    rule: "The lam Huynh vuong dong cuop Tai Ung = thang (Huynh khong phai xau trong betting)."
  - id: p4
    rule: "Quan dong tiet khi Tai Ung = nguoi khac mat tien = ta thang."
  - id: p5
    rule: "Tai Ung cang vuong thi nguoi khac thua cang nhieu, ta thang cang nhieu."
  - id: p6
    rule: "The Ung deu khong Tai → tra phuc tang: phuc The = von ta, phuc Ung = von nguoi khac."
```
