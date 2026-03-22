# Bat Quai: du lieu chuan hoa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: bat_quai_reference_v1
version: "1.0.0"
content_hash: ""  # sha256sum 03-bat-quai.md | cut -c1-16
language: vi
domain: iching
topic: bat_quai
status: active
last_updated: 2026-03-16
source_type: summary
source_coverage:
  primary_source: general_iching_foundation
  direct_from_source:
    - bat_quai_element_definitions
    - cau_truc_que_structure
    - cung_system
    - hao_dong_tinh_rules
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - workflow_bridge_section
    - yaml_hoa_de_parse
parsing_hint:
  primary_sections:
    - schema
    - cau_truc_que
    - elements
    - quai_polarity
    - hao_dong_tinh
    - fixtures
    - cung_phan
    - workflow_bridge
    - principles
  preferred_lookup_keys:
    - code
    - name_vi
    - ngu_hanh
    - ky_hieu
  important: >
    Trong Luc hao, biet mot que thuoc CUNG nao la bat buoc de xac dinh
    ngu hanh cua que va an Luc Than. Tat ca que trong cung mot cung
    mang ngu hanh cua cung do.
```

## Retrieval Notes

```yaml
# TYPE: retrieval | provenance
# SECTION: retrieval_notes
retrieval_notes:
  verified_from:
    - general_iching_foundation
  recommended_chunk_units:
    - cau_truc_que
    - elements
    - quai_polarity
    - cung_phan
  retrieval_aliases:
    - bát quái
    - tám quái
    - càn khảm cấn chấn tốn ly khôn đoài
    - cung quẻ
    - quẻ nội quẻ ngoại
    - hào động hào tĩnh
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md
    - src/iching/knowledge/luc-hao/reference/04-luc-than.md
    - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md
  caution:
    - bang_fixtures_trong_file_nay_la_lookup_khong_phai_quy_tac_luan_que
    - ung_dung_luc_than_assignment_xem_04_luc_than
```

## Source Boundary

- file này giữ ownership cho định nghĩa bát quái, cấu trúc quẻ, hệ thống cung, và quy tắc hào động tĩnh.
- lục thân assignment vào hexagram: xem `04-luc-than.md`.
- tương tác động tĩnh và sinh khắc giữa các hào: xem `17-sinh-khac-hao-dong-tinh.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - bat_quai_element_property_map
    - hexagram_structure_rules
    - cung_assignment_system
    - hao_dong_tinh_definitions
    - quai_polarity_map
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md: element_relationship_cycles
    - src/iching/knowledge/luc-hao/reference/04-luc-than.md: luc_than_assignment_to_hexagram
    - src/iching/knowledge/luc-hao/reference/17-sinh-khac-hao-dong-tinh.md: dong_tinh_interaction_logic
```

## Schema

```yaml
element_fields:
  - code        # ma dinh danh ASCII khong dau
  - name_vi     # ten chuan hoa ASCII khong dau
  - ky_hieu     # ky hieu rut gon 3 bit / mau hao
  - ngu_hanh    # ngu hanh: moc | hoa | tho | kim | thuy
  - tuong       # tuong tu nhien
  - phuong_vi   # phuong vi
  - gia_dinh    # thanh vien gia dinh dai dien
  - co_the      # bo phan co the
  - noi_tang    # noi tang

cung_fields:
  - cung_code   # ma cung (trung voi que don dai dien)
  - ngu_hanh    # ngu hanh cua cung
  - danh_sach_code # 8 que trong cung theo thu tu
  - vi_tri      # vi tri que trong cung (bat_thuan -> quy_hon)

hao_state_fields:
  - ket_qua_tung    # ket qua so mat chu / mat khong chu
  - ten_hao         # thieu duong | thieu am | lao duong | lao am
  - ky_hieu_goc     # ky hieu khi ghi que chu
  - dong_tinh       # dong | tinh
  - bien_thanh      # hao bien thanh gi o que bien
``` 

## Cau Truc Que

- 1 hao la don vi co ban cua que.
- 3 hao hop thanh 1 quai, tuong trung Thien - Dia - Nhan tam tai.
- 2 quai chong len nhau tao thanh 1 trong que gom 6 hao.
- 8 quai don chong ghep tao thanh 64 trong que.

```yaml
# TYPE: data | structure
# SECTION: cau_truc_que
cau_truc_que:
  - concept: hao
    size: 1
    note: "Don vi co ban cua que."
  - concept: quai
    size: 3
    note: "3 hao = 1 quai, tuong trung thien-dia-nhan tam tai."
  - concept: trong_que
    size: 6
    note: "2 quai chong len nhau = 1 trong que."
  - concept: total_trong_que
    size: 64
    note: "8 quai don chong ghep thanh 64 trong que."
```

## Elements (Bat Quai don)

| code | name_vi | ky_hieu | ngu_hanh | tuong | phuong_vi | gia_dinh | co_the | noi_tang |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **can** | Can_thien | 111 | kim | Troi (Thien) | tay_bac | Cha | Dau | Phoi, dai trang |
| **khon** | Khon | 000 | tho | Dat (Dia) | tay_nam | Me | Bung | La lach, da day |
| **chan** | Chan | 100 | moc | Sam (Loi) | dong | Truong nam | Chan | Gan |
| **ton** | Ton | 011 | moc | Gio (Phong) | dong_nam | Truong nu | Dui (Co) | Gan |
| **kham** | Kham | 010 | thuy | Nuoc (Thuy) | bac | Nam giua | Tai | Than, bang quang |
| **ly** | Ly | 101 | hoa | Lua (Hoa) | nam | Nu giua | Mat | Tim, ruot non |
| **can_son** | Can_son | 001 | tho | Nui (Son) | dong_bac | Nam ut | Tay | La lach, da day |
| **doai** | Doai | 110 | kim | Dam (Trach) | tay | Nu ut | Mieng | Phoi, dai trang |

> **Khau quyet nho hinh:** Can_thien 3 lien  -  Khon 6 doan  -  Chan nam ngua  -  Can_son bat up  -  Kham trong day  -  Ly trong rong  -  Ton duoi thieu  -  Doai tren thieu.

<!-- merged in YAML below -->
## Elements (YAML for extraction)

```yaml
bat_quai:
  - { code: can,     name_vi: Can_thien,  ky_hieu: "111", ngu_hanh: kim,  tuong: thien, phuong_vi: tay_bac,  gia_dinh: cha,        co_the: dau,    noi_tang: [phoi, dai_trang] }
  - { code: khon,    name_vi: Khon, ky_hieu: "000", ngu_hanh: tho,  tuong: dia,   phuong_vi: tay_nam,  gia_dinh: me,         co_the: bung,   noi_tang: [la_lach, da_day] }
  - { code: chan,    name_vi: Chan, ky_hieu: "100", ngu_hanh: moc,  tuong: loi,   phuong_vi: dong,     gia_dinh: truong_nam, co_the: chan,   noi_tang: [gan] }
  - { code: ton,     name_vi: Ton,  ky_hieu: "011", ngu_hanh: moc,  tuong: phong, phuong_vi: dong_nam, gia_dinh: truong_nu,  co_the: dui,    noi_tang: [gan] }
  - { code: kham,    name_vi: Kham, ky_hieu: "010", ngu_hanh: thuy, tuong: thuy,  phuong_vi: bac,      gia_dinh: nam_giua,   co_the: tai,    noi_tang: [than, bang_quang] }
  - { code: ly,      name_vi: Ly,   ky_hieu: "101", ngu_hanh: hoa,  tuong: hoa,   phuong_vi: nam,      gia_dinh: nu_giua,    co_the: mat,    noi_tang: [tim, ruot_non] }
  - { code: can_son, name_vi: Can_son,  ky_hieu: "001", ngu_hanh: tho,  tuong: son,   phuong_vi: dong_bac, gia_dinh: nam_ut,     co_the: tay,    noi_tang: [la_lach, da_day] }
  - { code: doai,    name_vi: Doai, ky_hieu: "110", ngu_hanh: kim,  tuong: trach, phuong_vi: tay,      gia_dinh: nu_ut,      co_the: mieng,  noi_tang: [phoi, dai_trang] }
```

## Quai Am / Duong

- Duong quai: `can`, `chan`, `kham`, `can_son`
- Am quai: `khon`, `ton`, `ly`, `doai`

```yaml
# TYPE: data | polarity
# SECTION: quai_polarity
quai_polarity:
  duong_quai: [can, chan, kham, can_son]
  am_quai: [khon, ton, ly, doai]
```

## Hao Dong / Tinh

Day la phan bat buoc de **lap que bang ba dong xu**. Khong co quy tac nay thi khong the xac dinh:

- que chu
- hao nao dong, hao nao tinh
- que bien sau khi hao dong chuyen hoa

### Quy tac gieo

- Dung **3 dong xu** cho moi lan gieo.
- Quy uoc theo ban goc:
  - **mat co chu = Am**
  - **mat khong chu = Duong**
- Gieo **6 lan**, ghi **tu duoi len tren**: hao 1 den hao 6.

### Bang xac dinh hao

| ket_qua_tung | ten_hao | ky_hieu_goc | dong_tinh | bien_thanh |
| --- | --- | --- | --- | --- |
| 1 khong chu, 2 chu | Thieu duong | `---` | tinh | giu nguyen duong |
| 1 chu, 2 khong chu | Thieu am | `- -` | tinh | giu nguyen am |
| 3 khong chu | Lao duong | `O` | dong | bien thanh am |
| 3 chu | Lao am | `X` | dong | bien thanh duong |

### Dien giai thao tac

- **Thieu duong** va **Thieu am** la hao tinh: chi dung de lap **que chu**.
- **Lao duong** va **Lao am** la hao dong:
  - truoc het ghi vao **que chu**
  - sau do doi sang tinh doi lap de tao **que bien**
- Quy tac bien:
  - duong dong -> am
  - am dong -> duong

<!-- merged in YAML below -->
### Hao dong / tinh (YAML for extraction)

```yaml
# TYPE: data | hao_states
# SECTION: hao_dong_tinh
hao_dong_tinh:
  coin_rule:
    mat_co_chu: am
    mat_khong_chu: duong
    so_lan_gieo: 6
    huong_ghi: tu_duoi_len_tren

  states:
    - ket_qua_tung: "1_khong_chu_2_chu"
      ten_hao: thieu_duong
      ky_hieu_goc: "---"
      dong_tinh: tinh
      am_duong: duong
      bien_thanh: duong

    - ket_qua_tung: "1_chu_2_khong_chu"
      ten_hao: thieu_am
      ky_hieu_goc: "- -"
      dong_tinh: tinh
      am_duong: am
      bien_thanh: am

    - ket_qua_tung: "3_khong_chu"
      ten_hao: lao_duong
      ky_hieu_goc: "O"
      dong_tinh: dong
      am_duong: duong
      bien_thanh: am

    - ket_qua_tung: "3_chu"
      ten_hao: lao_am
      ky_hieu_goc: "X"
      dong_tinh: dong
      am_duong: am
      bien_thanh: duong
```

## Fixture: Gieo 6 Lan -> Que Chu -> Que Bien

Vi du chuan hoa tu ban goc:

- Lan 6: `2_khong_chu_1_chu` -> `thieu_am`
- Lan 5: `3_khong_chu` -> `lao_duong`
- Lan 4: `3_chu` -> `lao_am`
- Lan 3: `1_khong_chu_2_chu` -> `thieu_duong`
- Lan 2: `2_khong_chu_1_chu` -> `thieu_am`
- Lan 1: `1_khong_chu_2_chu` -> `thieu_duong`
- Ket qua: `chu_que = thuy_hoa_ky_te`, `bien_que = loi_hoa_phong`, `hao_dong = [4, 5]`

```yaml
# TYPE: data | fixture
# SECTION: fixture_gieo_6_lan
fixtures:
  - fixture_id: fx_gieo_6_lan_ky_te_phong
    source_lines: [505, 512]
    tosses_from_hao_6_to_hao_1:
      - "2_khong_chu_1_chu"
      - "3_khong_chu"
      - "3_chu"
      - "1_khong_chu_2_chu"
      - "2_khong_chu_1_chu"
      - "1_khong_chu_2_chu"
    chu_que_code: thuy_hoa_ky_te
    bien_que_code: loi_hoa_phong
    moving_lines: [4, 5]
```

## Cung Phan (Bat Quai Phan Cung - 64 Que)

64 que duoc chia thanh 8 cung, moi cung co 8 que. **Tat ca que trong cung cung mang ngu hanh cua cung do.**

### Thu tu vi tri que trong moi cung

| thu_tu | vi_tri | ghi_chu |
| --- | --- | --- |
| 1 | bat_thuan | Que chu cua cung (thuong ha dong nhat) |
| 2 | nhat_the | Bien hao 1 |
| 3 | nhi_the | Bien hao 2 |
| 4 | tam_the | Bien hao 3 |
| 5 | tu_the | Bien hao 4 |
| 6 | ngu_the | Bien hao 5 |
| 7 | du_hon | Que thu bay trong cung |
| 8 | quy_hon | Que cuoi cung cua cung |

### Danh sach 64 que theo 8 cung

| cung_code | ngu_hanh | danh_sach_8_que_name_vi |
| --- | --- | --- |
| **can** | kim | Can_thien, Cau, Don, Bi, Quan, Bac, Tan, Dai Huu |
| **doai** | kim | Doai, Khon, Tuy, Ham, Kien, Khiem, Tieu Qua, Quy Muoi |
| **ly** | hoa | Ly, Lu, Dinh, Vi Te, Mong, Hoan, Tung, Dong Nhan |
| **chan** | moc | Chan, Du, Giai, Hang, Thang, Tinh, Dai Qua, Tuy |
| **ton** | moc | Ton, Tieu Suc, Gia Nhan, Ich, Vo Vong, Phe Hap, Di, Co |
| **kham** | thuy | Kham, Tiet, Truan, Ky Te, Cach, Phong, Minh Di, Su |
| **can_son** | tho | Can_son, Bi, Dai Suc, Ton, Khue, Ly, Trung Phu, Tiem |
| **khon** | tho | Khon, Phuc, Lam, Thai, Dai Trang, Quai, Nhu, Ty |


<!-- merged in YAML below -->
```yaml
# TYPE: data | cung_map
# SECTION: cung_phan_64
cung_phan:
  - cung_code: can
    ngu_hanh: kim
    danh_sach_code: [bat_thuan_can, thien_phong_cau, thien_son_don, thien_dia_bi, phong_dia_quan, son_dia_bac, hoa_dia_tan, hoa_thien_dai_huu]
  - cung_code: doai
    ngu_hanh: kim
    danh_sach_code: [bat_thuan_doai, trach_thuy_khon, trach_dia_tuy, trach_son_ham, thuy_son_kien, dia_son_khiem, loi_son_tieu_qua, loi_trach_quy_muoi]
  - cung_code: ly
    ngu_hanh: hoa
    danh_sach_code: [bat_thuan_ly, hoa_son_lu, hoa_phong_dinh, hoa_thuy_vi_te, son_thuy_mong, phong_thuy_hoan, thien_thuy_tung, thien_hoa_dong_nhan]
  - cung_code: chan
    ngu_hanh: moc
    danh_sach_code: [bat_thuan_chan, loi_dia_du, loi_thuy_giai, loi_phong_hang, dia_phong_thang, thuy_phong_tinh, trach_phong_dai_qua, trach_loi_tuy]
  - cung_code: ton
    ngu_hanh: moc
    danh_sach_code: [bat_thuan_ton, phong_thien_tieu_suc, phong_hoa_gia_nhan, phong_loi_ich, thien_loi_vo_vong, hoa_loi_phe_hap, son_loi_di, son_phong_co]
  - cung_code: kham
    ngu_hanh: thuy
    danh_sach_code: [bat_thuan_kham, thuy_trach_tiet, thuy_loi_truan, thuy_hoa_ky_te, trach_hoa_cach, loi_hoa_phong, dia_hoa_minh_di, dia_thuy_su]
  - cung_code: can_son
    ngu_hanh: tho
    danh_sach_code: [bat_thuan_can_son, son_hoa_bi, son_thien_dai_suc, son_trach_ton, hoa_trach_khue, thien_trach_ly, phong_trach_trung_phu, phong_son_tiem]
  - cung_code: khon
    ngu_hanh: tho
    danh_sach_code: [bat_thuan_khon, dia_loi_phuc, dia_trach_lam, dia_thien_thai, loi_thien_dai_trang, trach_thien_quai, thuy_thien_nhu, thuy_dia_ty]
```

## Workflow Bridge

Sau khi hoan tat lop Bat Quai trong file nay, luong xu ly chuan la:

1. Lap `que_chu` va `que_bien` tu 6 lan gieo.
2. Phoi lop Can Chi / Dia Chi cho tung hao: xem `01-thien-can.md` va `02-dia-chi.md`.
3. An The Ung, dong thoi tim `ban_cung`: xem `06-the-ung.md`.
4. Phoi Luc Than theo `ban_cung`: xem `04-luc-than.md`.
5. Phoi Luc Than 6 gods theo `nhat_can`: xem `05-luc-than-6-gods.md`.

```yaml
# TYPE: data | workflow
# SECTION: workflow_bridge
workflow_bridge:
  - step: lap_que_chu_va_que_bien
    output: [que_chu, que_bien]
  - step: pho_can_chi_dia_chi
    see: [01-thien-can.md, 02-dia-chi.md]
  - step: an_the_ung_va_tim_ban_cung
    see: [06-the-ung.md]
  - step: pho_luc_than
    see: [04-luc-than.md]
  - step: pho_luc_than_6_gods
    see: [05-luc-than-6-gods.md]
```

## Principles

- 3 hao = 1 quai; 2 quai chong len nhau = 1 trong que gom 6 hao.
- Hao Duong = vach lien (--); Hao Am = vach dut (- -).
- Hao dong la chia khoa sinh ra **que bien**; neu khong co hao dong thi chi co que chu.
- Moi que trung diep (trong que) gom 6 hao: **Noi quai** (que ha - 3 hao duoi) + **Ngoai quai** (que thuong - 3 hao tren).
- Duong quai: `can`, `chan`, `kham`, `can_son`; Am quai: `khon`, `ton`, `ly`, `doai`.
- Xac dinh Cung la buoc bat buoc de biet ngu hanh cua que -> dung khi an Luc Than.
- Trinh tu toi thieu de lap que: ghi 6 hao tu duoi len -> xac dinh hao dong/tinh -> lap que chu -> lap que bien -> nap Can Chi/Dia Chi -> an The Ung/tim ban cung -> phoi Luc Than / Luc Than 6 gods.
- `ban_cung = thu_que = thuan_que`; cac que con lai trong cung la `phi_cung`.
- `du_hon` va `quy_hon` la nhan vi tri 7 va 8 trong cung mot cung.
- Luu y: `can_son` (Can_son 001 - Nui) va `can` (Can_thien 111 - Troi) la hai que khac nhau. Sau khi bo dau, nen phan biet qua `ky_hieu` 3 bit hoac `ngu_hanh` (`can_son = tho`, `can = kim`).


<!-- merged in YAML below -->
```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "3 hao = 1 quai; 2 quai chong len nhau = 1 trong que gom 6 hao."
  - id: p2
    rule: "Hao Duong = vach lien; Hao Am = vach dut."
  - id: p3
    rule: "Hao dong la chia khoa sinh ra que bien; neu khong co hao dong thi chi co que chu."
  - id: p4
    rule: "Moi trong que gom 6 hao: Noi quai (3 hao duoi) + Ngoai quai (3 hao tren)."
  - id: p5
    rule: "Duong quai: can, chan, kham, can_son; am quai: khon, ton, ly, doai."
  - id: p6
    rule: "Xac dinh Cung la buoc bat buoc de biet ngu hanh cua que - dung khi an Luc Than."
  - id: p7
    rule: "Trinh tu lap que: ghi 6 hao tu duoi len -> hao dong/tinh -> que chu -> que bien -> nap Can Chi/Dia Chi -> an The Ung/tim ban cung -> phoi Luc Than / Luc Than 6 gods."
  - id: p8
    rule: "ban_cung = thu_que = thuan_que; cac que con lai trong cung la phi_cung."
  - id: p9
    rule: "du_hon va quy_hon la nhan vi tri 7 va 8 trong cung."
  - id: p10
    rule: "can_son (Can_son - Tho) va can (Can_thien - Kim) la hai que khac nhau, tranh nham lan."
```
## Glossary

- ban_cung: Cung chu cua que - xac dinh ngu hanh de an Luc Than.
- thu_que: Que so 1 trong cung - con goi la `ban_cung`, `thuan_que`, `bat_thuan`.
- phi_cung: Cac que con lai sau que so 1 trong cung mot cung.
- du_hon: Que so 7 trong cung.
- quy_hon: Que so 8 trong cung.
- noi_quai: Que ha (3 hao duoi) cua trong que.
- ngoai_quai: Que thuong (3 hao tren) cua trong que.
- hao_dong: Hao lao am hoac lao duong - se bien sang trang thai doi lap de tao que bien.
- hao_tinh: Hao thieu am hoac thieu duong - khong bien.
- que_chu: Que ban dau ghi duoc tu 6 lan gieo.
- que_bien: Que tao ra sau khi doi cac hao dong.
- the_hao: Vi tri the que trong cung (nhat_the den ngu_the) - lien quan den hao The va hao Ung.


<!-- merged in YAML below -->
```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: ban_cung
    def: "Cung chu cua que - xac dinh ngu hanh de an Luc Than."
  - term: thu_que
    def: "Que so 1 trong cung - con goi la ban_cung, thuan_que, bat_thuan."
  - term: phi_cung
    def: "Cac que con lai sau que so 1 trong cung."
  - term: du_hon
    def: "Que so 7 trong cung."
  - term: quy_hon
    def: "Que so 8 trong cung."
  - term: noi_quai
    def: "Que ha (3 hao duoi) cua trong que."
  - term: ngoai_quai
    def: "Que thuong (3 hao tren) cua trong que."
  - term: hao_dong
    def: "Hao lao am hoac lao duong - se bien sang trang thai doi lap de tao que bien."
  - term: hao_tinh
    def: "Hao thieu am hoac thieu duong - khong bien."
  - term: que_chu
    def: "Que ban dau ghi duoc tu 6 lan gieo."
  - term: que_bien
    def: "Que tao ra sau khi doi cac hao dong."
  - term: the_hao
    def: "Vi tri the que trong cung (nhat_the den ngu_the) - lien quan den hao The va hao Ung."
```
