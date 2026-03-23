# Tai o The cung la von cua ta: du lieu chuan hoa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: betting_tai_o_the_cung_v1
version: "1.0.0"
content_hash: "" # sha256sum 01-tai-o-the-cung.md | cut -c1-16
language: vi
domain: iching
topic: betting_tai_o_the_cung
status: active
last_updated: 2026-03-23
source_type: summary
source_coverage:
  primary_source: Luc hao tai van bi phap - Gia Binh Nhien, pages 206-209, 216-217
  direct_from_source:
    - rule_tai_o_the_cung_la_von_cua_ta
    - vi_du_5_1_choi_bai_tai_phuc_tang_the
    - vi_du_5_2_choi_bai_tai_luong_hien
    - vi_du_5_8_danh_bai_bat_thuan_khon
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
    - Luc hao tai van bi phap - Gia Binh Nhien, pages 206-209, 216-217
  recommended_chunk_units:
    - core_rules
    - case_patterns
  retrieval_aliases:
    - tai o the cung
    - von cua ta
    - the tai tri the
    - tai phuc tang the cung
    - tien cua ta
  should_link_with:
    - 00-tong-quan.md
    - 02-tai-o-ung-cung.md
    - 03-tai-dong-sinh-nguoi-khac.md
  reference_links:
    - reference/04-luc-than.md
    - reference/06-the-ung.md
    - reference/08-phi-phuc.md
    - reference/15-khong-vong.md
    - reference/22-phan-ngam-phuc-ngam.md
  caution:
    - the_tai_vuong_o_the_cung_nhung_am_dong_sinh_ung_van_la_thua_tien
    - tai_luong_hien_trong_betting_lay_tai_o_the_cung_lam_dung_than_khong_phai_tai_dong
```

## Source Boundary

- file nay giu ownership cho Rule 1: Tai o The cung la von cua ta.
- bao gom ca truong hop The tai phuc tang tai The cung.
- truong hop Tai dong sinh nguoi khac: xem `03-tai-dong-sinh-nguoi-khac.md`.
- Tai o Ung cung: xem `02-tai-o-ung-cung.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - rule_tai_o_the_cung
    - tai_phuc_tang_tai_the_cung
    - tai_luong_hien_lay_tai_o_the_cung
  delegates_to:
    - 02-tai-o-ung-cung.md: tai_o_ung_cung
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
| tai_the_cung_la_von_ta | The tai xuat hien tai The cung (hao 4, 5, 6) | Tai nay la tien von cua ta |
| tai_phuc_tang_the_cung | The Ung deu khong co Tai, Tai phuc tang tai The cung | Tai phuc tang nay van la von cua ta |
| tai_the_bi_khac_che | The tai bi Huynh de khac, Quy tiet khi, gap khong pha | Tien cua ta khong co = thua tien |
| tai_the_sinh_vuong | The tai sinh vuong khong bi khong pha | Tien cua ta tang nhieu = thang tien |
| tai_the_am_dong_sinh_ung | The tai lam Nhat kien am dong sinh hao Ung | Tien cua ta chay den tay nguoi khac = thua tien |
| tai_luong_hien_lay_the_cung | Tai luong hien trong que betting | Lay Tai o The cung lam Dung than, KHONG lay Tai dong o Ung cung |

```yaml
# TYPE: data | core_rules
# SECTION: core_rules
core_rules:
  - rule: tai_the_cung_la_von_ta
    condition: the_tai_xuat_hien_tai_the_cung
    effect: tai_nay_la_tien_von_cua_ta
  - rule: tai_phuc_tang_the_cung
    condition: the_ung_deu_khong_co_tai_tai_phuc_tang_tai_the_cung
    effect: tai_phuc_tang_nay_van_la_von_cua_ta
  - rule: tai_the_bi_khac_che
    condition: the_tai_bi_huynh_de_khac_hoac_quy_tiet_khi_hoac_gap_khong_pha
    effect: tien_cua_ta_khong_co_la_tuong_thua_tien
  - rule: tai_the_sinh_vuong
    condition: the_tai_sinh_vuong_khong_bi_khong_pha
    effect: tien_cua_ta_tang_nhieu_la_thang_tien
  - rule: tai_the_am_dong_sinh_ung
    condition: the_tai_lam_nhat_kien_am_dong_sinh_hao_ung
    effect: tien_cua_ta_chay_den_tay_nguoi_khac_la_thua_tien
  - rule: tai_luong_hien_lay_the_cung
    condition: tai_luong_hien_trong_que_betting
    effect: lay_tai_o_the_cung_lam_dung_than_khong_lay_tai_dong_o_ung_cung
```

## Case Patterns

### Vi du 5-1: Choi bai - Tai phuc tang duoi The, am dong sinh Ung

**Ngay thang:** Ngay Canh Ty thang Ti (Tuan khong Thin Ti)

**Que:** Can cung: Thien Trach Ly bien Hoa Trach Khue

| Hao | T/U | Luc Than | Chi | Phuc | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|
| 6 | | Huynh De | Tuat-Tho | | Phu Mau | Ti-Hoa | Dang Xa |
| 5 | The | Tu Ton | Than-Kim | Tai-Ty ○ | Huynh De | Mui-Tho | Cau Tran |
| 4 | | Phu Mau | Ngo-Hoa | | Tu Ton | Dau-Kim | Chu Tuoc |
| 3 | | Huynh De | Suu-Tho | | Huynh De | Suu-Tho | Thanh Long |
| 2 | Ung | Quan Quy | Mao-Moc | | Quan Quy | Mao-Moc | Huyen Vu |
| 1 | | Phu Mau | Ti-Hoa | | Phu Mau | Ti-Hoa | Bach Ho |

**Giai doan:**
- Neu lay The Ung de xem: The phat dong hoa hoi dau sinh, mac du huu tu nhung huu luc, dong ma khac Ung → theo co phap minh se thang. NHUNG thuc te THUA 10 nguyen.
- Ly do: Trong que khong Tai, ma phuc tang duoi hao The. Tai nay la tien von cua ta.
- The tai lam Nhat kien la am dong, lai sinh hao Ung → tien cua ta chay den tay nguoi khac → thua tien.
- Thuy so la 1, cho nen thua 10 nguyen.

**Nghiem chung:** Thua 10 nguyen.

### Vi du 5-2: Choi bai - Tai luong hien, lay Tai o The cung

**Ngay thang:** Ngay Tan Suu thang Ti (Tuan khong Thin Ti)

**Que:** Khon cung: Dia Thien Thai bien Phong Thien Tieu Suc

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | Ung | Tu Ton | Dau-Kim | | x | Quan Quy | Mao-Moc | Dang Xa |
| 5 | | The Tai | Hoi-Thuy | | x | Phu Mau | Ti-Hoa | Cau Tran |
| 4 | | Huynh De | Suu-Tho | | | Huynh De | Mui-Tho | Chu Tuoc |
| 3 | The | Huynh De | Thin-Tho | | | Huynh De | Thin-Tho | Thanh Long |
| 2 | | Quan Quy | Dan-Moc | Phu-Ty | | Quan Quy | Dan-Moc | Huyen Vu |
| 1 | | The Tai | Ty-Thuy | | | The Tai | Ty-Thuy | Bach Ho |

**Giai doan:**
- Tai luong hien: The tai Hoi thuy phat dong (Ung cung), The tai Ty thuy yen tinh (The cung).
- Binh thuong Dung than luong hien lay hao dong. NHUNG du doan betting co bien hoa: Tai phat dong tai Ung cung khong sinh The → la tien cua nguoi khac.
- The tai Ty thuy tai The cung la tien von cua ta → lay lam Dung than.
- The tai Ty thuy bi Nhat khac → khong tot.
- Tu ton Dau kim phat dong nhung uu tien sinh The tai phat dong o Ung cung (cung cap bac dong), khong sinh Ty thuy o The cung.
- Ket luan: Tai Ung phung sinh, nguoi khac nhieu tien hon; Tai The bi khac → thua tien. May man Tai huu tu nen khong thua nhieu.

**Nghiem chung:** Thua 4 nguyen.

### Vi du 5-8: Danh bai - Tai The cung vuong nhung am dong sinh Ung

**Ngay thang:** Ngay Ky Ti thang Ty (Tuan khong Tuat Hoi)

**Que:** Khon cung: Bat Thuan Khon (que tinh)

| Hao | T/U | Luc Than | Chi | Phuc | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|
| 6 | The | Tu Ton | Dau-Kim | | Tu Ton | Dau-Kim | Cau Tran |
| 5 | | The Tai | Hoi-Thuy | | The Tai | Hoi-Thuy | Chu Tuoc |
| 4 | | Huynh De | Suu-Tho | | Huynh De | Suu-Tho | Thanh Long |
| 3 | Ung | Quan Quy | Mao-Moc | | Quan Quy | Mao-Moc | Huyen Vu |
| 2 | | Phu Mau | Ti-Hoa | | Phu Mau | Ti-Hoa | Bach Ho |
| 1 | | Huynh De | Mui-Tho | | Huynh De | Mui-Tho | Dang Xa |

**Giai doan:**
- The tai Hoi Thuy o The cung la von cua chu que, vuong tuong duoc Nguyet kien cung phu.
- Trong que khong co khac che → von la tuong thang tien.
- NHUNG The tai Hoi thuy bi Nhat xung la am dong, sinh hao Ung Mao moc → tien cua ta chay vao tui nguoi khac → nhat dinh se thua.
- The tai vuong tuong la thua rat nhieu.
- Que la luc xung nen thoi gian danh bac khong dai.

**Nghiem chung:** Thua tien, choi bai khong lau vi cai nhau ma giai tan.

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: choi_bai_tai_phuc_tang_the_am_dong_sinh_ung
    vi_du: "5-1"
    ngay_thang: "Ngay Canh Ty thang Ti (Tuan khong Thin Ti)"
    que_chinh: Thien Trach Ly
    que_bien: Hoa Trach Khue
    cung: Can
    dung_than: the_tai_ty_thuy_phuc_tang_duoi_the
    trigger_pattern:
      - que_khong_tai_phuc_tang_duoi_hao_the
      - tai_lam_nhat_kien_am_dong
      - am_dong_sinh_hao_ung
      - the_dong_hoa_hoi_dau_sinh_nhung_khong_cuu_duoc
    interpretation: tai_phuc_tang_la_von_ta_nhung_am_dong_sinh_ung_tien_chay_sang_nguoi_khac
    outcome: thua_10_nguyen
  - scenario: choi_bai_tai_luong_hien_lay_the_cung
    vi_du: "5-2"
    ngay_thang: "Ngay Tan Suu thang Ti (Tuan khong Thin Ti)"
    que_chinh: Dia Thien Thai
    que_bien: Phong Thien Tieu Suc
    cung: Khon
    dung_than: the_tai_ty_thuy_tai_the_cung
    trigger_pattern:
      - tai_luong_hien_lay_tai_the_cung_lam_dung_than
      - tai_ung_cung_phat_dong_khong_phai_tien_ta
      - the_tai_ty_thuy_bi_nhat_khac
      - tu_ton_dong_uu_tien_sinh_tai_dong_khong_sinh_tai_tinh
    interpretation: tai_the_bi_khac_tai_ung_phung_sinh_nguoi_khac_nhieu_tien_hon
    outcome: thua_4_nguyen
  - scenario: danh_bai_tai_the_vuong_am_dong_sinh_ung
    vi_du: "5-8"
    ngay_thang: "Ngay Ky Ti thang Ty (Tuan khong Tuat Hoi)"
    que_chinh: Bat Thuan Khon
    que_bien: Bat Thuan Khon
    cung: Khon
    dung_than: the_tai_hoi_thuy_tai_the_cung
    trigger_pattern:
      - the_tai_vuong_tuong_duoc_nguyet_kien_cung_phu
      - khong_co_khac_che_trong_que
      - nhat_xung_thanh_am_dong
      - am_dong_sinh_hao_ung_mao_moc
    interpretation: tai_vuong_nhung_am_dong_sinh_ung_tien_chay_sang_nguoi_khac_thua_nhieu
    outcome: thua_tien_nhieu_giai_tan_som_do_luc_xung
```

## Principles

- Tai o The cung (hoac phuc tang tai The cung) la tien von cua ta.
- Tai luong hien trong betting: lay Tai o The cung lam Dung than, KHONG lay Tai dong o Ung cung.
- The tai bi Huynh khac, Quy tiet, khong pha → thua tien. The tai sinh vuong khong bi khong pha → thang tien.
- The tai am dong sinh hao Ung → du vuong van la thua tien (tien chay sang nguoi khac).
- The tai cang vuong ma am dong sinh Ung thi thua cang nhieu.
- Hao dong cung cap bac uu tien sinh/khac hao dong hon hao tinh.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Tai o The cung (hoac phuc tang tai The cung) la tien von cua ta."
  - id: p2
    rule: "Tai luong hien trong betting: lay Tai o The cung lam Dung than, KHONG lay Tai dong."
  - id: p3
    rule: "The tai bi Huynh khac, Quy tiet, khong pha = thua. The tai sinh vuong khong bi khong pha = thang."
  - id: p4
    rule: "The tai am dong sinh Ung = du vuong van thua (tien chay sang nguoi khac)."
  - id: p5
    rule: "The tai cang vuong ma am dong sinh Ung thi thua cang nhieu."
  - id: p6
    rule: "Hao dong cung cap bac uu tien sinh/khac hao dong hon hao tinh."
```
