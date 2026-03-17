# Thiên Can: dữ liệu chuẩn hóa cho agent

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
```

## Schema

<!-- merged in YAML below -->
```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
element_fields:
  - code       # mã định danh ASCII không dấu
  - name_vi    # tên tiếng Việt có dấu
  - am_duong   # am | duong
  - ngu_hanh   # moc | hoa | tho | kim | thuy
  - phuong_vi  # dong | nam | tay | bac | trung_uong
```

## Elements

| code  | name_vi | am_duong | ngu_hanh | phuong_vi  |
| ----- | ------- | -------- | -------- | ---------- |
| giap  | Giáp    | duong    | moc      | dong       |
| at    | Ất      | am       | moc      | dong       |
| binh  | Bính    | duong    | hoa      | nam        |
| dinh  | Đinh    | am       | hoa      | nam        |
| mau   | Mậu     | duong    | tho      | trung_uong |
| ky    | Kỷ      | am       | tho      | trung_uong |
| canh  | Canh    | duong    | kim      | tay        |
| tan   | Tân     | am       | kim      | tay        |
| nham  | Nhâm    | duong    | thuy     | bac        |
| quy   | Quý     | am       | thuy     | bac        |

<!-- merged in YAML below -->
## Elements (YAML for extraction)

```yaml
# TYPE: data | core_elements
# SECTION: thien_can_data
thien_can:
  - { code: giap,  name_vi: Giáp,  am_duong: duong, ngu_hanh: moc,  phuong_vi: dong }
  - { code: at,    name_vi: Ất,    am_duong: am,    ngu_hanh: moc,  phuong_vi: dong }
  - { code: binh,  name_vi: Bính,  am_duong: duong, ngu_hanh: hoa,  phuong_vi: nam }
  - { code: dinh,  name_vi: Đinh,  am_duong: am,    ngu_hanh: hoa,  phuong_vi: nam }
  - { code: mau,   name_vi: Mậu,   am_duong: duong, ngu_hanh: tho,  phuong_vi: trung_uong }
  - { code: ky,    name_vi: Kỷ,    am_duong: am,    ngu_hanh: tho,  phuong_vi: trung_uong }
  - { code: canh,  name_vi: Canh,  am_duong: duong, ngu_hanh: kim,  phuong_vi: tay }
  - { code: tan,   name_vi: Tân,   am_duong: am,    ngu_hanh: kim,  phuong_vi: tay }
  - { code: nham,  name_vi: Nhâm,  am_duong: duong, ngu_hanh: thuy, phuong_vi: bac }
  - { code: quy,   name_vi: Quý,   am_duong: am,    ngu_hanh: thuy, phuong_vi: bac }
```

## Vai Trò Trong Lục Hào

Trong Lục hào, **Thiên can của Ngày (Nhật can)** được dùng để phối Lục thần lên 6 hào của quẻ.

Sáu thần theo thứ tự: Thanh Long → Chu Tước → Câu Trần → Đằng Xà → Bạch Hổ → Huyền Vũ.

> Chi tiết bảng phối Lục thần theo từng Nhật can xem tại `luc-than.md`.

## Principles

- Thứ tự Giáp → Quý cố định, biểu thị vòng biến hóa: sinh trưởng → phồn thịnh → già yếu → tử vong.
- Dương can (vị trí lẻ 1,3,5,7,9): Giáp, Bính, Mậu, Canh, Nhâm — tính chủ động.
- Âm can (vị trí chẵn 2,4,6,8,10): Ất, Đinh, Kỷ, Tân, Quý — tính thụ động.
- Trong Lục hào chỉ cần quan tâm Nhật can để xác định Lục thần — các ý nghĩa khác ít dùng.
- Các quan hệ tương hợp, tương xung, hợp hóa giữa các Thiên can ít dùng trong Lục hào.

<!-- merged in YAML below -->
```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Thứ tự Giáp → Quý cố định, biểu thị vòng biến hóa: sinh trưởng → phồn thịnh → già yếu → tử vong."
  - id: p2
    rule: "Dương can (vị trí lẻ 1,3,5,7,9): Giáp, Bính, Mậu, Canh, Nhâm — tính chủ động."
  - id: p3
    rule: "Âm can (vị trí chẵn 2,4,6,8,10): Ất, Đinh, Kỷ, Tân, Quý — tính thụ động."
  - id: p4
    rule: "Trong Lục hào chỉ cần quan tâm Nhật can để xác định Lục thần — các ý nghĩa khác ít dùng."
  - id: p5
    rule: "Các quan hệ tương hợp, tương xung, hợp hóa giữa các Thiên can ít dùng trong Lục hào."
```

## Glossary

- nhat_can: Thiên can của ngày bói — quyết định Lục thần được phối vào các hào.
- duong_can: Giáp, Bính, Mậu, Canh, Nhâm.
- am_can: Ất, Đinh, Kỷ, Tân, Quý.
- luc_than: Thanh Long, Chu Tước, Câu Trần, Đằng Xà, Bạch Hổ, Huyền Vũ — sáu thần gắn lên 6 hào.

<!-- merged in YAML below -->
```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: nhat_can
    def: "Thiên can của ngày bói — quyết định Lục thần được phối vào các hào."
  - term: duong_can
    def: "Giáp, Bính, Mậu, Canh, Nhâm — các Thiên can dương, tính chủ động."
  - term: am_can
    def: "Ất, Đinh, Kỷ, Tân, Quý — các Thiên can âm, tính thụ động."
  - term: luc_than
    def: "Thanh Long, Chu Tước, Câu Trần, Đằng Xà, Bạch Hổ, Huyền Vũ — sáu thần gắn lên 6 hào."
```
