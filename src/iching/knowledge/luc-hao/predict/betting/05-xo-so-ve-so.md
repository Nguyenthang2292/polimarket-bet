# Xo so ve so may danh bac: du lieu chuan hoa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: betting_xo_so_ve_so_v1
version: "1.0.0"
content_hash: "" # sha256sum 05-xo-so-ve-so.md | cut -c1-16
language: vi
domain: iching
topic: betting_xo_so_ve_so_may_danh_bac
status: active
last_updated: 2026-03-23
source_type: summary
source_coverage:
  primary_source: Luc hao Kinh te du trac hoc - Vuong Ho Ung, pages 221-230
  direct_from_source:
    - rule_the_tai_suy_vuong_chuan_cho_xo_so
    - vi_du_vuong_1_rut_ve_so_may_man
    - vi_du_vuong_2_may_danh_bac_dien_tu
    - vi_du_vuong_3_mua_10_to_ve_so
    - vi_du_vuong_8_nhom_ma_ve_so_khong_trung
    - vi_du_vuong_9_nhom_ma_ve_so_khong_trung
    - vi_du_vuong_10_nhom_ma_ve_so_khong_trung
    - vi_du_vuong_11_nhom_ma_ve_so_khong_trung
    - vi_du_vuong_12_ve_so_trung_nho
    - vi_du_vuong_13_ve_so_trung_nho_ngay_ngo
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
    - xo so
    - ve so
    - trung thuong
    - may danh bac
    - slot machine
    - rut ve so may man
    - mua ve so
    - trung giai
    - khong trung
  should_link_with:
    - 00-tong-quan.md
    - 06-dua-ngua-xep-hang.md
    - 07-tim-ma-so.md
  reference_links:
    - reference/04-luc-than.md
    - reference/07-dung-than.md
    - reference/08-phi-phuc.md
    - reference/15-khong-vong.md
  caution:
    - day_la_LOGIC_CHUAN_khac_voi_nhanh_doi_khang_01_04
    - the_tai_vuong_la_tot_bi_khac_la_xau_KHONG_DAO_NGUOC
    - nguyen_than_tu_ton_ho_tro_dung_than_quan_trong
    - phi_than_va_cuu_than_anh_huong_den_ket_qua
    - khong_gieo_que_lien_tuc_nhieu_lan_thong_tin_bi_anh_huong
```

## Source Boundary

- file nay giu ownership cho xo so, ve so, may danh bac — logic CHUAN (khong phai dao nguoc).
- dua ngua (Quan Quy dung than): xem `06-dua-ngua-xep-hang.md`.
- tim ma so cu the (Mark Six): xem `07-tim-ma-so.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - xo_so_ve_so_may_danh_bac_logic_chuan
    - the_tai_suy_vuong_tieu_chuan
  delegates_to:
    - 06-dua-ngua-xep-hang.md: dua_ngua_quan_quy_xep_hang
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
| the_tai_vuong_thi_trung | The tai (Dung than) duoc Nhat Nguyet sinh phu la vuong tuong | Co giai thuong |
| the_tai_suy_khong_trung | The tai bi Nhat Nguyet khac, huu tu, hoac lam Khong Vong | Khong trung thuong |
| nguyen_than_tro_duong | Nguyen than (Tu Ton) phat dong sinh Dung than | Tang suc manh cho Dung than, ho tro trung |
| cuu_than_pha_hoai | Cuu than hao so phat dong, pha hoai Dung than | Giam co hoi trung |
| phi_den_khac_phuc | Phi than den khac Phuc (Dung than phuc tang) | Dung than yeu, kho trung |
| the_dong_sinh_tai | Hao The phat dong sinh Dung than The Tai | Dau tu sinh ra tien, co giai |
| the_tai_dong_hoa_tai | Dung than phat dong hoa ra Tai tiep | Nhat dinh co giai |
| huynh_dong_khac_tai_xau | Huynh de phat dong khac Dung than The Tai | Tien bi chuop, kho trung |
| huynh_qua_vuong_nguoc_lai_khong_khac | Huynh de qua vuong dong hoa hoi dau sinh | Huynh cang vuong cang tot, tim dia chi sinh Huynh |
| phu_mau_doc_phat_tuyet_tai | Phu Mau doc phat la Tuyet dia The Tai | Kho trung thuong |
| the_tai_hao_vi_thap | The tai o hao so (hao 1, 2) | Co giai nhung giai nho |

```yaml
# TYPE: data | core_rules
# SECTION: core_rules
core_rules:
  - rule: the_tai_vuong_thi_trung
    condition: the_tai_duoc_nhat_nguyet_sinh_phu_la_vuong_tuong
    effect: co_giai_thuong
  - rule: the_tai_suy_khong_trung
    condition: the_tai_bi_nhat_nguyet_khac_huu_tu_hoac_lam_khong_vong
    effect: khong_trung_thuong
  - rule: nguyen_than_tro_duong
    condition: nguyen_than_tu_ton_phat_dong_sinh_dung_than
    effect: tang_suc_manh_ho_tro_trung
  - rule: cuu_than_pha_hoai
    condition: cuu_than_hao_so_phat_dong_pha_hoai_dung_than
    effect: giam_co_hoi_trung
  - rule: phi_den_khac_phuc
    condition: phi_than_den_khac_phuc_dung_than_phuc_tang
    effect: dung_than_yeu_kho_trung
  - rule: the_dong_sinh_tai
    condition: hao_the_phat_dong_sinh_dung_than_the_tai
    effect: dau_tu_sinh_ra_tien_co_giai
  - rule: the_tai_dong_hoa_tai
    condition: dung_than_phat_dong_hoa_ra_tai_tiep
    effect: nhat_dinh_co_giai
  - rule: huynh_dong_khac_tai_xau
    condition: huynh_de_phat_dong_khac_dung_than_the_tai
    effect: tien_bi_chuop_kho_trung
  - rule: huynh_qua_vuong_nguoc_lai_khong_khac
    condition: huynh_de_qua_vuong_dong_hoa_hoi_dau_sinh
    effect: huynh_cang_vuong_cang_tot_tim_dia_chi_sinh_huynh
  - rule: phu_mau_doc_phat_tuyet_tai
    condition: phu_mau_doc_phat_la_tuyet_dia_the_tai
    effect: kho_trung_thuong
  - rule: the_tai_hao_vi_thap
    condition: the_tai_o_hao_so_hao_1_hao_2
    effect: co_giai_nhung_giai_nho
```

## Case Patterns

### Vi du vuong_1: Rut ve so may man — Tai phat dong sinh The, nhat dinh trung

**Ngay thang:** Ngay Mau Ngo thang Than (Tuan khong: Ty, Suu)

**Que:** Moc cung: Son Phong Co bien Hoa Thuy Vi Te

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | Ung | Huynh De | Dan-Moc | | | Tu Son | Ti-Hoa | Tuoc |
| 5 | | Phu Mau | Ty-Thuy | Tu-Ti | | The Tai | Mui-Tho | Long |
| 4 | | The Tai | Tuat-Tho | | x | Quan Quy | Dau-Kim | Vu |
| 3 | The | Quan Quy | Dau-Kim | | | Tu Son | Ngo-Hoa | Ho |
| 2 | | Phu Mau | Hoi-Thuy | | | The Tai | Thin-Tho | Xa |
| 1 | | The Tai | Suu-Tho | | | Huynh De | Dan-Moc | Cau |

**Giai doan:**
- Lay The Tai lam Dung than.
- Trong que The Tai luong hien, lay hao The Tai Tuat tho phat dong lam Dung than.
- Nguyet khong khac Dung than, Nhat den sinh phu la vuong tuong.
- Dung than phat dong sinh hao The → nhat dinh co the doat giai.

**Nghiem chung:** Trung giai tu, thu duoc 1200 yen.

### Vi du vuong_2: May danh bac dien tu — Tai phuc tang, The dong sinh Tai

**Ngay thang:** Ngay Canh Than thang Than (Tuan khong: Ty, Suu)

**Que:** Tho cung: Hoa Trach Khue bien Son Loi Di

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | Phu Mau | Ti-Hoa | | | Quan Quy | Dan-Moc | Xa |
| 5 | | Huynh De | Mui-Tho | Tai-Ty | | The Tai | Ty-Thuy | Cau |
| 4 | The | Tu Son | Dau-Kim | | | Huynh De | Tuat-Tho | Tuoc |
| 3 | | Huynh De | Suu-Tho | | | Huynh De | Thin-Tho | Long |
| 2 | | Quan Quy | Mao-Moc | | | Quan Quy | Dan-Moc | Vu |
| 1 | Ung | Phu Mau | Ti-Hoa | | | The Tai | Ty-Thuy | Ho |

**Giai doan:**
- Lay The Tai lam Dung than.
- The Tai Ty thuy khong hien tren que, phuc tang duoi hao 5 Huynh De Mui tho.
- Mac du Phi den khac Phuc lai Khong Vong, nhung Dung than duoc Nhat Nguyet sinh phu.
- Hao The lai phat dong sinh Tai → van co tai.

**Nghiem chung:** Lay 2 van yen choi, khi tieu den 17000 yen thi bat chot duoc 51800 yen, loi duoc 34800 yen.

### Vi du vuong_3: Mua 10 to ve so — The dong sinh Tai hoa Tai

**Ngay thang:** Ngay Nham Tuat thang Than (Tuan khong: Ty, Suu)

**Que:** Hoa cung: Son Thuy Mong bien Hoa Loi Phe Hap

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | Phu Mau | Dan-Moc | | | Huynh De | Ti-Hoa | Ho |
| 5 | | Quan Quy | Ty-Thuy | | | Tu Son | Mui-Tho | Xa |
| 4 | The | Tu Son | Tuat-Tho | Tai-Dau | x | The Tai | Dau-Kim | Cau |
| 3 | | Huynh De | Ngo-Hoa | | | Tu Son | Thin-Tho | Tuoc |
| 2 | | Tu Son | Thin-Tho | | | Phu Mau | Dan-Moc | Long |
| 1 | Ung | Phu Mau | Dan-Moc | | | Quan Quy | Ty-Thuy | Vu |

**Giai doan:**
- Lay The Tai lam Dung than.
- The Tai Dau kim khong hien tren que, nhung duoc Nguyet kien tro giup va Nhat den sinh la vuong tuong.
- Mac du Nguyen than Tu Son Thin tho hoa pha, hao so Cuu than phat dong, nhung hao The dong sinh The Tai, lai hoa ra The Tai.
- Nhat dinh co giai thuong.

**Nghiem chung:** Co hai to trung 1 van yen.

### Vi du vuong_8: Nhom ma ve so — Nhat Thuc Pha, Phu Mau doc phat tuyet Tai

**Ngay thang:** Ngay Tan Mui thang Suu (Tuan khong: Tuat, Hoi)

**Que:** Hoa cung: Phong Thuy Hoan bien Phong Trach Trung Phu

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | Phu Mau | Mao-Moc | | | Phu Mau | Mao-Moc | Xa |
| 5 | The | Huynh De | Ti-Hoa | | | Huynh De | Ti-Hoa | Cau |
| 4 | | Tu Son | Mui-Tho | Tai-Dau | | Tu Son | Mui-Tho | Tuoc |
| 3 | | Huynh De | Ngo-Hoa | Quan-Hoi | | Tu Son | Suu-Tho | Long |
| 2 | Ung | Tu Son | Thin-Tho | | | Phu Mau | Mao-Moc | Vu |
| 1 | | Phu Mau | Dan-Moc | | x | Huynh De | Ti-Hoa | Ho |

**Giai doan:**
- Lay The Tai lam Dung than.
- The Tai Dau kim khong hien tren que, phuc duoi Tu Son Mui tho.
- Dung than duoc Nhat Nguyet sinh phu, Phi than lai bi xung pha von la cat.
- NHUNG Nhat lai Thuc Pha, cang them Phu Mau Dan moc doc phat la Tuyet dia The Tai, doc phat lay tuong lam chu, vi vay kho trung.

**Nghiem chung:** Qua nhien khong trung thuong.

### Vi du vuong_9: Nhom ma ve so — The Tai huu tu, Huynh am dong khac

**Ngay thang:** Ngay Tan Mui thang Suu (Tuan khong: Tuat, Hoi)

**Que:** Tho cung: Son Trach Ton (que tinh)

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | Ung | Quan Quy | Dan-Moc | | | — | — | Xa |
| 5 | | The Tai | Ty-Thuy | | | — | — | Cau |
| 4 | | Huynh De | Tuat-Tho | | | — | — | Tuoc |
| 3 | The | Huynh De | Suu-Tho | Tu-Than | | — | — | Long |
| 2 | | Quan Quy | Mao-Moc | | | — | — | Vu |
| 1 | | Phu Mau | Ti-Hoa | | | — | — | Ho |

**Giai doan:**
- Lay The Tai lam Dung than.
- The Tai Ty thuy duoc Nguyet hop la co khi, nhung suy cho cung Nhat Nguyet khac che.
- Trong que Huynh De Suu tho lai am dong den khac.
- Dung than huu tu khong co luc nen khong the trung thuong.

**Nghiem chung:** Qua nhien khong trung thuong.

### Vi du vuong_10: Nhom ma ve so — Tai lam Khong Vong, Huynh dong khac

**Ngay thang:** Ngay Quy Dau thang Suu (Tuan khong: Tuat, Hoi)

**Que:** Tho cung: Dia Trach Lam bien Loi Trach Quy Muoi

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | Tu Son | Dau-Kim | | | Huynh De | Tuat-Tho | Ho |
| 5 | Ung | The Tai | Hoi-Thuy | | | Tu Son | Than-Kim | Xa |
| 4 | | Huynh De | Suu-Tho | | x | Phu Mau | Ngo-Hoa | Cau |
| 3 | | Huynh De | Suu-Tho | | | Huynh De | Suu-Tho | Tuoc |
| 2 | The | Quan Quy | Mao-Moc | | | Quan Quy | Mao-Moc | Long |
| 1 | | Phu Mau | Ti-Hoa | | | Phu Mau | Ti-Hoa | Vu |

**Giai doan:**
- Lay The Tai lam Dung than.
- The Tai Hoi thuy mac du duoc Nhat sinh phu nhung bi Nguyet kien khac che, lai lam Khong Vong.
- Dong thoi trong que Huynh De Suu tho phat dong den khac, khac nhieu sinh it.
- Nen khong the trung thuong.

**Nghiem chung:** Qua nhien khong trung thuong.

### Vi du vuong_11: Nhom ma ve so — Tai phuc huu tu, Nguyen than bi khac, Phu Mau hai tang

**Ngay thang:** Ngay Quy Dau thang Suu (Tuan khong: Tuat, Hoi)

**Que:** Kim cung: Thien Phong Cau bien Thuy Hoa Ky Te

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | Phu Mau | Tuat-Tho | | | Tu Son | Ty-Thuy | Ho |
| 5 | | Huynh De | Than-Kim | | | Phu Mau | Tuat-Tho | Xa |
| 4 | Ung | Quan Quy | Ngo-Hoa | | | Huynh De | Than-Kim | Cau |
| 3 | | Huynh De | Dau-Kim | | | Tu Son | Hoi-Thuy | Tuoc |
| 2 | | Tu Son | Hoi-Thuy | Tai-Dan | | Phu Mau | Suu-Tho | Long |
| 1 | The | Phu Mau | Suu-Tho | | | The Tai | Mao-Moc | Vu |

**Giai doan:**
- Lay The Tai lam Dung than.
- The Tai Dan moc khong hien tren que, phuc duoi hao 2 Tu Son Hoi thuy.
- Mac du la Phi den sinh Phuc nhung Dung than Nguyet khong den sinh, Nhat than den khac la huu tu.
- Ma Nguyen than bi Nguyet khac, hoa hoi dau khac, trong que lai co hai tang Phu Mau den khac vo luc sinh Dung than.
- Vi vay khong trung.

**Nghiem chung:** Qua nhien khong trung thuong.

### Vi du vuong_12: Ve so — Tai trung The vuong, Phu Mau Thanh Long tin tot, giai nho

**Ngay thang:** Ngay Nham Dan thang Thin (Tuan khong: Thin, Ti)

**Que:** Kim cung: Trach Thuy Khon bien Trach Dia Tuy

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | Phu Mau | Mui-Tho | | | Phu Mau | Mui-Tho | Ho |
| 5 | | Huynh De | Dau-Kim | | | Huynh De | Dau-Kim | Xa |
| 4 | Ung | Tu Son | Hoi-Thuy | | | Tu Son | Hoi-Thuy | Cau |
| 3 | | Quan Quy | Ngo-Hoa | | x | The Tai | Mao-Moc | Tuoc |
| 2 | | Phu Mau | Thin-Tho | | | Quan Quy | Ti-Hoa | Long |
| 1 | The | The Tai | Dan-Moc | | | Phu Mau | Mui-Tho | Vu |

**Giai doan:**
- Lay The Tai lam Dung than.
- The Tai Dan moc tri The, duoc Nhat tro giup la vuong tuong.
- Trong que Phu Mau Thin tho lam Thanh Long doc phat, Phu Mau la tin tuc, Thanh Long chu vui ve, la co tin tot lanh, Tai vuong tri The tat co giai.
- Chi la The Tai tai hao so, kho co giai thuong lon.

**Nghiem chung:** Qua nhien trung duoc 50 te.

### Vi du vuong_13: Mua ve so — Tai huu tu, Nguyen than dong sinh, trung nho ngay Ngo

**Ngay thang:** Ngay Tan Suu thang Hoi (Tuan khong: Thin, Ti)

**Que:** Thuy cung: Loi Hoa Phong bien Hoa Phong Dinh

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | Quan Quy | Tuat-Tho | | | The Tai | Ti-Hoa | Xa |
| 5 | The | Phu Mau | Than-Kim | | | Quan Quy | Mui-Tho | Cau |
| 4 | | The Tai | Ngo-Hoa | | | Phu Mau | Dau-Kim | Tuoc |
| 3 | | Huynh De | Hoi-Thuy | | | Phu Mau | Dau-Kim | Long |
| 2 | Ung | Quan Quy | Suu-Tho | | | Huynh De | Hoi-Thuy | Vu |
| 1 | | Tu Son | Mao-Moc | | x | Quan Quy | Suu-Tho | Ho |

**Giai doan:**
- Lay The Tai lam Dung than.
- The Tai Ngo hoa khong duoc Nhat Nguyet sinh phu la huu tu, vi vay khong the duoc giai lon.
- Nhung Nguyen than Tu Son phat dong den sinh, co the duoc giai nho.
- Dung than la Ngo hoa, ngay Ngo co the duoc.

**Nghiem chung:** Qua nhien tai ngay Binh Ngo duoc 1000 yen.

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: rut_ve_so_may_man_tai_dong_sinh_the
    vi_du: vuong_1
    ngay_thang: "Ngay Mau Ngo thang Than (Tuan khong Ty Suu)"
    que_chinh: Son Phong Co
    que_bien: Hoa Thuy Vi Te
    cung: Moc
    dung_than: the_tai_tuat_tho_phat_dong
    trigger_pattern:
      - tai_luong_hien_lay_tai_phat_dong_lam_dung_than
      - nguyet_khong_khac_nhat_sinh_phu_vuong_tuong
      - dung_than_phat_dong_sinh_hao_the
    interpretation: the_tai_phat_dong_sinh_the_nhat_dinh_co_giai
    outcome: trung_giai_tu_1200_yen
  - scenario: may_danh_bac_tai_phuc_the_dong_sinh_tai
    vi_du: vuong_2
    ngay_thang: "Ngay Canh Than thang Than (Tuan khong Ty Suu)"
    que_chinh: Hoa Trach Khue
    que_bien: Son Loi Di
    cung: Tho
    dung_than: the_tai_ty_thuy_phuc_tang
    trigger_pattern:
      - tai_phuc_tang_phi_den_khac_phuc_khong_vong
      - dung_than_duoc_nhat_nguyet_sinh_phu
      - hao_the_phat_dong_sinh_tai
    interpretation: phi_khac_phuc_nhung_nhat_nguyet_phu_the_dong_sinh_van_co_tai
    outcome: loi_34800_yen
  - scenario: mua_10_to_ve_so_the_dong_hoa_tai
    vi_du: vuong_3
    ngay_thang: "Ngay Nham Tuat thang Than (Tuan khong Ty Suu)"
    que_chinh: Son Thuy Mong
    que_bien: Hoa Loi Phe Hap
    cung: Hoa
    dung_than: the_tai_dau_kim_phuc_tang
    trigger_pattern:
      - tai_phuc_tang_nguyet_tro_nhat_sinh_vuong_tuong
      - nguyen_than_hoa_pha_cuu_than_dong
      - hao_the_dong_sinh_tai_hoa_tai
    interpretation: the_dong_sinh_tai_hoa_tai_nhat_dinh_co_giai
    outcome: hai_to_trung_10000_yen_moi_to
  - scenario: nhom_ma_ve_so_nhat_thuc_pha_phu_doc_phat
    vi_du: vuong_8
    ngay_thang: "Ngay Tan Mui thang Suu (Tuan khong Tuat Hoi)"
    que_chinh: Phong Thuy Hoan
    que_bien: Phong Trach Trung Phu
    cung: Hoa
    dung_than: the_tai_dau_kim_phuc_tang
    trigger_pattern:
      - phi_bi_xung_pha_cat_nhung_nhat_thuc_pha
      - phu_mau_doc_phat_la_tuyet_dia_the_tai
      - doc_phat_lay_tuong_lam_chu_kho_trung
    interpretation: nhat_thuc_pha_phu_mau_doc_phat_tuyet_tai_kho_trung
    outcome: khong_trung_thuong
  - scenario: nhom_ma_ve_so_tai_huu_tu_huynh_am_dong_khac
    vi_du: vuong_9
    ngay_thang: "Ngay Tan Mui thang Suu (Tuan khong Tuat Hoi)"
    que_chinh: Son Trach Ton
    que_bien: Son Trach Ton
    cung: Tho
    dung_than: the_tai_ty_thuy
    trigger_pattern:
      - nguyet_hop_co_khi_nhung_nhat_nguyet_khac_che
      - huynh_de_suu_tho_am_dong_khac
      - dung_than_huu_tu_khong_luc
    interpretation: tai_huu_tu_nhat_nguyet_khac_huynh_am_dong_khac_khong_trung
    outcome: khong_trung_thuong
  - scenario: nhom_ma_ve_so_tai_khong_vong_huynh_dong_khac
    vi_du: vuong_10
    ngay_thang: "Ngay Quy Dau thang Suu (Tuan khong Tuat Hoi)"
    que_chinh: Dia Trach Lam
    que_bien: Loi Trach Quy Muoi
    cung: Tho
    dung_than: the_tai_hoi_thuy
    trigger_pattern:
      - nhat_sinh_nhung_nguyet_khac_va_lam_khong_vong
      - huynh_de_phat_dong_khac_nhieu_sinh_it
    interpretation: khong_vong_nguyet_khac_huynh_dong_khac_nhieu_khong_trung
    outcome: khong_trung_thuong
  - scenario: nhom_ma_ve_so_tai_phuc_nguyen_than_bi_khac_hai_tang_phu
    vi_du: vuong_11
    ngay_thang: "Ngay Quy Dau thang Suu (Tuan khong Tuat Hoi)"
    que_chinh: Thien Phong Cau
    que_bien: Thuy Hoa Ky Te
    cung: Kim
    dung_than: the_tai_dan_moc_phuc_tang
    trigger_pattern:
      - phi_sinh_phuc_nhung_nhat_khac_dung_than_huu_tu
      - nguyen_than_bi_nguyet_khac_hoa_hoi_dau_khac
      - hai_tang_phu_mau_khac_vo_luc_sinh
    interpretation: nhieu_lop_khac_che_nguyen_than_va_dung_than_khong_trung
    outcome: khong_trung_thuong
  - scenario: ve_so_tai_trung_the_thanh_long_tin_tot_giai_nho
    vi_du: vuong_12
    ngay_thang: "Ngay Nham Dan thang Thin (Tuan khong Thin Ti)"
    que_chinh: Trach Thuy Khon
    que_bien: Trach Dia Tuy
    cung: Kim
    dung_than: the_tai_dan_moc_tri_the
    trigger_pattern:
      - tai_tri_the_nhat_tro_vuong_tuong
      - phu_mau_thanh_long_doc_phat_tin_tot
      - tai_hao_so_giai_nho
    interpretation: tai_vuong_tri_the_tin_tot_co_giai_nhung_hao_so_giai_nho
    outcome: trung_50_te
  - scenario: mua_ve_so_tai_huu_tu_nguyen_than_dong_sinh_trung_nho_ngay_ngo
    vi_du: vuong_13
    ngay_thang: "Ngay Tan Suu thang Hoi (Tuan khong Thin Ti)"
    que_chinh: Loi Hoa Phong
    que_bien: Hoa Phong Dinh
    cung: Thuy
    dung_than: the_tai_ngo_hoa
    trigger_pattern:
      - tai_huu_tu_khong_duoc_nhat_nguyet_sinh
      - nguyen_than_tu_son_dong_sinh_cuu_duoc_phan_nao
      - ung_ky_ngay_ngo_trung_nho
    interpretation: tai_huu_tu_nguyen_than_cuu_co_giai_nho_ung_ngay_ngo
    outcome: trung_1000_yen_ngay_binh_ngo
```

## Principles

- Day la LOGIC CHUAN (khac nhanh doi khang 01-04): The Tai vuong = trung, suy/bi khac = khong trung.
- Dung than = The Tai (Tho, Kim, Thuy, Moc, Hoa tuy cung).
- Nguyen than (Tu Son) la Sinh than cua The Tai: dong sinh Dung than = tang co trung.
- Phi than den khac Phuc (Dung than phuc tang) = Dung than yeu.
- Cuu than (hao so phat dong) pha hoai Dung than = giam co trung.
- Huynh de phat dong khac Tai = kho trung. NHUNG: Huynh de qua vuong hoa hoi dau sinh = nguoc lai khong khac, cang vuong cang tot.
- Phu Mau doc phat la Tuyet dia The Tai = kho trung.
- Hao The dong sinh Dung than = tot. Dung than dong hoa Tai = nhat dinh co giai.
- The Tai o hao vi thap (hao 1, 2) = co giai nhung giai nho.
- Ung ky: Dung than chi (Ngo, Mao, Dau...) cho thoi diem trung.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "LOGIC CHUAN: The Tai vuong = trung, suy/bi khac = khong trung. KHONG DAO NGUOC nhu doi khang."
  - id: p2
    rule: "Nguyen than (Tu Son) dong sinh Dung than = tang co trung."
  - id: p3
    rule: "Huynh dong khac Tai = kho trung. NHUNG Huynh qua vuong hoa hoi dau sinh = cang vuong cang tot."
  - id: p4
    rule: "Phu Mau doc phat = Tuyet dia The Tai = kho trung."
  - id: p5
    rule: "The Tai o hao vi thap (hao 1, 2) = co giai nhung giai nho."
  - id: p6
    rule: "Ung ky: Can cu dia chi cua Dung than de dinh ngay trung thuong."
```
