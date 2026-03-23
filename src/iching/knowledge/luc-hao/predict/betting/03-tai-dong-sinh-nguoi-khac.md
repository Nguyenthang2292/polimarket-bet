# The tai phat dong sinh nguoi khac thi hi khac che: du lieu chuan hoa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: betting_tai_dong_sinh_nguoi_khac_v1
version: "1.0.0"
content_hash: "" # sha256sum 03-tai-dong-sinh-nguoi-khac.md | cut -c1-16
language: vi
domain: iching
topic: betting_tai_dong_sinh_nguoi_khac
status: active
last_updated: 2026-03-23
source_type: summary
source_coverage:
  primary_source: Luc hao tai van bi phap - Gia Binh Nhien, pages 212-214
  direct_from_source:
    - rule_the_tai_dong_sinh_nguoi_khac_hi_khac_che
    - rule_tai_ung_dong_sinh_the
    - vi_du_5_5_choi_bai_tai_the_dong_sinh_quan
    - vi_du_5_6_choi_bai_tai_ung_dong_sinh_the_bi_khac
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
    - Luc hao tai van bi phap - Gia Binh Nhien, pages 212-214
  recommended_chunk_units:
    - core_rules
    - case_patterns
  retrieval_aliases:
    - tai dong sinh nguoi khac
    - the tai dong sinh ung
    - tai am dong sinh ung
    - tai ung dong sinh the
    - hi khac che
    - cach doan dao nguoc
  should_link_with:
    - 00-tong-quan.md
    - 01-tai-o-the-cung.md
    - 02-tai-o-ung-cung.md
  reference_links:
    - reference/04-luc-than.md
    - reference/06-the-ung.md
    - reference/17-sinh-khac-hao-dong-tinh.md
    - reference/22-phan-ngam-phuc-ngam.md
  caution:
    - rule_nay_dao_nguoc_hoan_toan_logic_binh_thuong
    - tai_bi_khac_nguoc_lai_thang_tai_vuong_nguoc_lai_thua
    - ap_dung_khi_tai_DONG_SINH_hao_doi_phuong_khong_phai_moi_truong_hop
```

## Source Boundary

- file nay giu ownership cho Rule 3: The tai phat dong sinh nguoi khac thi hi khac che.
- bao gom ca truong hop Tai Ung dong sinh The (dao chieu).
- Rule 1 va 2 (Tai thuoc ve ai): xem `01` va `02`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - rule_tai_the_dong_sinh_ung
    - rule_tai_ung_dong_sinh_the
    - logic_dao_nguoc_khi_tai_dong_sinh_doi_phuong
  delegates_to:
    - 01-tai-o-the-cung.md: tai_o_the_cung_co_ban
    - 02-tai-o-ung-cung.md: tai_o_ung_cung_co_ban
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
| tai_the_dong_sinh_ung | The tai o The cung phat dong/am dong/lam Nhat Nguyet sinh hao Ung hoac hao dong | Tien cua ta den cho nguoi khac = LOGIC DAO NGUOC |
| tai_the_sinh_ung_bi_khac_thi_thang | Tai The dong sinh Ung + Tai bi khac che | Tai khong the sinh Ung duoc = ta thang |
| tai_the_sinh_ung_vuong_thi_thua | Tai The dong sinh Ung + Tai vuong tuong duoc sinh tro | Tai cang vuong thua cang nhieu |
| tai_ung_dong_sinh_the | The tai o Ung cung phat dong sinh hao The | Tien nguoi khac den tay ta = LOGIC DAO NGUOC |
| tai_ung_sinh_the_vuong_thi_thang | Tai Ung dong sinh The + Tai vuong tuong | Tien chay den nhieu = ta thang |
| tai_ung_sinh_the_bi_khac_thi_thua | Tai Ung dong sinh The + Tai bi khac che | Tien den tay ta bi cat dut = ta thua |

```yaml
# TYPE: data | core_rules
# SECTION: core_rules
core_rules:
  - rule: tai_the_dong_sinh_ung
    condition: the_tai_o_the_cung_phat_dong_am_dong_lam_nhat_nguyet_sinh_hao_ung_hoac_hao_dong
    effect: tien_cua_ta_den_cho_nguoi_khac_LOGIC_DAO_NGUOC
  - rule: tai_the_sinh_ung_bi_khac_thi_thang
    condition: tai_the_dong_sinh_ung_va_tai_bi_khac_che
    effect: tai_khong_the_sinh_ung_duoc_ta_thang
  - rule: tai_the_sinh_ung_vuong_thi_thua
    condition: tai_the_dong_sinh_ung_va_tai_vuong_tuong_duoc_sinh_tro
    effect: tai_cang_vuong_thua_cang_nhieu
  - rule: tai_ung_dong_sinh_the
    condition: the_tai_o_ung_cung_phat_dong_sinh_hao_the
    effect: tien_nguoi_khac_den_tay_ta_LOGIC_DAO_NGUOC
  - rule: tai_ung_sinh_the_vuong_thi_thang
    condition: tai_ung_dong_sinh_the_va_tai_vuong_tuong
    effect: tien_chay_den_nhieu_ta_thang
  - rule: tai_ung_sinh_the_bi_khac_thi_thua
    condition: tai_ung_dong_sinh_the_va_tai_bi_khac_che
    effect: tien_den_tay_ta_bi_cat_dut_ta_thua
```

## Case Patterns

### Vi du 5-5: Choi bai - Tai The dong sinh Quan, Nhat xung giam thiet hai

**Ngay thang:** Ngay Giap Thin thang Ti (Tuan khong Dan Mao)

**Que:** Chan cung: Thuy Phong Tinh bien Dia Thuy Su

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | Phu Mau | Ty-Thuy | | | Quan Quy | Dau-Kim | Huyen Vu |
| 5 | The | The Tai | Tuat-Tho | | ○ | Phu Mau | Hoi-Thuy | Bach Ho |
| 4 | | Quan Quy | Than-Kim | Tu-Ngo | | The Tai | Suu-Tho | Dang Xa |
| 3 | | Quan Quy | Dau-Kim | | ○ | Tu Ton | Ngo-Hoa | Cau Tran |
| 2 | Ung | Phu Mau | Hoi-Thuy | Huynh-Dan | | The Tai | Thin-Tho | Chu Tuoc |
| 1 | | The Tai | Suu-Tho | | | Huynh De | Dan-Moc | Thanh Long |

**Giai doan:**
- Hao The lam The tai Tuat tho → la tien cua ta.
- Phat dong sinh hao Quan Dau kim → tien cua ta den tay nguoi khac → thua tien.
- Lai duoc Nguyet kien sinh vuong → luc dau thua nhieu.
- NHUNG may co Nhat xung (xung thi tan) → chi mat it ma thoi.
- Neu hao The The tai Tuat tho bi Nhat Nguyet hao dong lam Dan Mao moc den khac che → nguoc lai la thang tien.

**Nghiem chung:** Thua 5 nguyen.

### Vi du 5-6: Choi bai - Tai Ung dong sinh The nhung bi khac, dao nguoc thanh thua

**Ngay thang:** Ngay Quy Mui thang Tuat (Tuan khong Than Dau)

**Que:** Khon cung: Thuy Dia Ti bien Phong Dia Quan

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | Ung | The Tai | Ty-Thuy | | x | Quan Quy | Mao-Moc | Bach Ho |
| 5 | | Huynh De | Tuat-Tho | | | Phu Mau | Ti-Hoa | Dang Xa |
| 4 | | Tu Ton | Than-Kim | | | Huynh De | Mui-Tho | Cau Tran |
| 3 | The | Quan Quy | Mao-Moc | | | Quan Quy | Mao-Moc | Chu Tuoc |
| 2 | | Phu Mau | Ti-Hoa | | | Phu Mau | Ti-Hoa | Thanh Long |
| 1 | | Huynh De | Mui-Tho | | | Huynh De | Mui-Tho | Huyen Vu |

**Giai doan:**
- Neu doan binh thuong: The tai o Ung cung bi Nhat Nguyet khac che → nguoi khac thua → ta thang. NHUNG khong dung.
- The tai tai Ung cung PHAT DONG sinh hao The → cach doan binh thuong khong dung.
- Tai Ung dong sinh The = tien cua nguoi khac den trong tay ta → vuong tuong la chay den nhieu, huu tu thi it.
- NHUNG The tai Ung cung huu tu lai bi Nhat Nguyet khac che → tien den tay ta bi cat dut → ta khong the lay duoc tien cua nguoi khac.
- Cho nen nguoc lai chu thua tien. Huu tu bi cat dut tien khong nhieu → khong thua nhieu.

**Nghiem chung:** Thua 2 nguyen.

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: choi_bai_tai_the_dong_sinh_quan_nhat_xung_giam
    vi_du: "5-5"
    ngay_thang: "Ngay Giap Thin thang Ti (Tuan khong Dan Mao)"
    que_chinh: Thuy Phong Tinh
    que_bien: Dia Thuy Su
    cung: Chan
    dung_than: the_tai_tuat_tho_tai_the_cung
    trigger_pattern:
      - the_tai_tuat_tho_lam_the_phat_dong
      - dong_sinh_hao_quan_dau_kim
      - tien_ta_den_tay_nguoi_khac
      - nguyet_sinh_vuong_luc_dau_thua_nhieu
      - nhat_xung_tan_giam_thiet_hai
    interpretation: tai_the_dong_sinh_quan_la_thua_may_nhat_xung_giam_bot
    outcome: thua_5_nguyen
  - scenario: choi_bai_tai_ung_dong_sinh_the_bi_khac_dao_nguoc
    vi_du: "5-6"
    ngay_thang: "Ngay Quy Mui thang Tuat (Tuan khong Than Dau)"
    que_chinh: Thuy Dia Ti
    que_bien: Phong Dia Quan
    cung: Khon
    dung_than: the_tai_ty_thuy_tai_ung_cung
    trigger_pattern:
      - tai_ung_phat_dong_sinh_hao_the
      - tien_nguoi_khac_den_tay_ta
      - tai_huu_tu_bi_nhat_nguyet_khac_che
      - tien_den_ta_bi_cat_dut
    interpretation: tai_ung_dong_sinh_the_nhung_bi_khac_tien_bi_cat_dut_nguoc_lai_thua
    outcome: thua_2_nguyen
```

## Principles

- Khi The tai DONG SINH hao doi phuong (Ung, hao dong), logic phan doan DAO NGUOC hoan toan.
- Tai The dong sinh Ung = tien ta chay sang nguoi khac. Luc nay: bi khac → thang, vuong → thua.
- Tai Ung dong sinh The = tien nguoi khac den ta. Luc nay: vuong → thang, bi khac → thua.
- Day la dieu khac biet lon nhat voi du doan tai van thong thuong.
- Phai xac dinh ro: The tai co DONG SINH hao doi phuong hay khong, truoc khi ap dung bat ky rule nao.
- Nhat xung co the "tan" bot luc cua Tai, giam thiet hai khi thua.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Khi The tai DONG SINH hao doi phuong, logic phan doan DAO NGUOC hoan toan."
  - id: p2
    rule: "Tai The dong sinh Ung: bi khac = thang, vuong = thua."
  - id: p3
    rule: "Tai Ung dong sinh The: vuong = thang, bi khac = thua."
  - id: p4
    rule: "Phai xac dinh ro Tai co DONG SINH hao doi phuong hay khong truoc khi ap dung rule."
  - id: p5
    rule: "Nhat xung co the tan bot luc cua Tai, giam thiet hai khi thua."
```
