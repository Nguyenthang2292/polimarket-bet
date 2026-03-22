# Ngu Hanh: du lieu chuan hoa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: ngu_hanh_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 00-ngu-hanh.md | cut -c1-16
language: vi
domain: iching
topic: ngu_hanh
status: active
last_updated: 2026-03-16
source_type: summary
source_coverage:
  primary_source: general_iching_foundation
  direct_from_source:
    - ngu_hanh_element_definitions
    - tuong_sinh_tuong_khac_relationships
    - vuong_suy_by_season
    - am_duong_ngu_hanh_map
    - dia_chi_reverse_lookup
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - yaml_hoa_de_parse
parsing_hint:
  primary_sections:
    - schema
    - foundation
    - elements
    - relationships
    - principles
  preferred_relation_keys:
    - relation
    - from
    - to
```

## Retrieval Notes

```yaml
# TYPE: retrieval | provenance
# SECTION: retrieval_notes
retrieval_notes:
  verified_from:
    - general_iching_foundation
  recommended_chunk_units:
    - foundation
    - elements
    - relationships
    - vuong_suy
    - am_duong
  retrieval_aliases:
    - ngũ hành
    - tương sinh
    - tương khắc
    - vượng tướng hưu tù tử
    - mộc hỏa thổ kim thủy
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/01-thien-can.md
    - src/iching/knowledge/luc-hao/reference/02-dia-chi.md
    - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md
  caution:
    - vuong_suy_theo_mua_o_day_la_cho_ngu_hanh_tong_quat_vuong_suy_cua_hao_trong_que_xem_tai_13
    - tra_cuu_thuoc_tinh_dia_chi_day_du_xem_tai_02_dia_chi
```
```

## Source Boundary

- file này giữ ownership cho định nghĩa ngũ hành, quan hệ tương sinh tương khắc, và vượng suy theo mùa ở cấp độ nền tảng.
- mapping ngũ hành → thiên can: xem `01-thien-can.md`; mapping ngũ hành → địa chi: xem `02-dia-chi.md`.
- vượng suy của từng hào trong quẻ (kết hợp với nguyệt kiến): xem `13-suy-vuong-cua-hao.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - ngu_hanh_element_definitions
    - tuong_sinh_tuong_khac_cycles
    - vuong_suy_by_season_general
    - am_duong_ngu_hanh_map
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/01-thien-can.md: thien_can_ngu_hanh_mapping
    - src/iching/knowledge/luc-hao/reference/02-dia-chi.md: dia_chi_ngu_hanh_mapping
    - src/iching/knowledge/luc-hao/reference/13-suy-vuong-cua-hao.md: vuong_suy_application_in_hexagram
```
```

## Schema

<!-- merged in YAML below -->
```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
element_fields:
  - code
  - name_vi
  - am_duong
  - core_properties
  - examples
  - color
  - direction

relationship_fields:
  - relation
  - from
  - to
  - explanation
  - source_basis
```

## Foundation

- Ngu hanh la nam nguyen to vat chat co ban nhat cau thanh the gioi theo goc nhin Dich hoc.
- Van su van vat deu bao ham ngu hanh; su phat sinh va phat trien cua su vat la ket qua cua tuong tac ngu hanh.
- Hoc thuyet ngu hanh khong chi dung de phan loai tinh chat su vat ma con mo ta quy luat van dong noi tai cua su vat.

```yaml
# TYPE: data | foundation
# SECTION: core_definition
foundation:
  - id: f1
    rule: "Ngu hanh la nam nguyen to vat chat co ban nhat cau thanh the gioi theo goc nhin Dich hoc."
  - id: f2
    rule: "Van su van vat deu bao ham ngu hanh; su phat sinh va phat trien cua su vat la ket qua cua tuong tac ngu hanh."
  - id: f3
    rule: "Hoc thuyet ngu hanh vua phan loai tinh chat su vat, vua mo ta quy luat van dong noi tai cua su vat."
```

## Elements

| code | name_vi | am_duong | core_properties | examples | color | direction |
| --- | --- | --- | --- | --- | --- | --- |
| thuy | Thuy | am   | ret lanh; huong xuong; am uot; tuoi nhuan | nuoc; mua; tuyet; dem; bang | den | bac |
| hoa  | Hoa  | duong | am ap; sang ngoi; huong len; boc len | ngon lua; quang mang; mua he | do | nam |
| moc  | Moc  | duong | sinh soi; nhu hoa; dung thang; gian ra | thuc vat; hoa co; mua xuan; sang som | xanh | dong |
| kim  | Kim  | am   | thanh luong; sach se; tuc hang; thu liem | kim loai; mua thu | trang | tay |
| tho  | Tho  | trung | sinh duong; sinh hoa; thu nap; bien hoa | dat; nui; trung uong | vang | trung tam |

## Relationships

### Tuong sinh

*Nguon goc quy nap: `quan_sat_tu_nhien`.*

| relation | from | to | explanation |
| --- | --- | --- | --- |
| tuong_sinh | thuy | moc | Nuoc tuoi cay coi tuoi tot. |
| tuong_sinh | moc | hoa | Go chay tao ra lua. |
| tuong_sinh | hoa | tho | Lua thieu vat chat thanh tro dat. |
| tuong_sinh | tho | kim | Kim loai duoc khai thac tu trong dat. |
| tuong_sinh | kim | thuy | Kim loai duoc quy nap la sinh thuy. |

### Tuong khac

*Nguon goc quy nap: `quan_sat_tu_nhien`.*

| relation | from | to | explanation |
| --- | --- | --- | --- |
| tuong_khac | thuy | hoa | Nuoc dap tat lua. |
| tuong_khac | hoa | kim | Lua lam nong chay kim loai. |
| tuong_khac | kim | moc | Dao keo kim loai chat duoc cay. |
| tuong_khac | moc | tho | Cay dam re xuyen dat cat. |
| tuong_khac | tho | thuy | Dat dap de co the ngan dong nuoc. |

<!-- merged in YAML below -->
## Relationships (YAML for extraction)

```yaml
# TYPE: data | relationships
# SECTION: ngu_hanh_relationships
relationships:
  source_basis: quan_sat_tu_nhien
  items:
    - relation: tuong_sinh
      from: thuy
      to: moc
      explanation: Nuoc tuoi cay coi tuoi tot.
    - relation: tuong_sinh
      from: moc
      to: hoa
      explanation: Go chay tao ra lua.
    - relation: tuong_sinh
      from: hoa
      to: tho
      explanation: Lua thieu vat chat thanh tro dat.
    - relation: tuong_sinh
      from: tho
      to: kim
      explanation: Kim loai duoc khai thac tu trong dat.
    - relation: tuong_sinh
      from: kim
      to: thuy
      explanation: Kim loai duoc quy nap la sinh thuy.

    - relation: tuong_khac
      from: thuy
      to: hoa
      explanation: Nuoc dap tat lua.
    - relation: tuong_khac
      from: hoa
      to: kim
      explanation: Lua lam nong chay kim loai.
    - relation: tuong_khac
      from: kim
      to: moc
      explanation: Dao keo kim loai chat duoc cay.
    - relation: tuong_khac
      from: moc
      to: tho
      explanation: Cay dam re xuyen dat cat.
    - relation: tuong_khac
      from: tho
      to: thuy
      explanation: Dat dap de co the ngan dong nuoc.
```

## Vuong Suy Theo Mua (vuong_tuong_huu_tu_tu_)

Moi ngu hanh co suc luc khac nhau tuy theo mua hien tai (xac dinh qua Nguyet lenh).
Nam muc do tu manh den yeu: **Vuong -> Tuong -> Huu -> Tu -> Tu**.

| mua   | vuong | tuong | huu  | tu   | tu_  |
| ----- | ----- | ----- | ---- | ---- | ---- |
| xuan  | moc   | hoa   | thuy | kim  | tho  |
| ha    | hoa   | tho   | moc  | thuy | kim  |
| thu   | kim   | thuy  | tho  | hoa  | moc  |
| dong  | thuy  | moc   | kim  | tho  | hoa  |
| tu_quy| tho   | kim   | hoa  | moc  | thuy |

> **Tu Quy** (tu_quy): 18 ngay cuoi moi mua, ung voi thang Thin/Mui/Tuat/Suu - Tho tro nen vuong.

```yaml
# TYPE: data | vuong_suy_rules
# SECTION: vuong_suy_by_season
vuong_suy:
  levels:
    - { rank: 1, code: vuong,  meaning: "Ngu hanh cua mua - manh nhat, duoc sinh vuong" }
    - { rank: 2, code: tuong,  meaning: "Ngu hanh duoc mua sinh ra - manh thu hai" }
    - { rank: 3, code: huu,    meaning: "Ngu hanh da sinh ra mua - dang nghi, trung binh" }
    - { rank: 4, code: tu,     meaning: "Ngu hanh bi mua khac - bi kiem che, yeu" }
    - { rank: 5, code: tu_,    meaning: "Ngu hanh khac mua nhung khong thang - yeu nhat" }

  by_season:
    - mua: xuan
      dia_chi_thang: [dan, mao, thin]
      vuong: moc
      tuong: hoa
      huu: thuy
      tu: kim
      tu_: tho
    - mua: ha
      dia_chi_thang: [ti, ngo, mui]
      vuong: hoa
      tuong: tho
      huu: moc
      tu: thuy
      tu_: kim
    - mua: thu
      dia_chi_thang: [than, dau, tuat]
      vuong: kim
      tuong: thuy
      huu: tho
      tu: hoa
      tu_: moc
    - mua: dong
      dia_chi_thang: [hoi, ty, suu]
      vuong: thuy
      tuong: moc
      huu: kim
      tu: tho
      tu_: hoa
    - mua: tu_quy
      dia_chi_thang: [thin, mui, tuat, suu]
      note: "18 ngay cuoi moi mua - Tho tro nen vuong"
      vuong: tho
      tuong: kim
      huu: hoa
      tu: moc
      tu_: thuy
```

## Am Duong

Vu tru la to hop Am Duong khong lo - Am Duong dua vao nhau ma ton tai, khong the doc lap.
Moi ngu hanh mang ban chat Am hoac Duong:

| am_duong | ngu_hanh          | ghi chu |
| -------- | ----------------- | ------- |
| duong    | moc, hoa          | huong len, sinh truong, mo rong |
| am       | kim, thuy         | huong xuong, thu liem, tinh lang |
| trung    | tho               | trung hoa, bien hoa, khong thien ve ben nao |

> Khi ket hop voi Thien Can: Giap = Duong Moc, At = Am Moc; Nham = Duong Thuy, Quy = Am Thuy... (xem `01-thien-can.md`)

```yaml
# TYPE: data | am_duong_map
# SECTION: am_duong_ngu_hanh
am_duong_ngu_hanh:
  - { ngu_hanh: moc,  am_duong: duong }
  - { ngu_hanh: hoa,  am_duong: duong }
  - { ngu_hanh: tho,  am_duong: trung }
  - { ngu_hanh: kim,  am_duong: am }
  - { ngu_hanh: thuy, am_duong: am }
```

## Tra Cuu Nguoc: Ngu Hanh -> Dia Chi

| ngu_hanh | dia_chi                        |
| -------- | ------------------------------ |
| thuy     | ty, hoi                        |
| moc      | dan, mao                       |
| hoa      | ti, ngo                        |
| kim      | than, dau                      |
| tho      | suu, thin, mui, tuat           |

> Tra cuu day du thuoc tinh tung dia chi: xem `02-dia-chi.md`

## Principles

- Tuong sinh va tuong khac cung ton tai de duy tri can bang dong.
- Ngu hanh vua la he phan loai tinh chat su vat, vua la mo hinh quy luat van dong noi tai cua su vat.
- Neu chi co tuong sinh: he co the phat trien qua muc va mat on dinh.
- Neu chi co tuong khac: he co the bi uc che, thieu kha nang sinh hoa.
- Can bang giua hai quy luat la dieu kien cho bien hoa va phat trien ben vung.

<!-- merged in YAML below -->
```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Tuong sinh va tuong khac cung ton tai de duy tri can bang dong."
  - id: p2
    rule: "Ngu hanh vua la he phan loai tinh chat su vat, vua la mo hinh quy luat van dong noi tai cua su vat."
  - id: p3
    rule: "Neu chi co tuong sinh: he co the phat trien qua muc va mat on dinh."
  - id: p4
    rule: "Neu chi co tuong khac: he co the bi uc che, thieu kha nang sinh hoa."
  - id: p5
    rule: "Can bang giua hai quy luat la dieu kien cho bien hoa va phat trien ben vung."
```

## Glossary

- tuong_sinh: quan he thuc day, nuoi duong, lam phat trien.
- tuong_khac: quan he kiem che, dieu tiet, han che phat trien qua muc.
- ngu_hanh: he 5 nguyen to co ban - thuy, hoa, moc, kim, tho.
- quan_sat_tu_nhien: nguon goc quy nap tu quan sat tu nhien cua cac vong sinh/khac.
- balance: trang thai can bang dong giua sinh va khac.
- vuong: ngu hanh cua mua - suc luc cuc manh.
- tuong: ngu hanh duoc mua sinh - suc luc manh.
- huu: ngu hanh da sinh mua - dang nghi, suc luc trung binh.
- tu: ngu hanh bi mua khac - suc luc yeu.
- tu_: ngu hanh khac mua nhung khong thang duoc - suc luc yeu nhat.
- nguyet_lenh: Dia chi cua thang boi - xac dinh mua, tu do suy ra vuong suy cua moi ngu hanh.

<!-- merged in YAML below -->
```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: tuong_sinh
    def: "Quan he thuc day, nuoi duong, lam phat trien."
  - term: tuong_khac
    def: "Quan he kiem che, dieu tiet, han che phat trien qua muc."
  - term: ngu_hanh
    def: "He 5 nguyen to co ban: thuy, hoa, moc, kim, tho."
  - term: quan_sat_tu_nhien
    def: "Nguon goc quy nap tu quan sat tu nhien cua cac vong sinh/khac."
  - term: balance
    def: "Trang thai can bang dong giua sinh va khac."
  - term: vuong
    def: "Ngu hanh cua mua - suc luc cuc manh."
  - term: tuong
    def: "Ngu hanh duoc mua sinh - suc luc manh."
  - term: huu
    def: "Ngu hanh da sinh mua - dang nghi, suc luc trung binh."
  - term: tu
    def: "Ngu hanh bi mua khac - suc luc yeu."
  - term: tu_
    def: "Ngu hanh khac mua nhung khong thang duoc - suc luc yeu nhat."
  - term: nguyet_lenh
    def: "Dia chi cua thang boi - xac dinh mua, tu do suy ra vuong suy cua moi ngu hanh."
```
