# Dua ngua xep hang: du lieu chuan hoa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: betting_dua_ngua_xep_hang_v1
version: "1.0.0"
content_hash: "" # sha256sum 06-dua-ngua-xep-hang.md | cut -c1-16
language: vi
domain: iching
topic: betting_dua_ngua_xep_hang
status: active
last_updated: 2026-03-23
source_type: summary
source_coverage:
  primary_source: Luc hao Kinh te du trac hoc - Vuong Ho Ung, pages 221-230
  direct_from_source:
    - rule_dua_ngua_quan_quy_lam_dung_than
    - vi_du_vuong_4_ca_cuoc_dua_ngua_hang_nhat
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
    - Luc hao Kinh te du trac hoc - Vuong Ho Ung, pages 221-230
  recommended_chunk_units:
    - core_rules
    - case_patterns
  retrieval_aliases:
    - dua ngua
    - ca cuoc dua ngua
    - horse racing
    - ngua hang nhat
    - xep hang thi dau
    - quan quy betting
  should_link_with:
    - 00-tong-quan.md
    - 05-xo-so-ve-so.md
    - 07-tim-ma-so.md
  reference_links:
    - reference/04-luc-than.md
    - reference/07-dung-than.md
  caution:
    - dua_ngua_la_du_doan_XEP_HANG_KHAC_VE_SO_TIEN_BAC
    - dung_than_la_QUAN_QUY_khong_phai_The_Tai
    - quan_quy_vuong_hao_vi_cao_la_hang_cao
    - logic_chuan_khong_dao_nguoc
```

## Source Boundary

- file nay giu ownership cho dua ngua — du doan xep hang/thu bac, Dung than la Quan Quy.
- Xo so/ve so (Dung than = The Tai): xem `05-xo-so-ve-so.md`.
- Tim ma so Mark Six: xem `07-tim-ma-so.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - dua_ngua_xep_hang_quan_quy_dung_than
  delegates_to:
    - 05-xo-so-ve-so.md: xo_so_ve_so_the_tai_dung_than
    - 07-tim-ma-so.md: mark_six_tim_ma_so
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
  - vi_du
  - ngay_thang
  - que_chinh
  - que_bien
  - cung
  - hexagram_table
  - dung_than
  - trigger_pattern
  - interpretation
  - outcome
```

## Core Rules

| rule | condition | effect |
| --- | --- | --- |
| quan_quy_la_dung_than | Du doan dua ngua (xep hang thu bac) | Lay Quan Quy lam Dung than, KHONG lay The Tai |
| quan_quy_vuong_hao_vi_cao | Quan Quy duoc Nhat Nguyet sinh phu, o hao vi cao (hao 4, 5, 6) | Ngua ve hang cao (hang nhat) |
| quan_quy_vuong_hao_vi_thap | Quan Quy duoc Nhat Nguyet sinh phu, o hao vi thap (hao 1, 2, 3) | Ngua ve hang thap |
| quan_quy_hao_5_ton_vi | Quan Quy tai hao 5 — ton vi, vi tri lanh dao | Nhat dinh hang nhat |
| quan_quy_suy_khong_trung | Quan Quy huu tu, bi khac, khong vong | Ngua ve hang thap hoac khong vao giai |
| the_dong_sinh_quan_quy | Hao The phat dong sinh Quan Quy | Tang suc cho Dung than, hang cao hon |

```yaml
# TYPE: data | core_rules
# SECTION: core_rules
core_rules:
  - rule: quan_quy_la_dung_than
    condition: du_doan_dua_ngua_xep_hang_thu_bac
    effect: lay_Quan_Quy_lam_Dung_than_KHONG_lay_The_Tai
  - rule: quan_quy_vuong_hao_vi_cao
    condition: quan_quy_duoc_nhat_nguyet_sinh_phu_hao_vi_cao
    effect: ngua_ve_hang_cao_hang_nhat
  - rule: quan_quy_vuong_hao_vi_thap
    condition: quan_quy_duoc_nhat_nguyet_sinh_phu_hao_vi_thap
    effect: ngua_ve_hang_thap
  - rule: quan_quy_hao_5_ton_vi
    condition: quan_quy_tai_hao_5_ton_vi_vi_tri_lanh_dao
    effect: nhat_dinh_hang_nhat
  - rule: quan_quy_suy_khong_trung
    condition: quan_quy_huu_tu_bi_khac_khong_vong
    effect: ngua_ve_hang_thap_khong_vao_giai
  - rule: the_dong_sinh_quan_quy
    condition: hao_the_phat_dong_sinh_quan_quy
    effect: tang_suc_hang_cao_hon
```

## Case Patterns

### Vi du vuong_4: Ca cuoc dua ngua — Quan Quy hao 5 ton vi, nhat dinh hang nhat

**Ngay thang:** Ngay Giap Thin thang Mui (Tuan khong: Dan, Mao)

**Que:** Moc cung: Chan Vi Loi (que tinh, khong bien)

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | The Tai | Tuat-Tho | | | — | — | Vu |
| 5 | | Quan Quy | Than-Kim | | | — | — | Ho |
| 4 | | Tu Son | Ngo-Hoa | | | — | — | Xa |
| 3 | Ung | The Tai | Thin-Tho | | | — | — | Cau |
| 2 | | Huynh De | Dan-Moc | | | — | — | Tuoc |
| 1 | The | Phu Mau | Ty-Thuy | | | — | — | Long |

**Giai doan:**
- Lay Quan Quy lam Dung than (vi la du doan xep hang thu bac).
- Quan Quy tai hao 5 duoc Nhat Nguyet sinh phu la vuong tuong.
- Hao 5 la ton vi, vi tri lanh dao, cho nen nhat dinh la hang nhat.
- The do bo von dat cuoc 5100 yen.

**Nghiem chung:** Qua nhien da duoc hang nhat, thu duoc 10 van yen.

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: ca_cuoc_dua_ngua_quan_quy_hao_5_ton_vi_hang_nhat
    vi_du: vuong_4
    ngay_thang: "Ngay Giap Thin thang Mui (Tuan khong Dan Mao)"
    que_chinh: Chan Vi Loi
    que_bien: Chan Vi Loi
    cung: Moc
    dung_than: quan_quy_than_kim_hao_5
    trigger_pattern:
      - lay_quan_quy_dung_than_vi_xep_hang
      - quan_quy_duoc_nhat_nguyet_sinh_phu_vuong_tuong
      - quan_quy_tai_hao_5_ton_vi_lanh_dao
    interpretation: quan_quy_vuong_hao_5_ton_vi_nhat_dinh_hang_nhat
    outcome: hang_nhat_thu_10_van_yen_tu_dat_cuoc_5100_yen
```

## Principles

- Du doan dua ngua la du doan XEP HANG, KHAC ve so/tien bac → Dung than la QUAN QUY.
- Logic CHUAN (khong dao nguoc): Quan Quy vuong = hang cao, suy = hang thap.
- Quan Quy o hao vi cao (4, 5, 6) = hang cao. Hao 5 = ton vi = nhat dinh hang nhat.
- Quan Quy o hao vi thap (1, 2, 3) = hang thap, kho vao top.
- The dong sinh Quan Quy = tang luc cho Dung than, ngua manh hon.
- Nguyen tac nay cung ap dung cho cac cuoc thi dau co xep hang tuong tu (thi dau the thao, thi dau nghe thuat...).

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Du doan dua ngua: Dung than la QUAN QUY, KHONG phai The Tai."
  - id: p2
    rule: "LOGIC CHUAN: Quan Quy vuong = hang cao, suy = hang thap."
  - id: p3
    rule: "Quan Quy tai hao 5 (ton vi) = nhat dinh hang nhat."
  - id: p4
    rule: "Hao vi cao (4,5,6) = hang cao. Hao vi thap (1,2,3) = hang thap."
  - id: p5
    rule: "Cung ap dung cho thi dau co xep hang tuong tu: the thao, nghe thuat..."
```
