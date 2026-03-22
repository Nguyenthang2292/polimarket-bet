# Dia Chi: du lieu chuan hoa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: dia_chi_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 02-dia-chi.md | cut -c1-16
language: vi
domain: iching
topic: dia_chi
status: active
last_updated: 2026-03-15
source_type: summary
parsing_hint:
  primary_sections:
    - schema
    - elements
    - relationships
    - principles
  relationship_types:
    - luc_hop
    - luc_xung
    - tam_hop
    - tam_hinh
  preferred_relation_keys:
    - relation_type
    - participants
    - result
source_coverage:
  primary_source: general_iching_foundation
  direct_from_source:
    - dia_chi_element_definitions
    - luc_hop_pairs
    - luc_xung_pairs
    - tam_hop_cuc_groups
    - tam_hinh_groups
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - yaml_hoa_de_parse
```

## Retrieval Notes

```yaml
# TYPE: retrieval | provenance
# SECTION: retrieval_notes
retrieval_notes:
  verified_from:
    - general_iching_foundation
  recommended_chunk_units:
    - elements
    - relationships
  retrieval_aliases:
    - địa chi
    - thập nhị địa chi
    - tý sửu dần mão thìn tị ngọ mùi thân dậu tuất hợi
    - lục hợp địa chi
    - lục xung địa chi
    - tam hợp cục
    - tam hình
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md
    - src/iching/knowledge/luc-hao/reference/01-thien-can.md
    - src/iching/knowledge/luc-hao/reference/18-luc-hop.md
    - src/iching/knowledge/luc-hao/reference/19-tam-hop-cuc.md
    - src/iching/knowledge/luc-hao/reference/20-luc-xung.md
    - src/iching/knowledge/luc-hao/reference/21-tam-hinh.md
  caution:
    - file_nay_chi_liet_ke_du_lieu_tra_cuu_co_ban_ung_dung_luc_hop_luc_xung_trong_luan_que_xem_18_den_21
```

## Source Boundary

- file này giữ ownership cho định nghĩa địa chi, ngũ hành và âm dương của từng chi, và các bảng tra cứu quan hệ cơ bản.
- ứng dụng lục hợp, lục xung, tam hợp, tam hình trong luận quẻ: xem các file 18–21 tương ứng.
- mapping ngũ hành của địa chi: phối hợp với `00-ngu-hanh.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - dia_chi_definitions
    - ngu_hanh_am_duong_per_chi
    - basic_relationship_lookup_tables
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md: element_relationship_cycles
    - src/iching/knowledge/luc-hao/reference/18-luc-hop.md: luc_hop_application_rules
    - src/iching/knowledge/luc-hao/reference/19-tam-hop-cuc.md: tam_hop_cuc_application_rules
    - src/iching/knowledge/luc-hao/reference/20-luc-xung.md: luc_xung_application_rules
    - src/iching/knowledge/luc-hao/reference/21-tam-hinh.md: tam_hinh_application_rules
```

## Schema

<!-- merged in YAML below -->
```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
element_fields:
  - code         # ma dinh danh ASCII khong dau
  - name_vi      # ten chuan hoa ASCII khong dau
  - am_duong     # am | duong
  - ngu_hanh     # moc | hoa | tho | kim | thuy
  - phuong_vi    # dong | nam | tay | bac | dong_bac | tay_nam | dong_nam | tay_bac
  - mua          # xuan | ha | thu | dong
  - thang_duong  # thang duong lich tuong ung (so nguyen)
  - gio_canh     # khung gio Canh (chuoi)
  - dong_vat     # con vat dai dien

relationship_fields:
  - relation_type  # luc_hop | luc_xung | tam_hop | tam_hinh
  - relation_subtype
  - participants   # danh sach dia chi tham gia (code)
  - directed_pairs # danh sach cap co huong khi quan he khong doi xung
  - result         # ket qua / ngu hanh hoi tu (tam_hop)
  - meaning        # y nghia luan doan
```

## Elements

| code  | name_vi | am_duong | ngu_hanh | phuong_vi | mua   | thang_duong | gio_canh  | dong_vat |
| ----- | ------- | -------- | -------- | --------- | ----- | ----------- | --------- | -------- |
| ty    | Ty      | duong    | thuy     | bac       | dong  | 12          | 23h-1h    | Chuot    |
| suu   | Suu     | am       | tho      | dong_bac  | dong  | 1           | 1h-3h     | Trau     |
| dan   | Dan     | duong    | moc      | dong_bac  | xuan  | 2           | 3h-5h     | Ho       |
| mao   | Mao     | am       | moc      | dong      | xuan  | 3           | 5h-7h     | Tho      |
| thin  | Thin    | duong    | tho      | dong_nam  | xuan  | 4           | 7h-9h     | Rong     |
| ti    | Ti      | am       | hoa      | dong_nam  | ha    | 5           | 9h-11h    | Ran      |
| ngo   | Ngo     | duong    | hoa      | nam       | ha    | 6           | 11h-13h   | Ngua     |
| mui   | Mui     | am       | tho      | tay_nam   | ha    | 7           | 13h-15h   | De       |
| than  | Than    | duong    | kim      | tay_nam   | thu   | 8           | 15h-17h   | Khi      |
| dau   | Dau     | am       | kim      | tay       | thu   | 9           | 17h-19h   | Ga       |
| tuat  | Tuat    | duong    | tho      | tay_bac   | thu   | 10          | 19h-21h   | Cho      |
| hoi   | Hoi     | am       | thuy     | tay_bac   | dong  | 11          | 21h-23h   | Lon      |

<!-- merged in YAML below -->
## Elements (YAML for extraction)

```yaml
# TYPE: data | core_elements
# SECTION: dia_chi_data
dia_chi:
  - { code: ty,   name_vi: Ty,   am_duong: duong, ngu_hanh: thuy, phuong_vi: bac,      mua: dong,  thang_duong: 12, gio_canh: "23h-1h",  dong_vat: Chuot }
  - { code: suu,  name_vi: Suu,  am_duong: am,    ngu_hanh: tho,  phuong_vi: dong_bac, mua: dong,  thang_duong: 1,  gio_canh: "1h-3h",   dong_vat: Trau }
  - { code: dan,  name_vi: Dan,  am_duong: duong, ngu_hanh: moc,  phuong_vi: dong_bac, mua: xuan,  thang_duong: 2,  gio_canh: "3h-5h",   dong_vat: Ho }
  - { code: mao,  name_vi: Mao,  am_duong: am,    ngu_hanh: moc,  phuong_vi: dong,     mua: xuan,  thang_duong: 3,  gio_canh: "5h-7h",   dong_vat: Tho }
  - { code: thin, name_vi: Thin, am_duong: duong, ngu_hanh: tho,  phuong_vi: dong_nam, mua: xuan,  thang_duong: 4,  gio_canh: "7h-9h",   dong_vat: Rong }
  - { code: ti,   name_vi: Ti,   am_duong: am,    ngu_hanh: hoa,  phuong_vi: dong_nam, mua: ha,    thang_duong: 5,  gio_canh: "9h-11h",  dong_vat: Ran }
  - { code: ngo,  name_vi: Ngo,  am_duong: duong, ngu_hanh: hoa,  phuong_vi: nam,      mua: ha,    thang_duong: 6,  gio_canh: "11h-13h", dong_vat: Ngua }
  - { code: mui,  name_vi: Mui,  am_duong: am,    ngu_hanh: tho,  phuong_vi: tay_nam,  mua: ha,    thang_duong: 7,  gio_canh: "13h-15h", dong_vat: De }
  - { code: than, name_vi: Than, am_duong: duong, ngu_hanh: kim,  phuong_vi: tay_nam,  mua: thu,   thang_duong: 8,  gio_canh: "15h-17h", dong_vat: Khi }
  - { code: dau,  name_vi: Dau,  am_duong: am,    ngu_hanh: kim,  phuong_vi: tay,      mua: thu,   thang_duong: 9,  gio_canh: "17h-19h", dong_vat: Ga }
  - { code: tuat, name_vi: Tuat, am_duong: duong, ngu_hanh: tho,  phuong_vi: tay_bac,  mua: thu,   thang_duong: 10, gio_canh: "19h-21h", dong_vat: Cho }
  - { code: hoi,  name_vi: Hoi,  am_duong: am,    ngu_hanh: thuy, phuong_vi: tay_bac,  mua: dong,  thang_duong: 11, gio_canh: "21h-23h", dong_vat: Lon }
```

## Relationships

### Luc Hop (6 cap tuong hop)

*Y nghia: hoa hop, lien ket, che cho, tu hoi.*

| chi_1 | chi_2 |
| ----- | ----- |
| ty    | suu   |
| dan   | hoi   |
| mao   | tuat  |
| thin  | dau   |
| ti    | than  |
| ngo   | mui   |

```yaml
# TYPE: data | relationships
# SECTION: luc_hop
luc_hop:
  relation_type: luc_hop
  meaning: hoa hop, lien ket, che cho
  pairs:
    - [ty, suu]
    - [dan, hoi]
    - [mao, tuat]
    - [thin, dau]
    - [ti, than]
    - [ngo, mui]
```

### Luc Xung (6 cap xung khac)

*Y nghia: doi khang, tan ra, bien dong, kich dong hao dong.*

| chi_1 | chi_2 |
| ----- | ----- |
| ty    | ngo   |
| suu   | mui   |
| dan   | than  |
| mao   | dau   |
| thin  | tuat  |
| ti    | hoi   |

```yaml
# TYPE: data | relationships
# SECTION: luc_xung
luc_xung:
  relation_type: luc_xung
  meaning: doi khang, tan ra, bien dong
  pairs:
    - [ty, ngo]
    - [suu, mui]
    - [dan, than]
    - [mao, dau]
    - [thin, tuat]
    - [ti, hoi]
```

### Tam Hop (hoi tu thanh cuc)

*Y nghia: suc manh tap the, hoi tu ngu hanh - lam thay doi ngu hanh cua hao.*

| chi_1 | chi_2 | chi_3 | ket_qua   |
| ----- | ----- | ----- | --------- |
| than  | ty    | thin  | thuy_cuc  |
| ti    | dau   | suu   | kim_cuc   |
| dan   | ngo   | tuat  | hoa_cuc   |
| hoi   | mao   | mui   | moc_cuc   |

```yaml
# TYPE: data | relationships
# SECTION: tam_hop
tam_hop:
  relation_type: tam_hop
  meaning: hoi tu ngu hanh, lam thay doi ngu hanh cua hao tham gia
  groups:
    - participants: [than, ty, thin]
      result: thuy_cuc
      ngu_hanh: thuy
    - participants: [ti, dau, suu]
      result: kim_cuc
      ngu_hanh: kim
    - participants: [dan, ngo, tuat]
      result: hoa_cuc
      ngu_hanh: hoa
    - participants: [hoi, mao, mui]
      result: moc_cuc
      ngu_hanh: moc
```

### Tam Hinh (quan he hinh hai)

*Y nghia: ton thuong, rac roi, hinh phat phap luat, tai uong.*

| relation_subtype | directed_pairs                         | participants    | ghi_chu |
| --------------- | -------------------------------------- | --------------- | ------- |
| the_hinh        | dan->ti; ti->than                      | dan, ti, than   | Dan hinh Ti, Ti hinh Than |
| vo_an_hinh      | suu->tuat; tuat->mui; mui->suu        | suu, tuat, mui  | Suu, Tuat, Mui tuong hinh |
| vo_le_hinh      | ty->mao; mao->ty                       | ty, mao         | Ty hinh Mao, Mao hinh Ty |
| tu_hinh         | thin->thin; ngo->ngo; dau->dau; hoi->hoi | thin, ngo, dau, hoi | Thin, Ngo, Dau, Hoi tu hinh |

```yaml
# TYPE: data | relationships
# SECTION: tam_hinh
tam_hinh:
  relation_type: tam_hinh
  meaning: ton thuong, rac roi, hinh phat phap luat
  groups:
    - relation_subtype: the_hinh
      participants: [dan, ti, than]
      directed_pairs: [dan->ti, ti->than]
      note: "Dan hinh Ti, Ti hinh Than."
    - relation_subtype: vo_an_hinh
      participants: [suu, tuat, mui]
      directed_pairs: [suu->tuat, tuat->mui, mui->suu]
      note: "Suu, Tuat, Mui tuong hinh."
    - relation_subtype: vo_le_hinh
      participants: [ty, mao]
      directed_pairs: [ty->mao, mao->ty]
      note: "Ty hinh Mao, Mao hinh Ty."
    - relation_subtype: tu_hinh
      participants: [thin, ngo, dau, hoi]
      directed_pairs: [thin->thin, ngo->ngo, dau->dau, hoi->hoi]
      note: "Tu hinh khi gap lai chinh dia chi do."
```

## Principles

- Dia chi la nen tang Luc hao: moi hao mang mot dia chi xac dinh ngu hanh va trang thai.
- Nguyet lenh (dia chi cua thang) la yeu to vuong suy quan trong nhat - xem them `00-ngu-hanh.md`.
- Nhat than (dia chi cua ngay) tac dong truc tiep: xung hoac hop voi hao se kich dong hoac hoa giai.
- Luc xung kich dong hao: hao bi xung co the chuyen tu tinh sang dong (tuy ngu canh vuong suy).
- Luc hop co the hoa giai xung hoac tao lien ket tot giua hai hao trong que.
- Tam hop cuc lam thay doi ngu hanh cua hao - quan trong khi xac dinh sinh khac voi Dung than.
- Tam hinh thuong mang nghia xau: tai hoa, kien tung, thuong tich, trac tro.
- Cac nhom quan he trong file nay la lop khai niem nen; cach dung chi tiet duoc trien khai o cac chuong sau cua sach goc.

<!-- merged in YAML below -->
```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Dia chi la nen tang Luc hao: moi hao mang mot dia chi xac dinh ngu hanh va trang thai."
  - id: p2
    rule: "Nguyet lenh (dia chi cua thang) la yeu to vuong suy quan trong nhat."
    see: 00-ngu-hanh.md
  - id: p3
    rule: "Nhat than (dia chi cua ngay) tac dong truc tiep: xung hoac hop voi hao se kich dong hoac hoa giai."
  - id: p4
    rule: "Luc xung kich dong hao: hao bi xung co the chuyen tu tinh sang dong (tuy ngu canh vuong suy)."
  - id: p5
    rule: "Luc hop co the hoa giai xung hoac tao lien ket tot giua hai hao trong que."
  - id: p6
    rule: "Tam hop cuc lam thay doi ngu hanh cua hao - quan trong khi xac dinh sinh khac voi Dung than."
  - id: p7
    rule: "Tam hinh thuong mang nghia xau: tai hoa, kien tung, thuong tich, trac tro."
  - id: p8
    rule: "Cac nhom quan he trong file nay la lop khai niem nen; cach dung chi tiet duoc trien khai o cac chuong sau cua sach goc."
```

## Glossary

- nguyet_lenh: Dia chi cua thang boi - yeu to sinh vuong quan trong nhat.
- nhat_than: Dia chi cua ngay boi - tac dong truc tiep len cac hao.
- luc_hop: 6 cap dia chi hoa hop nhau.
- luc_xung: 6 cap dia chi xung khac nhau - cach nhau 6 vi tri trong vong 12 chi.
- tam_hop: 3 dia chi hoi tu thanh mot cuc ngu hanh moi.
- tam_hinh: quan he hinh hai giua cac dia chi.
- relation_subtype: nhan con cua quan he tam_hinh - the_hinh, vo_an_hinh, vo_le_hinh, tu_hinh.
- tu_hinh: dia chi tu hinh chinh minh khi gap lai (Thin, Ngo, Dau, Hoi).

<!-- merged in YAML below -->
```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: nguyet_lenh
    def: "Dia chi cua thang boi - yeu to sinh vuong quan trong nhat."
  - term: nhat_than
    def: "Dia chi cua ngay boi - tac dong truc tiep len cac hao."
  - term: luc_hop
    def: "6 cap dia chi hoa hop nhau."
  - term: luc_xung
    def: "6 cap dia chi xung khac nhau - cach nhau 6 vi tri trong vong 12 chi."
  - term: tam_hop
    def: "3 dia chi hoi tu thanh mot cuc ngu hanh moi."
  - term: tam_hinh
    def: "Quan he hinh hai giua cac dia chi."
  - term: relation_subtype
    def: "Nhan con cua tam_hinh: the_hinh, vo_an_hinh, vo_le_hinh, tu_hinh."
  - term: tu_hinh
    def: "Dia chi tu hinh chinh minh khi gap lai (Thin, Ngo, Dau, Hoi)."
```
