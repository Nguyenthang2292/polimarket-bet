# Quan Huynh cung dong nguoc lai la tot: du lieu chuan hoa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: betting_quan_huynh_cung_dong_v1
version: "1.0.0"
content_hash: "" # sha256sum 04-quan-huynh-cung-dong.md | cut -c1-16
language: vi
domain: iching
topic: betting_quan_huynh_cung_dong
status: active
last_updated: 2026-03-23
source_type: summary
source_coverage:
  primary_source: Luc hao tai van bi phap - Gia Binh Nhien, pages 214-216
  direct_from_source:
    - rule_quan_huynh_cung_dong_nguoc_lai_tot
    - vi_du_5_7_choi_bai_quan_tiet_huynh_khac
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
    - Luc hao tai van bi phap - Gia Binh Nhien, pages 214-216
  recommended_chunk_units:
    - core_rules
    - case_patterns
  retrieval_aliases:
    - quan huynh cung dong
    - quan dong tiet tai
    - huynh dong khac tai
    - nguoc lai la tot
    - tai an nap
  should_link_with:
    - 00-tong-quan.md
    - 03-tai-dong-sinh-nguoi-khac.md
  reference_links:
    - reference/04-luc-than.md
    - reference/17-sinh-khac-hao-dong-tinh.md
  caution:
    - chi_ap_dung_khi_quan_dong_tiet_tai_the_VA_huynh_dong_khac_che_DONG_THOI
    - neu_chi_co_quan_dong_khong_co_huynh_dong_thi_van_thua
    - huynh_dong_khac_tai_lam_tai_an_nap_doi_phuong_khong_lay_duoc
```

## Source Boundary

- file nay giu ownership cho Rule 4: Quan Huynh cung dong nguoc lai la tot.
- dieu kien tien quyet: Quan dong tiet khi Tai o The cung.
- Rule 1-3: xem `01`, `02`, `03`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - rule_quan_huynh_cung_dong
    - logic_tai_an_nap_doi_phuong_khong_lay_duoc
  delegates_to:
    - 01-tai-o-the-cung.md: tai_o_the_cung_co_ban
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
| quan_dong_tiet_tai_the | Hao Quan phat dong tiet khi The tai o The cung | Nguoi khac dang muon lay tien cua ta |
| chi_quan_dong_thi_thua | Chi co Quan dong tiet Tai, khong co Huynh dong | Tai bi tiet = thua tien |
| quan_huynh_cung_dong_thi_thang | Quan dong tiet Tai + Huynh de dong khac che Tai | Tai an nap, doi phuong muon lay ma lay khong duoc = thang |
| tai_vuong_bi_quan_tiet_thua_nhieu | Tai vuong tuong + chi co Quan dong | Tai cang vuong bi tiet cang nhieu |
| tai_huu_tu_thang_khong_nhieu | Tai huu tu + Quan Huynh cung dong | Tai it nen thang khong nhieu |

```yaml
# TYPE: data | core_rules
# SECTION: core_rules
core_rules:
  - rule: quan_dong_tiet_tai_the
    condition: hao_quan_phat_dong_tiet_khi_the_tai_o_the_cung
    effect: nguoi_khac_dang_muon_lay_tien_cua_ta
  - rule: chi_quan_dong_thi_thua
    condition: chi_co_quan_dong_tiet_tai_khong_co_huynh_dong
    effect: tai_bi_tiet_la_thua_tien
  - rule: quan_huynh_cung_dong_thi_thang
    condition: quan_dong_tiet_tai_va_huynh_de_dong_khac_che_tai
    effect: tai_an_nap_doi_phuong_muon_lay_ma_khong_duoc_la_thang
  - rule: tai_vuong_bi_quan_tiet_thua_nhieu
    condition: tai_vuong_tuong_va_chi_co_quan_dong
    effect: tai_cang_vuong_bi_tiet_cang_nhieu_thua_nhieu
  - rule: tai_huu_tu_thang_khong_nhieu
    condition: tai_huu_tu_va_quan_huynh_cung_dong
    effect: tai_it_nen_thang_khong_nhieu
```

## Case Patterns

### Vi du 5-7: Choi bai - Quan dong tiet Tai, Huynh dong khac che, nguoc lai thang

**Ngay thang:** Ngay Ky Ty thang Tuat (Tuan khong Tuat Hoi)

**Que:** Can cung: Thien Dia Bi bien Hoa Thuy Vi Te

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | Ung | Phu Mau | Tuat-Tho | | | Quan Quy | Ti-Hoa | Cau Tran |
| 5 | | Huynh De | Than-Kim | | ○ | Phu Mau | Mui-Tho | Chu Tuoc |
| 4 | | Quan Quy | Ngo-Hoa | | | Huynh De | Dau-Kim | Thanh Long |
| 3 | The | The Tai | Mao-Moc | | | Quan Quy | Ngo-Hoa | Huyen Vu |
| 2 | | Quan Quy | Ti-Hoa | | x | Phu Mau | Thin-Tho | Bach Ho |
| 1 | | Phu Mau | Mui-Tho | Tu-Ty | | The Tai | Dan-Moc | Dang Xa |

**Giai doan:**
- The tai tri The → la tien cua ta.
- Hao Quan phat dong tiet khi hao The Tai → nguoi khac muon an tien cua ta.
- Neu chi co mot tuong nay xuat hien → chac chan thua.
- NHUNG hao Huynh de phat dong → The tai bi khac che → khong bi mat di.
- Tai an nap, doi phuong muon lay ma lay khong duoc → nguoc lai la thang.
- The tai huu tu → thang khong nhieu.

**Nghiem chung:** Thang mot nguyen.

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: choi_bai_quan_dong_tiet_tai_huynh_dong_khac_nguoc_lai_thang
    vi_du: "5-7"
    ngay_thang: "Ngay Ky Ty thang Tuat (Tuan khong Tuat Hoi)"
    que_chinh: Thien Dia Bi
    que_bien: Hoa Thuy Vi Te
    cung: Can
    dung_than: the_tai_mao_moc_tai_the_cung
    trigger_pattern:
      - the_tai_mao_moc_tri_the
      - quan_phat_dong_tiet_khi_the_tai
      - huynh_de_phat_dong_khac_che_tai
      - tai_an_nap_doi_phuong_khong_lay_duoc
      - tai_huu_tu_thang_khong_nhieu
    interpretation: quan_tiet_tai_nhung_huynh_dong_khac_che_tai_an_nap_nguoc_lai_thang
    outcome: thang_1_nguyen
```

## Principles

- Quan dong tiet khi Tai o The cung = nguoi khac muon lay tien cua ta.
- Neu chi co Quan dong ma khong co Huynh dong → chac chan thua.
- Quan Huynh CUNG dong → Tai bi khac che an nap → doi phuong muon lay ma khong duoc → nguoc lai THANG.
- Logic: Huynh de lam Tai "bien mat", nhung trong betting do la dieu tot vi doi phuong khong the chiem duoc.
- Tai huu tu thi thang it, Tai vuong tuong thi thang nhieu (khi Quan Huynh cung dong).

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Quan dong tiet khi Tai The = nguoi khac muon lay tien ta."
  - id: p2
    rule: "Chi Quan dong khong Huynh dong = chac chan thua."
  - id: p3
    rule: "Quan Huynh CUNG dong = Tai an nap, doi phuong khong lay duoc = nguoc lai THANG."
  - id: p4
    rule: "Huynh de lam Tai bien mat la tot trong betting vi doi phuong khong chiem duoc."
  - id: p5
    rule: "Tai huu tu thang it, Tai vuong tuong thang nhieu (khi Quan Huynh cung dong)."
```
