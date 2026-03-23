# Tim ma so Mark Six tu que: du lieu chuan hoa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: betting_tim_ma_so_v1
version: "1.0.0"
content_hash: "" # sha256sum 07-tim-ma-so.md | cut -c1-16
language: vi
domain: iching
topic: betting_tim_ma_so_mark_six
status: active
last_updated: 2026-03-23
source_type: summary
source_coverage:
  primary_source: Luc hao Kinh te du trac hoc - Vuong Ho Ung, pages 221-230
  direct_from_source:
    - rule_tim_ma_so_tu_dia_chi_trong_que
    - vi_du_vuong_5_mark_six_huynh_qua_vuong_tim_chi_sinh_huynh
    - vi_du_vuong_6_mark_six_tu_son_then_chot_giai_quyet_suu
    - vi_du_vuong_7_mark_six_dung_than_can_tro_giup_tim_chi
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
    - tim ma so
    - mark six
    - chon so xo so
    - du doan con so
    - dia chi trong que
    - ma so dac biet
    - hex so
  should_link_with:
    - 00-tong-quan.md
    - 05-xo-so-ve-so.md
    - 06-dua-ngua-xep-hang.md
  reference_links:
    - reference/04-luc-than.md
    - reference/07-dung-than.md
    - reference/11-hop-xung-hai-pha.md
  caution:
    - ky_thuat_dac_biet_chi_dung_cho_loai_xo_so_doan_so_cu_the
    - phuong_phap_phu_hop_voi_12_dia_chi_cua_luc_hao
    - can_tim_hieu_nguyen_ly_truoc_ap_dung
    - mark_six_hong_kong_co_mau_so_dac_biet_lien_quan_12_con_giap
    - bac_thay_vuong_ho_ung_co_ty_le_chinh_xac_nhat_dinh
```

## Source Boundary

- file nay giu ownership cho ky thuat tim ma so cu the (Mark Six) tu que.
- Xo so co trung hay khong (khong can tim so): xem `05-xo-so-ve-so.md`.
- Dua ngua xep hang: xem `06-dua-ngua-xep-hang.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - ky_thuat_tim_ma_so_tu_dia_chi_trong_que
    - mark_six_phan_tich_hao_then_chot
  delegates_to:
    - 05-xo-so-ve-so.md: xo_so_co_trung_hay_khong
    - 06-dua-ngua-xep-hang.md: dua_ngua_xep_hang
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
  - hao_then_chot
  - phan_tich_dia_chi
  - ma_so_du_doan
  - trigger_pattern
  - interpretation
  - outcome
```

## Core Rules

| rule | condition | effect |
| --- | --- | --- |
| mark_six_dung_the_tai | Xo so Mark Six phan tich co trung hay khong | Dung than = The Tai (giong xo so thuong) |
| tim_chi_tro_giup_dung_than | Dung than suy, can tro giup | Dia chi trong que sinh/phu Dung than la ma so ung vien |
| huynh_qua_vuong_tim_sinh_huynh | Trong que Huynh de qua vuong dong hoa hoi dau sinh, vượt mức binh thuong | Tim dia chi sinh Huynh de trong que lam ma so |
| tu_son_then_chot_giai_quyet | Hao Tu Son la then chot cua que (giai quyet dieu kien tac dong) | Dia chi Tu Son la ma so, hoac dia chi giai quyet van de Tu Son |
| giai_quyet_van_de_xung_hay_hop | Dia chi can giai quyet (bị han che boi hop hoac xung) | Chi xung mat no hoac chi hop tru no = ma so ung vien |
| dung_than_can_tro_giup | Dung than huu tu, can tro giup tu ngoai | Dia chi sinh/phu/hop Dung than la ma so |
| ung_ky_la_ma_so | Dung than + an ung ky | Dia chi ung voi Dung than = ma so theo thoi gian ung |
| mark_six_12_con_giap | Mark Six Hong Kong co mau so dac biet lien quan 12 con giap | Phuong phap 12 dia chi rat phu hop voi de bai nay |

```yaml
# TYPE: data | core_rules
# SECTION: core_rules
core_rules:
  - rule: mark_six_dung_the_tai
    condition: xo_so_mark_six_phan_tich_co_trung_hay_khong
    effect: dung_than_la_The_Tai
  - rule: tim_chi_tro_giup_dung_than
    condition: dung_than_suy_can_tro_giup
    effect: dia_chi_trong_que_sinh_phu_dung_than_la_ma_so
  - rule: huynh_qua_vuong_tim_sinh_huynh
    condition: huynh_de_qua_vuong_dong_hoa_hoi_dau_sinh
    effect: tim_dia_chi_sinh_huynh_de_la_ma_so
  - rule: tu_son_then_chot_giai_quyet
    condition: hao_tu_son_la_then_chot_giai_quyet_dieu_kien
    effect: dia_chi_tu_son_la_ma_so_hoac_chi_giai_quyet_van_de
  - rule: giai_quyet_van_de_xung_hay_hop
    condition: co_dia_chi_bi_han_che_boi_hop_hoac_xung
    effect: chi_xung_mat_no_hoac_chi_hop_tru_no_la_ma_so
  - rule: dung_than_can_tro_giup
    condition: dung_than_huu_tu_can_tro_giup
    effect: dia_chi_sinh_phu_hop_dung_than_la_ma_so
  - rule: ung_ky_la_ma_so
    condition: phan_tich_dung_than_an_ung_ky
    effect: dia_chi_ung_voi_dung_than_la_ma_so_theo_thoi_gian
  - rule: mark_six_12_con_giap
    condition: xo_so_mark_six_hong_kong
    effect: phuong_phap_12_dia_chi_rat_phu_hop_voi_de_bai_nay
```

## Case Patterns

### Vi du vuong_5: Mark Six — Huynh qua vuong, tim dia chi sinh Huynh

**Ngay thang:** Ngay Ky Mui thang Thin (Tuan khong: Ty, Suu)

**Que:** Kim cung: Hoa Dia Tan bien Phong Loi Ich

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | Quan Quy | Ti-Hoa | | | The Tai | Mao-Moc | Cau |
| 5 | | Phu Mau | Mui-Tho | | x | Quan Quy | Ti-Hoa | Tuoc |
| 4 | The | Huynh De | Dau-Kim | | | Phu Mau | Mui-Tho | Long |
| 3 | | The Tai | Mao-Moc | | | Phu Mau | Thin-Tho | Vu |
| 2 | | Quan Quy | Ti-Hoa | | | The Tai | Dan-Moc | Ho |
| 1 | Ung | Phu Mau | Mui-Tho | Tu-Ty | | Tu Son | Ty-Thuy | Xa |

**Giai doan:**
- Lay The Tai lam Dung than.
- The Tai Mao moc khong duoc Nhat Nguyet sinh phu la huu tu. Ki than Huynh De duoc Nhat Nguyet sinh phu.
- Hao 5 va hao so lai phat dong den sinh, Huynh De dong hoa hoi dau sinh — day la to hop Huynh De qua vuong, trai lai khong khac Tai.
- Huynh De cang vuong cang tot. Do do, chon ma so thi nen tim trong dia chi sinh hao Huynh De.
- Huynh De Dau kim: sinh boi Tho (Thin, Tuat, Suu, Mui) → chon trong cac chi Tho nay.

**Ma so du doan:** Tim trong dia chi sinh Huynh De (Tho sinh Kim → Thin, Tuat, Suu, Mui)

**Nghiem chung:** Qua nhien xuat hien rong (Thin).

### Vi du vuong_6: Mark Six — Tu Son Hoi thuy la then chot, giai quyet Suu tho

**Ngay thang:** Ngay Mau Dan thang Ti (Tuan khong: Than, Dau)

**Que:** Kim cung: Trach Dia Tuy bien Khon Vi Dia

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | | Phu Mau | Mui-Tho | | | Huynh De | Dau-Kim | Tuoc |
| 5 | Ung | Huynh De | Dau-Kim | | x | Tu Son | Hoi-Thuy | Long |
| 4 | | Tu Son | Hoi-Thuy | | | Phu Mau | Suu-Tho | Vu |
| 3 | | The Tai | Mao-Moc | | | The Tai | Mao-Moc | Ho |
| 2 | The | Quan Quy | Ti-Hoa | | | Quan Quy | Ti-Hoa | Xa |
| 1 | | Phu Mau | Mui-Tho | | | Phu Mau | Mui-Tho | Cau |

**Giai doan:**
- Lay The Tai lam Dung than.
- The Tai Mao moc duoc Nhat phu la vuong tuong, Huynh De Dau kim phat dong den khac.
- NHUNG Tu Son Hoi thuy phat dong dan hoa → day la then chot cua que.
- Hoi thuy Nguyet pha, co Nhat hop thi da bat pha, cho khong tot chinh la hoa Suu tho hoi dau khac.
- Vi vay, dia chi giai quyet Suu tho chinh la ma so:
  - Mot la Mui tho xung mat Suu tho.
  - Hai la Ty thuy hop tru Suu tho.
- Ma so nen nam trong hai dia chi nay (Mui hoac Ty).

**Ma so du doan:** Mui tho (xung Suu) hoac Ty thuy (hop Suu)

**Nghiem chung:** Ket qua la ra chuot (Ty).

### Vi du vuong_7: Mark Six — Dung than Dau kim can tro giup, phan tich ung ky

**Ngay thang:** Ngay Dinh Hoi thang Ti (Tuan khong: Ngo, Mui)

**Que:** Hoa cung: Hoa Thuy Vi Te bien Loi Dia Du

| Hao | T/U | Luc Than | Chi | Phuc | Dong | Luc Than (bien) | Chi (bien) | Luc Thu |
|---|---|---|---|---|---|---|---|---|
| 6 | Ung | Huynh De | Ti-Hoa | | x | Tu Son | Tuat-Tho | Long |
| 5 | | Tu Son | Mui-Tho | | | The Tai | Than-Kim | Vu |
| 4 | | The Tai | Dau-Kim | | | Huynh De | Ngo-Hoa | Ho |
| 3 | The | Huynh De | Ngo-Hoa | | | Phu Mau | Mao-Moc | Xa |
| 2 | | Tu Son | Thin-Tho | | x | Huynh De | Ti-Hoa | Cau |
| 1 | | Phu Mau | Dan-Moc | | | Tu Son | Mui-Tho | Tuoc |

**Giai doan:**
- Lay The Tai lam Dung than.
- The Tai Dau kim khong duoc Nhat Nguyet sinh phu la huu tu. Can tro giup tu ben ngoai.
- Trong que Huynh De Ti hoa phat dong den khac, nhung hoa Tuat tho nhap Mo la cat → Tuat tho co tac dung tot, Tuat tho cung co the sinh The Tai (Tho sinh Kim).
- Hao 2 Tu Son Thin tho phat dong den sinh, dong thoi cung hop tru Dung than.
- Neu an ung ky de phan tich, Dau kim va Mao moc cung o pham vi nay.
- Vi vay, Tuat tho, Thin tho, Dau kim va Mao moc deu co the la ma so.

**Ma so du doan:** Tuat tho, Thin tho, Dau kim, Mao moc

**Nghiem chung:** Cuoi cung ra ga (Dau).

```yaml
# TYPE: data | case_patterns
# SECTION: case_patterns
case_patterns:
  - scenario: mark_six_huynh_qua_vuong_tim_chi_sinh_huynh
    vi_du: vuong_5
    ngay_thang: "Ngay Ky Mui thang Thin (Tuan khong Ty Suu)"
    que_chinh: Hoa Dia Tan
    que_bien: Phong Loi Ich
    cung: Kim
    dung_than: the_tai_mao_moc
    hao_then_chot: huynh_de_dau_kim_qua_vuong_hoa_hoi_dau_sinh
    phan_tich_dia_chi: Huynh_De_Dau_Kim_sinh_boi_Tho_chon_Thin_Tuat_Suu_Mui
    ma_so_du_doan:
      - Thin
      - Tuat
      - Suu
      - Mui
    trigger_pattern:
      - tai_huu_tu_ki_than_huynh_vuong
      - huynh_qua_vuong_dong_hoa_hoi_dau_sinh
      - huynh_cang_vuong_cang_tot_tim_chi_sinh_huynh
    interpretation: huynh_qua_vuong_nguoc_lai_tot_tim_dia_chi_tho_sinh_kim
    outcome: ra_thin_rong
  - scenario: mark_six_tu_son_then_chot_giai_quyet_suu_tho
    vi_du: vuong_6
    ngay_thang: "Ngay Mau Dan thang Ti (Tuan khong Than Dau)"
    que_chinh: Trach Dia Tuy
    que_bien: Khon Vi Dia
    cung: Kim
    dung_than: the_tai_mao_moc
    hao_then_chot: tu_son_hoi_thuy_nguyet_pha_nhat_hop_bat_pha_hoa_suu_tho
    phan_tich_dia_chi: giai_quyet_Suu_tho_bang_Mui_xung_hoac_Ty_hop
    ma_so_du_doan:
      - Mui
      - Ty
    trigger_pattern:
      - tai_vuong_nhat_phu_nhung_huynh_dong_khac
      - tu_son_dong_dan_hoa_la_then_chot
      - hoa_suu_tho_can_giai_quyet
      - mui_xung_suu_hoac_ty_hop_suu
    interpretation: tu_son_then_chot_giai_quyet_suu_bang_xung_hoac_hop
    outcome: ra_ty_chuot
  - scenario: mark_six_dung_than_huu_tu_can_tro_ung_ky
    vi_du: vuong_7
    ngay_thang: "Ngay Dinh Hoi thang Ti (Tuan khong Ngo Mui)"
    que_chinh: Hoa Thuy Vi Te
    que_bien: Loi Dia Du
    cung: Hoa
    dung_than: the_tai_dau_kim
    hao_then_chot: huynh_dong_hoa_tuat_sinh_tai_tu_son_dong_sinh_hop_tai
    phan_tich_dia_chi: Tuat_sinh_Kim_Thin_sinh_Kim_Dau_chinh_chi_Mao_ung_ky
    ma_so_du_doan:
      - Tuat
      - Thin
      - Dau
      - Mao
    trigger_pattern:
      - dung_than_huu_tu_can_tro_giup
      - huynh_hoa_tuat_nhap_mo_la_cat_tuat_sinh_tai
      - tu_son_thin_dong_sinh_hop_tai
      - ung_ky_dau_mao_trong_pham_vi
    interpretation: nhieu_chi_ho_tro_dung_than_deu_la_ma_so_ung_vien
    outcome: ra_dau_ga
```

## Principles

- Mark Six Hong Kong phu hop voi phuong phap 12 dia chi vi ma so dac biet lien quan 12 con giap.
- Dung than = The Tai. Tim Dung than vung/yeu truoc, sau do tim chi ho tro.
- Ba phong phap tim ma so:
  1. **Huynh qua vuong**: Tim dia chi sinh Huynh De (vi Huynh qua vuong khong khac Tai, nguoc lai tot).
  2. **Then chot giai quyet**: Tim hao then chot (Tu Son, Quan Quy...) cua que va dia chi giai quyet van de cua no (xung, hop, sinh).
  3. **Ung ky + tro giup**: Tim dia chi sinh/phu/hop Dung than, an ung ky.
- Co the co nhieu ma so ung vien trong mot que.
- Mark Six dung cho xo so co chon so cu the; neu chi can biet trung hay khong, dung file 05.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Mark Six: Dung than = The Tai. Tim chi ho tro Dung than de chon ma so."
  - id: p2
    rule: "Phuong phap 1 (Huynh qua vuong): Tim dia chi SINH Huynh De vi Huynh qua vuong la tot."
  - id: p3
    rule: "Phuong phap 2 (Then chot giai quyet): Xac dinh hao then chot, tim chi xung/hop giai quyet no."
  - id: p4
    rule: "Phuong phap 3 (Ung ky + tro giup): Tim chi sinh/phu/hop Dung than theo ung ky."
  - id: p5
    rule: "Mark Six Hong Kong: ma so dac biet lien quan 12 con giap → 12 dia chi rat phu hop."
  - id: p6
    rule: "Co the co nhieu ma so ung vien trong 1 que. Chon theo do tin cay cua tung chi."
```
