# Thien Can: du lieu chuan hoa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: thien_can_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 01-thien-can.md | cut -c1-16
language: vi
domain: iching
topic: thien_can
status: active
last_updated: 2026-03-15
source_type: summary
parsing_hint:
  primary_sections:
    - schema
    - elements
    - principles
  preferred_lookup_keys:
    - code
    - name_vi
    - am_duong
    - ngu_hanh
    - phuong_vi
source_coverage:
  primary_source: general_iching_foundation
  direct_from_source:
    - thien_can_element_definitions
    - am_duong_per_can
    - phuong_vi_per_can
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
  retrieval_aliases:
    - thiên can
    - thập thiên can
    - giáp ất bính đinh mậu kỷ canh tân nhâm quý
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md
    - src/iching/knowledge/luc-hao/reference/02-dia-chi.md
  caution:
    - thien_can_khong_xac_dinh_quan_he_sinh_khac_truc_tiep_xem_00_ngu_hanh
```

## Source Boundary

- file này giữ ownership cho định nghĩa thiên can, âm dương và phương vị của từng can.
- quan hệ sinh khắc giữa các can (qua ngũ hành): xem `00-ngu-hanh.md`.
- tổ hợp can chi: xem `02-dia-chi.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - thien_can_definitions
    - am_duong_can_map
    - phuong_vi_can_map
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/00-ngu-hanh.md: element_relationship_cycles
    - src/iching/knowledge/luc-hao/reference/02-dia-chi.md: can_chi_combination_rules
```

## Schema

<!-- merged in YAML below -->
```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
element_fields:
  - code       # ma dinh danh ASCII khong dau
  - name_vi    # ten chuan hoa ASCII khong dau
  - am_duong   # am | duong
  - ngu_hanh   # moc | hoa | tho | kim | thuy
  - phuong_vi  # dong | nam | tay | bac | trung_uong
```

## Elements

| code  | name_vi | am_duong | ngu_hanh | phuong_vi  |
| ----- | ------- | -------- | -------- | ---------- |
| giap  | Giap    | duong    | moc      | dong       |
| at    | At      | am       | moc      | dong       |
| binh  | Binh    | duong    | hoa      | nam        |
| dinh  | Dinh    | am       | hoa      | nam        |
| mau   | Mau     | duong    | tho      | trung_uong |
| ky    | Ky      | am       | tho      | trung_uong |
| canh  | Canh    | duong    | kim      | tay        |
| tan   | Tan     | am       | kim      | tay        |
| nham  | Nham    | duong    | thuy     | bac        |
| quy   | Quy     | am       | thuy     | bac        |

<!-- merged in YAML below -->
## Elements (YAML for extraction)

```yaml
# TYPE: data | core_elements
# SECTION: thien_can_data
thien_can:
  - { code: giap,  name_vi: Giap,  am_duong: duong, ngu_hanh: moc,  phuong_vi: dong }
  - { code: at,    name_vi: At,    am_duong: am,    ngu_hanh: moc,  phuong_vi: dong }
  - { code: binh,  name_vi: Binh,  am_duong: duong, ngu_hanh: hoa,  phuong_vi: nam }
  - { code: dinh,  name_vi: Dinh,  am_duong: am,    ngu_hanh: hoa,  phuong_vi: nam }
  - { code: mau,   name_vi: Mau,   am_duong: duong, ngu_hanh: tho,  phuong_vi: trung_uong }
  - { code: ky,    name_vi: Ky,    am_duong: am,    ngu_hanh: tho,  phuong_vi: trung_uong }
  - { code: canh,  name_vi: Canh,  am_duong: duong, ngu_hanh: kim,  phuong_vi: tay }
  - { code: tan,   name_vi: Tan,   am_duong: am,    ngu_hanh: kim,  phuong_vi: tay }
  - { code: nham,  name_vi: Nham,  am_duong: duong, ngu_hanh: thuy, phuong_vi: bac }
  - { code: quy,   name_vi: Quy,   am_duong: am,    ngu_hanh: thuy, phuong_vi: bac }
```

## Vai Tro Trong Luc Hao

Trong Luc hao, **Thien can cua Ngay (Nhat can)** duoc dung de phoi Luc Than 6 gods len 6 hao cua que.

Luc Than 6 gods theo thu tu: Thanh Long -> Chu Tuoc -> Cau Tran -> Dang Xa -> Bach Ho -> Huyen Vu.

> Chi tiet bang phoi Luc Than 6 gods theo tung Nhat can xem tai `05-luc-than-6-gods.md`.

## Principles

- Thu tu Giap -> Quy co dinh, vach ra qua trinh bien hoa cua van vat: sinh truong -> phon thinh -> gia yeu -> tu vong.
- Duong can (vi tri le 1,3,5,7,9): Giap, Binh, Mau, Canh, Nham - tinh chu dong.
- Am can (vi tri chan 2,4,6,8,10): At, Dinh, Ky, Tan, Quy - tinh thu dong.
- Trong Luc hao chi can quan tam Nhat can de xac dinh Luc Than 6 gods - cac y nghia khac it dung.
- Cac quan he tuong hop, tuong xung, hop hoa giua cac Thien can it dung trong Luc hao.

<!-- merged in YAML below -->
```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Thu tu Giap -> Quy co dinh, vach ra qua trinh bien hoa cua van vat: sinh truong -> phon thinh -> gia yeu -> tu vong."
  - id: p2
    rule: "Duong can (vi tri le 1,3,5,7,9): Giap, Binh, Mau, Canh, Nham - tinh chu dong."
  - id: p3
    rule: "Am can (vi tri chan 2,4,6,8,10): At, Dinh, Ky, Tan, Quy - tinh thu dong."
  - id: p4
    rule: "Trong Luc hao chi can quan tam Nhat can de xac dinh Luc Than 6 gods - cac y nghia khac it dung."
  - id: p5
    rule: "Cac quan he tuong hop, tuong xung, hop hoa giua cac Thien can it dung trong Luc hao."
```

## Glossary

- nhat_can: Thien can cua ngay boi - quyet dinh Luc Than 6 gods duoc phoi vao cac hao.
- duong_can: Giap, Binh, Mau, Canh, Nham.
- am_can: At, Dinh, Ky, Tan, Quy.
- luc_than_6_gods: Thanh Long, Chu Tuoc, Cau Tran, Dang Xa, Bach Ho, Huyen Vu - sau than gan len 6 hao.

<!-- merged in YAML below -->
```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: nhat_can
    def: "Thien can cua ngay boi - quyet dinh Luc Than 6 gods duoc phoi vao cac hao."
  - term: duong_can
    def: "Giap, Binh, Mau, Canh, Nham - cac Thien can duong, tinh chu dong."
  - term: am_can
    def: "At, Dinh, Ky, Tan, Quy - cac Thien can am, tinh thu dong."
  - term: luc_than_6_gods
    def: "Thanh Long, Chu Tuoc, Cau Tran, Dang Xa, Bach Ho, Huyen Vu - sau than gan len 6 hao."
```
